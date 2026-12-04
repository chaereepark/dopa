"""Requests to me pulled out of new mail / Slack text. One model call, only when there is new text.

Suggestions never go into TODO.md on their own: the user adopts (or ignores) each one.
"""
import json

from . import claude, util

PROMPT = """You read work messages addressed to me and list concrete things *I* was asked to do.
Rules:
- Only explicit requests or commitments for me (review this, send that, answer by Friday). Skip FYI, thanks,
  newsletters, sales/cold outreach, recruiting spam, automated notices.
- Skip anything already covered by my TODO list or by earlier suggestions (same task in other words).
- text: short imperative task in the message's language ({mixed} if mixed), at most 80 characters.
- due: YYYY-MM-DD only if the message states or clearly implies a deadline (today is {today}), else null.
- area: one of {areas} that fits, else null.
- source: the id of the message it came from.
Answer with only a JSON array (possibly empty) of {{"text","due","area","source"}}.

My TODO list:
{todos}

Earlier suggestions:
{earlier}

New messages (JSON):
{messages}
"""


def new_texts(st: dict, items: list[dict]) -> list[dict]:
    """Messages (mail/Slack) not yet shown to the extractor, keyed by id + time so a new reply counts again."""
    out = []
    for it in items:
        if it["source"] not in ("gmail", "slack"):
            continue
        key = f"{it['id']}@{it.get('when')}"
        if key in st["seen_text"]:
            continue
        m = it.get("meta") or {}
        out.append({"id": it["id"], "key": key, "from": m.get("from"), "where": m.get("channel") or "email",
                    "subject": it["title"] if it["source"] == "gmail" else None,
                    "text": (m.get("text") or m.get("snippet") or it["title"])[:1500]})
    return out


def extract(cfg: dict, st: dict, msgs: list[dict], todos: list[str], areas: list[str]) -> tuple[list[dict], float]:
    if not msgs:
        return [], 0.0
    earlier = [s["text"] for s in st["suggestions"].values()][-80:]
    prompt = PROMPT.format(today=util.now().date(), mixed={"ko": "Korean"}.get(cfg.get("lang"), "English"), areas=json.dumps(areas, ensure_ascii=False),
                           todos="\n".join(f"- {t}" for t in todos[-150:]) or "(none)",
                           earlier="\n".join(f"- {t}" for t in earlier) or "(none)",
                           messages=json.dumps([{k: m[k] for k in ("id", "from", "where", "subject", "text") if m[k]}
                                                for m in msgs], ensure_ascii=False))
    run = claude.run_text(cfg, prompt)
    data = claude.json_block(run.text)
    if not isinstance(data, list):
        raise claude.ClaudeError("suggestions are not a list")
    ids = {m["id"] for m in msgs}
    out = []
    for d in data:
        if not isinstance(d, dict) or not str(d.get("text") or "").strip():
            continue
        due = d.get("due") if isinstance(d.get("due"), str) and len(d["due"]) == 10 else None
        out.append({"text": str(d["text"]).strip()[:120], "due": due, "area": d.get("area") if d.get("area") in areas
                    else None, "source_id": d.get("source") if d.get("source") in ids else None})
    return out, run.cost_usd


def add(st: dict, text: str, *, due=None, area=None, source_id=None, url=None, frm=None, kind="message") -> dict | None:
    sid = "sug-" + util.short_hash(text.lower(), source_id or "")
    if sid in st["suggestions"]:
        return None
    s = {"id": sid, "text": text, "due": due, "area": area, "source_id": source_id, "url": url, "from": frm,
         "kind": kind, "status": "new", "created": util.iso(), "decided_at": None}
    st["suggestions"][sid] = s
    return s


def prune(st: dict, keep_days: int = 60):
    now = util.now()
    for sid, s in list(st["suggestions"].items()):
        t = util.parse_ts(s.get("decided_at"))
        if s["status"] != "new" and t and (now - t).days > keep_days:
            del st["suggestions"][sid]
    if len(st["seen_text"]) > 3000:
        for k in sorted(st["seen_text"], key=st["seen_text"].get)[:-2000]:
            del st["seen_text"][k]
