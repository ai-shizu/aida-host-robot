import json
import os
import pty
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scripts.bringup_preflight import (
    ServoConstants,
    ServoObservation,
    build_analysis_report,
    compute_servo_trim,
    load_logs,
)

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "bringup_preflight.py"
SAMPLE_BODY = ROOT / "scripts" / "bringup" / "sample_body_bringup.log"
SAMPLE_HEAD = ROOT / "scripts" / "bringup" / "sample_head_bringup.log"
SAMPLE_STATUS = ROOT / "scripts" / "bringup" / "sample_body_status.log"
SAMPLE_SERVO = ROOT / "scripts" / "bringup" / "servo_trim_sample.json"

EXACT_BODY_TEST_EXPECTATION = (
    "BRINGUP_RESULT node=body test=motor index=0 wiring=ok measured_sign=- configured_sign=+ "
    "direction=mismatch calibration_key=kEncoderDirectionSign[0] calibration_value=-1 "
    "detail=encoder_delta=-214,duty=+0.20"
)
STATUS_GOOD = (
    "time_ms=1234 state=ready brake=0 tof_en=0 bound=0 "
    "servo_ready=1 servo_deg=0.00,0.00 audio_ready=1"
)


def run_cli(*args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(CLI), *(str(arg) for arg in args)],
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )


def write_log(path: Path, lines: list[str], *, crlf: bool = False) -> Path:
    ending = "\r\n" if crlf else "\n"
    path.write_text(ending.join(lines) + ending, encoding="utf-8")
    return path


def checks_by_id(report) -> dict:
    return {check.check_id: check for check in report.checks}


def test_parse_tolerates_monitor_prefixes_crlf_and_junk(tmp_path: Path) -> None:
    log = write_log(
        tmp_path / "mixed.log",
        [
            "junk line without firmware data",
            f"[12:34:56.789] {EXACT_BODY_TEST_EXPECTATION}",
            "2026-12-24T01:02:03 BRINGUP_CAL node=body test=motor key=kMotorDirectionSign[0] value=+1 evidence=visual_positive_rotation_required",
            "serial-monitor-prefix BRINGUP_SAMPLE test=imu accel_raw_g=0.0,0.0,1.0 gyro_mean_dps=0,0,0 gyro_peak_dps=0,0,0",
            "timestamped BRINGUP_PIN node=body neck_servo gpio=12",
            f"[00:00:01.234] {STATUS_GOOD}",
            "[00:00:01.300] error usage: SERVO <angle_deg>",
            "[00:00:01.301] warning remove the shell and keep wheels clear before MOTOR tests",
        ],
        crlf=True,
    )
    corpus = load_logs([log])
    assert len(corpus.results) == 1
    assert corpus.results[0].direction == "mismatch"
    assert corpus.results[0].calibration_key == "kEncoderDirectionSign[0]"
    assert len(corpus.calibration_hints) == 1
    assert corpus.samples[0].fields["test"] == "imu"
    assert corpus.pins[0].fields["gpio"] == "12"
    assert corpus.statuses[0].status.tof_enabled is False
    assert [message.severity for message in corpus.messages] == ["error", "warning"]


def test_sample_logs_analyze_as_full_synthetic_preflight() -> None:
    result = run_cli("analyze", SAMPLE_BODY, SAMPLE_HEAD, SAMPLE_STATUS)
    assert result.returncode == 0, result.stderr
    assert "[PASS] body.motor.left" in result.stdout
    assert "[PASS] head.camera" in result.stdout
    assert "[PASS] head.espnow" in result.stdout
    assert "[PASS] production.status.tof_disabled" in result.stdout
    assert "[OBSERVE] body.neck_servo" in result.stdout
    assert "[NOT_APPLICABLE] body.tof" in result.stdout
    assert "excluded rather than treated as failures" in result.stdout
    assert "Calibration candidates (not adopted)" in result.stdout
    assert "Overall: no FAIL checks; exit code 0" in result.stdout


def test_sample_logs_pass_strict_mode() -> None:
    result = run_cli("analyze", SAMPLE_BODY, SAMPLE_HEAD, SAMPLE_STATUS, "--strict")
    assert result.returncode == 0, result.stderr


def test_direction_mismatch_is_flagged_with_key_and_suggested_value(tmp_path: Path) -> None:
    log = write_log(tmp_path / "mismatch.log", [EXACT_BODY_TEST_EXPECTATION])
    result = run_cli("analyze", log)
    assert result.returncode == 1
    assert "[FAIL] body.motor.left" in result.stdout
    assert "kEncoderDirectionSign[0] suggested value -1" in result.stdout
    assert "Direction mismatches:" in result.stdout
    assert "kEncoderDirectionSign[0] suggested -1" in result.stdout


