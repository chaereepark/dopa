"""The phone's vault mirror against a fake GitHub REST API (no network)."""
import base64
import hashlib
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from dopa import app, config, mobile, store, todo

TODO = "# Work TODO\n\n## 할 일\n\n### Research\n- [ ] a\n- [ ] b\n- [ ] c\n"


class FakeGitHub:
    """Commits as {path: text} snapshots; enough of the API for Remote."""

    def __init__(self, files: dict[str, str], name: str = "vault"):
        self.name = name
        self.objs: dict[str, dict] = {}
        self.head = self._commit(dict(files), None)
        self.calls: list[str] = []
        self.big: set[str] = set()          # paths the contents API answers without a body (> 1 MB)
        self.race = None                    # files another PC pushes just before our next ref update
        self.push = True
        self.diverged = False               # compare answers "diverged" (a force-push)
        self.tokens = {"tok"}               # accepted bearer tokens
        self.pending = 2                    # device flow: polls before the user approves
        self.refresh = None
        srv = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.srv, self.url = srv, f"http://127.0.0.1:{srv.server_address[1]}"

    def _sha(self, x) -> str:
        return hashlib.sha1(json.dumps(x, sort_keys=True).encode() + str(len(self.objs)).encode()).hexdigest()

    def _commit(self, files, parent) -> str:
        tree = self._sha(files)
        self.objs[tree] = {"files": files}
        c = self._sha([tree, parent])
        self.objs[c] = {"tree": tree, "parent": parent}
        return c

    def files(self, commit: str | None = None) -> dict:
        return self.objs[self.objs[commit or self.head]["tree"]]["files"]

    def desktop_push(self, changes: dict):
        self.head = self._commit({**self.files(), **changes}, self.head)

    def _handler(self):
        gh = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def _route(self, method):
                u = urlsplit(self.path)
                gh.calls.append(f"{method} {u.path}")
                q = {k: v[0] for k, v in parse_qs(u.query).items()}
                if u.path == "/login/device/code":
                    return self._send(200, {"device_code": "dc", "user_code": "WDJB-MJHT", "interval": 0, "expires_in": 60,
                                            "verification_uri": f"{gh.url}/login/device"})
                if u.path == "/login/oauth/access_token":
                    if q["grant_type"] == "refresh_token":
                        if q["refresh_token"] != gh.refresh:
                            return self._send(200, {"error": "bad_refresh_token"})
                    elif gh.pending > 0:
                        gh.pending -= 1
                        return self._send(200, {"error": "authorization_pending"})
                    n = len(gh.tokens)
                    gh.tokens.add(f"ghu_{n}")
                    gh.refresh = f"ghr_{n}"
                    return self._send(200, {"access_token": f"ghu_{n}", "refresh_token": gh.refresh, "expires_in": 28800,
                                            "refresh_token_expires_in": 15897600, "token_type": "bearer"})
                if self.headers["Authorization"].removeprefix("Bearer ") not in gh.tokens:
                    return self._send(401, {"message": "Bad credentials"})
                if u.path == "/user":
                    return self._send(200, {"login": "octo-me"})
                if u.path == "/user/installations":
                    return self._send(200, {"installations": [{"id": 1}]})
                if u.path == "/user/installations/1/repositories":
                    return self._send(200, {"repositories": [{"full_name": "me/vault", "default_branch": "main",
                                                              "permissions": {"push": True}}]})
                if not u.path.startswith(f"/repos/me/{gh.name}"):
                    return self._send(404, {"message": "Not Found"})
                p = u.path.removeprefix(f"/repos/me/{gh.name}")
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"null")
                if p == "":
                    return self._send(200, {"permissions": {"push": gh.push}})
                if p == "/git/ref/heads/main":
                    return self._send(200, {"object": {"sha": gh.head}})
                if p.startswith("/contents/"):
                    path, ref = unquote(p[len("/contents/"):]), parse_qs(u.query)["ref"][0]
                    files = gh.files(ref)
                    if path not in files:
                        return self._send(404, {"message": "Not Found"})
                    sha = hashlib.sha1(files[path].encode()).hexdigest()
                    gh.objs[sha] = {"blob": files[path]}
                    if path in gh.big:
                        return self._send(200, {"type": "file", "encoding": "none", "content": "", "sha": sha})
                    return self._send(200, {"type": "file", "encoding": "base64", "sha": sha,
                                            "content": base64.b64encode(files[path].encode()).decode()})
                if p.startswith("/compare/"):
                    old, new = p[len("/compare/"):].split("...")
                    c, ahead = new, False
                    while c:
                        if c == old:
                            ahead = True
                            break
                        c = gh.objs[c]["parent"]
                    if not ahead or gh.diverged:
                        return self._send(200, {"status": "diverged", "files": []})
                    a, b = gh.files(old), gh.files(new)
                    return self._send(200, {"status": "identical" if old == new else "ahead",
                                            "files": [{"filename": f} for f in sorted(set(a) | set(b)) if a.get(f) != b.get(f)]})
                if p.startswith("/git/blobs/"):
                    t = gh.objs[p.rsplit("/", 1)[1]]["blob"]
                    return self._send(200, {"content": base64.b64encode(t.encode()).decode(), "encoding": "base64"})
                if p.startswith("/git/commits/") and method == "GET":
                    return self._send(200, {"tree": {"sha": gh.objs[p.rsplit("/", 1)[1]]["tree"]}})
                if p == "/git/trees":
                    files = dict(gh.objs[body["base_tree"]]["files"])
                    for e in body["tree"]:
                        if e.get("content") is None:
                            files.pop(e["path"], None)
                        else:
                            files[e["path"]] = e["content"]
                    t = gh._sha(files)
                    gh.objs[t] = {"files": files}
                    return self._send(201, {"sha": t})
                if p == "/git/commits":
                    c = gh._sha(body)
                    gh.objs[c] = {"tree": body["tree"], "parent": body["parents"][0], "message": body["message"]}
                    return self._send(201, {"sha": c})
                if p == "/git/refs/heads/main" and method == "PATCH":
                    if gh.race:
                        gh.desktop_push(gh.race)
                        gh.race = None
                    if gh.objs[body["sha"]]["parent"] != gh.head:
                        return self._send(422, {"message": "Update is not a fast forward"})
                    gh.head = body["sha"]
                    return self._send(200, {"object": {"sha": gh.head}})
                return self._send(404, {"message": f"no route {method} {p}"})

            def do_GET(self):
                self._route("GET")

            def do_POST(self):
                self._route("POST")

            def do_PATCH(self):
                self._route("PATCH")
        return H


