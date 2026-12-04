"""Google Play listing images from the real phone server (dopa.mobile) on fictional demo data.

    uv run --with playwright==1.44.0 --with pillow python tools/render_play.py

Writes packaging/play/: phone screenshots per language (1082x2048), feature graphics (1024x500), icon (512x512).
The vault "remote" is a fake GitHub API in this process (tests/test_mobile.py); nothing leaves the machine.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OUT = REPO / "packaging" / "play"
sys.path[:0] = [str(REPO / "src"), str(REPO / "tests")]
SHOTS = ("1-today", "2-focus", "3-todo", "4-plan", "5-week", "6-shutdown")
TAG = {"en": ("Everything waiting on you,<br>in one ranked list.", "Tasks from your Obsidian vault,<br>on your phone too"),
       "ko": ("기다리는 일 전부,<br>급한 순서대로 한 곳에.", "Obsidian 볼트의 할 일을<br>폰에서도 그대로")}


def phone(lang: str, tmp: Path):
    """One process per language: the phone server keeps its config in environment variables."""
    files = tmp / f"files-{lang}"
    subprocess.run([sys.executable, str(REPO / "tools/demo_data.py"), str(files), "--lang", lang], check=True,
                   stdout=subprocess.DEVNULL)
    os.environ["DOPA_CONFIG"], os.environ["DOPA_STATE_DIR"] = str(files / "config.json"), str(files / "state")
    from test_mobile import FakeGitHub  # noqa: PLC0415
    vault = files / "vault"
    gh = FakeGitHub({p: (vault / p).read_text(encoding="utf-8") for p in ("TODO.md", "OKR.md", ".workboard/state.json")})
    (files / "state" / "mobile.json").write_text(json.dumps({"repo": "me/vault", "token": "tok", "api": gh.url}))
    from dopa import mobile  # noqa: PLC0415
    url = mobile.start(str(files))
    from playwright.sync_api import sync_playwright  # noqa: PLC0415
    with sync_playwright() as p:
        b = p.chromium.launch()
        pg = b.new_page(viewport={"width": 412, "height": 780}, device_scale_factor=2.625)
        pg.goto(url)
        time.sleep(7)  # the pull at start, and its toast, are over

        def shot(name, page=None):
            if page:
                pg.evaluate(f"page='{page}'; render()")
                time.sleep(0.7)
            pg.screenshot(path=str(OUT / f"{lang}-{name}.png"))
        shot("1-today", "today")
        pg.click(".now [data-focus]")
        time.sleep(1.2)
        shot("2-focus")
        pg.evaluate("localStorage.removeItem('dopa-focus'); FOC = null; $('#focusbar').hidden = true")
        for name, page in zip(SHOTS[2:], ("todo", "plan", "cal", "shutdown")):
            shot(name, page)
        b.close()


def graphics(tmp: Path):
    from PIL import Image  # noqa: PLC0415
    from playwright.sync_api import sync_playwright  # noqa: PLC0415
    (tmp / "icon.svg").write_bytes((REPO / "packaging/icon.svg").read_bytes())
    with sync_playwright() as p:
        b = p.chromium.launch()
        for lang, (head, sub) in TAG.items():
            (tmp / f"{lang}-1-today.png").write_bytes((OUT / f"{lang}-1-today.png").read_bytes())
            html = tmp / f"fg-{lang}.html"
            html.write_text(f"""<html><body style="margin:0;width:1024px;height:500px;background:#fff7e6;overflow:hidden;
position:relative;font-family:'Noto Sans','Noto Sans CJK KR',sans-serif"><div style="position:absolute;left:64px;top:92px">
<div style="font-weight:800;font-size:112px;line-height:1;letter-spacing:-2px"><span style="color:#e0a21c">do</span><span
style="color:#5cc98a">pa</span></div><div style="margin-top:34px;font-weight:700;font-size:34px;line-height:1.3;
color:#3d4656">{head}</div><div style="margin-top:18px;font-weight:600;font-size:22px;line-height:1.4;color:#4caf7d">
{sub}</div></div><div style="position:absolute;right:70px;top:40px;width:300px;height:560px;border-radius:34px;
background:#1f2230;padding:10px;box-shadow:0 10px 30px rgba(60,50,20,.18)"><img src="{lang}-1-today.png"
style="width:300px;border-radius:26px;display:block"></div></body></html>""", encoding="utf-8")
            pg = b.new_page(viewport={"width": 1024, "height": 500})
            pg.goto(html.as_uri())
            pg.wait_for_timeout(500)
            pg.screenshot(path=str(OUT / f"feature-{lang}.png"))
        (tmp / "icon.html").write_text('<html><body style="margin:0"><img src="icon.svg" width="512" height="512"></body></html>')
        pg = b.new_page(viewport={"width": 512, "height": 512})
        pg.goto((tmp / "icon.html").as_uri())
        pg.wait_for_timeout(300)
        pg.screenshot(path=str(tmp / "mascot.png"), omit_background=True)
        b.close()
    icon = Image.new("RGBA", (512, 512), (255, 247, 230, 255))  # Play wants a full square; it rounds the corners
    icon.alpha_composite(Image.open(tmp / "mascot.png").convert("RGBA").resize((440, 440), Image.LANCZOS), (36, 40))
    icon.convert("RGB").save(OUT / "icon-512.png", optimize=True)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        tmp = Path(t)
        if len(sys.argv) > 1:  # child: one language
            phone(sys.argv[1], tmp)
            return
        for lang in TAG:
            subprocess.run([sys.executable, __file__, lang], check=True)
        graphics(tmp)
    print("\n".join(sorted(p.name for p in OUT.glob("*.png"))))


if __name__ == "__main__":
    main()
