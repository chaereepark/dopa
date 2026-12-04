"""What to do now: one urgency score across sources (Taskwarrior-style), the day's plan, and fitting it into free time.

The plan lives in state.json (shared by both PCs); its time slots go into the daily note's schedule block.
"""
import datetime as dt
import platform

from . import todo, util
from .i18n import t as _t

PRIO = {"high": 6.0, "mid": 3.9, "low": 1.8}


def _due_score(due: str | None, today: dt.date) -> tuple[float, str]:
    if not due:
        return 0.0, ""
    d = (dt.date.fromisoformat(due[:10]) - today).days
    if d < 0:  # long overdue is usually stale, not the most urgent thing today
        return (12 + -d * 0.5, _t("overdue", n=-d)) if d >= -7 else (7, _t("overdue_old", n=-d))
    return ({0: (10, _t("due_today")), 1: (8, _t("due_tomorrow"))}.get(d)
            or ((6, f"D-{d}") if d <= 3 else (3, f"D-{d}") if d <= 7 else (1, f"D-{d}")))


def score_todo(t: dict, today: dt.date) -> tuple[float, list[str]]:
    s, why = _due_score(t.get("due"), today)
    reasons = [why] if why else []
    if t.get("priority"):
        s += PRIO[t["priority"]]
        reasons.append({"high": _t("prio_high"), "mid": _t("prio_mid"), "low": ""}[t["priority"]])
    if t.get("status") == "doing":
        s += 4
        reasons.append(_t("doing"))
    return s, [r for r in reasons if r]


