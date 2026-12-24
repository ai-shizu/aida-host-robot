#!/usr/bin/env python3
"""Translate server motion decisions into body firmware serial or UDP control commands."""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

DEFAULT_DURATION_MS = 700
MIN_DURATION_MS = 1
MAX_DURATION_MS = 5000
DEFAULT_INTENSITY = 0.5
MANUAL_VEL_KEEPALIVE_MS = 800
NECK_SERVO_MIN_ANGLE_DEG = -60.0
NECK_SERVO_MAX_ANGLE_DEG = 60.0
NECK_ANGLE_FIELDS = ("neck_angle_deg", "servo_angle_deg", "gaze_angle_deg")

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
    servo_line: str | None = None


@dataclass(frozen=True)
class BodyStatus:
    time_ms: int | None
    state: str | None
    brake: bool | None
    tof_enabled: bool | None
    bound_latched: bool | None
    servo_ready: bool | None
    servo_target_deg: float | None
    servo_commanded_deg: float | None


@dataclass(frozen=True)
class BodyLineObservation:
    line: str
    status: BodyStatus | None
    error: str | None
    bound_latch_started: bool
    recovery_command: str | None


class BodyStatusTracker:
    def __init__(self) -> None:
        self.last_status: BodyStatus | None = None
        self.bound_latched = False
        self.errors: list[str] = []

    def observe(self, line: str) -> BodyLineObservation:
        status = parse_body_status(line)
        error = line if line.startswith("error ") else None
        if error is not None:
            self.errors.append(line)
        bound_latch_started = False
        recovery_command = None
        if status is not None:
            self.last_status = status
            if status.bound_latched is True:
                bound_latch_started = not self.bound_latched
                self.bound_latched = True
                if bound_latch_started:
                    recovery_command = "RESET"
            elif status.bound_latched is False:
                self.bound_latched = False
        return BodyLineObservation(
            line=line,
            status=status,
            error=error,
            bound_latch_started=bound_latch_started,
            recovery_command=recovery_command,
        )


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


def validate_gaze_map(mapping: Mapping[str, object]) -> dict[str, float]:
    gaze_map: dict[str, float] = {}
    for participant_id, value in mapping.items():
        if not isinstance(participant_id, str) or not participant_id.strip():
            raise MotionInputError("gaze map participant IDs must be non-empty strings")
        key = participant_id.strip()
        if key in gaze_map:
            raise MotionInputError(f"gaze map contains duplicate participant {key!r}")
        gaze_map[key] = _finite_number(value, f"gaze map angle for {key!r}")
    return gaze_map


def parse_gaze_map(text: str) -> dict[str, float]:
    entries: dict[str, object] = {}
    for raw_entry in text.split(","):
        entry = raw_entry.strip()
        if not entry:
            continue
        participant_id, separator, angle_text = entry.partition("=")
        if not separator or not participant_id.strip() or not angle_text.strip():
            raise MotionInputError("gaze map entries must use participant=angle_deg")
        key = participant_id.strip()
        if key in entries:
            raise MotionInputError(f"gaze map contains duplicate participant {key!r}")
        try:
            entries[key] = float(angle_text.strip())
        except ValueError:
            raise MotionInputError(f"gaze map angle for {key!r} must be a number") from None
    return validate_gaze_map(entries)


def _format_servo_angle(angle_deg: float) -> str:
    rounded = round(angle_deg, 1)
    if rounded == 0:
        rounded = 0.0
    return f"{rounded:.1f}"


def _explicit_neck_angle(motion: dict[str, object]) -> float | None:
    values = []
    for field in NECK_ANGLE_FIELDS:
        if motion.get(field) is not None:
            values.append((field, _finite_number(motion[field], field)))
    if not values:
        return None
    first_angle = values[0][1]
    if any(abs(angle - first_angle) > 1e-9 for _, angle in values[1:]):
        fields = ", ".join(field for field, _ in values)
        raise MotionInputError(f"conflicting neck angle aliases: {fields}")
    return first_angle


