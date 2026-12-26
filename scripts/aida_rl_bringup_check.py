#!/usr/bin/env python3
"""AIDA RL bring-up check for the ESP32-S3 body (Day-1 toolkit).

Examples (repo root)::

    # 何も送らず、送る予定のコマンド列だけ表示
    python scripts/aida_rl_bringup_check.py --dry-run

    # ハードなしの自己診断: C++ 本体エミュレータを serial 風 stdio と
    # Wi-Fi UDP の両方で起動し、RL コマンド列と安全停止を確認
    python scripts/aida_rl_bringup_check.py --loopback

    # 実機: USB シリアルで RL status まで確認（モーターは動かさない）
    python scripts/aida_rl_bringup_check.py --serial /dev/ttyACM0

    # 実機: Wi-Fi UDP で確認
    python scripts/aida_rl_bringup_check.py --udp 192.168.x.x

    # 実機で短い RL 走行を行う（明示オプトイン。車輪を浮かせた状態から）
    python scripts/aida_rl_bringup_check.py --serial /dev/ttyACM0 --run-rl --speed 0.15 --goal 0.25 0 0 --duration 3

--run-rl を付けない限り RL on は送りません。終了時・例外時・Ctrl-C 時は
必ず RL off と STOP を送ります。
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.body_rl_commands import (  # noqa: E402
    BodyCommandLink,
    RlCommandError,
    RlKeepalive,
    RlReplyError,
    decision_to_rl_commands,
    format_rl_head,
    read_rl_status,
    rl_goal,
    rl_off,
    rl_speed,
    rl_start_sequence,
    send_checked,
    validate_speed,
)

EMU_SOURCE = ROOT / "firmware" / "body" / "tools" / "rl_command_body_emu.cpp"
# Mast yaw check during --run-rl: pan the head-yaw command to +0.5 rad, then back to 0.
RL_HEAD_CHECK_YAWS = (0.5, 0.0)

EMU_BINARY = ROOT / "firmware" / "body" / "build" / "rl_command_body_emu"


class StdioSerialAdapter:
    """pyserial-like wrapper around the emulator's --stdio pipes."""

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        self.process = process
        assert process.stdin is not None and process.stdout is not None
        os.set_blocking(process.stdout.fileno(), False)

    @property
    def in_waiting(self) -> int:
        return 0

    def write(self, data: bytes) -> int:
        assert self.process.stdin is not None
        self.process.stdin.write(data)
        self.process.stdin.flush()
        return len(data)

    def read(self, count: int) -> bytes:
        assert self.process.stdout is not None
        try:
            return self.process.stdout.read(count) or b""
        except BlockingIOError:
            return b""

    def close(self) -> None:
        self.process.terminate()
        try:
            self.process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.process.kill()


def build_emulator() -> Path:
    sources = [
        ROOT / "firmware" / "body" / "core" / "rl_policy_bridge.cpp",
        ROOT / "firmware" / "body" / "core" / "wifi_control_bridge.cpp",
        EMU_SOURCE,
    ]
    if EMU_BINARY.is_file() and EMU_BINARY.stat().st_mtime >= max(p.stat().st_mtime for p in sources):
        return EMU_BINARY
    cxx = shutil.which("g++")
    if cxx is None:
        raise RuntimeError("g++ is required to build the RL body emulator")
    EMU_BINARY.parent.mkdir(parents=True, exist_ok=True)
    body = ROOT / "firmware" / "body"
    subprocess.run(
        [
            cxx, "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
            "-I", str(body / "core"), "-I", str(body / "rl_policy"),
            "-I", str(ROOT / "firmware" / "head" / "lib" / "aida_core" / "include"),
            *map(str, sources), "-o", str(EMU_BINARY),
        ],
        check=True,
    )
    return EMU_BINARY


def safe_stop(link: BodyCommandLink, emit) -> None:
    for command in (rl_off(), "STOP"):
        try:
            emit(f"> {command} -> {link.request(command)}")
        except Exception as error:  # best effort on the way out
            emit(f"> {command} -> error: {error}")


def check_status_only(link: BodyCommandLink, emit) -> bool:
    status_lines = link.request("STATUS")
    emit(f"> STATUS -> {status_lines}")
    status = read_rl_status(link)
    emit(f"> RL status -> {status}")
    if not status.manual:
        emit("[WARN] body is not in manual mode")
    if status.missing_inputs:
        emit(f"[WARN] RL inputs missing mask=0x{status.missing_inputs:X} (bit0=imu, bit1=encoders)")
    emit("[PASS] status check (RL not enabled)")
    return True


