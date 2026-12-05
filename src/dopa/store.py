"""state.json: every item the board knows, suggestions, and the last sync record."""
from pathlib import Path

from . import config, util

EMPTY = {"version": 1, "items": {}, "suggestions": {}, "sync": {"last_run": None, "sources": {}},
         "notified": {}, "seen_text": {}, "plan": {}, "stats": {}, "timelog": {}, "reviews": {}, "projects": {}, "ai": {}, "ai_pc": {}}


def path(cfg: dict | None = None) -> Path:
    """In the vault (shared by every PC that syncs it), else the local state dir."""
    cfg = cfg if cfg is not None else config.load()
    if cfg.get("vault") and Path(cfg["vault"]).is_dir():
        return Path(cfg["vault"]) / ".workboard" / "state.json"
    return config.state_dir() / "state.json"


def load(p: Path | None = None, cfg: dict | None = None) -> dict:
    f = p or path(cfg)
    legacy = config.state_dir() / "state.json"
    work = (cfg if cfg is not None else config.load()).get("active_mode", "work") == "work"
    # only the work board ever lived in the local state file: never move it into the private folder
    if p is None and work and not f.exists() and f != legacy and legacy.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        legacy.replace(f)  # state used to live on this PC only; the vault copy is shared by every PC
    try:
        from .gitmerge import load_state_text  # noqa: PLC0415
        st = load_state_text(f.read_text(encoding="utf-8"))
    except FileNotFoundError:
        st = {}
    for k, v in EMPTY.items():
        st.setdefault(k, type(v)() if isinstance(v, dict) else v)
    st["sync"].setdefault("sources", {})
    return st


def save(st: dict, p: Path | None = None, cfg: dict | None = None):
    util.write_json(p or path(cfg), st)


def lock():
    """Held for a whole fetching sync on this PC; a second press while one runs raises util.Busy."""
    return util.file_lock(config.state_dir() / "sync.lock")


def edit_lock(timeout: float = 20):
    """Short lock around one load-change-save of state.json (and the board write); waits, then raises util.Busy.
    Not re-entrant: never nest it."""
    return util.file_lock(config.state_dir() / "state.lock", timeout)


SHARED = ("items", "suggestions", "plan", "reviews", "notified", "seen_text", "projects", "ai", "xp", "promises", "prefs")


def merge3(base: dict, mine: dict, disk: dict) -> dict:
    """Our changes since `base` plus whatever reached the file meanwhile (an app edit, a git pull).
    An entry changed on one side only takes that side; changed on both, gitmerge's rules decide."""
    from .gitmerge import merge_state  # noqa: PLC0415
    out = merge_state(base, mine, disk)
    for k in SHARED:
        o, m, d = base.get(k) or {}, mine.get(k) or {}, disk.get(k) or {}
        res = out.setdefault(k, {})
        for i in set(o) | set(m) | set(d):
            side = d if m.get(i) == o.get(i) else m if d.get(i) == o.get(i) else None
            if side is None:
                continue
            if i in side:
                res[i] = side[i]
            else:
                res.pop(i, None)
    return out


def with_disk(st: dict, base: dict, cfg: dict | None = None) -> dict:
    """`st` (loaded as `base`) plus what others saved since; call under edit_lock() and save the result."""
    disk = load(cfg=cfg)
    return st if disk == base else merge3(base, st, disk)
