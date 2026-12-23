#!/usr/bin/env python3
"""Translate server motion decisions into body firmware USB serial commands."""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DURATION_MS = 700
MIN_DURATION_MS = 1
MAX_DURATION_MS = 5000
DEFAULT_INTENSITY = 0.5
MANUAL_VEL_KEEPALIVE_MS = 800

SUPPORTED_ACTIONS = ("nod", "deny", "joy", "prompt", "retreat", "approach", "hold", "turn_to")
FACE_ONLY_ACTIONS = {"dim_face", "restore_face"}
LINEAR_TRANSPORT_ACTIONS = {"approach", "retreat", "turn_to", "hold", "prompt"}


class MotionInputError(ValueError):
    """Input JSON does not match the server motion contract."""


class UnsupportedActionError(MotionInputError):
    """The requested robot action has no body serial representation."""


class BridgeRuntimeError(RuntimeError):
    """The serial bridge could not complete an operator-facing action."""


@dataclass(frozen=True)
class MotionConversion:
    action: str
    lines: tuple[str, ...]
    duration_ms: int
    skipped: bool
    reason: str
    notes: tuple[str, ...]
    uses_manual_velocity: bool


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


def _finite_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise MotionInputError(f"{field} must be a number")
    number = float(value)
    if not math.isfinite(number):
        raise MotionInputError(f"{field} must be finite")
    return number


def _optional_number(motion: dict[str, object], field: str) -> float:
    value = motion.get(field)
    if value is None:
        return 0.0
    return _finite_number(value, field)


def _integer_duration(value: object) -> int:
    number = _finite_number(value, "duration_ms")
    if not number.is_integer():
        raise MotionInputError("duration_ms must be an integer")
    return int(number)


def _format_component(value: float) -> float:
    rounded = round(value, 3)
    return 0.0 if rounded == 0 else rounded


def convert_motion(motion: dict[str, object]) -> MotionConversion:
    if not isinstance(motion, dict):
        raise MotionInputError("motion must be a JSON object")
    action_value = motion.get("action")
    if not isinstance(action_value, str) or not action_value:
        raise MotionInputError("motion.action must be a non-empty string")
    action = action_value
    if action not in SUPPORTED_ACTIONS and action not in FACE_ONLY_ACTIONS:
        supported = ", ".join([*SUPPORTED_ACTIONS, *sorted(FACE_ONLY_ACTIONS)])
        raise UnsupportedActionError(f"unknown action {action!r}; supported actions: {supported}")

    notes: list[str] = []
    intensity = DEFAULT_INTENSITY if motion.get("intensity") is None else _finite_number(motion["intensity"], "intensity")
    clamped_intensity = min(1.0, max(0.0, intensity))
    if clamped_intensity != intensity:
        notes.append(f"intensity {intensity:g} clamped to {clamped_intensity:g}")
    intensity = clamped_intensity

    if motion.get("duration_ms") is None:
        duration_ms = DEFAULT_DURATION_MS
        notes.append(f"duration_ms missing or zero; applied default {DEFAULT_DURATION_MS}ms")
    else:
        raw_duration = _integer_duration(motion["duration_ms"])
        if raw_duration == 0:
            duration_ms = DEFAULT_DURATION_MS
            notes.append(f"duration_ms missing or zero; applied default {DEFAULT_DURATION_MS}ms")
        else:
            duration_ms = raw_duration
        clamped_duration = min(MAX_DURATION_MS, max(MIN_DURATION_MS, duration_ms))
        if clamped_duration != duration_ms:
            notes.append(f"duration_ms {duration_ms} clamped to {clamped_duration}")
        duration_ms = clamped_duration

    linear_x = min(1.0, max(-1.0, _optional_number(motion, "linear_x")))
    linear_y = min(1.0, max(-1.0, _optional_number(motion, "linear_y")))
    linear_x = _format_component(linear_x)
    linear_y = _format_component(linear_y)
    linear_active = math.hypot(linear_x, linear_y) > 0.0
    head_yaw_rate_dps = _optional_number(motion, "head_yaw_rate_dps")

    if action in FACE_ONLY_ACTIONS:
        return MotionConversion(
            action=action,
            lines=(),
            duration_ms=0,
            skipped=True,
            reason="production head has no LCD; face brightness commands have no physical effect",
            notes=tuple(notes),
            uses_manual_velocity=False,
        )

    uses_manual_velocity = linear_active and action in LINEAR_TRANSPORT_ACTIONS
    if uses_manual_velocity:
        lines = (f"VEL {linear_x:.3f} {linear_y:.3f}",)
        notes.append(
            "linear velocity cannot be combined with ACTION on the bench protocol; using VEL instead of ACTION"
        )
    else:
        lines = (f"ACTION {action} {intensity:.3f} {duration_ms}",)
        if linear_active:
            notes.append(
                "linear_x/linear_y are not representable in ACTION; using the firmware primitive default direction"
            )
    if head_yaw_rate_dps != 0.0:
        notes.append("head_yaw_rate_dps is not representable in the bench serial protocol and was not forwarded")

    return MotionConversion(
        action=action,
        lines=lines,
        duration_ms=duration_ms,
        skipped=False,
        reason="",
        notes=tuple(notes),
        uses_manual_velocity=uses_manual_velocity,
    )


