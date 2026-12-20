from __future__ import annotations

import math
from dataclasses import replace

import numpy as np
import pytest

import simulation.drive3d.runtime as drive3d_runtime
from scripts.compare_closed_loop_braking import ActiveHoldAfterPolicy, ZeroHoldAfterPolicy
from simulation.drive3d.braking import DistanceSpeedBrakingConfig, DistanceSpeedBrakingController
from simulation.drive3d.config import DEFAULT_PARAMETERS
from simulation.drive3d.control import ControlObservation
from simulation.drive3d.runtime import Drive3DSimulator


def config(direction: float = 1.0) -> DistanceSpeedBrakingConfig:
    return DistanceSpeedBrakingConfig(
        operation_start_time_s=10.0,
        target_displacement_m=0.030,
        direction=direction,
        cruise_speed_m_s=0.026,
        braking_acceleration_m_s2=0.0267,
        arrival_tolerance_m=0.0005,
    )


def observation(
    x_m: float,
    vx_m_s: float,
    shell_x_m: float | None = None,
    pitch_rad: float = 0.0,
    roll_rad: float = 0.0,
    yaw_rate_rad_s: float = 0.0,
    pitch_rate_rad_s: float = 0.0,
) -> ControlObservation:
    return ControlObservation(
        estimated_x_m=x_m,
        estimated_vx_m_s=vx_m_s,
        estimated_pitch_rad=pitch_rad,
        reference_x_m=x_m,
        shell_x_m=x_m if shell_x_m is None else shell_x_m,
        shell_vx_m_s=vx_m_s,
        estimated_roll_rad=roll_rad,
        imu_yaw_rate_rad_s=yaw_rate_rad_s,
        imu_pitch_rate_rad_s=pitch_rate_rad_s,
    )


def test_distance_speed_profile_uses_estimated_remaining_distance_and_speed() -> None:
    controller = DistanceSpeedBrakingController(config())
    assert controller.command(9.995, observation(0.2, 0.0))[0] == pytest.approx(0.13)
    assert controller.command(10.0, observation(0.2, 0.0))[0] == pytest.approx(0.13)

    mid_cruise = controller.command(10.1, observation(0.222, 0.010))[0]
    assert mid_cruise == pytest.approx(0.10334, abs=1e-4)

    braking = controller.command(10.2, observation(0.220, 0.050))[0]
    assert braking < 0.0
    assert abs(braking) <= 0.13
    assert controller.metrics()["braking_uses_shell_ground_truth"] is False

    reverse = DistanceSpeedBrakingController(config(-1.0))
    reverse.command(10.0, observation(-0.2, 0.0))
    assert reverse.command(10.1, observation(-0.220, -0.050))[0] > 0.0


def test_distance_speed_brakes_fast_return_after_overshoot() -> None:
    controller = DistanceSpeedBrakingController(config())
    controller.command(10.0, observation(0.2, 0.0))
    assert controller.command(10.1, observation(0.231, -0.020))[0] > 0.0


def test_distance_speed_zeroes_arrival_in_both_directions() -> None:
    forward = DistanceSpeedBrakingController(config(1.0))
    assert forward.command(10.0, observation(0.2, 0.0))[0] == pytest.approx(0.13)
    assert forward.command(10.5, observation(0.2296, 0.001)) == (0.0, 0.0)
    assert forward.command(10.6, observation(0.230, 0.001)) == (0.0, 0.0)
    assert forward.metrics()["arrival_stop_command_time_s"] == pytest.approx(10.5)

    reverse = DistanceSpeedBrakingController(config(-1.0))
    assert reverse.command(10.0, observation(-0.2, 0.0))[0] == pytest.approx(-0.13)
    assert reverse.command(10.5, observation(-0.2296, -0.001)) == (0.0, 0.0)
    assert reverse.metrics()["arrival_estimated_remaining_mm"] == pytest.approx(0.4, abs=1e-5)


