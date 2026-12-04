"""Parked thoughts, waiting-on-others, splitting a task, focus sessions and the wrap-up reflection."""
from dopa import app, planner, store, todo, util
from dopa.sources import gmail, slack


def _app(cfg):
    a = app.App("work")
    a.cfg = lambda: cfg
    return a


def _task(vault, title):
    return next(t for t in todo.tasks(vault / "TODO.md") if t["title"] == title)


def test_parked_and_waiting_tasks_carry_no_urgency(cfg, vault):
    a = _app(cfg)
    a.todo_add({"text": "idea about caching", "park": True})
    a.todo_add({"text": "ask Sam for the logs tomorrow"})
    t = _task(vault, "idea about caching")
    assert t["park"] and "#park" in t["text"]
    w = _task(vault, "ask Sam for the logs")
    a.todo_update({"id": w["id"], "waiting": True})
    w = _task(vault, "ask Sam for the logs")
    assert w["waiting"] and w["due"]
    refs = {c["ref"] for c in planner.candidates(store.load(cfg=cfg), todo.tasks(vault / "TODO.md"))}
    assert t["id"] not in refs and w["id"] not in refs
    a.todo_update({"id": t["id"], "park": False})  # triaged into a real task
    t2 = next(x for x in todo.tasks(vault / "TODO.md") if x["title"] == "idea about caching")
    assert not t2["park"] and t2["id"] in {c["ref"] for c in planner.candidates(store.load(cfg=cfg), todo.tasks(vault / "TODO.md"))}


def test_split_adds_a_child_after_existing_children(cfg, vault):
    a = _app(cfg)
    parent = _task(vault, "a")
    r = a.todo_child({"id": parent["id"], "text": "open the doc"})
    assert r["ok"]
    lines = (vault / "TODO.md").read_text(encoding="utf-8").splitlines()
    i = next(k for k, l in enumerate(lines) if "a1" in l)
    assert lines[i + 1].startswith("  - [ ] open the doc ➕ ")
    kid = _task(vault, "open the doc")
    assert kid["parent"] == parent["id"]


def test_waiting_items_are_not_ranked():
    now = util.now()
    it = {"id": "slack-wait-D1-dm", "source": "slack", "title": "ok?", "when": util.iso(now), "status": "open",
          "meta": {"waiting": True}}
    assert planner.score_item(it, now) is None


def test_slack_waiting_needs_a_question_and_silence():
    def m(user, ts, text, ctx=()):
        return {"channel": "D1", "channel_name": "Sam DM", "user": user, "user_name": user, "bot": False, "ts": ts,
                "thread_ts": None, "url": "u", "text": text, "context": list(ctx), "dm": True}
    now = 1796400000.0
    asked = m("UME", "1796390000.0", "can you send the logs?")
    assert [x["ts"] for x in slack.waiting([asked], "UME", now)] == ["1796390000.0"]
    assert slack.wait_item(asked)["id"] == "slack-wait-D1-dm" and slack.wait_item(asked)["meta"]["waiting"]
    assert slack.waiting([m("UME", "1796390000.0", "thanks")], "UME", now) == []           # not a question
    assert slack.waiting([asked], "UME", 1796390000.0 + 600) == []                          # too fresh
    answered = [asked, m("U2", "1796395000.0", "here")]
    assert slack.waiting(answered, "UME", now) == []                                         # they replied
    via_ctx = [m("UME", "1796390000.0", "can you send the logs?", ctx=[("U2", "1796391000.0")])]
    assert slack.waiting(via_ctx, "UME", now) == []                                          # reply seen as context


def test_gmail_waiting_when_i_asked_last():
    me = {"me@x.com"}
    th = {"id": "t1", "messages": [
        {"id": "1a22f374894d274c", "sender": "A <a@y.com>", "subject": "logs", "toRecipients": ["me@x.com"]},
        {"id": "1a22f374894d2800", "sender": "me@x.com", "toRecipients": ["a@y.com"], "snippet": "Could you resend?"}]}
    it = gmail.to_item(th, me, set())
    assert it["id"] == "mail-wait-t1" and it["meta"]["waiting"] and it["meta"]["from"] == "a@y.com"
    th["messages"][1]["snippet"] = "Thanks, got it."
    assert gmail.to_item(th, me, set()) is None


def test_focus_log_and_reflection_go_to_the_daily_note(cfg, vault):
    a = _app(cfg)
    r = a.focus_log({"title": "draft slides", "start": "14:00", "end": "14:25", "min": 25, "result": "done"})
    assert r["today_min"] == 25
    a.focus_log({"title": "inbox", "start": "15:00", "end": "15:10", "min": 10, "result": "bogus"})
    day = util.now().date()
    note = vault / cfg["daily_dir"] / f"{day}.md"
    text = note.read_text(encoding="utf-8")
    assert "- 14:00–14:25 · 25" in text and "draft slides ✅" in text and "15:00–15:10" in text
    assert [e["result"] for e in store.load(cfg=cfg)["focus"][day.isoformat()]] == ["done", "stop"]
    a.shutdown_write({"moves": [], "reflection": "slow start\n\nbut the slides are done"})
    text = note.read_text(encoding="utf-8")
    assert "💭" in text and "\t- slow start" in text and "\t- but the slides are done" in text


def test_focus_week_ends_today_and_matches_today_log(cfg, vault):
    a = _app(cfg)
    a.focus_log({"title": "slides", "start": "09:40", "end": "10:05", "min": 25, "result": "split"})
    a.focus_log({"title": "invoice", "start": "11:00", "end": "11:20", "min": 20, "result": "done"})
    v = a.view()
    wk, day = v["focus_week"], util.now().date().isoformat()
    assert len(wk) == 7 and wk[-1] == {"day": day, "min": 45}  # today is the last bar, not left out
    assert sum(x["min"] for x in wk) == sum(x["min"] for x in v["focus_today"]) == 45


def test_focus_log_merges_from_two_pcs():
    from dopa.gitmerge import merge_state
    e1, e2 = {"title": "a", "start": "09:00"}, {"title": "b", "start": "10:00"}
    out = merge_state({}, {"focus": {"2026-12-04": [e1]}}, {"focus": {"2026-12-04": [e1, e2]}})
    assert out["focus"]["2026-12-04"] == [e1, e2]
