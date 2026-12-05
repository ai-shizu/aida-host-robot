import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "analyze_measurements.py"


def run_script(tmp_path, name, content, flag):
    path = tmp_path / name
    path.write_text(content)
    result = subprocess.run(
        [sys.executable, str(SCRIPT), flag, str(path)],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def test_yaw_inertia_summary_uses_bifilar_formula(tmp_path):
    output = run_script(
        tmp_path,
        "inertia.csv",
        "trial,mass_kg,wire_length_m,wire_spacing_m,oscillation_count,total_time_s,notes\n"
        "1,1.0,1.0,0.1,10,31.409,x\n",
        "--yaw-inertia",
    )
    assert output["yaw_inertia"]["median_yaw_inertia_kgm2"] == pytest.approx(0.00612855, rel=1e-5)


def test_motor_torque_speed_summary_estimates_endpoints(tmp_path):
    output = run_script(
        tmp_path,
        "motor.csv",
        "condition,supply_voltage_v,pwm_percent,motor_speed_rad_s,current_a,lever_radius_m,force_n,notes\n"
        "a,7.4,100,0,0.5,0.01,6.0,x\n"
        "a,7.4,100,30,0.2,0.01,0.0,x\n",
        "--motor-torque-speed",
    )
    summary = output["motor_torque_speed"]
    assert summary["estimated_stall_torque_nm"] == pytest.approx(0.06)
    assert summary["estimated_no_load_speed_rad_s"] == pytest.approx(30.0)


def test_motor_step_summary_reports_steady_speed_and_tau(tmp_path):
    output = run_script(
        tmp_path,
        "step.csv",
        "condition,wheel,time_s,pwm_percent,supply_voltage_v,wheel_speed_rad_s,encoder_count,notes\n"
        "a,m1,0,50,7.4,0,0,x\n"
        "a,m1,0.1,50,7.4,6.32,10,x\n"
        "a,m1,0.2,50,7.4,10,20,x\n",
        "--motor-step",
    )
    group = output["motor_step"]["groups"][0]
    assert group["steady_speed_rad_s"] == pytest.approx(10.0)
    assert group["estimated_time_constant_s"] == pytest.approx(0.1)
