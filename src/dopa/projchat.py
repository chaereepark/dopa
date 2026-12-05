"""Plan a project with AI, as a chat (desktop). The AI sees the project's tasks, the vault notes that match the
project, recent daily-log lines about it and the next two weeks' free time; it suggests what to do next (citing the
note), splits work into 5-60 minute steps and places them on days. Nothing is written until the user adds the plan.

The conversation stays on this PC (state dir); only the AI provider sees the notes, and the panel lists which.
"""
import datetime as dt
import hashlib
import json
import os
import re
from pathlib import Path

from . import breakdown, claude, config, obsidian, todo, util
from .ai import AIError

SKIP_DIRS = {".git", ".obsidian", ".trash", "node_modules", ".workboard", "_archive", ".venv"}
FIRST = re.compile(r"^(status|progress|readme|plan|overview|index|notes?)\b", re.I)
MAX_FILES, PER_FILE, MAX_WALK = 8, 6000, 30000
BUDGET = {"claude": 40000}  # chars of notes; others get DEFAULT_BUDGET
DEFAULT_BUDGET = 16000
MAX_TURNS = 30
DAYS = 14

SYSTEM = """You are a planning partner for a person with ADHD who juggles many projects. You are talking about one \
project. Below you get its tasks, notes from their vault, lines from recent daily logs and their next two weeks.

How to help:
- First turn (the person says "start"): read the notes and suggest the next 2-3 pieces of work in `next`, each \
grounded in a specific note: say why in one sentence and put the note's path in `source`. Prefer unfinished threads, \
open questions and stated next steps in the notes over generic advice. Ask what they want to aim for.
- Talk briefly. `reply` is at most 5 short sentences, plain text, in the person's language (match the notes and \
their messages). At most 2 questions at a time; offer concrete choices in the sentence.
- When the person agrees on a goal (or asks for a plan), give `plan`: concrete steps of 5-60 minutes each, each one \
action that names its object, the first one tiny. Place each on a working day (Monday-Friday unless they say \
otherwise) from today on, inside work hours and outside busy times, before any deadline they gave, at most about \
4 hours of planned work per day counting tasks already due that day. `date` is YYYY-MM-DD; `time` is HH:MM (24 h) \
or "" when the time of day does not matter. `section` is one of the project's sections or "".
- When they ask to change the plan, return the whole revised plan. When there is nothing to plan yet, `plan` is [].
- Never invent facts about their work that are not in the notes or the conversation; say what you assumed in \
`plan_note`."""


def schema() -> dict:
    s = {"type": "string"}
    obj = lambda props: {"type": "object", "additionalProperties": False, "required": list(props),  # noqa: E731
                         "properties": props}
    return obj({"reply": s,
                "next": {"type": "array", "items": obj({"title": s, "why": s, "source": s})},
                "plan": {"type": "array", "items": obj({"title": s, "minutes": {"type": "integer"}, "date": s,
                                                        "time": s, "section": s})},
                "plan_note": s})


# ---------- the notes ----------

