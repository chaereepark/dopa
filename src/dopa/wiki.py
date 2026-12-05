"""The vault as an LLM wiki: find a project's own page (by file name, `aliases`, `title` or `project` in front
matter) and the notes that mention it, so Dopa's notes link to that page and the AI planner reads the right notes.

One walk of the vault per call; only the first 2 KB of each note is read (front matter and the first lines).
"""
import os
import re
from pathlib import Path

SKIP_DIRS = {".git", ".obsidian", ".trash", "node_modules", ".workboard", "_archive", ".venv"}
MAX_WALK, HEAD = 30000, 2048
KEYS = ("aliases", "alias", "title", "project", "projects", "tags")


def norm(s: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", (s or "").lower())


def front(text: str) -> dict[str, list[str]]:
    """The KEYS of a YAML front matter as lists of strings (inline `[a, b]`, block `- a` or a scalar)."""
    m = re.match(r"\A---\n(.*?)\n---", text, re.S)
    out: dict[str, list[str]] = {}
    if not m:
        return out
    cur = None
    for line in m.group(1).splitlines():
        if (kv := re.match(r"([\w-]+)\s*:\s*(.*)$", line)):
            cur = kv.group(1).lower() if kv.group(1).lower() in KEYS else None
            if cur:
                v = kv.group(2).strip()
                vals = v[1:-1].split(",") if v.startswith("[") and v.endswith("]") else [v] if v else []
                out[cur] = [x.strip().strip("'\"") for x in vals if x.strip()]
        elif cur and (it := re.match(r"\s+-\s+(.*)$", line)):
            out[cur].append(it.group(1).strip().strip("'\""))
    return {k: [re.sub(r"^\[\[|\]\]$", "", x).lstrip("#") for x in v] for k, v in out.items()}


def scan(vault: Path, skip: str = "TODO.md"):
    """Yield (relative path, first HEAD chars) for every Markdown note."""
    if not vault.is_dir():
        return
    n = 0
    for root, dirs, files in os.walk(vault):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        rel_root = Path(root).relative_to(vault)
        for f in files:
            n += 1
            if n > MAX_WALK:
                return
            if not f.endswith(".md") or f == skip:
                continue
            try:
                with open(Path(root) / f, encoding="utf-8", errors="replace") as fh:
                    head = fh.read(HEAD)
            except OSError:
                continue
            yield (rel_root / f).as_posix(), head


def match(project: str, rel: str, head: str) -> str:
    """'page' when the note is the project's own page, 'about' when it is tagged with or links to it, else ''."""
    key = norm(project)
    if len(key) < 2:
        return ""
    fm = front(head)
    if norm(Path(rel).stem) == key or any(norm(x) == key for k in ("aliases", "alias", "title") for x in fm.get(k, [])):
        return "page"
    if any(norm(x.split("/")[-1]) == key for k in ("project", "projects", "tags") for x in fm.get(k, [])):
        return "about"
    if any(norm(x.split("|")[0].split("#")[0].split("/")[-1]) == key for x in re.findall(r"\[\[([^\]]+)\]\]", head)):
        return "about"
    return ""


def pages(vault: Path, projects) -> dict[str, str]:
    """{project: link target} for the projects that have their own page. The target is the note's path without
    `.md`, shortened to the file name when no other note has that name."""
    want = {p: norm(p) for p in projects if len(norm(p)) >= 2}
    if not want:
        return {}
    found, stems = {}, {}
    for rel, head in scan(vault):
        stems[Path(rel).stem] = stems.get(Path(rel).stem, 0) + 1
        for p in want:
            if p not in found and match(p, rel, head) == "page":
                found[p] = rel
    return {p: (Path(r).stem if stems.get(Path(r).stem) == 1 else r[:-3]) for p, r in found.items()}


def link(project: str, targets: dict[str, str]) -> str:
    t = targets.get(project)
    if not t:
        return project
    return f"[[{t}]]" if Path(t).name == project else f"[[{t}|{project}]]"