def test_distance_speed_does_not_zero_arrival_while_still_moving_fast() -> None:
    controller = DistanceSpeedBrakingController(config())
    assert controller.command(10.0, observation(0.2, 0.0))[0] == pytest.approx(0.13)
    assert controller.command(10.5, observation(0.2296, 0.006))[0] != 0.0
    assert controller.command(10.6, observation(0.23, 0.006))[0] < 0.0
    assert controller.metrics()["arrival_stop_command_time_s"] is None


def test_servo_mode_uses_position_error_and_velocity_damping_without_reset() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            terminal_mode="servo",
        )
    )
    controller.command(10.0, observation(0.2, 0.0))
    command = controller.command(10.1, observation(0.22, 0.010))[0]
    expected = (0.8 * 0.010 - 0.5 * 0.010) / 0.2
    assert command == pytest.approx(expected)
    assert command != 0.0


def test_servo_terminal_fades_reduce_gain_and_damping_near_target() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            terminal_mode="servo",
            servo_terminal_damping_fade_distance_m=0.005,
            servo_terminal_position_gain_scale=0.2,
            servo_terminal_gain_fade_distance_m=0.005,
        )
    )
    controller.command(10.0, observation(0.2, 0.0))
    command = controller.command(10.1, observation(0.226, 0.010))[0]
    remaining_m = 0.004
    fraction = remaining_m / 0.005
    gain_scale = 0.2 + (1.0 - 0.2) * fraction
    expected = (0.8 * gain_scale * remaining_m - 0.5 * fraction * 0.010) / 0.2
    assert command == pytest.approx(expected)


def test_servo_avoids_unrecorded_firmware_zero_deadband() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            terminal_mode="servo",
            servo_position_gain_per_s=0.01,
            servo_velocity_damping=0.0,
        )
    )
    controller.command(10.0, observation(0.2, 0.0))
    command = controller.command(10.1, observation(0.226, 0.010))[0]
    assert abs(command) == pytest.approx(0.001)
    assert controller.metrics()["zero_command_episode_count"] == 0


def test_lateral_roll_feedback_adds_direction_aware_yaw_command() -> None:
    base = config()
    forward = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(**{**base.__dict__, "lateral_roll_to_yaw_gain_dps_per_rad": 300.0})
    )
    first_command = forward.command(10.0, observation(0.2, 0.0, roll_rad=0.01))
    assert len(first_command) == 3
    assert first_command[2] == pytest.approx(0.0)
    forward_command = forward.command(10.1, observation(0.22, 0.0, roll_rad=0.03))
    assert len(forward_command) == 3
    assert forward_command[2] == pytest.approx(6.0)

    reverse_config = config(-1.0)
    reverse = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(**{**reverse_config.__dict__, "lateral_roll_to_yaw_gain_dps_per_rad": 300.0})
    )
    reverse.command(10.0, observation(-0.2, 0.0, roll_rad=-0.01))
    reverse_command = reverse.command(10.1, observation(-0.22, 0.0, roll_rad=-0.03))
    assert reverse_command[2] == pytest.approx(6.0)

    damped_config = config()
    damped = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            **{
                **damped_config.__dict__,
                "lateral_roll_to_yaw_gain_dps_per_rad": 300.0,
                "lateral_yaw_rate_damping": 0.5,
            }
        )
    )
    damped.command(10.0, observation(0.2, 0.0, roll_rad=0.01))
    damped_command = damped.command(10.1, observation(0.22, 0.0, roll_rad=0.03, yaw_rate_rad_s=math.radians(4.0)))
    integrated_yaw = math.radians(4.0) * 0.1
    expected_yaw = 300.0 * math.cos(integrated_yaw) * 0.02 - 0.5 * 4.0
    assert damped_command[2] == pytest.approx(expected_yaw)


