"""Fold one source's fresh fetch into state items, following each source's lifecycle rules.

Only called for sources fetched successfully this run, so a failed source never closes anything.
"""
import datetime as dt

from . import util

AUTO_DONE = {"jira", "github"}            # gone from source -> done (auto); back again -> reopened
DISMISSABLE = {"gmail", "slack", "projects"}  # checkbox -> dismissed; gone from source -> deleted
COPY = ("title", "url", "due", "when", "meta", "start", "end", "all_day")


def _newer(item: dict, old: dict) -> bool:
    """A dismissed message thread came back with a message newer than the one dismissed."""
    a, b = util.parse_ts(item.get("when")), util.parse_ts(old.get("dismissed_when"))
    return bool(a and b and a > b)


def apply(items: dict, source: str, fresh: list[dict], now: dt.datetime | None = None) -> dict:
    """Mutates `items` (id -> item). Returns {"new": [...ids], "done": [...], "reopened": [...], "gone": [...]}."""
    now = now or util.now()
    ts = util.iso(now)
    ev = {"new": [], "done": [], "reopened": [], "gone": []}
    seen = set()
    for f in fresh:
        seen.add(f["id"])
        old = items.get(f["id"])
        if old is None:
            items[f["id"]] = {**{k: f.get(k) for k in COPY if k in f}, "id": f["id"], "source": source,
                              "status": "open", "first_seen": ts, "last_seen": ts,
                              "completed_at": None, "completed_by": None}
            ev["new"].append(f["id"])
            continue
        prev_meta = old.get("meta") or {}
        old.update({k: f[k] for k in COPY if k in f}, last_seen=ts)
        if source == "github" and (old.get("meta") or {}).get("merge") == "UNKNOWN" and prev_meta.get("merge"):
            old["meta"]["merge"] = prev_meta["merge"]  # GitHub says UNKNOWN while recomputing; keep last known
        if old["status"] == "done" and old.get("completed_by") == "auto" and source != "calendar":
            old.update(status="open", completed_at=None, completed_by=None)
            ev["reopened"].append(f["id"])
        if old["status"] == "dismissed" and source in ("gmail", "slack") and _newer(f, old):
            old.update(status="open", dismissed_when=None)
            ev["reopened"].append(f["id"])

    for iid, it in list(items.items()):
        if it.get("source") != source or iid in seen:
            continue
        if source in AUTO_DONE:
            if it["status"] == "open":
                it.update(status="done", completed_at=ts, completed_by="auto")
                ev["done"].append(iid)
        elif source == "calendar":
            del items[iid]  # missing from the fetched window: cancelled or declined
            ev["gone"].append(iid)
        else:
            del items[iid]  # answered / read / checked off in the note / job ended
            ev["gone"].append(iid)

    if source == "calendar":  # events that ended are done; done stays done
        for iid, it in items.items():
            if it.get("source") == "calendar" and it["status"] == "open":
                end = util.parse_ts(it.get("end"))
                if end and end <= now:
                    it.update(status="done", completed_at=util.iso(end), completed_by="auto")
    return ev


def dismiss(items: dict, iid: str, now: dt.datetime | None = None) -> bool:
    """Checkbox on a message / project line: hide it until something newer arrives."""
    it = items.get(iid)
    if not it or it["status"] != "open":
        return False
    if it["source"] in DISMISSABLE:
        it.update(status="dismissed", dismissed_when=it.get("when"), completed_at=util.iso(now))
    else:
        it.update(status="done", completed_at=util.iso(now), completed_by="me")
    return True


def undismiss(items: dict, iid: str) -> bool:
    it = items.get(iid)
    if not it or it["status"] == "open" or it.get("completed_by") == "auto":
        return False
    it.update(status="open", completed_at=None, completed_by=None, dismissed_when=None)
    return True


def prune(items: dict, keep_days: int, now: dt.datetime | None = None):
    """Drop done items older than keep_days (history), and calendar events that ended before the window."""
    now = now or util.now()
    for iid, it in list(items.items()):
        if it["status"] == "done":
            t = util.parse_ts(it.get("completed_at"))
            if t and (now - t).days >= keep_days:
                del items[iid]


def snooze(items: dict, iid: str, until: str | None, now: dt.datetime | None = None) -> bool:
    """Hide an open item until `until` (YYYY-MM-DD); None shows it again."""
    it = items.get(iid)
    if not it:
        return False
    it.update(snoozed_until=until, snoozed_at=util.iso(now))
    return True
