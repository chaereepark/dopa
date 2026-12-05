"""Static checks on the phone layout in index.html (no browser)."""
import re
from pathlib import Path

HTML = (Path(__file__).parents[1] / "src/dopa/web/index.html").read_text(encoding="utf-8")
CSS = HTML.split("<style>", 1)[1].split("</style>", 1)[0]


def narrow_blocks():
    """Bodies of every @media(max-width:...) block up to 860px, braces balanced."""
    for m in re.finditer(r"@media\s*\(max-width:\s*(\d+)px\)\s*\{", CSS):
        if int(m.group(1)) > 860:
            continue
        i, depth = m.end(), 1
        while depth:
            depth += {"{": 1, "}": -1}.get(CSS[i], 0); i += 1
        yield CSS[m.end():i - 1]


def test_nav_is_never_a_horizontal_strip_on_narrow_screens():
    # 360-860 px: the page list is only the drawer the logo opens, never a scrolling row of tabs
    for body in narrow_blocks():
        for sel, decl in re.findall(r"([^{}]*)\{([^{}]*)\}", body):
            if re.search(r"(^|[\s,])nav(\s|$|,)", sel.strip()):
                assert "display:flex" not in decl and "overflow-x" not in decl, (sel, decl)
    drawer = next(b for b in narrow_blocks() if "nav{position:fixed" in b)
    assert "translateX(-105%)" in drawer and "visibility:hidden" in drawer
    assert "body.navopen nav{" in drawer


def test_keyboard_hints_have_touch_variants_in_both_languages():
    for k in ("search_ph_t", "add_ph_t", "park_empty_t", "search_n_t", "search_t", "search_x"):
        assert len(re.findall(rf"\b{k}: \"", HTML)) == 2, k


def test_sibling_row_is_built_from_nav():
    assert "function renderSub()" in HTML and "NAV.find(" in HTML.split("function renderSub()", 1)[1][:400]


def test_android_back_goes_through_the_page():
    # dopaBack(): close what is open, else the previous page, else "press again" (both languages)
    assert "window.dopaBack = " in HTML and len(re.findall(r"\bback_exit: \"", HTML)) == 2
    root = Path(__file__).parents[1] / "android/app/src/main"
    kt = (root / "java/io/github/chaereepark/dopa/MainActivity.kt").read_text(encoding="utf-8")
    assert "dopaBack()" in kt and "registerOnBackInvokedCallback" in kt and "canGoBack" not in kt
    assert 'android:enableOnBackInvokedCallback="true"' in (root / "AndroidManifest.xml").read_text(encoding="utf-8")