def _servo_line_for_motion(
    motion: dict[str, object],
    gaze_map: Mapping[str, float] | None,
    notes: list[str],
) -> str | None:
    angle = _explicit_neck_angle(motion)
    if angle is None and gaze_map:
        participant_id = motion.get("target_participant_id")
        if isinstance(participant_id, str):
            angle = gaze_map.get(participant_id)
    if angle is None:
        return None
    clamped = min(NECK_SERVO_MAX_ANGLE_DEG, max(NECK_SERVO_MIN_ANGLE_DEG, angle))
    if clamped != angle:
        notes.append(f"neck angle {angle:.1f}deg clamped to {clamped:.1f}deg")
    return f"SERVO {_format_servo_angle(clamped)}"


def convert_motion(
    motion: dict[str, object],
    *,
    gaze_map: Mapping[str, float] | None = None,
) -> MotionConversion:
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

    servo_line = _servo_line_for_motion(motion, gaze_map, notes)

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
        servo_line=servo_line,
    )


def motion_to_lines(motion: dict[str, object], *, gaze_map: Mapping[str, float] | None = None) -> list[str]:
    conversion = convert_motion(motion, gaze_map=gaze_map)
    lines = [conversion.servo_line] if conversion.servo_line else []
    lines.extend(conversion.lines)
    return lines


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


def plan_sequence(
    motions: Iterable[dict[str, object]],
    *,
    gaze_map: Mapping[str, float] | None = None,
) -> list[dict[str, object]]:
    steps = []
    cursor_ms = 0
    for motion_index, motion in enumerate(motions):
        conversion = convert_motion(motion, gaze_map=gaze_map)
        events = []
        if not conversion.skipped:
            if conversion.servo_line:
                events.append({"start_ms": cursor_ms, "line": conversion.servo_line})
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
                "lines": ([conversion.servo_line] if conversion.servo_line else []) + list(conversion.lines),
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


def _bool01(value: str | None) -> bool | None:
    if value == "1":
        return True
    if value == "0":
        return False
    return None