def test_yaw_rate_damping_works_without_roll_feedback_gain() -> None:
    base = config()
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(**{**base.__dict__, "lateral_yaw_rate_damping": 0.5})
    )
    controller.command(10.0, observation(0.2, 0.0))
    command = controller.command(10.1, observation(0.22, 0.0, yaw_rate_rad_s=math.radians(4.0)))
    assert len(command) == 3
    assert command[2] == pytest.approx(-2.0)


def test_lateral_feedback_rotates_tilt_by_integrated_yaw() -> None:
    base = config()
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(**{**base.__dict__, "lateral_roll_to_yaw_gain_dps_per_rad": 300.0})
    )
    yaw_rate = math.radians(30.0)
    controller.command(10.0, observation(0.2, 0.0, pitch_rad=0.0, roll_rad=0.0))
    command = controller.command(
        10.1,
        observation(0.22, 0.0, pitch_rad=0.02, roll_rad=0.02, yaw_rate_rad_s=yaw_rate),
    )
    integrated_yaw = yaw_rate * 0.1
    lateral_tilt = math.cos(integrated_yaw) * 0.02 - math.sin(integrated_yaw) * 0.02
    assert command[2] == pytest.approx(300.0 * lateral_tilt)


def test_lateral_feedback_fades_near_the_target() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            terminal_mode="servo",
            lateral_roll_to_yaw_gain_dps_per_rad=300.0,
            lateral_terminal_fade_distance_m=0.005,
        )
    )
    controller.command(10.0, observation(0.2, 0.0, roll_rad=0.0))
    far = controller.command(10.1, observation(0.20, 0.0, roll_rad=0.02))
    near = controller.command(10.2, observation(0.226, 0.0, roll_rad=0.02))
    assert far[2] == pytest.approx(300.0 * 0.02)
    assert near[2] == pytest.approx(300.0 * 0.02 * 0.004 / 0.005)


def test_servo_terminal_gyro_velocity_blends_near_target() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            terminal_mode="servo",
            servo_terminal_damping_fade_distance_m=0.005,
            servo_terminal_gyro_velocity_coefficient_m_per_rad=0.025,
        )
    )
    controller.command(10.0, observation(0.2, 0.0))
    command = controller.command(10.1, observation(0.226, 0.010, pitch_rate_rad_s=0.1))[0]
    remaining_m = 0.004
    fraction = remaining_m / 0.005
    gyro_fraction = 1.0 - fraction
    filter_dt = 0.1
    filter_tau = 0.01
    filtered_pitch_rate = 0.1 * filter_dt / (filter_tau + filter_dt)
    damping_speed = fraction * 0.010 + gyro_fraction * 0.025 * filtered_pitch_rate
    expected = (0.8 * remaining_m - 0.5 * damping_speed) / 0.2
    if abs(expected) < 0.001:
        expected = math.copysign(0.001, expected)
    assert command == pytest.approx(expected)


def test_servo_zero_requires_a_sustained_low_speed_window() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            terminal_mode="servo",
            servo_zero_speed_confirmation_window_s=0.3,
        )
    )
    controller.command(10.0, observation(0.2, 0.010))
    assert controller.command(10.4, observation(0.2296, 0.0)) != (0.0, 0.0)
    assert controller.command(10.7, observation(0.2296, 0.0)) == (0.0, 0.0)


def test_servo_zero_speed_timer_resets_when_fast_outside_the_target_band() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            terminal_mode="servo",
            servo_zero_speed_confirmation_window_s=0.3,
        )
    )
    controller.command(10.0, observation(0.2000, 0.0))
    controller.command(10.25, observation(0.2200, 0.010))
    assert controller.command(10.4, observation(0.2296, 0.0)) != (0.0, 0.0)
    assert controller.command(10.7, observation(0.2296, 0.0)) == (0.0, 0.0)


def test_servo_zero_speed_timer_counts_low_speed_before_entering_the_target_band() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            terminal_mode="servo",
            servo_zero_speed_confirmation_window_s=0.3,
        )
    )
    controller.command(10.0, observation(0.2000, 0.0))
    controller.command(10.2, observation(0.2200, 0.0))
    assert controller.command(10.35, observation(0.2296, 0.0)) == (0.0, 0.0)


