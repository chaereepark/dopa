"""Android launcher icons and the Play icon from packaging/app-icon.svg; the desktop icon.png / icon.ico from
packaging/desktop-icon.svg.

    uv run --with playwright==1.44.0 --with pillow python tools/render_android_icons.py
"""
import tempfile
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

REPO = Path(__file__).resolve().parents[1]
RES = REPO / "android/app/src/main/res"
BG = (255, 207, 85, 255)  # the face yellow (app-icon.svg covers the tile anyway); also @color/icon_bg
DENS = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}


def render(px: int, tmp: Path, src: str = "packaging/app-icon.svg") -> Image.Image:
    (tmp / "i.svg").write_bytes((REPO / src).read_bytes())
    (tmp / "i.html").write_text(f'<html><body style="margin:0"><img src="i.svg" width="{px}" height="{px}"></body></html>')
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": px, "height": px})
        pg.goto((tmp / "i.html").as_uri())
        pg.wait_for_timeout(200)
        pg.screenshot(path=str(tmp / "o.png"), omit_background=True)
        b.close()
    return Image.open(tmp / "o.png").convert("RGBA")


def main():
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        big = render(1024, tmp)
        desk = render(1024, tmp, "packaging/desktop-icon.svg")
    desk.resize((256, 256), Image.LANCZOS).save(REPO / "packaging/icon.png", optimize=True)
    desk.resize((256, 256), Image.LANCZOS).save(REPO / "packaging/icon.ico", sizes=[(s, s) for s in (16, 24, 32, 48, 64, 128, 256)])
    for d, k in DENS.items():
        out = RES / f"mipmap-{d}"
        out.mkdir(parents=True, exist_ok=True)
        big.resize((int(108 * k),) * 2, Image.LANCZOS).save(out / "ic_launcher_foreground.png", optimize=True)
        legacy = Image.new("RGBA", (1024, 1024), BG)  # before Android 8: a square with the same background
        legacy.alpha_composite(big)
        legacy.resize((int(48 * k),) * 2, Image.LANCZOS).save(out / "ic_launcher.png", optimize=True)
    play = Image.new("RGBA", (1024, 1024), BG)
    play.alpha_composite(big)
    m = round(1024 * 14 / 108)  # Play shows the whole square: crop to about what a launcher shows (80 of 108)
    play.crop((m, m, 1024 - m, 1024 - m)).convert("RGB").resize((512, 512), Image.LANCZOS).save(
        REPO / "packaging/play/icon-512.png", optimize=True)


if __name__ == "__main__":
    main()
