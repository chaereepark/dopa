"""Looking back: the evening wrap-up, the weekly review, OKR progress and trend statistics.

Daily numbers are snapshotted into state.json per PC (st['stats'][date][host]) so trends survive item pruning.
"""
import collections
import datetime as dt
import platform
import re
import statistics
from pathlib import Path

from . import planner, timelog, todo, util, wiki
from .i18n import t as _t


def _d(s: str | None) -> dt.date | None:
    t = util.parse_ts(s) if s and len(s) > 10 else None
    return t.astimezone().date() if t else (dt.date.fromisoformat(s[:10]) if s else None)


def label(it: dict) -> str:
    m = it.get("meta") or {}
    return f"{m['key']} {it['title']}" if it["source"] == "jira" else \
        f"#{m.get('number')} {it['title']}" if it["source"] == "github" else it["title"]


# ---------- evening wrap-up ----------

def day_summary(st: dict, tasks_all: list[dict], day: dt.date) -> dict:
    k = day.isoformat()
    done_todos = [t for t in tasks_all if t["status"] == "done" and t.get("done_at") == k]
    done_items = [it for it in st["items"].values() if it["source"] not in ("calendar", "running")
                  and it["status"] in ("done", "dismissed") and _d(it.get("completed_at")) == day]
    plan = planner.mark_done([dict(e) for e in planner.get_plan(st, day)], st, tasks_all, day)
    open_ids = {t["id"]: t for t in tasks_all if not t["done"]}
    left = [e for e in plan if not e.get("done")]
    overdue = [t for t in open_ids.values() if t.get("due") and t["due"] <= k and not t.get("someday") and not t.get("park")
               and t["id"] not in {e["ref"] for e in left}]
    return {"day": k, "done_todos": [{"id": t["id"], "title": t["title"], "area": t.get("area")} for t in done_todos],
            "done_items": [{"id": it["id"], "source": it["source"], "title": label(it), "url": it.get("url"),
                            "by": it.get("completed_by") or "me"} for it in done_items],
            "plan": plan, "left": left,
            "overdue": [{"id": t["id"], "title": t["title"], "due": t["due"]} for t in overdue],
            "meetings": [e["title"] for e in st["items"].values() if e["source"] == "calendar" and not e.get("all_day")
                         and _d(e.get("start")) == day]}


def shutdown_lines(s: dict, moved: list[str], pages: dict | None = None) -> list[str]:
    """`pages`: {project: wiki page} (wiki.pages); a project with a page is written as a link to it."""
    L = [_t("sd_done", n=len(s["done_todos"]) + len(s["done_items"]))]
    L += [f"\t- ✅ {t['title']}" + (f" (project: {wiki.link(t['area'], pages or {})})" if t.get("area") else "")
          for t in s["done_todos"]]
    L += [f"\t- ✅ {i['title']} ({i['source']}{_t('auto') if i['by'] == 'auto' else ''})" for i in s["done_items"]]
    if s["plan"]:
        n = sum(1 for e in s["plan"] if e.get("done"))
        L.append(_t("sd_plan", n=n, total=len(s["plan"])))
    if moved:
        L.append(_t("sd_moved", n=len(moved)))
        L += [f"\t- ⏭ {m}" for m in moved]
    rest = [e["title"] for e in s["left"] if e["title"] not in moved]
    if rest:
        L.append(_t("sd_left", n=len(rest)))
        L += [f"\t- {r}" for r in rest]
    if s["meetings"]:
        L.append(_t("sd_meetings", n=len(s["meetings"])) + ", ".join(s["meetings"][:8]))
    return L


# ---------- weekly review ----------

def week_bounds(day: dt.date) -> tuple[dt.date, dt.date]:
    mon = day - dt.timedelta(days=day.weekday())
    return mon, mon + dt.timedelta(days=6)


