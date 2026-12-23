import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.body_serial_bridge import (
    DEFAULT_DURATION_MS,
    MotionInputError,
    UnsupportedActionError,
    convert_motion,
    extract_motions,
    motion_to_lines,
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
