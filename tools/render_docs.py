"""Renders docs/today.png, docs/demo.gif and docs/social-preview.png from fictional demo data.

Needs playwright (chromium), Pillow and ffmpeg:
    uv run --with playwright==1.44.0 --with pillow python tools/render_docs.py
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
W, H, BAR = 1280, 800, 56
FONT = "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"

# (caption, seconds, action): actions run in order on one page
STEPS = [
    ("Everything waiting on you, ranked by urgency", 2.5, lambda pg: None),
    ("Start: a quiet timer for the one thing, logged to your daily note", 2.0,
     lambda pg: (pg.click(".now [data-focus]"), pg.wait_for_timeout(1200))),
    ("Quick add in plain words: date, time, area, priority, estimate", 2.5,
     lambda pg: (pg.click("#addbtn"), pg.keyboard.type("tomorrow 3pm status report #Work !high ~45m", delay=0))),
    ("Pick a few things: Dopa slots them into free time between meetings", 2.5, lambda pg: nav(pg, "plan")),
    ("Week and month in one tab; drag a task to move its due date", 2.0, lambda pg: nav(pg, "cal")),
    ("Wrap-up: move what is left, park thoughts, a few kind words", 2.0, lambda pg: nav(pg, "shutdown")),
    ("Done per week, overdue trend, time per project, OKR", 2.5, lambda pg: nav(pg, "stats")),
]


def nav(pg, page):
    pg.click(f'button[data-p="{page}"]')
    pg.wait_for_timeout(400)


def caption(png: Path, text: str) -> Image.Image:
    shot = Image.open(png).convert("RGB")
    out = Image.new("RGB", (W, H + BAR), "#1f2024")
    out.paste(shot, (0, BAR))
    d = ImageDraw.Draw(out)
    f = ImageFont.truetype(FONT, 24)
    d.ellipse((24, BAR // 2 - 7, 38, BAR // 2 + 7), fill="#f2b632")
    d.text((52, BAR // 2), text, font=f, fill="#f4f5f7", anchor="lm")
    return out


def to_gif(frames: list[tuple[Path, float]], out: Path):
    tmp = out.parent / "_frames.txt"
    tmp.write_text("".join(f"file '{p}'\nduration {s}\n" for p, s in frames) + f"file '{frames[-1][0]}'\n")
    vf = "fps=10,scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse=dither=bayer"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(tmp), "-vf", vf,
                    "-loop", "0", str(out)], check=True)
    tmp.unlink()


def social(today: Path, out: Path):
    img = Image.new("RGB", (1280, 640), "#fff8e6")
    shot = Image.open(today).convert("RGB").resize((672, 420))
    img.paste(shot, (568, 110))
    d = ImageDraw.Draw(img)
    f = lambda n: ImageFont.truetype(FONT, n)  # noqa: E731
    d.text((56, 170), "do", font=f(110), fill="#e0a21c")
    d.text((56 + d.textlength("do", font=f(110)), 170), "pa", font=f(110), fill="#5cc98a")
    d.text((60, 330), "Everything waiting on you,", font=f(30), fill="#4a5468")
    d.text((60, 372), "in one ranked list.", font=f(30), fill="#4a5468")
    d.text((60, 440), "GitHub · Jira · Mail · Slack · Calendar", font=f(20), fill="#5cc98a")
    d.text((60, 470), "into your Obsidian vault", font=f(20), fill="#5cc98a")
    img.save(out)


def main():
    work = Path(tempfile.mkdtemp(prefix="dopa-docs-"))
    subprocess.run([sys.executable, str(ROOT / "tools" / "demo_data.py"), str(work), "--lang", "en"], check=True,
                   stdout=subprocess.DEVNULL)
    env = {"DOPA_CONFIG": str(work / "config.json"), "DOPA_STATE_DIR": str(work / "state"), "PATH": "/usr/bin:/bin"}
    srv = subprocess.Popen([sys.executable, "-m", "dopa", "app", "--no-window", "--port", "18790"], cwd=ROOT,
                           env={**env, "PYTHONPATH": str(ROOT / "src")}, stdout=subprocess.PIPE, text=True)
    try:
        url = None
        for line in srv.stdout:
            if (m := re.search(r"(http://127\.0\.0\.1:\d+/\S+)", line)):
                url = m.group(1)
                break
        DOCS.mkdir(exist_ok=True)
        frames = []
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
            pg.goto(url)
            pg.wait_for_timeout(1500)
            for i, (text, secs, act) in enumerate(STEPS):
                act(pg)
                pg.wait_for_timeout(700)
                raw = work / f"raw{i}.png"
                pg.screenshot(path=str(raw))
                if i == 0:
                    shutil.copy(raw, DOCS / "today.png")
                fr = work / f"frame{i}.png"
                caption(raw, text).save(fr)
                frames.append((fr, secs))
            b.close()
        to_gif(frames, DOCS / "demo.gif")
        social(DOCS / "today.png", DOCS / "social-preview.png")
        print("wrote", DOCS / "today.png", DOCS / "demo.gif", DOCS / "social-preview.png")
    finally:
        srv.terminate()
        srv.wait(timeout=10)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