def weekly(st: dict, tasks_all: list[dict], start: dt.date, end: dt.date) -> dict:
    a, b = start.isoformat(), end.isoformat()
    inside = lambda s: bool(s) and a <= s[:10] <= b  # noqa: E731
    done = [t for t in tasks_all if t["status"] == "done" and inside(t.get("done_at"))]
    new = [t for t in tasks_all if inside(t.get("created"))]
    slipped = [t for t in tasks_all if not t["done"] and t.get("due") and t["due"] <= b and not t.get("someday") and not t.get("park")]
    snoozed = [t for t in tasks_all if not t["done"] and t.get("start") and t["start"] > b]
    items_done, items_new = [], []
    for it in st["items"].values():
        if it["source"] in ("calendar", "running"):
            continue
        if it["status"] in ("done", "dismissed") and (d := _d(it.get("completed_at"))) and start <= d <= end:
            items_done.append(it)
        if (d := _d(it.get("first_seen"))) and start <= d <= end:
            items_new.append(it)
    # items are pruned after a week: daily snapshots keep the counts
    snap_done = sum(max((h.get("done_items") or 0) for h in per.values()) for day, per in (st.get("stats") or {}).items()
                    if a <= day <= b and per)
    meetings = [e for e in st["items"].values() if e["source"] == "calendar" and not e.get("all_day")
                and (d := _d(e.get("start"))) and start <= d <= end]
    mins = sum(max(0, (util.parse_ts(e["end"]) - util.parse_ts(e["start"])).total_seconds() / 60)
               for e in meetings if e.get("end") and e.get("start"))
    return {"start": a, "end": b,
            "done": [t["title"] for t in done], "done_items": [label(i) for i in items_done],
            "by_project": dict(collections.Counter(t["area"] for t in done if t.get("area")).most_common()),
            "done_items_count": max(len(items_done), snap_done),
            "new": [t["title"] for t in new], "new_items": len(items_new),
            "slipped": [{"title": t["title"], "due": t["due"]} for t in slipped],
            "snoozed": [{"title": t["title"], "start": t["start"]} for t in snoozed],
            "meetings": len(meetings), "meeting_hours": round(mins / 60, 1),
            "time": timelog.totals(st, start, end)}


def weekly_lines(w: dict, pages: dict | None = None) -> list[str]:
    L = [_t("wk_range", a=w["start"], b=w["end"]), _t("wk_done", n=len(w["done"]), m=w["done_items_count"])]
    if w.get("by_project"):
        L.append("- projects: " + ", ".join(f"{wiki.link(p, pages or {})} {n}" for p, n in w["by_project"].items()))
    L += [f"\t- ✅ {t}" for t in w["done"]]
    L += [f"\t- ✅ {t}" for t in w["done_items"][:20]]
    if w["slipped"]:
        L.append(_t("wk_slipped", n=len(w["slipped"])))
        L += [f"\t- ⚠️ {s['title']} (📅 {s['due']})" for s in w["slipped"]]
    if w["snoozed"]:
        L.append(_t("wk_snoozed", n=len(w["snoozed"])))
        L += [f"\t- ⏭ {s['title']} (🛫 {s['start']})" for s in w["snoozed"]]
    L.append(_t("wk_new", n=len(w["new"]), m=w["new_items"]))
    L.append(_t("wk_meet", n=w["meetings"], h=w["meeting_hours"]))
    if w["time"]:
        L.append(_t("wk_time"))
        L += [f"\t- {p}: {_t('wk_session')} {v['session'] / 60:.1f}h" + (f" · job {v['job'] / 60:.1f}h" if v["job"] else "")
              for p, v in list(w["time"].items())[:10]]
    return L


# ---------- statistics ----------

