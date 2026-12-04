"""Slack messages waiting on me: DMs and mentions from people (not bots) that I have not answered since."""
import datetime as dt
import re

from .. import claude, i18n

TOOL = "mcp__claude_ai_Slack__slack_search_public_and_private"
FIELD = re.compile(r"^(Channel|Participants|From|Time|Message_ts|Permalink|Reply count):\s*(.*)$")
CTX = re.compile(r"From: .*?\(ID: (\w+)\).*?Message_ts: ([\d.]+)")


def plain(text: str) -> str:
    """Slack mrkdwn to plain text: <@U1|Ann> -> @Ann, <url|label> -> label, <url> -> url, <#C1|ch> -> #ch."""
    text = re.sub(r"<@\w+\|([^>]+)>", r"@\1", text)
    text = re.sub(r"<@(\w+)>", r"@\1", text)
    text = re.sub(r"<#\w+\|([^>]*)>", r"#\1", text)
    text = re.sub(r"<!(here|channel|everyone)[^>]*>", r"@\1", text)
    text = re.sub(r"<(https?://[^|>]+)\|([^>]+)>", r"\2", text)
    text = re.sub(r"<(https?://[^>]+)>", r"\1", text)
    return text


def parse_results(md: str) -> list[dict]:
    """The connector answers in markdown; one dict per '### Result' block."""
    out = []
    for block in re.split(r"^### Result \d+ of \d+\s*$", md, flags=re.M)[1:]:
        m, text, ctx, mode = {}, [], [], None
        for line in block.splitlines():
            if line.startswith("---"):
                break
            f = FIELD.match(line)  # message text lines start with "> ", so they never match
            if f:
                m[f.group(1)] = f.group(2)
                mode = None
                continue
            if line.startswith("Text:"):
                mode = "text"
                rest = line[5:].strip()
                if rest:
                    text.append(rest)
                continue
            if line.startswith(("Context before:", "Context after:")):
                mode = "ctx"
                continue
            if mode == "text":
                text.append(re.sub(r"^> ?", "", line))
            elif mode == "ctx" and (c := CTX.search(line)):
                ctx.append((c.group(1), c.group(2)))
        if "Message_ts" not in m:
            continue
        ch = re.match(r"(.*?)\s*\(ID: (\w+)\)", m.get("Channel", ""))
        fr = re.match(r"(.*?)\s*\(ID: (\w+)\)\s*(\[BOT\])?", m.get("From", ""))
        link = re.search(r"\((https?://[^)]+)\)", m.get("Permalink", "").replace("\\/", "/"))
        url = link.group(1) if link else None
        th = re.search(r"thread_ts=([\d.]+)", url or "")
        name = fr.group(1).strip() if fr else ""
        out.append({"channel_name": ch.group(1) if ch else m.get("Channel"), "channel": ch.group(2) if ch else "",
                    "user": fr.group(2) if fr else "", "user_name": re.sub(r"\s*<[^>]*>", "", name),
                    "bot": bool(fr and fr.group(3)) or (fr and fr.group(2) == "U00"),
                    "ts": m["Message_ts"], "thread_ts": th.group(1) if th else None, "url": url,
                    "text": plain("\n".join(text).strip()), "context": ctx,
                    "dm": (ch.group(1) if ch else "").endswith("DM")})
    return out


def _conv(m: dict) -> tuple:
    return (m["channel"], None) if m["dm"] else (m["channel"], m["thread_ts"] or m["ts"])


def pending(msgs: list[dict], me: str) -> list[dict]:
    """Per conversation (DM, or channel thread), the newest message from a person that I posted nothing after."""
    mine = []  # (channel, thread or None, ts) of everything I posted
    for m in msgs:
        if m["user"] == me:
            mine.append((m["channel"], m["thread_ts"], float(m["ts"])))
        mine += [(m["channel"], m["thread_ts"], float(ts)) for uid, ts in m["context"] if uid == me]
    last = {}
    for m in msgs:
        if m["user"] != me and not m["bot"]:
            k = _conv(m)
            if k not in last or float(m["ts"]) > float(last[k]["ts"]):
                last[k] = m

    def answered(m):
        ch, th = _conv(m)
        return any(c == ch and ts > float(m["ts"]) and (m["dm"] or t in (None, th)) for c, t, ts in mine)

    return [m for m in last.values() if not answered(m)]


WAIT_AFTER_H = 2  # a question younger than this is not "waiting" yet


def asks(text: str) -> bool:
    return "?" in text or "？" in text


def waiting(msgs: list[dict], me: str, now: float | None = None) -> list[dict]:
    """Per conversation, my newest message when it asks something and no person has posted since."""
    now = now or dt.datetime.now().timestamp()
    newest = {}
    for m in msgs:
        if not m["bot"] and (k := _conv(m)) and (k not in newest or float(m["ts"]) > float(newest[k]["ts"])):
            newest[k] = m
    out = []
    for k, m in newest.items():
        if m["user"] != me or not asks(m["text"]) or now - float(m["ts"]) < WAIT_AFTER_H * 3600:
            continue
        later = [ts for x in msgs if _conv(x) == k for uid, ts in x["context"] if uid != me and float(ts) > float(m["ts"])]
        if not later:
            out.append(m)
    return out


def wait_item(m: dict) -> dict:
    it = to_item(m)
    ch, th = _conv(m)
    it["id"] = f"slack-wait-{ch}-{th or 'dm'}"
    it["meta"]["waiting"] = True
    it["meta"]["from"] = m["channel_name"]
    return it


def to_item(m: dict) -> dict:
    when = dt.datetime.fromtimestamp(float(m["ts"])).astimezone().isoformat(timespec="seconds")
    title = " ".join(re.sub(r"https?://\S+", "🔗", m["text"]).split())[:120] or i18n.t("no_text")
    ch, th = _conv(m)
    return {"id": f"slack-{ch}-{th or 'dm'}",
            "source": "slack", "title": title, "url": m["url"], "due": None, "when": when,
            "meta": {"from": m["user_name"], "channel": m["channel_name"], "dm": m["dm"], "ts": m["ts"],
                     "text": m["text"][:1000]}}


def fetch(cfg: dict, ctx=None) -> list[dict]:
    me = cfg.get("slack_user_id")
    if not me:
        raise RuntimeError("slack_user_id not set")
    since = (dt.date.today() - dt.timedelta(days=int(cfg.get("slack_days", 7)))).isoformat()
    prompt = ("Make these slack_search_public_and_private calls, each with sort \"timestamp\", limit 20, "
              "natural_language_query \"\". If a result's pagination info gives a next cursor, call the same search "
              "again with that cursor, at most 2 more pages per search. Then reply \"done\".\n"
              f'1. filters "after:{since}", channel_types "im,mpim"\n'
              f'2. keywords ["<@{me}>"], filters "after:{since}", channel_types "public_channel,private_channel"\n'
              f'3. filters "from:<@{me}> after:{since}"')
    run = claude.run_tools(cfg, prompt, [TOOL])
    if ctx is not None:
        ctx.update(cost_usd=run.cost_usd, calls=sum(1 for c in run.calls if c[0] == TOOL))
    res = claude.results(run, TOOL)
    if not res:
        raise RuntimeError("slack search was not called")
    msgs = {}
    for _inp, data in res:
        md = data.get("results") if isinstance(data, dict) else str(data)
        for m in parse_results(md or ""):
            msgs[(m["channel"], m["ts"])] = m
    msgs = list(msgs.values())
    return [to_item(m) for m in pending(msgs, me)] + [wait_item(m) for m in waiting(msgs, me)]
