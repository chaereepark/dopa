"""Brain dump -> tasks. A rough note ("금요일까지 슬램 리포트, 엄마 생일선물") becomes separate tasks with a project
and due date picked, shown for review before anything is added. AI when a provider runs here; otherwise split by
lines, commas and bullets and read each piece with todo.parse_quick."""
import datetime as dt
import json
import re

from . import breakdown, claude, todo, util
from .ai import AIError

MAX_TASKS, MAX_TEXT = 15, 4000

SYSTEM = """You turn a person's rough, hurried note into a clean task list. The person has ADHD and many projects; \
they wrote this fast and expect you to file it.

- One task per separate thing to do. Do not merge different things; do not split one thing into steps.
- title: short and concrete, in the language of the note, keeping the person's own words for names. No dates, \
times or project names in the title once they are in their own fields.
- project: copy one name exactly from the project list when the task clearly belongs to it, else "".
- due: YYYY-MM-DD when the note gives or implies a date (today, tomorrow, Friday, next week = its Monday, \
"by the 12th"), counted from Today below, else "".
- time: HH:MM (24 h) only when the note gives a time, else "".
- priority: "high" only when the note says urgent / ASAP / 급함 or similar, else "".
- minutes: an estimate only when the note gives one, else 0.
- note: one short sentence about anything you guessed, or ""."""


def schema() -> dict:
    s = {"type": "string"}
    task = {"type": "object", "additionalProperties": False,
            "required": ["title", "project", "due", "time", "priority", "minutes"],
            "properties": {"title": s, "project": s, "due": s, "time": s, "priority": {"type": "string", "enum": ["high", ""]},
                           "minutes": {"type": "integer"}}}
    return {"type": "object", "additionalProperties": False, "required": ["tasks", "note"],
            "properties": {"tasks": {"type": "array", "items": task}, "note": s}}


def user_text(text: str, areas: list[str], today: dt.date) -> str:
    return (f"Today: {today.isoformat()} ({today.strftime('%A')})\n"
            f"Projects: {json.dumps(areas, ensure_ascii=False)}\n\nNote:\n{text}")


def _pick(name: str, areas: list[str]) -> str | None:
    n = (name or "").strip().lower()
    return next((a for a in areas if a.lower() == n), None) if n else None


def validate(data, areas: list[str], today: dt.date) -> dict:
    """The model's JSON, cleaned: unknown projects and bad dates dropped rather than failing the whole note."""
    if not isinstance(data, dict) or not isinstance(data.get("tasks"), list):
        raise AIError("bad_output", "tasks")
    out = []
    for t in data["tasks"][:MAX_TASKS]:
        if not isinstance(t, dict) or not isinstance(t.get("title"), str) or not t["title"].strip():
            continue
        due = t.get("due") if isinstance(t.get("due"), str) else ""
        try:
            due = dt.date.fromisoformat(due).isoformat() if due and dt.date.fromisoformat(due) >= today - dt.timedelta(days=1) else None
        except ValueError:
            due = None
        tm = t.get("time") if isinstance(t.get("time"), str) and re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t.get("time") or "") else None
        m = t.get("minutes")
        out.append({"title": " ".join(t["title"].split())[:200], "area": _pick(t.get("project"), areas), "due": due,
                    "time": tm, "priority": "high" if t.get("priority") == "high" else None,
                    "est": m if isinstance(m, int) and not isinstance(m, bool) and 0 < m <= 600 else None})
    if not out:
        raise AIError("bad_output", "no tasks")
    note = data.get("note")
    return {"tasks": out, "note": " ".join(note.split())[:300] if isinstance(note, str) else ""}


BULLET = re.compile(r"^\s*(?:[-*•·▪︎]|\d+[.)]|\[ ?\])\s*")


def split_local(text: str, areas: list[str], today: dt.date | None = None) -> list[dict]:
    """No AI: one task per line, comma, semicolon or bullet; each piece read like the add bar reads one line."""
    pieces = []
    for line in text.splitlines():
        line = BULLET.sub("", line)
        pieces += [p.strip() for p in re.split(r"\s*[,;，、]\s*|\s+/\s+", line)]
    out = []
    for p in pieces:
        if len(p) < 2:
            continue
        q = todo.parse_quick(p, areas, today)
        title = q["text"] or p
        out.append({"title": title[:200], "area": q["area"], "due": q["due"], "time": q["time"],
                    "priority": q["priority"], "est": q["est"]})
    return out[:MAX_TASKS]


def run(cfg: dict, text: str, areas: list[str], name: str | None, today: dt.date | None = None) -> dict:
    """{tasks, note, by}. by is the provider, or None when it was split locally (no provider, or it failed:
    then `error` says why, so the preview can say so and still offer the local split)."""
    today = today or util.now().date()
    text = text.strip()[:MAX_TEXT]
    if not text:
        raise ValueError("empty")
    if name:
        try:
            raw = breakdown.ASK[name](cfg, SYSTEM, user_text(text, areas, today), schema())
            data = claude.json_block(raw)
            return {**validate(data, areas, today), "by": name}
        except AIError as e:
            err = breakdown.message(e)
        except (claude.ClaudeError, ValueError) as e:
            err = str(e)[:120]
        return {"tasks": split_local(text, areas, today), "note": "", "by": None, "error": err}
    return {"tasks": split_local(text, areas, today), "note": "", "by": None}
