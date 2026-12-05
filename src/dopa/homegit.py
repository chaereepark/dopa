"""Personal vault on GitHub: clone it and keep it in sync with home mode's own sign-in (ghlogin).

The token is handed to git per command through the environment, so the clone's remote URL and git config never
hold it.
"""
import os
import subprocess
from pathlib import Path

from . import ghlogin, gitinfo

_NOWIN = gitinfo._NOWIN  # noqa: SLF001


def _git(args: list[str], cwd: Path | None = None, tok: str | None = None, timeout: float = 120) -> str:
    env = {**os.environ, **(ghlogin.git_env(tok) if tok else {"GIT_TERMINAL_PROMPT": "0"})}
    p = subprocess.run(["git", *args], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, check=False, **_NOWIN)
    if p.returncode:
        raise RuntimeError(f"git {args[0]}: {(p.stderr or p.stdout).strip()[-300:]}")
    return p.stdout.strip()


def clone(repo: str, folder: Path, tok: str | None = None) -> Path:
    """Clone owner/repo into folder (which must be missing or empty)."""
    folder = folder.expanduser().resolve()
    if folder.exists() and any(folder.iterdir()):
        raise ValueError(f"{folder} is not empty; pick an empty or new folder")
    folder.parent.mkdir(parents=True, exist_ok=True)
    _git(["clone", f"https://github.com/{repo}.git", str(folder)], tok=tok or ghlogin.token(), timeout=600)
    acct = ghlogin.account() if not tok else None
    if acct:  # commits under the personal account, never the work identity from the global git config
        _git(["config", "user.name", acct], folder)
        _git(["config", "user.email", f"{acct}@users.noreply.github.com"], folder)
    return folder


def sync(vault: Path, message: str = "Dopa sync", log=print) -> bool:
    """Pull, commit local changes, push. Returns True when something was pushed."""
    tok = ghlogin.token()
    _git(["pull", "--rebase", "--autostash", "-q"], vault, tok)
    if not _git(["status", "--porcelain"], vault):
        return False
    _git(["add", "-A"], vault)
    _git(["commit", "-q", "-m", message], vault)
    _git(["push", "-q"], vault, tok)
    log("personal vault: pushed")
    return True
