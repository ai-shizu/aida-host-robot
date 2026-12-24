from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import aida_demo_runner as runner  # noqa: E402
from scripts.aida_mock_ws_server import MockDecisionServer, MockWsBehavior, load_groups  # noqa: E402

RUNNER = ROOT / "scripts" / "aida_demo_runner.py"
SCENARIO = ROOT / "scripts" / "demo" / "first_meeting_scenario.json"
RECORDED = ROOT / "scripts" / "demo" / "recorded_ws_decisions.json"
TOKEN = "local-test-operator-token"


def motion(action: str, duration_ms: int, **extra: Any) -> dict[str, Any]:
    base = {"action": action, "intensity": 0.5, "duration_ms": duration_ms, "target_participant_id": None}
    base.update(extra)
    return base


def reaction(decision_id: str, motions: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "type": "decision.reaction",
        "reaction": {
            "decision_id": decision_id,
            "session_id": "s",
            "mode": "topic_supply",
            "motions": motions,
            "priority": 0.5,
            "ready_ms": 1.0,
            "provisional": True,
        },
    }


def final(decision_id: str, remaining: list[dict[str, Any]], motions: list[dict[str, Any]] | None = None) -> dict:
    return {
        "type": "decision",
        "decision": {
            "decision_id": decision_id,
            "session_id": "s",
            "mode": "topic_supply",
            "should_intervene": True,
            "speech": None,
            "motions": motions if motions is not None else remaining,
            "remaining_motions": remaining,
        },
    }


def one_decision_scenario(tmp_path: Path, decisions: int = 1) -> Path:
    turns: list[dict[str, Any]] = [{"speaker_id": "a", "text": "はじめまして。", "decision": {"trigger": "startup"}}]
    for index in range(decisions - 1):
        turns.append({"speaker_id": "b", "text": f"続き {index}", "decision": {"trigger": "manual", "force": True}})
    path = tmp_path / "scenario.json"
    path.write_text(
        json.dumps(
            {
                "participants": [{"participant_id": "a"}, {"participant_id": "b"}],
                "turns": turns,
            }
        )
    )
    return path


def run_ws(url: str, *args: str, token: str | None = TOKEN, timeout: float = 40) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.pop("AIDA_API_TOKEN", None)
    if token is not None:
        env["AIDA_API_TOKEN"] = token
    return subprocess.run(
        [sys.executable, str(RUNNER), "--ws-url", url, "--session-id", "test-session", *args],
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
        env=env,
        cwd=ROOT,
    )


def sent_lines(output: str) -> list[str]:
    lines = []
    for line in output.splitlines():
        if "] > " in line:
            lines.append(line.split("] > ", 1)[1])
    return lines


def serve_and_run(groups, behavior, *args, scenario: Path | None = None, token: str | None = TOKEN):
    async def main():
        async with MockDecisionServer(groups, behavior) as server:
            extra = ["--scenario", str(scenario)] if scenario else []
            result = await asyncio.to_thread(run_ws, server.url, *extra, *args, token=token)
            return server, result

    return asyncio.run(main())


def test_recorded_stream_runs_reaction_then_remaining_over_ws() -> None:
    groups = load_groups(RECORDED)
    server, result = serve_and_run(groups, MockWsBehavior(expected_token=TOKEN), "--mode", "dry-run")
    assert result.returncode == 0, result.stdout + result.stderr
    assert "mode=ws" in result.stdout
    assert result.stdout.count("<< decision.reaction") == 4
    assert "remaining_motions=" in result.stdout
    assert server.paths[0] == "/v1/ws/test-session"
    assert server.auth_headers[0] == f"Bearer {TOKEN}"
    assert TOKEN not in result.stdout and TOKEN not in result.stderr
    sent_types = [m.get("type") for m in server.received]
    assert sent_types.count("decision") == 4
    assert "utterance" in sent_types and "event" in sent_types
    lines = sent_lines(result.stdout)
    assert lines[-1].startswith("STOP")
    assert "summary:" in result.stdout


