"""AI breakdown: validation, providers (claude CLI, Gemini key, ChatGPT sign-in), the phone relay. No network."""
import base64
import datetime as dt
import hashlib
import io
import json
import os
import random
import stat
import time
import urllib.parse
import urllib.request

import pytest

from dopa import ai, app as app_mod, breakdown, claude, gitmerge, store, todo, util

Q = {"kind": "questions", "questions": [{"id": "q1", "text": "Which report?", "options": ["Weekly", "Project"], "allow_text": True}],
     "steps": [], "note": ""}
S = {"kind": "steps", "questions": [], "note": "", "steps": [{"title": "Open last week's file", "minutes": 5},
                                                             {"title": "Write three lines", "minutes": 10},
                                                             {"title": "Send it", "minutes": 5}]}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("network call in a test")
    monkeypatch.setattr(urllib.request, "urlopen", boom)


@pytest.fixture
def cli(monkeypatch):
    """A claude CLI that answers questions first, steps once there are answers; records prompts."""
    seen = []
    monkeypatch.setattr(breakdown, "cli_status", lambda cfg: {"found": True, "logged_in": True})

    def run_text(cfg, prompt, model=None, timeout=0):
        seen.append(prompt)
        return claude.Run(text="```json\n" + json.dumps(S if "Earlier questions" in prompt or "not allowed" in prompt else Q) + "\n```")
    monkeypatch.setattr(claude, "run_text", run_text)
    return seen


# ---------- validation ----------

def test_validate_accepts_and_cleans():
    assert breakdown.validate(Q, True)["questions"][0] == {"id": "q1", "text": "Which report?", "options": ["Weekly", "Project"], "allow_text": True}
    out = breakdown.validate({**S, "note": "  assumed  weekly "}, False)
    assert [s["minutes"] for s in out["steps"]] == [5, 10, 5] and out["note"] == "assumed weekly"


@pytest.mark.parametrize("bad", [
    {**S, "steps": S["steps"][:2]},                                                    # too few steps
    {**S, "steps": S["steps"] * 3},                                                    # too many
    {**S, "steps": [{"title": "x", "minutes": True}] * 3},                             # bool is not a number
    {**S, "steps": [{"title": "", "minutes": 5}] * 3},                                 # empty title
    {**S, "steps": [{"title": "x" * 200, "minutes": 5}] * 3},                          # too long
    {**Q, "questions": Q["questions"] * 4},                                            # more than 3 questions
    {**Q, "questions": [{**Q["questions"][0], "options": ["only one"]}]},              # fewer than 2 choices
    {"kind": "maybe"}, [],
])
def test_validate_rejects(bad):
    with pytest.raises(breakdown.BreakdownError) as e:
        breakdown.validate(bad, True)
    assert e.value.code == "bad_output"


def test_questions_not_allowed_after_two_rounds():
    with pytest.raises(breakdown.BreakdownError):
        breakdown.validate(Q, False)
    assert breakdown.schema(False)["properties"]["kind"]["enum"] == ["steps"]


# ---------- claude CLI provider ----------

def test_cli_questions_then_steps(cfg, cli):
    task = {"title": "주간 보고서 쓰기", "area": "Research"}
    r1 = breakdown.run(cfg, task, name="claude")
    assert r1["kind"] == "questions" and "JSON Schema" in cli[0] and "주간 보고서 쓰기" in cli[0]
    r2 = breakdown.run(cfg, task, [{"questions": r1["questions"], "answers": {"q1": "Weekly"}}], name="claude")
    assert r2["kind"] == "steps" and "A: Weekly" in cli[1]


def test_two_rounds_force_steps(cfg, cli):
    h = [{"questions": Q["questions"], "answers": {}}] * 2
    breakdown.run(cfg, {"title": "t"}, h, name="claude")
    assert "not allowed" in cli[-1] and '"enum": ["steps"]' in cli[-1]
    breakdown.run(cfg, {"title": "t"}, [], skip=True, name="claude")  # 건너뛰기 forces steps too
    assert "not allowed" in cli[-1]


