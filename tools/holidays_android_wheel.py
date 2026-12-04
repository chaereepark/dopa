"""Build a slim `holidays` wheel for the Android app into android/app/wheels/ (desktop builds keep the full package).

Keeps the countries below and, per entity, the ko / en_US / default-language catalogs; drops every other
country module and locale. ~2.9 MB less in the APK. Usage: python tools/holidays_android_wheel.py
"""
import ast
import base64
import hashlib
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

VERSION = "0.110"  # = uv.lock; bump together
KEEP = {"KR", "US", "JP", "CN", "TW", "HK", "SG", "GB", "DE", "FR", "CA", "AU", "IN", "VN"}
LANGS = {"ko", "en_US"}  # Dopa's UI languages (src/dopa/holidays.py _LANG)
OUT = Path(__file__).resolve().parent.parent / "android" / "app" / "wheels"


def _registry(src: str, name: str) -> tuple[dict, int, int]:
    for n in ast.parse(src).body:
        if isinstance(n, ast.AnnAssign) and getattr(n.target, "id", None) == name:
            return ast.literal_eval(n.value), n.lineno, n.end_lineno
    raise SystemExit(f"registry.py: {name} not found (holidays layout changed?)")


def _default_language(py: Path) -> str | None:
    m = re.search(r'^\s+default_language = "([^"]+)"', py.read_text(encoding="utf-8"), re.M)
    return m and m.group(1)


def _imports(py: Path, sub: str) -> set[str]:
    return set(re.findall(rf"holidays\.{sub}\.(\w+)", py.read_text(encoding="utf-8")))


def _trim(pkg: Path, sub: str, keep: dict) -> None:
    """Drop the other modules of holidays/<sub>, their registry entries and TYPE_CHECKING imports."""
    reg = pkg / "registry.py"
    src = reg.read_text(encoding="utf-8")
    _, a, b = _registry(src, sub.upper())
    lines = src.splitlines(keepends=True)
    body = "".join(f"    {mod!r}: {names!r},\n".replace("'", '"') for mod, names in keep.items())
    reg.write_text("".join(lines[: a - 1]) + f"{sub.upper()}: RegistryDict = {{\n" + body + "}\n"
                   + "".join(lines[b:]), encoding="utf-8")
    for py in (pkg / sub).glob("*.py"):
        if py.stem != "__init__" and py.stem not in keep:
            py.unlink()
    init = pkg / sub / "__init__.py"
    head, rest = init.read_text(encoding="utf-8").split("if TYPE_CHECKING:", 1)
    imports = "".join(f"    from holidays.{sub}.{mod} import {', '.join(names)}\n" for mod, names in keep.items())
    init.write_text(head + "if TYPE_CHECKING:\n" + imports + "else:" + rest.split("\nelse:", 1)[1], encoding="utf-8")


def slim(pkg: Path) -> None:
    src = (pkg / "registry.py").read_text(encoding="utf-8")
    countries, financial = _registry(src, "COUNTRIES")[0], _registry(src, "FINANCIAL")[0]
    kept = {mod: names for mod, names in countries.items() if names[1] in KEEP}
    if {names[1] for names in kept.values()} != KEEP:
        raise SystemExit(f"missing countries: {KEEP - {n[1] for n in kept.values()}}")
    # Markets build on a country (or another market): keep those whose bases all stay. Dopa uses none.
    markets = dict(financial)
    while bad := [m for m in markets if _imports(pkg / "financial" / f"{m}.py", "countries") - set(kept)
                  or _imports(pkg / "financial" / f"{m}.py", "financial") - set(markets)]:
        for m in bad:
            del markets[m]
    _trim(pkg, "countries", kept)
    _trim(pkg, "financial", markets)
    for sub, keep in (("countries", kept), ("financial", markets)):
        left = set().union(*(_imports(p, sub) for p in pkg.rglob("*.py"))) - set(keep)
        if left:
            raise SystemExit(f"still imported after trimming: {sorted(left)}")

    # Catalog file = locale/<lang>/LC_MESSAGES/<entity code>.mo; without the default-language one an
    # entity raises FileNotFoundError, so keep that too.
    want = set()
    for sub, entities in (("countries", kept), ("financial", markets)):
        for mod, names in entities.items():
            lang = _default_language(pkg / sub / f"{mod}.py")
            if lang is None and sub == "countries":
                raise SystemExit(f"{mod}: no default_language")
            want |= {(names[1], lg) for lg in LANGS | {lang}}
    for mo in (pkg / "locale").rglob("*.mo"):
        if (mo.stem, mo.parent.parent.name) not in want:
            mo.unlink()
    for d in sorted((pkg / "locale").glob("**/"), key=lambda p: len(p.parts), reverse=True):
        if d.is_dir() and not any(d.iterdir()):
            d.rmdir()


def _record(root: Path, dist: str) -> None:
    rows = []
    for f in sorted(p for p in root.rglob("*") if p.is_file()):
        rel = f.relative_to(root).as_posix()
        if rel == f"{dist}/RECORD":
            continue
        data = f.read_bytes()
        h = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        rows.append(f"{rel},sha256={h},{len(data)}")
    (root / dist / "RECORD").write_text("\n".join(rows + [f"{dist}/RECORD,,"]) + "\n", encoding="utf-8")


def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        subprocess.run([sys.executable, "-m", "pip", "download", "-q", "--no-deps", "--only-binary", ":all:",
                        f"holidays=={VERSION}", "-d", str(t)], check=True)
        whl = next(t.glob("holidays-*.whl"))
        root = t / "x"
        with zipfile.ZipFile(whl) as z:
            z.extractall(root)
        slim(root / "holidays")
        dist = f"holidays-{VERSION}.dist-info"
        _record(root, dist)
        OUT.mkdir(parents=True, exist_ok=True)
        for old in OUT.glob("holidays-*.whl"):
            old.unlink()
        out = OUT / whl.name
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            for f in sorted(p for p in root.rglob("*") if p.is_file()):
                z.write(f, f.relative_to(root).as_posix())
        print(f"{out}: {whl.stat().st_size} -> {out.stat().st_size} bytes")


if __name__ == "__main__":
    main()