def test_tof_and_display_results_are_not_applicable_for_production_config(tmp_path: Path) -> None:
    log = write_log(
        tmp_path / "legacy.log",
        [
            "BRINGUP_RESULT node=body test=tof index=0 wiring=fail measured_sign=0 configured_sign=0 direction=na calibration_key=kTofAddresses[0] calibration_value=0x30 detail=init_failed",
            "BRINGUP_RESULT node=head_display test=display index=-1 wiring=fail measured_sign=0 configured_sign=0 direction=na calibration_key= calibration_value= detail=init_failed",
        ],
    )
    result = run_cli("analyze", log)
    assert result.returncode == 0, result.stderr
    assert "[NOT_APPLICABLE] body.tof" in result.stdout
    assert "[NOT_APPLICABLE] head.display" in result.stdout
    assert "excluded rather than treated as failures" in result.stdout
    assert "Overall: no FAIL checks" in result.stdout


def test_missing_checks_do_not_fail_unless_strict(tmp_path: Path) -> None:
    log = write_log(tmp_path / "empty.log", ["junk only"])
    normal = run_cli("analyze", log)
    strict = run_cli("analyze", log, "--strict")
    assert normal.returncode == 0
    assert strict.returncode == 1
    assert "[MISSING] body.motor.left" in normal.stdout
    assert "strict mode treats MISSING as failing" in strict.stdout


def test_analyze_input_error_is_exit_2(tmp_path: Path) -> None:
    result = run_cli("analyze", tmp_path / "does-not-exist.log")
    assert result.returncode == 2
    assert "error:" in result.stderr


def test_analyze_json_output_is_machine_readable_and_markdown_is_written(tmp_path: Path) -> None:
    log = write_log(
        tmp_path / "one.log",
        [
            "BRINGUP_RESULT node=body test=motor index=0 wiring=ok measured_sign=+ configured_sign=+ direction=match calibration_key=kEncoderDirectionSign[0] calibration_value=+1 detail=encoder_delta=+214,duty=+0.20",
            "BRINGUP_CAL node=body test=motor key=kMotorDirectionSign[0] value=+1 evidence=visual_positive_rotation_required",
        ],
    )
    markdown = tmp_path / "reports" / "preflight.md"
    result = run_cli("analyze", log, "--json", "--markdown", markdown)
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["summary"]["PASS"] == 1
    assert payload["summary"]["MISSING"] == 10
    assert payload["exit_code"] == 0
    motor = next(check for check in payload["checks"] if check["check_id"] == "body.motor.left")
    assert motor["status"] == "PASS"
    assert payload["calibration_candidates"][0]["adopted"] is False
    assert "| Check | Status | Evidence | Notes |" in markdown.read_text(encoding="utf-8")


def test_bad_production_status_values_fail_preflight(tmp_path: Path) -> None:
    log = write_log(
        tmp_path / "bad-status.log",
        ["time_ms=10 state=ready brake=0 tof_en=1 bound=1 servo_ready=0 servo_deg=0.00,0.00"],
    )
    result = run_cli("analyze", log)
    assert result.returncode == 1
    assert "[FAIL] production.status.tof_disabled" in result.stdout
    assert "[FAIL] production.status.servo_ready" in result.stdout
    assert "[FAIL] production.status.bound_clear" in result.stdout


def test_latest_status_line_is_authoritative(tmp_path: Path) -> None:
    log = write_log(
        tmp_path / "status-sequence.log",
        [
            "time_ms=10 state=fault brake=1 tof_en=0 bound=1 servo_ready=1 servo_deg=0.00,0.00",
            "time_ms=20 state=ready brake=0 tof_en=0 bound=0 servo_ready=1 servo_deg=0.00,0.00",
        ],
    )
    corpus = load_logs([log])
    report = build_analysis_report(corpus, strict=False)
    checks = checks_by_id(report)
    assert checks["production.status.bound_clear"].status == "PASS"
    assert report.production_status_count == 2


