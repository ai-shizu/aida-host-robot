import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.body_serial_bridge import (
    DEFAULT_DURATION_MS,
    BodyStatusTracker,
    MotionInputError,
    UnsupportedActionError,
    convert_motion,
    extract_motions,
    motion_to_lines,
    parse_body_status,
    parse_gaze_map,
    plan_sequence,
    send_plan,
)

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / "scripts" / "body_serial_bridge.py"


@pytest.mark.parametrize("action", ["nod", "deny", "joy", "prompt", "retreat", "approach", "hold", "turn_to"])
def test_supported_actions_map_to_action_lines(action: str) -> None:
    assert motion_to_lines({"action": action, "intensity": 0.4567, "duration_ms": 900}) == [
        f"ACTION {action} 0.457 900"
    ]


@pytest.mark.parametrize("action", ["dim_face", "restore_face"])
def test_face_actions_are_skipped_without_serial_lines(action: str) -> None:
    conversion = convert_motion({"action": action, "duration_ms": 500})
    assert conversion.lines == ()
    assert conversion.skipped is True
    assert "LCD" in conversion.reason


def test_duration_zero_uses_server_default_and_records_note() -> None:
    conversion = convert_motion({"action": "nod", "duration_ms": 0})
    assert conversion.lines == (f"ACTION nod 0.500 {DEFAULT_DURATION_MS}",)
    assert any("default" in note for note in conversion.notes)


def test_missing_duration_uses_server_default() -> None:
    conversion = convert_motion({"action": "nod"})
    assert conversion.lines == (f"ACTION nod 0.500 {DEFAULT_DURATION_MS}",)
    assert any("default" in note for note in conversion.notes)


def test_duration_and_intensity_are_clamped() -> None:
    conversion = convert_motion({"action": "joy", "intensity": 1.5, "duration_ms": 6000})
    assert conversion.lines == ("ACTION joy 1.000 5000",)
    low = convert_motion({"action": "joy", "intensity": -0.2, "duration_ms": -4})
    assert low.lines == ("ACTION joy 0.000 1",)


def test_unknown_action_raises_clear_error() -> None:
    with pytest.raises(UnsupportedActionError):
        motion_to_lines({"action": "dance"})


def test_nonzero_linear_transport_uses_vel_instead_of_action() -> None:
    conversion = convert_motion(
        {"action": "approach", "intensity": 0.8, "duration_ms": 800, "linear_x": 0.18, "linear_y": -0.02}
    )
    assert conversion.lines == ("VEL 0.180 -0.020",)
    assert any("instead of ACTION" in note for note in conversion.notes)


def test_long_manual_velocity_gets_keepalive_events() -> None:
    steps = plan_sequence(
        [{"action": "retreat", "duration_ms": 1700, "linear_x": -0.2, "linear_y": 0.0}]
    )
    assert steps[0]["start_ms"] == 0
    assert steps[0]["duration_ms"] == 1700
    assert [(event["start_ms"], event["line"]) for event in steps[0]["events"]] == [
        (0, "VEL -0.200 0.000"),
        (800, "VEL -0.200 0.000"),
        (1600, "VEL -0.200 0.000"),
    ]


def test_plan_sequence_schedules_actions_back_to_back() -> None:
    steps = plan_sequence(
        [
            {"action": "nod", "duration_ms": 100},
            {"action": "dim_face", "duration_ms": 500},
            {"action": "deny", "duration_ms": 200},
        ]
    )
    assert [step["start_ms"] for step in steps] == [0, 100, 100]
    assert steps[1]["skipped"] is True
    assert steps[2]["lines"] == ["ACTION deny 0.500 200"]


def test_extract_motions_from_reaction_decision_remaining_http_and_raw_list() -> None:
    first = {"action": "approach", "duration_ms": 300}
    second = {"action": "nod", "duration_ms": 400}
    reaction_message = {"type": "decision.reaction", "reaction": {"motions": [first]}}
    final_message = {
        "type": "decision",
        "decision": {"motions": [first, second], "remaining_motions": [second]},
    }
    http_decision = {"motions": [first, second], "remaining_motions": [second]}

    assert extract_motions(reaction_message) == [first]
    assert extract_motions(final_message) == [second]
    assert extract_motions(http_decision) == [first, second]
    assert extract_motions([first, second]) == [first, second]


def test_extract_motions_rejects_unknown_shape() -> None:
    with pytest.raises(MotionInputError):
        extract_motions({"type": "telemetry", "payload": {}})


