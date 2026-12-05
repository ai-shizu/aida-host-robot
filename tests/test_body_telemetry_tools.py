import csv
import json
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
