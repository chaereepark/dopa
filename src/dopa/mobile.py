"""The Android app: the same server on the phone, with the vault mirrored through the GitHub API.

A phone has no git, so only the files Dopa reads and writes are kept: TODO.md, state.json, the OKR note and
the recent daily / weekly notes. Each sync pulls them, merges with the copy last seen (the same rules as the
desktop merge driver), and pushes one commit that only fast-forwards the branch.
"""
import base64
import datetime as dt
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import config, util

API = "https://api.github.com"
LOGIN = "https://github.com"
# The public "Dopa" GitHub App: sign-in on the phone without making a token by hand (device flow, no secret).
# Its client id is public by design; DOPA_GITHUB_CLIENT_ID points a fork at its own app.
APP_CLIENT_ID = "Iv23lizT4Rq6aFsR3Sqr"
APP_SLUG = "dopa-board"
STATE = ".workboard/state.json"
SYNC = threading.Lock()   # one sync at a time
WRITE = threading.Lock()  # held by each app edit, and by a sync while it writes the vault
_TOKEN = threading.Lock()  # one refresh at a time: GitHub rotates the refresh token on each use


def enabled() -> bool:
    return bool(config.env("MOBILE"))


def _settings_path() -> Path:
    return config.state_dir() / "mobile.json"


# per mode; the GitHub sign-in is shared, a hand-made token is not (a fine-grained one covers one repository)
SITE_KEYS = ("repo", "branch", "prefix", "last", "error", "conflicts", "token")


def settings(mode: str = "work") -> dict:
    """mobile.json. Work mode uses its top level; home mode its "home" part, over the shared sign-in."""
    s = util.read_json(_settings_path(), {}) or {}
    if mode == "work":
        return s
    return {**{k: v for k, v in s.items() if k not in SITE_KEYS and k not in config.MODES}, **(s.get(mode) or {})}


def _sync_root(mode: str = "work") -> Path:
    return config.state_dir() / ("sync" if mode == "work" else f"sync-{mode}")


def public(s: dict | None = None, mode: str = "work") -> dict:
    """What the page may see (never the token)."""
    s = settings(mode) if s is None else s
    return {"ready": bool(s.get("repo") and (s.get("token") or s.get("oauth"))), "repo": s.get("repo"),
            "branch": s.get("branch") or "main", "prefix": s.get("prefix") or "", "last": s.get("last"),
            "error": s.get("error"), "conflicts": s.get("conflicts") or [], "signed_in": bool(s.get("oauth")),
            "account": s.get("account") if s.get("oauth") else None,
            "can_sign_in": bool(client_id()), "install_url": f"{LOGIN}/apps/{APP_SLUG}/installations/new",
            "login": {k: v for k, v in _login.items() if k != "device_code"},
            "repos": _repos.get("list") if s.get("oauth") else None, "repos_error": _repos.get("error")}


class ApiError(RuntimeError):
    def __init__(self, code: int, msg: str):
        super().__init__(f"GitHub {code}: {msg}")
        self.code = code


