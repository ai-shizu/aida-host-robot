#!/usr/bin/env python3
"""Offline UDP mock of the Sprint 14 body Wi-Fi control endpoint."""

from __future__ import annotations

import argparse
import math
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
        # RL policy bridge mirror (manual mode is the boot default).
        self.rl_mode = "manual"
        self.rl_safe_stop = False
        self.rl_stop_reason = "none"
        self.rl_refusal = "none"
        self.rl_goal_valid = False
        self.rl_goal = (0.0, 0.0, 0.0)
        self.rl_speed = 0.175
        self.rl_head_yaw_cmd = 0.0
        self._rl_last_command = 0.0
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
        if self.rl_mode == "rl":
            return "rl_policy"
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

    # ------------------------------------------------------------------ RL
    def _rl_active(self) -> bool:
        return self.rl_mode == "rl" and not self.rl_safe_stop

    def _rl_leave_for_manual(self) -> None:
        if self.rl_mode == "rl":
            self.rl_safe_stop = True
            self.rl_stop_reason = "manual_override"
        self.rl_mode = "manual"

    def _rl_emergency_stop(self) -> None:
        if self.rl_mode == "rl":
            self.rl_safe_stop = True
        self.rl_stop_reason = "emergency_stop"
        self.rl_mode = "manual"

    def _rl_status_line(self) -> str:
        return (
            f"rl mode={self.rl_mode} active={int(self._rl_active())} safe_stop={int(self.rl_safe_stop)} "
            f"reason={self.rl_stop_reason} refusal={self.rl_refusal} missing=0x0 "
            f"goal={int(self.rl_goal_valid)} speed={self.rl_speed:.3f}"
        )

    def _handle_rl(self, args: list[str]) -> list[str]:
        usage = ["error usage: RL <on|off|goal|speed|head|status>"]
        if not args:
            return usage
        sub = args[0]
        now = time.monotonic()
        if sub == "on":
            if self.emergency_stop:
                return ["error emergency stop active; reset required"]
            self.rl_refusal = "none"
            if not self.rl_goal_valid:
                self.rl_refusal = "goal_not_set"
            elif not 0.15 <= self.rl_speed <= 0.20:
                self.rl_refusal = "invalid_cruise_speed"
            if self.rl_refusal != "none":
                self.rl_mode = "manual"
                return [f"error rl unavailable reason={self.rl_refusal} missing=0x0"]
            self.rl_mode = "rl"
            self.rl_safe_stop = False
            self.rl_stop_reason = "none"
            self._rl_last_command = now
            self._stop_motion()
            return ["ok rl on"]
        if sub == "off":
            self.rl_mode = "manual"
            return ["ok rl off"]
        if sub == "goal":
            if len(args) < 4:
                return ["error usage: RL goal <x_m> <y_m> <yaw_rad>"]
            try:
                values = tuple(float(text) for text in args[1:4])
            except ValueError:
                values = (math.nan, math.nan, math.nan)
            if not all(math.isfinite(value) for value in values):
                if self.rl_mode == "rl":
                    self.rl_safe_stop = True
                    self.rl_stop_reason = "nonfinite_observation"
                return ["error rl goal invalid"]
            self.rl_goal = values  # type: ignore[assignment]
            self.rl_goal_valid = True
            self._rl_last_command = now
            return ["ok rl goal"]
        if sub == "speed":
            if len(args) < 2:
                return ["error usage: RL speed <m_s>"]
            try:
                speed = float(args[1])
            except ValueError:
                speed = math.nan
            if not math.isfinite(speed) or not 0.15 <= speed <= 0.20:
                if self.rl_mode == "rl":
                    self.rl_safe_stop = True
                    self.rl_stop_reason = "invalid_cruise_speed"
                else:
                    self.rl_refusal = "invalid_cruise_speed"
                return ["error rl speed outside 0.15..0.20"]
            self.rl_speed = speed
            self._rl_last_command = now
            return ["ok rl speed"]
        if sub == "status":
            return [self._rl_status_line()]
        if sub == "head":
            if len(args) < 2:
                return ["error usage: RL head <yaw_rad>"]
            try:
                yaw = float(args[1])
            except ValueError:
                yaw = 0.0  # firmware uses atof
            if not math.isfinite(yaw):
                if self.rl_mode == "rl":
                    self.rl_safe_stop = True
                    self.rl_stop_reason = "nonfinite_observation"
                return ["error rl head invalid"]
            self.rl_head_yaw_cmd = math.atan2(math.sin(yaw), math.cos(yaw))
            self._rl_last_command = now
            return ["ok rl head"]
        return usage

    def _handle_command(self, command: str) -> list[str]:
        parts = command.lower().split()
        if not parts:
            return []
        verb = parts[0]
        if verb == "rl":
            return self._handle_rl(parts[1:])
        if verb == "status":
            return [self._status_line()]
        if verb == "stop":
            self._rl_leave_for_manual()
            self._stop_motion()
            return ["ok stop"]
        if verb == "estop":
            self._rl_emergency_stop()
            self.emergency_stop = True
            self._stop_motion()
            return ["ok estop"]
        if verb == "reset":
            self._rl_leave_for_manual()
            self.emergency_stop = False
            self._stop_motion()
            return ["ok reset"]
        if verb in {"yawbench", "wheelbench"}:
            return ["error bench commands disabled on wifi"]
        if verb == "vel":
            self._rl_leave_for_manual()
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
            self._rl_leave_for_manual()
            if len(parts) != 2:
                return ["error usage: SERVO <angle_deg>"]
            try:
                self.servo_angle = float(parts[1])
            except ValueError:
                return ["error usage: SERVO <angle_deg>"]
            return ["ok servo"]
        if verb == "action":
            self._rl_leave_for_manual()
            if len(parts) < 2:
                return ["error unknown action"]
            if self.emergency_stop:
                return ["error emergency stop active; reset required"]
            self.velocity_active = False
            self.motion_active = True
            return ["ok action"]
        if verb in {"tone", "toneoff"}:
            self._rl_leave_for_manual()
            return [f"ok {verb}"]
        if verb == "help":
            return ["commands: VEL <x> <y> | ACTION <name> | SERVO <angle_deg> | RL <on|off|goal|speed|head|status> | STOP | ESTOP | RESET | STATUS"]
        return ["error unknown command"]

    def _serve(self) -> None:
        while not self._closed:
            now = time.monotonic()
            if self.velocity_active and now - self._last_velocity >= self.deadman_s:
                self.velocity_active = False
                self.deadman_stops += 1
            if self._rl_active() and now - self._rl_last_command >= 2.0:
                self.rl_safe_stop = True
                self.rl_stop_reason = "command_timeout"
            if self._last_valid is not None and not self._link_lost and now - self._last_valid >= self.link_timeout_s:
                self._link_lost = True
                self._rl_leave_for_manual()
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