def test_jsonl_dry_run_cli_prints_schedule_without_opening_serial(tmp_path: Path) -> None:
    input_path = tmp_path / "decisions.jsonl"
    rows = [
        {"type": "decision.reaction", "reaction": {"motions": [{"action": "nod", "duration_ms": 100}]}},
        {"action": "dim_face", "duration_ms": 200},
    ]
    input_path.write_text("\n".join(json.dumps(row) for row in rows) + "\n")
    result = subprocess.run(
        [sys.executable, str(BRIDGE), "--input", str(input_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "dry-run: no serial port opened" in result.stdout
    assert "t=0ms send[0]: ACTION nod 0.500 100" in result.stdout
    assert "t=100ms skip[1] dim_face" in result.stdout
    assert "t=100ms send[end]: STOP" in result.stdout


def test_invalid_input_exits_nonzero(tmp_path: Path) -> None:
    input_path = tmp_path / "invalid.json"
    input_path.write_text(json.dumps({"action": "unknown-action"}))
    result = subprocess.run(
        [sys.executable, str(BRIDGE), "--input", str(input_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0
    assert "unknown action" in result.stderr


def test_send_plan_writes_commands_and_reads_replies() -> None:
    class FakeSerial:
        def __init__(self) -> None:
            self.writes: list[bytes] = []
            self.incoming = bytearray()
            self.in_waiting = 0

        def write(self, data: bytes) -> int:
            self.writes.append(data)
            command = data.decode().strip().split()[0].lower()
            self.incoming.extend(f"ok {command}\n".encode())
            self.in_waiting = len(self.incoming)
            return len(data)

        def read(self, count: int) -> bytes:
            data = bytes(self.incoming[:count])
            del self.incoming[:count]
            self.in_waiting = len(self.incoming)
            return data

    serial = FakeSerial()
    steps = plan_sequence([{"action": "nod", "duration_ms": 1}])
    received = send_plan(serial, steps, stop_at_end=True, reply_listen_ms=1, emit=lambda line: None)
    assert serial.writes == [b"ACTION nod 0.500 1\n", b"STOP\n"]
    assert "ok action" in received
    assert "ok stop" in received


def test_neck_angle_emits_servo_before_action() -> None:
    conversion = convert_motion({"action": "nod", "duration_ms": 100, "neck_angle_deg": -35})
    assert conversion.servo_line == "SERVO -35.0"
    assert motion_to_lines({"action": "nod", "duration_ms": 100, "neck_angle_deg": -35}) == [
        "SERVO -35.0",
        "ACTION nod 0.500 100",
    ]
    steps = plan_sequence([{"action": "nod", "duration_ms": 100, "neck_angle_deg": -35}])
    assert [(event["start_ms"], event["line"]) for event in steps[0]["events"]] == [
        (0, "SERVO -35.0"),
        (0, "ACTION nod 0.500 100"),
    ]


@pytest.mark.parametrize("field", ["neck_angle_deg", "servo_angle_deg", "gaze_angle_deg"])
def test_neck_angle_aliases_are_accepted(field: str) -> None:
    conversion = convert_motion({"action": "hold", field: 12.25})
    assert conversion.servo_line == "SERVO 12.2"


@pytest.mark.parametrize("angle,expected", [(75.0, "SERVO 60.0"), (-75.0, "SERVO -60.0")])
def test_neck_angle_is_clamped_to_hs5065mg_limits(angle: float, expected: str) -> None:
    conversion = convert_motion({"action": "nod", "neck_angle_deg": angle})
    assert conversion.servo_line == expected
    assert any("clamped" in note for note in conversion.notes)


def test_conflicting_neck_angle_aliases_are_rejected() -> None:
    with pytest.raises(MotionInputError):
        convert_motion({"action": "nod", "neck_angle_deg": 10, "servo_angle_deg": 11})


def test_gaze_map_maps_target_participant_to_servo_angle() -> None:
    gaze_map = parse_gaze_map("a=-35,b=35")
    steps = plan_sequence(
        [{"action": "turn_to", "target_participant_id": "a", "duration_ms": 100}],
        gaze_map=gaze_map,
    )
    assert [(event["start_ms"], event["line"]) for event in steps[0]["events"]][:2] == [
        (0, "SERVO -35.0"),
        (0, "ACTION turn_to 0.500 100"),
    ]


def test_gaze_map_does_not_emit_servo_for_skipped_face_action() -> None:
    steps = plan_sequence(
        [{"action": "dim_face", "target_participant_id": "a", "duration_ms": 100}],
        gaze_map={"a": -35.0},
    )
    assert steps[0]["skipped"] is True
    assert steps[0]["events"] == []


def test_manual_velocity_keepalive_does_not_repeat_servo() -> None:
    steps = plan_sequence(
        [
            {
                "action": "approach",
                "duration_ms": 1700,
                "linear_x": 0.2,
                "neck_angle_deg": 10,
            }
        ]
    )
    assert [(event["start_ms"], event["line"]) for event in steps[0]["events"]] == [
        (0, "SERVO 10.0"),
        (0, "VEL 0.200 0.000"),
        (800, "VEL 0.200 0.000"),
        (1600, "VEL 0.200 0.000"),
    ]


def test_parse_gaze_map_rejects_bad_input() -> None:
    with pytest.raises(MotionInputError):
        parse_gaze_map("a")
    with pytest.raises(MotionInputError):
        parse_gaze_map("a=1,a=2")


def test_parse_body_status_reads_sprint2_fields() -> None:
    line = (
        "time_ms=1234 state=ready brake=0 tof_en=0 bound=1 "
        "servo_ready=1 servo_deg=-35.00,12.50 audio_ready=0"
    )
    status = parse_body_status(line)
    assert status is not None
    assert status.time_ms == 1234
    assert status.state == "ready"
    assert status.brake is False
    assert status.tof_enabled is False
    assert status.bound_latched is True
    assert status.servo_ready is True
    assert status.servo_target_deg == pytest.approx(-35.0)
    assert status.servo_commanded_deg == pytest.approx(12.5)


def test_parse_body_status_tolerates_sprint1_missing_fields() -> None:
    status = parse_body_status("time_ms=10 state=manual brake=1")
    assert status is not None
    assert status.tof_enabled is None
    assert status.bound_latched is None
    assert status.servo_ready is None
    assert status.servo_target_deg is None
    assert status.servo_commanded_deg is None


def test_parse_body_status_ignores_ack_and_error_lines() -> None:
    assert parse_body_status("ok servo") is None
    assert parse_body_status("error servo unavailable") is None
    assert parse_body_status("aida body ready") is None


def test_body_status_tracker_flags_bound_latch_and_returns_reset_once() -> None:
    tracker = BodyStatusTracker()
    first = tracker.observe("time_ms=1 state=fault brake=1 tof_en=0 bound=1 servo_ready=1 servo_deg=0.00,0.00")
    assert first.bound_latch_started is True
    assert first.recovery_command == "RESET"
    repeat = tracker.observe("time_ms=2 state=fault brake=1 tof_en=0 bound=1 servo_ready=1 servo_deg=0.00,0.00")
    assert repeat.bound_latch_started is False
    assert repeat.recovery_command is None
    cleared = tracker.observe("time_ms=3 state=ready brake=0 tof_en=0 bound=0 servo_ready=1 servo_deg=0.00,0.00")
    assert cleared.recovery_command is None
    relatched = tracker.observe("time_ms=4 state=fault brake=1 tof_en=0 bound=1 servo_ready=1 servo_deg=0.00,0.00")
    assert relatched.recovery_command == "RESET"


def test_body_status_tracker_recognizes_error_lines() -> None:
    tracker = BodyStatusTracker()
    observation = tracker.observe("error servo unavailable")
    assert observation.error == "error servo unavailable"
    assert tracker.errors == ["error servo unavailable"]


def test_send_plan_auto_reset_bound_is_logged_and_written() -> None:
    class LatchingSerial:
        def __init__(self) -> None:
            self.writes: list[bytes] = []
            self.incoming = bytearray()
            self.in_waiting = 0

        def write(self, data: bytes) -> int:
            self.writes.append(data)
            command = data.decode().strip().split()[0].lower()
            self.incoming.extend(f"ok {command}\n".encode())
            if command == "action":
                self.incoming.extend(
                    b"time_ms=1 state=fault brake=1 tof_en=0 bound=1 servo_ready=1 servo_deg=0.00,0.00\n"
                )
            self.in_waiting = len(self.incoming)
            return len(data)

        def read(self, count: int) -> bytes:
            data = bytes(self.incoming[:count])
            del self.incoming[:count]
            self.in_waiting = len(self.incoming)
            return data

    emitted: list[str] = []
    serial = LatchingSerial()
    steps = plan_sequence([{"action": "nod", "duration_ms": 1}])
    send_plan(
        serial,
        steps,
        stop_at_end=False,
        reply_listen_ms=1,
        emit=emitted.append,
        auto_reset_bound=True,
    )
    assert b"RESET\n" in serial.writes
    assert any("RESET" in line and "auto-reset" in line for line in emitted)


def test_default_cli_output_is_byte_identical_to_sprint1_shape(tmp_path: Path) -> None:
    input_path = tmp_path / "motion.json"
    input_path.write_text(json.dumps({"action": "nod", "duration_ms": 100}))
    result = subprocess.run(
        [sys.executable, str(BRIDGE), "--input", str(input_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout == (
        "dry-run: no serial port opened\n"
        "t=0ms send[0]: ACTION nod 0.500 100\n"
        "t=100ms send[end]: STOP\n"
    )


def test_gaze_map_cli_adds_servo_before_action(tmp_path: Path) -> None:
    input_path = tmp_path / "motion.json"
    input_path.write_text(json.dumps({"action": "turn_to", "target_participant_id": "a", "duration_ms": 100}))
    result = subprocess.run(
        [sys.executable, str(BRIDGE), "--input", str(input_path), "--gaze-map", "a=-35,b=35"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "t=0ms send[0]: SERVO -35.0\n" in result.stdout
    assert result.stdout.index("SERVO -35.0") < result.stdout.index("ACTION turn_to")