def test_servo_zero_confirmation_does_not_require_sample_exactly_at_window_start() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            terminal_mode="servo",
            servo_zero_speed_confirmation_window_s=0.302,
        )
    )
    controller.command(10.0, observation(0.2, 0.010))
    assert controller.command(10.305, observation(0.2296, 0.0)) != (0.0, 0.0)
    assert controller.command(10.605, observation(0.2296, 0.0)) != (0.0, 0.0)
    assert controller.command(10.610, observation(0.2296, 0.0)) == (0.0, 0.0)


def test_servo_zero_hold_latches_only_for_the_configured_duration() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            terminal_mode="servo",
            servo_zero_hold_duration_s=0.5,
        )
    )
    controller.command(10.0, observation(0.2, 0.0))
    assert controller.command(10.1, observation(0.2296, 0.0)) == (0.0, 0.0)
    assert controller.command(10.4, observation(0.2296, 0.010)) == (0.0, 0.0)
    assert controller.command(10.7, observation(0.2296, 0.010)) != (0.0, 0.0)


def test_zero_hold_after_policy_switches_to_zero_at_the_configured_time() -> None:
    controller = DistanceSpeedBrakingController(config())
    policy = ZeroHoldAfterPolicy(controller, 18.5)
    assert policy.command(10.0, observation(0.2, 0.0)) != (0.0, 0.0, 0.0)
    assert policy.command(18.5, observation(0.2, 0.0)) == (0.0, 0.0, 0.0)


def test_active_hold_after_policy_retargets_the_servo_to_the_current_position() -> None:
    controller = DistanceSpeedBrakingController(config())
    policy = ActiveHoldAfterPolicy(controller, 18.5)
    policy.command(10.0, observation(0.2, 0.0))
    assert controller.metrics()["hold_target_displacement_mm"] is None
    policy.command(18.5, observation(0.2, 0.0))
    assert controller.metrics()["hold_target_displacement_mm"] == 0.0


def test_servo_stall_hold_retargets_after_position_progress_stalls() -> None:
    cfg = replace(
        config(),
        terminal_mode="servo",
        servo_position_gain_per_s=2.0,
        servo_stall_hold_progress_tolerance_m=0.0002,
        servo_stall_hold_window_s=0.101,
    )
    controller = DistanceSpeedBrakingController(cfg)
    for step in range(25):
        controller.command(10.0 + step * 0.005, observation(0.2, 0.0))
    assert controller.metrics()["stall_hold_time_s"] is not None
    assert controller.metrics()["hold_target_displacement_mm"] is not None


def test_stall_pitch_only_position_uses_terminal_pitch_delta_and_ignores_encoder_drift() -> None:
    controller = DistanceSpeedBrakingController(
        replace(
            config(),
            terminal_mode="servo",
            signal_source="pitch_encoder_fusion",
            servo_stall_hold_progress_tolerance_m=0.0002,
            servo_stall_hold_window_s=0.101,
            servo_stall_pitch_only_position=True,
        )
    )
    for step in range(25):
        controller.command(10.0 + step * 0.005, observation(0.2, 0.0, pitch_rad=0.0))
    assert controller.metrics()["stall_hold_time_s"] is not None
    controller.command(10.2, observation(0.2, 0.0, pitch_rad=0.01))
    pitch_only = controller.metrics()["controller_final_directed_displacement_mm"]
    assert pitch_only == pytest.approx(0.75, abs=1e-6)
    controller.command(10.205, observation(0.21, 0.0, pitch_rad=0.01))
    assert controller.metrics()["controller_final_directed_displacement_mm"] == pytest.approx(pitch_only, abs=1e-6)


