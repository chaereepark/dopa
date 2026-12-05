"""Private (home) mode setup: a folder outside the work vault, and deny rules (zones.py) so the work AI cannot read it.

The rules follow Claude Code's permission syntax: Read/Edit with `//absolute/path/**`, plus a Bash rule on the
path. Bash rules only match commands that name the path, so they keep honest sessions out; they are not a
security boundary.
"""
import json
import os
import sys
from pathlib import Path

from . import config, i18n, util


def default_dir() -> Path:
    old = Path.home() / "workboard-private"  # name before the rename
    return old if old.exists() else Path.home() / "dopa-private"


def rule_path(p: Path) -> str:
    s = p.resolve().as_posix()
    if sys.platform == "win32" and len(s) > 1 and s[1] == ":":  # C:/Users/x -> /c/Users/x
        s = "/" + s[0].lower() + s[2:]
    return "/" + s  # Claude Code: a leading // means an absolute path


def deny_rules(paths: list[Path]) -> list[str]:
    out = []
    for p in paths:
        r = rule_path(p)
        out += [f"Read({r}/**)", f"Edit({r}/**)", f"Bash(*{p.resolve().as_posix()}*)"]
    return out


def work_settings_path(work_cfg: dict) -> Path:
    base = work_cfg.get("claude_config_dir") or os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude"
    return Path(base).expanduser() / "settings.json"


def add_denies(settings: Path, rules: list[str]) -> list[str]:
    """Add missing deny rules to a Claude Code settings file. Returns the rules added."""
    data = json.loads(settings.read_text(encoding="utf-8")) if settings.exists() else {}
    deny = data.setdefault("permissions", {}).setdefault("deny", [])
    new = [r for r in rules if r not in deny]
    if new:
        deny += new
        util.write_atomic(settings, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    return new


def check_folder(folder: Path, vault: str | None):
    """Deny rules go on this folder, so it must not hold the work vault or the user's home."""
    folder = folder.expanduser().resolve()
    if folder == Path(folder.anchor):
        raise ValueError(f"{folder} is a filesystem root; pick a folder of its own")
    home = Path.home().resolve()
    if folder == home or folder in home.parents:
        raise ValueError(f"{folder} contains your home folder; pick a folder inside it instead")
    if vault:
        v = Path(vault).expanduser().resolve()
        if v == folder or v in folder.parents or folder in v.parents:
            raise ValueError(f"{folder} overlaps the work vault {v}; pick a folder outside it")


def _note_dir(d: Path) -> bool:
    return (d / ".obsidian").is_dir()


def browse(path: str | None, vault: str | None) -> dict:
    """Folders under `path` (home when empty) for the setup picker, plus note folders found near home.

    Names only; nothing is read inside them. The work vault is marked so the picker can refuse it."""
    home = Path.home().resolve()
    p = Path(path).expanduser().resolve() if path else home
    while not p.is_dir() and p != p.parent:  # a typed or removed folder: show the nearest one that exists
        p = p.parent
    wv = Path(vault).expanduser().resolve() if vault else None

    def entry(d: Path) -> dict:
        return {"name": d.name, "path": str(d), "notes": _note_dir(d), "work": bool(wv and (d == wv or wv in d.parents))}
    try:
        kids = sorted((d for d in p.iterdir() if d.is_dir() and not d.name.startswith((".", "$"))),
                      key=lambda d: d.name.lower())[:300]
    except OSError:
        kids = []
    found = []
    for top in [home, *sorted(d for d in home.iterdir() if d.is_dir() and not d.name.startswith("."))][:200]:
        try:
            for d in ([top] if top != home else []) + [x for x in top.iterdir() if x.is_dir() and not x.name.startswith(".")]:
                if _note_dir(d) and d not in found:
                    found.append(d)
        except OSError:
            continue
        if len(found) >= 12:
            break
    return {"path": str(p), "parent": str(p.parent) if p != p.parent else None, "home": str(home),
            "dirs": [entry(d) for d in kids], "found": [entry(d) for d in found if not (wv and d == wv)],
            "here": entry(p)}


KINDS = ("new", "existing", "clone")


def setup(folder: Path, emails: list[str] | None, claude_dir: Path | None, kind: str = "new",
          repo: str | None = None, codex_home: Path | None = None) -> dict:
    """Home mode's vault: a new folder, an existing one (e.g. a vault you already keep), or a clone of a personal
    GitHub repo (signed in through ghlogin). Then the zone rules are written for every AI tool."""
    from . import homegit, zones  # noqa: PLC0415
    if kind not in KINDS:
        raise ValueError(f"unknown setup kind {kind!r}")
    work = config.load(mode="work", lang_=i18n.current())
    folder = folder.expanduser().resolve()
    check_folder(folder, work.get("vault"))
    if kind == "existing" and not folder.is_dir():
        raise ValueError(f"{folder} does not exist")
    if kind == "clone":
        if not repo:
            raise ValueError("pick a repository to clone")
        homegit.clone(repo, folder)
    folder.mkdir(parents=True, exist_ok=True)
    claude_dir = (claude_dir or Path(config.HOME_PROFILE["claude_config_dir"])).expanduser().resolve()
    claude_dir.mkdir(parents=True, exist_ok=True)
    codex_home = (codex_home or Path(config.HOME_PROFILE["codex_home"])).expanduser().resolve()
    todo = folder / "TODO.md"
    if not todo.exists():
        util.write_atomic(todo, i18n.t("private_template"))
    config.save_profile("home", {"vault": str(folder), "claude_config_dir": str(claude_dir),
                                 "codex_home": str(codex_home), "my_emails": emails or None,
                                 "git_sync": kind == "clone"})
    applied = zones.apply(work, config.load(mode="home", lang_=i18n.current()))
    return {"folder": folder, "claude_dir": claude_dir, "kind": kind, "zones": applied,
            "suggest": zones.suggest(folder)}
