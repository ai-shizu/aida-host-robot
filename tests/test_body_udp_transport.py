"""Offline loopback tests for the Sprint 14 UDP body control transport."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.aida_mock_udp_body import MockUdpBody  # noqa: E402
from scripts.body_serial_bridge import SerialLineBuffer, drain_serial  # noqa: E402
from scripts.body_udp_transport import UdpBodyTransport, format_request, parse_request_datagram  # noqa: E402

TOKEN = "udp-test-token-17c4"
BRIDGE = ROOT / "scripts" / "body_serial_bridge.py"
RUNNER = ROOT / "scripts" / "aida_demo_runner.py"
TRANSPORT_CLI = ROOT / "scripts" / "body_udp_transport.py"


def drain_until(transport: UdpBodyTransport, predicate, timeout_s: float = 1.5) -> list[str]:
    buffer = SerialLineBuffer()
    received: list[str] = []
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        drain_serial(transport, buffer, lambda _line: None, received)
        if predicate(received):
            return received
        time.sleep(0.005)
    raise AssertionError(f"timed out waiting for UDP replies; received={received!r}")


def test_format_and_parse_boundaries() -> None:
    encoded = format_request("STATUS", 42, TOKEN)
    assert encoded == f"#42 @{TOKEN} STATUS".encode("ascii")
    parsed = parse_request_datagram(encoded, expected_token=TOKEN)
    assert parsed.status == "accepted"
    assert parsed.sequence == 42
    assert parsed.command == "STATUS"
    assert parse_request_datagram(encoded, expected_token="wrong").status == "unauthorized"
    assert parse_request_datagram(b"STATUS\n", expected_token="").status == "malformed"
    assert parse_request_datagram(b"x" * 193, expected_token="").status == "oversize"
    with pytest.raises(ValueError):
        format_request("STATUS\nESTOP", 1)


def test_udp_write_read_round_trips_for_motion_servo_stop_estop_and_status() -> None:
    with MockUdpBody(token=TOKEN, deadman_s=1.0, link_timeout_s=1.5) as body:
        with UdpBodyTransport("127.0.0.1", body.port, token=TOKEN, keepalive_interval_s=0.08) as transport:
            transport.write(b"SERVO -35.0\n")
            drain_until(transport, lambda lines: "ok servo" in lines)
            transport.write(b"VEL 0.2 0\n")
            drain_until(transport, lambda lines: "ok vel" in lines)
            assert body.velocity_active is True
            transport.write(b"STOP\n")
            drain_until(transport, lambda lines: "ok stop" in lines)
            assert body.velocity_active is False
            transport.write(b"ESTOP\n")
            drain_until(transport, lambda lines: "ok estop" in lines)
            assert body.emergency_stop is True
            reply = transport.request("STATUS", timeout_s=0.3, retries=1)
            status_line = reply.lines[0]
            assert "state=estop" in status_line
            assert "tof_en=0" in status_line
            assert "servo_ready=1" in status_line
            assert "bound=0" in status_line
            assert TOKEN not in status_line


def test_token_reject_is_not_executed_and_not_echoed() -> None:
    with MockUdpBody(token=TOKEN) as body:
        with UdpBodyTransport("127.0.0.1", body.port, token="wrong-token", keepalive_interval_s=None) as transport:
            transport.write(b"VEL 0.3 0\n")
            lines = drain_until(transport, lambda received: "error unauthorized" in received)
            assert body.velocity_active is False
            assert body.valid_commands == 0
            assert body.unauthorized == 1
            assert TOKEN not in "\n".join(lines)
            assert "wrong-token" not in "\n".join(lines)


def test_link_state_is_lost_when_no_reply_arrives() -> None:
    with MockUdpBody() as body:
        port = body.port
    with UdpBodyTransport("127.0.0.1", port, keepalive_interval_s=None, link_timeout_s=0.04) as transport:
        assert transport.link_state == "starting"
        deadline = time.monotonic() + 0.5
        while transport.link_state != "lost" and time.monotonic() < deadline:
            time.sleep(0.005)
        assert transport.link_state == "lost"


def test_vel_deadman_timeout_stops_motion() -> None:
    with MockUdpBody(token=TOKEN, deadman_s=0.12, link_timeout_s=2.0) as body:
        with UdpBodyTransport("127.0.0.1", body.port, token=TOKEN, keepalive_interval_s=None) as transport:
            transport.write(b"VEL 0.2 0\n")
            drain_until(transport, lambda lines: "ok vel" in lines)
            assert body.velocity_active is True
            deadline = time.monotonic() + 1.0
            while body.velocity_active and time.monotonic() < deadline:
                time.sleep(0.01)
            assert body.velocity_active is False
            assert body.deadman_stops == 1
            assert body.link_loss_stops == 0


def test_pc_silence_trips_body_link_watchdog_and_valid_datagram_recovers() -> None:
    with MockUdpBody(token=TOKEN, deadman_s=2.0, link_timeout_s=0.16) as body:
        with UdpBodyTransport("127.0.0.1", body.port, token=TOKEN, keepalive_interval_s=None) as transport:
            transport.write(b"VEL 0.2 0\n")
            drain_until(transport, lambda lines: "ok vel" in lines)
            assert body.velocity_active is True
            deadline = time.monotonic() + 1.0
            while body.link_loss_stops == 0 and time.monotonic() < deadline:
                time.sleep(0.01)
            assert body.link_loss_stops == 1
            assert body.velocity_active is False

            transport.write(b"STOP\n")
            drain_until(transport, lambda lines: "ok stop" in lines)
            reply = transport.request("STATUS", timeout_s=0.3, retries=1)
            assert "state=ready" in reply.lines[0]
            assert body.valid_commands >= 3


def test_request_retries_idempotent_status_after_packet_loss() -> None:
    with MockUdpBody(token=TOKEN, packet_loss_rate=1.0) as body:
        with UdpBodyTransport("127.0.0.1", body.port, token=TOKEN, keepalive_interval_s=None) as transport:
            timer = threading.Timer(0.04, lambda: body.set_packet_loss_rate(0.0))
            timer.start()
            try:
                reply = transport.request("STATUS", timeout_s=0.025, retries=5, idempotent=True)
            finally:
                timer.cancel()
            assert "state=ready" in reply.lines[0]
            assert body.dropped_packets >= 1


def test_raw_malformed_and_wrong_token_datagrams() -> None:
    with MockUdpBody(token=TOKEN) as body:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.settimeout(0.5)
            sock.sendto(b"STATUS\n", ("127.0.0.1", body.port))
            reply, _ = sock.recvfrom(1024)
            assert reply == b"error malformed datagram\n"
            sock.sendto(b"#5 @wrong STATUS", ("127.0.0.1", body.port))
            reply, _ = sock.recvfrom(1024)
            assert reply == b"#5 error unauthorized\n"
            assert TOKEN.encode() not in reply
        assert body.malformed == 1
        assert body.unauthorized == 1


def test_transport_cli_status_does_not_print_token() -> None:
    with MockUdpBody(token=TOKEN) as body:
        env = dict(os.environ)
        env["AIDA_BODY_CONTROL_TOKEN"] = TOKEN
        completed = subprocess.run(
            [
                sys.executable,
                str(TRANSPORT_CLI),
                "--body-host",
                "127.0.0.1",
                "--body-port",
                str(body.port),
                "--no-keepalive",
                "STATUS",
            ],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "state=ready" in completed.stdout
    assert TOKEN not in completed.stdout + completed.stderr


def test_serial_bridge_udp_cli_sends_plan_and_stop(tmp_path: Path) -> None:
    input_path = tmp_path / "motion.json"
    input_path.write_text(json.dumps({"action": "nod", "duration_ms": 1}))
    with MockUdpBody() as body:
        completed = subprocess.run(
            [
                sys.executable,
                str(BRIDGE),
                "--input",
                str(input_path),
                "--transport",
                "udp",
                "--body-host",
                "127.0.0.1",
                "--body-port",
                str(body.port),
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "> ACTION nod 0.500 1" in completed.stdout
    assert "> STOP" in completed.stdout
    assert body.motion_active is False
    motion_commands = [command for command in body.command_history if command != "STATUS"]
    assert motion_commands == ["ACTION nod 0.500 1", "STOP"]
    assert body.valid_commands >= 2


def test_demo_runner_live_udp_mode(tmp_path: Path) -> None:
    scenario_path = tmp_path / "scenario.json"
    scenario_path.write_text(
        json.dumps(
            {
                "participants": [
                    {"participant_id": "a", "display_name": "アオイ"},
                    {"participant_id": "b", "display_name": "ハル"},
                ],
                "turns": [{"speaker_id": "a", "text": "こんにちは。", "decision": {"trigger": "manual"}}],
            },
            ensure_ascii=False,
        )
    )
    decisions_path = tmp_path / "decisions.json"
    decisions_path.write_text(json.dumps([{"mode": "acknowledge", "motions": [{"action": "nod", "duration_ms": 1}]}]))
    with MockUdpBody() as body:
        completed = subprocess.run(
            [
                sys.executable,
                str(RUNNER),
                "--mode",
                "live",
                "--transport",
                "udp",
                "--body-host",
                "127.0.0.1",
                "--body-port",
                str(body.port),
                "--scenario",
                str(scenario_path),
                "--decisions-json",
                str(decisions_path),
                "--reply-listen-ms",
                "20",
            ],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "udp body 127.0.0.1" in completed.stdout
    assert "> ACTION nod 0.500 1" in completed.stdout
    assert "status state=" in completed.stdout
    assert body.valid_commands >= 2


def test_live_serial_mode_still_requires_port() -> None:
    completed = subprocess.run(
        [sys.executable, str(RUNNER), "--mode", "live", "--scenario", "scripts/demo/first_meeting_scenario.json"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert completed.returncode == 2
    assert "--port is required" in completed.stderr


def run_preflight_udp(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    child_env = dict(os.environ)
    child_env.pop("AIDA_BODY_CONTROL_TOKEN", None)
    if env:
        child_env.update(env)
    return subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts" / "aida_preflight.py"),
            "--mode",
            "live",
            "--skip-repo-checks",
            "--transport",
            "udp",
            *args,
        ],
        cwd=ROOT,
        env=child_env,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )


def test_preflight_live_udp_passes_with_production_status() -> None:
    with MockUdpBody(token=TOKEN) as body:
        completed = run_preflight_udp(
            "--body-host",
            "127.0.0.1",
            "--body-port",
            str(body.port),
            env={"AIDA_BODY_CONTROL_TOKEN": TOKEN},
        )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    assert "[PASS] body_udp_status" in completed.stdout
    assert "tof_en=0 servo_ready=1 bound=0" in completed.stdout
    assert TOKEN not in completed.stdout + completed.stderr


def test_preflight_live_udp_fails_on_timeout() -> None:
    with MockUdpBody() as body:
        port = body.port
    completed = run_preflight_udp("--body-host", "127.0.0.1", "--body-port", str(port), "--timeout", "0.1")
    assert completed.returncode == 1
    assert "[FAIL] body_udp_status" in completed.stdout
    assert "TimeoutError" in completed.stdout


def test_preflight_live_udp_fails_on_token_reject_without_leaking_secret() -> None:
    wrong_token = "wrong-preflight-token-91"
    with MockUdpBody(token=TOKEN) as body:
        completed = run_preflight_udp(
            "--body-host",
            "127.0.0.1",
            "--body-port",
            str(body.port),
            env={"AIDA_BODY_CONTROL_TOKEN": wrong_token},
        )
    assert completed.returncode == 1
    assert "[FAIL] body_udp_status" in completed.stdout
    assert "error unauthorized" in completed.stdout
    assert TOKEN not in completed.stdout + completed.stderr
    assert wrong_token not in completed.stdout + completed.stderr


CPP_EMULATOR = ROOT / "firmware" / "body" / "build" / "wifi_control_body_emu"


@pytest.fixture(scope="module")
def cpp_emulator() -> Path:
    if CPP_EMULATOR.is_file():
        return CPP_EMULATOR
    import shutil

    if shutil.which("make") is None:
        pytest.skip("wifi_control_body_emu not built and make is unavailable")
    build = subprocess.run(
        ["make", "-C", str(ROOT / "firmware" / "body"), "wifi-control-tool"],
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    if build.returncode != 0 or not CPP_EMULATOR.is_file():
        pytest.skip(f"could not build wifi_control_body_emu: {build.stderr[-400:]}")
    return CPP_EMULATOR


def test_cpp_emulator_interop_round_trip_and_deadman(cpp_emulator: Path) -> None:
    process = subprocess.Popen(
        [
            str(cpp_emulator),
            "--port",
            "0",
            "--duration-ms",
            "1800",
            "--deadman-ms",
            "120",
            "--token",
            TOKEN,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert process.stdout is not None
        listening = json.loads(process.stdout.readline())
        port = int(listening["port"])
        with UdpBodyTransport("127.0.0.1", port, token=TOKEN, keepalive_interval_s=None) as transport:
            status = transport.request("STATUS", timeout_s=0.2, retries=1)
            assert "state=ready" in status.lines[0]
            servo = transport.request("SERVO -35.0", timeout_s=0.2, retries=1)
            assert servo.lines == ("ok servo",)
            velocity = transport.request("VEL 0.2 0", timeout_s=0.2, retries=1)
            assert velocity.lines == ("ok vel",)
            manual = transport.request("STATUS", timeout_s=0.2, retries=1)
            assert "state=manual" in manual.lines[0]
            time.sleep(0.16)
            stopped = transport.request("STATUS", timeout_s=0.2, retries=1)
            assert "state=ready" in stopped.lines[0]
    finally:
        if process.poll() is None:
            process.terminate()
        _, stderr = process.communicate(timeout=5)
    assert process.returncode in {0, -15}
    if process.returncode == 0:
        metrics = json.loads(stderr.strip().splitlines()[-1])
        assert metrics["valid"] >= 4
        assert metrics["deadman_stops"] == 1
        assert metrics["unauthorized"] == 0
