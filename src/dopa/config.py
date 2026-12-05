"""Settings (one JSON file, every key optional) and per-OS paths."""
import copy
import json
import os
import sys
from pathlib import Path

from . import i18n
from .util import write_atomic

DEFAULTS: dict = {
    "vault": None,                         # Obsidian vault folder (required for writes)
    "lang": None,                          # "en" | "ko"; None = not chosen yet (see lang())
    "todo_note": "TODO.md",
    "daily_dir": "Journal/Daily",          # daily notes, YYYY-MM-DD.md
    "projects_globs": ["Projects/**/STATUS.md", "Projects/**/PROGRESS.md"],
    "projects_max_items": 5,
    "my_emails": [],                       # every address of mine (aliases too)
    "slack_user_id": None,
    "jira_cloud": None,                    # e.g. "example.atlassian.net"
    "jira_jql": "assignee = currentUser() AND (statusCategory != Done OR status = Blocked) ORDER BY duedate ASC",
    "gmail_query": ("in:inbox newer_than:14d -filename:ics -from:(atlassian.net OR github.com OR google.com OR "
                    "noreply OR no-reply OR notifications) -category:(promotions OR social OR updates OR forums)"),
    "slack_days": 7,
    "github": {
        "review_days": 14,
        "review_gates": [],                # status contexts that are review gates, not CI
        "bot_reviewers": [],               # AI reviewer logins (their latest verdict is shown)
    },
    "sources": {"github": True, "jira": True, "gmail": True, "calendar": True, "slack": True,
                "projects": True, "running": True, "suggest": True},
    "models": {"fetch": "haiku", "suggest": "sonnet", "agent": "sonnet", "breakdown": "claude-opus-5-5"},
    "claude_bin": None,
    "claude_config_dir": None,             # another Claude login (CLAUDE_CONFIG_DIR) for this mode's connectors
    "codex_home": None,                    # this mode's Codex login and config (CODEX_HOME); None = ~/.codex
    "mode": "work",                        # default mode on this PC; `--mode` overrides per command
    "done_keep_days": 7,
    "weekly_dir": "Journal/Weekly",        # weekly review block goes into <weekly_dir>/YYYY-Www.md
    "okr_note": "OKR.md",                  # optional: '- o1-kr2: label' lines name the #o1-kr2 tags
    "work_hours": ["09:30", "18:30"],      # day plan: tasks go into free time inside these hours
    "breaks": [["12:00", "13:00"]],
    "default_est_min": 30,
    "plan_size": 5,
    "time_dirs": [],                       # folders whose subfolders count as projects for time tracking
    "time_keywords": {},                   # {project: [words]} a prompt containing a word counts for it
    "time_stop_words": [],                 # extra words never used as a time-tracking project name
    "todo_tag": None,                      # e.g. "todoist": tag added to every work-mode task
    "running_prompts": False,              # store running sessions' last prompt in the vault (git-shared)
    "hotkey": "<Primary><Alt>space",
    "running_session_hours": 2,
    "holiday_country": "auto",             # "KR", "US", ... or null for none; "auto" = KR for ko, none for en
}


# Private (home) mode: personal tasks + personal Google, stored outside the work vault, nothing from work.
HOME_PROFILE: dict = {
    "vault": None,                         # private folder, outside anything the work Claude may read
    "daily_dir": "Daily",
    "weekly_dir": "Weekly",
    "my_emails": [],
    "time_dirs": [],
    "time_keywords": {},
    "claude_config_dir": "~/.claude-personal",
    "codex_home": "~/.codex-personal",
    "git_sync": False,                     # Dopa cloned this vault: sync pulls and pushes it with the personal sign-in
    "gmail_query": "in:inbox newer_than:14d -category:(promotions OR social OR updates OR forums)",
    "projects_globs": [],
    "todo_tag": None,                      # the work tag stays out of personal tasks
    "sources": {"github": False, "jira": False, "gmail": True, "calendar": True, "slack": False,
                "projects": False, "running": False, "suggest": True},
}
MODES = ("work", "home")
LANG_KEYS = {"board_note": "board_note", "title": "title", "todo_inbox_heading": "inbox", "schedule_heading": "schedule"}
HOME_LANG_KEYS = {"title": "home_title", "board_note": "home_board_note"}


def lang_defaults(lang: str | None, home: bool = False) -> dict:
    """Defaults that are words written into the vault, in that language."""
    keys = HOME_LANG_KEYS if home else LANG_KEYS
    return {k: i18n.t(v, lang or "en") for k, v in keys.items()}


def lang(raw: dict) -> str | None:
    """The UI / vault language. A config from before this setting (vault set, no lang) stays Korean;
    None means a new install that has not chosen yet (the app asks)."""
    if raw.get("lang") in i18n.LANGS:
        return raw["lang"]
    return "ko" if raw.get("vault") else None


def holiday_auto(lang_: str | None) -> str | None:
    return "KR" if lang_ == "ko" else None


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _base(env: str, win: str, unix: Path) -> Path:
    if os.environ.get(env):
        return Path(os.environ[env])
    if sys.platform == "win32":
        return Path(os.environ.get(win) or Path.home() / "AppData" / "Roaming")
    return unix


def env(name: str) -> str | None:
    """DOPA_<name>, or WORKBOARD_<name> (the app's earlier name)."""
    return os.environ.get(f"DOPA_{name}") or os.environ.get(f"WORKBOARD_{name}")


