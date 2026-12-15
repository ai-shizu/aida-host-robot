import csv
import json
import math
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PARSER = ROOT / "scripts" / "parse_body_telemetry.py"
ANALYZER = ROOT / "scripts" / "analyze_measurements.py"
LINE = "time_ms=1234 state=yaw_bench ref_v=0,0 est_v=0,0 duty=0.1,-0.1,0.1,-0.1 target_w=0.8,-0.8,0.8,-0.8 meas_w=0.4,-0.4,0.4,-0.4 tilt=0,0 yaw_rate=0.25 slip=0 tof=0 brake=0"


def test_parse_body_telemetry_writes_flat_csv(tmp_path):
    log = tmp_path / "body.log"
    output = tmp_path / "body.csv"
    log.write_text(LINE + "\n")
    subprocess.run([sys.executable, str(PARSER), str(log), str(output)], check=True)
    rows = list(csv.DictReader(output.open()))
    assert rows[0]["state"] == "yaw_bench"
    assert rows[0]["time_s"] == "1.234"
    assert rows[0]["target_w_0"] == "0.8"
    assert rows[0]["meas_w_1"] == "-0.4"
    assert rows[0]["yaw_rate"] == "0.25"


def test_parse_body_telemetry_flattens_run_log_sensor_and_retention_fields(tmp_path):
    line = (
        "time_ms=1234 state=manual ref_v=0.01,0 est_v=0.01,0 duty=0.1,0.1,0,0 "
        "target_w=1,1,0,0 meas_w=0.9,0.9,0,0 cmd_v=0.4,0 cmd_yaw=12.5 "
        "imu_a=0.1,0.2,9.8 imu_g=0.01,0.02,0.03 imu_valid=1 tof_mm=55,56,300 tof_valid=7 "
        "hr=0,1,0.75,0.4,0.002,0.01 servo_deg=12.5,10.5 tilt=0.01,-0.02 yaw_rate=0.03 slip=0 tof=0 brake=0"
    )
    log = tmp_path / "body.log"
    output = tmp_path / "body.csv"
    log.write_text(line + "\n")
    subprocess.run([sys.executable, str(PARSER), str(log), str(output)], check=True)
    row = list(csv.DictReader(output.open()))[0]
    assert row["cmd_v_x"] == "0.4"
    assert row["cmd_yaw"] == "12.5"
    assert row["imu_a_z"] == "9.8"
    assert row["imu_g_z"] == "0.03"
    assert row["tof_mm_2"] == "300"
    assert row["hr_torque_scale"] == "0.75"
    assert row["hr_torque_limit_mnm"] == "0.4"
    assert row["hr_speed_limit"] == "0.01"
    assert row["servo_deg_target"] == "12.5"
    assert row["servo_deg_command"] == "10.5"


def test_telemetry_analysis_summarizes_yaw_bench(tmp_path):
    csv_path = tmp_path / "body.csv"
    csv_path.write_text(
        "time_s,state,yaw_rate,target_w_0,target_w_1,target_w_2,target_w_3,meas_w_0,meas_w_1,meas_w_2,meas_w_3\n"
        "0,yaw_bench,0.25,0.8,-0.8,0.8,-0.8,0.4,-0.4,0.4,-0.4\n"
        "0.1,yaw_bench,0.25,0.8,-0.8,0.8,-0.8,0.4,-0.4,0.4,-0.4\n"
        "0.2,ready,0.25,0,0,0,0,0,0,0,0\n"
    )
    result = subprocess.run(
        [sys.executable, str(ANALYZER), "--telemetry", str(csv_path)],
        check=True,
        capture_output=True,
        text=True,
    )
    summary = json.loads(result.stdout)["telemetry"]
    assert summary["yaw_bench_samples"] == 2
    assert summary["mean_commanded_wheel_delta_rad_s"] == pytest.approx(0.8)
    assert summary["mean_measured_wheel_delta_rad_s"] == pytest.approx(0.4)
    assert summary["mean_yaw_rate_rad_s"] == pytest.approx(0.25)
    assert summary["estimated_yaw_rate_to_wheel_delta"] == pytest.approx(1.6)
    assert summary["final_yaw_rate_to_wheel_delta"] == pytest.approx(1.6)
    assert summary["regression_to_final_coefficient_ratio"] == pytest.approx(1.0)
    assert summary["late_plateau_ratio"] == pytest.approx(1.0)
    assert summary["integrated_yaw_angle_rad"] == pytest.approx(0.05)
    assert summary["yaw_bench_episodes"] == 1
    assert summary["episodes"][0]["yaw_angle_samples"] == 3


