import math
from dataclasses import replace

import numpy as np

from simulation.drive_layouts import (
    evaluate_layout_run,
    layout_registry,
    perturb_layout_manufacturing,
    simulate_layout,
    wrench_capabilities,
    x_orientation_sweep,
)
from simulation.spherical_contact import omni_spherical_contact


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
    assert x_angled["yaw_max_nm"] > 0.03


def test_x_orientation_sweep_trades_planar_margin_for_yaw_authority():
    rows = x_orientation_sweep()
    radial = rows[0]
    tangent = rows[-1]
    middle = next(row for row in rows if row["orientation_deg"] == 45.0)

    assert radial["yaw_max_nm"] == 0.0
    assert tangent["yaw_max_nm"] > radial["yaw_max_nm"] + 0.15
    assert middle["min_planar_max_nm"] < radial["min_planar_max_nm"]
    assert tangent["min_planar_max_nm"] < middle["min_planar_max_nm"]
    assert radial["axial_radial_slip_index"] < 1e-9
    assert tangent["axial_radial_slip_index"] == 1.0
    assert 5.0 < middle["required_axle_pitch_deg"] < 15.0
    assert middle["horizontal_mount_tangency_error_deg"] > 40.0
    assert 43.0 < middle["effective_horizontal_drive_angle_deg"] < 47.0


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


def test_spherical_omni_contact_reports_mounting_risk():
    radial = omni_spherical_contact(
        0.05264,
        0.0,
        0.0,
        contact_elevation_deg=-10.0,
        shell_inner_radius_m=0.0725,
    )
    angled = omni_spherical_contact(
        0.05264,
        0.0,
        math.radians(45.0),
        contact_elevation_deg=-10.0,
        shell_inner_radius_m=0.0725,
    )

    assert math.degrees(radial.required_axle_pitch_rad) < 1e-9
    assert math.degrees(radial.horizontal_mount_tangency_error_rad) < 1e-9
    assert 5.0 < math.degrees(angled.required_axle_pitch_rad) < 15.0
    assert np.isclose(math.degrees(angled.traction_horizontal_angle_rad), 45.0, atol=1e-6)
    assert math.degrees(angled.horizontal_mount_tangency_error_rad) > 40.0
    assert angled.meridional_roller_slip > 0.15
    assert np.isclose(np.linalg.norm(angled.contact_point_m), 0.0725, atol=1e-12)


def test_manufacturing_perturbation_is_bounded_and_layout_local():
    layout = layout_registry()["diff2"]
    rng = np.random.default_rng(0)
    varied = perturb_layout_manufacturing(layout, rng)

    assert len(varied.wheels) == len(layout.wheels)
    assert varied is not layout
    for original, changed in zip(layout.wheels, varied.wheels, strict=True):
        assert abs(changed.drive_angle_rad - original.drive_angle_rad) <= math.radians(1.5) + 1e-12
        assert 0.85 * original.normal_force_n <= changed.normal_force_n <= 1.15 * original.normal_force_n
        assert 0.95 <= changed.motor_scale <= 1.05
        assert 0.99 <= changed.radius_scale <= 1.01


def test_manufactured_motor_scale_changes_wrench_and_nominal_control_response():
    layout = layout_registry()["diff2"]
    weak = replace(
        layout,
        wheels=tuple(replace(wheel, motor_scale=0.9) for wheel in layout.wheels),
    )

    assert np.allclose(weak.wrench_matrix(0.0), 0.9 * layout.wrench_matrix(0.0))

    nominal_controller = simulate_layout(
        weak,
        seed=0,
        duration_s=1.0,
        sample_rate_hz=250.0,
        controller_layout=layout,
    )
    calibrated_controller = simulate_layout(weak, seed=0, duration_s=1.0, sample_rate_hz=250.0)

    assert not np.allclose(nominal_controller.motor_torque_nm, calibrated_controller.motor_torque_nm)


def test_fixed_layout_yaw_steering_reduces_manufacturing_lateral_drift():
    layout = layout_registry()["diff2"]
    rng = np.random.default_rng(np.random.SeedSequence([0, 7302]))
    varied = perturb_layout_manufacturing(layout, rng)

    unsteered = simulate_layout(
        varied,
        seed=0,
        duration_s=2.5,
        controller_layout=layout,
        steer_lateral_with_yaw=False,
    )
    steered = simulate_layout(
        varied,
        seed=0,
        duration_s=2.5,
        controller_layout=layout,
        steer_lateral_with_yaw=True,
    )

    assert evaluate_layout_run(steered)["max_lateral_error_mm"] < 0.5 * evaluate_layout_run(unsteered)["max_lateral_error_mm"]


def test_short_layout_simulation_is_finite_and_tracks():
    layout = layout_registry()["diff2"]
    run = simulate_layout(layout, seed=0, duration_s=1.0, sample_rate_hz=250.0)
    metrics = evaluate_layout_run(run)

    assert metrics["finite"]
    assert math.isfinite(metrics["max_tilt_rate_deg_s"])
    assert metrics["max_tilt_deg"] < 10.0
