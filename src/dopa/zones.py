"""Zones of the personal vault (personal / shared / secret) and the deny rules that keep each AI tool to its side.

Zones live in the personal vault (`.workboard/zones.json`), so every device sees the same ones; each device writes
them into its own Claude Code settings and Codex config. Dopa only adds and removes the rules it wrote
(recorded in state_dir()/zones_applied.json); rules the user wrote stay as they are.

Neither tool can re-open a folder for reading inside a denied one (Claude Code: deny always wins; Codex: only
"write" re-opens), so a shared folder inside a denied vault is carved out by denying the vault's other entries
one by one. Folders made later are covered on the next apply (app start, every sync, every zone change).
"""
import json
import os
import re
from pathlib import Path

from . import config, private, util

ZONES = ("personal", "shared", "secret")
SECRET_WORDS = ("secret", "private", "diary", "journal", "finance", "money", "password", "일기", "비밀", "가계부", "금융")
SHARED_WORDS = ("shared", "share", "공유")
MARK_TOP = 'default_permissions = "dopa"  # dopa zones'
MARK_BEGIN, MARK_END = "# >>> dopa zones (managed by Dopa: edits between these lines are replaced)", "# <<< dopa zones"


# ---- zones.json ---------------------------------------------------------------------------------------------

def _file(vault: Path) -> Path:
    return Path(vault) / ".workboard" / "zones.json"


def load(vault: Path | None) -> dict:
    d = (util.read_json(_file(vault), {}) or {}) if vault else {}
    folders = {k.strip("/"): v for k, v in (d.get("folders") or {}).items() if v in ZONES and k.strip("/")}
    return {"folders": folders, "work_reads_personal": bool(d.get("work_reads_personal"))}


def save(vault: Path, d: dict) -> dict:
    d = load(vault) | {k: v for k, v in d.items() if k in ("folders", "work_reads_personal")}
    d = {"folders": {k.strip("/"): v for k, v in d["folders"].items() if v in ZONES and k.strip("/")},
         "work_reads_personal": bool(d["work_reads_personal"])}
    p = _file(vault)
    p.parent.mkdir(parents=True, exist_ok=True)
    util.write_json(p, d)
    return d


def zone_of(rel: str, folders: dict) -> str:
    """The zone of a folder: its own, else its nearest parent's, else personal."""
    parts = [x for x in rel.strip("/").split("/") if x]
    for i in range(len(parts), 0, -1):
        z = folders.get("/".join(parts[:i]))
        if z:
            return z
    return "personal"


def tree(vault: Path, depth: int = 2) -> list[str]:
    """Folders of the vault, `depth` levels down (hidden folders left out)."""
    out, vault = [], Path(vault)

    def walk(d: Path, level: int):
        try:
            kids = sorted(x for x in d.iterdir() if x.is_dir() and not x.name.startswith((".", "_archive")))
        except OSError:
            return
        for k in kids:
            out.append(k.relative_to(vault).as_posix())
            if level < depth:
                walk(k, level + 1)
    if vault.is_dir():
        walk(vault, 1)
    return out


def suggest(vault: Path) -> dict[str, str]:
    """Name-based guesses for folders that have no zone yet. Only shown; nothing applies until confirmed."""
    have, out = load(vault)["folders"], {}
    for rel in tree(vault):
        name = rel.rsplit("/", 1)[-1].lower()
        z = ("secret" if any(w in name for w in SECRET_WORDS) else
             "shared" if any(w in name for w in SHARED_WORDS) else None)
        if z and rel not in have and zone_of(rel, {**have, **out}) != z:
            out[rel] = z
    return out


def split(vault: Path, folders: dict) -> tuple[list[Path], list[Path]]:
    """(shared folders, secret folders) as paths. A shared folder inside a secret one stays secret."""
    vault = Path(vault)
    secret = [vault / r for r, z in folders.items() if z == "secret"]
    shared = [vault / r for r, z in folders.items() if z == "shared" and zone_of(r, folders) == "shared"
              and not any(s == vault / r or s in (vault / r).parents for s in secret)]
    return sorted(shared), sorted(secret)


def expand(root: Path, keep: list[Path]) -> list[Path]:
    """Entries that cover root except the `keep` subtrees: siblings on the way down to each kept folder."""
    keep = [k for k in keep if k == root or root in k.parents]
    if not keep:
        return [root]
    if root in keep:
        return []
    out = []
    try:
        kids = sorted(root.iterdir())
    except OSError:
        return []
    for k in kids:
        if k in keep:
            continue
        if k.is_dir() and any(k in x.parents for x in keep):
            out += expand(k, keep)
        else:
            out.append(k)
    return out