def test_active_hold_waits_for_the_first_position_sample() -> None:
    controller = DistanceSpeedBrakingController(replace(config(), terminal_mode="servo", servo_position_gain_per_s=2.0))
    policy = ActiveHoldAfterPolicy(controller, 10.0)
    policy.command(10.0, observation(0.2, 0.0))
    policy.command(10.005, observation(0.2, 0.0))
    assert controller.metrics()["hold_target_displacement_mm"] is not None


def test_servo_active_hold_does_not_zero_even_inside_the_arrival_band() -> None:
    controller = DistanceSpeedBrakingController(replace(config(), terminal_mode="servo", servo_position_gain_per_s=2.0))
    controller.command(10.0, observation(0.2, 0.0))
    controller.hold_target_here()
    command = controller.command(10.005, observation(0.2, 0.0))
    assert command != (0.0, 0.0)
    assert controller.metrics()["zero_command_episode_count"] == 0


def test_reference_aware_mode_reverses_reference_when_position_error_is_saturated() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            terminal_mode="reference_aware",
        )
    )
    initial = observation(0.2, 0.0)
    command = controller.command(10.0, initial)
    assert command[0] == pytest.approx(0.13)

    saturated = observation(0.2, 0.0)
    object.__setattr__(saturated, "reference_x_m", 0.21)
    assert controller.command(10.1, saturated)[0] < 0.0
    assert controller.metrics()["max_abs_reference_gap_mm"] == pytest.approx(10.0)


def test_reference_aware_mode_zeroes_only_when_gap_and_speed_are_small() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            terminal_mode="reference_aware",
        )
    )
    controller.command(10.0, observation(0.2, 0.0))
    large_gap = observation(0.23, 0.0)
    object.__setattr__(large_gap, "reference_x_m", 0.33)
    assert controller.command(10.1, large_gap)[0] != 0.0
    close = observation(0.23, 0.0)
    object.__setattr__(close, "reference_x_m", 0.2302)
    assert controller.command(10.2, close) == (0.0, 0.0)


def test_trigger_hold_zeroes_once_predicted_stop_reaches_target() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            terminal_mode="trigger_hold",
        )
    )
    assert controller.command(10.0, observation(0.2, 0.0))[0] == pytest.approx(0.13)
    assert controller.command(10.1, observation(0.229, 0.0))[0] == pytest.approx(0.13)
    assert controller.command(10.2, observation(0.2295, 0.0)) == (0.0, 0.0)
    assert controller.command(10.3, observation(0.227, 0.0)) == (0.0, 0.0)
    assert controller.metrics()["zero_command_episode_count"] == 1


def test_pitch_encoder_fusion_uses_real_signal_attitude_to_detect_arrival() -> None:
    controller = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            signal_source="pitch_encoder_fusion",
        )
    )
    assert controller.command(10.0, observation(0.2, 0.0, pitch_rad=0.02))[0] == pytest.approx(0.13)

    pitch_rise_rad = 0.030 / (0.831 * 0.075)
    command = (1.0, 0.0)
    for step in range(1, 161):
        time_s = 10.0 + step * 0.1
        fraction = min(1.0, (time_s - 10.0) / 16.0)
        command = controller.command(time_s, observation(0.2, 0.0, pitch_rad=0.02 + fraction * pitch_rise_rad))
    assert command == (0.0, 0.0)
    assert controller.metrics()["braking_signal_source"] == "pitch_encoder_fusion"
    assert controller.metrics()["arrival_stop_command_time_s"] == pytest.approx(25.8)


def test_distance_speed_config_rejects_invalid_values() -> None:
    with pytest.raises(ValueError, match="target_displacement"):
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.0,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
        )