def snapshot(st: dict, tasks_all: list[dict], now: dt.datetime | None = None, reply_hours: list[float] | None = None):
    """Today's numbers for this PC (overwritten during the day; reply waits are appended)."""
    now = now or util.now()
    k = now.date().isoformat()
    rec = st.setdefault("stats", {}).setdefault(k, {}).setdefault(platform.node(), {})
    open_t = [t for t in tasks_all if not t["done"] and not t.get("someday") and not t.get("park")]
    rec.update(at=util.iso(now), open_todos=len(open_t),
               overdue=sum(1 for t in open_t if t.get("due") and t["due"] < k),
               replies_open=sum(1 for i in st["items"].values() if i["source"] in ("gmail", "slack") and i["status"] == "open"
                                and not (i.get("meta") or {}).get("waiting")),
               reviews_open=sum(1 for i in st["items"].values() if i["source"] == "github" and i["status"] == "open"
                                and (i.get("meta") or {}).get("role") == "review"),
               done_todos=sum(1 for t in tasks_all if t.get("done_at") == k and t["status"] == "done"),
               done_items=sum(1 for i in st["items"].values() if i["source"] not in ("calendar", "running")
                              and i["status"] in ("done", "dismissed") and _d(i.get("completed_at")) == now.date()))
    if reply_hours:
        rec["reply_hours"] = (rec.get("reply_hours") or []) + [round(h, 2) for h in reply_hours]
    cut = (now.date() - dt.timedelta(days=400)).isoformat()
    for d in [d for d in st["stats"] if d < cut]:
        del st["stats"][d]


def reply_waits(items: list[dict], now: dt.datetime | None = None) -> list[float]:
    """Hours from a message arriving to it leaving the board (answered, read or ticked)."""
    now = now or util.now()
    out = []
    for it in items:
        if it.get("source") in ("gmail", "slack") and not (it.get("meta") or {}).get("waiting") \
                and (t := util.parse_ts(it.get("when"))):
            out.append(max(0.0, (now - t).total_seconds() / 3600))
    return out


def trends(st: dict, tasks_all: list[dict], today: dt.date, weeks: int = 8) -> dict:
    mon = today - dt.timedelta(days=today.weekday())
    rows = []
    stats = st.get("stats") or {}
    for w in range(weeks - 1, -1, -1):
        a = mon - dt.timedelta(weeks=w)
        b = a + dt.timedelta(days=6)
        A, B = a.isoformat(), b.isoformat()
        days = {d: per for d, per in stats.items() if A <= d <= B and per}
        last = max(days) if days else None
        latest = max(days[last].values(), key=lambda r: r.get("at") or "") if last else {}
        waits = [h for per in days.values() for r in per.values() for h in r.get("reply_hours") or []]
        rows.append({"week": A, "label": f"{a.month}/{a.day}",
                     "done_todos": sum(1 for t in tasks_all if t["status"] == "done" and A <= (t.get("done_at") or "") <= B),
                     "done_items": sum(max((r.get("done_items") or 0) for r in per.values()) for per in days.values()),
                     "overdue": latest.get("overdue"), "open_todos": latest.get("open_todos"),
                     "reply_median_h": round(statistics.median(waits), 1) if waits else None,
                     "replies": len(waits)})
    return {"weeks": rows}


# ---------- OKR ----------

OKR_LINE = re.compile(r"^\s*(?:[-*]|#+)?\s*#?(o\d+(?:-kr\d+)?)\b[\s:：.-]*(.*)$", re.I)


def okr_labels(path: Path | None) -> dict:
    if not path or not path.exists():
        return {}
    out = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if (m := OKR_LINE.match(line)) and m.group(2).strip():
            out.setdefault(m.group(1).lower(), m.group(2).strip())
    return out


def okr_progress(tasks_all: list[dict], labels: dict) -> list[dict]:
    """Per tag: done / total tasks (cancelled left out). An objective `o1` also counts its KRs' tasks."""
    keys = set(labels)
    for t in tasks_all:
        for o in t.get("okr") or []:
            keys.add(o)
            keys.add(o.split("-")[0])
    out = []
    for k in sorted(keys, key=lambda s: [int(x) for x in re.findall(r"\d+", s)]):
        ts = [t for t in tasks_all if t["status"] != "cancelled" and any(o == k or o.startswith(k + "-") for o in t.get("okr") or [])]
        done = sum(1 for t in ts if t["status"] == "done")
        out.append({"key": k, "label": labels.get(k, ""), "kr": "-kr" in k, "done": done, "total": len(ts),
                    "open": [t["title"] for t in ts if not t["done"]][:8]})
    return out
