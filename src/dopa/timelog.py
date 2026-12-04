"""Time per project, estimated from Claude Code session logs and serverclaim jobs (no manual timer).

Active time of a session = sum of gaps between consecutive messages that are at most IDLE apart. Each typed
prompt that names a project switches the session to it (sessions often run from the home folder).
Each file is read incrementally (offset cached per PC), so a sync reads only new lines.
"""
import datetime as dt
import json
import platform
import re
from pathlib import Path

from . import config, i18n, util

IDLE = 10 * 60
KEEP_DAYS = 120
TS = re.compile(rb'"timestamp":\s*"([^"]+)"')
USER = re.compile(rb'"type":\s*"user"')


def project_names(cfg: dict) -> dict[str, Path]:
    """name -> folder: STATUS / PROGRESS notes the projects source reads, Projects/* folders, and the subfolders
    of `time_dirs` (e.g. ~/tools: one repo per tool)."""
    out = {}
    for top in cfg.get("time_dirs") or []:
        for d in Path(top).expanduser().glob("*/"):
            if not d.name.startswith("."):
                out[d.name] = d
    if not cfg.get("vault"):
        return out
    v = Path(cfg["vault"])
    for g in cfg.get("projects_globs") or []:
        for p in v.glob(g):
            out[p.parent.name] = p.parent
    for top in {g.split("/")[0] for g in cfg.get("projects_globs") or []}:
        for d in (v / top).glob("*/"):
            out.setdefault(d.name, d)
    return out


# Words too common to name a project on their own; config `time_stop_words` adds more.
STOP = frozenset({"auto", "test", "tests", "tools", "data", "model", "project", "projects", "status", "server",
                  "system", "eval", "claude", "skills", "skill", "study", "plan", "paper", "docs", "notes", "src",
                  "app", "main", "config"})


def stop_words(cfg: dict) -> frozenset:
    return STOP | {w.lower() for w in cfg.get("time_stop_words") or []}


def _words(name: str, stop: frozenset = STOP) -> list[str]:
    ws = [w.lower() for w in re.split(r"[-_ ]", name) if len(w) >= 4 and w.lower() not in stop]
    return ws + [name.lower(), name.lower().replace("-", " ").replace("_", " ")]


def named(text: str, projects: dict[str, Path], keywords: dict | None = None, stop: frozenset = STOP) -> str | None:
    """The project a prompt talks about (longest keyword wins), or None."""
    low = (text or "").lower()
    hits = [(len(w), n) for n in projects for w in _words(n, stop) if w in low]
    hits += [(len(w), n) for n, ws in (keywords or {}).items() for w in ws if w.lower() in low]
    return max(hits)[1] if hits else None


def classify(cwd: str | None, text: str, projects: dict[str, Path], keywords: dict | None = None,
             stop: frozenset = STOP) -> str:
    """Project of a session start: the project folder it ran in, else one named in its first prompt,
    else the repo / folder it ran in."""
    if cwd:
        c = Path(cwd)
        best = max((p for p in projects.values() if c == p or p in c.parents), key=lambda p: len(p.parts), default=None)
        if best:
            return best.name
    if (n := named(text, projects, keywords, stop)):
        return n
    if cwd and Path(cwd) != Path.home():
        return Path(cwd).name
    return i18n.t("other")


def _prompt_text(line: bytes) -> str | None:
    """Text the person typed, from a user line (not tool results, not slash-command wrappers)."""
    if not USER.search(line[:600]) or b'"tool_result"' in line[:3000]:
        return None
    try:
        c = (json.loads(line).get("message") or {}).get("content")
    except ValueError:
        return None
    t = c if isinstance(c, str) else " ".join(x.get("text", "") for x in c or [] if isinstance(x, dict))
    t = t.strip()
    return None if not t or t.startswith(("<local-command", "<command-", "<system-reminder", "Caveat:")) else t[:3000]


def _first_prompt(path: Path) -> tuple[str | None, str]:
    cwd, text = None, ""
    with open(path, encoding="utf-8", errors="replace") as f:
        for _, line in zip(range(60), f):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            cwd = cwd or e.get("cwd")
            if not text and (t := _prompt_text(line.encode())):
                text = t
            if cwd and text:
                break
    return cwd, text[:2000]


