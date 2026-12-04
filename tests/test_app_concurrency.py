"""App edits while a sync runs, state merge on save, undo, and the local server's guards."""
import http.client
import json
import os
import stat
import sys
import threading

import pytest

from dopa import app, merge, planner, store, sync, todo, util


def _app(cfg):
    a = app.App("work")
    a.cfg = lambda: cfg
    return a


def mail(i, when="2026-12-04T09:00:00+09:00"):
    return {"id": i, "source": "gmail", "title": i, "url": "u", "due": None, "when": when,
            "meta": {"from": "a@b", "reply": True}}


@pytest.fixture
def gmail_only(cfg):
    cfg["sources"] = {k: k == "gmail" for k in cfg["sources"]}
    return cfg


def slow_sync(monkeypatch, cfg, items):
    """Start a full sync whose fetch waits until released; returns (release, join)."""
    started, go = threading.Event(), threading.Event()

    def fetch(c, ctx=None):
        started.set()
        go.wait(10)
        return items
    monkeypatch.setattr(sync.SOURCES["gmail"], "fetch", fetch)
    t = threading.Thread(target=sync.run, args=(cfg,), kwargs={"log": lambda *_: None})
    t.start()
    assert started.wait(5)

    def finish():
        go.set()
        t.join(10)
        assert not t.is_alive()
    return finish


def test_edits_during_sync_succeed_and_survive(monkeypatch, gmail_only, vault):
    cfg = gmail_only
    monkeypatch.setattr(sync.SOURCES["gmail"], "fetch", lambda c, ctx=None: [mail("m1"), mail("m2")])
    sync.run(cfg, log=lambda *_: None)
    a = _app(cfg)

    finish = slow_sync(monkeypatch, cfg, [mail("m1"), mail("m2")])
    with pytest.raises(util.Busy):  # the sync lock is really held
        with store.lock():
            pass
    assert a.todo_add({"text": "pay rent"})["ok"]
    assert a.item({"id": "m1", "action": "dismiss"})["ok"]
    assert a.snooze({"id": "m2", "until": "2026-12-20"})["ok"]
    assert a.plan_save({"entries": [{"ref": "m2", "kind": "item", "title": "m2", "est": 30}], "timebox": False})["ok"]
    finish()

    st = store.load(cfg=cfg)
    assert st["items"]["m1"]["status"] == "dismissed"
    assert st["items"]["m2"]["snoozed_until"] == "2026-12-20"
    assert planner.get_plan(st, util.now().date())[0]["ref"] == "m2"
    assert st["items"]["m2"]["last_seen"]  # the sync's own result is kept too
    titles = [t["title"] for t in todo.tasks(vault / "TODO.md")]
    assert titles.count("pay rent") == 1
    assert "pay rent" in (vault / cfg["board_note"]).read_text(encoding="utf-8")


def test_sync_keeps_state_pulled_in_meanwhile(monkeypatch, gmail_only):
    cfg = gmail_only
    monkeypatch.setattr(sync.SOURCES["gmail"], "fetch", lambda c, ctx=None: [mail("m1")])
    sync.run(cfg, log=lambda *_: None)
    finish = slow_sync(monkeypatch, cfg, [mail("m1")])
    # a git pull lands mid-sync: the other PC's review record and a dismissal
    other = store.load(cfg=cfg)
    other["reviews"]["2026-11-30"] = {"at": "2026-12-04T10:00:00+09:00", "note": "Weekly/x.md"}
    merge.dismiss(other["items"], "m1")
    store.save(other, cfg=cfg)
    finish()
    st = store.load(cfg=cfg)
    assert "2026-11-30" in st["reviews"]
    assert st["items"]["m1"]["status"] == "dismissed"
    assert st["sync"]["sources"]["gmail"]["ok"]