def motion_to_lines(motion: dict[str, object]) -> list[str]:
    return list(convert_motion(motion).lines)


def _motion_list(value: object, field: str) -> list[dict[str, object]]:
    if not isinstance(value, list):
        raise MotionInputError(f"{field} must be a list")
    motions = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise MotionInputError(f"{field}[{index}] must be an object")
        motions.append(dict(item))
    return motions


def extract_motions(message: object) -> list[dict[str, object]]:
    if isinstance(message, list):
        return _motion_list(message, "motion list")
    if not isinstance(message, dict):
        raise MotionInputError("input item must be a motion, decision, or WebSocket message object")

    message_type = message.get("type")
    if message_type == "decision.reaction":
        reaction = message.get("reaction")
        if not isinstance(reaction, dict):
            raise MotionInputError("decision.reaction message must contain a reaction object")
        return _motion_list(reaction.get("motions", []), "reaction.motions")
    if message_type == "decision":
        decision = message.get("decision")
        if not isinstance(decision, dict):
            raise MotionInputError("decision message must contain a decision object")
        field = "remaining_motions" if "remaining_motions" in decision else "motions"
        return _motion_list(decision.get(field, []), f"decision.{field}")
    if message_type is not None:
        raise MotionInputError(f"unsupported message type {message_type!r}")
    if "action" in message:
        return [dict(message)]
    if "motions" in message:
        return _motion_list(message.get("motions", []), "decision.motions")
    if "remaining_motions" in message:
        return _motion_list(message.get("remaining_motions", []), "decision.remaining_motions")
    raise MotionInputError("unsupported input object shape")


def plan_sequence(motions: Iterable[dict[str, object]]) -> list[dict[str, object]]:
    steps = []
    cursor_ms = 0
    for motion_index, motion in enumerate(motions):
        conversion = convert_motion(motion)
        events = []
        if not conversion.skipped:
            for line in conversion.lines:
                events.append({"start_ms": cursor_ms, "line": line})
            if conversion.uses_manual_velocity:
                keepalive_ms = cursor_ms + MANUAL_VEL_KEEPALIVE_MS
                end_ms = cursor_ms + conversion.duration_ms
                while keepalive_ms < end_ms:
                    for line in conversion.lines:
                        events.append({"start_ms": keepalive_ms, "line": line})
                    keepalive_ms += MANUAL_VEL_KEEPALIVE_MS
        step_duration = 0 if conversion.skipped else conversion.duration_ms
        steps.append(
            {
                "motion_index": motion_index,
                "action": conversion.action,
                "start_ms": cursor_ms,
                "duration_ms": step_duration,
                "lines": list(conversion.lines),
                "events": events,
                "skipped": conversion.skipped,
                "reason": conversion.reason,
                "notes": list(conversion.notes),
            }
        )
        cursor_ms += step_duration
    return steps


def sequence_end_ms(steps: list[dict[str, object]]) -> int:
    end_ms = 0
    for step in steps:
        end_ms = max(end_ms, int(step["start_ms"]) + int(step["duration_ms"]))
    return end_ms


