import math

import pytest

from simulation.yaw_coupling import (
    build_minimum_jerk_yaw_trace,
    default_yaw_parameters,
    evaluate_minimum_jerk_yaw,
    minimum_feasible_duration_s,
    minimum_stick_duration_s,
    sensitivity_cases,
)


def test_slow_yaw_can_keep_shell_stuck_and_feasible():
    params = default_yaw_parameters()
    evaluation = evaluate_minimum_jerk_yaw(params, duration_s=1.0, dt_s=0.001)

    assert evaluation.feasible
    assert evaluation.shell_stuck_fraction == 1.0
    assert evaluation.shell_angle_at_profile_end_deg == 0.0
    assert evaluation.max_required_torque_mnm < params.static_ground_torque_nm * 1000.0


def test_fast_yaw_breaks_shell_static_friction_and_becomes_infeasible():
    evaluation = evaluate_minimum_jerk_yaw(default_yaw_parameters(), duration_s=0.4, dt_s=0.001)

    assert not evaluation.feasible
    assert evaluation.min_torque_margin_mnm < 0.0
    assert evaluation.shell_stuck_fraction < 0.2
    assert evaluation.shell_angle_at_profile_end_deg < -20.0


def test_positive_chassis_yaw_torque_counterrotates_shell():
    trace = build_minimum_jerk_yaw_trace(default_yaw_parameters(), duration_s=0.5, dt_s=0.001)
    midpoint = trace.profile_end_index // 2

    assert trace.required_torque_nm[midpoint] > 0.0
    assert trace.shell_rate_rad_s[midpoint] < 0.0
    assert trace.shell_angle_rad[trace.profile_end_index] < 0.0


def test_inertia_and_ground_friction_change_feasible_duration_in_physical_direction():
    cases = sensitivity_cases()
    high_inertia, _ = minimum_feasible_duration_s(cases["high_inertia"], dt_s=0.001)
    low_inertia, _ = minimum_feasible_duration_s(cases["low_inertia"], dt_s=0.001)
    low_ground, _ = minimum_feasible_duration_s(cases["low_ground_friction"], dt_s=0.001)
    high_ground, _ = minimum_feasible_duration_s(cases["high_ground_friction"], dt_s=0.001)

    assert high_inertia > low_inertia
    assert low_ground > high_ground


def test_nominal_motor_curve_uses_rated_torque_at_zero_speed():
    params = default_yaw_parameters()
    zero_speed_couple = params.motor_couple_torque_nm(0.0)
    rated_couple = params.motor_rated_torque_nm / params.wheel_radius_m * params.track_width_m
    half_speed = params.motor_no_load_speed_rad_s / 2.0
    half_speed_yaw_rate = half_speed * params.wheel_radius_m / (params.track_width_m / 2.0)

    assert zero_speed_couple == pytest.approx(rated_couple, rel=1e-3)
    assert params.motor_couple_torque_nm(half_speed_yaw_rate) == pytest.approx(zero_speed_couple / 2.0, rel=1e-3)


def test_invalid_physical_parameters_are_rejected():
    params = default_yaw_parameters()
    values = params.__dict__ | {"wheel_radius_m": 0.0}

    with pytest.raises(ValueError, match="wheel_radius_m"):
        type(params)(**values)


def test_sweep_cases_cover_nominal_and_combinations():
    cases = sensitivity_cases()

    assert "nominal" in cases
    assert "conservative_combination" in cases
    assert "favorable_combination" in cases
    assert cases["conservative_combination"].usable_stall_torque_fraction < cases["nominal"].usable_stall_torque_fraction
    assert cases["favorable_combination"].shell_ground_friction > cases["nominal"].shell_ground_friction
    assert math.isfinite(minimum_feasible_duration_s(cases["nominal"], dt_s=0.001)[0])


def test_shell_stick_break_even_matches_static_friction_threshold():
    params = default_yaw_parameters()
    duration = minimum_stick_duration_s(params, dt_s=0.001)
    evaluation = evaluate_minimum_jerk_yaw(params, duration_s=duration, dt_s=0.001)

    assert 0.8 < duration < 1.0
    assert evaluation.max_required_torque_mnm <= params.static_ground_torque_nm * 1000.0
    assert evaluation.shell_stuck_fraction == 1.0