@pytest.fixture
def gh():
    g = FakeGitHub({"TODO.md": TODO, "README.md": "not tracked\n"})
    yield g
    g.srv.shutdown()
    g.srv.server_close()  # a late push from an earlier test then fails at once instead of waiting 30 s


@pytest.fixture
def phone(tmp_path, monkeypatch, gh):
    """A phone install pointed at the fake API, set up and pulled once."""
    monkeypatch.setenv("DOPA_MOBILE", "1")
    vault = tmp_path / "phone-vault"
    (vault / ".workboard").mkdir(parents=True)
    raw = config.load_raw()
    raw.update(vault=str(vault), sources={k: False for k in config.DEFAULTS["sources"]})
    config.save(raw)
    monkeypatch.setattr(mobile, "API", gh.url)
    mobile.setup({"repo": "https://github.com/me/vault.git", "token": "tok"})
    mobile.run_sync(config.load(), log=lambda *_: None)
    return vault


def test_setup_checks_the_token_and_the_first_sync_pulls(phone, gh):
    assert (phone / "TODO.md").read_text(encoding="utf-8") == TODO
    assert not (phone / "README.md").exists()                      # only what the app uses
    s = mobile.public()
    assert s["ready"] and s["repo"] == "me/vault" and "token" not in s
    if sys.platform != "win32":
        assert oct(mobile._settings_path().stat().st_mode & 0o777) == "0o600"
    gh.push = False
    with pytest.raises(mobile.ApiError, match="cannot write"):
        mobile.setup({"repo": "me/vault", "token": "tok"})