def test_analyze_splits_repeated_yaw_bench_episodes(tmp_path: Path) -> None:
    telemetry = tmp_path / "telemetry.csv"
    telemetry.write_text(
        "time_s,state,yaw_rate,target_w_0,target_w_1,target_w_2,target_w_3,meas_w_0,meas_w_1,meas_w_2,meas_w_3\n"
        "0,yaw_bench,0.2,0.8,-0.8,0.8,-0.8,0.4,-0.4,0.4,-0.4\n"
        "0.1,ready,0.1,0,0,0,0,0,0,0,0\n"
        "2,yaw_bench,0.4,0.8,-0.8,0.8,-0.8,0.4,-0.4,0.4,-0.4\n"
        "2.1,ready,0.2,0,0,0,0,0,0,0,0\n"
    )
    result = subprocess.run(
        [sys.executable, str(ANALYZER), "--telemetry", str(telemetry), "--settle-s", "0.1"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)["telemetry"]
    assert summary["yaw_bench_episodes"] == 2
    assert [episode["sample_count"] for episode in summary["episodes"]] == [1, 1]
    assert summary["integrated_yaw_angle_rad"] == pytest.approx(0.0225)


def test_analyze_flags_unsettled_yaw_bench_transient(tmp_path: Path) -> None:
    telemetry = tmp_path / "telemetry.csv"
    lines = [
        "time_s,state,yaw_rate,target_w_0,target_w_1,target_w_2,target_w_3,meas_w_0,meas_w_1,meas_w_2,meas_w_3"
    ]
    tau_s = 0.4
    for index in range(11):
        time_s = index * 0.1
        gain = 1.0 - math.exp(-time_s / tau_s)
        yaw_rate = 0.5 * gain
        lines.append(f"{time_s:.1f},yaw_bench,{yaw_rate:.9f},0.8,-0.8,0.8,-0.8,0.5,-0.5,0.5,-0.5")
    telemetry.write_text("\n".join(lines) + "\n")
    result = subprocess.run(
        [sys.executable, str(ANALYZER), "--telemetry", str(telemetry)],
        check=True,
        capture_output=True,
        text=True,
    )
    summary = json.loads(result.stdout)["telemetry"]
    assert summary["estimated_yaw_rate_to_wheel_delta"] == pytest.approx(1.3356092049)
    assert summary["final_yaw_rate_to_wheel_delta"] == pytest.approx(1.1399965035)
    assert summary["regression_to_final_coefficient_ratio"] == pytest.approx(1.1715902381)
    assert summary["late_plateau_ratio"] == pytest.approx(1.3219808187)


def test_analyze_groups_episodes_by_signed_commanded_delta(tmp_path: Path) -> None:
    telemetry = tmp_path / "telemetry.csv"
    rows = [
        "time_s,state,yaw_rate,target_w_0,target_w_1,target_w_2,target_w_3,meas_w_0,meas_w_1,meas_w_2,meas_w_3",
        "0,yaw_bench,0.4,0.8,-0.8,0.8,-0.8,0.5,-0.5,0.5,-0.5",
        "0.1,ready,0,0,0,0,0,0,0,0,0",
        "2,yaw_bench,-0.15,-0.4,0.4,-0.4,0.4,-0.2,0.2,-0.2,0.2",
    ]
    telemetry.write_text("\n".join(rows) + "\n")
    result = subprocess.run(
        [sys.executable, str(ANALYZER), "--telemetry", str(telemetry)],
        check=True,
        capture_output=True,
        text=True,
    )
    conditions = json.loads(result.stdout)["telemetry"]["conditions"]
    assert [condition["commanded_wheel_delta_rad_s"] for condition in conditions] == [-0.4, 0.8]
    assert [condition["direction"] for condition in conditions] == ["negative", "positive"]
    assert [condition["episode_count"] for condition in conditions] == [1, 1]


def test_analyze_summarizes_wheelbench_episodes(tmp_path: Path) -> None:
    telemetry = tmp_path / "telemetry.csv"
    telemetry.write_text(
        "time_s,state,target_w_0,target_w_1,target_w_2,target_w_3,meas_w_0,meas_w_1,meas_w_2,meas_w_3\n"
        "0,wheel_bench,0,0,1,0,0,0,0,0\n"
        "0.1,wheel_bench,0,0,1,0,0,0,0.63,0\n"
        "0.2,wheel_bench,0,0,1,0,0,0,0.95,0\n"
        "0.3,ready,0,0,0,0,0,0,0,0\n"
        "1,wheel_bench,-1,0,0,0,0,0,0,0\n"
        "1.1,wheel_bench,-1,0,0,0,-0.5,0,0,0\n"
    )
    result = subprocess.run(
        [sys.executable, str(ANALYZER), "--telemetry", str(telemetry)],
        check=True,
        capture_output=True,
        text=True,
    )
    summary = json.loads(result.stdout)["telemetry"]
    assert summary["wheel_bench_episodes"] == 2
    assert summary["wheel_bench_samples"] == 5
    first, second = summary["wheel_episodes"]
    assert first["wheel_index"] == 2
    assert first["target_wheel_speed_rad_s"] == pytest.approx(1.0)
    assert first["final_measured_wheel_speed_rad_s"] == pytest.approx(0.95)
    assert first["final_to_target_speed_ratio"] == pytest.approx(0.95)
    assert first["steady_state_error_rad_s"] == pytest.approx(0.05)
    assert first["estimated_time_constant_s"] == pytest.approx(0.1)
    assert second["wheel_index"] == 0
    assert second["target_wheel_speed_rad_s"] == pytest.approx(-1.0)
    conditions = summary["wheel_conditions"]
    assert {(item["wheel_index"], item["target_wheel_speed_rad_s"]) for item in conditions} == {(0, -1.0), (2, 1.0)}


def test_parse_wheel_delta_sweep() -> None:
    from scripts.capture_yaw_bench import parse_wheel_deltas

    assert parse_wheel_deltas("0.3,-0.3,0.6") == [0.3, -0.3, 0.6]
    with pytest.raises(ValueError):
        parse_wheel_deltas("3")


def test_serial_line_buffer_splits_crlf() -> None:
    from scripts.capture_yaw_bench import SerialLineBuffer

    buffer = SerialLineBuffer()
    assert buffer.feed(b"ok yawbench\r\npartial") == ["ok yawbench"]
    assert buffer.feed(b" line\n") == ["partial line"]


def test_capture_retries_startup_and_preserves_raw_log(tmp_path: Path) -> None:
    from scripts.capture_yaw_bench import capture_yaw_bench

    class FakeSerial:
        def __init__(self) -> None:
            self.incoming = bytearray()
            self.writes = []
            self.in_waiting = 0

        def write(self, data: bytes) -> int:
            self.writes.append(data)
            if data == b"STOP\n":
                self.incoming.extend(b"ok stop\n")
            elif len(self.writes) == 1:
                self.incoming.extend(b"error yawbench unavailable\n")
            else:
                self.incoming.extend(b"ok yawbench\ntime_ms=100 state=yaw_bench yaw_rate=0.1\n")
            self.in_waiting = len(self.incoming)
            return len(data)

        def read(self, count: int) -> bytes:
            if not self.incoming:
                return b""
            data = bytes(self.incoming[:count])
            del self.incoming[:count]
            self.in_waiting = len(self.incoming)
            return data

    output = tmp_path / "bench.log"
    serial = FakeSerial()
    with output.open("wb") as log:
        summary = capture_yaw_bench(
            serial,
            log,
            output=output,
            wheel_deltas_rad_s=[0.5],
            duration_ms=1,
            repetitions=1,
            settle_s=0.001,
            interval_s=0,
            startup_timeout_s=0.2,
            response_timeout_s=0.005,
            retry_delay_s=0.001,
        )
    assert summary.repetitions == 1
    assert summary.attempts == 2
    assert serial.writes.count(b"YAWBENCH 0.5 1\n") == 2
    assert serial.writes[-1] == b"STOP\n"
    contents = output.read_bytes()
    assert b"error yawbench unavailable" in contents
    assert b"ok yawbench" in contents
    assert b"state=yaw_bench" in contents


def test_capture_sends_stop_when_bench_is_rejected(tmp_path: Path) -> None:
    from scripts.capture_yaw_bench import capture_yaw_bench

    class RejectingSerial:
        in_waiting = 0

        def __init__(self) -> None:
            self.writes = []

        def write(self, data: bytes) -> int:
            self.writes.append(data)
            return len(data)

        def read(self, count: int) -> bytes:
            return b""

    serial = RejectingSerial()
    with (tmp_path / "bench.log").open("wb") as log:
        with pytest.raises(RuntimeError, match="not accepted"):
            capture_yaw_bench(
                serial,
                log,
                output=tmp_path / "bench.log",
                wheel_deltas_rad_s=[0.5],
                duration_ms=1,
                repetitions=1,
                settle_s=0,
                interval_s=0,
                startup_timeout_s=0,
                response_timeout_s=0.001,
                retry_delay_s=0,
            )
    assert serial.writes[-1] == b"STOP\n"


def test_capture_cycles_signed_wheel_delta_sweep(tmp_path: Path) -> None:
    from scripts.capture_yaw_bench import capture_yaw_bench

    class AcceptingSerial:
        def __init__(self) -> None:
            self.incoming = bytearray()
            self.writes = []
            self.in_waiting = 0

        def write(self, data: bytes) -> int:
            self.writes.append(data)
            self.incoming.extend(b"ok yawbench\n" if data.startswith(b"YAWBENCH") else b"ok stop\n")
            self.in_waiting = len(self.incoming)
            return len(data)

        def read(self, count: int) -> bytes:
            if not self.incoming:
                return b""
            data = bytes(self.incoming[:count])
            del self.incoming[:count]
            self.in_waiting = len(self.incoming)
            return data

    serial = AcceptingSerial()
    with (tmp_path / "bench.log").open("wb") as log:
        capture_yaw_bench(
            serial,
            log,
            output=tmp_path / "bench.log",
            wheel_deltas_rad_s=[0.3, -0.3],
            duration_ms=1,
            repetitions=2,
            settle_s=0,
            interval_s=0,
            startup_timeout_s=0,
            response_timeout_s=0.001,
            retry_delay_s=0,
        )
    assert serial.writes[:2] == [b"YAWBENCH 0.3 1\n", b"YAWBENCH -0.3 1\n"]
    assert serial.writes[-1] == b"STOP\n"
