#!/usr/bin/env python3
"""Host-side helpers for the ESP32 body RL command set.

The body firmware accepts these commands on USB serial and, in the opt-in
Wi-Fi control build, over the same UDP command path (see
firmware/body/rl_policy/README.md)::

    RL on
    RL off
    RL goal <x_m> <y_m> <yaw_rad>
    RL speed <m_s>
    RL head <yaw_rad>
    RL status

Manual mode stays the boot default; nothing here enables RL unless the caller
explicitly asks for it. Goals are relative to the local odometry frame captured
at RL on (or at a new RL goal while RL is active).

Safety notes mirrored from the firmware:
- RL speed outside 0.15..0.20 m/s is rejected, and rejecting it while RL is
  active latches a safe stop, so this module validates the range before sending.
- The RL command watchdog is 2 s and is refreshed only by accepted RL goal,
  RL speed or RL on. A goal resent while RL is active restarts the odometry
  frame, so RlKeepalive refreshes with RL speed instead.
- RL off, STOP, ESTOP, RESET and manual motion commands return the body to
  manual mode.
"""

from __future__ import annotations

import math
import re
import threading
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

RL_SPEED_MIN_M_S = 0.15
RL_SPEED_MAX_M_S = 0.20
RL_DEFAULT_SPEED_M_S = 0.175
RL_COMMAND_TIMEOUT_S = 2.0
RL_KEEPALIVE_INTERVAL_S = 0.7
RL_DAY1_GOAL = (0.25, 0.0, 0.0)

_STATUS_RE = re.compile(
    r"^rl mode=(?P<mode>\S+) active=(?P<active>[01]) safe_stop=(?P<safe_stop>[01]) "
    r"reason=(?P<reason>\S+) refusal=(?P<refusal>\S+) missing=0x(?P<missing>[0-9A-Fa-f]+) "
    r"goal=(?P<goal>[01]) speed=(?P<speed>-?[0-9.]+)\s*$"
)


class RlCommandError(ValueError):
    """The requested RL command is invalid and was not sent."""


class RlReplyError(RuntimeError):
    """The body replied with an error or an unexpected line."""