def test_reaction_executes_before_remaining_in_order(tmp_path: Path) -> None:
    groups = [[reaction("d1", [motion("nod", 200)]), final("d1", [motion("joy", 200), motion("deny", 200)])]]
    _, result = serve_and_run(groups, MockWsBehavior(), "--mode", "dry-run", scenario=one_decision_scenario(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    actions = [line for line in sent_lines(result.stdout) if line.startswith(("ACTION", "STOP"))]
    assert actions == ["ACTION nod 0.500 200", "ACTION joy 0.500 200", "ACTION deny 0.500 200", "STOP", "STOP (end of scenario)"]


def test_decision_id_mismatch_uses_full_motions(tmp_path: Path) -> None:
    groups = [[reaction("d1", [motion("nod", 200)]), final("other", [motion("joy", 200)], motions=[motion("deny", 300)])]]
    _, result = serve_and_run(groups, MockWsBehavior(), "--mode", "dry-run", scenario=one_decision_scenario(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "decision_id mismatch" in result.stdout
    actions = [line for line in sent_lines(result.stdout) if line.startswith("ACTION")]
    assert actions[-1] == "ACTION deny 0.500 300"
    assert "ACTION joy" not in " ".join(actions)


def test_new_decision_preempts_running_motion(tmp_path: Path) -> None:
    groups = [
        [reaction("d1", [motion("nod", 300)]), final("d1", [motion("nod", 1500)])],
        [reaction("d2", [motion("joy", 200)]), final("d2", [motion("joy", 200)])],
    ]
    behavior = MockWsBehavior(push_after_reaction={1: groups[1]})
    _, result = serve_and_run(groups, behavior, "--mode", "dry-run", scenario=one_decision_scenario(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr
    assert "preempts" in result.stdout
    assert "> STOP (preempted by new decision)" in result.stdout
    lines = sent_lines(result.stdout)
    preempt_index = next(i for i, line in enumerate(lines) if line.startswith("STOP (preempted"))
    assert any(line.startswith("ACTION joy") for line in lines[preempt_index:])
    assert "preempts=1" in result.stdout


def test_disconnect_sends_stop_and_reconnects_with_backoff(tmp_path: Path) -> None:
    groups = [[reaction("d1", [motion("nod", 200)]), final("d1", [motion("joy", 200)])]]
    behavior = MockWsBehavior(drop_on_decision={1})
    server, result = serve_and_run(
        groups,
        behavior,
        "--mode",
        "dry-run",
        "--ws-backoff-initial",
        "0.1",
        scenario=one_decision_scenario(tmp_path),
    )
    assert "safety stop: websocket disconnected" in result.stdout
    assert server.connections >= 2
    assert "connected to" in result.stdout
    # The interrupted decision is retried once on the new connection and completes.
    assert result.returncode == 0, result.stdout + result.stderr
    assert "ACTION joy" in result.stdout


def test_final_decision_timeout_sends_stop(tmp_path: Path) -> None:
    groups = [[reaction("d1", [motion("nod", 200)]), final("d1", [motion("joy", 200)])]]
    behavior = MockWsBehavior(final_delay_s={1: 2.0})
    _, result = serve_and_run(
        groups,
        behavior,
        "--mode",
        "dry-run",
        "--decision-timeout",
        "0.4",
        scenario=one_decision_scenario(tmp_path),
    )
    assert "safety stop: decision timeout" in result.stdout
    assert "timeouts=1" in result.stdout
    assert result.returncode == 2, result.stdout


def test_malformed_decision_sends_stop(tmp_path: Path) -> None:
    groups = [[reaction("d1", [motion("nod", 200)]), final("d1", [motion("joy", 200)])]]
    behavior = MockWsBehavior(malformed_on_decision={1})
    _, result = serve_and_run(groups, behavior, "--mode", "dry-run", scenario=one_decision_scenario(tmp_path))
    assert "safety stop: malformed decision" in result.stdout
    assert result.returncode == 2


def test_invalid_motion_shape_is_malformed(tmp_path: Path) -> None:
    groups = [[reaction("d1", [motion("nod", 200)]), {"type": "decision", "decision": {"decision_id": "d1"}}]]
    groups[0][1]["decision"]["remaining_motions"] = "bad"
    _, result = serve_and_run(groups, MockWsBehavior(), "--mode", "dry-run", scenario=one_decision_scenario(tmp_path))
    assert "safety stop: malformed decision" in result.stdout
    assert result.returncode == 2


def test_server_error_reply_sends_stop(tmp_path: Path) -> None:
    groups = [[reaction("d1", [motion("nod", 200)]), final("d1", [motion("joy", 200)])]]
    _, result = serve_and_run(
        groups, MockWsBehavior(error_on_decision={1}), "--mode", "dry-run", scenario=one_decision_scenario(tmp_path)
    )
    assert "safety stop: server error reply" in result.stdout
    assert result.returncode == 2


@pytest.mark.parametrize("auto_reset", [False, True])
def test_bound_latch_reset_only_when_opted_in(auto_reset: bool) -> None:
    groups = load_groups(RECORDED)
    args = ["--mode", "mock", "--mock-latch-after", "3"]
    if auto_reset:
        args.append("--auto-reset-bound")
    _, result = serve_and_run(groups, MockWsBehavior(), *args)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "bound latch detected" in result.stdout
    if auto_reset:
        assert "> RESET" in result.stdout
    else:
        assert "> RESET" not in result.stdout
        assert "not sent; use --auto-reset-bound" in result.stdout


def test_missing_token_is_input_error() -> None:
    result = run_ws("ws://127.0.0.1:9", "--mode", "dry-run", token=None)
    assert result.returncode == 2
    assert "AIDA_API_TOKEN" in result.stderr


def test_bad_token_is_rejected_without_retry(tmp_path: Path) -> None:
    groups = [[reaction("d1", [motion("nod", 200)]), final("d1", [motion("joy", 200)])]]
    server, result = serve_and_run(
        groups, MockWsBehavior(expected_token=TOKEN), "--mode", "dry-run", token="wrong", scenario=one_decision_scenario(tmp_path)
    )
    assert result.returncode == 3
    assert "wrong" not in result.stdout + result.stderr
    assert server.connections == 1
    assert "safety stop: websocket client error" in result.stdout


def test_ws_url_conflicts_with_replay() -> None:
    result = run_ws("ws://127.0.0.1:9", "--decisions-json", str(RECORDED))
    assert result.returncode == 2


def test_existing_modes_unchanged() -> None:
    dry = subprocess.run([sys.executable, str(RUNNER), "--mode", "dry-run"], capture_output=True, text=True, cwd=ROOT)
    assert dry.returncode == 0
    assert "summary: turns=8 decisions=4 commands=20 status_queries=4 errors=0 bound_latches=0 resets=0" in dry.stdout
    mock = subprocess.run(
        [sys.executable, str(RUNNER), "--mode", "mock", "--auto-reset-bound"], capture_output=True, text=True, cwd=ROOT
    )
    assert mock.returncode == 0
    assert "recovery confirmed" in mock.stdout
    assert runner.build_parser().parse_args([]).ws_url is None
