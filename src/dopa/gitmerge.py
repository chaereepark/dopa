"""Resolve git conflicts in workboard's own vault files, so two PCs syncing the same vault never need a human.

Registered as a git merge driver (`.gitattributes` + local git config); git calls it during pull / rebase:
- .workboard/state.json: merged item by item (newest fetch wins, user decisions are kept, deletions honoured).
- the board note: the newer render wins, and checkboxes ticked on the other side are carried over.
- TODO.md and daily notes: normal 3-way merge; hunks where both sides only added lines are unioned, and
  differences inside workboard's own `%% workboard… %%` blocks are taken from one side. Anything else stays a conflict.
"""
import json
import shlex
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import config, obsidian, util

ATTR_START, ATTR_END = "# workboard:start (merge driver, managed by workboard)", "# workboard:end"


# ---------- state.json ----------

def _touched(it: dict) -> str:
    return max(it.get("last_seen") or "", it.get("completed_at") or "")


def _decision(it: dict | None) -> bool:
    return bool(it) and (it.get("status") == "dismissed" or it.get("completed_by") == "me")


def merge_items(base: dict, a: dict, b: dict) -> dict:
    out = {}
    for iid in set(a) | set(b):
        x, y, o = a.get(iid), b.get(iid), base.get(iid)
        if x is None or y is None:
            kept = x or y
            if o is not None and kept == o:
                continue  # removed on one side, untouched on the other
            out[iid] = kept
            continue
        new, old = (x, y) if (x.get("last_seen") or "") >= (y.get("last_seen") or "") else (y, x)
        res = dict(new)
        # A checkbox decision made on one PC survives a later fetch on the other, unless something newer arrived.
        if _decision(old) and not _decision(new):
            came_later = (util.parse_ts(new.get("when")) or 0) and util.parse_ts(old.get("dismissed_when")) and \
                util.parse_ts(new["when"]) > util.parse_ts(old["dismissed_when"])
            if not came_later and new.get("status") == "open":
                for k in ("status", "completed_at", "completed_by", "dismissed_when"):
                    res[k] = old.get(k)
        sx, sy = x.get("snoozed_at") or "", y.get("snoozed_at") or ""
        if sx or sy:  # the later snooze / unsnooze wins, whichever side fetched last
            src = x if sx >= sy else y
            res.update(snoozed_until=src.get("snoozed_until"), snoozed_at=src.get("snoozed_at"))
        out[iid] = res
    return out


def _newer_at(x: dict | None, y: dict | None) -> dict | None:
    if x is None or y is None:
        return x if y is None else y
    return x if (x.get("at") or "") >= (y.get("at") or "") else y


def merge_by_host(a: dict, b: dict) -> dict:
    """{key: {host: record}}: each PC writes only its own host record, so union them (newer record per host)."""
    out = {}
    for k in set(a) | set(b):
        x, y = a.get(k) or {}, b.get(k) or {}
        out[k] = {h: _newer_at(x.get(h), y.get(h)) for h in set(x) | set(y)}
    return out


