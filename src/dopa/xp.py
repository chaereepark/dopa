"""Day types and experience points for the evening wrap-up. Nothing is ever taken away: a rest day earns points
too, and a missed day only pauses the streak (weekends do not break it).

state.json "xp": {"YYYY-MM-DD": {"type", "points", "done", "at"}}, shared between devices (newer `at` per day).
state.json "promises": {"YYYY-MM-DD": {"id", "title", "kept", "at"}}: the task picked at the wrap-up to start that day with;
keeping it adds PROMISE points.
"""
import math
import datetime as dt

from . import util

TYPES = {"fire": 40, "steady": 25, "step": 15, "rest": 10, "tough": 30}  # base points, in display order
TASK, ITEM, EXTRA_MAX = 5, 2, 30
STREAK, STREAK_MAX = 2, 20
PROMISE = 10
FOCUS_STEP = 25  # focus minutes that make a day with nothing done a step, not a rest
STAGES = (1, 3, 5, 8, 12)  # buddy growth: the level each look starts at


def meeting_minutes(items: dict, day: dt.date) -> int:
    mins = 0
    for e in items.values():
        if e.get("source") != "calendar" or e.get("all_day"):
            continue
        s, t = util.parse_ts(e.get("start")), util.parse_ts(e.get("end"))
        if s and t and s.astimezone().date() == day:
            mins += max(0, int((t - s).total_seconds() // 60))
    return mins


def suggest(done: int, plan_done: int, plan_total: int, meeting_min: int, moved: int, focus_min: int = 0) -> str:
    """The day type Dopa proposes; the person can pick another. A focus session of 25 min or more is a step even with nothing done."""
    if done >= 5 or (plan_total and plan_done / plan_total >= 0.8 and done):
        return "fire"
    if done and (meeting_min >= 240 or moved >= 3):
        return "tough"
    if done >= 2:
        return "steady"
    return "step" if done == 1 or focus_min >= FOCUS_STEP else "rest"


def next_workday(d: dt.date) -> dt.date:
    d += dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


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


def stage(lv: int) -> int:
    return sum(1 for s in STAGES[1:] if lv >= s)


def goal(rem: int, wrapped: bool) -> int | None:
    """Tasks still to finish today to reach the next level with a wrap-up (steady day); None when out of today's reach."""
    if wrapped:
        return None
    left = rem - TYPES["steady"]
    n = max(0, math.ceil(left / TASK))
    return n if n * TASK <= EXTRA_MAX else None


def status(log: dict, day: dt.date, promises: dict | None = None) -> dict:
    total = sum(int(v.get("points") or 0) for v in log.values() if isinstance(v, dict))
    total += PROMISE * sum(1 for v in (promises or {}).values() if isinstance(v, dict) and v.get("kept"))
    lv = level(total)
    wrapped = day.isoformat() in log
    return {**lv, "stage": stage(lv["level"]), "streak": streak(log, day) + (1 if wrapped else 0), "today": log.get(day.isoformat()),
            "goal": goal(lv["need"] - lv["into"], wrapped), "next_stage": next((s for s in STAGES if s > lv["level"]), None)}


def promise(st: dict, day: dt.date, task: dict | None) -> str | None:
    """Set (or clear, task=None) the task to start the next working day with. Returns that day."""
    nd = next_workday(day).isoformat()
    ps = st.setdefault("promises", {})
    if task and task.get("id"):
        ps[nd] = {"id": str(task["id"]), "title": str(task.get("title") or "")[:200], "kept": False, "at": util.iso()}
    else:
        ps.pop(nd, None)
    return nd


def keep(st: dict, day: dt.date, task_id: str) -> bool:
    """Mark today's promise kept when its task is done."""
    p = (st.get("promises") or {}).get(day.isoformat())
    if not p or p.get("kept") or p.get("id") != task_id:
        return False
    p.update(kept=True, at=util.iso())
    return True


def breakdown(log: dict, day: dt.date, kind: str, points_total: int) -> dict:
    """What the day's points are made of, for the reward sheet (call after record: the streak counts days before `day`)."""
    base, st = TYPES[kind], min(STREAK_MAX, STREAK * streak(log, day))
    return {"base": base, "work": max(0, points_total - base - st), "streak": st}


def record(st: dict, day: dt.date, kind: str, todos: int, items: int) -> dict:
    """Write (or rewrite) the day's entry; a second wrap-up the same day replaces the first, it does not add."""
    if kind not in TYPES:
        raise ValueError(f"unknown day type {kind!r}")
    log = st.setdefault("xp", {})
    e = {"type": kind, "points": points(kind, todos, items, streak(log, day)), "done": todos + items, "at": util.iso()}
    log[day.isoformat()] = e
    return e
