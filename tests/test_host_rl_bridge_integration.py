"""Host decision/operator layer <-> ESP32 RL policy bridge integration tests.

The body side is the C++ emulator firmware/body/tools/rl_command_body_emu.cpp,
which links the real rl_policy_bridge (mode machine, 2 s command watchdog,
safe-stop latch) and, over UDP, the real wifi_control_bridge framing. Its RL
command handling mirrors firmware/body/esp32/main.cpp.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts import aida_rl_bringup_check as bringup  # noqa: E402
from scripts.body_rl_commands import (  # noqa: E402
    BodyCommandLink,
    RlCommandError,
    RlKeepalive,
    decision_to_rl_commands,
    format_rl_head,
    parse_rl_status,
    read_rl_status,
    rl_goal,
    rl_speed,
    rl_start_sequence,
    rl_stop_sequence,
    send_checked,
)
from src.aida_server.models import InterventionMode  # noqa: E402
from src.aida_server.motion import MotionPlanner  # noqa: E402


@pytest.fixture(scope="module")
def emulator() -> Path:
    return bringup.build_emulator()


class StdioBody:
    def __init__(self, binary: Path, *flags: str) -> None:
        self.proc = subprocess.Popen([str(binary), "--stdio", *flags], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.adapter = bringup.StdioSerialAdapter(self.proc)
        self.link = BodyCommandLink(self.adapter, udp=False)

    def close(self) -> None:
        self.adapter.close()


@pytest.fixture
def serial_body(emulator: Path):
    body = StdioBody(emulator)
    yield body.link
    body.close()


@pytest.fixture
def udp_body(emulator: Path):
    from scripts.body_udp_transport import UdpBodyTransport

    proc = subprocess.Popen([str(emulator), "--port", "0", "--duration-ms", "30000"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        assert proc.stdout is not None
        info = json.loads(proc.stdout.readline().decode())
        with UdpBodyTransport("127.0.0.1", int(info["port"]), token="", keepalive_interval_s=0.3) as udp:
            yield BodyCommandLink(udp, udp=True)
    finally:
        proc.terminate()
        proc.wait(timeout=3)


def _motions(mode: InterventionMode) -> list[dict[str, object]]:
    return [command.model_dump(mode="json") for command in MotionPlanner().plan(mode)]


# --- host-side formatting -------------------------------------------------


def test_command_formatting_and_speed_validation() -> None:
    assert rl_start_sequence((0.25, 0.0, 0.0), 0.15) == ["RL speed 0.15", "RL goal 0.25 0 0", "RL on", "RL status"]
    assert rl_goal(-0.25, 0.1, 1.5708) == "RL goal -0.25 0.1 1.5708"
    assert rl_stop_sequence() == ["RL off", "STOP"]
    assert rl_stop_sequence(emergency=True) == ["RL off", "ESTOP"]
    for bad in (0.0, 0.149, 0.201, 0.3, float("nan"), float("inf"), "0.15", True):
        with pytest.raises(RlCommandError):
            rl_speed(bad)
    with pytest.raises(RlCommandError):
        rl_goal(float("nan"), 0, 0)
    assert rl_speed(0.15) == "RL speed 0.15"
    assert rl_speed(0.2) == "RL speed 0.2"
    assert format_rl_head(0.5) == "RL head 0.5"
    assert format_rl_head(0.0) == "RL head 0"
    assert format_rl_head(-1.5708) == "RL head -1.5708"
    for bad in (float("nan"), float("inf"), "0.5", True):
        with pytest.raises(RlCommandError):
            format_rl_head(bad)


def test_status_parser() -> None:
    status = parse_rl_status("#12 rl mode=rl active=0 safe_stop=1 reason=command_timeout refusal=none missing=0x3 goal=1 speed=0.150")
    assert status is not None
    assert status.safe_stop and status.reason == "command_timeout" and status.missing_inputs == 3
    assert parse_rl_status("ok stop") is None


def test_decision_layer_defaults_to_manual_bridge() -> None:
    motions = _motions(InterventionMode.COMMON_GROUND)
    assert any(m["action"] == "approach" for m in motions)
    assert decision_to_rl_commands(motions) is None


def test_decision_layer_opt_in_mapping() -> None:
    approach = decision_to_rl_commands(_motions(InterventionMode.COMMON_GROUND), enable_rl=True, speed_m_s=0.15)
    assert approach == ["RL speed 0.15", "RL goal 0.25 0 0", "RL on", "RL status"]
    retreat = decision_to_rl_commands(_motions(InterventionMode.RETREAT), enable_rl=True, speed_m_s=0.15)
    assert retreat == ["RL speed 0.15", "RL goal -0.25 0 0", "RL on", "RL status"]
    stopped = decision_to_rl_commands([{"action": "approach"}, {"action": "hold"}], enable_rl=True)
    assert stopped[-2:] == ["RL off", "STOP"]
    estop = decision_to_rl_commands([{"action": "estop"}], enable_rl=True)
    assert estop == ["RL off", "ESTOP"]
    assert decision_to_rl_commands([{"action": "nod"}], enable_rl=True) == []


# --- serial loopback against the C++ body ----------------------------------


def test_serial_boot_is_manual_and_rl_on_needs_goal(serial_body: BodyCommandLink) -> None:
    boot = read_rl_status(serial_body)
    assert boot.manual and not boot.active and not boot.goal_valid
    reply = serial_body.request("RL on")
    assert reply == ["error rl unavailable reason=goal_not_set missing=0x0"]
    assert read_rl_status(serial_body).manual


def test_serial_decision_approach_enables_rl_and_hold_returns_manual(serial_body: BodyCommandLink) -> None:
    lines = decision_to_rl_commands(_motions(InterventionMode.COMMON_GROUND), enable_rl=True, speed_m_s=0.15)
    assert lines is not None
    for line in lines[:-1]:
        send_checked(serial_body, line)
    status = read_rl_status(serial_body)
    assert status.mode == "rl" and status.active and status.goal_valid
    assert status.speed_m_s == pytest.approx(0.15)
    for line in decision_to_rl_commands([{"action": "hold"}], enable_rl=True) or []:
        send_checked(serial_body, line)
    assert read_rl_status(serial_body).manual


@pytest.mark.parametrize("stop_command", ["RL off", "STOP", "VEL 0.1 0", "ACTION nod"])
def test_serial_manual_commands_leave_rl(serial_body: BodyCommandLink, stop_command: str) -> None:
    for line in rl_start_sequence((0.25, 0.0, 0.0), 0.15)[:-1]:
        send_checked(serial_body, line)
    assert read_rl_status(serial_body).active
    send_checked(serial_body, stop_command)
    status = read_rl_status(serial_body)
    assert status.manual and not status.active


def test_serial_estop_blocks_rl_until_reset(serial_body: BodyCommandLink) -> None:
    for line in rl_start_sequence((0.25, 0.0, 0.0), 0.15)[:-1]:
        send_checked(serial_body, line)
    send_checked(serial_body, "ESTOP")
    status = read_rl_status(serial_body)
    assert status.manual and status.reason == "emergency_stop"
    assert serial_body.request("RL on") == ["error emergency stop active; reset required"]
    send_checked(serial_body, "RESET")
    send_checked(serial_body, "RL on")
    assert read_rl_status(serial_body).active
    send_checked(serial_body, "RL off")


def test_serial_out_of_range_speed_while_active_safe_stops(serial_body: BodyCommandLink) -> None:
    for line in rl_start_sequence((0.25, 0.0, 0.0), 0.15)[:-1]:
        send_checked(serial_body, line)
    # Bypass the host validation to confirm the firmware itself rejects it.
    assert serial_body.request("RL speed 0.30") == ["error rl speed outside 0.15..0.20"]
    status = read_rl_status(serial_body)
    assert status.safe_stop and not status.active and status.reason == "invalid_cruise_speed"
    send_checked(serial_body, "RL off")
    assert read_rl_status(serial_body).manual


def test_serial_command_timeout_latches_safe_stop(serial_body: BodyCommandLink) -> None:
    for line in rl_start_sequence((0.25, 0.0, 0.0), 0.15)[:-1]:
        send_checked(serial_body, line)
    time.sleep(2.3)
    status = read_rl_status(serial_body)
    assert status.safe_stop and not status.active and status.reason == "command_timeout"
    # The latch stays until an explicit RL on.
    time.sleep(0.05)
    assert read_rl_status(serial_body).safe_stop


def test_serial_keepalive_holds_rl_past_watchdog(serial_body: BodyCommandLink) -> None:
    for line in rl_start_sequence((0.25, 0.0, 0.0), 0.15)[:-1]:
        send_checked(serial_body, line)
    with RlKeepalive(serial_body, 0.15) as keepalive:
        time.sleep(2.8)
    assert keepalive.failure is None and keepalive.refreshes >= 3
    assert read_rl_status(serial_body).active
    send_checked(serial_body, "RL off")


def test_serial_missing_imu_refuses_rl(emulator: Path) -> None:
    body = StdioBody(emulator, "--missing-imu")
    try:
        send_checked(body.link, "RL goal 0.25 0 0")
        assert body.link.request("RL on") == ["error rl unavailable reason=missing_inputs missing=0x1"]
        assert read_rl_status(body.link).manual
    finally:
        body.close()


def test_serial_cross4_refuses_rl(emulator: Path) -> None:
    body = StdioBody(emulator, "--cross4")
    try:
        send_checked(body.link, "RL goal 0.25 0 0")
        assert body.link.request("RL on") == ["error rl unavailable reason=cross4_layout missing=0x0"]
    finally:
        body.close()


# --- Wi-Fi UDP loopback -----------------------------------------------------


def test_udp_decision_to_rl_round_trip_and_stop(udp_body: BodyCommandLink) -> None:
    assert read_rl_status(udp_body).manual
    lines = decision_to_rl_commands(_motions(InterventionMode.COMMON_GROUND), enable_rl=True, speed_m_s=0.15)
    for line in (lines or [])[:-1]:
        send_checked(udp_body, line)
    status = read_rl_status(udp_body)
    assert status.active and status.speed_m_s == pytest.approx(0.15)
    for line in rl_stop_sequence():
        send_checked(udp_body, line)
    assert read_rl_status(udp_body).manual


def test_udp_keepalive_and_estop(udp_body: BodyCommandLink) -> None:
    for line in rl_start_sequence((0.25, 0.0, 0.0), 0.15)[:-1]:
        send_checked(udp_body, line)
    with RlKeepalive(udp_body, 0.15) as keepalive:
        time.sleep(2.6)
    assert keepalive.failure is None
    assert read_rl_status(udp_body).active
    send_checked(udp_body, "ESTOP")
    assert udp_body.request("RL on") == ["error emergency stop active; reset required"]
    send_checked(udp_body, "RESET")
    assert read_rl_status(udp_body).manual


def test_udp_bench_commands_stay_disabled(udp_body: BodyCommandLink) -> None:
    assert udp_body.request("WHEELBENCH 0 1 100") == ["error bench commands disabled on wifi"]


def test_udp_out_of_range_speed_rejected(udp_body: BodyCommandLink) -> None:
    assert udp_body.request("RL speed 0.05") == ["error rl speed outside 0.15..0.20"]
    assert read_rl_status(udp_body).manual


# --- RL head <yaw_rad> ---------------------------------------------------------


def test_serial_rl_head_command_and_errors(serial_body: BodyCommandLink) -> None:
    assert serial_body.request("RL head") == ["error usage: RL head <yaw_rad>"]
    assert serial_body.request("RL") == ["error usage: RL <on|off|goal|speed|head|status>"]
    for line in rl_start_sequence((0.25, 0.0, 0.0), 0.15)[:-1]:
        send_checked(serial_body, line)
    assert read_rl_status(serial_body).active
    assert send_checked(serial_body, format_rl_head(0.5)) == ["ok rl head"]
    status = serial_body.request("STATUS")[0]
    assert "head_yaw_cmd=0.500" in status and "servo_deg=" in status
    assert send_checked(serial_body, format_rl_head(0.0)) == ["ok rl head"]
    assert "head_yaw_cmd=0.000" in serial_body.request("STATUS")[0]
    # RL head wraps the stored command and does not leave RL.
    assert send_checked(serial_body, "RL head 7.0") == ["ok rl head"]
    assert "head_yaw_cmd=0.717" in serial_body.request("STATUS")[0]  # wrap(7.0) = 7 - 2*pi
    assert read_rl_status(serial_body).active
    assert serial_body.request("RL head nan") == ["error rl head invalid"]
    stopped = read_rl_status(serial_body)
    assert stopped.safe_stop and not stopped.active
    send_checked(serial_body, "RL off")
    send_checked(serial_body, "STOP")


def test_udp_rl_head_refreshes_command_watchdog(udp_body: BodyCommandLink) -> None:
    for line in rl_start_sequence((0.25, 0.0, 0.0), 0.15)[:-1]:
        send_checked(udp_body, line)
    for yaw in (0.5, 0.0, 0.5, 0.0):
        time.sleep(0.8)
        assert send_checked(udp_body, format_rl_head(yaw)) == ["ok rl head"]
    assert read_rl_status(udp_body).active
    send_checked(udp_body, "RL off")
    send_checked(udp_body, "STOP")


# --- CLI ---------------------------------------------------------------------


def test_cli_dry_run(capsys: pytest.CaptureFixture[str]) -> None:
    assert bringup.main(["--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "RL goal 0.25 0 0" in out and "RL off" in out
    assert "RL head 0.5" in out and "RL head 0" in out


def test_cli_rejects_bad_speed() -> None:
    assert bringup.main(["--dry-run", "--speed", "0.3"]) == 2


def test_cli_loopback_self_test(capsys: pytest.CaptureFixture[str]) -> None:
    assert bringup.main(["--loopback"]) == 0
    assert "PASS loopback self-test" in capsys.readouterr().out