def test_merge3_takes_one_sided_changes():
    base = {"items": {"a": {"x": 1}, "b": {"x": 1}}, "suggestions": {}, "plan": {}}
    mine = {"items": {"a": {"x": 2}}, "suggestions": {}, "plan": {}}           # changed a, pruned b
    disk = {"items": {"a": {"x": 1}, "b": {"x": 1}, "c": {"x": 3}}, "suggestions": {}, "plan": {"d": {"at": "1"}}}
    out = store.merge3(base, mine, disk)
    assert out["items"] == {"a": {"x": 2}, "c": {"x": 3}} and out["plan"] == {"d": {"at": "1"}}


def test_undo_keeps_entry_a_sync_changed(cfg):
    a = _app(cfg)
    st = store.load(cfg=cfg)
    st["items"]["m1"] = {**mail("m1"), "status": "open", "last_seen": "1"}
    store.save(st, cfg=cfg)
    before = a.snap()
    assert a.item({"id": "m1", "action": "dismiss"})["ok"]
    a.record(before, "hide")
    st = store.load(cfg=cfg)
    st["items"]["m1"]["title"] = "changed by a sync"
    store.save(st, cfg=cfg)
    assert a.undo({})["ok"]
    it = store.load(cfg=cfg)["items"]["m1"]
    assert it["title"] == "changed by a sync" and it["status"] == "dismissed"


