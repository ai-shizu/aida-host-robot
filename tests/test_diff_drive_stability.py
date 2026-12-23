from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest

from simulation.diff_drive_stability import (
    COMBINED_SCENARIO,
    CORE_MEASURE_KEYS,
    MEASURES,
    TRANSLATION_SCENARIO,
    YAW_SCENARIO,
    StabilityParameters,
    TrapezoidalReference1D,
    campaign_cases,
    evaluate_run,
    simulate_stability_case,
    with_measures,
)


def translation_metrics(params: StabilityParameters, seed: int = 0):
    run = simulate_stability_case(
        params,
        scenario=TRANSLATION_SCENARIO,
        seed=seed,
        sample_rate_hz=200.0,
    )
    return evaluate_run(run, params)


def max_tilt_rate_deg_s(params: StabilityParameters, seed: int = 0) -> float:
    run = simulate_stability_case(
        params,
        scenario=TRANSLATION_SCENARIO,
        seed=seed,
        sample_rate_hz=200.0,
    )
    rates = np.linalg.norm(run.state[:, [3, 7]], axis=1)
    return float(np.rad2deg(np.max(rates)))


def test_measure_registry_contains_requested_six_and_additional_ideas() -> None:
    assert set(CORE_MEASURE_KEYS) == {
        "low_cg",
        "passive_casters",
        "spring_preload",
        "s_curve",
        "imu_sway_damping",
        "mast_yaw_servo",
    }
    assert {"light_head", "wide_magnet_spacing", "low_yaw_friction_support"}.issubset(MEASURES)
    case_keys = {case.key for case in campaign_cases()}
    assert "combo_all_core" in case_keys
    assert "combo_all_plus_extras" in case_keys


def test_trapezoidal_reference_has_zero_endpoint_velocity() -> None:
    reference = TrapezoidalReference1D(0.12, start_time_s=0.25, duration_s=2.2)
    assert reference.at(0.2) == (0.0, 0.0)
    end_position, end_velocity = reference.at(2.45)
    assert end_position == pytest.approx(0.12)
    assert end_velocity == pytest.approx(0.0)
    midpoint_position, midpoint_velocity = reference.at(0.25 + 1.1)
    assert 0.0 < midpoint_position < 0.12
    assert midpoint_velocity > 0.0


def test_low_cg_increases_gravity_stiffness() -> None:
    base = StabilityParameters()
    low_cg = with_measures(base, ("low_cg",))
    assert low_cg.com_offset_m > base.com_offset_m
    assert low_cg.plant().gravity_stiffness > base.plant().gravity_stiffness


def test_closed_loop_translation_is_finite_and_tracks_target() -> None:
    params = StabilityParameters()
    run = simulate_stability_case(
        params,
        scenario=TRANSLATION_SCENARIO,
        seed=0,
        sample_rate_hz=200.0,
    )
    metrics = evaluate_run(run, params)
    forward_error_mm = abs(run.state[-1, 0] - run.reference_x_m[-1]) * 1000.0
    assert metrics.finite
    assert forward_error_mm < 2.0
    assert metrics.max_control_torque_mnm <= 30.0
    assert math.isfinite(metrics.max_head_effective_offset_mm)


def test_s_curve_and_imu_damping_reduce_sway_rate() -> None:
    baseline = StabilityParameters(traction_noise_nm=0.0, bump_torque_nm=0.0)
    base_rate = max_tilt_rate_deg_s(baseline)
    s_curve = with_measures(baseline, ("s_curve",))
    imu = with_measures(baseline, ("imu_sway_damping",))
    assert max_tilt_rate_deg_s(s_curve) < 0.75 * base_rate
    assert max_tilt_rate_deg_s(imu) < 0.60 * base_rate


def test_mechanical_combo_reduces_peak_tilt_and_head_offset() -> None:
    baseline = StabilityParameters()
    mechanical = with_measures(baseline, ("low_cg", "passive_casters", "spring_preload"))
    base_metrics = translation_metrics(baseline)
    combo_metrics = translation_metrics(mechanical)
    assert combo_metrics.max_tilt_deg < 0.65 * base_metrics.max_tilt_deg
    assert combo_metrics.max_planar_head_offset_mm < base_metrics.max_planar_head_offset_mm


def test_yaw_servo_reduces_yaw_coupling_error() -> None:
    baseline = StabilityParameters()
    servo = with_measures(
        replace(baseline, yaw_servo_angle_limit_rad=math.radians(90.0)),
        ("mast_yaw_servo",),
    )
    rows = []
    for params in (baseline, servo):
        run = simulate_stability_case(
            params,
            scenario=YAW_SCENARIO,
            seed=0,
            sample_rate_hz=200.0,
        )
        rows.append(evaluate_run(run, params))
    assert rows[1].max_abs_yaw_error_deg < 0.2 * rows[0].max_abs_yaw_error_deg
    assert rows[1].max_head_effective_offset_mm < rows[0].max_head_effective_offset_mm


def test_combined_yaw_translation_detaches_baseline_but_not_yaw_servo() -> None:
    rows = []
    for keys in ((), ("mast_yaw_servo",), CORE_MEASURE_KEYS):
        params = with_measures(StabilityParameters(), keys)
        run = simulate_stability_case(
            params,
            scenario=COMBINED_SCENARIO,
            seed=0,
            sample_rate_hz=200.0,
        )
        rows.append(evaluate_run(run, params))
    assert rows[0].head_detach_count == 1
    assert rows[1].head_detach_count == 0
    assert rows[2].head_detach_count == 0
    assert rows[0].max_head_effective_before_detach_mm < 20.625
    assert rows[1].max_head_effective_before_detach_mm < 5.0