def test_servo_trim_defaults_match_board_config() -> None:
    text = (ROOT / "firmware" / "body" / "esp32" / "board_config.h").read_text(encoding="utf-8")

    def constant(name: str) -> float:
        match = re.search(rf"{name}\s*=\s*([-+0-9.]+)f?\s*;", text)
        assert match is not None, name
        return float(match.group(1))

    defaults = ServoConstants()
    assert defaults.center_pulse_us == constant("kNeckServoCenterPulseUs")
    assert defaults.zero_offset_pulse_us == constant("kNeckServoZeroOffsetPulseUs")
    assert defaults.pulse_us_per_degree == pytest.approx(constant("kNeckServoPulseUsPerDegree"))
    assert defaults.direction_sign == constant("kNeckServoDirectionSign")
    assert defaults.min_pulse_us == constant("kNeckServoMinPulseUs")
    assert defaults.max_pulse_us == constant("kNeckServoMaxPulseUs")
    assert defaults.min_angle_deg == pytest.approx(constant("kNeckServoMinAngleDeg"))
    assert defaults.max_angle_deg == pytest.approx(constant("kNeckServoMaxAngleDeg"))


def test_analyze_rejects_markdown_path_that_overwrites_an_input(tmp_path: Path) -> None:
    log = tmp_path / "input.log"
    original = "noise\n"
    log.write_text(original, encoding="utf-8")

    result = run_cli("analyze", str(log), "--markdown", str(log))

    assert result.returncode == 2
    assert "must not overwrite an input log" in result.stderr
    assert log.read_text(encoding="utf-8") == original


def test_servo_trim_sample_calculates_center_offset_and_least_squares_scale() -> None:
    result = run_cli("servo-trim", SAMPLE_SERVO)
    assert result.returncode == 0, result.stderr
    assert "kNeckServoDirectionSign = +1" in result.stdout
    assert "kNeckServoZeroOffsetPulseUs = -26" in result.stdout
    assert "kNeckServoPulseUsPerDegree = 10.204" in result.stdout
    assert "pulse range: ok" in result.stdout
    assert "residual=+0.000" in result.stdout


def test_servo_trim_direction_flip_uses_firmware_pulse_sign_convention() -> None:
    report = compute_servo_trim(
        ServoConstants(),
        [
            ServoObservation(0.0, 2.5),
            ServoObservation(25.0, -22.5),
            ServoObservation(-25.0, 27.5),
        ],
    )
    assert report.direction_flipped is True
    assert report.direction_sign_suggested == -1
    assert report.zero_offset_pulse_us_suggested == 25
    assert report.pulse_us_per_degree_suggested == pytest.approx(10.0)
    assert "opposite" in report.warnings[0]


def test_servo_trim_center_error_sign_depends_on_direction_sign() -> None:
    positive = compute_servo_trim(ServoConstants(direction_sign=1), [ServoObservation(0.0, 2.5)])
    negative = compute_servo_trim(ServoConstants(direction_sign=-1), [ServoObservation(0.0, 2.5)])
    assert positive.zero_offset_pulse_us_suggested == -25
    assert negative.zero_offset_pulse_us_suggested == 25
    assert positive.pulse_us_per_degree_suggested == pytest.approx(10.0)
    assert positive.assumptions


def test_servo_trim_zero_offset_is_absolute_not_a_delta() -> None:
    report = compute_servo_trim(
        ServoConstants(zero_offset_pulse_us=10),
        [ServoObservation(0.0, 2.5)],
    )
    assert report.zero_offset_pulse_us_suggested == -15


def test_servo_trim_zero_offset_uses_direct_servo_zero_observation() -> None:
    report = compute_servo_trim(
        ServoConstants(),
        [
            ServoObservation(0.0, 10.0),
            ServoObservation(25.0, 20.0),
            ServoObservation(-25.0, -20.0),
        ],
    )
    assert report.fit_intercept_deg == pytest.approx(10.0 / 3.0)
    assert report.center_error_deg == pytest.approx(10.0)
    assert report.zero_offset_pulse_us_suggested == -125


def test_servo_trim_requires_servo_zero_observation(tmp_path: Path) -> None:
    input_path = tmp_path / "trim.json"
    input_path.write_text(json.dumps({"observations": [{"commanded_deg": 25, "measured_deg": 25}]}))
    result = run_cli("servo-trim", input_path)
    assert result.returncode == 2
    assert "SERVO 0" in result.stderr


def test_servo_trim_degrades_when_scale_data_is_insufficient(tmp_path: Path) -> None:
    input_path = tmp_path / "trim.json"
    input_path.write_text(
        json.dumps(
            {
                "observations": [
                    {"commanded_deg": 0, "measured_deg": 2.5},
                    {"commanded_deg": 25, "measured_deg": 27.5},
                ]
            }
        )
    )
    result = run_cli("servo-trim", input_path, "--json")
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["fit"]["scale_estimated"] is False
    assert payload["suggested_constants"]["kNeckServoPulseUsPerDegree"] == pytest.approx(10.0)
    assert payload["assumptions"]


