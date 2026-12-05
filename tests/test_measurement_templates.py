import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "measurements" / "templates"


def read_header(name):
    with (TEMPLATES / name).open(newline="") as handle:
        rows = list(csv.reader(handle))
    assert len(rows) == 1
    return rows[0]


def test_measurement_templates_are_machine_readable():
    expected = {
        "yaw_inertia_pendulum.csv": ["trial", "mass_kg", "wire_length_m", "wire_spacing_m", "oscillation_count", "total_time_s", "notes"],
        "wheel_load_friction.csv": ["condition", "wheel", "normal_load_n", "static_breakaway_force_n", "dynamic_friction_force_n", "liner_material", "preload_setting", "notes"],
        "motor_torque_speed.csv": ["condition", "supply_voltage_v", "pwm_percent", "motor_speed_rad_s", "current_a", "lever_radius_m", "force_n", "notes"],
        "shell_ground_yaw_friction.csv": ["surface", "trial", "mass_kg", "force_radius_m", "static_breakaway_force_n", "dynamic_force_n", "dynamic_speed_dps", "notes"],
        "motor_step_response.csv": ["condition", "wheel", "time_s", "pwm_percent", "supply_voltage_v", "wheel_speed_rad_s", "encoder_count", "notes"],
        "yaw_step_response.csv": ["trial", "profile_duration_s", "time_s", "target_yaw_deg", "chassis_yaw_deg", "shell_yaw_deg", "head_yaw_deg", "motor_left_pwm", "motor_right_pwm", "motor_left_speed_rad_s", "motor_right_speed_rad_s", "battery_voltage_v", "notes"],
    }
    for name, header in expected.items():
        assert read_header(name) == header
