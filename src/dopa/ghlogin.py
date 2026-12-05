"""Home mode's own GitHub sign-in on the desktop (the phone's device flow, kept apart from work).

The token lives in the home mode folder (config.mode_dir("home")), which the work AI tools are denied, and never
in git's config or gh's keyring: git gets it per command through the environment (git_env).
"""
import base64
import threading
import time

from . import config, mobile, util

_login: dict = {"state": "idle"}
_LOCK = threading.Lock()


def _path():
    return config.mode_dir("home") / "github.json"


def _load() -> dict:
    return util.read_json(_path(), {}) or {}


def _save(d: dict):
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    util.write_json(p, d)
    try:
        p.chmod(0o600)
    except OSError:
        pass


def _keep(r: dict, fresh: bool = False):
    now, d = time.time(), ({} if fresh else _load())
    d["oauth"] = {"access": r["access_token"], "refresh": r.get("refresh_token"),
                  "exp": now + int(r["expires_in"]) if r.get("expires_in") else None}
    _save(d)


def start() -> dict:
    r = mobile._oauth_post({"_path": "/login/device/code", "client_id": mobile.client_id()})  # noqa: SLF001
    if r.get("error"):
        raise ValueError(r.get("error_description") or r["error"])
    _login.clear()
    _login.update(state="pending", user_code=r["user_code"], uri=r["verification_uri"], device_code=r["device_code"],
                  until=time.time() + int(r.get("expires_in", 900)))
    threading.Thread(target=_wait, args=(r["device_code"], int(r.get("interval", 5))), daemon=True).start()
    return status()


def _wait(device: str, interval: int):
    while _login.get("device_code") == device and time.time() < _login["until"]:
        time.sleep(interval)
        try:
            r = mobile._oauth_post({"_path": "/login/oauth/access_token", "client_id": mobile.client_id(),  # noqa: SLF001
                                    "device_code": device, "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        except (OSError, ValueError):
            continue
        err = r.get("error")
        if err == "authorization_pending":
            continue
        if err == "slow_down":
            interval = int(r.get("interval") or interval + 5)
            continue
        if err:
            _login.update(state="error", error=r.get("error_description") or err)
            return
        _keep(r, fresh=True)
        try:
            account()
        except (OSError, RuntimeError, mobile.ApiError):
            pass
        _login.update(state="done")
        return
    if _login.get("device_code") == device:
        _login.update(state="expired")


def token() -> str:
    with _LOCK:
        o = _load().get("oauth") or {}
        if not o.get("access"):
            raise RuntimeError("personal GitHub: not signed in")
        if o.get("exp") and time.time() > o["exp"] - 300 and o.get("refresh"):
            r = mobile._oauth_post({"_path": "/login/oauth/access_token", "client_id": mobile.client_id(),  # noqa: SLF001
                                    "grant_type": "refresh_token", "refresh_token": o["refresh"]})
            if r.get("error"):
                raise mobile.ApiError(401, "personal GitHub sign-in expired: sign in again")
            _keep(r)
            return r["access_token"]
        return o["access"]


def account() -> str | None:
    d = _load()
    if not d.get("oauth"):
        return None
    if not d.get("account"):
        me = mobile._http("GET", f"{mobile.API}/user", token=token()) or {}  # noqa: SLF001
        if me.get("login"):
            d = _load()
            d["account"] = me["login"]
            _save(d)
    return d.get("account")


def repos() -> list[dict]:
    tok, out = token(), []
    for inst in (mobile._http("GET", f"{mobile.API}/user/installations?per_page=100", token=tok) or {}).get("installations", []):  # noqa: SLF001
        r = mobile._http("GET", f"{mobile.API}/user/installations/{inst['id']}/repositories?per_page=100", token=tok) or {}  # noqa: SLF001
        out += [{"repo": x["full_name"], "branch": x.get("default_branch") or "main"} for x in r.get("repositories", [])]
    return out


def status() -> dict:
    d = _load()
    return {"signed_in": bool(d.get("oauth")), "account": d.get("account"),
            "login": {k: v for k, v in _login.items() if k != "device_code"},
            "install_url": f"{mobile.LOGIN}/apps/{mobile.APP_SLUG}/installations/new"}


def sign_out() -> dict:
    with _LOCK:
        _save({})
    _login.clear()
    _login["state"] = "idle"
    return status()


def git_env(tok: str) -> dict:
    """Environment that hands git the token for github.com for one command, without writing it anywhere."""
    basic = base64.b64encode(f"x-access-token:{tok}".encode()).decode()
    return {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}", "GIT_TERMINAL_PROMPT": "0"}