def test_edits_on_both_sides_merge_and_push_once(phone, gh):
    gh.desktop_push({"TODO.md": TODO.replace("- [ ] c\n", "- [ ] c\n- [ ] from desktop\n")})
    (phone / "TODO.md").write_text(TODO.replace("- [ ] a\n", "- [ ] a\n- [ ] from phone\n"), encoding="utf-8")
    r = mobile.run_sync(config.load(), log=lambda *_: None)
    assert r["pushed"] == ["TODO.md"] and not r["conflicts"]
    remote = gh.files()["TODO.md"]
    assert "from phone" in remote and "from desktop" in remote and gh.files()["README.md"] == "not tracked\n"
    assert (phone / "TODO.md").read_text(encoding="utf-8") == remote
    n = len(gh.calls)
    assert mobile.run_sync(config.load(), log=lambda *_: None)["pushed"] == []   # nothing new: no commit
    assert not any(c.startswith("POST") for c in gh.calls[n:])


def test_branch_moved_during_push_pulls_again(phone, gh):
    (phone / "TODO.md").write_text(TODO + "- [ ] phone\n", encoding="utf-8")
    gh.race = {"OKR.md": "- o1-kr1: ship\n"}
    r = mobile.run_sync(config.load(), log=lambda *_: None)
    assert r["pushed"] == ["TODO.md"]
    assert "phone" in gh.files()["TODO.md"] and gh.files()["OKR.md"]
    assert (phone / "OKR.md").exists()


def test_same_line_changed_on_both_keeps_desktop_and_saves_the_phone_copy(phone, gh):
    gh.desktop_push({"TODO.md": TODO.replace("- [ ] b", "- [x] b ✅ 2026-12-04")})
    mine = TODO.replace("- [ ] b", "- [ ] b renamed")
    (phone / "TODO.md").write_text(mine, encoding="utf-8")
    r = mobile.run_sync(config.load(), log=lambda *_: None)
    [keep] = r["conflicts"]
    assert keep.startswith(".workboard/conflicts/") and gh.files()[keep] == mine
    assert "- [x] b ✅" in (phone / "TODO.md").read_text(encoding="utf-8")
    assert "<<<<<<<" not in gh.files()["TODO.md"]
    assert mobile.public()["conflicts"] == [keep]


def test_state_json_merges_by_item(phone, gh):
    st = {"version": 1, "items": {"x": {"id": "x", "status": "open", "updated_at": "2026-12-01T00:00:00+09:00"}}}
    gh.desktop_push({".workboard/state.json": json.dumps(st)})
    mobile.run_sync(config.load(), log=lambda *_: None)
    mine = json.loads((phone / ".workboard/state.json").read_text(encoding="utf-8"))
    mine["items"]["y"] = {"id": "y", "status": "open", "updated_at": "2026-12-02T00:00:00+09:00"}
    (phone / ".workboard/state.json").write_text(json.dumps(mine), encoding="utf-8")
    theirs = dict(st, items={**st["items"], "z": {"id": "z", "status": "open", "updated_at": "2026-12-03T00:00:00+09:00"}})
    gh.desktop_push({".workboard/state.json": json.dumps(theirs)})
    mobile.run_sync(config.load(), log=lambda *_: None)
    assert set(json.loads(gh.files()[".workboard/state.json"])["items"]) == {"x", "y", "z"}


def test_big_file_and_vault_in_a_subfolder(tmp_path, monkeypatch, gh):
    monkeypatch.setenv("DOPA_MOBILE", "1")
    gh.desktop_push({"notes/TODO.md": TODO + "- [ ] deep\n"})
    gh.big.add("notes/TODO.md")
    vault = tmp_path / "v2"
    raw = config.load_raw()
    raw.update(vault=str(vault))
    config.save(raw)
    monkeypatch.setattr(mobile, "API", gh.url)
    mobile.setup({"repo": "me/vault", "token": "tok", "prefix": "/notes/"})
    mobile.run_sync(config.load(), log=lambda *_: None)
    assert "deep" in (vault / "TODO.md").read_text(encoding="utf-8")
    assert any("/git/blobs/" in c for c in gh.calls)
    gh.desktop_push({"notes/TODO.md": TODO + "- [ ] deeper\n", "TODO.md": "outside the prefix\n"})
    assert mobile.run_sync(config.load(), log=lambda *_: None)["pulled"] == ["TODO.md"]  # changes seen under the prefix
    assert "deeper" in (vault / "TODO.md").read_text(encoding="utf-8")