def check_rl_head(link: BodyCommandLink, emit, lock: threading.Lock) -> bool:
    """Send RL head +0.5 rad then 0.0 rad and log STATUS (servo_deg) for the mast check."""
    ok = True
    for yaw in RL_HEAD_CHECK_YAWS:
        command = format_rl_head(yaw)
        with lock:
            replies = link.request(command)
            status_lines = link.request("STATUS")
        emit(f"> {command} -> {replies}")
        emit(f"> STATUS -> {status_lines}")
        if not any(line.strip() == "ok rl head" for line in replies):
            emit(f"[FAIL] {command} was not accepted")
            ok = False
        time.sleep(0.4)
    emit(f"[{'PASS' if ok else 'FAIL'}] RL head +0.5 / 0.0 rad accepted (check mast yaw servo follows)")
    return ok


def run_rl_session(
    link: BodyCommandLink,
    *,
    goal: tuple[float, float, float],
    speed: float,
    duration_s: float,
    emit,
) -> bool:
    lock = threading.Lock()
    ok = True
    try:
        for command in rl_start_sequence(goal, speed)[:-1]:
            with lock:
                emit(f"> {command} -> {send_checked(link, command)}")
        with lock:
            status = read_rl_status(link)
        emit(f"> RL status -> {status}")
        if not status.active:
            emit("[FAIL] RL did not become active")
            return False
        if not check_rl_head(link, emit, lock):
            ok = False
        keepalive = RlKeepalive(link, speed, lock=lock)
        keepalive.start()
        try:
            deadline = time.monotonic() + duration_s
            while time.monotonic() < deadline and keepalive.failure is None:
                time.sleep(0.05)
        finally:
            keepalive.stop()
        with lock:
            status = read_rl_status(link)
        emit(f"> RL status -> {status} (keepalive refreshes={keepalive.refreshes})")
        if keepalive.failure is not None or not status.active:
            emit(f"[FAIL] RL stopped during run: {keepalive.failure}")
            ok = False
        else:
            emit("[PASS] RL run stayed active with keepalive")
    except (RlReplyError, TimeoutError, OSError) as error:
        emit(f"[FAIL] {error}")
        ok = False
    finally:
        with lock:
            safe_stop(link, emit)
        try:
            status = read_rl_status(link)
            emit(f"> RL status -> {status}")
            if not status.manual:
                emit("[FAIL] body did not return to manual mode")
                ok = False
        except Exception as error:
            emit(f"[FAIL] final status: {error}")
            ok = False
    return ok


