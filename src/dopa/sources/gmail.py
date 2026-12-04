"""Gmail threads that wait on me (someone else spoke last and I am in To/Cc) or are unread."""
import datetime as dt
import re

from .. import claude, i18n

TOOL = "mcp__claude_ai_Gmail__search_threads"


def msg_time(msg_id: str) -> str | None:
    """Gmail ids carry the receive time: the top bits are epoch milliseconds (the connector sends no date)."""
    try:
        return dt.datetime.fromtimestamp((int(msg_id, 16) >> 20) / 1000).astimezone().isoformat(timespec="seconds")
    except ValueError:
        return None


def _addr(s: str) -> str:
    m = re.search(r"<([^>]+)>", s or "")
    return (m.group(1) if m else s or "").strip().lower()


def to_item(th: dict, me: set, unread_ids: set) -> dict | None:
    msgs = th.get("messages") or []
    if not msgs:
        return None
    msgs = sorted(msgs, key=lambda m: int(m.get("id", "0"), 16))
    last = msgs[-1]
    rcpt = {_addr(a) for m in [last] for a in (m.get("toRecipients") or []) + (m.get("ccRecipients") or [])}
    reply = _addr(last.get("sender")) not in me and bool(rcpt & me)
    snippet = last.get("snippet") or ""
    if _addr(last.get("sender")) in me and rcpt - me and ("?" in snippet or "？" in snippet):  # I asked, no answer yet
        subject = next((m.get("subject") for m in msgs if m.get("subject")), i18n.t("untitled"))
        return {"id": f"mail-wait-{th['id']}", "source": "gmail", "title": subject,
                "url": th.get("viewUrl") or f"https://mail.google.com/mail/u/0/#inbox/{th['id']}",
                "due": None, "when": msg_time(last["id"]),
                "meta": {"from": ", ".join(sorted(rcpt - me))[:120], "snippet": snippet, "waiting": True,
                         "count": th.get("messageCount", len(msgs)), "last_id": last["id"]}}
    unread = th["id"] in unread_ids
    if not (reply or unread):
        return None
    subject = next((m.get("subject") for m in msgs if m.get("subject")), i18n.t("untitled"))
    return {"id": f"mail-{th['id']}", "source": "gmail", "title": subject,
            "url": th.get("viewUrl") or f"https://mail.google.com/mail/u/0/#inbox/{th['id']}",
            "due": None, "when": msg_time(last["id"]),
            "meta": {"from": last.get("sender"), "snippet": last.get("snippet"), "reply": reply, "unread": unread,
                     "count": th.get("messageCount", len(msgs)), "last_id": last["id"]}}


def parse(results, me: set) -> list[dict]:
    threads, unread = {}, set()
    for inp, data in results:
        ths = data.get("threads") or []
        if "is:unread" in (inp.get("query") or ""):
            unread |= {t["id"] for t in ths}
        else:
            for t in ths:
                threads[t["id"]] = t
    return [it for t in threads.values() if (it := to_item(t, me, unread))]


def fetch(cfg: dict, ctx=None) -> list[dict]:
    me = {e.lower() for e in cfg.get("my_emails") or []}
    if not me:
        raise RuntimeError("my_emails not set")
    q = cfg["gmail_query"]
    prompt = (f'Make exactly these two calls to search_threads, then reply "done":\n'
              f'1. query {q!r}, pageSize 50\n2. query {q + " is:unread"!r}, pageSize 50, view "THREAD_VIEW_IDS_ONLY"')
    run = claude.run_tools(cfg, prompt, [TOOL])
    if ctx is not None:
        ctx.update(cost_usd=run.cost_usd, calls=sum(1 for c in run.calls if c[0] == TOOL))
    res = claude.results(run, TOOL)
    if not any("is:unread" not in (i.get("query") or "") for i, _ in res):
        raise RuntimeError("search_threads was not called")
    return parse(res, me)
