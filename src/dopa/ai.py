"""AI sign-ins for the breakdown: ChatGPT (Sign in with ChatGPT, plan usage), a Gemini API key, and the HTTP they use.

Secrets live in one file in the state dir (mode 600), never in the vault (it syncs) and never in API answers.
Plain urllib: no SDKs, so the Android app stays small.
"""
import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import uuid
import urllib.request

from . import config


class AIError(RuntimeError):
    """code: an i18n key suffix (ai_<code>); detail: for the log line under Details, never a secret."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code, self.detail = code, detail


# ---------- the secrets file ----------

_LOCK = threading.Lock()


def path():
    return config.mode_dir() / "ai.json"  # per mode: personal keys never serve work, nor the other way


def load() -> dict:
    try:
        return json.loads(path().read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return {}


def save(d: dict):
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f".{p.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)  # owner only from the first byte
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


def update(**kw) -> dict:
    with _LOCK:
        d = load()
        for k, v in kw.items():
            if v is None:
                d.pop(k, None)
            else:
                d[k] = v
        save(d)
        return d


def masked(s: str | None) -> str | None:
    return f"{s[:4]}…{s[-4:]}" if s and len(s) > 10 else ("…" if s else None)


# ---------- HTTP ----------

def http(method: str, url: str, *, headers: dict | None = None, body=None, form: dict | None = None,
         timeout: int = 60, raw: bool = False):
    """JSON in, JSON out (raw=True: the open response, for a stream). HTTP errors raise _HTTPError."""
    h = {"user-agent": "dopa", **(headers or {})}
    data = None
    if form is not None:
        data, h["content-type"] = urllib.parse.urlencode(form).encode(), "application/x-www-form-urlencoded"
    elif body is not None:
        data, h["content-type"] = json.dumps(body).encode(), "application/json"
    req = urllib.request.Request(url, method=method, headers=h, data=data)
    try:
        r = urllib.request.urlopen(req, timeout=timeout)  # noqa: S310 - fixed https hosts
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read() or b"{}")
        except ValueError:
            j = {}
        raise _HTTPError(e.code, j) from None
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise AIError("network", str(getattr(e, "reason", e))[:200]) from None
    if raw:
        return r
    with r:
        return json.loads(r.read() or b"{}")


class _HTTPError(Exception):
    def __init__(self, status: int, body: dict):
        super().__init__(f"HTTP {status}")
        self.status, self.body = status, body if isinstance(body, dict) else {}

    def err(self) -> dict:
        e = self.body.get("error")
        return e if isinstance(e, dict) else {"code": e} if isinstance(e, str) else {}


# ======================= Gemini (Google AI Studio key) =======================

GEMINI = "https://generativelanguage.googleapis.com/v1beta"


def _gemini_error(e: _HTTPError) -> AIError:
    er = e.err()
    reason = json.dumps(er.get("details") or "") + str(er.get("status") or "")
    if e.status == 429:
        return AIError("quota", "HTTP 429")
    if e.status in (401, 403) or (e.status == 400 and "API_KEY_INVALID" in reason):
        return AIError("bad_key", f"HTTP {e.status}")
    if e.status >= 500:
        return AIError("busy", f"HTTP {e.status}")
    return AIError("bad_request", f"HTTP {e.status} {str(er.get('message') or '')[:160]}")


def _version(name: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", name.split("/")[-1])[:3])


def gemini_pick(models: list) -> str | None:
    """A current Flash model for generateContent: stable before preview, newest version first, not lite/image/tts."""
    ok = [m["name"] for m in models if isinstance(m, dict) and "generateContent" in (m.get("supportedGenerationMethods") or [])
          and "flash" in m.get("name", "") and not re.search(r"lite|image|tts|live|audio|embed|thinking|exp", m.get("name", ""))]
    ok.sort(key=lambda n: (("preview" not in n), _version(n)), reverse=True)
    return ok[0].split("/", 1)[-1] if ok else None


def gemini_connect(key: str) -> dict:
    """Check the key with models.list (free) and keep it with the chosen model."""
    key = (key or "").strip()
    if len(key) < 20 or not key.isascii() or any(c.isspace() for c in key):
        raise AIError("key_format")
    try:
        r = http("GET", f"{GEMINI}/models?pageSize=1000", headers={"x-goog-api-key": key}, timeout=20)
    except _HTTPError as e:
        raise _gemini_error(e) from None
    model = gemini_pick(r.get("models") or [])
    if not model:
        raise AIError("no_model")
    update(gemini={"key": key, "model": model, "at": int(time.time())})
    return gemini_status()


def gemini_status() -> dict:
    g = load().get("gemini") or {}
    return {"connected": bool(g.get("key")), "key": masked(g.get("key")), "model": g.get("model")}


def _gemini_schema(s):
    """JSON Schema -> the OpenAPI subset responseSchema takes (upper-case types, no additionalProperties)."""
    if isinstance(s, dict):
        out = {k: _gemini_schema(v) for k, v in s.items() if k != "additionalProperties"}
        if isinstance(s.get("type"), str):
            out["type"] = s["type"].upper()
        return out
    if isinstance(s, list):
        return [_gemini_schema(x) for x in s]
    return s


def gemini_ask(system: str, user: str, schema: dict) -> str:
    g = load().get("gemini") or {}
    if not g.get("key"):
        raise AIError("no_provider")
    body = {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {"responseMimeType": "application/json", "responseSchema": _gemini_schema(schema)}}
    try:
        r = http("POST", f"{GEMINI}/models/{g.get('model') or 'gemini-flash-latest'}:generateContent",
                 headers={"x-goog-api-key": g["key"]}, body=body, timeout=90)
    except _HTTPError as e:
        raise _gemini_error(e) from None
    return gemini_text(r)


def gemini_text(r: dict) -> str:
    if (r.get("promptFeedback") or {}).get("blockReason"):
        raise AIError("refusal", str(r["promptFeedback"]["blockReason"]))
    c = (r.get("candidates") or [{}])[0]
    fr = c.get("finishReason")
    if fr in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"):
        raise AIError("refusal", fr)
    if fr == "MAX_TOKENS":
        raise AIError("truncated")
    text = "".join(p.get("text", "") for p in (c.get("content") or {}).get("parts") or [] if not p.get("thought"))
    if not text:
        raise AIError("bad_output", f"empty ({fr})")
    return text


# ======================= ChatGPT (Sign in with ChatGPT, plan usage) =======================

AUTH = "https://auth.openai.com"
AUTHORIZE = AUTH + "/api/accounts/authorize"
TOKEN = AUTH + "/api/accounts/oauth/token"
OPENAI = "https://api.openai.com/v1"
RESOURCE = "https://api.openai.com/v1"
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
PLAN_SCOPE = "chatgpt.tokens.use.direct"
DYNAMIC = "dynamic_agent_client"
APP_NAME = "Dopa"
CALLBACK = "/auth/callback"
PENDING_TTL = 600
_REFRESH = threading.Lock()  # the refresh token rotates: one refresh at a time
TERMINAL = {"invalid_grant", "invalid_refresh_token", "token_expired", "refresh_token_expired",
            "refresh_token_invalidated", "refresh_token_reused"}


def b64url(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def pkce() -> tuple[str, str]:
    v = b64url(secrets.token_bytes(48))
    return v, b64url(hashlib.sha256(v.encode()).digest())


HOST_FORMS = ("urn:uuid:", "urn:ietf:params:oauth:jwk-thumbprint:", "did:key:")


def host_id() -> str:
    """Opaque, stable per install. OpenAI accepts only these forms; an older bare hex id is replaced."""
    d = load()
    if not str(d.get("host_id") or "").startswith(HOST_FORMS):
        d = update(host_id=f"urn:uuid:{uuid.uuid4()}")
    return d["host_id"]


def gpt_start(port: int) -> str:
    """A fresh authorize URL (new state, nonce, verifier each time). Redirect: this server on 127.0.0.1."""
    gpt = load().get("chatgpt") or {}
    client = gpt.get("client_id")
    verifier, challenge = pkce()
    redirect = f"http://127.0.0.1:{port}{CALLBACK}"
    pend = {"state": secrets.token_urlsafe(24), "nonce": secrets.token_urlsafe(24), "verifier": verifier,
            "redirect_uri": redirect, "client_id": client, "at": int(time.time())}
    update(chatgpt_pending=pend)
    q = {"client_id": client or DYNAMIC, "ext_agent_host_id": host_id(), "response_type": "code",
         "redirect_uri": redirect, "scope": SCOPE, "resource": RESOURCE, "state": pend["state"],
         "nonce": pend["nonce"], "code_challenge_method": "S256", "code_challenge": challenge}
    if not client:
        q["agent_name_hint"] = APP_NAME
    elif gpt.get("id_token"):
        q["id_token_hint"] = gpt["id_token"]
    return AUTHORIZE + "?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)


def gpt_callback(params: dict) -> dict:
    """The browser came back to /auth/callback. Validates state first, then exchanges the code."""
    d = load()
    pend = d.get("chatgpt_pending") or {}
    if not pend or not secrets.compare_digest(str(params.get("state") or ""), str(pend.get("state") or "")):
        raise AIError("gpt_state")
    update(chatgpt_pending=None)  # one use
    if time.time() - pend.get("at", 0) > PENDING_TTL:
        raise AIError("gpt_state", "expired")
    if params.get("error"):
        raise AIError("gpt_denied", str(params.get("error"))[:60])
    client = pend.get("client_id")
    got = params.get("client_id")
    if client and got and got != client:
        raise AIError("gpt_state", "client id changed")
    client = client or got
    if not client or client == DYNAMIC or not params.get("code"):
        raise AIError("gpt_state", "registration incomplete")
    try:
        tok = http("POST", TOKEN, form={"grant_type": "authorization_code", "client_id": client, "code": params["code"],
                                        "code_verifier": pend["verifier"], "redirect_uri": pend["redirect_uri"],
                                        "resource": RESOURCE}, timeout=30)
    except _HTTPError as e:
        raise AIError("gpt_signin", f"token {e.status} {e.err().get('code') or e.body.get('error') or ''}") from None
    claims = verify_id_token(tok.get("id_token") or "", client, pend["nonce"])
    scopes = (tok.get("scope") or params.get("scope") or "").replace("+", " ").split()
    rec = {"client_id": client, "ext_agent_host_id": host_id(), "subject": claims.get("sub"), "email": claims.get("email"),
           "issuer": claims.get("iss"), "id_token": tok.get("id_token"), "access_token": tok.get("access_token"),
           "refresh_token": tok.get("refresh_token"), "token_type": tok.get("token_type"),
           "expires_at": int(time.time()) + int(tok.get("expires_in") or 3600), "scopes": scopes,
           "saved_at": int(time.time()), "model": None}
    update(chatgpt=rec)
    return gpt_status()


def gpt_status() -> dict:
    g = load().get("chatgpt") or {}
    return {"connected": bool(g.get("refresh_token") or g.get("access_token")), "email": g.get("email"),
            "plan": PLAN_SCOPE in (g.get("scopes") or []), "model": g.get("model")}


def gpt_logout():
    update(chatgpt=None, chatgpt_pending=None)


# ID token: RS256 checked against OpenAI's published keys (stdlib only: RSA verify is one pow()).

_JWKS: dict = {}


def _jwks() -> tuple[str, list]:
    if not _JWKS or time.time() - _JWKS.get("at", 0) > 3600:
        conf = http("GET", AUTH + "/.well-known/openid-configuration", timeout=20)
        _JWKS.update(issuer=conf.get("issuer"), keys=http("GET", conf["jwks_uri"], timeout=20).get("keys") or [],
                     at=time.time())
    return _JWKS["issuer"], _JWKS["keys"]


_SHA256_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


def rsa_verify(n: int, e: int, msg: bytes, sig: bytes) -> bool:
    k = (n.bit_length() + 7) // 8
    if len(sig) != k:
        return False
    em = pow(int.from_bytes(sig, "big"), e, n).to_bytes(k, "big")
    t = _SHA256_PREFIX + hashlib.sha256(msg).digest()
    return secrets.compare_digest(em, b"\x00\x01" + b"\xff" * (k - len(t) - 3) + b"\x00" + t)


def verify_id_token(tok: str, client: str, nonce: str, keys: tuple[str, list] | None = None) -> dict:
    try:
        h64, p64, s64 = tok.split(".")
        head, claims = json.loads(_unb64(h64)), json.loads(_unb64(p64))
    except ValueError:
        raise AIError("gpt_signin", "id token unreadable") from None
    issuer, jwks = keys or _jwks()
    key = next((k for k in jwks if k.get("kid") == head.get("kid") and k.get("kty") == "RSA"), None)
    if head.get("alg") != "RS256" or not key or not rsa_verify(int.from_bytes(_unb64(key["n"]), "big"),
                                                               int.from_bytes(_unb64(key["e"]), "big"),
                                                               f"{h64}.{p64}".encode(), _unb64(s64)):
        raise AIError("gpt_signin", "id token signature")
    aud = claims.get("aud")
    if claims.get("iss") != issuer or client not in (aud if isinstance(aud, list) else [aud]) \
            or claims.get("exp", 0) < time.time() - 60 or claims.get("nonce") != nonce:
        raise AIError("gpt_signin", "id token claims")
    return claims


def gpt_token() -> str:
    """A live access token, refreshed near expiry (serialized: refresh tokens rotate)."""
    with _REFRESH:
        g = load().get("chatgpt") or {}
        if not g.get("access_token"):
            raise AIError("no_provider")
        if PLAN_SCOPE not in (g.get("scopes") or []):
            raise AIError("gpt_not_eligible", "scope not granted")
        if g.get("expires_at", 0) - 120 > time.time():
            return g["access_token"]
        if not g.get("refresh_token"):
            raise AIError("gpt_signin", "no refresh token")
        try:
            tok = http("POST", TOKEN, form={"grant_type": "refresh_token", "client_id": g["client_id"],
                                            "refresh_token": g["refresh_token"], "resource": RESOURCE}, timeout=30)
        except _HTTPError as e:
            code = e.err().get("code") or e.body.get("error") or ""
            if code in TERMINAL:
                update(chatgpt={**g, "access_token": None, "refresh_token": None})
                raise AIError("gpt_signin", code) from None
            raise AIError("gpt_unavailable" if e.status >= 500 else "gpt_signin", f"refresh {e.status} {code}") from None
        g.update(access_token=tok["access_token"], refresh_token=tok.get("refresh_token") or g["refresh_token"],
                 expires_at=int(time.time()) + int(tok.get("expires_in") or 3600),
                 scopes=(tok.get("scope") or " ".join(g.get("scopes") or [])).split())
        update(chatgpt=g)
        return g["access_token"]


GPT_ERRORS = {"subscription_sharing_usage_limit_exceeded": "gpt_limit", "subscription_sharing_user_not_eligible": "gpt_not_eligible",
              "chatpass_v2_scope_not_authorized": "gpt_not_eligible", "chatpass_v2_invalid_authorization_context": "gpt_not_eligible",
              "subscription_sharing_usage_unavailable": "gpt_unavailable", "subscription_sharing_user_unavailable": "gpt_unavailable",
              "subscription_sharing_invalid_user": "gpt_signin", "subscription_sharing_unsupported_capability": "bad_request",
              "subscription_sharing_route_not_supported": "bad_request"}


def _gpt_error(status: int, code: str, detail: str = "") -> AIError:
    if code in GPT_ERRORS:
        return AIError(GPT_ERRORS[code], f"{code} {detail}"[:200])
    if status == 401:
        return AIError("gpt_signin", f"HTTP 401 {code}")
    if status == 403:
        return AIError("gpt_not_eligible", f"HTTP 403 {code}")
    if status == 429:
        return AIError("gpt_limit", f"HTTP 429 {code}")
    return AIError("gpt_unavailable" if status >= 500 else "bad_request", f"HTTP {status} {code}")


def gpt_model(token: str) -> str:
    g = load().get("chatgpt") or {}
    if g.get("model"):
        return g["model"]
    try:
        r = http("GET", OPENAI + "/models", headers={"authorization": f"Bearer {token}"}, timeout=20)
    except _HTTPError as e:
        raise _gpt_error(e.status, str(e.err().get("code") or "")) from None
    m = gpt_pick(r.get("models") or [])
    if not m:
        raise AIError("no_model")
    update(chatgpt={**(load().get("chatgpt") or {}), "model": m})
    return m


def gpt_pick(models: list) -> str | None:
    """visibility == "list", in server order; a small / fast one if there is one."""
    ms = [m for m in models if isinstance(m, dict) and m.get("visibility") == "list" and m.get("slug")]
    small = [m for m in ms if re.search(r"mini|nano|fast|lite|small", f"{m['slug']} {m.get('display_name') or ''}", re.I)]
    return (small or ms or [{}])[0].get("slug")


def sse_text(lines) -> str:
    """Responses stream -> the output text. Success only on response.completed."""
    out, done, ev = [], False, None
    for raw in lines:
        line = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw
        line = line.rstrip("\r\n")
        if line.startswith("event:"):
            ev = line[6:].strip()
            continue
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            j = json.loads(data)
        except ValueError:
            continue
        t = j.get("type") or ev
        if t == "response.output_text.delta":
            out.append(j.get("delta") or "")
        elif t == "response.completed":
            done = True
        elif t == "response.failed":
            er = (j.get("response") or {}).get("error") or {}
            raise _gpt_error(429 if "limit" in str(er.get("code")) else 500, str(er.get("code") or ""), str(er.get("message") or ""))
        elif t == "response.incomplete":
            raise AIError("truncated", str(((j.get("response") or {}).get("incomplete_details") or {}).get("reason") or ""))
        elif t == "error":
            er = j.get("error") if isinstance(j.get("error"), dict) else j
            raise _gpt_error(500, str(er.get("code") or ""), str(er.get("message") or ""))
    if not done:
        raise AIError("gpt_unavailable", "stream ended early")
    return "".join(out)


def gpt_ask(system: str, user: str, schema: dict) -> str:
    token = gpt_token()
    model = gpt_model(token)
    body = {"model": model, "instructions": system, "store": False, "stream": True,
            "input": [{"role": "user", "content": [{"type": "input_text", "text": user}]}],
            "text": {"format": {"type": "json_schema", "name": "breakdown", "schema": schema, "strict": True}}}
    for attempt in (0, 1):
        try:
            r = http("POST", OPENAI + "/responses", headers={"authorization": f"Bearer {token}",
                                                             "accept": "text/event-stream"}, body=body, timeout=120, raw=True)
        except _HTTPError as e:
            er = e.err()
            # text.format may not be offered in this flow: drop it once; the prompt asks for JSON anyway
            if not attempt and er.get("code") == "subscription_sharing_unsupported_capability" and "text" in str(er.get("param")):
                body.pop("text")
                continue
            raise _gpt_error(e.status, str(er.get("code") or ""), str(er.get("message") or "")[:120]) from None
        with r:
            return sse_text(r)
    raise AIError("bad_request")