def scan(cfg: dict, days: int = 14, now: dt.datetime | None = None) -> dict:
    """{date: {project: minutes}} for this PC's sessions of the mode's Claude login."""
    now = now or util.now()
    root = Path(cfg.get("claude_config_dir") or Path.home() / ".claude") / "projects"
    cache_p = config.state_dir() / f"timelog-{cfg.get('active_mode', 'work')}.json"
    cache = util.read_json(cache_p, {})
    projects = project_names(cfg)
    kw = cfg.get("time_keywords") or {}
    stop = stop_words(cfg)
    cut = now.timestamp() - days * 86400
    for f in root.glob("*/*.jsonl") if root.is_dir() else []:
        try:
            stt = f.stat()
        except OSError:
            continue
        if stt.st_mtime < cut or "claude-run" in f.parent.name:
            continue
        c = cache.get(str(f))
        if c is None:
            cwd, text = _first_prompt(f)
            c = cache[str(f)] = {"offset": 0, "last": None, "project": classify(cwd, text, projects, kw, stop), "days": {}}
        if stt.st_size <= c["offset"]:
            continue
        with open(f, "rb") as fh:
            fh.seek(c["offset"])
            data = fh.read()
        end = data.rfind(b"\n") + 1  # a half-written last line is read next time
        last, cur = c["last"], c["project"]
        for line in data[:end].splitlines():
            if (pt := _prompt_text(line)) and (n := named(pt, projects, kw, stop)):
                cur = n
            m = TS.search(line[:4000])
            if not m:
                continue
            t = util.parse_ts(m.group(1).decode())
            if not t:
                continue
            ts = t.timestamp()
            if last and 0 < ts - last <= IDLE:
                d = c["days"].setdefault(t.astimezone().date().isoformat(), {})
                d[cur] = round(d.get(cur, 0) + (ts - last) / 60, 2)
            last = max(ts, last or 0)
        c.update(offset=c["offset"] + end, last=last, project=cur)
    old = (now - dt.timedelta(days=KEEP_DAYS)).timestamp()
    cache = {k: v for k, v in cache.items() if (v.get("last") or 0) > old}
    util.write_json(cache_p, cache)
    out: dict = {}
    for v in cache.values():
        for day, per in v["days"].items():
            d = out.setdefault(day, {})
            for proj, mins in per.items():
                d[proj] = round(d.get(proj, 0) + mins, 1)
    return out


def job_minutes(job: dict, projects: dict[str, Path], stop: frozenset = STOP) -> tuple[str, str, float] | None:
    """(day, project, minutes) for a serverclaim job that just ended."""
    s, e = util.parse_ts(job.get("when")), util.parse_ts(job.get("last_seen"))
    if not s or not e or e <= s:
        return None
    return (s.astimezone().date().isoformat(), named(job.get("title") or "", projects, stop=stop) or i18n.t("server_job"),
            (e - s).total_seconds() / 60)


def record(st: dict, cfg: dict, gone_jobs: list[dict], now: dt.datetime | None = None):
    """Store this PC's session minutes and finished job minutes under st['timelog'][host]."""
    now = now or util.now()
    host = platform.node()
    tl = st.setdefault("timelog", {}).setdefault(host, {"at": None, "sessions": {}, "jobs": {}})
    for day, per in scan(cfg, now=now).items():
        tl["sessions"][day] = per  # recomputed from the cache: replaces, never double counts
    projects = project_names(cfg)
    for j in gone_jobs:
        if (r := job_minutes(j, projects, stop_words(cfg))):
            day, proj, mins = r
            d = tl["jobs"].setdefault(day, {})
            d[proj] = round(d.get(proj, 0) + mins, 1)
    cut = (now.date() - dt.timedelta(days=KEEP_DAYS)).isoformat()
    for k in ("sessions", "jobs"):
        tl[k] = {d: v for d, v in tl[k].items() if d >= cut}
    tl["at"] = util.iso(now)


def totals(st: dict, start: dt.date, end: dt.date) -> dict:
    """{project: {"session": min, "job": min}} over [start, end], summed over every PC."""
    out: dict = {}
    for tl in (st.get("timelog") or {}).values():
        for kind, key in (("sessions", "session"), ("jobs", "job")):
            for day, per in (tl.get(kind) or {}).items():
                if start.isoformat() <= day <= end.isoformat():
                    for p, m in per.items():
                        out.setdefault(p, {"session": 0.0, "job": 0.0})[key] += m
    return {p: {k: round(v) for k, v in d.items()} for p, d in
            sorted(out.items(), key=lambda kv: -(kv[1]["session"] + kv[1]["job"]))}
