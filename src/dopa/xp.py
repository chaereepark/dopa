"""Day types and experience points for the evening wrap-up. Nothing is ever taken away: a rest day earns points
too, and a missed day only pauses the streak (weekends do not break it).

state.json "xp": {"YYYY-MM-DD": {"type", "points", "done", "at"}}, shared between devices (newer `at` per day).
"""
import datetime as dt

from . import util

TYPES = {"fire": 40, "steady": 25, "step": 15, "rest": 10, "tough": 30}  # base points, in display order
TASK, ITEM, EXTRA_MAX = 5, 2, 30
STREAK, STREAK_MAX = 2, 20


def meeting_minutes(items: dict, day: dt.date) -> int:
    mins = 0
    for e in items.values():
        if e.get("source") != "calendar" or e.get("all_day"):
            continue
        s, t = util.parse_ts(e.get("start")), util.parse_ts(e.get("end"))
        if s and t and s.astimezone().date() == day:
            mins += max(0, int((t - s).total_seconds() // 60))
    return mins


def suggest(done: int, plan_done: int, plan_total: int, meeting_min: int, moved: int) -> str:
    """The day type Dopa proposes; the person can pick another."""
    if done >= 5 or (plan_total and plan_done / plan_total >= 0.8 and done):
        return "fire"
    if done and (meeting_min >= 240 or moved >= 3):
        return "tough"
    if done >= 2:
        return "steady"
    return "step" if done == 1 else "rest"


def _prev_workday(d: dt.date) -> dt.date:
    d -= dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def streak(log: dict, day: dt.date) -> int:
    """Wrap-ups in a row before `day`, counting working days only (a weekend wrap-up still counts, never breaks)."""
    n, d = 0, _prev_workday(day)
    while d.isoformat() in log:
        n += 1
        d = _prev_workday(d)
    return n


def points(kind: str, todos: int, items: int, streak_n: int) -> int:
    return TYPES[kind] + min(EXTRA_MAX, TASK * todos + ITEM * items) + min(STREAK_MAX, STREAK * streak_n)


def level(total: int) -> dict:
    """Level n -> n+1 costs 100 + 50 n."""
    lv, left = 1, total
    while left >= 100 + 50 * lv:
        left -= 100 + 50 * lv
        lv += 1
    return {"level": lv, "into": left, "need": 100 + 50 * lv, "total": total}


def status(log: dict, day: dt.date) -> dict:
    total = sum(int(v.get("points") or 0) for v in log.values() if isinstance(v, dict))
    return {**level(total), "streak": streak(log, day) + (1 if day.isoformat() in log else 0), "today": log.get(day.isoformat())}


def record(st: dict, day: dt.date, kind: str, todos: int, items: int) -> dict:
    """Write (or rewrite) the day's entry; a second wrap-up the same day replaces the first, it does not add."""
    if kind not in TYPES:
        raise ValueError(f"unknown day type {kind!r}")
    log = st.setdefault("xp", {})
    e = {"type": kind, "points": points(kind, todos, items, streak(log, day)), "done": todos + items, "at": util.iso()}
    log[day.isoformat()] = e
    return e
