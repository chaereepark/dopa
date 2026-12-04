"""Calendar events from the first of this month to the first of the month after next."""
import datetime as dt

from .. import claude, i18n

TOOL = "mcp__claude_ai_Google_Calendar__list_events"


def window(today: dt.date | None = None) -> tuple[str, str]:
    t = today or dt.date.today()
    start = t.replace(day=1)
    m = start.month + 2
    end = dt.date(start.year + (m - 1) // 12, (m - 1) % 12 + 1, 1)
    return f"{start}T00:00:00", f"{end}T00:00:00"


def to_item(e: dict) -> dict | None:
    if e.get("status") == "cancelled" or e.get("eventType") in ("workingLocation",):
        return None
    if any(a.get("self") and a.get("responseStatus") == "declined" for a in e.get("attendees") or []):
        return None
    s, en = e.get("start") or {}, e.get("end") or {}
    all_day = "date" in s and "dateTime" not in s
    start, end = (s.get("date"), en.get("date")) if all_day else (s.get("dateTime"), en.get("dateTime"))
    if not start:
        return None
    return {"id": f"cal-{e['id']}", "source": "calendar", "title": (e.get("summary") or i18n.t("untitled")).strip(),
            "url": e.get("htmlLink"), "due": None, "when": start, "start": start, "end": end, "all_day": all_day,
            "meta": {"location": e.get("location"), "meet": e.get("conferenceUrl"),
                     "response": next((a.get("responseStatus") for a in e.get("attendees") or [] if a.get("self")),
                                      None)}}


def parse(results) -> list[dict]:
    out = {}
    for _inp, data in results:
        for e in data.get("events") or []:
            if (it := to_item(e)):
                out[it["id"]] = it
    return list(out.values())


def fetch(cfg: dict, ctx=None) -> list[dict]:
    a, b = window()
    prompt = (f'Call list_events with orderBy "startTime", startTime "{a}", endTime "{b}", pageSize 250. '
              f'If the result has a nextPageToken, call it again with pageToken set to it, until there is none. '
              f'Then reply "done".')
    run = claude.run_tools(cfg, prompt, [TOOL])
    if ctx is not None:
        ctx.update(cost_usd=run.cost_usd, calls=sum(1 for c in run.calls if c[0] == TOOL))
    res = claude.results(run, TOOL)
    if not res:
        raise RuntimeError("list_events was not called")
    return parse(res)