def test_an_edit_made_while_syncing_is_kept(phone, gh, monkeypatch):
    real = mobile.Remote.commit

    def slow(self, files, parent, msg):  # the user adds a task while the push is on its way
        p = phone / "TODO.md"
        p.write_text(p.read_text(encoding="utf-8") + "- [ ] typed meanwhile\n", encoding="utf-8")
        return real(self, files, parent, msg)
    monkeypatch.setattr(mobile.Remote, "commit", slow)
    (phone / "TODO.md").write_text(TODO + "- [ ] first\n", encoding="utf-8")
    mobile.run_sync(config.load(), log=lambda *_: None)
    local = (phone / "TODO.md").read_text(encoding="utf-8")
    assert "first" in local and "typed meanwhile" in local
    monkeypatch.setattr(mobile.Remote, "commit", real)
    mobile.run_sync(config.load(), log=lambda *_: None)
    assert "typed meanwhile" in gh.files()["TODO.md"]


def test_app_on_the_phone_pushes_after_an_edit(phone, gh):
    a = app.App("work")
    assert a.pusher and a.view()["mobile"]["ready"]
    a.pusher.delay = 0.05
    h = app.handler(a)
    a.todo_add({"text": "call the bank"})
    a.pusher.poke()
    a.pusher.timer.join(5)
    for _ in range(50):
        if "call the bank" in gh.files()["TODO.md"]:
            break
        threading.Event().wait(0.1)
    assert "call the bank" in gh.files()["TODO.md"]
    assert any(t["title"] == "call the bank" for t in todo.tasks(phone / "TODO.md"))
    assert store.path(config.load()) == phone / ".workboard" / "state.json" and h


def _sync_calls(gh) -> list[str]:
    n = len(gh.calls)
    r = mobile.run_sync(config.load(), log=lambda *_: None)
    return r, [c.replace("/repos/me/vault", "") for c in gh.calls[n:]]


def test_a_sync_downloads_only_what_changed(phone, gh):
    r, calls = _sync_calls(gh)                                    # nothing new anywhere: the ref only
    assert calls == ["GET /git/ref/heads/main"] and r == {"pulled": [], "pushed": [], "conflicts": []}
    for i, extra in enumerate(("- [ ] phone\n", "- [ ] phone 2\n")):  # phone edits: no downloads before the commit
        (phone / "TODO.md").write_text(TODO + extra, encoding="utf-8")
        r, calls = _sync_calls(gh)
        assert r["pushed"] == ["TODO.md"] and not any("/contents/" in c for c in calls) and extra in gh.files()["TODO.md"]
        assert len(calls) == (5 if i == 0 else 4)                 # the 2nd push knows its parent's tree
    gh.desktop_push({"OKR.md": "- o1: x\n", "README.md": "untracked\n"})
    r, calls = _sync_calls(gh)                                    # the desktop changed one tracked file
    assert [c for c in calls if "/contents/" in c] == ["GET /contents/OKR.md"] and r["pulled"] == ["OKR.md"]
    assert (phone / "OKR.md").read_text(encoding="utf-8") == "- o1: x\n"
    gh.desktop_push({"TODO.md": gh.files()["TODO.md"] + "- [ ] desk\n"})
    gh.diverged = True                                            # GitHub cannot tell: download everything again
    r, calls = _sync_calls(gh)
    assert sum("/contents/" in c for c in calls) == len(mobile.tracked(config.load(), mobile.util.now().date()))
    assert r["pulled"] == ["TODO.md"] and "desk" in (phone / "TODO.md").read_text(encoding="utf-8")