def test_runtime_policy_commands_are_sent_only_when_changed(monkeypatch: pytest.MonkeyPatch) -> None:
    velocity_calls = []
    velocity_yaw_calls = []

    class FakeBridge:
        def __init__(self, **_kwargs: object) -> None:
            pass

        def __enter__(self) -> FakeBridge:
            return self

        def __exit__(self, *_args: object) -> None:
            pass

        def reset(self) -> None:
            pass

        def set_velocity(self, x: float, y: float) -> None:
            velocity_calls.append((x, y))

        def set_velocity_yaw(self, x: float, y: float, yaw_rate_dps: float) -> None:
            velocity_yaw_calls.append((x, y, yaw_rate_dps))

        def update(self, *_args: object) -> np.ndarray:
            return np.zeros(27, dtype=np.float32)

    class Policy:
        def command(self, time_s: float, _observation: ControlObservation | None) -> tuple[float, float]:
            return (0.5, 0.0) if time_s < 0.1 else (0.0, 0.0, 10.0)

        def metrics(self) -> dict[str, object]:
            return {"braking_mode": "test"}

    monkeypatch.setattr(drive3d_runtime, "BodyControllerBridge", FakeBridge)
    params = DEFAULT_PARAMETERS.with_overrides(
        drive_layout="differential2",
        traction_effectiveness=0.0,
        inner_bead_count=64,
        settle_time_s=0.0,
    )
    simulator = Drive3DSimulator(params, seed=0)
    log, metrics = simulator.run(0.2, velocity_command_policy=Policy())

    assert set(log.arrays()) >= {"estimated_xy_m", "estimated_velocity_xy_m_s"}
    assert velocity_calls == [(0.5, 0.0)]
    assert velocity_yaw_calls == [(0.0, 0.0, 10.0)]
    assert metrics["braking_mode"] == "test"


def test_target_errors_separate_shell_truth_from_encoder_odometry() -> None:
    from scripts.compare_closed_loop_braking import target_errors

    arrays = {
        "time_s": np.array([9.9, 10.0, 11.0]),
        "shell_xyz_m": np.array([
            [0.100, 0.010, 0.0],
            [0.101, 0.010, 0.0],
            [0.131, 0.012, 0.0],
        ]),
        "estimated_xy_m": np.array([
            [0.050, 0.000],
            [0.051, 0.000],
            [0.071, 0.001],
        ]),
        "head_detached": np.array([False, False, False]),
    }
    result = target_errors(arrays, 10.0, 1.0, 30.0)
    assert result["ground_truth_final_target_error_mm"] == pytest.approx(2.0)
    assert result["encoder_final_target_error_mm"] == pytest.approx(10.0499, abs=1e-3)


def test_markdown_report_preserves_zero_error() -> None:
    from scripts.compare_closed_loop_braking import markdown_report

    report = markdown_report(
        [
            {
                "environment": {"key": "unit"},
                "braking_mode": "distance_speed",
                "direction": "forward",
                "stop_time_used_for_metrics_s": 11.0,
                "metrics": {
                    "head_retained": True,
                    "ground_truth_final_target_error_mm": 0.0,
                    "encoder_final_target_error_mm": 0.0,
                    "path_after_stop_while_attached_mm": 0.0,
                    "final_speed_while_attached_m_s": 0.0,
                    "final_net_speed_mm_s": 0.0,
                },
            }
        ]
    )
    assert "| unit | distance_speed | forward | yes | 11.00 | 0.0 | 0.0 |" in report
    assert "| 0.0 | 0.00 | n/a |" in report
    assert "nan" not in report


def test_distance_speed_recovers_when_odometry_drifts_back_outside_tolerance() -> None:
    controller = DistanceSpeedBrakingController(config())
    assert controller.command(10.0, observation(0.2, 0.0))[0] == pytest.approx(0.13)
    assert controller.command(10.5, observation(0.2296, 0.0)) == (0.0, 0.0)
    recovery = controller.command(10.6, observation(0.220, -0.001))[0]
    assert 0.0 < recovery < 0.5

    overshoot = DistanceSpeedBrakingController(config())
    assert overshoot.command(10.0, observation(0.2, 0.0))[0] == pytest.approx(0.13)
    correction = overshoot.command(10.6, observation(0.232, 0.0))[0]
    assert correction < 0.0