def merge_state(base: dict, a: dict, b: dict) -> dict:
    out = dict(a)
    out["items"] = merge_items(base.get("items") or {}, a.get("items") or {}, b.get("items") or {})
    sug = {}
    for sid in set(a.get("suggestions") or {}) | set(b.get("suggestions") or {}):
        x, y = (a.get("suggestions") or {}).get(sid), (b.get("suggestions") or {}).get(sid)
        sug[sid] = x if y is None else y if x is None else \
            x if x.get("status") != "new" and (y.get("status") == "new" or (x.get("decided_at") or "") >= (y.get("decided_at") or "")) else y
    out["suggestions"] = sug
    for k in ("notified", "seen_text"):
        d = dict(b.get(k) or {})
        for kk, v in (a.get(k) or {}).items():
            d[kk] = max(v, d.get(kk, v))
        out[k] = d
    sa, sb = a.get("sync") or {}, b.get("sync") or {}
    newer = sa if (sa.get("last_run") or "") >= (sb.get("last_run") or "") else sb
    srcs = {}
    for k in set(sa.get("sources") or {}) | set(sb.get("sources") or {}):
        x, y = (sa.get("sources") or {}).get(k), (sb.get("sources") or {}).get(k)
        srcs[k] = x if y is None else y if x is None else x if (x.get("at") or "") >= (y.get("at") or "") else y
    pa, pb = a.get("plan") or {}, b.get("plan") or {}
    out["plan"] = {d: _newer_at(pa.get(d), pb.get(d)) for d in set(pa) | set(pb)}
    out["stats"] = merge_by_host(a.get("stats") or {}, b.get("stats") or {})
    ta, tb = a.get("timelog") or {}, b.get("timelog") or {}
    out["timelog"] = {h: _newer_at(ta.get(h), tb.get(h)) for h in set(ta) | set(tb)}
    fa, fb = a.get("focus") or {}, b.get("focus") or {}  # focus sessions: each PC only appends
    out["focus"] = {d: (fa.get(d) or []) + [e for e in fb.get(d) or [] if e not in (fa.get(d) or [])] for d in set(fa) | set(fb)}
    ra, rb = a.get("reviews") or {}, b.get("reviews") or {}
    out["reviews"] = {d: _newer_at(ra.get(d), rb.get(d)) for d in set(ra) | set(rb)}
    for key in ("xp", "promises", "prefs"):  # wrap-up points, next-day promises, shared settings: newer per entry; an undo is kept
        xa, xb, xo = a.get(key) or {}, b.get(key) or {}, base.get(key) or {}
        out[key] = {}
        for d in set(xa) | set(xb):
            x, y = xa.get(d), xb.get(d)
            if (x is None or y is None) and xo.get(d) is not None and (x or y) == xo.get(d):
                continue
            out[key][d] = _newer_at(x, y)
    # project colour / emoji / order / archive: newer edit per project; a removal on one side is kept
    pa, pb, po = a.get("projects") or {}, b.get("projects") or {}, base.get("projects") or {}
    out["projects"] = {}
    for k in set(pa) | set(pb):
        x, y = pa.get(k), pb.get(k)
        if (x is None or y is None) and po.get(k) is not None and (x or y) == po.get(k):
            continue
        out["projects"][k] = _newer_at(x, y)
    # AI breakdown jobs (the phone asks, a PC answers): newer `at` per job; a removal on one side is kept
    aa, ab, ao = a.get("ai") or {}, b.get("ai") or {}, base.get("ai") or {}
    out["ai"] = {}
    for k in set(aa) | set(ab):
        x, y = aa.get(k), ab.get(k)
        if (x is None or y is None) and ao.get(k) is not None and (x or y) == ao.get(k):
            continue
        out["ai"][k] = _newer_at(x, y)
    out["ai_pc"] = _newer_at(a.get("ai_pc"), b.get("ai_pc")) or {}
    out["sync"] = {**newer, "sources": srcs,
                   "last_full": max(sa.get("last_full") or "", sb.get("last_full") or "") or None}
    return out


def split_markers(text: str) -> tuple[str, str, str] | None:
    """(base, ours, theirs) from a file holding git conflict markers (base = ours when not diff3)."""
    if "<<<<<<< " not in text:
        return None
    ours, theirs, base, mode = [], [], [], None
    for line in text.splitlines(keepends=True):
        if line.startswith("<<<<<<< "):
            mode = "o"
        elif line.startswith("||||||| ") and mode == "o":
            mode = "b"
        elif line.startswith("=======") and mode in ("o", "b"):
            mode = "t"
        elif line.startswith(">>>>>>> ") and mode == "t":
            mode = None
        elif mode == "o":
            ours.append(line)
        elif mode == "b":
            base.append(line)
        elif mode == "t":
            theirs.append(line)
        else:
            ours.append(line)
            theirs.append(line)
            base.append(line)
    return "".join(base), "".join(ours), "".join(theirs)


