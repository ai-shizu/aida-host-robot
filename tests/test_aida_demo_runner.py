import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "scripts" / "aida_demo_runner.py"
SCENARIO = ROOT / "scripts" / "demo" / "first_meeting_scenario.json"


def run_runner(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(RUNNER), *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )


def test_dry_run_in_process_demo_uses_server_decisions_and_simulated_replies() -> None:
    result = run_runner("--mode", "dry-run", "--scenario", str(SCENARIO))
    assert result.returncode == 0, result.stderr
    assert "turn 1" in result.stdout
    assert "decision mode=" in result.stdout
    assert "> SERVO -35.0" in result.stdout
    assert "> VEL " in result.stdout or "> ACTION " in result.stdout
    assert "< ok " in result.stdout
    assert "status state=" in result.stdout
    assert "tof_en=0" in result.stdout
    assert "bound=0" in result.stdout
    assert "summary:" in result.stdout


def test_mock_bound_latch_is_detected_and_reset_when_enabled() -> None:
    result = run_runner("--mode", "mock", "--scenario", str(SCENARIO), "--auto-reset-bound")
    assert result.returncode == 0, result.stderr
    assert "bound latch detected" in result.stdout
    assert "> RESET" in result.stdout
    assert "recovery confirmed" in result.stdout
    assert "bound_latches=1" in result.stdout
    assert "resets=1" in result.stdout


def test_mock_bound_latch_reports_reset_without_sending_it_by_default() -> None:
    result = run_runner("--mode", "mock", "--scenario", str(SCENARIO))
    assert result.returncode == 0, result.stderr
    assert "recovery command is RESET" in result.stdout
    assert "not sent" in result.stdout
    assert "> RESET" not in result.stdout


def test_decisions_json_replay_maps_target_participant_through_gaze_map(tmp_path: Path) -> None:
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(
        json.dumps(
            {
                "participants": [
                    {"participant_id": "a", "display_name": "アオイ"},
                    {"participant_id": "b", "display_name": "ハル"},
                ],
                "gaze_map": {"a": -35, "b": 35},
                "turns": [
                    {
                        "speaker_id": "a",
                        "text": "はじめまして。",
                        "decision": {"trigger": "manual", "force": True},
                    }
                ],
            },
            ensure_ascii=False,
        )
    )
    decisions_path = tmp_path / "decisions.json"
    decisions_path.write_text(
        json.dumps(
            [
                {
                    "mode": "acknowledge",
                    "speech": {"text": "二人の笑いに同調します。"},
                    "motions": [
                        {"action": "nod", "target_participant_id": "b", "duration_ms": 100},
                    ],
                }
            ],
            ensure_ascii=False,
        )
    )
    log_path = tmp_path / "demo.jsonl"
    result = run_runner(
        "--mode",
        "dry-run",
        "--scenario",
        str(scenario_path),
        "--decisions-json",
        str(decisions_path),
        "--log-json",
        str(log_path),
    )
    assert result.returncode == 0, result.stderr
    assert "> SERVO 35.0" in result.stdout
    assert "> ACTION nod 0.500 100" in result.stdout
    entries = [json.loads(line) for line in log_path.read_text().splitlines()]
    assert any(entry["kind"] == "decision" for entry in entries)
    assert any(entry["kind"] == "serial" and entry["message"] == "> SERVO 35.0" for entry in entries)


def test_websocket_replay_uses_reaction_then_remaining_motions(tmp_path: Path) -> None:
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(
        json.dumps(
            {
                "participants": [
                    {"participant_id": "a", "display_name": "アオイ"},
                    {"participant_id": "b", "display_name": "ハル"},
                ],
                "turns": [
                    {"speaker_id": "a", "text": "こんにちは。", "decision": {"trigger": "manual"}}
                ],
            },
            ensure_ascii=False,
        )
    )
    decisions_path = tmp_path / "decisions.json"
    decisions_path.write_text(
        json.dumps(
            [
                [
                    {"type": "decision.reaction", "reaction": {"motions": [{"action": "nod", "duration_ms": 40}]}},
                    {
                        "type": "decision",
                        "decision": {
                            "mode": "acknowledge",
                            "motions": [{"action": "nod", "duration_ms": 100}],
                            "remaining_motions": [{"action": "joy", "duration_ms": 60}],
                        },
                    },
                ]
            ],
            ensure_ascii=False,
        )
    )
    result = run_runner(
        "--mode",
        "dry-run",
        "--scenario",
        str(scenario_path),
        "--decisions-json",
        str(decisions_path),
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.index("> ACTION nod 0.500 40") < result.stdout.index("> ACTION joy 0.500 60")
    assert "> ACTION nod 0.500 100" not in result.stdout


def test_live_mode_requires_port() -> None:
    result = run_runner("--mode", "live", "--scenario", str(SCENARIO))
    assert result.returncode == 2
    assert "--port is required" in result.stderr