def _finite(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise RlCommandError(f"{field} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise RlCommandError(f"{field} must be finite")
    return number


def _fmt(value: float) -> str:
    text = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def validate_speed(speed_m_s: object) -> float:
    speed = _finite(speed_m_s, "speed_m_s")
    if not RL_SPEED_MIN_M_S <= speed <= RL_SPEED_MAX_M_S:
        raise RlCommandError(
            f"speed_m_s {speed:g} outside {RL_SPEED_MIN_M_S:.2f}..{RL_SPEED_MAX_M_S:.2f}"
        )
    return speed


def rl_on() -> str:
    return "RL on"


def rl_off() -> str:
    return "RL off"


def rl_status() -> str:
    return "RL status"


def rl_goal(x_m: object, y_m: object, yaw_rad: object) -> str:
    x = _finite(x_m, "x_m")
    y = _finite(y_m, "y_m")
    yaw = _finite(yaw_rad, "yaw_rad")
    return f"RL goal {_fmt(x)} {_fmt(y)} {_fmt(yaw)}"


def format_rl_head(yaw_rad: object) -> str:
    """Format 'RL head <yaw_rad>' (head-yaw command in the RL odometry frame).

    The firmware wraps the angle and refreshes the 2 s RL command watchdog;
    unlike RL goal it does not restart the odometry frame. Non-finite values
    are rejected here because the firmware answers 'error rl head invalid'.
    """
    return f"RL head {_fmt(_finite(yaw_rad, 'yaw_rad'))}"


def rl_speed(speed_m_s: object) -> str:
    return f"RL speed {_fmt(validate_speed(speed_m_s))}"


@dataclass(frozen=True)
class RlStatus:
    mode: str
    active: bool
    safe_stop: bool
    reason: str
    refusal: str
    missing_inputs: int
    goal_valid: bool
    speed_m_s: float

    @property
    def manual(self) -> bool:
        return self.mode == "manual"


def parse_rl_status(line: str) -> RlStatus | None:
    """Parse one 'rl mode=...' line (optionally prefixed by '#<seq> ')."""
    text = line.strip()
    text = re.sub(r"^#[0-9]+ ", "", text)
    match = _STATUS_RE.match(text)
    if match is None:
        return None
    return RlStatus(
        mode=match.group("mode"),
        active=match.group("active") == "1",
        safe_stop=match.group("safe_stop") == "1",
        reason=match.group("reason"),
        refusal=match.group("refusal"),
        missing_inputs=int(match.group("missing"), 16),
        goal_valid=match.group("goal") == "1",
        speed_m_s=float(match.group("speed")),
    )


def rl_start_sequence(
    goal: Sequence[object] = RL_DAY1_GOAL,
    speed_m_s: object = RL_DEFAULT_SPEED_M_S,
) -> list[str]:
    """Explicit opt-in sequence: speed, goal, enable, then read back status."""
    if len(goal) != 3:
        raise RlCommandError("goal must be (x_m, y_m, yaw_rad)")
    return [rl_speed(speed_m_s), rl_goal(*goal), rl_on(), rl_status()]


def rl_stop_sequence(*, emergency: bool = False) -> list[str]:
    """Leave RL safely. ESTOP latches the emergency stop until RESET."""
    return [rl_off(), "ESTOP" if emergency else "STOP"]


_STOP_ACTIONS = {"hold", "stop"}


def decision_to_rl_commands(
    motions: Iterable[Mapping[str, object]],
    *,
    enable_rl: bool = False,
    speed_m_s: object = RL_DEFAULT_SPEED_M_S,
    approach_goal_m: float = RL_DAY1_GOAL[0],
) -> list[str] | None:
    """Map decision-layer motions to RL commands, only when opted in.

    Returns None when enable_rl is false so the caller keeps using the existing
    manual serial/UDP bridge unchanged. With enable_rl true:

    - approach -> RL speed, RL goal <approach_goal_m> 0 0, RL on
    - retreat  -> RL speed, RL goal -<approach_goal_m> 0 0, RL on
    - hold / stop -> RL off, STOP
    - estop / emergency_stop -> RL off, ESTOP
    - face-only or head-only actions (nod, deny, joy, prompt, turn_to,
      dim_face, restore_face) produce no RL command.

    The approach/retreat distance is a fixed short tabletop step, because the
    decision layer emits normalized primitives rather than metric goals.
    """
    if not enable_rl:
        return None
    distance = abs(_finite(approach_goal_m, "approach_goal_m"))
    lines: list[str] = []
    started = False
    for motion in motions:
        action = str(motion.get("action", "")).lower()
        if action in ("estop", "emergency_stop"):
            lines.extend(rl_stop_sequence(emergency=True))
            started = False
        elif action in _STOP_ACTIONS:
            lines.extend(rl_stop_sequence())
            started = False
        elif action in ("approach", "retreat"):
            sign = 1.0 if action == "approach" else -1.0
            if not started:
                lines.append(rl_speed(speed_m_s))
            lines.append(rl_goal(sign * distance, 0.0, 0.0))
            if not started:
                lines.append(rl_on())
            started = True
    if started:
        lines.append(rl_status())
    return lines


class BodyCommandLink:
    """Uniform request/reply wrapper over serial (pyserial-like) or UDP transport."""

    def __init__(self, port: object, *, udp: bool, timeout_s: float = 1.0) -> None:
        self.port = port
        self.udp = udp
        self.timeout_s = timeout_s
        self._buffer = b""

    def request(self, command: str) -> list[str]:
        if self.udp:
            reply = self.port.request(command, timeout_s=self.timeout_s, retries=1, idempotent=False)  # type: ignore[attr-defined]
            return [re.sub(r"^#[0-9]+ ", "", line).strip() for line in reply.lines]
        self.port.write((command + "\n").encode("ascii"))  # type: ignore[attr-defined]
        deadline = time.monotonic() + self.timeout_s
        lines: list[str] = []
        while time.monotonic() < deadline:
            waiting = getattr(self.port, "in_waiting", 0)
            chunk = self.port.read(waiting or 1)  # type: ignore[attr-defined]
            if chunk:
                self._buffer += chunk
                while b"\n" in self._buffer:
                    raw, self._buffer = self._buffer.split(b"\n", 1)
                    text = raw.decode("ascii", errors="replace").strip()
                    if not text:
                        continue
                    lines.append(text)
                    if _reply_complete(command, text):
                        return lines
            else:
                time.sleep(0.005)
        raise TimeoutError(f"timeout waiting for reply to {command!r}; got {lines}")


def _reply_complete(command: str, line: str) -> bool:
    verb = command.strip().lower()
    if line.startswith(("ok ", "error ", "warn ")):
        return True
    if verb == "rl status":
        return line.startswith("rl mode=")
    if verb == "status":
        return "state=" in line
    return False


def send_checked(link: BodyCommandLink, command: str) -> list[str]:
    lines = link.request(command)
    if any(line.startswith("error ") for line in lines):
        raise RlReplyError(f"{command!r} -> {lines}")
    return lines


def read_rl_status(link: BodyCommandLink) -> RlStatus:
    for line in link.request(rl_status()):
        status = parse_rl_status(line)
        if status is not None:
            return status
    raise RlReplyError("no RL status line in reply")


class RlKeepalive:
    """Refresh the 2 s RL command watchdog with RL speed while RL is active.

    RL speed is used instead of RL goal because a goal received during active
    RL restarts the local odometry frame. Any error reply or safe stop stops
    the keepalive and is recorded in the failure attribute.
    """

    def __init__(
        self,
        link: BodyCommandLink,
        speed_m_s: float,
        *,
        interval_s: float = RL_KEEPALIVE_INTERVAL_S,
        lock: threading.Lock | None = None,
        on_failure: Callable[[str], None] | None = None,
    ) -> None:
        if interval_s <= 0 or interval_s >= RL_COMMAND_TIMEOUT_S:
            raise ValueError("interval_s must be in (0, 2.0)")
        self.link = link
        self.speed_command = rl_speed(speed_m_s)
        self.interval_s = interval_s
        self.lock = lock or threading.Lock()
        self.on_failure = on_failure
        self.failure: str | None = None
        self.refreshes = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> RlKeepalive:
        self._thread = threading.Thread(target=self._run, name="aida-rl-keepalive", daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _run(self) -> None:
        while not self._stop.wait(self.interval_s):
            try:
                with self.lock:
                    send_checked(self.link, self.speed_command)
                    status = read_rl_status(self.link)
            except (RlReplyError, TimeoutError, OSError) as error:
                self._fail(str(error))
                return
            self.refreshes += 1
            if not status.active:
                self._fail(f"rl inactive: reason={status.reason} safe_stop={int(status.safe_stop)}")
                return

    def _fail(self, message: str) -> None:
        self.failure = message
        if self.on_failure is not None:
            self.on_failure(message)

    def __enter__(self) -> RlKeepalive:
        return self.start()

    def __exit__(self, *_args: object) -> None:
        self.stop()