def test_spring_preload_reduces_seed_to_seed_sway_spread() -> None:
    def spread(params: StabilityParameters) -> float:
        values = [max_tilt_rate_deg_s(params, seed=seed) for seed in range(3)]
        return max(values) - min(values)

    baseline = StabilityParameters()
    preload = with_measures(baseline, ("spring_preload",))
    assert spread(preload) < 0.55 * spread(baseline)


def test_differential_cart_has_no_lateral_actuation() -> None:
    run = simulate_stability_case(
        StabilityParameters(),
        scenario=TRANSLATION_SCENARIO,
        seed=0,
        sample_rate_hz=200.0,
    )
    assert np.max(np.abs(run.torque_y_nm)) == 0.0


def test_front_back_casters_do_not_support_lateral_tilt() -> None:
    base = StabilityParameters()
    caster_only = replace(
        base,
        caster_tilt_stiffness_nm_per_rad=0.045,
        caster_tilt_damping_nm_s_per_rad=0.005,
    )
    runs = [
        simulate_stability_case(params, scenario=TRANSLATION_SCENARIO, seed=0, sample_rate_hz=200.0)
        for params in (base, caster_only)
    ]
    assert not np.allclose(runs[0].state[:, 2], runs[1].state[:, 2])
    assert np.allclose(runs[0].state[:, 6], runs[1].state[:, 6])


def test_noise_reduction_measures_are_order_independent() -> None:
    base = StabilityParameters()
    forward = with_measures(base, ("passive_casters", "spring_preload"))
    reverse = with_measures(base, ("spring_preload", "passive_casters"))
    assert forward.traction_noise_nm == pytest.approx(reverse.traction_noise_nm)


def test_position_error_and_speed_include_lateral_motion() -> None:
    params = StabilityParameters()
    run = simulate_stability_case(
        params,
        scenario=TRANSLATION_SCENARIO,
        seed=0,
        sample_rate_hz=200.0,
    )
    metrics = evaluate_run(run, params)
    expected_error = math.hypot(run.state[-1, 0] - run.reference_x_m[-1], run.state[-1, 4]) * 1000.0
    expected_speed = np.max(np.linalg.norm(run.state[:, [1, 5]], axis=1))
    assert metrics.final_position_error_mm == pytest.approx(expected_error)
    assert metrics.max_speed_m_s == pytest.approx(expected_speed)


def test_translation_after_yaw_uses_new_forward_direction() -> None:
    params = replace(StabilityParameters(), traction_noise_nm=0.0, bump_torque_nm=0.0)
    run = simulate_stability_case(
        params,
        scenario=COMBINED_SCENARIO,
        seed=0,
        sample_rate_hz=200.0,
    )
    assert run.reference_x_m[-1] == pytest.approx(0.0)
    assert run.reference_y_m[-1] == pytest.approx(0.12)
    assert np.max(np.abs(run.torque_y_nm)) > 0.0
    assert np.max(np.abs(run.torque_x_nm)) == pytest.approx(0.0)


def test_open_loop_yaw_servo_cannot_correct_initial_head_yaw_error() -> None:
    rows = {}
    for feedback in ("open_loop_chassis", "ideal_head"):
        params = with_measures(
            replace(
                StabilityParameters(),
                yaw_servo_feedback=feedback,
                yaw_servo_angle_limit_rad=math.radians(90.0),
                initial_head_yaw_rad=math.radians(10.0),
            ),
            ("mast_yaw_servo",),
        )
        run = simulate_stability_case(
            params,
            scenario=COMBINED_SCENARIO,
            seed=0,
            sample_rate_hz=200.0,
        )
        rows[feedback] = evaluate_run(run, params)

    assert rows["open_loop_chassis"].final_abs_yaw_error_deg == pytest.approx(10.0)
    assert rows["ideal_head"].final_abs_yaw_error_deg < 0.1
    assert rows["open_loop_chassis"].head_detach_count == 0


def test_yaw_servo_feedback_mode_is_validated() -> None:
    with pytest.raises(ValueError, match="yaw_servo_feedback"):
        StabilityParameters(yaw_servo_feedback="camera")


def test_yaw_servo_angle_limit_matches_bringup_clamp_behavior() -> None:
    rows = {}
    for limit_deg in (60.0, 90.0):
        params = with_measures(
            replace(StabilityParameters(), yaw_servo_angle_limit_rad=math.radians(limit_deg)),
            ("mast_yaw_servo",),
        )
        run = simulate_stability_case(
            params,
            scenario=COMBINED_SCENARIO,
            seed=0,
            sample_rate_hz=200.0,
        )
        rows[limit_deg] = evaluate_run(run, params)

    assert rows[60.0].max_servo_angle_deg == pytest.approx(60.0)
    assert rows[60.0].final_abs_yaw_error_deg == pytest.approx(30.0)
    assert rows[60.0].head_detach_count == 0
    assert rows[90.0].final_abs_yaw_error_deg < 0.1


def test_yaw_servo_angle_limit_is_validated() -> None:
    with pytest.raises(ValueError, match="yaw_servo_angle_limit"):
        StabilityParameters(yaw_servo_angle_limit_rad=-0.1)