def load_state_text(text: str) -> dict:
    """Parse state.json, healing conflict markers left by a merge that ran without the driver."""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        parts = split_markers(text)
        if not parts:
            raise
        b, o, t = parts
        try:
            base = json.loads(b)
        except json.JSONDecodeError:
            base = {}
        return merge_state(base, json.loads(o), json.loads(t))


# ---------- board note ----------

def _updated(text: str) -> str:
    m = re.search(r"^updated: (.+)$", text, re.M)
    return m.group(1).strip() if m else ""


def merge_board(base: str, a: str, b: str) -> str:
    new, other = (a, b) if _updated(a) >= _updated(b) else (b, a)
    ticked = {i for i, c in obsidian.read_marks(other).items() if c != " "}
    was = {i for i, c in obsidian.read_marks(base).items() if c != " "}
    out = []
    for line in new.splitlines(keepends=True):
        m = obsidian.MARK.match(line)
        if m and m.group(1) == " " and m.group(2) in ticked - was:
            mark = obsidian.read_marks(other)[m.group(2)]
            line = line.replace("- [ ]", f"- [{mark}]", 1)
        out.append(line)
    return "".join(out)


# ---------- text notes ----------

BLOCK = re.compile(r"%% workboard(?::(\w+))?:start %%.*?%% workboard(?::\1)?:end %%", re.S)


def _blocks(text: str) -> dict:
    """{key: whole block} for every workboard-managed block (schedule, plan, wrap-up, review)."""
    return {m.group(1) or "": m.group(0) for m in BLOCK.finditer(text)}


def _with_blocks(text: str, blocks: dict) -> str:
    for key, cur in _blocks(text).items():
        if key in blocks:
            text = text.replace(cur, blocks[key])
    return text


def merge_text(base: str, a: str, b: str) -> tuple[str, bool]:
    """3-way merge; pure-addition conflicts are unioned. Returns (text, clean)."""
    ours = a
    blk = {**_blocks(b), **_blocks(a)}  # generated blocks: one side's copy (ours) wins
    base, a, b = _with_blocks(base, blk), _with_blocks(a, blk), _with_blocks(b, blk)
    if not shutil.which("git"):  # the Android app: same rules, pure-Python merge
        from .merge3 import merge  # noqa: PLC0415
        merged, n = merge(base, a, b)
        r = subprocess.CompletedProcess([], min(n, 127), merged.encode("utf-8"), b"")
    else:
        r = _git_merge_file(base, a, b)
    merged = r.stdout.decode("utf-8", errors="replace")
    if not 0 <= r.returncode <= 127:  # merge-file itself failed (binary input...): stdout is empty, keep ours
        return ours, False
    return _union_additions(merged, r.returncode)


def _git_merge_file(base: str, a: str, b: str) -> subprocess.CompletedProcess:
    with tempfile.TemporaryDirectory() as d:
        pa, po, pb = Path(d, "a"), Path(d, "o"), Path(d, "b")
        for p, t in ((pa, a), (po, base), (pb, b)):
            p.write_text(t, encoding="utf-8", newline="")
        return subprocess.run(["git", "merge-file", "-p", "--diff3", "-L", "ours", "-L", "base", "-L", "theirs",
                               str(pa), str(po), str(pb)], capture_output=True, check=False)


def _union_additions(merged: str, code: int) -> tuple[str, bool]:
    """Conflict hunks where the base side is empty (both only added lines) become the union of both."""
    if code == 0:
        return merged, True
    out, clean, hunk, mode = [], True, None, None
    for line in merged.splitlines(keepends=True):
        if line.startswith("<<<<<<< ours"):
            hunk, mode = {"o": [], "b": [], "t": []}, "o"
        elif hunk is not None and line.startswith("||||||| base"):
            mode = "b"
        elif hunk is not None and line.startswith("======="):
            mode = "t"
        elif hunk is not None and line.startswith(">>>>>>> theirs"):
            if not "".join(hunk["b"]).strip():
                out += hunk["o"] + [x for x in hunk["t"] if x not in hunk["o"]]
            else:
                clean = False
                out += ["<<<<<<< ours\n", *hunk["o"], "=======\n", *hunk["t"], ">>>>>>> theirs\n"]
            hunk = None
        elif hunk is not None:
            hunk[mode].append(line)
        else:
            out.append(line)
    return "".join(out), clean


