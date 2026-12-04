"""Open the board when I log in: an XDG autostart entry (Linux) or a Startup-folder shortcut (Windows)."""
import os
import re
import subprocess
import sys
from pathlib import Path

from .hotkey import launcher


def _cmd() -> list[str]:
    return launcher()[:-1] + ["app"]  # same program as the hotkey, `app` instead of `quick`


def exec_line(cmd: list[str]) -> str:
    """Desktop Entry spec: quote args with reserved chars, escape `"$\\` inside, `%` -> `%%`,
    then the key-file layer escapes backslashes again."""
    out = []
    for a in cmd:
        a = a.replace("%", "%%")
        if not a or re.search(r"[\s\"'\\<>~|&;$*?#()`]", a):
            a = '"' + re.sub(r'(["`$\\])', r"\\\1", a) + '"'
        out.append(a.replace("\\", "\\\\").replace("\n", "\\n"))
    return " ".join(out)


def _path() -> Path:
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Dopa.lnk"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "autostart" / "dopa.desktop"


def enabled() -> bool:
    return _path().exists()


def set(on: bool) -> bool:  # noqa: A001
    p = _path()
    if not on:
        p.unlink(missing_ok=True)
        return False
    p.parent.mkdir(parents=True, exist_ok=True)
    cmd = _cmd()
    if sys.platform == "win32":
        q = lambda s: s.replace("'", "''")  # noqa: E731
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                        f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{q(str(p))}');"
                        f"$s.TargetPath='{q(cmd[0])}';$s.Arguments='{q(' '.join(cmd[1:]))}';$s.WindowStyle=7;$s.Save()"],
                       check=True, capture_output=True)
    else:
        p.write_text("[Desktop Entry]\nType=Application\nName=Dopa\nExec=" + exec_line(cmd) + "\nIcon=dopa\n"
                     "X-GNOME-Autostart-enabled=true\nX-GNOME-Autostart-Delay=20\n", encoding="utf-8")
    return True
