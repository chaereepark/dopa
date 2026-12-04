"""A desktop-wide shortcut that opens the quick-add window (`dopa quick`).

GNOME: a custom keybinding through gsettings. Windows: a Start-menu shortcut with a hotkey (Explorer handles it).
Elsewhere: prints the command to bind by hand.
"""
import ast
import os
import shlex
import subprocess
import sys
from pathlib import Path

from . import i18n
from .i18n import t as _t

SCHEMA = "org.gnome.settings-daemon.plugins.media-keys"
KEY_PATH = "/org/gnome/settings-daemon/plugins/media-keys/custom-keybindings/workboard/"


def launcher(mode: str | None = None) -> list[str]:
    if os.environ.get("APPIMAGE"):
        parts = [os.environ["APPIMAGE"]]
    elif getattr(sys, "frozen", False):
        parts = [sys.executable]
    else:
        parts = [sys.executable, "-m", "dopa"]
    return parts + (["--mode", mode] if mode else []) + ["quick"]


def _gs(*args: str) -> str:
    return subprocess.run(["gsettings", *args], capture_output=True, text=True, check=True).stdout.strip()


def _gnome() -> bool:
    return sys.platform.startswith("linux") and "GNOME" in os.environ.get("XDG_CURRENT_DESKTOP", "").upper()


def _lnk(name: str | None = None) -> Path:
    return (Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
            / f"{name or _t('hk_name')}.lnk")


def _ps(script: str):
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], check=True,
                   capture_output=True, text=True)


def win_key(binding: str) -> str:
    """'<Primary><Alt>space' -> 'CTRL+ALT+SPACE' (Windows shortcut hotkeys need Ctrl+Alt or similar)."""
    mods = {"primary": "CTRL", "control": "CTRL", "ctrl": "CTRL", "alt": "ALT", "shift": "SHIFT"}
    parts = [mods[m.lower()] for m in __import__("re").findall(r"<(\w+)>", binding) if m.lower() in mods]
    return "+".join(parts + [binding.split(">")[-1].upper()])


def gvariant_str(s: str) -> str:
    """A GVariant string literal, so gsettings stores the text as-is (it would strip a bare '...')."""
    return "'" + s.replace("\\", "\\\\").replace("'", "\\'") + "'"


def install(binding: str, mode: str | None = None) -> str:
    cmd = launcher(mode)
    if sys.platform == "win32":
        target, args = cmd[0], " ".join(cmd[1:])
        lnk = _lnk()
        q = lambda s: s.replace("'", "''")  # noqa: E731
        _ps(f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{q(str(lnk))}');"
            f"$s.TargetPath='{q(target)}';$s.Arguments='{q(args)}';$s.WindowStyle=7;"
            f"$s.Hotkey='{q(win_key(binding))}';$s.Save()")
        return _t("hk_win", f=lnk.name, k=win_key(binding))
    if _gnome():
        cur = ast.literal_eval(_gs("get", SCHEMA, "custom-keybindings").replace("@as ", "") or "[]")
        if KEY_PATH not in cur:
            _gs("set", SCHEMA, "custom-keybindings", str(cur + [KEY_PATH]))
        rel = f"{SCHEMA}.custom-keybinding:{KEY_PATH}"
        _gs("set", rel, "name", _t("hk_name"))
        _gs("set", rel, "command", gvariant_str(shlex.join(cmd)))
        _gs("set", rel, "binding", binding)
        return _t("hk_gnome", k=binding)
    raise RuntimeError(_t("hk_none") + " ".join(cmd))


def remove() -> bool:
    if sys.platform == "win32":
        found = [p for p in {_lnk(n) for n in i18n.variants("hk_name")} if p.exists()]  # either language's name
        for p in found:
            p.unlink()
        return bool(found)
    if _gnome():
        cur = ast.literal_eval(_gs("get", SCHEMA, "custom-keybindings").replace("@as ", "") or "[]")
        if KEY_PATH in cur:
            _gs("set", SCHEMA, "custom-keybindings", str([c for c in cur if c != KEY_PATH]))
            subprocess.run(["gsettings", "reset-recursively", f"{SCHEMA}.custom-keybinding:{KEY_PATH}"], check=False)
            return True
    return False
