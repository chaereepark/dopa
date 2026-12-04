"""Work in flight: serverclaim jobs and recently active Claude Code sessions (no Claude calls)."""
import datetime as dt
import json
import os
import shutil
import subprocess
import time
from pathlib import Path

TAIL = 1024 * 1024


def serverclaim_jobs() -> list[dict]:
    if not shutil.which("serverclaim"):
        return []
    p = subprocess.run(["serverclaim", "--json"], capture_output=True, text=True, encoding="utf-8", timeout=60,
                       check=False)
    if p.returncode:
        raise RuntimeError((p.stderr or p.stdout).strip()[-200:])
    d = json.loads(p.stdout)
    items = []
    for host, r in (d.get("results") or {}).items():
        for a in r.get("acts") or []:
            prog = a.get("progress") or {}
            pct = f"{prog['k']}/{prog['n']}" if prog.get("n") else (f"{prog['frac']:.0%}" if prog.get("frac") else "")
            what = a.get("note") or a.get("what") or a.get("kind") or "job"
            items.append({"id": f"run-job-{host}-{a.get('pid') or a.get('cid') or what}".replace(" ", "_"),
                          "source": "running", "title": what, "url": None, "due": None,
                          "when": dt.datetime.fromtimestamp(a["since"]).astimezone().isoformat(timespec="seconds")
                          if a.get("since") else None,
                          "meta": {"kind": "job", "host": host, "job_kind": a.get("kind"), "progress": pct,
                                   "eta": prog.get("eta") or a.get("run_eta"), "log": a.get("log"),
                                   "stall": a.get("stall")}})
    return items


def _human_text(content) -> str | None:
    if isinstance(content, list):
        if any(c.get("type") == "tool_result" for c in content if isinstance(c, dict)):
            return None
        content = " ".join(c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text")
    text = (content or "").strip() if isinstance(content, str) else ""
    return text if text and not text.startswith("<") else None


def _session(path: Path) -> dict | None:
    size = path.stat().st_size
    with open(path, "rb") as f:
        if size > TAIL:
            f.seek(size - TAIL)
            f.readline()
        lines = f.read().decode("utf-8", errors="replace").splitlines()
    title = prompt = cwd = None
    sdk = False
    for line in lines:
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        t = e.get("type")
        if t == "ai-title":
            title = e.get("aiTitle") or title
        elif t == "custom-title":
            title = e.get("customTitle") or title
        elif t == "user" and not e.get("isSidechain"):
            cwd = e.get("cwd") or cwd
            sdk = sdk or str(e.get("entrypoint", "")).startswith("sdk")
            if not e.get("isMeta") and (text := _human_text((e.get("message") or {}).get("content"))):
                prompt = text
    if sdk or not (title or prompt):
        return None
    return {"title": title, "prompt": prompt, "cwd": cwd}


def claude_sessions(hours: float, projects_dir: Path | None = None, prompts: bool = False) -> list[dict]:
    """prompts=False: the vault (git-shared) gets only the session's folder name, no prompt, title or path."""
    root = projects_dir or Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    cutoff = time.time() - hours * 3600
    items = []
    for p in root.glob("*/*.jsonl"):
        try:
            mtime = p.stat().st_mtime
        except OSError:
            continue
        if mtime < cutoff or not (s := _session(p)):
            continue
        if prompts:
            title = s["title"] or " ".join((s["prompt"] or "").split())[:80]
            meta = {"cwd": s["cwd"], "prompt": (s["prompt"] or "")[:300]}
        else:
            title, meta = (Path(s["cwd"]).name if s["cwd"] else "") or "Claude Code", {}
        items.append({"id": f"run-cc-{p.stem}", "source": "running", "title": title, "url": None, "due": None,
                      "when": dt.datetime.fromtimestamp(mtime).astimezone().isoformat(timespec="seconds"),
                      "meta": {"kind": "session", "session": p.stem, **meta}})
    return items


def fetch(cfg: dict, ctx=None) -> list[dict]:
    return serverclaim_jobs() + claude_sessions(float(cfg.get("running_session_hours", 2)),
                                                   prompts=bool(cfg.get("running_prompts")))
