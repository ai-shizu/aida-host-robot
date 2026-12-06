from __future__ import annotations

import csv
import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from simulation.drive3d.run_log import compare_replay, load_run_log, replay_run_log

ROOT = Path(__file__).resolve().parents[1]
REPLAY_CLI = ROOT / "scripts" / "replay_run_log.py"


def synthetic_line(time_ms: int, *, target: float = 0.0, measured: float = 0.0, est_v: float = 0.0) -> str:
    duty = 0.2 if target else 0.0
    return (
        f"time_ms={time_ms} state=manual ref_v={est_v},0 est_v={est_v},0 "
        f"duty={duty},{duty},0,0 target_w={target},{target},0,0 meas_w={measured},{measured},0,0 "
        "cmd_v=0.4,0 cmd_yaw=0 imu_a=0,0,9.81 imu_g=0,0,0 imu_valid=1 "
        "tof_mm=55,55,55 tof_valid=7 hr=0,1,1,0.5,0.002,0.01 "
        "tilt=0,0 yaw_rate=0 slip=0 tof=0 brake=0"
    )


def write_synthetic_log(path: Path, *, moving: bool = False, samples: int = 4) -> None:
    target = 1.0 if moving else 0.0
    measured = 0.9 if moving else 0.0
    est_v = 0.01 if moving else 0.0
    path.write_text("\n".join(synthetic_line(index * 100, target=target, measured=measured, est_v=est_v) for index in range(samples)) + "\n")


def test_load_run_log_reads_complete_v2_schema(tmp_path: Path) -> None:
    path = tmp_path / "run.log"
    write_synthetic_log(path, moving=True)
    log = load_run_log(path)
    sample = log.samples[0]
    assert sample.time_s == pytest.approx(0.0)
    assert sample.target_wheel_speed_rad_s.tolist() == [1.0, 1.0, 0.0, 0.0]
    assert sample.measured_wheel_speed_rad_s.tolist() == [0.9, 0.9, 0.0, 0.0]
    assert sample.command_velocity_xy.tolist() == [0.4, 0.0]
    assert sample.imu_accel_m_s2.tolist() == [0.0, 0.0, 9.81]
    assert sample.tof_range_mm.tolist() == [55.0, 55.0, 55.0]
    assert sample.imu_valid
    assert sample.tof_valid_mask == 7
    assert sample.head_retention["torque_scale"] == pytest.approx(1.0)
    assert sample.head_retention["speed_limit"] == pytest.approx(0.01)


def test_replay_and_compare_synthetic_log_reports_metrics(tmp_path: Path) -> None:
    path = tmp_path / "run.log"
    write_synthetic_log(path, moving=True)
    run_log = load_run_log(path)
    replay = replay_run_log(run_log)
    report = compare_replay(run_log, replay)
    assert report["finite"]
    assert report["sample_count"] == 4
    assert report["duration_s"] == pytest.approx(0.3)
    assert report["velocity_error_m_s"]["max"] >= 0.0
    assert report["wheel_speed_error_rad_s"]["max"] > 0.1
    assert report["simulated_head"]["detached_final"] is False
    assert report["real_head_retention_state"]["centering_fraction"] == pytest.approx(1.0)


def test_replay_cli_writes_report_and_aligned_timeseries(tmp_path: Path) -> None:
    path = tmp_path / "run.log"
    output = tmp_path / "report.json"
    series = tmp_path / "series.csv"
    write_synthetic_log(path)
    result = subprocess.run(
        [sys.executable, str(REPLAY_CLI), str(path), "--output-json", str(output), "--timeseries-csv", str(series)],
        check=True,
        capture_output=True,
        text=True,
    )
    stdout_report = json.loads(result.stdout)
    file_report = json.loads(output.read_text())
    assert stdout_report["finite"] == file_report["finite"] is True
    assert file_report["wheel_source"] == "target"
    assert file_report["backend"] == "mujoco-cpu"
    rows = list(csv.DictReader(series.open()))
    assert len(rows) == 4
    assert {"real_vx_m_s", "sim_vx_m_s", "real_pitch_deg", "sim_pitch_deg"} <= set(rows[0])


def test_load_run_log_accepts_flat_csv(tmp_path: Path) -> None:
    raw = tmp_path / "run.log"
    write_synthetic_log(raw, moving=True)
    csv_path = tmp_path / "run.csv"
    subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "parse_body_telemetry.py"), str(raw), str(csv_path)],
        check=True,
    )
    log = load_run_log(csv_path)
    assert len(log.samples) == 4
    assert np.allclose(log.samples[1].target_wheel_speed_rad_s, [1.0, 1.0, 0.0, 0.0])
