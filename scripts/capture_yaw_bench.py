#!/usr/bin/env python3
"""Capture raw body firmware telemetry around repeated YAWBENCH commands."""

from __future__ import annotations

import argparse
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

MAX_WHEEL_DELTA_RAD_S = 2.0


class SerialLineBuffer:
    def __init__(self) -> None:
        self._pending = bytearray()

    def feed(self, data: bytes) -> list[str]:
        self._pending.extend(data)
        lines = []
        while True:
            newline = self._pending.find(b"\n")
            if newline < 0:
                return lines
            line = bytes(self._pending[:newline]).rstrip(b"\r")
            del self._pending[: newline + 1]
            lines.append(line.decode("utf-8", errors="replace"))


@dataclass
class CaptureSummary:
    repetitions: int
    attempts: int
    output: Path


def yawbench_command(wheel_delta_rad_s: float, duration_ms: int) -> bytes:
    if not 0.001 <= abs(wheel_delta_rad_s) <= MAX_WHEEL_DELTA_RAD_S:
        raise ValueError(f"wheel delta must be within ±{MAX_WHEEL_DELTA_RAD_S} rad/s and nonzero")
    if duration_ms <= 0:
        raise ValueError("duration must be positive")
    return f"YAWBENCH {wheel_delta_rad_s:g} {duration_ms}\n".encode()


def poll_serial(serial, log: BinaryIO, buffer: SerialLineBuffer, duration_s: float) -> list[str]:
    deadline = time.monotonic() + duration_s
    lines = []
    while time.monotonic() < deadline:
        waiting = getattr(serial, "in_waiting", 0)
        chunk = serial.read(waiting if waiting else 1)
        if not chunk:
            continue
        log.write(chunk)
        log.flush()
        lines.extend(buffer.feed(chunk))
    return lines


def send_and_wait(serial, command: bytes, log: BinaryIO, buffer: SerialLineBuffer, timeout_s: float) -> list[str]:
    serial.write(command)
    return poll_serial(serial, log, buffer, timeout_s)


def parse_wheel_deltas(text: str) -> list[float]:
    deltas = [float(part.strip()) for part in text.split(",") if part.strip()]
    if not deltas:
        raise ValueError("at least one wheel delta is required")
    for delta in deltas:
        yawbench_command(delta, 1)
    return deltas


def capture_yaw_bench(
    serial,
    log: BinaryIO,
    *,
    output: Path,
    wheel_deltas_rad_s: list[float],
    duration_ms: int,
    repetitions: int,
    settle_s: float,
    interval_s: float,
    startup_timeout_s: float,
    response_timeout_s: float,
    retry_delay_s: float,
) -> CaptureSummary:
    commands = [yawbench_command(delta, duration_ms) for delta in wheel_deltas_rad_s]
    buffer = SerialLineBuffer()
    attempts = 0
    completed = 0
    startup_deadline = time.monotonic() + startup_timeout_s
    try:
        for repetition in range(repetitions):
            while True:
                attempts += 1
                lines = send_and_wait(serial, commands[repetition % len(commands)], log, buffer, response_timeout_s)
                if any(line.startswith("ok yawbench") for line in lines):
                    break
                unavailable = any(line.startswith("error yawbench unavailable") for line in lines)
                if unavailable and time.monotonic() < startup_deadline:
                    time.sleep(retry_delay_s)
                    continue
                raise RuntimeError(f"YAWBENCH was not accepted on repetition {repetition + 1}: {lines}")
            completed += 1
            poll_serial(serial, log, buffer, duration_ms * 0.001 + settle_s)
            if repetition + 1 < repetitions:
                poll_serial(serial, log, buffer, interval_s)
    finally:
        serial.write(b"STOP\n")
        poll_serial(serial, log, buffer, response_timeout_s)
    return CaptureSummary(repetitions=completed, attempts=attempts, output=output)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--wheel-delta-rad-s", default="0.5", help="single value or comma-separated signed sweep")
    parser.add_argument("--duration-ms", type=int, default=1000)
    parser.add_argument("--repetitions", type=int, default=5, help="total runs, cycled across the wheel delta sweep")
    parser.add_argument("--settle-s", type=float, default=1.0)
    parser.add_argument("--interval-s", type=float, default=2.0)
    parser.add_argument("--startup-timeout-s", type=float, default=15.0)
    parser.add_argument("--response-timeout-s", type=float, default=0.5)
    parser.add_argument("--retry-delay-s", type=float, default=1.0)
    args = parser.parse_args()
    if args.repetitions <= 0:
        parser.error("repetitions must be positive")
    try:
        wheel_deltas = parse_wheel_deltas(args.wheel_delta_rad_s)
        yawbench_command(wheel_deltas[0], args.duration_ms)
    except ValueError as error:
        parser.error(str(error))
    try:
        import serial
    except ImportError as error:
        raise SystemExit("pyserial is required; install the dev dependencies first") from error

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with serial.Serial(args.port, args.baud, timeout=0.05) as port, args.output.open("wb") as log:
        summary = capture_yaw_bench(
            port,
            log,
            output=args.output,
            wheel_deltas_rad_s=wheel_deltas,
            duration_ms=args.duration_ms,
            repetitions=args.repetitions,
            settle_s=args.settle_s,
            interval_s=args.interval_s,
            startup_timeout_s=args.startup_timeout_s,
            response_timeout_s=args.response_timeout_s,
            retry_delay_s=args.retry_delay_s,
        )
    print(f"captured {summary.repetitions} YAWBENCH repetitions in {summary.attempts} attempts: {summary.output}")


if __name__ == "__main__":
    main()
