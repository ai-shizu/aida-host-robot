#!/usr/bin/env python3
"""Offline UDP mock of the Sprint 14 body Wi-Fi control endpoint."""

from __future__ import annotations

import argparse
import random
import socket
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.body_udp_transport import DEFAULT_BODY_PORT, DEFAULT_TOKEN_ENV, parse_request_datagram, reply_lines  # noqa: E402


@dataclass(frozen=True)
class MockUdpBodyMetrics:
    datagrams_received: int
    valid_commands: int
    unauthorized: int
    malformed: int
    oversize: int
    dropped_packets: int
    deadman_stops: int
    link_loss_stops: int


class MockUdpBody:
    """Small stateful body model with token auth, VEL deadman, and link-loss stop."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 0,
        *,
        token: str = "",
        deadman_s: float = 1.0,
        link_timeout_s: float = 1.5,
        packet_loss_rate: float = 0.0,
        seed: int = 1,
    ) -> None:
        if not 0 <= packet_loss_rate <= 1:
            raise ValueError("packet_loss_rate must be in 0..1")
        self.token = token
        self.deadman_s = deadman_s
        self.link_timeout_s = link_timeout_s
        self.packet_loss_rate = packet_loss_rate
        self.silent = False
        self.velocity_active = False
        self.motion_active = False
        self.emergency_stop = False
        self.servo_angle = 0.0
        self.datagrams_received = 0
        self.valid_commands = 0
        self.unauthorized = 0
        self.malformed = 0
        self.oversize = 0
        self.dropped_packets = 0
        self.command_history: list[str] = []
        self.deadman_stops = 0
        self.link_loss_stops = 0
        self._random = random.Random(seed)
        self._started = time.monotonic()
        self._last_velocity = 0.0
        self._last_valid: float | None = None
        self._link_lost = False
        self._closed = False
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._socket.bind((host, port))
        self._socket.settimeout(0.01)
        self.host, self.port = self._socket.getsockname()[:2]
        self._thread = threading.Thread(target=self._serve, name="aida-mock-udp-body", daemon=True)
        self._thread.start()

    def metrics(self) -> MockUdpBodyMetrics:
        return MockUdpBodyMetrics(
            datagrams_received=self.datagrams_received,
            valid_commands=self.valid_commands,
            unauthorized=self.unauthorized,
            malformed=self.malformed,
            oversize=self.oversize,
            dropped_packets=self.dropped_packets,
            deadman_stops=self.deadman_stops,
            link_loss_stops=self.link_loss_stops,
        )

    def close(self) -> None:
        self._closed = True
        self._socket.close()
        self._thread.join(timeout=0.5)

    def __enter__(self) -> MockUdpBody:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def _time_ms(self) -> int:
        return int((time.monotonic() - self._started) * 1000)

    def _state(self) -> str:
        if self.emergency_stop:
            return "estop"
        if self.velocity_active:
            return "manual"
        if self.motion_active:
            return "primitive"
        return "ready"

    def _status_line(self) -> str:
        brake = 1 if self.emergency_stop else 0
        return (
            f"time_ms={self._time_ms()} state={self._state()} brake={brake} tof_en=0 bound=0 "
            f"servo_ready=1 servo_deg={self.servo_angle:.2f},{self.servo_angle:.2f}"
        )

    def _stop_motion(self) -> None:
        self.velocity_active = False
        self.motion_active = False

    def _handle_command(self, command: str) -> list[str]:
        parts = command.lower().split()
        if not parts:
            return []
        verb = parts[0]
        if verb == "status":
            return [self._status_line()]
        if verb == "stop":
            self._stop_motion()
            return ["ok stop"]
        if verb == "estop":
            self.emergency_stop = True
            self._stop_motion()
            return ["ok estop"]
        if verb == "reset":
            self.emergency_stop = False
            self._stop_motion()
            return ["ok reset"]
        if verb in {"yawbench", "wheelbench"}:
            return ["error bench commands disabled on wifi"]
        if verb == "vel":
            if len(parts) != 3:
                return ["error usage: VEL <x> <y>"]
            if self.emergency_stop:
                return ["error emergency stop active; reset required"]
            try:
                x_velocity = float(parts[1])
                y_velocity = float(parts[2])
            except ValueError:
                return ["error usage: VEL <x> <y>"]
            self.motion_active = False
            self.velocity_active = abs(x_velocity) > 0.001 or abs(y_velocity) > 0.001
            self._last_velocity = time.monotonic()
            return ["ok vel"]
        if verb == "servo":
            if len(parts) != 2:
                return ["error usage: SERVO <angle_deg>"]
            try:
                self.servo_angle = float(parts[1])
            except ValueError:
                return ["error usage: SERVO <angle_deg>"]
            return ["ok servo"]
        if verb == "action":
            if len(parts) < 2:
                return ["error unknown action"]
            if self.emergency_stop:
                return ["error emergency stop active; reset required"]
            self.velocity_active = False
            self.motion_active = True
            return ["ok action"]
        if verb in {"tone", "toneoff"}:
            return [f"ok {verb}"]
        if verb == "help":
            return ["commands: VEL <x> <y> | ACTION <name> | SERVO <angle_deg> | STOP | ESTOP | RESET | STATUS"]
        return ["error unknown command"]

    def _serve(self) -> None:
        while not self._closed:
            now = time.monotonic()
            if self.velocity_active and now - self._last_velocity >= self.deadman_s:
                self.velocity_active = False
                self.deadman_stops += 1
            if self._last_valid is not None and not self._link_lost and now - self._last_valid >= self.link_timeout_s:
                self._link_lost = True
                self._stop_motion()
                self.link_loss_stops += 1
            try:
                datagram, address = self._socket.recvfrom(4096)
            except TimeoutError:
                continue
            except OSError:
                break
            if self.silent:
                continue
            if self._random.random() < self.packet_loss_rate:
                self.dropped_packets += 1
                continue
            self.datagrams_received += 1
            parsed = parse_request_datagram(datagram, expected_token=self.token)
            if parsed.status == "oversize":
                self.oversize += 1
                continue
            if parsed.status == "malformed":
                self.malformed += 1
                response = reply_lines(parsed.sequence, ["error malformed datagram"])
            elif parsed.status == "unauthorized":
                self.unauthorized += 1
                response = reply_lines(parsed.sequence, ["error unauthorized"])
            else:
                self.valid_commands += 1
                self.command_history.append(parsed.command)
                self._last_valid = time.monotonic()
                if self._link_lost:
                    self._link_lost = False
                response = reply_lines(parsed.sequence, self._handle_command(parsed.command))
            if response:
                try:
                    self._socket.sendto(response, address)
                except OSError:
                    break

    def set_packet_loss_rate(self, rate: float) -> None:
        if not 0 <= rate <= 1:
            raise ValueError("packet_loss_rate must be in 0..1")
        self.packet_loss_rate = rate

    def set_silent(self, silent: bool) -> None:
        self.silent = silent


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_BODY_PORT)
    parser.add_argument("--token-env", default=DEFAULT_TOKEN_ENV)
    parser.add_argument("--deadman", type=float, default=1.0)
    parser.add_argument("--link-timeout", type=float, default=1.5)
    parser.add_argument("--packet-loss", type=float, default=0.0)
    parser.add_argument("--silent", action="store_true", help="drop all input as if the body/network went silent")
    return parser


def main(argv: list[str] | None = None) -> int:
    import os

    args = build_parser().parse_args(argv)
    token = os.environ.get(args.token_env, "")
    with MockUdpBody(
        args.host,
        args.port,
        token=token,
        deadman_s=args.deadman,
        link_timeout_s=args.link_timeout,
        packet_loss_rate=args.packet_loss,
    ) as body:
        body.silent = args.silent
        print(f"mock udp body listening on {body.host}:{body.port}")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
