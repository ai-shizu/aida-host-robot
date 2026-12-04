#!/usr/bin/env python3
"""Render the AIDA mechanism explainer to MP4 and PNG stills.

The renderer drives explainer.html deterministically through Chrome DevTools
Protocol. It expects ffmpeg and a Chrome CDP endpoint (the session browser is
at http://localhost:29229 by default). The Vite dev server is reused when it
is already running, otherwise this script starts it.
"""

from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

import websockets

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / "artifacts" / "explainer"
STILLS = [
    (60, "01_overview"),
    (165, "02_omni_wheels"),
    (360, "03_low_keel"),
    (555, "04_magnetic_coupling"),
    (810, "05_integrated_turn"),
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
    )
    deadline = time.time() + 15
    while time.time() < deadline:
        if process.poll() is not None:
            raise RuntimeError("Vite dev server exited during startup")
        if url_ready(f"http://127.0.0.1:{port}/explainer.html"):
            return process
        time.sleep(0.2)
    process.terminate()
    raise RuntimeError("Vite dev server did not become ready")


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


def set_frame_expression(frame: int) -> str:
    return f"(async()=>{{window.__setFrame({frame});await new Promise(requestAnimationFrame);return true}})()"


async def render_frames(args: argparse.Namespace, page_url: str) -> None:
    endpoint = args.cdp.rstrip("/")
    request = urllib.request.Request(f"{endpoint}/json/new?about:blank", method="PUT")
    target = json.loads(urllib.request.urlopen(request).read().decode())
    target_id = target["id"]
    frames_dir = args.outdir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for old in frames_dir.glob("frame_*.jpg"):
        old.unlink()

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

            still_frames = {frame: name for frame, name in STILLS}
            if not args.deterministic:
                expression = f"window.__recordExplainer({args.duration}, {args.fps})"
                recording = await cdp.command(
                    "Runtime.evaluate",
                    {"expression": expression, "awaitPromise": True, "returnByValue": True},
                )
                if "exceptionDetails" in recording:
                    raise RuntimeError(f"MediaRecorder capture failed: {recording['exceptionDetails']}")
                value = recording.get("result", {}).get("value")
                if not value or not value.get("base64"):
                    raise RuntimeError(f"MediaRecorder returned no video: {recording}")
                (args.outdir / "aida_mechanism_explainer.webm").write_bytes(base64.b64decode(value["base64"]))
                print(f"recorded {value['bytes']} bytes as {value['mimeType']}", flush=True)
                for frame, name in still_frames.items():
                    await cdp.command(
                        "Runtime.evaluate",
                        {"expression": set_frame_expression(frame), "awaitPromise": True, "returnByValue": True},
                    )
                    png = await cdp.command("Page.captureScreenshot", {"format": "png"})
                    (args.outdir / f"aida_still_{name}.png").write_bytes(base64.b64decode(png["data"]))
                print("captured stills", flush=True)
                return

            total = args.frames
            for frame in range(total):
                await cdp.command(
                    "Runtime.evaluate",
                    {"expression": set_frame_expression(frame), "awaitPromise": True, "returnByValue": True},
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
    webm = args.outdir / "aida_mechanism_explainer.webm"
    output = args.outdir / "aida_mechanism_explainer.mp4"
    if webm.exists():
        input_args = ["-i", str(webm)]
    else:
        frames_pattern = str(args.outdir / "frames" / "frame_%05d.jpg")
        input_args = ["-framerate", str(args.fps), "-i", frames_pattern]
    subprocess.run(
        [
            "ffmpeg", "-y", *input_args,
            "-vf", f"setpts=N/{args.fps}/TB", "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p",
            "-movflags", "+faststart", str(output),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    probe = subprocess.run(
        [
            "ffprobe", "-v", "error", "-show_entries", "format=duration,size", "-show_entries",
            "stream=codec_name,width,height,r_frame_rate", "-of", "json", str(output),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    print(probe.stdout.strip())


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
    parser.add_argument("--deterministic", dest="deterministic", action="store_true", default=True, help="capture every frame through CDP (default)")
    parser.add_argument("--realtime", dest="deterministic", action="store_false", help="use realtime MediaRecorder canvas capture; HTML overlays are not included")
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
    try:
        asyncio.run(render_frames(args, page_url))
        encode_video(args)
    finally:
        if vite_process:
            vite_process.terminate()
            vite_process.wait(timeout=5)
    if not args.keep_frames:
        shutil.rmtree(args.outdir / "frames", ignore_errors=True)
    print(f"wrote {args.outdir / 'aida_mechanism_explainer.mp4'}")
    for _, name in STILLS:
        still = args.outdir / f"aida_still_{name}.png"
        if still.exists():
            print(f"wrote {still}")


if __name__ == "__main__":
    main()