def norm(s: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", (s or "").lower())


def find_notes(vault: Path, project: str, todo_note: str = "TODO.md") -> list[str]:
    """Vault-relative paths of notes about the project: a folder or file named like it, else a path containing
    its name. STATUS / README style files first, then the most recently changed."""
    key = norm(project)
    if len(key) < 2 or not vault.is_dir():
        return []
    strong, weak, n = [], [], 0
    for root, dirs, files in os.walk(vault):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        rel_root = Path(root).relative_to(vault)
        parts = [norm(p) for p in rel_root.parts]
        for f in files:
            n += 1
            if n > MAX_WALK:
                break
            if not f.endswith(".md") or f == todo_note:
                continue
            rel = (rel_root / f).as_posix()
            stem = norm(f[:-3])
            if key in parts or stem == key:
                strong.append(rel)
            elif key in norm(rel):
                weak.append(rel)
    picked = strong or weak

    def order(rel: str):
        p = vault / rel
        try:
            m = p.stat().st_mtime
        except OSError:
            m = 0
        return (not FIRST.match(Path(rel).name), -m)
    return sorted(picked, key=order)[:MAX_FILES]


def read_note(vault: Path, rel: str, most: int) -> str:
    p = (vault / rel).resolve()
    if vault.resolve() not in p.parents or p.suffix != ".md":
        return ""
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    text = re.sub(r"\A---\n.*?\n---\n", "", text, flags=re.S)  # front matter
    if len(text) > most:  # the start says what it is, the end what happened last
        text = text[:most * 2 // 3] + "\n…\n" + text[-most // 3:]
    return text.strip()


def daily_lines(vault: Path, daily_dir: str | None, project: str, today: dt.date, days: int = DAYS) -> list[str]:
    if not daily_dir:
        return []
    key, out = project.lower(), []
    for k in range(days):
        d = today - dt.timedelta(days=k)
        p = vault / daily_dir / f"{d.isoformat()}.md"
        try:
            lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        out += [f"{d.isoformat()}: {l.strip()}" for l in lines if key in l.lower()][:6]
    return out[:40]


# ---------- the rest of the context ----------

def week_view(items: dict, tasks: list[dict], today: dt.date, days: int = DAYS) -> list[str]:
    """One line per day: busy times from the calendar, and how much is already due that day."""
    out = []
    for k in range(days):
        d = today + dt.timedelta(days=k)
        evs = []
        for e in obsidian.events_on(items, d):
            if e.get("all_day"):
                evs.append(f'all day "{e["title"][:40]}"')
            else:
                s, t = util.parse_ts(e.get("start")), util.parse_ts(e.get("end"))
                evs.append(f'{s.astimezone():%H:%M}-{t.astimezone():%H:%M} "{e["title"][:40]}"' if s and t else f'"{e["title"][:40]}"')
        due = [t for t in tasks if not t["done"] and t.get("due") == d.isoformat()]
        mins = sum(t.get("est") or 30 for t in due)
        out.append(f"{d.isoformat()} {d:%a}: " + ("busy " + "; ".join(evs) if evs else "no meetings")
                   + (f"; {len(due)} tasks due (~{mins} min)" if due else ""))
    return out


def context(cfg: dict, project: str, tasks: list[dict], sections: list[str], items: dict, notes: list[str],
            budget: int, today: dt.date) -> tuple[str, list[dict]]:
    """The text the AI gets, and the notes actually sent [{path, chars}]."""
    vault = Path(cfg["vault"])
    mine = [t for t in tasks if t.get("area") == project]
    open_ = [t for t in mine if not t["done"]]
    done = sorted((t for t in mine if t["done"]), key=lambda t: t.get("done_at") or "", reverse=True)[:15]
    tl = lambda t: (f"- {t['title']}" + (f" [{t['section']}]" if t.get("section") else "")  # noqa: E731
                    + (f" due {t['due']}" if t.get("due") else "") + (f" ~{t['est']}m" if t.get("est") else "")
                    + (" (in progress)" if t.get("status") == "doing" else ""))
    wh, br = cfg.get("work_hours") or ["09:00", "18:00"], cfg.get("breaks") or []
    parts = [f"Today: {today.isoformat()} ({today:%A})",
             f"Work hours: {'-'.join(wh)}; breaks: {', '.join('-'.join(b) for b in br) or 'none'}",
             f"\nProject: {project}", f"Sections: {json.dumps(sections, ensure_ascii=False)}",
             "Open tasks:", *([tl(t) for t in open_[:60]] or ["(none)"]),
             "Done recently:", *([f"- {t['title']} (done {t.get('done_at') or '?'})" for t in done] or ["(none)"]),
             "\nNext two weeks:", *week_view(items, tasks, today)]
    sent, left = [], budget
    for rel in notes:
        if left < 500:
            break
        text = read_note(vault, rel, min(PER_FILE, left))
        if not text:
            continue
        parts += [f"\n=== Note: {rel} ===", text]
        sent.append({"path": rel, "chars": len(text)})
        left -= len(text)
    dl = daily_lines(vault, cfg.get("daily_dir"), project, today)
    if dl:
        parts += ["\n=== Daily log lines mentioning the project ===", *dl]
    return "\n".join(parts), sent


# ---------- the conversation (this PC only) ----------

def _file(cfg: dict, project: str) -> Path:
    h = hashlib.sha1(f"{cfg.get('vault')}\n{project}".encode()).hexdigest()[:16]
    return config.state_dir() / "projchat" / f"{h}.json"


def load(cfg: dict, project: str) -> dict:
    return util.read_json(_file(cfg, project), {}) or {}


def save(cfg: dict, project: str, d: dict):
    p = _file(cfg, project)
    p.parent.mkdir(parents=True, exist_ok=True)
    util.write_json(p, d)


def transcript(msgs: list[dict], text: str) -> str:
    lines = []
    for m in msgs[-MAX_TURNS:]:
        if m["role"] == "user":
            lines.append(f"Person: {m['text']}")
        else:
            bits = [m.get("text") or ""]
            if m.get("next"):
                bits.append("(suggested next: " + "; ".join(x["title"] for x in m["next"]) + ")")
            if m.get("plan"):
                bits.append("(plan given: " + "; ".join(f"{x['date']} {x['title']}" for x in m["plan"]) + ")")
            lines.append("You: " + " ".join(b for b in bits if b))
    lines.append(f"Person (now): {text}")
    return "\n".join(lines)


def validate(data, sections: list[str], today: dt.date) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("reply"), str):
        raise AIError("bad_output", "reply")
    nxt = []
    for x in (data.get("next") or [])[:5]:
        if isinstance(x, dict) and isinstance(x.get("title"), str) and x["title"].strip():
            nxt.append({"title": " ".join(x["title"].split())[:160], "why": str(x.get("why") or "")[:300],
                        "source": str(x.get("source") or "")[:200]})
    plan = []
    for x in (data.get("plan") or [])[:30]:
        if not isinstance(x, dict) or not isinstance(x.get("title"), str) or not x["title"].strip():
            continue
        try:
            d = dt.date.fromisoformat(str(x.get("date") or ""))
            d = max(d, today)
        except ValueError:
            d = None
        m = x.get("minutes")
        m = min(max(m, 5), 240) if isinstance(m, int) and not isinstance(m, bool) else 30
        tm = x.get("time") if isinstance(x.get("time"), str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", x["time"]) else None
        sec = x.get("section") if x.get("section") in sections else None
        plan.append({"title": " ".join(x["title"].split())[:200], "minutes": m, "date": d.isoformat() if d else None,
                     "time": tm, "section": sec})
    return {"text": data["reply"].strip()[:2000], "next": nxt, "plan": plan,
            "plan_note": str(data.get("plan_note") or "")[:300]}


def provider(cfg: dict) -> str | None:
    """claude first on the desktop (long notes are fine there), else the one picked for breakdowns."""
    if breakdown.cli_status(cfg)["found"]:
        return "claude"
    return breakdown.provider(cfg)


def ask(cfg: dict, name: str, ctx: str, msgs: list[dict], text: str, sections: list[str], today: dt.date) -> dict:
    user = ctx + "\n\n=== Conversation ===\n" + transcript(msgs, text)
    try:
        raw = breakdown.ASK[name](cfg, SYSTEM, user, schema())
        data = claude.json_block(raw)
    except (claude.ClaudeError, ValueError) as e:
        raise AIError("bad_output", str(e)[:120]) from None
    return validate(data, sections, today)


def send(cfg: dict, project: str, text: str, tasks: list[dict], sections: list[str], items: dict,
         today: dt.date | None = None, name: str | None = None) -> dict:
    """One turn. Returns the stored conversation plus the notes that were sent."""
    today = today or util.now().date()
    name = name or provider(cfg)
    if not name:
        raise AIError("no_provider")
    d = load(cfg, project)
    notes = d.get("notes") if isinstance(d.get("notes"), list) else find_notes(Path(cfg["vault"]), project, cfg.get("todo_note") or "TODO.md")
    ctx, sent = context(cfg, project, tasks, sections, items, notes, BUDGET.get(name, DEFAULT_BUDGET), today)
    msgs = d.get("messages") or []
    ans = ask(cfg, name, ctx, msgs, text, sections, today)
    msgs += [{"role": "user", "text": text, "at": util.iso()}, {"role": "ai", "by": name, "at": util.iso(), **ans}]
    d.update(messages=msgs[-2 * MAX_TURNS:], sent=sent)
    save(cfg, project, d)
    return {**d, "by": name}


def view(cfg: dict, project: str) -> dict:
    d = load(cfg, project)
    notes = d.get("notes") if isinstance(d.get("notes"), list) else find_notes(Path(cfg["vault"]), project, cfg.get("todo_note") or "TODO.md")
    return {"messages": d.get("messages") or [], "notes": notes, "custom": isinstance(d.get("notes"), list),
            "sent": d.get("sent") or [], "provider": provider(cfg)}


def set_notes(cfg: dict, project: str, notes: list[str] | None):
    d = load(cfg, project)
    vault = Path(cfg["vault"]).resolve()
    if notes is None:
        d.pop("notes", None)
    else:
        ok = []
        for rel in notes[:20]:
            p = (vault / str(rel).strip().lstrip("/")).resolve()
            if vault in p.parents and p.suffix == ".md" and p.is_file():
                ok.append(p.relative_to(vault).as_posix())
        d["notes"] = ok
    save(cfg, project, d)


def reset(cfg: dict, project: str):
    d = load(cfg, project)
    d.pop("messages", None)
    d.pop("sent", None)
    save(cfg, project, d)