# ---------- git glue ----------

def driver(o: str, a: str, b: str, path: str) -> int:
    """git merge driver: %O %A %B %P. Writes the result to %A; exit 0 = resolved."""
    cfg = config.load()
    read = lambda p: Path(p).read_text(encoding="utf-8") if Path(p).exists() else ""  # noqa: E731
    base, ours, theirs = read(o), read(a), read(b)
    rel = path.replace("\\", "/")
    try:
        if rel.endswith(".workboard/state.json"):
            st = merge_state(json.loads(base or "{}"), load_state_text(ours), load_state_text(theirs))
            Path(a).write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8", newline="")
            return 0
        if rel == cfg["board_note"]:
            Path(a).write_text(merge_board(base, ours, theirs), encoding="utf-8", newline="")
            return 0
    except (ValueError, KeyError) as e:
        print(f"dopa merge driver: {e}", file=sys.stderr)
    text, clean = merge_text(base, ours, theirs)
    Path(a).write_text(text, encoding="utf-8", newline="")
    return 0 if clean else 1


def driver_command() -> str:
    if os.environ.get("APPIMAGE"):  # the AppImage file itself; sys.executable is inside a temporary mount
        parts = [os.environ["APPIMAGE"]]
    elif getattr(sys, "frozen", False):
        parts = [sys.executable]
    else:
        parts = [sys.executable, "-m", "dopa"]
    q = shlex.join(p.replace("\\", "/") for p in parts)  # git runs it through sh (Git Bash on Windows)
    return q + " merge-driver %O %A %B %P"


def attributes(cfg: dict) -> list[str]:
    esc = lambda p: p.replace(" ", "[[:space:]]")  # noqa: E731 - gitattributes patterns cannot hold spaces
    return [ATTR_START, ".workboard/state.json merge=workboard", f"/{esc(cfg['board_note'])} merge=workboard",
            f"/{esc(cfg['todo_note'])} merge=workboard",
            *[f"/{esc(cfg[k])}/*.md merge=workboard" for k in ("daily_dir", "weekly_dir") if cfg.get(k)], ATTR_END]


def ensure(cfg: dict) -> str | None:
    """Make the vault's git use our driver on this PC. Idempotent; returns what changed, if anything."""
    vault = Path(cfg.get("vault") or "")
    if not (vault / ".git").exists():
        return None
    changed = []
    ga = vault / ".gitattributes"
    text = ga.read_text(encoding="utf-8") if ga.exists() else ""
    want = "\n".join(attributes(cfg))
    if ATTR_START in text:
        new = re.sub(re.escape(ATTR_START) + r".*?" + re.escape(ATTR_END), lambda _: want, text, flags=re.S)
    else:
        new = (text.rstrip("\n") + "\n\n" if text.strip() else "") + want + "\n"
    if new != text:
        util.write_atomic(ga, new)
        changed.append(".gitattributes")
    cmd = driver_command()
    cur = subprocess.run(["git", "-C", str(vault), "config", "--local", "--get", "merge.workboard.driver"],
                         capture_output=True, text=True, check=False).stdout.strip()
    if cur != cmd:
        subprocess.run(["git", "-C", str(vault), "config", "--local", "merge.workboard.name",
                        "workboard: auto-resolve board/state/TODO conflicts"], check=True)
        subprocess.run(["git", "-C", str(vault), "config", "--local", "merge.workboard.driver", cmd], check=True)
        changed.append("git config merge.workboard")
    return ", ".join(changed) or None