def _float_or_none(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def parse_body_status(line: str) -> BodyStatus | None:
    stripped = line.strip()
    if stripped.startswith(("ok ", "error ", "warn ")):
        return None
    fields: dict[str, str] = {}
    for token in stripped.split():
        key, separator, value = token.partition("=")
        if separator:
            fields[key] = value
    if "time_ms" not in fields or "state" not in fields:
        return None
    try:
        time_ms = int(fields["time_ms"])
    except ValueError:
        time_ms = None
    servo_target_deg = None
    servo_commanded_deg = None
    servo_deg = fields.get("servo_deg")
    if servo_deg is not None:
        target_text, _, commanded_text = servo_deg.partition(",")
        servo_target_deg = _float_or_none(target_text)
        servo_commanded_deg = _float_or_none(commanded_text)
    return BodyStatus(
        time_ms=time_ms,
        state=fields.get("state"),
        brake=_bool01(fields.get("brake")),
        tof_enabled=_bool01(fields.get("tof_en")),
        bound_latched=_bool01(fields.get("bound")),
        servo_ready=_bool01(fields.get("servo_ready")),
        servo_target_deg=servo_target_deg,
        servo_commanded_deg=servo_commanded_deg,
    )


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


def _drain_serial(
    serial: object,
    buffer: SerialLineBuffer,
    emit: Callable[[str], None],
    received: list[str],
    tracker: BodyStatusTracker | None = None,
) -> list[BodyLineObservation]:
    observations = []
    waiting = int(getattr(serial, "in_waiting", 0))
    chunk = serial.read(waiting if waiting else 1)
    if not chunk:
        return observations
    for line in buffer.feed(chunk):
        received.append(line)
        emit(f"< {line}")
        if tracker is not None:
            observations.append(tracker.observe(line))
    return observations


def drain_serial(
    serial: object,
    buffer: SerialLineBuffer,
    emit: Callable[[str], None],
    received: list[str],
    tracker: BodyStatusTracker | None = None,
) -> list[BodyLineObservation]:
    return _drain_serial(serial, buffer, emit, received, tracker)


def send_plan(
    serial: object,
    steps: list[dict[str, object]],
    *,
    stop_at_end: bool = True,
    reply_listen_ms: int = 100,
    emit: Callable[[str], None] = print,
    auto_reset_bound: bool = False,
    tracker: BodyStatusTracker | None = None,
    observation_sink: list[BodyLineObservation] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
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
    status_tracker = tracker or BodyStatusTracker()

    def drain_and_recover() -> None:
        observations = _drain_serial(serial, buffer, emit, received, status_tracker)
        if observation_sink is not None:
            observation_sink.extend(observations)
        if not auto_reset_bound:
            return
        for observation in observations:
            if observation.recovery_command is None:
                continue
            serial.write(observation.recovery_command.encode("ascii") + b"\n")
            emit(f"> {observation.recovery_command} (auto-reset after bound latch)")

    sequence_started = clock()
    for start_ms, _, line in timeline:
        target = sequence_started + start_ms / 1000.0
        while True:
            remaining = target - clock()
            if remaining <= 0:
                break
            drain_and_recover()
            sleep(min(0.005, remaining))
        serial.write(line.encode("ascii") + b"\n")
        emit(f"> {line}")
        drain_and_recover()

    listen_deadline = clock() + reply_listen_ms / 1000.0
    while clock() < listen_deadline:
        drain_and_recover()
        sleep(0.005)
    return received


def open_udp_port(host: str, port: int) -> object:
    try:
        from scripts.body_udp_transport import UdpBodyTransport
    except ImportError:
        from body_udp_transport import UdpBodyTransport

    return UdpBodyTransport(host, port)


def open_serial_port(port: str, baud: int) -> object:
    try:
        import serial
    except ImportError as error:
        raise BridgeRuntimeError("pyserial is required for --port; install the dev dependencies first") from error
    return serial.Serial(port, baud, timeout=0)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, help="JSON, JSON array, or JSON Lines input file; stdin when omitted")
    parser.add_argument("--transport", choices=("serial", "udp"), default="serial", help="body control transport")
    parser.add_argument("--port", help="serial port such as /dev/ttyACM0; omit for dry run in serial mode")
    parser.add_argument("--body-host", default="127.0.0.1", help="body host for --transport udp")
    parser.add_argument("--body-port", type=int, default=47030, help="body UDP control port")
    parser.add_argument("--baud", type=int, default=115200)
    parser.add_argument("--stop-at-end", dest="stop_at_end", action="store_true", default=True)
    parser.add_argument("--no-stop-at-end", dest="stop_at_end", action="store_false")
    parser.add_argument("--gaze-map", help="participant-to-neck-angle map such as 'a=-35,b=35'")
    parser.add_argument(
        "--auto-reset-bound",
        action="store_true",
        help="send RESET when body telemetry newly reports bound=1 (default: only report it)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        text = args.input.read_text() if args.input else sys.stdin.read()
    except OSError as error:
        print(f"error: cannot read input: {error}", file=sys.stderr)
        return 2

    try:
        gaze_map = parse_gaze_map(args.gaze_map) if args.gaze_map else None
        motions = collect_motions(load_input_objects(text))
        steps = plan_sequence(motions, gaze_map=gaze_map)
    except MotionInputError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    if args.transport == "serial" and not args.port:
        print(format_dry_run(steps, stop_at_end=args.stop_at_end))
        return 0

    try:
        if args.transport == "udp":
            transport = open_udp_port(args.body_host, args.body_port)
        else:
            transport = open_serial_port(args.port, args.baud)
        with transport as body_port:
            send_plan(body_port, steps, stop_at_end=args.stop_at_end, auto_reset_bound=args.auto_reset_bound)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    except (BridgeRuntimeError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