def test_cli_missing_and_failing(cfg, monkeypatch):
    monkeypatch.setattr(breakdown, "cli_status", lambda cfg: {"found": False, "logged_in": False})
    with pytest.raises(breakdown.BreakdownError) as e:
        breakdown.run(cfg, {"title": "t"}, name="claude")
    assert e.value.code == "no_cli"
    monkeypatch.setattr(breakdown, "cli_status", lambda cfg: {"found": True, "logged_in": True})
    monkeypatch.setattr(claude, "run_text", lambda *a, **k: (_ for _ in ()).throw(claude.ClaudeError("not logged in")))
    with pytest.raises(breakdown.BreakdownError) as e:
        breakdown.run(cfg, {"title": "t"}, name="claude")
    assert e.value.code == "cli" and "다시" not in breakdown.message(e.value) and "/login" in breakdown.message(e.value)


# ---------- provider choice ----------

def test_provider_order_and_pick(cfg, monkeypatch):
    monkeypatch.setattr(breakdown, "cli_status", lambda cfg: {"found": False, "logged_in": False})
    assert breakdown.provider(cfg) is None
    with pytest.raises(breakdown.BreakdownError) as e:
        breakdown.run(cfg, {"title": "t"})
    assert e.value.code == "no_provider"
    monkeypatch.setattr(breakdown, "cli_status", lambda cfg: {"found": True, "logged_in": True})
    assert breakdown.provider(cfg) == "claude"
    ai.update(gemini={"key": "AIza" + "x" * 30, "model": "gemini-9-flash"})
    assert breakdown.provider(cfg) == "gemini"
    ai.update(chatgpt={"access_token": "a", "refresh_token": "r", "scopes": ["openid"]})
    assert breakdown.provider(cfg) == "gemini"  # signed in, but plan use not granted
    ai.update(chatgpt={"access_token": "a", "refresh_token": "r", "scopes": [ai.PLAN_SCOPE]})
    assert breakdown.provider(cfg) == "chatgpt"
    breakdown.pick("claude")
    assert breakdown.provider(cfg) == "claude"
    ai.update(gemini=None)
    breakdown.pick("gemini")  # picked but gone: back to the order
    assert breakdown.provider(cfg) == "chatgpt"
    with pytest.raises(ValueError):
        breakdown.pick("bard")


# ---------- secrets storage ----------

def gem_http(models=None, fail=None):
    calls = []

    def http(method, url, headers=None, body=None, form=None, timeout=0, raw=False):
        calls.append((method, url, headers, body))
        if fail:
            raise ai._HTTPError(*fail)
        if url.endswith("/models?pageSize=1000"):
            return {"models": models if models is not None else [
                {"name": "models/gemini-9-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-9.5-flash-preview", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-9.5-flash-lite", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-8-flash", "supportedGenerationMethods": ["generateContent"]},
                {"name": "models/gemini-9-pro", "supportedGenerationMethods": ["generateContent"]}]}
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(S)}]}, "finishReason": "STOP"}]}
    return http, calls


def test_gemini_key_stored_locally_masked(cfg, monkeypatch, vault):
    http, calls = gem_http()
    monkeypatch.setattr(ai, "http", http)
    key = "AIzaSyD" + "k" * 25 + "a1b2"
    st = ai.gemini_connect(key)
    assert st == {"connected": True, "key": "AIza…a1b2", "model": "gemini-9-flash"}  # stable before preview, no lite
    assert calls[0][2] == {"x-goog-api-key": key}
    p = ai.path()
    assert (os.name == "nt" or stat.S_IMODE(os.stat(p).st_mode) == 0o600) and not p.is_relative_to(vault)  # Windows: no POSIX modes
    assert not any(key in f.read_text(encoding="utf-8", errors="ignore") for f in vault.rglob("*") if f.is_file())
    a = app_mod.App()
    for out in (a.ai_status(), a.settings_view({})):
        assert key not in json.dumps(out) and "AIza…a1b2" in json.dumps(out, ensure_ascii=False)


def test_gemini_request_and_parse(cfg, monkeypatch):
    http, calls = gem_http()
    monkeypatch.setattr(ai, "http", http)
    ai.update(gemini={"key": "AIza" + "x" * 30, "model": "gemini-9-flash"})
    out = breakdown.run(cfg, {"title": "write report"}, name="gemini")
    assert out["kind"] == "steps"
    m, url, h, body = calls[-1]
    assert url.endswith("/models/gemini-9-flash:generateContent") and body["generationConfig"]["responseMimeType"] == "application/json"
    sch = body["generationConfig"]["responseSchema"]
    assert sch["type"] == "OBJECT" and "additionalProperties" not in json.dumps(sch)


