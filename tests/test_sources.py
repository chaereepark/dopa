import json

from dopa import claude
from dopa.sources import calendar, gmail, projects, running, slack

SLACK = """# Search Results for: \n\n## Messages (3 results)
### Result 1 of 3
Channel: DM (ID: D1)
Participants: Me (ID: UME), Ann (ID: UA)
From: Ann <ann@x> (ID: UA)
Time: 2026-12-04 10:00:00 KST
Message_ts: 1796360000.000100
Permalink: [link](https:\\/\\/x.slack.com\\/archives\\/D1\\/p1796360000000100)
Text: 
> can you check?
> line two
Context after: 
- [See result above] From: Me <me@x> (ID: UME) Message_ts: 1796360100.000100

---

### Result 2 of 3
Channel: #team (ID: C1)
Participants: 
From: Bob (ID: UB)
Time: 2026-12-04 11:00:00 KST
Message_ts: 1796363600.000200
Permalink: [link](https://x.slack.com/archives/C1/p1796363600000200?thread_ts=1796363000.000100&cid=C1)
Text: 
> <@UME> please review

---

### Result 3 of 3
Channel: DM (ID: D2)
Participants: 
From:  (ID: U00)  [BOT]
Time: 2026-12-04 11:00:00 KST
Message_ts: 1796363600.000300
Permalink: [link](https://x)
Text: 
> bot says hi
"""


def test_slack_parse_and_pending():
    msgs = slack.parse_results(SLACK)
    assert [m["ts"] for m in msgs] == ["1796360000.000100", "1796363600.000200", "1796363600.000300"]
    assert msgs[0]["text"] == "can you check?\nline two" and msgs[0]["dm"] and msgs[2]["bot"]
    assert msgs[1]["thread_ts"] == "1796363000.000100" and msgs[0]["url"].startswith("https://x.slack.com/")
    pend = slack.pending(msgs, "UME")
    assert [m["channel"] for m in pend] == ["C1"]  # DM answered (context), bot skipped
    it = slack.to_item(pend[0])
    assert it["id"] == "slack-C1-1796363000.000100"


def test_gmail_rules():
    me = {"me@x.com"}
    th = {"id": "t1", "messages": [
        {"id": "1a22f374894d274c", "sender": "A <a@y.com>", "subject": "hi", "toRecipients": ["me@x.com"]},
        {"id": "1a22f374894d2800", "sender": "me@x.com", "toRecipients": ["a@y.com"]}]}
    assert gmail.to_item(th, me, set()) is None          # I spoke last
    assert gmail.to_item(th, me, {"t1"})["meta"]["unread"]  # but unread keeps it
    th["messages"].reverse()  # order in the payload must not matter
    assert gmail.to_item(th, me, set()) is None
    th2 = {"id": "t2", "messages": [{"id": "1a22f374894d274c", "sender": "a@y.com", "subject": "s",
                                     "toRecipients": ["list@x.com"]}]}
    assert gmail.to_item(th2, me, set()) is None          # not addressed to me
    assert gmail.msg_time("1a22f374894d274c").startswith("2026-12-0")


def test_gmail_parse_splits_unread_query():
    res = [({"query": "q"}, {"threads": [{"id": "t1", "messages": [
        {"id": "1a22f374894d274c", "sender": "a@y.com", "subject": "s", "toRecipients": ["me@x.com"]}]}]}),
           ({"query": "q is:unread"}, {"threads": [{"id": "t1"}]})]
    [it] = gmail.parse(res, {"me@x.com"})
    assert it["meta"]["reply"] and it["meta"]["unread"]


def test_calendar_filters():
    base = {"id": "e", "summary": "s", "start": {"dateTime": "2026-12-04T10:00:00+09:00"},
            "end": {"dateTime": "2026-12-04T11:00:00+09:00"}, "status": "confirmed"}
    assert calendar.to_item(base)["start"] == "2026-12-04T10:00:00+09:00"
    assert calendar.to_item({**base, "status": "cancelled"}) is None
    assert calendar.to_item({**base, "attendees": [{"self": True, "responseStatus": "declined"}]}) is None
    ad = calendar.to_item({**base, "start": {"date": "2026-12-04"}, "end": {"date": "2026-12-05"}})
    assert ad["all_day"]
    assert calendar.window(__import__("datetime").date(2026, 12, 4)) == ("2026-12-01T00:00:00", "2027-02-01T00:00:00")


def test_projects_parse():
    text = """# X
## 결과
- not work
- [ ] open box
- [x] done box
  - [ ] nested ignored
## 다음 단계
- **next** thing [[a/b|link]]
- (대체됨) old plan
```
- [ ] in code
```
## 위치
- path
"""
    assert [t for _, t in projects.parse_note(text)] == ["open box", "next thing link"]


def test_stream_parse_prefers_structured_content():
    import json
    lines = [json.dumps({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "mcp__x__list_events", "input": {"a": 1}}]}}),
             json.dumps({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "Error: result exceeds maximum, saved to /x"}]},
                "tool_use_result": {"content": "...", "structuredContent": {"events": [1, 2]}}}),
             json.dumps({"type": "result", "total_cost_usd": 0.01, "result": "done"})]
    run = claude.parse_stream(lines)
    assert claude.results(run, "list_events") == [({"a": 1}, {"events": [1, 2]})]
    assert run.cost_usd == 0.01 and run.text == "done"


def test_json_block():
    assert claude.json_block('sure:\n```json\n[{"a": 1}]\n```') == [{"a": 1}]
    assert claude.json_block('[]') == []


def test_slack_plain():
    assert slack.plain("Hi <@U1|Ann>, see <https://x.y/z|doc> and <https://a.b> in <#C1|gen> <!here>") == \
        "Hi @Ann, see doc and https://a.b in #gen @here"


def test_spill_pointer_outside_own_session_is_ignored(tmp_path):
    from dopa import claude
    secret = tmp_path / "secret.txt"
    secret.write_text("private")
    run = claude.Run(calls=[("slack_search", {}, f"hi. Output has been saved to {secret}", False)], session_id="s1")
    claude._unspill(run, [], tmp_path / "projects")  # pylint: disable=protected-access
    assert "private" not in run.calls[0][2]


def test_running_sessions_keep_prompts_out_by_default(tmp_path):
    d = tmp_path / "projects" / "-home-me-proj"
    d.mkdir(parents=True)
    lines = [{"type": "user", "cwd": "/home/me/search-index", "message": {"content": "secret plan for Q3"}},
             {"type": "ai-title", "aiTitle": "Secret plan"}]
    (d / "abc.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    [it] = running.claude_sessions(1, tmp_path / "projects")
    assert it["title"] == "search-index" and it["meta"] == {"kind": "session", "session": "abc"}
    [it] = running.claude_sessions(1, tmp_path / "projects", prompts=True)
    assert it["title"] == "Secret plan" and it["meta"]["prompt"] == "secret plan for Q3"
    assert it["meta"]["cwd"] == "/home/me/search-index"
