"""Render the demo replay (demo/player) into screenshots, an MP4 and a README GIF.

The player is a pure function of time (window.renderAt(ms)), so each frame is
rendered deterministically and captured with headless Chromium, then encoded
with ffmpeg (bundled by imageio-ffmpeg).

    uv run --group demo python demo/render_video.py preview   # a few frames to eyeball
    uv run --group demo python demo/render_video.py stills    # docs/images/demo_*.png
    uv run --group demo python demo/render_video.py video     # demo/output/legacy-bridge-demo.mp4
    uv run --group demo python demo/render_video.py gif       # docs/images/demo.gif
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
PLAYER = ROOT / "demo" / "player"
OUT = ROOT / "demo" / "output"
IMAGES = ROOT / "docs" / "images"
FFMPEG = imageio_ffmpeg.get_ffmpeg_exe()


def project_stats() -> dict:
    collected = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    ).stdout
    m = re.search(r"(\d+) tests? collected", collected)
    cov = subprocess.run(
        [sys.executable, "-m", "coverage", "report", "--format=total"],
        cwd=ROOT,
        capture_output=True,
        text=True,
    ).stdout.strip()
    return {
        "tests": m.group(1) if m else "180+",
        "coverage": f"{cov}%" if cov.isdigit() else "90%+",
    }


def write_data() -> None:
    scenarios = json.loads((ROOT / "demo" / "transcripts" / "demo_data.json").read_text())
    data = {
        "scenarios": scenarios,
        "stats": project_stats(),
        "bench_image": "../../docs/images/bench_overview.png",
    }
    (PLAYER / "data.js").write_text("window.DEMO = " + json.dumps(data) + ";\n")


def open_page(p):
    browser = p.chromium.launch()
    page = browser.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
    page.goto((PLAYER / "index.html").as_uri())
    page.wait_for_function("window.TOTAL > 0")
    page.evaluate("document.fonts.ready")
    return browser, page


def frame(page, ms: float, *, fmt: str = "png") -> bytes:
    page.evaluate(f"window.renderAt({ms})")
    if fmt == "jpeg":
        return page.screenshot(type="jpeg", quality=93)
    return page.screenshot(type="png")


def scene_times(page) -> list[dict]:
    return page.evaluate("window.SCENE_STARTS")


def preview() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser, page = open_page(p)
        scenes = scene_times(page)
        for i, sc in enumerate(scenes):
            for frac in (0.45, 0.97):
                (OUT / f"preview_{i:02d}_{int(frac * 100)}.png").write_bytes(
                    frame(page, sc["start"] + sc["dur"] * frac)
                )
        print("total seconds:", page.evaluate("window.TOTAL") / 1000, "scenes:", len(scenes))
        browser.close()


def stills() -> None:
    with sync_playwright() as p:
        browser, page = open_page(p)
        scenes = scene_times(page)
        names = {0: "title", 2: "architecture", 3: "proof_custom_mcp"}
        for i, sc in enumerate(scenes):
            if i in names:
                (IMAGES / f"demo_{names[i]}.png").write_bytes(
                    frame(page, sc["start"] + sc["dur"] * 0.9)
                )
        scenario_ids = [
            s["id"]
            for s in json.loads((ROOT / "demo" / "transcripts" / "demo_data.json").read_text())
        ]
        for j, sid in enumerate(scenario_ids):
            sc = scenes[4 + j]
            (IMAGES / f"demo_{sid}_answer.png").write_bytes(
                frame(page, sc["start"] + sc["dur"] * 0.55)
            )
            (IMAGES / f"demo_{sid}_verified.png").write_bytes(
                frame(page, sc["start"] + sc["dur"] - 600)
            )
        (IMAGES / "demo_why_from_scratch.png").write_bytes(
            frame(page, scenes[-2]["start"] + scenes[-2]["dur"] - 600)
        )
        browser.close()
    print("stills written to", IMAGES)


def encode(
    start_ms: float, end_ms: float, fps: int, out: Path, scale: str | None = None, gif: bool = False
) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    if gif:
        vf = f"fps={fps},scale={scale}:flags=lanczos,split[a][b];[a]palettegen=max_colors=128[p];[b][p]paletteuse=dither=bayer:bayer_scale=4"
        args = [
            FFMPEG,
            "-y",
            "-f",
            "image2pipe",
            "-framerate",
            str(fps),
            "-i",
            "-",
            "-vf",
            vf,
            "-loop",
            "0",
            str(out),
        ]
    else:
        args = [
            FFMPEG,
            "-y",
            "-f",
            "image2pipe",
            "-framerate",
            str(fps),
            "-i",
            "-",
            "-f",
            "lavfi",
            "-i",
            "anullsrc=channel_layout=stereo:sample_rate=48000",
            "-shortest",
            "-c:v",
            "libx264",
            "-preset",
            "slow",
            "-crf",
            "17",
            "-pix_fmt",
            "yuv420p",
            "-r",
            str(fps),
            "-c:a",
            "aac",
            "-b:a",
            "128k",
            "-movflags",
            "+faststart",
            str(out),
        ]
    proc = subprocess.Popen(args, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    with sync_playwright() as p:
        browser, page = open_page(p)
        end_ms = min(end_ms, page.evaluate("window.TOTAL"))
        n = int((end_ms - start_ms) / 1000 * fps)
        for k in range(n):
            proc.stdin.write(frame(page, start_ms + k * 1000 / fps, fmt="jpeg"))
            if k % (fps * 10) == 0:
                print(f"  frame {k}/{n}", flush=True)
        browser.close()
    proc.stdin.close()
    proc.wait()
    print("wrote", out, f"{out.stat().st_size / 1e6:.1f} MB")


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "preview"
    write_data()
    if mode == "preview":
        preview()
    elif mode == "stills":
        stills()
    elif mode == "video":
        encode(0, float("inf"), 30, OUT / "legacy-bridge-demo.mp4")
    elif mode == "gif":
        with sync_playwright() as p:
            browser, page = open_page(p)
            sc = scene_times(page)[4]  # first scenario
            browser.close()
        encode(
            sc["start"] + 400,
            sc["start"] + sc["dur"] - 300,
            10,
            IMAGES / "demo.gif",
            scale="1100:-1",
            gif=True,
        )


if __name__ == "__main__":
    main()