def test_tracked_paths():
    import datetime as dt
    c = config.load()
    got = mobile.tracked(c, dt.date(2026, 12, 4))
    assert got[:2] == ["TODO.md", ".workboard/state.json"]
    assert "Journal/Daily/2026-12-04.md" in got and "Journal/Daily/2026-12-03.md" in got
    assert "Journal/Weekly/2026-W49.md" in got and "Journal/Weekly/2026-W48.md" in got


def test_merges_without_git_like_a_phone(phone, gh, monkeypatch):
    from dopa import gitmerge
    monkeypatch.setattr(gitmerge.shutil, "which", lambda *_: None)
    test_edits_on_both_sides_merge_and_push_once(phone, gh)
    test_same_line_changed_on_both_keeps_desktop_and_saves_the_phone_copy(phone, gh)


@pytest.mark.skipif(not __import__("shutil").which("git"), reason="compares with git merge-file")
def test_merge3_matches_git_merge_file():
    """Task-like lines (mostly distinct): same result and conflict count as git. With many repeated lines the
    two may align a change differently; both outputs are still valid merges."""
    import random
    from dopa import gitmerge, merge3
    rnd = random.Random(7)

    def edit(lines):
        out = list(lines)
        for _ in range(rnd.randint(0, 3)):
            i = rnd.randint(0, len(out))
            if out and rnd.random() < 0.4:
                del out[min(i, len(out) - 1)]
            else:
                out.insert(i, f"- [ ] new {rnd.randrange(60)}\n")
        return "".join(out)
    for _ in range(1000):
        base = [f"- [ ] task {rnd.randrange(60)}\n" for _ in range(rnd.randint(0, 12))]
        o, a, b = "".join(base), edit(base), edit(base)
        r = gitmerge._git_merge_file(o, a, b)  # noqa: SLF001
        assert merge3.merge(o, a, b) == (r.stdout.decode(), min(r.returncode, 127)), (o, a, b)


def test_sign_in_with_github_then_pick_the_repository(tmp_path, monkeypatch, gh):
    import time
    monkeypatch.setenv("DOPA_MOBILE", "1")
    monkeypatch.setenv("DOPA_GITHUB_CLIENT_ID", "Iv1.test")
    monkeypatch.setattr(mobile, "API", gh.url)
    monkeypatch.setattr(mobile, "LOGIN", gh.url)
    raw = config.load_raw()
    raw.update(vault=str(tmp_path / "pv"))
    config.save(raw)
    assert mobile.public()["can_sign_in"] and not mobile.public()["ready"]
    shown = mobile.login_start()
    assert shown["user_code"] == "WDJB-MJHT" and "device_code" not in shown and "device_code" not in mobile.public()["login"]
    for _ in range(100):
        if mobile.public()["login"]["state"] != "pending":
            break
        time.sleep(0.05)
    p = mobile.public()
    assert p["login"]["state"] == "done" and p["signed_in"] and p["login"]["repos"] == [
        {"repo": "me/vault", "branch": "main", "private": None}]
    mobile.setup({"repo": "me/vault", "branch": "main"})              # tapping the repository: no token typed
    mobile.run_sync(config.load(), log=lambda *_: None)
    assert (tmp_path / "pv" / "TODO.md").read_text(encoding="utf-8") == TODO
    assert mobile.public()["ready"] and mobile.public()["login"]["state"] == "idle"
    s = mobile.settings()                                              # 8 h later: refreshed, the new pair kept
    s["oauth"]["exp"] = time.time() - 1
    mobile._save(s)
    old = s["oauth"]["refresh"]
    mobile.run_sync(config.load(), log=lambda *_: None)
    assert mobile.settings()["oauth"]["refresh"] == gh.refresh != old


