#!/usr/bin/env python3
"""Render the AIDA mechanism explainer to MP4 and PNG stills.

The renderer drives explainer.html deterministically through Chrome DevTools
Protocol. It uses system ffmpeg when present and otherwise uses the Python
imageio-ffmpeg binary. It reuses an existing Chrome CDP endpoint or starts a
local headless Chrome. The Vite dev server is reused when it is already
running, otherwise this script starts it.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import shutil
import signal
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "artifacts" / "explainer"
# Representative times in seconds.  Frame numbers are derived from the
# requested output fps so chapter stills do not drift for non-30-fps renders.
STILLS = [
    (2.0, "01_overview"),
    (5.5, "02_omni_wheels"),
    (12.0, "03_low_keel"),
    (18.5, "04_magnetic_coupling"),
    (27.0, "05_integrated_turn"),
]


def url_ready(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=1) as response:
            return response.status < 500
    except Exception:
        return False


def npm_command() -> str:
    npm = shutil.which("npm")
    if npm:
        return npm
    nvm = Path.home() / ".nvm" / "versions" / "node"
    if nvm.exists():
        for version in sorted(nvm.iterdir(), reverse=True):
            candidate = version / "bin" / "npm"
            if candidate.exists():
                return str(candidate)
    raise RuntimeError("npm is not available")


def ffmpeg_command() -> str:
    system_ffmpeg = shutil.which("ffmpeg")
    if system_ffmpeg:
        return system_ffmpeg
    try:
        import imageio_ffmpeg
    except ImportError as exc:
        raise RuntimeError("ffmpeg is not available; install the dev Python dependencies") from exc
    return imageio_ffmpeg.get_ffmpeg_exe()


def chrome_command() -> str:
    candidates = [
        os.environ.get("CHROME_PATH"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        shutil.which("google-chrome"),
        shutil.which("chromium"),
    ]
    for candidate in candidates:
        if candidate and Path(candidate).exists():
            return candidate
    raise RuntimeError("Chrome or Chromium is not available")


def wait_for_cdp(endpoint: str, timeout_s: float) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if url_ready(f"{endpoint}/json/version"):
            return True
        time.sleep(0.2)
    return False


def start_chrome(endpoint: str) -> tuple[subprocess.Popen, tempfile.TemporaryDirectory]:
    parsed = urllib.parse.urlparse(endpoint)
    port = parsed.port or 29229
    profile = tempfile.TemporaryDirectory(prefix="explainer-chrome-")
    process = subprocess.Popen(
        [
            chrome_command(),
            "--headless=new",
            "--no-first-run",
            "--disable-extensions",
            "--disable-background-networking",
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile.name}",
            "about:blank",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    if not wait_for_cdp(endpoint, 15):
        stop_process_group(process)
        profile.cleanup()
        raise RuntimeError(f"Chrome CDP did not become ready at {endpoint}")
    return process, profile


def start_vite(port: int) -> subprocess.Popen:
    env = os.environ.copy()
    npm = Path(npm_command())
    env["PATH"] = f"{npm.parent}:{env.get('PATH', '')}"
    process = subprocess.Popen(
        [str(npm), "run", "dev", "--", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    deadline = time.time() + 15
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Vite dev server exited during startup")
        if url_ready(f"http://127.0.0.1:{port}/explainer.html"):
            return process
        time.sleep(0.2)
    stop_process_group(process)
    raise RuntimeError("Vite dev server did not become ready")


def stop_process_group(process: subprocess.Popen) -> None:
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=5)


class CdpClient:
    def __init__(self, websocket_url: str):
        self.websocket_url = websocket_url
        self.sequence = 0
        self.ws = None

    async def __aenter__(self):
        self.ws = await websockets.connect(self.websocket_url, max_size=64 * 1024 * 1024)
        return self

    async def __aexit__(self, exc_type, exc, tb):
        if self.ws:
            await self.ws.close()

    async def command(self, method: str, params: dict | None = None) -> dict:
        self.sequence += 1
        await self.ws.send(json.dumps({"id": self.sequence, "method": method, "params": params or {}}))
        while True:
            message = json.loads(await self.ws.recv())
            if message.get("id") != self.sequence:
                continue
            if "error" in message:
                raise RuntimeError(f"{method}: {message['error']}")
            return message.get("result", {})


def set_frame_expression(frame: int, fps: int) -> str:
    return f"(async()=>{{window.__setFrame({frame}, {fps});await new Promise(requestAnimationFrame);return true}})()"


async def render_frames(args: argparse.Namespace, page_url: str) -> None:
    endpoint = args.cdp.rstrip("/")
    request = urllib.request.Request(f"{endpoint}/json/new?about:blank", method="PUT")
    target = json.loads(urllib.request.urlopen(request).read().decode())
    target_id = target["id"]
    frames_dir = Path(tempfile.mkdtemp(prefix="frames-", dir=args.outdir))
    args.frames_dir = frames_dir

    try:
        async with CdpClient(target["webSocketDebuggerUrl"]) as cdp:
            await cdp.command("Page.enable")
            await cdp.command("Runtime.enable")
            await cdp.command(
                "Emulation.setDeviceMetricsOverride",
                {"width": args.width, "height": args.height, "deviceScaleFactor": 1, "mobile": False},
            )
            await cdp.command("Page.navigate", {"url": page_url})
            await cdp.command("Page.bringToFront")

            deadline = time.time() + 30
            while time.time() < deadline:
                result = await cdp.command(
                    "Runtime.evaluate",
                    {"expression": "window.__sceneReady ? 'present' : 'missing'", "returnByValue": True},
                )
                if result.get("result", {}).get("value") == "present":
                    break
                await asyncio.sleep(0.2)
            else:
                raise RuntimeError("explainer scene did not expose __sceneReady")

            ready = await cdp.command(
                "Runtime.evaluate",
                {"expression": "window.__sceneReady.then(value => value)", "awaitPromise": True, "returnByValue": True},
            )
            if ready.get("result", {}).get("value") is not True:
                raise RuntimeError("explainer CAD assets failed to load")

            still_frames = {round(time_s * args.fps): name for time_s, name in STILLS}
            total = args.frames
            for frame in range(total):
                await cdp.command(
                    "Runtime.evaluate",
                    {"expression": set_frame_expression(frame, args.fps), "awaitPromise": True, "returnByValue": True},
                )
                jpeg = await cdp.command("Page.captureScreenshot", {"format": "jpeg", "quality": 92})
                (frames_dir / f"frame_{frame:05d}.jpg").write_bytes(base64.b64decode(jpeg["data"]))
                if frame in still_frames:
                    png = await cdp.command("Page.captureScreenshot", {"format": "png"})
                    (args.outdir / f"aida_still_{still_frames[frame]}.png").write_bytes(base64.b64decode(png["data"]))
                if frame % args.fps == 0 or frame == total - 1:
                    print(f"rendered frame {frame + 1}/{total}", flush=True)
    finally:
        try:
            urllib.request.urlopen(f"{endpoint}/json/close/{target_id}", timeout=2).read()
        except Exception:
            pass


def encode_video(args: argparse.Namespace) -> None:
    output = args.outdir / "aida_mechanism_explainer.mp4"
    frames_pattern = str(args.frames_dir / "frame_%05d.jpg")
    input_args = ["-framerate", str(args.fps), "-i", frames_pattern]
    ffmpeg = ffmpeg_command()
    subprocess.run(
        [
            ffmpeg, "-y", *input_args,
            "-vf", f"setpts=N/{args.fps}/TB", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(output),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(output), "-f", "null", "-"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    print(json.dumps({
        "codec": "libx264",
        "width": args.width,
        "height": args.height,
        "fps": args.fps,
        "duration_s": args.frames / args.fps,
        "size_bytes": output.stat().st_size,
    }))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--outdir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--fps", type=int, default=30)
    parser.add_argument("--duration", type=float, default=30.0)
    parser.add_argument("--port", type=int, default=5173)
    parser.add_argument("--cdp", default=os.environ.get("CDP_URL", "http://localhost:29229"))
    parser.add_argument("--keep-frames", action="store_true")
    parser.add_argument("--deterministic", action="store_true", help="accepted for compatibility; frames are always captured through CDP")
    args = parser.parse_args()
    args.frames = round(args.duration * args.fps)
    args.outdir = args.outdir.resolve()
    return args


def main() -> None:
    args = parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)
    base_url = f"http://127.0.0.1:{args.port}"
    vite_process = None
    if not url_ready(f"{base_url}/explainer.html"):
        vite_process = start_vite(args.port)
    page_url = f"{base_url}/explainer.html?capture=1"
    chrome_process = None
    chrome_profile = None
    if not wait_for_cdp(args.cdp.rstrip("/"), 1):
        chrome_process, chrome_profile = start_chrome(args.cdp.rstrip("/"))
    try:
        asyncio.run(render_frames(args, page_url))
        encode_video(args)
    finally:
        if vite_process:
            stop_process_group(vite_process)
        if chrome_process:
            stop_process_group(chrome_process)
        if chrome_profile:
            chrome_profile.cleanup()
        if not args.keep_frames and hasattr(args, "frames_dir"):
            shutil.rmtree(args.frames_dir, ignore_errors=True)
    print(f"wrote {args.outdir / 'aida_mechanism_explainer.mp4'}")
    for _, name in STILLS:
        still = args.outdir / f"aida_still_{name}.png"
        if still.exists():
            print(f"wrote {still}")


if __name__ == "__main__":
    main()