def test_ui_prefs_no_lost_update(cfg):
    a = _app(cfg)
    keys = ["theme", "cal", "folded", "page", "tfold"]
    ts = [threading.Thread(target=a.ui, args=({k: k + "-v"},)) for k in keys for _ in range(5)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert util.read_json(a._ui_path(), {}) == {k: k + "-v" for k in keys}  # noqa: SLF001


def test_todo_tag_from_config(cfg, vault):
    cfg["todo_tag"] = "todoist"
    _app(cfg).todo_add({"text": "tagged"})
    cfg["todo_tag"] = None
    _app(cfg).todo_add({"text": "plain"})
    text = (vault / "TODO.md").read_text(encoding="utf-8")
    lines = {l.split(" ➕")[0][6:]: l for l in text.splitlines() if l.startswith("- [ ] ")}
    assert "#todoist" in lines["tagged"] and "#" not in lines["plain"]


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX modes")
def test_secret_file_mode(tmp_path):
    f = tmp_path / "d.json"
    util.write_json(f, {"token": "x"}, mode=0o600)
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600


# ---- the HTTP server ----

@pytest.fixture
def server(cfg):
    from http.server import ThreadingHTTPServer
    a = _app(cfg)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), app.handler(a))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield a, srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def req(port, method, path, body=None, token=None, host=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    h = {"Content-Type": "application/json", "Host": host or f"127.0.0.1:{port}"}
    if token:
        h["X-Token"] = token
    c.request(method, path, body=json.dumps(body) if body is not None else None, headers=h)
    r = c.getresponse()
    out = r.status, json.loads(r.read() or b"null") if "json" in (r.getheader("Content-Type") or "") else None
    c.close()
    return out


def test_nonce_works_once(server):
    a, port = server
    n = a.new_nonce()
    code, res = req(port, "POST", "/api/hello", {"nonce": n})
    assert code == 200 and res["token"] == a.token
    assert req(port, "POST", "/api/hello", {"nonce": n})[0] == 403
    assert req(port, "POST", "/api/hello", {"nonce": "made-up"})[0] == 403
    code, res = req(port, "POST", "/api/nonce", {}, token=a.token)  # a second window asks for its own
    assert code == 200 and req(port, "POST", "/api/hello", {"nonce": res["nonce"]})[0] == 200


def test_api_needs_token_and_host(server):
    a, port = server
    assert req(port, "GET", "/api/ping")[0] == 403
    assert req(port, "POST", "/api/ui", {"theme": "x"})[0] == 403
    assert req(port, "GET", "/api/ping", token=a.token)[0] == 200
    assert req(port, "GET", "/api/ping", token=a.token, host=f"localhost:{port}")[0] == 200
    assert req(port, "GET", "/api/ping", token=a.token, host=f"dopa.localhost:{port}")[0] == 200  # the Linux window's host
    assert req(port, "GET", "/api/ping", token=a.token, host=f"evil.localhost:{port}")[0] == 403
    assert req(port, "GET", "/api/ping", token=a.token, host=f"evil.example:{port}")[0] == 403
    assert req(port, "POST", "/api/hello", {"nonce": a.new_nonce()}, host="evil.example")[0] == 403


def test_no_vault_answers_json(server, cfg):
    a, port = server
    cfg["vault"] = None
    code, res = req(port, "POST", "/api/todo/done", {"id": "todo-x"}, token=a.token)
    assert code == 400 and res["ok"] is False
    st = store.load(cfg=cfg)
    st["suggestions"]["s1"] = {"id": "s1", "text": "t", "status": "new"}
    store.save(st, cfg=cfg)
    code, res = req(port, "POST", "/api/suggestion", {"id": "s1", "action": "adopt"}, token=a.token)
    assert code == 400 and res["ok"] is False
    assert store.load(cfg=cfg)["suggestions"]["s1"]["status"] == "new"


def test_unexpected_error_is_json_500(server, monkeypatch):
    a, port = server
    monkeypatch.setattr(todo, "parse_due", lambda s: None.x)  # a bug outside the handled error types
    code, res = req(port, "POST", "/api/due", {}, token=a.token)
    assert code == 500 and res["ok"] is False and "AttributeError" in res["error"]



def test_plan_and_weekly_write_can_be_undone(server, cfg, vault):
    a, port = server
    tok = a.token
    day = util.now().date()
    entry = {"ref": "x1", "kind": "todo", "title": "write report", "est": 30}
    r = req(port, "POST", "/api/plan", {"entries": [entry], "timebox": False}, token=tok)[1]
    assert r["undo"] and planner.get_plan(store.load(cfg=cfg), day)
    assert req(port, "POST", "/api/undo", {}, token=tok)[1]["ok"]
    assert planner.get_plan(store.load(cfg=cfg), day) == []

    r = req(port, "POST", "/api/review", {"week": day.isoformat()}, token=tok)[1]
    note = vault / r["note"]
    assert note.exists() and r["undo"] and "_files" not in r
    assert req(port, "POST", "/api/undo", {}, token=tok)[1]["ok"]
    assert not note.exists()  # the note did not exist before the write
    assert not store.load(cfg=cfg).get("reviews")


def test_undo_leaves_a_note_edited_since(server, vault):
    a, port = server
    r = req(port, "POST", "/api/review", {"week": util.now().date().isoformat()}, token=a.token)[1]
    note = vault / r["note"]
    note.write_text(note.read_text(encoding="utf-8") + "\nmy own line\n", encoding="utf-8")
    assert req(port, "POST", "/api/undo", {}, token=a.token)[1]["ok"]
    assert "my own line" in note.read_text(encoding="utf-8")


def test_source_switch_writes_config(server):
    from dopa import config
    a, port = server
    assert req(port, "POST", "/api/settings", {"source": {"name": "jira", "on": False}}, token=a.token)[0] == 200
    assert config.load_raw()["sources"]["jira"] is False
    assert req(port, "POST", "/api/settings", {"source": {"name": "nope", "on": True}}, token=a.token)[0] != 200


def test_window_falls_back_to_ip_for_an_older_server(monkeypatch):
    """An app from an older build rejects the dopa.localhost Host; a new window must still open on it."""
    import http.server
    import threading

    from dopa import app as appmod

    class Old(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            ok = self.headers.get("Host", "").startswith("127.0.0.1:")
            self.send_response(200 if ok else 403)
            self.end_headers()

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Old)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        assert appmod._takes_window_host(srv.server_address[1]) is False
    finally:
        srv.shutdown()


def test_colour_and_timer_choices_are_kept(cfg):
    a = _app(cfg)
    a.ui({"accent": "yellow", "pomo": {"focus": 45, "rounds": 3}, "junk": 1})
    assert util.read_json(a._ui_path(), {}) == {"accent": "yellow", "pomo": {"focus": 45, "rounds": 3}}  # noqa: SLF001