def test_servo_trim_flags_inconsistent_observations() -> None:
    report = compute_servo_trim(
        ServoConstants(),
        [
            ServoObservation(0.0, 0.0),
            ServoObservation(20.0, 10.0),
            ServoObservation(40.0, 50.0),
            ServoObservation(-20.0, -10.0),
            ServoObservation(-40.0, -50.0),
        ],
        residual_warn_deg=3.0,
    )
    assert report.inconsistent_indices
    assert any("residual threshold" in warning for warning in report.warnings)
    flagged = [index for index, residual in enumerate(report.residuals) if residual.inconsistent]
    assert flagged == list(report.inconsistent_indices)


def test_servo_trim_warns_when_suggested_pulses_leave_firmware_range() -> None:
    report = compute_servo_trim(ServoConstants(), [ServoObservation(0.0, 80.0)])
    assert report.pulse_range_ok is False
    assert any("500..2400 us" in warning for warning in report.warnings)
    assert min(report.pulse_checks.values()) < 500


def test_servo_trim_accepts_csv_and_outputs_json(tmp_path: Path) -> None:
    input_path = tmp_path / "trim.csv"
    input_path.write_text(
        "commanded_deg,measured_deg,direction_sign,pulse_us_per_degree,zero_offset_pulse_us\n"
        "0,2.5,1,10.0,0\n"
        "25,27.0,1,10.0,0\n"
        "-25,-22.0,1,10.0,0\n",
        encoding="utf-8",
    )
    result = run_cli("servo-trim", input_path, "--json")
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    assert payload["suggested_constants"]["kNeckServoZeroOffsetPulseUs"] == -26
    assert payload["suggested_constants"]["kNeckServoPulseUsPerDegree"] == pytest.approx(10.2040816326)
    assert payload["adopted"] is False
    assert payload["pulse_range_ok"] is True


def test_checklist_marks_manual_steps_and_includes_required_commands(tmp_path: Path) -> None:
    markdown = tmp_path / "checklist.md"
    result = run_cli("checklist", "--markdown", markdown)
    assert result.returncode == 0, result.stderr
    assert "All items are manual operator steps" in result.stdout
    assert "does not claim any item was done" in result.stdout
    assert "9538 の 5V rail" in result.stdout
    assert "9642 は負荷を接続する前に 6.0V" in result.stdout
    assert "esp32-s3-bringup" in result.stdout
    assert "esp32-s3-devkitc-1-diff-notof" in result.stdout
    assert "SERVO +60 700" in result.stdout
    assert "YAWBENCH" in result.stdout
    assert "0.15 m latch" in result.stdout
    assert "scripts/aida_demo_runner.py --mode live --port /dev/ttyACM0 --baud 115200" in result.stdout
    markdown_text = markdown.read_text(encoding="utf-8")
    assert "**MANUAL**" in markdown_text


def test_capture_reads_serial_bytes_without_sending_commands(tmp_path: Path) -> None:
    pytest.importorskip("serial")
    master_fd, slave_fd = pty.openpty()
    process = None
    try:
        output = tmp_path / "capture.log"
        process = subprocess.Popen(
            [
                sys.executable,
                str(CLI),
                "capture",
                "--port",
                os.ttyname(slave_fd),
                "--output",
                str(output),
                "--duration-s",
                "0.7",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        deadline = time.monotonic() + 2.0
        while not output.exists() and time.monotonic() < deadline and process.poll() is None:
            time.sleep(0.01)
        line = (
            b"BRINGUP_RESULT node=body test=imu index=-1 wiring=ok measured_sign=+ configured_sign=+ "
            b"direction=match calibration_key=kImuAccelAxisZ calibration_value=2 "
            b"detail=whoami=0x47,gravity_mg=998,dominant_axis=2\r\n"
        )
        os.write(master_fd, line)
        stdout, stderr = process.communicate(timeout=4)
        assert process.returncode == 0, stderr
        assert "read-only capture: no commands were sent" in stdout
        assert output.read_bytes() == line
    finally:
        if process is not None and process.poll() is None:
            process.kill()
            process.wait()
        os.close(master_fd)
        os.close(slave_fd)


def test_capture_rejects_nonpositive_duration_before_opening_serial(tmp_path: Path) -> None:
    result = run_cli("capture", "--port", "/dev/not-a-real-port", "--output", tmp_path / "capture.log", "--duration-s", "0")
    assert result.returncode == 2
    assert "duration" in result.stderr