@pytest.mark.parametrize("fail,code", [((400, {"error": {"status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}}), "bad_key"),
                                       ((429, {"error": {"status": "RESOURCE_EXHAUSTED"}}), "quota"), ((503, {}), "busy")])
def test_gemini_errors(fail, code, monkeypatch):
    http, _ = gem_http(fail=fail)
    monkeypatch.setattr(ai, "http", http)
    with pytest.raises(ai.AIError) as e:
        ai.gemini_connect("AIza" + "x" * 30)
    assert e.value.code == code and not ai.gemini_status()["connected"]


def test_gemini_blocked_and_cut():
    with pytest.raises(ai.AIError, match="SAFETY") as e:
        ai.gemini_text({"candidates": [{"finishReason": "SAFETY"}]})
    assert e.value.code == "refusal"
    with pytest.raises(ai.AIError) as e:
        ai.gemini_text({"candidates": [{"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "{"}]}}]})
    assert e.value.code == "truncated"
    assert ai.gemini_text({"candidates": [{"content": {"parts": [{"text": "t", "thought": True}, {"text": "{}"}]}}]}) == "{}"


# ---------- ChatGPT sign-in ----------

def _prime(bits):
    while True:
        n = random.getrandbits(bits) | (1 << bits - 1) | 1
        if all(pow(a, n - 1, n) == 1 for a in (2, 3, 5, 7, 11, 13, 17, 19, 23)):
            return n


def rsa_key():
    random.seed(7)
    e = 65537
    while True:
        p, q = _prime(512), _prime(512)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e:
            return p * q, e, pow(e, -1, phi)


N, E, D = rsa_key()


def b64(x: bytes) -> str:
    return base64.urlsafe_b64encode(x).rstrip(b"=").decode()


def id_token(claims, kid="k1"):
    h = b64(json.dumps({"alg": "RS256", "kid": kid}).encode())
    p = b64(json.dumps(claims).encode())
    k = (N.bit_length() + 7) // 8
    t = ai._SHA256_PREFIX + hashlib.sha256(f"{h}.{p}".encode()).digest()
    em = b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t
    return f"{h}.{p}.{b64(pow(int.from_bytes(em, 'big'), D, N).to_bytes(k, 'big'))}"


JWKS = ("https://auth.openai.com", [{"kty": "RSA", "kid": "k1", "n": b64(N.to_bytes((N.bit_length() + 7) // 8, "big")), "e": b64(E.to_bytes(3, "big"))}])


def test_authorize_url_pkce_and_state(monkeypatch):
    url = ai.gpt_start(47327)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    pend = ai.load()["chatgpt_pending"]
    assert url.startswith(ai.AUTHORIZE) and q["client_id"] == "dynamic_agent_client" and q["agent_name_hint"] == "Dopa"
    assert q["redirect_uri"] == "http://127.0.0.1:47327/auth/callback" and q["scope"] == ai.SCOPE and q["resource"] == ai.RESOURCE
    assert q["code_challenge_method"] == "S256" and q["code_challenge"] == b64(hashlib.sha256(pend["verifier"].encode()).digest())
    assert q["state"] == pend["state"] and q["nonce"] == pend["nonce"] and q["ext_agent_host_id"] == ai.host_id()
    q2 = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(ai.gpt_start(47327)).query))
    assert q2["state"] != q["state"] and q2["code_challenge"] != q["code_challenge"]  # fresh per attempt


def test_callback_rejects_bad_state():
    ai.gpt_start(5000)
    with pytest.raises(ai.AIError) as e:
        ai.gpt_callback({"state": "nope", "code": "c"})
    assert e.value.code == "gpt_state"
    assert ai.load().get("chatgpt_pending")  # a forged callback does not burn the real one
    st = ai.load()["chatgpt_pending"]["state"]
    with pytest.raises(ai.AIError) as e:
        ai.gpt_callback({"state": st, "error": "access_denied"})
    assert e.value.code == "gpt_denied" and not ai.load().get("chatgpt_pending")


def signin(monkeypatch, scope=None, port=5000):
    url = ai.gpt_start(port)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
    pend = ai.load()["chatgpt_pending"]
    sent = []

    def http(method, u, headers=None, body=None, form=None, timeout=0, raw=False):
        sent.append(form)
        return {"access_token": "AT1", "refresh_token": "RT1", "expires_in": 3600, "token_type": "Bearer",
                "scope": scope or ai.SCOPE, "id_token": id_token({"iss": JWKS[0], "aud": "oaiapp_123", "sub": "user-1",
                                                                 "email": "me@example.com", "nonce": pend["nonce"],
                                                                 "exp": time.time() + 600})}
    monkeypatch.setattr(ai, "http", http)
    monkeypatch.setattr(ai, "_jwks", lambda: JWKS)
    ai.gpt_callback({"state": q["state"], "code": "CODE", "client_id": "oaiapp_123", "scope": (scope or ai.SCOPE).replace(" ", "+")})
    return sent, pend


def test_callback_exchanges_code_and_keeps_client(monkeypatch, vault):
    sent, pend = signin(monkeypatch)
    f = sent[0]
    assert f["grant_type"] == "authorization_code" and f["client_id"] == "oaiapp_123" and f["code_verifier"] == pend["verifier"]
    assert f["redirect_uri"] == pend["redirect_uri"] and f["resource"] == ai.RESOURCE
    rec = ai.load()["chatgpt"]
    assert rec["client_id"] == "oaiapp_123" and rec["subject"] == "user-1" and rec["refresh_token"] == "RT1"
    assert ai.gpt_status() == {"connected": True, "email": "me@example.com", "plan": True, "model": None}
    assert (os.name == "nt" or stat.S_IMODE(os.stat(ai.path()).st_mode) == 0o600) and not ai.path().is_relative_to(vault)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(ai.gpt_start(5001)).query))  # next sign-in: the issued client
    assert q["client_id"] == "oaiapp_123" and "agent_name_hint" not in q and q["id_token_hint"] == rec["id_token"]


def test_plan_scope_must_be_granted(monkeypatch):
    signin(monkeypatch, scope="openid profile email offline_access resource.invoke")
    assert ai.gpt_status()["plan"] is False
    with pytest.raises(ai.AIError) as e:
        ai.gpt_token()
    assert e.value.code == "gpt_not_eligible"


def test_id_token_checks():
    good = {"iss": JWKS[0], "aud": "c", "nonce": "n", "exp": time.time() + 60}
    assert ai.verify_id_token(id_token(good), "c", "n", JWKS)["aud"] == "c"
    for bad in ({**good, "nonce": "x"}, {**good, "aud": "other"}, {**good, "exp": 1}, {**good, "iss": "https://evil"}):
        with pytest.raises(ai.AIError):
            ai.verify_id_token(id_token(bad), "c", "n", JWKS)
    t = id_token(good)
    with pytest.raises(ai.AIError):  # tampered payload
        ai.verify_id_token(t.split(".")[0] + "." + b64(json.dumps({**good, "aud": "c2"}).encode()) + "." + t.split(".")[2], "c2", "n", JWKS)


def test_refresh_near_expiry_and_terminal(monkeypatch):
    ai.update(chatgpt={"client_id": "oaiapp_1", "access_token": "old", "refresh_token": "R1", "expires_at": int(time.time()) + 30,
                       "scopes": ai.SCOPE.split()})
    sent = []

    def http(method, u, headers=None, body=None, form=None, timeout=0, raw=False):
        sent.append(form)
        return {"access_token": "new", "refresh_token": "R2", "expires_in": 3600}
    monkeypatch.setattr(ai, "http", http)
    assert ai.gpt_token() == "new"
    assert sent[0] == {"grant_type": "refresh_token", "client_id": "oaiapp_1", "refresh_token": "R1", "resource": ai.RESOURCE}
    assert ai.load()["chatgpt"]["refresh_token"] == "R2" and ai.gpt_token() == "new" and len(sent) == 1  # fresh: no second refresh
    ai.update(chatgpt={**ai.load()["chatgpt"], "expires_at": 0})
    monkeypatch.setattr(ai, "http", lambda *a, **k: (_ for _ in ()).throw(ai._HTTPError(400, {"error": "refresh_token_reused"})))
    with pytest.raises(ai.AIError) as e:
        ai.gpt_token()
    assert e.value.code == "gpt_signin" and not ai.load()["chatgpt"]["refresh_token"]


def sse(*events):
    return io.BytesIO("".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events).encode())


def test_responses_stream_to_json(cfg, monkeypatch):
    ai.update(chatgpt={"client_id": "c", "access_token": "AT", "refresh_token": "R", "expires_at": int(time.time()) + 3000,
                       "scopes": ai.SCOPE.split()})
    bodies = []
    text = json.dumps(S)

    def http(method, u, headers=None, body=None, form=None, timeout=0, raw=False):
        if u.endswith("/models"):
            return {"models": [{"slug": "gpt-big", "visibility": "list"}, {"slug": "gpt-hidden-mini", "visibility": "hide"},
                               {"slug": "gpt-x-mini", "visibility": "list"}]}
        bodies.append((headers, body))
        return sse({"type": "response.created"}, {"type": "response.output_text.delta", "delta": text[:20]},
                   {"type": "response.output_text.delta", "delta": text[20:]}, {"type": "response.completed"})
    monkeypatch.setattr(ai, "http", http)
    out = breakdown.run(cfg, {"title": "write report"}, name="chatgpt")
    assert out["kind"] == "steps"
    h, b = bodies[0]
    assert h["authorization"] == "Bearer AT" and b["store"] is False and b["stream"] is True and b["model"] == "gpt-x-mini"
    assert not {"max_output_tokens", "temperature", "top_p"} & set(b) and b["instructions"] == breakdown.SYSTEM


def test_sse_errors():
    with pytest.raises(ai.AIError) as e:
        ai.sse_text(sse({"type": "response.output_text.delta", "delta": "{"},
                        {"type": "response.failed", "response": {"error": {"code": "subscription_sharing_usage_limit_exceeded"}}}))
    assert e.value.code == "gpt_limit"
    with pytest.raises(ai.AIError) as e:
        ai.sse_text(sse({"type": "response.output_text.delta", "delta": "{}"}))  # no response.completed
    assert e.value.code == "gpt_unavailable"
    assert ai._gpt_error(403, "subscription_sharing_user_not_eligible").code == "gpt_not_eligible"
    assert ai._gpt_error(401, "").code == "gpt_signin"


# ---------- the phone relay ----------

def test_merge_rule_newer_job_wins_and_removal_kept():
    base = {"ai": {"j": {"id": "j", "status": "pending", "at": "2026-12-05T10:00:00+09:00"}}}
    pc = {"ai": {"j": {"id": "j", "status": "steps", "at": "2026-12-05T10:01:00+09:00"}}}
    phone = {"ai": {"j": {"id": "j", "status": "pending", "at": "2026-12-05T10:00:00+09:00"},
                    "k": {"id": "k", "status": "pending", "at": "2026-12-05T10:02:00+09:00"}}}
    out = gitmerge.merge_state(base, phone, pc)
    assert out["ai"]["j"]["status"] == "steps" and "k" in out["ai"]
    gone = gitmerge.merge_state(base, {"ai": {}}, base)  # the phone used it; the other side never changed it
    assert gone["ai"] == {}
    assert gitmerge.merge_state({}, {"ai_pc": {"at": "1"}}, {"ai_pc": {"at": "2", "by": "pc"}})["ai_pc"]["by"] == "pc"


def test_expiry():
    st = {"ai": {}}
    breakdown.ask(st, {"id": "t1", "title": "a"})
    old = breakdown.ask(st, {"id": "t2", "title": "b"})
    old["at"] = util.iso(util.now() - dt.timedelta(hours=25))
    assert breakdown.prune(st) and list(st["ai"]) == [breakdown.ask(st, {"id": "t1", "title": "a"})["id"]]


def test_phone_desktop_lifecycle(cfg, cli, vault):
    """phone writes a job -> (git) -> desktop answers with its CLI -> (git) -> phone reads, answers, gets steps, adds them."""
    phone = store.load(cfg=cfg)
    base = json.loads(json.dumps(phone))
    t = todo.tasks(vault / "TODO.md")[0]
    job = breakdown.ask(phone, {"id": t["id"], "title": t["title"], "area": t["area"]})
    store.save(gitmerge.merge_state(base, phone, store.load(cfg=cfg)), cfg=cfg)   # the push reaches the PC
    assert breakdown.process(cfg, host="pc1") == 1
    disk = store.load(cfg=cfg)
    phone = gitmerge.merge_state(base, phone, disk)                                # the phone pulls
    j = phone["ai"][job["id"]]
    assert j["status"] == "questions" and j["by"] == "pc1" and phone["ai_pc"]["by"] == "pc1"
    base = json.loads(json.dumps(phone))
    breakdown.ask(phone, {"id": t["id"], "title": t["title"]}, [{"questions": j["result"]["questions"], "answers": {"q1": "Weekly"}}])
    store.save(gitmerge.merge_state(base, phone, store.load(cfg=cfg)), cfg=cfg)
    breakdown.process(cfg, host="pc1")
    phone = gitmerge.merge_state(base, phone, store.load(cfg=cfg))
    assert phone["ai"][job["id"]]["status"] == "steps" and len(phone["ai"][job["id"]]["result"]["steps"]) == 3
    base = json.loads(json.dumps(phone))
    breakdown.finish(phone, job["id"])                                              # steps added: the job goes
    store.save(gitmerge.merge_state(base, phone, store.load(cfg=cfg)), cfg=cfg)
    assert store.load(cfg=cfg)["ai"] == {}


def test_process_skips_job_changed_meanwhile(cfg, monkeypatch):
    st = store.load(cfg=cfg)
    job = breakdown.ask(st, {"id": "t", "title": "x"})
    store.save(st, cfg=cfg)

    def answer(cfg_, j):  # the phone re-asks while the CLI runs
        s2 = store.load(cfg=cfg)
        s2["ai"][j["id"]]["at"] = "2099-01-01T00:00:00+00:00"
        store.save(s2, cfg=cfg)
        return {"status": "steps", "result": S}
    monkeypatch.setattr(breakdown, "answer", answer)
    assert breakdown.process(cfg) == 0 and store.load(cfg=cfg)["ai"][job["id"]]["status"] == "pending"


def test_relay_error_is_written_back(cfg, monkeypatch):
    monkeypatch.setattr(breakdown, "cli_status", lambda cfg: {"found": True, "logged_in": True})
    monkeypatch.setattr(claude, "run_text", lambda *a, **k: claude.Run(text="no json here"))
    st = store.load(cfg=cfg)
    job = breakdown.ask(st, {"id": "t", "title": "x"})
    store.save(st, cfg=cfg)
    breakdown.process(cfg)
    j = store.load(cfg=cfg)["ai"][job["id"]]
    assert j["status"] == "error" and j["result"]["code"] == "bad_output" and j["result"]["error"]


def test_adopt_remote_jobs(cfg):
    n = breakdown.adopt(cfg, {"ai-1": {"id": "ai-1", "status": "pending", "title": "x", "at": util.iso()},
                              "ai-2": {"id": "ai-2", "status": "steps", "at": util.iso()}})
    assert n == 1 and list(store.load(cfg=cfg)["ai"]) == ["ai-1"]


# ---------- the app ----------

def test_app_breakdown_desktop_and_add_steps(cfg, cli, vault, monkeypatch):
    monkeypatch.setattr(app_mod.App, "cfg", lambda self: cfg)
    a = app_mod.App()
    r = a.todo_add({"text": "주간 보고서 쓰기"})
    tid = r["id"]
    assert any(t["id"] == tid and t["title"] == "주간 보고서 쓰기" for t in todo.tasks(vault / "TODO.md"))
    q = a.ai_breakdown({"id": tid})
    assert q["ok"] and q["kind"] == "questions" and q["by"] == "claude"
    s = a.ai_breakdown({"id": tid, "history": [{"questions": q["questions"], "answers": {"q1": "Weekly"}}]})
    assert s["kind"] == "steps"
    a.todo_children({"id": tid, "steps": s["steps"]})
    kids = [t for t in todo.tasks(vault / "TODO.md") if t["parent"] == tid]
    assert [k["title"] for k in kids] == [x["title"] for x in S["steps"]] and [k["est"] for k in kids] == [5, 10, 5]


def test_app_breakdown_error_is_plain(cfg, monkeypatch):
    monkeypatch.setattr(app_mod.App, "cfg", lambda self: cfg)
    monkeypatch.setattr(breakdown, "cli_status", lambda cfg: {"found": False, "logged_in": False})
    tid = todo.tasks(cfg and __import__("pathlib").Path(cfg["vault"]) / "TODO.md")[0]["id"]
    r = app_mod.App().ai_breakdown({"id": tid})
    assert r == {"ok": False, "code": "no_provider", "error": breakdown.message(ai.AIError("no_provider")), "detail": ""}


def test_app_phone_leaves_a_job(cfg, monkeypatch, vault):
    monkeypatch.setattr(app_mod.App, "cfg", lambda self: cfg)
    monkeypatch.setattr(breakdown.mobile, "enabled", lambda: True)
    a = app_mod.App()
    a.pusher = object()  # phone
    tid = todo.tasks(vault / "TODO.md")[0]["id"]
    r = a.ai_breakdown({"id": tid})
    assert r["kind"] == "waiting" and store.load(cfg=cfg)["ai"][r["job"]]["status"] == "pending"
    assert a.view()["ai"][0]["task_id"] == tid
    a.ai_done({"job": r["job"]})
    assert store.load(cfg=cfg)["ai"] == {}


def test_desktop_relay_on_poll(cfg, cli, monkeypatch):
    monkeypatch.setattr(app_mod.App, "cfg", lambda self: cfg)
    monkeypatch.setattr(breakdown, "remote_jobs", lambda c, last: (last, {}))
    monkeypatch.setattr(app_mod.threading, "Thread", lambda target, daemon: type("T", (), {"start": lambda self: target()})())
    st = store.load(cfg=cfg)
    job = breakdown.ask(st, {"id": "t", "title": "x"})
    store.save(st, cfg=cfg)
    a = app_mod.App()
    a.view()
    assert store.load(cfg=cfg)["ai"][job["id"]]["status"] == "pending"  # not a serving desktop app: nothing runs
    a.relay = True
    a.view()
    assert store.load(cfg=cfg)["ai"][job["id"]]["status"] == "questions" and a.ai_peek


def _git(d, *a):
    import subprocess
    return subprocess.run(["git", "-C", str(d), "-c", "user.email=t@e", "-c", "user.name=t", *a],
                          check=True, capture_output=True, text=True).stdout


def test_remote_jobs_reads_upstream_without_touching_the_tree(tmp_path, cfg, vault):
    import shutil
    import subprocess
    if not shutil.which("git"):
        pytest.skip("no git")
    remote, other = tmp_path / "remote.git", tmp_path / "other"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    _git(vault, "init", "-q", "-b", "main")
    _git(vault, "add", "-A")
    _git(vault, "commit", "-qm", "init")
    _git(vault, "remote", "add", "origin", str(remote))
    _git(vault, "push", "-q", "-u", "origin", "main")
    subprocess.run(["git", "clone", "-q", str(remote), str(other)], check=True)
    st = {"ai": {}}
    breakdown.ask(st, {"id": "t", "title": "from the phone"})
    (other / ".workboard").mkdir(exist_ok=True)
    (other / ".workboard" / "state.json").write_text(json.dumps(st), encoding="utf-8")
    _git(other, "add", "-A")
    _git(other, "commit", "-qm", "job")
    _git(other, "push", "-q")
    before = _git(vault, "status", "--porcelain")
    head, jobs = breakdown.remote_jobs(cfg, None)
    assert [j["title"] for j in jobs.values()] == ["from the phone"] and _git(vault, "status", "--porcelain") == before
    assert breakdown.remote_jobs(cfg, head) == (head, {})  # nothing moved: no fetch


def test_host_id_is_urn_uuid_and_replaces_old_hex(tmp_path, monkeypatch):
    from dopa import ai
    ai.update(host_id="0123456789abcdef0123456789abcdef")  # what older builds stored
    h = ai.host_id()
    assert h.startswith("urn:uuid:") and len(h) == len("urn:uuid:") + 36 and ai.host_id() == h


def test_clipkey_returns_only_key_shaped_text(monkeypatch):
    import subprocess
    from dopa import app as app_mod
    key = "AIza" + "B" * 35
    out = {"v": "some private note"}
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, stdout=out["v"], stderr=""))
    a = app_mod.App.__new__(app_mod.App)
    assert a.ai_clipkey()["key"] is None  # never hands other clipboard text to the page
    out["v"] = key + "\n"
    assert a.ai_clipkey()["key"] == key


def test_job_times_increase_on_a_coarse_clock(monkeypatch):
    """Windows' clock can return the same time twice: a re-ask must still be newer, or the merge drops it."""
    fixed = util.now()
    monkeypatch.setattr(breakdown.util, "now", lambda: fixed)
    st = {"ai": {}}
    a = breakdown.ask(st, {"id": "t1", "title": "a"})["at"]
    b = breakdown.ask(st, {"id": "t1", "title": "a"}, [{"questions": [], "answers": {}}])["at"]
    assert b > a
