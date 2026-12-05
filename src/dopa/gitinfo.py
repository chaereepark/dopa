"""Which git remote and GitHub account the vault syncs with, for Settings. Read-only, local commands only."""
import os
import re
import subprocess
from pathlib import Path

_NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}  # CREATE_NO_WINDOW: no console flash from the exe


def _run(args: list[str], cwd: Path | None = None, timeout: float = 4) -> str:
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           timeout=timeout, check=False, **_NOWIN)
    except (OSError, subprocess.SubprocessError):
        return ""
    return p.stdout.strip() if p.returncode == 0 else ""


def clean_url(url: str) -> str:
    """The remote without any user:token@ part."""
    return re.sub(r"^(\w+://)[^/@]+@", r"\1", url.strip())


def repo_of(url: str) -> str | None:
    """owner/repo for a GitHub remote (https or ssh), else None."""
    m = re.search(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", url.strip())
    return f"{m.group(1)}/{m.group(2)}" if m else None


def gh_login(text: str) -> str | None:
    """The active github.com account from `gh auth status` output (several accounts: the one marked active)."""
    accts = re.findall(r"account (\S+)[^\n]*\n(?:[^\n]*\n){0,1}?\s*- Active account: (\w+)", text)
    if accts:
        return next((a for a, on in accts if on == "true"), accts[0][0])
    m = re.search(r"account (\S+)", text) or re.search(r"Logged in to github\.com as (\S+)", text)
    return m.group(1) if m else None


def info(vault: str | None, gh: bool = True) -> dict:
    v = Path(vault).expanduser() if vault else None
    out = {"vault": str(v) if v else None, "git": False}
    if v and v.is_dir() and _run(["git", "rev-parse", "--is-inside-work-tree"], v) == "true":
        url = clean_url(_run(["git", "remote", "get-url", "origin"], v))
        out.update(git=True, remote=url or None, repo=repo_of(url) if url else None,
                   branch=_run(["git", "branch", "--show-current"], v) or None,
                   name=_run(["git", "config", "user.name"], v) or None,
                   email=_run(["git", "config", "user.email"], v) or None,
                   last=_run(["git", "log", "-1", "--format=%cI"], v) or None)
    if not gh:
        return out
    p = None
    try:
        p = subprocess.run(["gh", "auth", "status", "--hostname", "github.com"], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=6, check=False, **_NOWIN)
    except (OSError, subprocess.SubprocessError):
        pass
    out["gh"] = gh_login((p.stdout + p.stderr) if p else "")
    return out