def test_tasks_typed_before_connecting_join_the_vault_inbox(tmp_path, monkeypatch, gh):
    monkeypatch.setenv("DOPA_MOBILE", "1")
    monkeypatch.setattr(mobile, "API", gh.url)
    vault = tmp_path / "pv"
    raw = config.load_raw()
    raw.update(vault=str(vault), sources={k: False for k in config.DEFAULTS["sources"]})
    config.save(raw)
    a = app.App("work")
    a.todo_add({"text": "buy stamps"})                               # phone only, nothing connected
    mobile.setup({"repo": "me/vault", "token": "tok"})
    mobile.run_sync(config.load(), log=lambda *_: None)
    titles = [t["title"] for t in todo.tasks(vault / "TODO.md")]
    assert titles[:3] == ["a", "b", "c"] and "buy stamps" in titles  # the vault's file, plus the phone's task
    assert TODO.splitlines()[0] in (vault / "TODO.md").read_text(encoding="utf-8")
    mobile.run_sync(config.load(), log=lambda *_: None)
    assert "buy stamps" in gh.files()["TODO.md"]


def test_phone_tasks_already_in_the_vault_are_not_added_twice(tmp_path, monkeypatch, gh):
    """First sync with a phone copy that already holds the vault's tasks: each shows once (calendar showed doubles)."""
    monkeypatch.setenv("DOPA_MOBILE", "1")
    monkeypatch.setattr(mobile, "API", gh.url)
    vault = tmp_path / "pv"
    raw = config.load_raw()
    raw.update(vault=str(vault), sources={k: False for k in config.DEFAULTS["sources"]})
    config.save(raw)
    (vault / ".workboard").mkdir(parents=True)
    (vault / "TODO.md").write_text(TODO, encoding="utf-8")         # the same file as the vault's
    a = app.App("work")
    a.todo_add({"text": "buy stamps"})
    mobile.setup({"repo": "me/vault", "token": "tok"})
    mobile.run_sync(config.load(), log=lambda *_: None)
    titles = [t["title"] for t in todo.tasks(vault / "TODO.md")]
    assert sorted(x for x in titles if x in ("a", "b", "c")) == ["a", "b", "c"]
    assert titles.count("buy stamps") == 1


def test_repositories_listed_after_restart_and_switching_needs_no_sign_in(tmp_path, monkeypatch, gh):
    """Settings lists the repositories with the saved sign-in; a switch replaces the phone's copy, no migration."""
    import time
    monkeypatch.setenv("DOPA_MOBILE", "1")
    monkeypatch.setattr(mobile, "API", gh.url)
    monkeypatch.setattr(mobile, "LOGIN", gh.url)
    vault = tmp_path / "pv"
    raw = config.load_raw()
    raw.update(vault=str(vault), sources={k: False for k in config.DEFAULTS["sources"]})
    config.save(raw)
    mobile.login_start()
    for _ in range(100):
        if mobile.public()["login"]["state"] != "pending":
            break
        time.sleep(0.05)
    mobile.setup({"repo": "me/vault", "branch": "main"})
    mobile.run_sync(config.load(), log=lambda *_: None)
    mobile._login.clear()                                   # the app restarts: nothing in memory
    mobile._login["state"] = "idle"
    mobile._repos.clear()
    logins = sum(c.endswith("/login/device/code") for c in gh.calls)
    assert mobile.public()["repos"] is None
    assert mobile.login_status()["repos"] == [{"repo": "me/vault", "branch": "main", "private": None}]
    other = FakeGitHub({"TODO.md": "- [ ] from other\n"}, name="other")
    try:
        monkeypatch.setattr(mobile, "API", other.url)
        other.tokens |= gh.tokens
        mobile.setup({"repo": "me/other", "branch": "main"})   # picked in Settings: no new code to type
        mobile.run_sync(config.load(), log=lambda *_: None)
        assert (vault / "TODO.md").read_text(encoding="utf-8") == "- [ ] from other\n"
        assert other.files()["TODO.md"] == "- [ ] from other\n"  # me/vault's tasks did not move in
        assert not list(vault.glob("*.phone-before-sync"))
    finally:
        other.srv.shutdown()
        other.srv.server_close()
    assert sum(c.endswith("/login/device/code") for c in gh.calls) == logins


