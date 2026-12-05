"""Settings shared by every device on one vault: set once, the phone and the other PC follow.

state.json "prefs": {key: {"v": value, "at": iso}}; gitmerge keeps the newer `at` per key.
UI keys live in each device's ui.json too (the page reads them from there); config keys stay in
config.json, which every module reads. `reconcile` runs when the app builds its view: a value
changed here (in the app or by editing config.json) is published, a newer one from another device
is copied into this device's files.
"""
import datetime as dt

from . import config, util

UI_KEYS = ("theme", "accent", "pomo", "navhide", "navauto", "hexseen")
CFG_KEYS = ("lang", "work_hours", "breaks", "plan_size", "default_est_min", "holiday_country")


def _at(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).astimezone().isoformat(timespec="seconds")


def publish(st: dict, values: dict) -> bool:
    """Record UI values changed in the app now. Returns whether anything changed."""
    ps, now, changed = st.setdefault("prefs", {}), util.iso(), False
    for k, v in values.items():
        if k in UI_KEYS and (ps.get(k) or {}).get("v", object()) != v:
            ps[k] = {"v": v, "at": now}
            changed = True
    return changed


def reconcile(st: dict, ui: dict, ui_mtime: float | None, raw: dict, cfg_mtime: float | None, seen: dict) -> dict:
    """One pass both ways. Mutates st["prefs"], ui, raw and seen in place and says what changed:
    {"state", "ui", "cfg", "seen"} -> bool. `seen`: per config key, the value and time last synced here."""
    ps, out = st.setdefault("prefs", {}), {"state": False, "ui": False, "cfg": False, "seen": False}
    for k in UI_KEYS:  # app edits publish at once (publish); this adopts other devices' and seeds the first time
        r = ps.get(k)
        if r is None and k in ui and ui_mtime:
            ps[k] = {"v": ui[k], "at": _at(ui_mtime)}
            out["state"] = True
        elif r is not None and ui.get(k, object()) != r.get("v"):
            ui[k] = r.get("v")
            out["ui"] = True
    for k in CFG_KEYS:
        r, sn, mine = ps.get(k), seen.get(k), raw.get(k)
        r_at, s_at = (r or {}).get("at") or "", (sn or {}).get("at") or ""
        local_new = mine != sn.get("v") if sn is not None else mine is not None
        remote_new = r is not None and r_at > s_at
        if local_new and cfg_mtime and (not remote_new or _at(cfg_mtime) > r_at):
            e = {"v": mine, "at": _at(cfg_mtime)}  # changed here (app or config.json) since the last sync
            ps[k], seen[k] = e, dict(e)
            out["state"] = out["seen"] = True
        elif remote_new:  # another device changed it later: take it
            if r.get("v") != mine:
                if r.get("v") is None:
                    raw.pop(k, None)
                else:
                    raw[k] = r.get("v")
                out["cfg"] = True
            seen[k] = dict(r)
            out["seen"] = True
    return out


def seen_path():
    return config.state_dir() / "prefs_seen.json"
