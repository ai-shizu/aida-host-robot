"""Opt-in --rl-mode coverage: mock UDP body RL protocol, demo runner, and E2E harness."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.aida_mock_udp_body import MockUdpBody  # noqa: E402
from scripts.body_rl_commands import parse_rl_status  # noqa: E402
from scripts.body_udp_transport import UdpBodyTransport  # noqa: E402

RUNNER = ROOT / "scripts" / "aida_demo_runner.py"
HARNESS = ROOT / "scripts" / "aida_demo_e2e_harness.py"
MOCK_WS = ROOT / "scripts" / "aida_mock_ws_server.py"
SCENARIO = ROOT / "scripts" / "demo" / "first_meeting_scenario.json"
REPLAY = ROOT / "scripts" / "demo" / "recorded_ws_decisions.json"
PY = sys.executable


class UdpClient:
    def __init__(self, body: MockUdpBody) -> None:
        self.transport = UdpBodyTransport("127.0.0.1", body.port, token="")

    def __call__(self, command: str) -> list[str]:
        reply = self.transport.request(command, timeout_s=1.0, retries=0)
        return [line.split(" ", 1)[1] if line.startswith("#") else line for line in reply.lines]

    def close(self) -> None:
        self.transport.close()


@pytest.fixture
def udp_body():
    with MockUdpBody(link_timeout_s=10.0) as body:
        client = UdpClient(body)
        try:
            yield body, client
        finally:
            client.close()


def status(client: UdpClient):
    parsed = parse_rl_status(client("RL status")[0])
    assert parsed is not None
    return parsed


def test_mock_udp_body_boots_in_manual_and_rejects_rl_on_without_goal(udp_body) -> None:
    _body, client = udp_body
    boot = status(client)
    assert boot.manual and not boot.active and not boot.goal_valid
    assert client("RL on") == ["error rl unavailable reason=goal_not_set missing=0x0"]
    assert status(client).manual


def test_mock_udp_body_rl_goal_speed_on_status(udp_body) -> None:
    body, client = udp_body
    assert client("RL speed 0.15") == ["ok rl speed"]
    assert client("RL goal 0.25 0 0") == ["ok rl goal"]
    assert client("RL on") == ["ok rl on"]
    active = status(client)
    assert active.mode == "rl" and active.active and active.goal_valid
    assert active.speed_m_s == pytest.approx(0.15)
    assert "state=rl_policy" in client("STATUS")[0]
    assert body.rl_goal == (0.25, 0.0, 0.0)
    assert client("RL off") == ["ok rl off"]
    assert status(client).manual


@pytest.mark.parametrize(
    ("command", "reply"),
    [
        ("RL speed 0.25", "error rl speed outside 0.15..0.20"),
        ("RL speed 0.10", "error rl speed outside 0.15..0.20"),
        ("RL speed", "error usage: RL speed <m_s>"),
        ("RL goal 1 2", "error usage: RL goal <x_m> <y_m> <yaw_rad>"),
        ("RL goal nan 0 0", "error rl goal invalid"),
        ("RL", "error usage: RL <on|off|goal|speed|head|status>"),
        ("RL dance", "error usage: RL <on|off|goal|speed|head|status>"),
        ("RL head", "error usage: RL head <yaw_rad>"),
        ("RL head nan", "error rl head invalid"),
    ],
)
def test_mock_udp_body_rejects_bad_rl_commands(udp_body, command: str, reply: str) -> None:
    _body, client = udp_body
    assert client(command) == [reply]


def test_mock_udp_body_rl_head_command(udp_body) -> None:
    body, client = udp_body
    assert client("RL head 0.5") == ["ok rl head"]
    assert body.rl_head_yaw_cmd == pytest.approx(0.5)
    assert client("RL head 7.0") == ["ok rl head"]
    assert body.rl_head_yaw_cmd == pytest.approx(7.0 - 2 * 3.141592653589793)
    assert client("RL head 0") == ["ok rl head"]
    assert body.rl_head_yaw_cmd == pytest.approx(0.0)
    assert body.rl_mode == "manual"


@pytest.mark.parametrize("manual", ["STOP", "VEL 0.1 0", "ACTION nod 0.5 100", "SERVO 10", "RESET"])
def test_mock_udp_body_manual_commands_leave_rl(udp_body, manual: str) -> None:
    _body, client = udp_body
    client("RL goal 0.25 0 0")
    assert client("RL on") == ["ok rl on"]
    client(manual)
    assert status(client).manual


def test_mock_udp_body_estop_leaves_rl_and_blocks_rl_on_until_reset(udp_body) -> None:
    _body, client = udp_body
    client("RL goal 0.25 0 0")
    client("RL on")
    assert client("ESTOP") == ["ok estop"]
    estopped = status(client)
    assert estopped.manual and estopped.reason == "emergency_stop"
    assert client("RL on") == ["error emergency stop active; reset required"]
    client("RESET")
    assert client("RL on") == ["ok rl on"]


def test_mock_udp_body_invalid_speed_while_active_safe_stops(udp_body) -> None:
    _body, client = udp_body
    client("RL goal 0.25 0 0")
    client("RL on")
    assert client("RL speed 0.5") == ["error rl speed outside 0.15..0.20"]
    stopped = status(client)
    assert stopped.mode == "rl" and not stopped.active and stopped.safe_stop
    assert stopped.reason == "invalid_cruise_speed"


def test_mock_udp_body_rl_command_watchdog(udp_body) -> None:
    _body, client = udp_body
    client("RL goal 0.25 0 0")
    client("RL on")
    time.sleep(2.2)
    timed_out = status(client)
    assert not timed_out.active and timed_out.reason == "command_timeout"


def run_runner(*args: str, env: dict[str, str] | None = None, timeout: float = 60) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [PY, str(RUNNER), *args], capture_output=True, text=True, timeout=timeout, check=False, env=env
    )


def sent(output: str) -> list[str]:
    return [line.split("] > ", 1)[1].split(" (", 1)[0].strip() for line in output.splitlines() if "] > " in line]


def test_runner_default_is_manual_and_unchanged() -> None:
    plain = run_runner("--mode", "dry-run", "--scenario", str(SCENARIO))
    explicit_off = run_runner("--mode", "dry-run", "--scenario", str(SCENARIO), "--rl-speed", "0.19")
    assert plain.returncode == 0, plain.stderr
    assert "RL " not in plain.stdout and "rl mode enabled" not in plain.stdout
    assert sent(plain.stdout) == sent(explicit_off.stdout)


@pytest.mark.parametrize("mode", ["dry-run", "mock"])
def test_runner_rl_mode_routes_decisions_to_rl_and_shuts_down_safely(mode: str) -> None:
    result = run_runner("--mode", mode, "--scenario", str(SCENARIO), "--rl-mode")
    assert result.returncode == 0, result.stderr
    commands = sent(result.stdout)
    assert "RL on" in commands
    assert "RL goal 0.25 0 0" in commands
    assert "RL goal -0.25 0 0" in commands
    assert not any(c.split()[0] in {"VEL", "ACTION", "SERVO"} for c in commands)
    assert commands[-2:] == ["RL off", "STOP"]
    assert "rl mode=rl active=1" in result.stdout
    assert "failures=0" in result.stdout


def test_runner_rl_speed_is_validated() -> None:
    result = run_runner("--mode", "dry-run", "--rl-mode", "--rl-speed", "0.30")
    assert result.returncode == 2
    assert "--rl-speed" in result.stderr


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def mock_ws():
    port = free_port()
    proc = subprocess.Popen(
        [PY, str(MOCK_WS), "--replay", str(REPLAY), "--port", str(port)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.05)
    try:
        yield port
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def run_ws_runner(ws_port: int, body_port: int, *extra: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "AIDA_API_TOKEN": os.environ.get("AIDA_API_TOKEN") or "offline-test"}
    return run_runner(
        "--ws-url", f"ws://127.0.0.1:{ws_port}", "--session-id", "demo",
        "--mode", "live", "--transport", "udp", "--body-host", "127.0.0.1",
        "--body-port", str(body_port), *extra, env=env,
    )


def test_ws_runner_rl_mode_drives_mock_udp_body(mock_ws: int) -> None:
    with MockUdpBody() as body:
        result = run_ws_runner(mock_ws, body.port, "--rl-mode", "--rl-speed", "0.18")
        history = list(body.command_history)
        final_mode = body.rl_mode
    assert result.returncode == 0, result.stderr + result.stdout
    assert "rl on" in [c.lower() for c in history]
    assert "rl speed 0.18" in [c.lower() for c in history]
    assert not any(c.lower().split()[0] in {"vel", "action", "servo"} for c in history)
    lowered = [c.lower() for c in history]
    assert "rl off" in lowered
    off_at = len(lowered) - 1 - lowered[::-1].index("rl off")
    assert [c for c in lowered[off_at + 1 :] if c != "status"] == ["stop"]
    assert final_mode == "manual"


def test_ws_runner_default_stays_manual(mock_ws: int) -> None:
    with MockUdpBody() as body:
        result = run_ws_runner(mock_ws, body.port)
        history = list(body.command_history)
    assert result.returncode == 0, result.stderr + result.stdout
    assert not any(c.lower().startswith("rl") for c in history)
    assert any(c.lower().split()[0] in {"vel", "action", "servo"} for c in history)


def test_ws_runner_rl_mode_falls_back_to_manual_when_body_rejects_rl(mock_ws: int) -> None:
    # A body without RL support answers "error unknown command": runner must leave RL safely.
    with MockUdpBody() as body:
        original = body._handle_command

        def no_rl(command: str) -> list[str]:
            if command.lower().split()[:1] == ["rl"]:
                return ["error unknown command"]
            return original(command)

        body._handle_command = no_rl  # type: ignore[method-assign]
        result = run_ws_runner(mock_ws, body.port, "--rl-mode")
        history = [c.lower() for c in body.command_history]
    assert result.returncode == 0, result.stderr + result.stdout
    assert "rl on" not in history
    assert history[-2:] == ["rl off", "stop"] or history[-1] == "stop"
    assert "returned to manual" in result.stdout


def test_e2e_harness_rl_mode_passes() -> None:
    done = subprocess.run(
        [PY, str(HARNESS), "--rl-mode"], capture_output=True, text=True, timeout=240, check=False
    )
    assert done.returncode == 0, done.stdout + done.stderr
    summary = json.loads(done.stdout.strip().splitlines()[-1])
    assert summary["ok"] is True
    assert summary["rl_loop"]["ok"] is True
    assert all(summary["rl_loop"]["checks"].values())


def test_runner_rl_mode_points_head_with_rl_head_not_servo() -> None:
    """--rl-mode must still look at the target participant, via RL head (SERVO would leave RL)."""
    result = run_runner("--mode", "dry-run", "--scenario", str(SCENARIO), "--rl-mode")
    assert result.returncode == 0, result.stderr
    commands = sent(result.stdout)
    heads = [c for c in commands if c.lower().startswith("rl head ")]
    assert heads, commands
    # scenario gaze map: b = +35 deg, a = -35 deg
    assert heads[0] == "RL head 0.6109"
    assert "RL head -0.6109" in heads
    assert not any(c.split()[0] == "SERVO" for c in commands)
    # head command is issued while RL is active, after RL on
    assert commands.index("RL on") < commands.index(heads[0])
    assert commands[-2:] == ["RL off", "STOP"]


def test_rl_session_gaze_uses_servo_only_while_manual() -> None:
    from scripts.aida_demo_runner import DemoClock, DemoLogger, DryRunBodySerial, RlDemoSession

    clock = DemoClock(real_time=False)
    logger = DemoLogger(clock, None)
    body = DryRunBodySerial(clock)
    session = RlDemoSession(
        body,
        logger.log,
        speed_m_s=0.15,
        udp=False,
        keepalive=False,
        gaze_map={"a": -35.0, "b": 35.0},
    )
    try:
        session.apply_motions([{"action": "turn_to", "target_participant_id": "a"}])
        commands = [e["message"][2:] for e in logger.entries if e["kind"] == "serial" and str(e["message"]).startswith("> ")]
        assert commands == ["SERVO -35.0"], commands
        assert body.rl_mode == "manual"

        session.apply_motions([{"action": "approach", "target_participant_id": "b"}])
        commands = [e["message"][2:] for e in logger.entries if e["kind"] == "serial" and str(e["message"]).startswith("> ")]
        assert "RL head 0.6109" in commands
        assert body.rl_mode == "rl"
        assert not any(c.startswith("SERVO") for c in commands[1:])
    finally:
        session.close()
    commands = [e["message"][2:] for e in logger.entries if e["kind"] == "serial" and str(e["message"]).startswith("> ")]
    assert commands[-2:] == ["RL off", "STOP"]