def test_sign_out_forgets_the_sign_in_and_keeps_the_files(tmp_path, monkeypatch, gh):
    """Settings -> Sign out: only that tap ends the sign-in; the phone's vault files and repository choice stay."""
    import time
    monkeypatch.setenv("DOPA_MOBILE", "1")
    monkeypatch.setattr(mobile, "API", gh.url)
    monkeypatch.setattr(mobile, "LOGIN", gh.url)
    vault = tmp_path / "pv"
    raw = config.load_raw()
    raw.update(vault=str(vault), sources={k: False for k in config.DEFAULTS["sources"]})
    config.save(raw)
    mobile.login_start()
    for _ in range(100):
        if mobile.public()["login"]["state"] != "pending":
            break
        time.sleep(0.05)
    mobile.setup({"repo": "me/vault", "branch": "main"})
    mobile.run_sync(config.load(), log=lambda *_: None)
    assert mobile.public()["account"] == "octo-me" and mobile.public(mode="home")["account"] == "octo-me"
    a = app.App("work")
    p = a.mobile_logout({})["mobile"]
    assert not p["signed_in"] and not p["ready"] and p["account"] is None and p["repos"] is None
    assert p["repo"] == "me/vault" and "oauth" not in mobile.settings() and "account" not in mobile.settings()
    assert (vault / "TODO.md").read_text(encoding="utf-8") == TODO
    with pytest.raises(RuntimeError):
        mobile.run_sync(config.load(), log=lambda *_: None)    # nothing syncs until signed in again


def test_two_threads_refreshing_at_once_keep_the_sign_in(phone, gh, monkeypatch):
    import threading
    import time
    monkeypatch.setattr(mobile, "LOGIN", gh.url)
    s = mobile.settings()
    s.pop("token")
    s["oauth"] = {"access": "old", "refresh": "ghr_x", "exp": time.time() - 1, "rexp": None}
    gh.refresh = "ghr_x"
    mobile._save(s)
    out, errs = [], []

    def go():
        try:
            out.append(mobile.token())
        except Exception as e:  # noqa: BLE001
            errs.append(e)
    ts = [threading.Thread(target=go) for _ in range(4)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert not errs and len(set(out)) == 1 and mobile.settings()["oauth"]["refresh"] == gh.refresh


def test_home_mode_has_its_own_vault_repository(tmp_path, monkeypatch, gh):
    """One sign-in, a vault repository per mode: each mode syncs its own files and keeps its own settings."""
    monkeypatch.setenv("DOPA_MOBILE", "1")
    off = {k: False for k in config.DEFAULTS["sources"]}
    raw = config.load_raw()
    raw.update(vault=str(tmp_path / "pv"), sources=off, profiles={"home": {"vault": str(tmp_path / "ph"), "sources": off}})
    config.save(raw)
    monkeypatch.setattr(mobile, "API", gh.url)
    mobile.setup({"repo": "me/vault", "token": "tok"})
    mobile.run_sync(config.load(), log=lambda *_: None)
    other = FakeGitHub({"TODO.md": "- [ ] water the plants\n"}, name="other")
    other.tokens = {"tok2"}
    try:
        monkeypatch.setattr(mobile, "API", other.url)
        mobile.setup({"repo": "me/other", "token": "tok2"}, "home")   # a hand-made token is per repository
        assert mobile.settings()["token"] == "tok" and mobile.settings("home")["token"] == "tok2"
        mobile.run_sync(config.load(mode="home"), log=lambda *_: None)
        assert (tmp_path / "ph" / "TODO.md").read_text(encoding="utf-8") == "- [ ] water the plants\n"
        assert (tmp_path / "pv" / "TODO.md").read_text(encoding="utf-8") == TODO
        assert mobile.settings()["repo"] == "me/vault" and mobile.settings("home")["repo"] == "me/other"
        assert mobile.public(mode="home")["ready"] and mobile.settings("home")["last"]
        assert app.App("home").view()["mobile"]["repo"] == "me/other"
    finally:
        other.srv.shutdown()
        other.srv.server_close()