# ---- who may read what ------------------------------------------------------------------------------------

def _dir(v, default: str) -> Path:
    return Path(v or default).expanduser().resolve()


def targets(work: dict, home: dict) -> list[dict]:
    """The four tool × account configs Dopa manages, with their files."""
    cw = private.work_settings_path(work)
    xw = _dir(work.get("codex_home") or os.environ.get("CODEX_HOME"), "~/.codex")
    ch = _dir(home.get("claude_config_dir"), config.HOME_PROFILE["claude_config_dir"])
    xh = _dir(home.get("codex_home"), config.HOME_PROFILE["codex_home"])
    return [{"key": "claude-work", "tool": "claude", "mode": "work", "file": cw},
            {"key": "codex-work", "tool": "codex", "mode": "work", "file": xw / "config.toml"},
            {"key": "claude-home", "tool": "claude", "mode": "home", "file": ch / "settings.json"},
            {"key": "codex-home", "tool": "codex", "mode": "home", "file": xh / "config.toml"}]


def plan(work: dict, home: dict) -> dict:
    """{target key: {"deny": [paths], "read": [paths]}}: "read" = shared folders carved out of a denied one."""
    hv = Path(home["vault"]).expanduser().resolve() if home.get("vault") else None
    if not hv or not hv.is_dir():
        return {t["key"]: {"deny": [], "read": []} for t in targets(work, home)}
    z = load(hv)
    shared, secret = split(hv, z["folders"])
    t = {x["key"]: x for x in targets(work, home)}
    home_state = config.mode_dir("home").resolve()
    work_side = [home_state, t["claude-home"]["file"].parent, t["codex-home"]["file"].parent]
    vault_deny, vault_read = ([], []) if z["work_reads_personal"] else ([hv], shared)
    if z["work_reads_personal"] and secret and (hv / ".git").exists():
        vault_deny = [hv / ".git"]  # git objects hold the secret files too
    wv = Path(work["vault"]).expanduser().resolve() if work.get("vault") else None
    home_side = [p for p in (wv, t["claude-work"]["file"].parent, t["codex-work"]["file"].parent,
                             config.state_dir().resolve()) if p]
    w = {"deny": work_side + vault_deny + secret, "read": vault_read}
    h = {"deny": home_side + secret, "read": []}
    return {"claude-work": w, "codex-work": w, "claude-home": h, "codex-home": h}


# ---- Claude Code settings.json ----------------------------------------------------------------------------

def entries(deny: list[Path], read: list[Path]) -> list[Path]:
    """The paths to deny: a folder in `read` inside a denied one is carved out by denying its siblings instead."""
    out = []
    for d in deny:
        out += expand(d, read) if any(d in r.parents for r in read) else [d]
    return list(dict.fromkeys(out))


def claude_rules(deny: list[Path], read: list[Path]) -> list[str]:
    out = []
    for p in entries(deny, read):
        r = private.rule_path(p)
        if p.is_file():
            out += [f"Read({r})", f"Edit({r})"]
        else:
            out += [f"Read({r}/**)", f"Edit({r}/**)", f"Bash(*{p.resolve().as_posix()}*)"]
    return list(dict.fromkeys(out))