def score_item(it: dict, now: dt.datetime) -> tuple[float, list[str]] | None:
    m, src, today = it.get("meta") or {}, it["source"], now.date()
    if m.get("waiting"):  # the ball is with someone else: listed under Waiting, not ranked
        return None
    age_h = (now - t).total_seconds() / 3600 if (t := util.parse_ts(it.get("when"))) else 0
    if src == "github":
        if m.get("role") == "review":
            base = 6 if m.get("direct") else 3
            return base + min(age_h / 48, 3), [_t("review_direct") if m.get("direct") else _t("review_team"),
                                               _t("days", n=int(age_h // 24)) if age_h >= 24 else ""]
        if m.get("ci") == "fail":
            return 7, [_t("ci_fail")]
        if m.get("state") == "CHANGES_REQUESTED":
            return 6, [_t("changes_got")]
        if m.get("threads_open"):
            return 4, [_t("comments", n=m["threads_open"])]
        if m.get("state") == "APPROVED":
            return 5, [_t("approved_wait")]
        return 1, []
    if src == "jira":
        s, why = _due_score(it.get("due"), today)
        s *= 0.8
        if m.get("category") == "indeterminate":
            s += 3
            why = (why + " · " if why else "") + _t("doing")
        return (s, [why]) if s > 0 else None
    if src in ("gmail", "slack"):
        s = 5 + min(age_h / 24, 4) + (1 if m.get("dm") else 0)
        return s, [_t("reply_wait") + (_t("reply_d", n=int(age_h // 24)) if age_h >= 24 else _t("reply_h", n=int(age_h)))]
    if src == "projects":
        return 1, [_t("proj_open")]
    return None


def snoozed(it: dict, today: dt.date) -> bool:
    return bool(it.get("snoozed_until")) and it["snoozed_until"] > today.isoformat()


def candidates(st: dict, todos: list[dict], now: dt.datetime | None = None) -> list[dict]:
    """Every open thing across sources, highest urgency first."""
    now = now or util.now()
    today = now.date()
    out = []
    for t in todos:
        if t["done"] or t.get("someday") or t.get("park") or t.get("waiting") or todo.hidden(t, today):
            continue
        s, why = score_todo(t, today)
        out.append({"ref": t["id"], "kind": "todo", "source": "todo", "title": t["title"], "url": None,
                    "due": t.get("due"), "time": t.get("time"), "est": t.get("est"), "score": round(s, 2),
                    "why": why})
    for it in st["items"].values():
        if it["status"] != "open" or snoozed(it, today) or it["source"] in ("calendar", "running"):
            continue
        r = score_item(it, now)
        if not r:
            continue
        m = it.get("meta") or {}
        title = f"{m['key']} {it['title']}" if it["source"] == "jira" else \
            f"#{m.get('number')} {it['title']}" if it["source"] == "github" else it["title"]
        out.append({"ref": it["id"], "kind": "item", "source": it["source"], "title": title, "url": it.get("url"),
                    "due": it.get("due"), "time": None, "est": None, "score": round(r[0], 2),
                    "why": [w for w in r[1] if w]})
    out.sort(key=lambda c: (-c["score"], c["due"] or "9999", c["title"]))
    return out


# ---------- the day's plan ----------

def _hm(s: str) -> int:
    h, m = s.split(":")
    return int(h) * 60 + int(m)


def _fmt(mins: int) -> str:
    return f"{mins // 60:02d}:{mins % 60:02d}"


def busy_ranges(events: list[dict], tz=None) -> list[tuple[int, int]]:
    """Minutes since midnight in `tz` (the plan's clock; default: this PC's zone)."""
    out = []
    for e in events:
        if e.get("all_day") or e.get("status") == "declined":
            continue
        s, t = util.parse_ts(e.get("start")), util.parse_ts(e.get("end"))
        if s and t:
            s, t = s.astimezone(tz), t.astimezone(tz)
            out.append((s.hour * 60 + s.minute, t.hour * 60 + t.minute if t.date() == s.date() else 24 * 60))
    return sorted(out)


def timebox(entries: list[dict], events: list[dict], *, work_hours=("09:30", "18:30"), breaks=(("12:00", "13:00"),),
            now: dt.datetime | None = None, day: dt.date | None = None, default_est: int = 30) -> list[dict]:
    """Give each entry a start / end inside free time. Entries with a fixed time keep it; the rest go in order
    into the first gap that fits. Entries that do not fit stay without a slot."""
    day = day or (now or util.now()).date()
    busy = busy_ranges(events, now.tzinfo if now else None) + [(_hm(a), _hm(b)) for a, b in breaks]
    lo, hi = _hm(work_hours[0]), _hm(work_hours[1])
    if now and now.date() == day:
        lo = max(lo, -(-(now.hour * 60 + now.minute) // 15) * 15)
    out = [dict(e) for e in entries]
    for e in out:
        e.pop("start", None)
        e.pop("end", None)
        if e.get("time"):
            s = _hm(e["time"])
            e["start"], e["end"] = _fmt(s), _fmt(s + (e.get("est") or default_est))
            busy.append((s, s + (e.get("est") or default_est)))
    for e in out:
        if e.get("start") or e.get("done"):
            continue
        need = e.get("est") or default_est
        t = lo
        for a, b in sorted(busy):
            if b <= t:
                continue
            if a - t >= need:
                break
            t = max(t, b)
        if t + need <= hi:
            e["start"], e["end"] = _fmt(t), _fmt(t + need)
            busy.append((t, t + need))
    return out


def plan_lines(entries: list[dict]) -> list[tuple[str, str]]:
    """(start, line) for the daily note: Day Planner reads `- [ ] HH:MM - HH:MM text`."""
    return [(e["start"], f"- [{'x' if e.get('done') else ' '}] {e['start']} - {e['end']} 📝 {e['title']}")
            for e in entries if e.get("start")]


def set_plan(st: dict, day: dt.date, entries: list[dict]):
    st.setdefault("plan", {})[day.isoformat()] = {"at": util.iso(), "by": platform.node(), "entries": entries}


def get_plan(st: dict, day: dt.date) -> list[dict]:
    return ((st.get("plan") or {}).get(day.isoformat()) or {}).get("entries") or []


def mark_done(entries: list[dict], st: dict, tasks_all: list[dict], day: dt.date) -> list[dict]:
    """Which planned entries are finished now: todo ticked today (matched by id or title), item closed."""
    done_titles = {t["title"] for t in tasks_all if t["done"] and t.get("done_at") == day.isoformat()}
    open_ids = {t["id"] for t in tasks_all if not t["done"]}
    for e in entries:
        if e["kind"] == "todo":
            e["done"] = e["title"] in done_titles or (e["ref"] not in open_ids and
                                                       not any(t["title"] == e["title"] for t in tasks_all if not t["done"]))
        else:
            it = st["items"].get(e["ref"])
            e["done"] = not it or it["status"] != "open"
    return entries


def prune_plans(st: dict, keep_days: int = 35, today: dt.date | None = None):
    cut = ((today or util.now().date()) - dt.timedelta(days=keep_days)).isoformat()
    for k in [k for k in (st.get("plan") or {}) if k < cut]:
        del st["plan"][k]