def loopback(emit) -> bool:
    binary = build_emulator()
    results: list[bool] = []

    # Serial-like stdio path.
    proc = subprocess.Popen([str(binary), "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    adapter = StdioSerialAdapter(proc)
    try:
        link = BodyCommandLink(adapter, udp=False)
        emit("== loopback serial (stdio emulator)")
        boot = read_rl_status(link)
        results.append(boot.manual and not boot.active)
        emit(f"[{'PASS' if results[-1] else 'FAIL'}] boot default is manual: {boot}")
        results.append(run_rl_session(link, goal=(0.25, 0.0, 0.0), speed=0.15, duration_s=2.6, emit=emit))
        # Out-of-range speed is rejected on the host before it is sent.
        try:
            rl_speed(0.30)
            results.append(False)
        except RlCommandError:
            results.append(True)
        emit(f"[{'PASS' if results[-1] else 'FAIL'}] host rejects RL speed 0.30 before sending")
        # Decision-layer approach -> RL, then hold -> RL off / STOP.
        lines = decision_to_rl_commands([{"action": "approach"}, {"action": "hold"}], enable_rl=True, speed_m_s=0.15)
        emit(f"decision approach+hold -> {lines}")
        replies = [link.request(line) for line in (lines or [])]
        emit(f"replies -> {replies}")
        after = read_rl_status(link)
        results.append(after.manual)
        emit(f"[{'PASS' if after.manual else 'FAIL'}] decision hold returns to manual")
    finally:
        adapter.close()

    # Command watchdog: enable RL and stay silent for > 2 s.
    proc = subprocess.Popen([str(binary), "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    adapter = StdioSerialAdapter(proc)
    try:
        link = BodyCommandLink(adapter, udp=False)
        for command in rl_start_sequence((0.25, 0.0, 0.0), 0.15)[:-1]:
            send_checked(link, command)
        time.sleep(2.3)
        status = read_rl_status(link)
        passed = status.safe_stop and status.reason == "command_timeout" and not status.active
        results.append(passed)
        emit(f"[{'PASS' if passed else 'FAIL'}] 2 s command watchdog latches safe stop: {status}")
        safe_stop(link, emit)
    finally:
        adapter.close()

    # Wi-Fi UDP path through the real WifiControlBridge framing.
    from scripts.body_udp_transport import UdpBodyTransport

    proc = subprocess.Popen(
        [str(binary), "--port", "0", "--duration-ms", "20000"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
    )
    try:
        assert proc.stdout is not None
        info = json.loads(proc.stdout.readline().decode())
        with UdpBodyTransport("127.0.0.1", int(info["port"]), token="", keepalive_interval_s=0.3) as udp:
            link = BodyCommandLink(udp, udp=True)
            emit("== loopback Wi-Fi UDP (emulator)")
            boot = read_rl_status(link)
            results.append(boot.manual)
            emit(f"[{'PASS' if boot.manual else 'FAIL'}] boot default is manual: {boot}")
            results.append(run_rl_session(link, goal=(0.25, 0.0, 0.0), speed=0.15, duration_s=2.6, emit=emit))
            send_checked(link, "ESTOP")
            reply = link.request("RL on")
            passed = any("emergency stop" in line for line in reply)
            results.append(passed)
            emit(f"[{'PASS' if passed else 'FAIL'}] RL on refused during ESTOP: {reply}")
            send_checked(link, "RESET")
    finally:
        proc.terminate()
        proc.wait(timeout=3)

    passed_all = all(results)
    emit(f"{'PASS' if passed_all else 'FAIL'} loopback self-test: {sum(results)}/{len(results)} checks")
    return passed_all


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--dry-run", action="store_true", help="print the command plan only")
    target.add_argument("--loopback", action="store_true", help="self-test against the C++ body emulator")
    target.add_argument("--serial", metavar="PORT", help="USB serial port, e.g. /dev/ttyACM0")
    target.add_argument("--udp", metavar="HOST", help="body IP for the Wi-Fi UDP control build")
    parser.add_argument("--udp-port", type=int, default=47030)
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--run-rl", action="store_true", help="actually enable RL for a short run (explicit opt-in)")
    parser.add_argument("--speed", type=float, default=0.15)
    parser.add_argument("--goal", type=float, nargs=3, default=[0.25, 0.0, 0.0], metavar=("X", "Y", "YAW"))
    parser.add_argument("--duration", type=float, default=3.0, help="RL run duration in seconds")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    emit = print
    try:
        speed = validate_speed(args.speed)
        goal_line = rl_goal(*args.goal)
    except RlCommandError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    goal = (args.goal[0], args.goal[1], args.goal[2])

    if args.loopback:
        try:
            return 0 if loopback(emit) else 1
        except (RuntimeError, subprocess.CalledProcessError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2

    if args.dry_run or not (args.serial or args.udp):
        print("dry-run: status check")
        for command in ("STATUS", "RL status"):
            print(f"  {command}")
        print("dry-run: RL run (only with --run-rl)")
        head_steps = [step for yaw in RL_HEAD_CHECK_YAWS for step in (format_rl_head(yaw), "STATUS")]
        for command in [*rl_start_sequence(goal, speed), *head_steps, f"(every 0.7 s) {rl_speed(speed)}", rl_off(), "STOP", "RL status"]:
            print(f"  {command}")
        print(f"goal line: {goal_line}")
        return 0

    if args.serial:
        try:
            import serial  # type: ignore[import-not-found]
        except ImportError:
            print("error: pyserial is required for --serial", file=sys.stderr)
            return 2
        port = serial.Serial(args.serial, args.baud, timeout=0)
        link = BodyCommandLink(port, udp=False)
        closer = port
    else:
        from scripts.body_udp_transport import UdpBodyTransport

        closer = UdpBodyTransport(args.udp, args.udp_port)
        link = BodyCommandLink(closer, udp=True)
    try:
        time.sleep(0.3)
        if not args.run_rl:
            return 0 if check_status_only(link, emit) else 1
        return 0 if run_rl_session(link, goal=goal, speed=speed, duration_s=args.duration, emit=emit) else 1
    except KeyboardInterrupt:
        safe_stop(link, emit)
        return 130
    except (TimeoutError, OSError, RlReplyError) as error:
        print(f"error: {error}", file=sys.stderr)
        safe_stop(link, emit)
        return 3
    finally:
        closer.close()


if __name__ == "__main__":
    raise SystemExit(main())
