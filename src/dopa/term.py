"""Open a terminal window that runs one login command, so nobody has to copy and paste it."""
import os
import shutil
import subprocess
import sys

# Linux terminals and how each takes a command to run
_LINUX = [("x-terminal-emulator", ["-e"]), ("gnome-terminal", ["--"]), ("konsole", ["-e"]), ("xfce4-terminal", ["-x"]),
          ("kitty", []), ("alacritty", ["-e"]), ("wezterm", ["start", "--"]), ("xterm", ["-e"])]


def argv(cmd: str, plat: str | None = None, which=shutil.which) -> list[str] | None:
    """The process to start for `cmd` on this OS; None when no terminal is found."""
    plat = plat or sys.platform
    if plat == "win32":
        return ["powershell.exe", "-NoExit", "-NoProfile", "-Command", cmd]
    if plat == "darwin":
        q = cmd.replace("\\", "\\\\").replace('"', '\\"')
        return ["osascript", "-e", f'tell application "Terminal" to do script "{q}"', "-e", 'tell application "Terminal" to activate']
    sh = f"{cmd}; echo; read -r -p 'Done. Press Enter to close. ' _"
    for name, flag in _LINUX:
        if which(name):
            return [name, *flag, "bash", "-lc", sh]
    return None


def open_cmd(cmd: str) -> bool:
    a = argv(cmd)
    if not a:
        return False
    kw = {"creationflags": subprocess.CREATE_NEW_CONSOLE} if sys.platform == "win32" else {"start_new_session": True}
    drop = {"CLAUDE_CONFIG_DIR", "CODEX_HOME", "LD_LIBRARY_PATH", "PYTHONHOME", "PYTHONPATH"}  # the command sets its own; AppImage libs
    env = {k: v for k, v in os.environ.items() if k not in drop}
    subprocess.Popen(a, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)  # noqa: S603
    return True