def _app_dir(base: Path) -> Path:
    """base/dopa, or base/workboard if only that one exists (installs from before the rename)."""
    new, old = base / "dopa", base / "workboard"
    return old if old.exists() and not new.exists() else new


def config_path() -> Path:
    if env("CONFIG"):
        return Path(env("CONFIG")).expanduser()
    return _app_dir(_base("XDG_CONFIG_HOME", "APPDATA", Path.home() / ".config")) / "config.json"


def state_dir() -> Path:
    if env("STATE_DIR"):
        return Path(env("STATE_DIR")).expanduser()
    return _app_dir(_base("XDG_STATE_HOME", "LOCALAPPDATA", Path.home() / ".local" / "state"))


ACTIVE_MODE = "work"  # the app's current mode; App sets it, so files kept per mode land in the right folder


def mode_dir(mode: str | None = None) -> Path:
    """Where a mode keeps what must not cross modes (AI keys, the personal GitHub sign-in, AI chats).
    Work: the state folder itself, as before. Home: its own subfolder, which the work AI tools are denied."""
    m = mode or ACTIVE_MODE
    return state_dir() if m == "work" else state_dir() / m


def load_raw(path: Path | None = None) -> dict:
    """The file as written (no defaults, no mode applied): what `save` should write back."""
    p = path or config_path()
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def load(path: Path | None = None, mode: str | None = None, lang_: str | None = None) -> dict:
    """Defaults + file, then the active mode's profile on top (mode: argument > DOPA_MODE > file).
    lang_ pins the language (the app keeps the one it started with)."""
    user = load_raw(path)
    lg = lang_ or lang(user)
    cfg = _merge(_merge(DEFAULTS, lang_defaults(lg)), {k: v for k, v in user.items() if k != "profiles"})
    cfg["lang"] = lg
    if cfg.get("holiday_country") == "auto":
        cfg["holiday_country"] = holiday_auto(lg)
    m = mode or env("MODE") or cfg["mode"]
    if m not in MODES:
        raise ValueError(f"unknown mode {m!r} (work | home)")
    if m != "work":
        home = _merge(_merge(HOME_PROFILE, lang_defaults(lg, home=True)), (user.get("profiles") or {}).get(m) or {})
        cfg = _merge(cfg, home)
    cfg["active_mode"] = m
    i18n.use(lg)
    for k in ("vault", "claude_config_dir", "codex_home"):
        if cfg.get(k):
            cfg[k] = str(Path(cfg[k]).expanduser())
    return cfg


def save(cfg: dict, path: Path | None = None):
    """Writes only the keys that differ from the defaults. Pass a work-mode config or a `load_raw` dict."""
    def diff(a, d):
        return {k: (diff(v, d[k]) if isinstance(v, dict) and isinstance(d.get(k), dict) else v)
                for k, v in a.items() if (k not in d or v != d[k]) and k != "active_mode"}
    p = path or config_path()
    raw = load_raw(p)
    out = diff(cfg, _merge(DEFAULTS, lang_defaults(cfg.get("lang"))))
    if out.get("lang") == lang({**out, "lang": None}):
        out.pop("lang", None)  # the rule gives the same language: leave the file as it was
    if "holiday_country" not in raw and out.get("holiday_country") in {"auto"} | {holiday_auto(x) for x in i18n.LANGS}:
        out.pop("holiday_country", None)  # resolved from the language on load: keep following it
    if "profiles" in raw and "profiles" not in out:
        out["profiles"] = raw["profiles"]
    write_atomic(p, json.dumps(out, ensure_ascii=False, indent=2) + "\n")


def set_lang(value: str, path: Path | None = None):
    """Save the language. With a vault already in use, its note names and headings are written into the file
    first, so the notes the app writes keep their names."""
    if value not in i18n.LANGS:
        raise ValueError(f"unknown language {value!r} (en | ko)")
    p = path or config_path()
    raw = load_raw(p)
    old = lang(raw)
    if raw.get("vault") and old != value:
        for k, v in lang_defaults(old).items():
            raw.setdefault(k, v)
    home = (raw.get("profiles") or {}).get("home")
    if home and home.get("vault") and old != value:
        for k, v in lang_defaults(old, home=True).items():
            home.setdefault(k, v)
    raw["lang"] = value
    write_atomic(p, json.dumps(raw, ensure_ascii=False, indent=2) + "\n")


def save_profile(mode: str, values: dict, path: Path | None = None):
    p = path or config_path()
    raw = load_raw(p)
    prof = raw.setdefault("profiles", {}).setdefault(mode, {})
    prof.update({k: v for k, v in values.items() if v is not None})
    write_atomic(p, json.dumps(raw, ensure_ascii=False, indent=2) + "\n")


def env_cmd(var: str, value, cmd: str, win: bool | None = None) -> str:
    """A command that runs `cmd` with one env var set, in the shell this OS opens (PowerShell on Windows)."""
    if win if win is not None else sys.platform == "win32":
        v = str(value).replace("'", "''")
        return f"$env:{var}='{v}'; {cmd}; Remove-Item Env:{var}"  # unset after, so this window stays on the work login
    import shlex  # noqa: PLC0415
    return f"{var}={shlex.quote(str(value))} {cmd}"
