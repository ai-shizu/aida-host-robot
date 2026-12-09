import math

import numpy as np

from simulation.drive_layouts import (
    evaluate_layout_run,
    layout_registry,
    simulate_layout,
    wrench_capabilities,
    x_orientation_sweep,
)


def test_layout_wrench_ranks_and_yaw_authority():
    layouts = layout_registry()
    diff = wrench_capabilities(layouts["diff2"])
    cross = wrench_capabilities(layouts["cross4_reference"])
    x_radial = wrench_capabilities(layouts["x4_omni_0deg"])
    x_angled = wrench_capabilities(layouts["x4_omni_45deg"])

    assert diff["planar_rank"] == 1
    assert diff["wrench_rank"] == 2
    assert diff["yaw_max_nm"] > 0.08
    assert cross["planar_rank"] == 2
    assert cross["yaw_max_nm"] == 0.0
    assert x_radial["planar_rank"] == 2
    assert x_radial["yaw_max_nm"] == 0.0
    assert x_angled["wrench_rank"] == 3
    assert x_angled["yaw_max_nm"] > 0.10


def test_x_orientation_sweep_trades_planar_margin_for_yaw_authority():
    rows = x_orientation_sweep()
    radial = rows[0]
    tangent = rows[-1]
    middle = next(row for row in rows if row["orientation_deg"] == 45.0)

    assert radial["yaw_max_nm"] == 0.0
    assert tangent["yaw_max_nm"] > radial["yaw_max_nm"] + 0.15
    assert middle["min_planar_max_nm"] < radial["min_planar_max_nm"]
    assert tangent["min_planar_max_nm"] > middle["min_planar_max_nm"]
    assert radial["axial_radial_slip_index"] < 1e-9
    assert tangent["axial_radial_slip_index"] == 1.0


def test_allocation_matches_direct_rotated_pseudoinverse():
    layout = layout_registry()["x4_omni_45deg"]
    desired = np.array([0.01, 0.02, 0.01])
    yaw = 0.2
    achieved, motor, _saturation = layout.allocate(desired, yaw)

    matrix = layout.wrench_matrix(yaw)
    raw = np.linalg.pinv(matrix) @ desired
    limits = layout.motor_torque_limits_nm()
    direct_motor = np.clip(raw, -limits, limits)
    direct_achieved = matrix @ direct_motor

    assert np.allclose(motor, direct_motor, atol=1e-12)
    assert np.allclose(achieved, direct_achieved, atol=1e-12)


def test_fixed_wheel_side_friction_opposes_lateral_motion():
    layouts = layout_registry()
    velocity = np.array([0.0, 0.05])
    fixed = layouts["diff2"].passive_side_wrench(velocity, 0.0, 0.05)
    omni = layouts["x4_omni_45deg"].passive_side_wrench(velocity, 0.0, 0.05)

    assert fixed[1] < 0.0
    assert omni[1] < 0.0
    assert abs(fixed[1]) > 10.0 * abs(omni[1])


def test_car_wheel_yaw_rotation_adds_side_friction():
    layouts = layout_registry()
    zero_translation = np.zeros(2)
    diff = layouts["diff2"].passive_side_wrench(zero_translation, 0.0, 0.05, yaw_rate_rad_s=1.0)
    car = layouts["car4"].passive_side_wrench(zero_translation, 0.0, 0.05, yaw_rate_rad_s=1.0)

    assert car[2] < 0.0
    assert abs(car[2]) > 10.0 * abs(diff[2])


def test_short_layout_simulation_is_finite_and_tracks():
    layout = layout_registry()["diff2"]
    run = simulate_layout(layout, seed=0, duration_s=1.0, sample_rate_hz=250.0)
    metrics = evaluate_layout_run(run)

    assert metrics["finite"]
    assert math.isfinite(metrics["max_tilt_rate_deg_s"])
    assert metrics["max_tilt_deg"] < 10.0