def load_input_objects(text: str) -> list[object]:
    if not text.strip():
        raise MotionInputError("input is empty")
    try:
        document = json.loads(text)
    except json.JSONDecodeError:
        objects = []
        for line_number, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as error:
                raise MotionInputError(f"invalid JSON Lines input at line {line_number}: {error.msg}") from None
            if isinstance(item, list):
                objects.extend(item)
            else:
                objects.append(item)
        if not objects:
            raise MotionInputError("input is empty") from None
        return objects
    if isinstance(document, list):
        return list(document)
    return [document]


def collect_motions(objects: Iterable[object]) -> list[dict[str, object]]:
    motions = []
    errors = []
    for index, item in enumerate(objects):
        try:
            motions.extend(extract_motions(item))
        except MotionInputError as error:
            errors.append(f"input[{index}]: {error}")
    if errors:
        raise MotionInputError("; ".join(errors))
    return motions


def format_dry_run(steps: list[dict[str, object]], *, stop_at_end: bool) -> str:
    output = ["dry-run: no serial port opened"]
    for step in steps:
        motion_index = int(step["motion_index"])
        if step["skipped"]:
            output.append(f"t={step['start_ms']}ms skip[{motion_index}] {step['action']}: {step['reason']}")
            continue
        for event in step["events"]:
            output.append(f"t={event['start_ms']}ms send[{motion_index}]: {event['line']}")
        for note in step["notes"]:
            output.append(f"note[{motion_index}]: {note}")
    if stop_at_end:
        output.append(f"t={sequence_end_ms(steps)}ms send[end]: STOP")
    return "\n".join(output)


def _drain_serial(serial: object, buffer: SerialLineBuffer, emit: Callable[[str], None], received: list[str]) -> None:
    waiting = int(getattr(serial, "in_waiting", 0))
    chunk = serial.read(waiting if waiting else 1)
    if not chunk:
        return
    for line in buffer.feed(chunk):
        received.append(line)
        emit(f"< {line}")


def send_plan(
    serial: object,
    steps: list[dict[str, object]],
    *,
    stop_at_end: bool = True,
    reply_listen_ms: int = 100,
    emit: Callable[[str], None] = print,
) -> list[str]:
    timeline = []
    order = 0
    for step in steps:
        for event in step["events"]:
            timeline.append((int(event["start_ms"]), order, str(event["line"])))
            order += 1
    if stop_at_end:
        timeline.append((sequence_end_ms(steps), order, "STOP"))
    timeline.sort(key=lambda item: (item[0], item[1]))

    buffer = SerialLineBuffer()
    received: list[str] = []
    sequence_started = time.monotonic()
    for start_ms, _, line in timeline:
        target = sequence_started + start_ms / 1000.0
        while True:
            remaining = target - time.monotonic()
            if remaining <= 0:
                break
            _drain_serial(serial, buffer, emit, received)
            time.sleep(min(0.005, remaining))
        serial.write(line.encode("ascii") + b"\n")
        emit(f"> {line}")
        _drain_serial(serial, buffer, emit, received)

    listen_deadline = time.monotonic() + reply_listen_ms / 1000.0
    while time.monotonic() < listen_deadline:
        _drain_serial(serial, buffer, emit, received)
        time.sleep(0.005)
    return received


def open_serial_port(port: str, baud: int) -> object:
    try:
        import serial
    except ImportError as error:
        raise BridgeRuntimeError("pyserial is required for --port; install the dev dependencies first") from error
    return serial.Serial(port, baud, timeout=0)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="JSON, JSON array, or JSON Lines input file; stdin when omitted")
    parser.add_argument("--port", help="serial port such as /dev/ttyACM0; omit for dry run")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--stop-at-end", dest="stop_at_end", action="store_true", default=True)
    parser.add_argument("--no-stop-at-end", dest="stop_at_end", action="store_false")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        text = args.input.read_text() if args.input else sys.stdin.read()
    except OSError as error:
        print(f"error: cannot read input: {error}", file=sys.stderr)
        return 2

    try:
        motions = collect_motions(load_input_objects(text))
        steps = plan_sequence(motions)
    except MotionInputError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    if not args.port:
        print(format_dry_run(steps, stop_at_end=args.stop_at_end))
        return 0

    try:
        with open_serial_port(args.port, args.baud) as serial_port:
            send_plan(serial_port, steps, stop_at_end=args.stop_at_end)
    except (BridgeRuntimeError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
