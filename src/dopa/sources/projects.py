"""Open work written in the vault's project STATUS / PROGRESS notes (no Claude)."""
import re
import urllib.parse
from pathlib import Path

from .. import util

NEXT_HEADING = re.compile(r"(다음|남은|열린|할 일|해야|todo|to-?do|next|open items?|pending)", re.I)
SKIP = re.compile(r"^\((대체됨|보류|취소|superseded|dropped)\)")
CHECK = re.compile(r"^(\s*)- \[( |x|X|-)\]\s+(.*)$")
BULLET = re.compile(r"^- (?!\[)(.*)$")
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")


def clean(text: str) -> str:
    text = re.sub(r"\*\*|__|`", "", text)
    text = re.sub(r"\[\[([^|\]]+\|)?([^\]]+)\]\]", r"\2", text)
    return " ".join(text.split())


def project_name(rel: Path) -> str:
    parts = rel.parts  # Projects/<Domain>[/<project>]/STATUS.md
    return parts[-2] if len(parts) >= 3 else rel.stem


def parse_note(text: str) -> list[tuple[int, str]]:
    """(line number, text) of open work: unchecked boxes anywhere, and top-level bullets under a 'next' heading."""
    out, in_next, in_code = [], False, False
    for i, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        if (h := HEADING.match(line)):
            in_next = bool(NEXT_HEADING.search(h.group(2)))
            continue
        if (c := CHECK.match(line)):
            if c.group(2) == " " and not c.group(1):
                out.append((i, c.group(3)))
            continue
        if in_next and (b := BULLET.match(line)):
            out.append((i, b.group(1)))
    return [(i, clean(t)) for i, t in out if t.strip() and not SKIP.match(clean(t))]


def obsidian_url(vault: Path, rel: Path, line: int | None = None) -> str:
    q = {"vault": vault.name, "file": rel.as_posix()}
    return "obsidian://open?" + urllib.parse.urlencode(q, quote_via=urllib.parse.quote)


def fetch(cfg: dict, ctx=None) -> list[dict]:
    vault = Path(cfg["vault"] or "")
    if not cfg["vault"] or not vault.is_dir():
        raise RuntimeError("vault not set or missing")
    files = sorted({p for g in cfg["projects_globs"] for p in vault.glob(g) if p.is_file()})
    items = []
    for f in files:
        rel = f.relative_to(vault)
        proj = project_name(rel)
        for line, text in parse_note(f.read_text(encoding="utf-8", errors="replace"))[: int(cfg["projects_max_items"])]:
            items.append({"id": f"proj-{util.short_hash(rel.as_posix(), text)}", "source": "projects",
                          "title": text[:200], "url": obsidian_url(vault, rel), "due": None, "when": None,
                          "meta": {"project": proj, "file": rel.as_posix(), "line": line}})
    return items