def _http(method: str, url: str, body: dict | None = None, token: str | None = None) -> dict | list | None:
    """JSON in, JSON out; 404 -> None, other errors -> ApiError."""
    h = {"User-Agent": "dopa", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        h["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, method=method, headers=h,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - fixed https GitHub hosts
            return json.loads(r.read() or b"null")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        try:
            msg = json.loads(e.read()).get("message", "")
        except (ValueError, AttributeError):
            msg = e.reason
        if e.code == 401:
            msg = "the token was refused (expired or revoked): connect again"
        raise ApiError(e.code, str(msg)[:200]) from None


# ---- sign in with GitHub (device flow of the Dopa GitHub App) ----
_login: dict = {"state": "idle"}
_repos: dict = {}  # the signed-in user's repositories, kept so Settings can switch without signing in again


def client_id() -> str:
    return config.env("GITHUB_CLIENT_ID") or settings().get("client_id") or APP_CLIENT_ID


def _oauth_post(params: dict) -> dict:
    """github.com/login/... answers errors as HTTP 200 with an "error" field."""
    url = f"{LOGIN}{params.pop('_path')}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, method="POST", data=b"", headers={"Accept": "application/json", "User-Agent": "dopa"})
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 - fixed https host
        return json.loads(r.read())


def _keep_tokens(r: dict, fresh: bool = False):
    now = time.time()
    s = settings()
    if fresh:  # a new sign-in may be another account
        s.pop("account", None)
    s["oauth"] = {"access": r["access_token"], "refresh": r.get("refresh_token"),
                  "exp": now + int(r["expires_in"]) if r.get("expires_in") else None,
                  "rexp": now + int(r["refresh_token_expires_in"]) if r.get("refresh_token_expires_in") else None}
    for site in [s] + [s[m] for m in config.MODES if isinstance(s.get(m), dict)]:
        site.pop("token", None)  # signed in: a hand-made token is no longer used
    _save(s)


def login_start() -> dict:
    """Shows a code to type at github.com/login/device; a thread waits for the user to approve."""
    cid = client_id()
    if not cid:
        raise ValueError("sign-in is not set up in this build: use a token")
    r = _oauth_post({"_path": "/login/device/code", "client_id": cid})
    if r.get("error"):
        raise ValueError(r.get("error_description") or r["error"])
    _login.clear()
    _login.update(state="pending", user_code=r["user_code"], uri=r["verification_uri"], device_code=r["device_code"],
                  until=time.time() + int(r.get("expires_in", 900)))
    threading.Thread(target=_login_wait, args=(cid, r["device_code"], int(r.get("interval", 5))), daemon=True).start()
    return {k: v for k, v in _login.items() if k != "device_code"}


def _login_wait(cid: str, device: str, interval: int):
    while _login.get("device_code") == device and time.time() < _login["until"]:
        time.sleep(interval)
        try:
            r = _oauth_post({"_path": "/login/oauth/access_token", "client_id": cid, "device_code": device,
                             "grant_type": "urn:ietf:params:oauth:grant-type:device_code"})
        except (OSError, ValueError):
            continue  # offline for a moment: keep waiting
        err = r.get("error")
        if err == "authorization_pending":
            continue
        if err == "slow_down":
            interval = int(r.get("interval") or interval + 5)
            continue
        if _login.get("device_code") != device:
            return
        if err:
            _login.update(state="expired" if err in ("expired_token", "token_expired") else "error",
                          error=r.get("error_description") or err)
            return
        _keep_tokens(r, fresh=True)
        try:
            account()
        except (OSError, ApiError, RuntimeError):
            pass  # only a label: Settings asks again later
        _login.update(state="done", repos=repos())
        return
    if _login.get("device_code") == device:
        _login.update(state="expired")


def token(s: dict | None = None) -> str:
    """The token to use now: a hand-made one, or the signed-in one (refreshed when it is about to expire)."""
    s = settings() if s is None else s
    if s.get("token"):
        return s["token"]
    with _TOKEN:
        o = settings().get("oauth") or s.get("oauth") or {}  # the saved pair: another thread may have refreshed it
        if not o.get("access"):
            raise RuntimeError("not connected to GitHub")
        if o.get("exp") and time.time() > o["exp"] - 300 and o.get("refresh"):
            r = _oauth_post({"_path": "/login/oauth/access_token", "client_id": client_id(),
                             "grant_type": "refresh_token", "refresh_token": o["refresh"]})  # no client secret needed
            if r.get("error"):
                raise ApiError(401, "sign-in expired: connect again")
            _keep_tokens(r)
            return r["access_token"]
        return o["access"]


def repos() -> list[dict]:
    """Repositories the signed-in user gave the Dopa app, that they can write."""
    tok, out = token(), []
    for inst in (_http("GET", f"{API}/user/installations?per_page=100", token=tok) or {}).get("installations", []):
        r = _http("GET", f"{API}/user/installations/{inst['id']}/repositories?per_page=100", token=tok) or {}
        out += [{"repo": x["full_name"], "branch": x.get("default_branch") or "main", "private": x.get("private")}
                for x in r.get("repositories", []) if (x.get("permissions") or {}).get("push", True)]
    _repos.update(list=out, error=None)
    return out


def account() -> str | None:
    """The signed-in GitHub login that Settings shows; asked once, then kept beside the sign-in."""
    s = settings()
    if not s.get("oauth") or s.get("account"):
        return s.get("account") if s.get("oauth") else None
    me = _http("GET", f"{API}/user", token=token()) or {}
    s = settings()
    if me.get("login") and s.get("oauth"):
        s["account"] = me["login"]
        _save(s)
    return s.get("account")


def sign_out(mode: str = "work") -> dict:
    """Settings -> Sign out: forget the GitHub sign-in on this phone only. The vault files and the
    repository choice stay (signing in again picks up where it was); nothing changes on GitHub."""
    with _TOKEN:  # not while a refresh is writing a new pair
        s = settings()
        s.pop("oauth", None)
        s.pop("account", None)
        _save(s)
    _repos.clear()
    _login.clear()
    _login["state"] = "idle"
    return public(mode=mode)


def login_status(mode: str = "work") -> dict:
    """The "Check again" button and Settings: the repositories, fetched again (the app may be on new ones)."""
    if settings().get("oauth"):
        try:
            account()
            rs = repos()
        except (OSError, ApiError, RuntimeError) as e:
            _repos["error"] = str(e)[:200]
        else:
            if _login.get("state") == "done":
                _login["repos"] = rs
    return public(mode=mode)


class Remote:
    """The few GitHub REST calls a sync needs."""

    def __init__(self, repo: str, token: str, branch: str = "main", api: str = API):
        self.repo, self.token, self.branch, self.api = repo, token, branch, api.rstrip("/")
        self.trees: dict[str, str] = {}  # commit -> its tree, when known: saves a lookup before a push

    def call(self, method: str, path: str, body: dict | None = None) -> dict | None:
        return _http(method, f"{self.api}/repos/{self.repo}{path}", body, self.token)

    def check(self) -> None:
        """The token can write the repo, and the branch exists."""
        r = self.call("GET", "")
        if r is None:
            raise ApiError(404, "repository not found (check the name and the token's repository access)")
        if not (r.get("permissions") or {}).get("push"):
            raise ApiError(403, "the token cannot write this repository (Contents: Read and write)")
        if self.head() is None:
            raise ApiError(404, f"branch {self.branch!r} not found")

    def head(self) -> str | None:
        r = self.call("GET", f"/git/ref/heads/{urllib.parse.quote(self.branch)}")
        return r["object"]["sha"] if r else None

    def changed(self, old: str, new: str) -> set[str] | None:
        """Repository paths changed from `old` to `new`; None when GitHub cannot say (not a fast-forward, 300+ files)."""
        # paged: one commit in the answer, while the first page still lists the files of the whole range
        r = self.call("GET", f"/compare/{old}...{new}?per_page=1")
        if not r or r.get("status") not in ("ahead", "identical") or len(r.get("files") or []) >= 300:
            return None
        return {n for f in r.get("files") or [] for n in (f.get("filename"), f.get("previous_filename")) if n}

    def get(self, path: str, ref: str) -> str | None:
        """A file's text at a commit; None when it does not exist there."""
        r = self.call("GET", f"/contents/{urllib.parse.quote(path)}?ref={ref}")
        if r is None or isinstance(r, list) or r.get("type") != "file":
            return None
        if r.get("encoding") == "base64" and r.get("content") is not None:
            raw = base64.b64decode(r["content"])
        else:  # over 1 MB: the contents API leaves the body out
            raw = base64.b64decode(self.call("GET", f"/git/blobs/{r['sha']}")["content"])
        return raw.decode("utf-8")

    def commit(self, files: dict[str, str | None], parent: str, message: str) -> str:
        """One commit on top of `parent` (None deletes a file); the branch moves only if it is still at `parent`."""
        tree = self.trees.get(parent) or self.call("GET", f"/git/commits/{parent}")["tree"]["sha"]
        entries = [{"path": p, "mode": "100644", "type": "blob", **({"content": t} if t is not None else {"sha": None})}
                   for p, t in files.items()]
        new_tree = self.call("POST", "/git/trees", {"base_tree": tree, "tree": entries})["sha"]
        c = self.call("POST", "/git/commits", {"message": message, "tree": new_tree, "parents": [parent]})["sha"]
        self.call("PATCH", f"/git/refs/heads/{urllib.parse.quote(self.branch)}", {"sha": c, "force": False})
        self.trees[c] = new_tree
        return c


def tracked(cfg: dict, today: dt.date) -> list[str]:
    """Vault-relative paths the phone keeps: what the app reads and writes, nothing else of the vault."""
    out = [cfg["todo_note"], STATE]
    if cfg.get("okr_note"):
        out.append(cfg["okr_note"])
    if cfg.get("daily_dir"):
        out += [f"{cfg['daily_dir']}/{d}.md" for d in (today, today - dt.timedelta(days=1))]
    if cfg.get("weekly_dir"):
        for d in (today, today - dt.timedelta(days=7)):
            y, w, _ = d.isocalendar()
            out.append(f"{cfg['weekly_dir']}/{y}-W{w:02d}.md")
    return list(dict.fromkeys(out))


def merge(path: str, base: str | None, mine: str | None, theirs: str | None) -> tuple[str | None, bool]:
    """(result, clean). One-sided changes win; both changed: the desktop merge driver's rules."""
    from . import gitmerge  # noqa: PLC0415
    if theirs == base:
        return mine, True
    if mine == base or mine == theirs:
        return theirs, True
    if mine is None or theirs is None:  # deleted on one side, edited on the other: keep the text
        return mine if theirs is None else theirs, True
    if path.endswith(".json"):
        st = gitmerge.merge_state(gitmerge.load_state_text(base or "{}"), gitmerge.load_state_text(mine),
                                  gitmerge.load_state_text(theirs))
        return json.dumps(st, ensure_ascii=False, indent=1), True  # as store.save and the merge driver write it
    return gitmerge.merge_text(base or "", mine, theirs)


class Mirror:
    """vault/ = the working copy; sync/base/ = each file as the remote last had it; sync/head = that commit;
    sync/seen.json = the paths base/ holds as of that commit (and its tree, if known)."""

    def __init__(self, vault: Path, root: Path, remote: Remote, prefix: str = ""):
        self.vault, self.root, self.remote = vault, root, remote
        self.prefix = prefix.strip("/") + "/" if prefix.strip("/") else ""

    @staticmethod
    def _read(p: Path) -> str | None:
        try:
            return p.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None

    @staticmethod
    def _write(p: Path, text: str | None):
        if text is None:
            p.unlink(missing_ok=True)
        else:
            util.write_atomic(p, text)

    def _unchanged(self, seen: dict, head: str) -> set[str]:
        """Paths whose base/ copy is still the file at `head`: not downloaded again."""
        known = set(seen.get("paths") or [])
        if not known or not seen.get("head"):
            return set()
        if seen["head"] == head:
            return known
        changed = self.remote.changed(seen["head"], head)
        return set() if changed is None else {p for p in known if self.prefix + p not in changed}

    def sync(self, paths: list[str], tries: int = 3) -> dict:
        """Pull, merge, push. Returns {"pulled": [...], "pushed": [...], "conflicts": [...]}."""
        seen = util.read_json(self.root / "seen.json", {}) or {}
        if seen.get("tree"):
            self.remote.trees[seen["head"]] = seen["tree"]
        for attempt in range(tries):
            head = self.remote.head()
            if head is None:
                raise ApiError(404, f"branch {self.remote.branch!r} not found")
            same = self._unchanged(seen, head)
            out = {"pulled": [], "pushed": [], "conflicts": []}
            results, push, mines = {}, {}, {}
            for p in paths:
                base, mine = self._read(self.root / "base" / p), self._read(self.vault / p)
                mines[p] = mine
                theirs = base if p in same else self.remote.get(self.prefix + p, head)
                res, clean = merge(p, base, mine, theirs)
                if not clean:  # keep the desktop's text; the phone's copy goes next to it for the user to look at
                    stamp = time.strftime("%Y%m%d-%H%M%S")
                    keep = f".workboard/conflicts/{stamp}-{p.replace('/', '_')}"
                    push[keep] = mine
                    results[keep] = mine
                    out["conflicts"].append(keep)
                    res = theirs
                results[p] = res
                if res != theirs:
                    push[p] = res
                if res != mine:
                    out["pulled"].append(p)
            if push:
                try:
                    head = self.remote.commit({self.prefix + p: t for p, t in push.items()}, head,
                                              f"dopa (phone): {', '.join(sorted(push))}"[:200])
                except ApiError as e:
                    if e.code in (409, 422) and attempt < tries - 1:  # the branch moved meanwhile: pull again
                        continue
                    raise
                out["pushed"] = sorted(push)
            from . import store  # noqa: PLC0415
            with WRITE, store.edit_lock():  # written only after the push went through
                for p, t in results.items():
                    now = self._read(self.vault / p)
                    if p in mines and now != mines[p]:  # edited in the app during the sync: keep that edit too
                        m, ok = merge(p, mines[p], now, t)
                        t = m if ok else now
                    self._write(self.vault / p, t)
                    self._write(self.root / "base" / p, results[p])
                util.write_atomic(self.root / "head", head + "\n")
                util.write_json(self.root / "seen.json", {"head": head, "tree": self.remote.trees.get(head),
                                                          "paths": sorted(paths)})
            return out
        raise ApiError(409, "the branch kept moving")  # pragma: no cover - loop always returns or raises


def run_sync(cfg: dict, log=print) -> dict:
    """The Sync button on the phone (and the pull at start, and the push after edits)."""
    mode = cfg.get("active_mode") or "work"
    with SYNC:
        s = settings(mode)
        if not public(s)["ready"]:
            raise RuntimeError("phone sync is not set up")
        root = _sync_root(mode)
        local = _phone_only_tasks(cfg) if not (root / "head").exists() else []
        try:
            m = Mirror(Path(cfg["vault"]), root,
                       Remote(s["repo"], token(s), s.get("branch") or "main", s.get("api") or API), s.get("prefix") or "")
            r = m.sync(tracked(cfg, util.now().date()))
        except (OSError, ApiError, ValueError, RuntimeError) as e:
            s = settings(mode)
            s.update(error=str(e)[:300])
            _save(s, mode)
            raise
        if local:  # used before connecting: the vault's TODO.md wins, the phone's open tasks join its inbox
            _readd(cfg, local)
            r["pushed"] = r["pushed"] + [f"{len(local)} task(s) from this phone"]
            Pusher(lambda: cfg, 0.5).poke()
        s = settings(mode)  # token() may have saved a refreshed token meanwhile
        s.update(last=util.iso(), error=None, conflicts=(r["conflicts"] + (s.get("conflicts") or []))[:10])
        _save(s, mode)
    for k in ("pulled", "pushed", "conflicts"):
        if r[k]:
            log(f"  {k}: {', '.join(r[k])}")
    return r


def _phone_only_tasks(cfg: dict) -> list[dict]:
    """First sync: the open tasks typed on the phone before it was connected; TODO.md is set aside for the vault's."""
    from . import todo  # noqa: PLC0415
    p = Path(cfg["vault"]) / cfg["todo_note"]
    if not p.exists():
        return []
    tasks = [t for t in todo.tasks(p) if not t["done"]]
    p.replace(p.with_name(p.name + ".phone-before-sync"))
    return tasks


def _readd(cfg: dict, tasks: list[dict]):
    from . import todo  # noqa: PLC0415
    path = Path(cfg["vault"]) / cfg["todo_note"]
    have = {(t["title"], t["due"]) for t in todo.tasks(path) if not t["done"]}  # already in the vault: don't add twice
    for t in tasks:
        if (t["title"], t["due"]) in have:
            continue
        have.add((t["title"], t["due"]))
        todo.add(path, t["title"], t["due"], None, None, t["priority"], inbox=cfg["todo_inbox_heading"],
                 tag=cfg.get("todo_tag"), recur=t["recur"], start=t["start"], est=t["est"], time=t["time"],
                 someday=t["someday"], park=t["park"])


def _save(s: dict, mode: str = "work"):
    if mode != "work":  # s is the home view: its own keys go under "home", the sign-in to the top level
        full = settings()
        full[mode] = {k: s[k] for k in SITE_KEYS if k in s}
        if s.get("oauth"):
            full["oauth"] = s["oauth"]
        else:
            full.pop("oauth", None)
        s = full
    util.write_json(_settings_path(), s, mode=0o600)


def setup(b: dict, mode: str = "work") -> dict:
    """Settings form on the phone: repo, branch, token (a fine-grained token for that one repo), for one mode."""
    old = settings(mode)
    repo = str(b.get("repo") or "").strip().removeprefix("https://github.com/").removesuffix(".git").strip("/")
    if repo.count("/") != 1:
        raise ValueError("repository: owner/name")
    typed = str(b.get("token") or "").strip()
    if not typed and not old.get("oauth") and not (old.get("token") and repo == old.get("repo")):
        raise ValueError("token missing")
    branch = str(b.get("branch") or "main").strip()
    s = {**old, "repo": repo, "branch": branch, "prefix": str(b.get("prefix") or "").strip("/"), "error": None}
    if typed:
        s["token"] = typed
        s.pop("oauth", None)
    Remote(repo, token(s), branch, old.get("api") or API).check()
    if not typed and settings().get("oauth"):  # token() may have rotated the refresh token: keep the new one
        s["oauth"] = settings()["oauth"]
    if repo != old.get("repo") or s["prefix"] != old.get("prefix", ""):  # another vault: forget the old copies
        import shutil  # noqa: PLC0415
        shutil.rmtree(_sync_root(mode), ignore_errors=True)
        if old.get("repo") and enabled():  # a switch, not the first connection: the old vault's files must not
            vault = Path(config.load(mode=mode)["vault"])  # join the new one as "tasks typed on this phone"
            shutil.rmtree(vault, ignore_errors=True)
            (vault / ".workboard").mkdir(parents=True, exist_ok=True)
        s.pop("last", None)
        s["conflicts"] = []
    _save(s, mode)
    raw = config.load_raw()
    dst = raw if mode == "work" else raw.setdefault("profiles", {}).setdefault(mode, {})
    for k in ("todo_note", "daily_dir", "weekly_dir"):
        if str(b.get(k) or "").strip():
            dst[k] = str(b[k]).strip().strip("/")
    config.save(config._merge(config.DEFAULTS, raw))  # noqa: SLF001
    _login.clear()
    _login["state"] = "idle"
    return public(s)


class Pusher:
    """Pushes a few seconds after the last edit, so a run of quick edits becomes one commit."""

    def __init__(self, cfg_fn, delay: float = 4):
        self.cfg_fn, self.delay, self.timer, self.lock = cfg_fn, delay, None, threading.Lock()
        self.pending: dict[str, dict] = {}  # mode -> its config: an edit, then a mode switch, still pushes

    def poke(self):
        cfg = self.cfg_fn()
        mode = cfg.get("active_mode") or "work"
        if not public(mode=mode)["ready"]:
            return
        with self.lock:
            self.pending[mode] = cfg
            if self.timer:
                self.timer.cancel()
            self.timer = threading.Timer(self.delay, self._go)
            self.timer.daemon = True
            self.timer.start()

    def _go(self):
        with self.lock:
            todo_, self.pending = self.pending, {}
        for cfg in todo_.values():
            try:
                run_sync(cfg, log=lambda *_: None)
            except Exception:  # noqa: BLE001 - offline etc.: the error shows in the page, the next sync retries
                pass


# ---- Android entry points (called from Kotlin through Chaquopy) ----
_server: dict = {}
PORT = 47327


def start(files_dir: str) -> str:
    """Start the server once per process; returns a URL with a fresh one-time window nonce."""
    if _server:
        return f"{_server['url']}#n={_server['app'].new_nonce()}"
    root = Path(files_dir)
    os.environ.setdefault("DOPA_CONFIG", str(root / "config.json"))
    os.environ.setdefault("DOPA_STATE_DIR", str(root / "state"))
    os.environ["DOPA_MOBILE"] = "1"
    os.environ.setdefault("HOME", str(root))
    vault, home = root / "vault", root / "vault-home"  # one vault repository per mode
    for v in (vault, home):
        (v / ".workboard").mkdir(parents=True, exist_ok=True)
    raw = config.load_raw()
    off = {k: False for k in config.DEFAULTS["sources"]}
    hp = (raw.get("profiles") or {}).get("home") or {}
    if raw.get("vault") != str(vault) or any(raw.get("sources", {}).get(k, True) for k in off) \
            or hp.get("vault") != str(home) or any((hp.get("sources") or {}).get(k, True) for k in off):
        if raw.get("vault") != str(vault):
            raw["mode"] = "work"
        raw["vault"] = str(vault)
        raw["sources"] = dict(off)
        raw.setdefault("profiles", {}).setdefault("home", {}).update(vault=str(home), sources=dict(off))
        config.save(config._merge(config.DEFAULTS, raw))  # noqa: SLF001
    from http.server import ThreadingHTTPServer  # noqa: PLC0415

    from . import app as app_mod  # noqa: PLC0415
    a = app_mod.App()  # the mode last picked on the phone
    try:  # a fixed port keeps the page's origin, so its saved view settings survive an app restart
        srv = ThreadingHTTPServer(("127.0.0.1", PORT), app_mod.handler(a))
    except OSError:
        srv = ThreadingHTTPServer(("127.0.0.1", 0), app_mod.handler(a))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    a.port = srv.server_address[1]
    _server.update(app=a, srv=srv, url=f"http://127.0.0.1:{srv.server_address[1]}/")
    return f"{_server['url']}#n={a.new_nonce()}"