def _write_claude(file: Path, rules: list[str], owned: list[str]) -> dict:
    data = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    deny = data.setdefault("permissions", {}).setdefault("deny", [])
    mine = set(owned)
    keep = [r for r in deny if r not in mine or r in rules]
    new = [r for r in rules if r not in keep]
    if keep + new != deny:
        data["permissions"]["deny"] = keep + new
        file.parent.mkdir(parents=True, exist_ok=True)
        util.write_atomic(file, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    pre = [r for r in rules if r in deny and r not in mine]  # the user wrote it first: theirs, not ours
    return {"status": "ok", "rules": len(rules), "owned": [r for r in rules if r not in pre]}


# ---- Codex config.toml ------------------------------------------------------------------------------------

def codex_block(deny: list[Path]) -> str:
    q = lambda p: json.dumps(p.resolve().as_posix(), ensure_ascii=False)  # noqa: E731 (a TOML basic string)
    lines = [MARK_BEGIN, "[permissions.dopa]", 'extends = ":workspace"', "", "[permissions.dopa.filesystem]"]
    lines += [f"{q(p)} = \"deny\"" for p in deny]
    return "\n".join(lines + [MARK_END]) + "\n"


def _strip_codex(text: str) -> str:
    if MARK_BEGIN not in text and MARK_TOP not in text:
        return text  # never touched by Dopa: leave it byte for byte
    text = re.sub(rf"\n*{re.escape(MARK_BEGIN)}.*?{re.escape(MARK_END)}\n?", "\n", text, flags=re.S)
    text = "\n".join(x for x in text.split("\n") if x.strip() != MARK_TOP)
    return text.strip("\n") + "\n" if text.strip() else ""


def _write_codex(file: Path, deny: list[Path]) -> dict:
    old = file.read_text(encoding="utf-8") if file.exists() else ""
    base = _strip_codex(old)
    if re.search(r"(?m)^\s*sandbox_mode\s*=", base):
        return {"status": "skipped", "reason": "sandbox_mode"}
    if re.search(r"(?m)^\s*default_permissions\s*=", base):
        return {"status": "skipped", "reason": "default_permissions"}
    body = base.rstrip("\n")
    new = f"{MARK_TOP}\n{body}\n\n{codex_block(deny)}" if deny else base
    if new != old:
        if not (new or file.exists()):
            return {"status": "ok", "rules": 0}
        file.parent.mkdir(parents=True, exist_ok=True)
        util.write_atomic(file, new)
    return {"status": "ok", "rules": len(deny)}


# ---- apply ------------------------------------------------------------------------------------------------

def _record() -> Path:
    return config.state_dir() / "zones_applied.json"


def applied_before() -> bool:
    return _record().exists()


def apply(work: dict | None = None, home: dict | None = None) -> list[dict]:
    """Write the current zones into the four configs. Returns one status per target."""
    work = work or config.load(mode="work")
    home = home or config.load(mode="home")
    rec = util.read_json(_record(), {}) or {}
    p, out = plan(work, home), []
    legacy = []
    if home.get("vault") and home.get("claude_config_dir"):  # what private.setup added before zones existed
        legacy = private.deny_rules([Path(home["vault"]).expanduser(), Path(home["claude_config_dir"]).expanduser()])
    for t in targets(work, home):
        d = p[t["key"]]
        try:
            if t["tool"] == "claude":
                prev = (rec.get(t["key"]) or {}).get("rules", []) + (legacy if t["key"] == "claude-work" else [])
                r = _write_claude(t["file"], claude_rules(d["deny"], d["read"]), prev)
                rec[t["key"]] = {"file": str(t["file"]), "rules": r.pop("owned")}
            else:
                r = _write_codex(t["file"], entries(d["deny"], d["read"]))
        except (OSError, ValueError) as e:
            r = {"status": "error", "reason": f"{type(e).__name__}: {e}"}
        out.append({**{k: v for k, v in t.items() if k != "file"}, "file": str(t["file"]),
                    "deny": [str(x) for x in d["deny"]], "read": [str(x) for x in d["read"]], **r})
    util.write_json(_record(), rec)
    return out


def places(work: dict, home: dict) -> dict:
    """{path: kind} for the folders a rule can name, so Settings can say "personal notes" instead of a path."""
    t = {x["key"]: x for x in targets(work, home)}
    known = {"home_vault": home.get("vault"), "home_state": config.mode_dir("home"),
             "home_claude": t["claude-home"]["file"].parent, "home_codex": t["codex-home"]["file"].parent,
             "work_vault": work.get("vault"), "work_claude": t["claude-work"]["file"].parent,
             "work_codex": t["codex-work"]["file"].parent, "work_state": config.state_dir()}
    return {str(Path(v).expanduser().resolve()): k for k, v in known.items() if v}


def view(work: dict, home: dict) -> dict:
    """Settings: the zones, the folder tree with each folder's zone, suggestions, and what each tool is denied."""
    hv = Path(home["vault"]).expanduser() if home.get("vault") else None
    z = load(hv) if hv and hv.is_dir() else {"folders": {}, "work_reads_personal": False}
    folders = tree(hv, depth=4)[:600] if hv and hv.is_dir() else []
    kids = {r.rsplit("/", 1)[0] for r in folders if "/" in r}
    p = plan(work, home)
    return {**z, "tree": [{"rel": r, "zone": zone_of(r, z["folders"]), "own": r in z["folders"],
                      "kids": r in kids} for r in folders],
            "suggest": suggest(hv) if hv and hv.is_dir() else {},
            "targets": [{"key": t["key"], "tool": t["tool"], "mode": t["mode"], "file": str(t["file"]),
                         "deny": [str(Path(x).resolve()) for x in p[t["key"]]["deny"]],
                         "read": [str(Path(x).resolve()) for x in p[t["key"]]["read"]]}
                        for t in targets(work, home)],
            "applied_once": applied_before(), "places": places(work, home),
            "codex_home_cmd": config.env_cmd("CODEX_HOME", _dir(home.get("codex_home"), config.HOME_PROFILE["codex_home"]), "codex")}