def test_shell_ground_truth_source_is_explicitly_diagnostic() -> None:
    diagnostic = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=10.0,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=0.026,
            braking_acceleration_m_s2=0.0267,
            signal_source="shell_ground_truth",
        )
    )
    assert diagnostic.command(10.0, observation(0.0, 0.0, shell_x_m=0.0))[0] == pytest.approx(0.13)
    assert diagnostic.command(10.1, observation(0.0, 0.0, shell_x_m=0.0296)) == (0.0, 0.0)
    assert diagnostic.metrics()["braking_uses_shell_ground_truth"] is True
    assert diagnostic.metrics()["braking_signal_source"] == "shell_ground_truth"


def test_target_errors_include_position_at_head_loss() -> None:
    from scripts.compare_closed_loop_braking import target_errors

    arrays = {
        "time_s": np.array([9.9, 10.0, 11.0, 12.0]),
        "shell_xyz_m": np.array([
            [0.0, 0.0, 0.0],
            [0.0, 0.0, 0.0],
            [0.020, 0.002, 0.0],
            [0.050, 0.000, 0.0],
        ]),
        "estimated_xy_m": np.array([
            [0.0, 0.0],
            [0.0, 0.0],
            [0.018, 0.0],
            [0.040, 0.0],
        ]),
        "head_detached": np.array([False, False, False, True]),
    }
    result = target_errors(arrays, 10.0, 1.0, 30.0)
    assert result["ground_truth_target_error_at_head_loss_mm"] == pytest.approx(10.198, abs=1e-3)
    assert result["encoder_target_error_at_head_loss_mm"] == pytest.approx(12.0)


def test_target_errors_use_actual_position_when_head_detaches_before_operation_start() -> None:
    from scripts.compare_closed_loop_braking import target_errors

    arrays = {
        "time_s": np.array([9.9, 10.0, 11.0]),
        "shell_xyz_m": np.array([
            [0.012, 0.000, 0.0],
            [0.014, 0.000, 0.0],
            [0.020, 0.000, 0.0],
        ]),
        "estimated_xy_m": np.array([
            [0.010, 0.000],
            [0.012, 0.000],
            [0.018, 0.000],
        ]),
        "head_detached": np.array([False, True, True]),
    }
    result = target_errors(arrays, 10.0, 1.0, 30.0)
    assert result["ground_truth_target_error_at_head_loss_mm"] == pytest.approx(32.0)
    assert result["encoder_target_error_at_head_loss_mm"] == pytest.approx(32.0)


def test_summary_labels_optimizer_success_as_legacy_stop_command() -> None:
    from scripts.compare_closed_loop_braking import summarize

    row = {
        "environment": {"key": "unit"},
        "braking_mode": "fixed_time",
        "legacy_stop_command_success": True,
        "arrival_commanded": True,
        "metrics": {
            "head_retained": True,
            "path_after_stop_while_attached_mm": 10.0,
            "ground_truth_final_target_error_mm": 20.0,
            "encoder_final_target_error_mm": 20.0,
        },
    }
    result = summarize([row])["unit/fixed_time"]
    assert result["legacy_stop_command_success_count"] == 1
    assert "strict_success_count" not in result


def test_servo_hold_at_first_observation_retargets_to_the_first_observed_position() -> None:
    controller = DistanceSpeedBrakingController(
        replace(
            config(),
            terminal_mode="servo",
            arrival_tolerance_m=0.0,
            servo_position_gain_per_s=2.0,
            servo_hold_at_first_observation=True,
        )
    )

    assert controller.command(10.0, observation(0.2, 0.0))[0] == pytest.approx(0.001)
    assert controller.metrics()["hold_target_displacement_mm"] == pytest.approx(0.0)
    assert controller.command(10.005, observation(0.201, 0.0))[0] == pytest.approx(-0.01)


def test_servo_hold_at_first_observation_requires_servo_mode() -> None:
    with pytest.raises(ValueError, match="requires servo terminal mode"):
        replace(config(), servo_hold_at_first_observation=True)
