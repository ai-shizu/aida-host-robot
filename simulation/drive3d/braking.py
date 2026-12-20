"""Distance-and-speed braking supervision for drive3d target-motion trials."""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from .control import ControlObservation


@dataclass(frozen=True)
class DistanceSpeedBrakingConfig:
    """Configuration for distance-and-speed target approach."""

    operation_start_time_s: float
    target_displacement_m: float
    direction: float
    cruise_speed_m_s: float
    braking_acceleration_m_s2: float
    arrival_tolerance_m: float = 0.0005
    signal_source: str = "encoder_odometry"
    normalized_command_full_scale_speed_m_s: float = 0.2
    fusion_encoder_position_coefficient: float = 0.8005
    fusion_pitch_position_coefficient: float = 0.831
    fusion_sphere_radius_m: float = 0.075
    fusion_velocity_time_constant_s: float = 0.15
    terminal_mode: str = "continuous_profile"
    reference_gap_target_m: float = 0.0005
    reference_gap_time_constant_s: float = 0.2
    zero_reference_gap_tolerance_m: float = 0.001
    zero_speed_tolerance_m_s: float = 0.002
    servo_zero_hold_duration_s: float = 0.0
    servo_zero_speed_confirmation_window_s: float = 0.0
    servo_stall_hold_progress_tolerance_m: float = 0.0
    servo_stall_hold_window_s: float = 2.0
    servo_stall_pitch_only_position: bool = False
    servo_hold_at_first_observation: bool = False
    servo_position_gain_per_s: float = 0.8
    servo_velocity_damping: float = 0.5
    servo_terminal_damping_fade_distance_m: float = 0.0
    servo_terminal_position_gain_scale: float = 1.0
    servo_terminal_gain_fade_distance_m: float = 0.0
    lateral_roll_to_yaw_gain_dps_per_rad: float = 0.0
    lateral_yaw_rate_damping: float = 0.0
    lateral_max_yaw_rate_dps: float = 15.0
    lateral_terminal_fade_distance_m: float = 0.0
    servo_terminal_gyro_velocity_coefficient_m_per_rad: float = 0.0
    servo_terminal_gyro_rate_time_constant_s: float = 0.01
    firmware_zero_normalized_command_threshold: float = 0.001

    def __post_init__(self) -> None:
        if self.operation_start_time_s < 0.0:
            raise ValueError("operation_start_time_s must be non-negative")
        if self.target_displacement_m <= 0.0:
            raise ValueError("target_displacement_m must be positive")
        if abs(self.direction) != 1.0:
            raise ValueError("direction must be +/-1")
        if self.cruise_speed_m_s <= 0.0:
            raise ValueError("cruise_speed_m_s must be positive")
        if self.braking_acceleration_m_s2 <= 0.0:
            raise ValueError("braking_acceleration_m_s2 must be positive")
        if self.arrival_tolerance_m < 0.0:
            raise ValueError("arrival_tolerance_m must be non-negative")
        if self.signal_source not in {"encoder_odometry", "shell_ground_truth", "pitch_encoder_fusion"}:
            raise ValueError("signal_source must be encoder_odometry, shell_ground_truth, or pitch_encoder_fusion")
        if self.fusion_sphere_radius_m <= 0.0:
            raise ValueError("fusion_sphere_radius_m must be positive")
        if self.fusion_velocity_time_constant_s < 0.0:
            raise ValueError("fusion_velocity_time_constant_s must be non-negative")
        if self.terminal_mode not in {"continuous_profile", "trigger_hold", "reference_aware", "servo"}:
            raise ValueError("terminal_mode must be continuous_profile, trigger_hold, reference_aware, or servo")
        if self.servo_position_gain_per_s <= 0.0:
            raise ValueError("servo_position_gain_per_s must be positive")
        if self.servo_velocity_damping < 0.0:
            raise ValueError("servo_velocity_damping must be non-negative")
        if self.servo_terminal_damping_fade_distance_m < 0.0:
            raise ValueError("servo_terminal_damping_fade_distance_m must be non-negative")
        if self.servo_terminal_position_gain_scale < 0.0:
            raise ValueError("servo_terminal_position_gain_scale must be non-negative")
        if self.servo_terminal_gain_fade_distance_m < 0.0:
            raise ValueError("servo_terminal_gain_fade_distance_m must be non-negative")
        if self.lateral_yaw_rate_damping < 0.0:
            raise ValueError("lateral_yaw_rate_damping must be non-negative")
        if self.lateral_max_yaw_rate_dps <= 0.0:
            raise ValueError("lateral_max_yaw_rate_dps must be positive")
        if self.servo_terminal_gyro_velocity_coefficient_m_per_rad < 0.0:
            raise ValueError("servo_terminal_gyro_velocity_coefficient_m_per_rad must be non-negative")
        if self.servo_terminal_gyro_rate_time_constant_s < 0.0:
            raise ValueError("servo_terminal_gyro_rate_time_constant_s must be non-negative")
        if self.firmware_zero_normalized_command_threshold <= 0.0:
            raise ValueError("firmware_zero_normalized_command_threshold must be positive")
        if self.reference_gap_time_constant_s <= 0.0:
            raise ValueError("reference_gap_time_constant_s must be positive")
        if self.zero_reference_gap_tolerance_m < 0.0:
            raise ValueError("zero_reference_gap_tolerance_m must be non-negative")
        if self.zero_speed_tolerance_m_s < 0.0:
            raise ValueError("zero_speed_tolerance_m_s must be non-negative")
        if self.servo_zero_hold_duration_s < 0.0:
            raise ValueError("servo_zero_hold_duration_s must be non-negative")
        if self.servo_zero_speed_confirmation_window_s < 0.0:
            raise ValueError("servo_zero_speed_confirmation_window_s must be non-negative")
        if self.servo_stall_hold_progress_tolerance_m < 0.0:
            raise ValueError("servo_stall_hold_progress_tolerance_m must be non-negative")
        if self.servo_stall_hold_window_s <= 0.0:
            raise ValueError("servo_stall_hold_window_s must be positive")
        if self.servo_stall_pitch_only_position and self.signal_source != "pitch_encoder_fusion":
            raise ValueError("servo_stall_pitch_only_position requires pitch_encoder_fusion")
        if self.servo_hold_at_first_observation and self.terminal_mode != "servo":
            raise ValueError("servo_hold_at_first_observation requires servo terminal mode")
        if self.normalized_command_full_scale_speed_m_s <= 0.0:
            raise ValueError("normalized_command_full_scale_speed_m_s must be positive")


class DistanceSpeedBrakingController:
    """Closed-loop target approach using remaining distance and speed.

    The production inputs are the body controller's reference position, encoder
    odometry, and attitude estimate (bridge outputs 8, 12, 14, and 19), not the
    simulator's shell pose.  The output is
    the same normalized x velocity command a higher-level robot behavior can
    send on the real machine.
    """

    def __init__(self, config: DistanceSpeedBrakingConfig) -> None:
        self.config = config
        self._origin_x_m: float | None = None
        self._arrival_time_s: float | None = None
        self._arrival_estimated_remaining_m: float | None = None
        self._arrival_estimated_speed_m_s: float | None = None
        self._max_profile_speed_m_s = 0.0
        self._zero_command_count = 0
        self._last_command_zero = False
        self._fusion_encoder_origin_m: float | None = None
        self._fusion_pitch_origin_rad: float | None = None
        self._fusion_last_time_s: float | None = None
        self._fusion_last_x_m = 0.0
        self._fusion_velocity_m_s = 0.0
        self._roll_origin_rad: float | None = None
        self._pitch_origin_rad: float | None = None
        self._filtered_pitch_rate_rad_s = 0.0
        self._last_filter_time_s: float | None = None
        self._integrated_yaw_rad = 0.0
        self._max_abs_reference_gap_m = 0.0
        self._final_abs_reference_gap_m: float | None = None
        self._last_directed_displacement_m: float | None = None
        self._last_directed_speed_m_s: float | None = None
        self._low_speed_since_s: float | None = None
        self._hold_target_displacement_m: float | None = None
        self._stall_samples: deque[tuple[float, float]] = deque()
        self._stall_hold_time_s: float | None = None
        self._stall_pitch_only_base_measured_x_m: float | None = None
        self._stall_pitch_only_base_pitch_rad: float | None = None

    def _cruise_command(self) -> tuple[float, float]:
        cruise_command = min(1.0, self.config.cruise_speed_m_s / self.config.normalized_command_full_scale_speed_m_s)
        return (self.config.direction * cruise_command, 0.0)

    def _with_lateral_yaw(
        self,
        command: tuple[float, float],
        observation: ControlObservation,
        yaw_scale: float = 1.0,
    ) -> tuple[float, ...]:
        if (
            self.config.lateral_roll_to_yaw_gain_dps_per_rad == 0.0
            and self.config.lateral_yaw_rate_damping == 0.0
        ) or self._roll_origin_rad is None:
            return command
        roll_delta_rad = observation.estimated_roll_rad - self._roll_origin_rad
        pitch_delta_rad = observation.estimated_pitch_rad - (
            self._pitch_origin_rad if self._pitch_origin_rad is not None else observation.estimated_pitch_rad
        )
        lateral_tilt_rad = (
            math.cos(self._integrated_yaw_rad) * roll_delta_rad
            - math.sin(self._integrated_yaw_rad) * pitch_delta_rad
        )
        measured_yaw_rate_dps = math.degrees(observation.imu_yaw_rate_rad_s)
        yaw_rate_dps = (
            self.config.direction * self.config.lateral_roll_to_yaw_gain_dps_per_rad * lateral_tilt_rad
            - self.config.lateral_yaw_rate_damping * measured_yaw_rate_dps
        )
        yaw_rate_dps = max(
            -self.config.lateral_max_yaw_rate_dps,
            min(self.config.lateral_max_yaw_rate_dps, yaw_rate_dps),
        ) * yaw_scale
        return (*command, yaw_rate_dps)

    def _update_low_speed_timer(self, time_s: float) -> None:
        speed_m_s = abs(self._last_directed_speed_m_s or 0.0)
        if speed_m_s > self.config.zero_speed_tolerance_m_s:
            self._low_speed_since_s = None
        elif self._low_speed_since_s is None:
            self._low_speed_since_s = float(time_s)

    def _zero_speed_confirmed(self, time_s: float) -> bool:
        speed_m_s = abs(self._last_directed_speed_m_s or 0.0)
        if speed_m_s > self.config.zero_speed_tolerance_m_s or self._low_speed_since_s is None:
            return False
        return (
            time_s - self._low_speed_since_s
            >= self.config.servo_zero_speed_confirmation_window_s - 1e-9
        )

    def hold_target_here(self) -> bool:
        if self._last_directed_displacement_m is None:
            return False
        self._hold_target_displacement_m = self._last_directed_displacement_m
        return True

    def _update_stall_response(
        self,
        time_s: float,
        directed_displacement_m: float,
        measured_x_m: float,
        pitch_rad: float,
    ) -> None:
        if (
            self.config.servo_stall_hold_progress_tolerance_m == 0.0
            or self._hold_target_displacement_m is not None
            or self._stall_pitch_only_base_measured_x_m is not None
        ):
            return
        self._stall_samples.append((float(time_s), float(directed_displacement_m)))
        window_s = self.config.servo_stall_hold_window_s
        oldest_time_s, oldest_displacement_m = self._stall_samples[0]
        if (
            time_s - oldest_time_s >= window_s - 1e-9
            and abs(directed_displacement_m - oldest_displacement_m) <= self.config.servo_stall_hold_progress_tolerance_m
        ):
            if self.config.servo_stall_pitch_only_position:
                self._stall_pitch_only_base_measured_x_m = float(measured_x_m)
                self._stall_pitch_only_base_pitch_rad = float(pitch_rad)
            else:
                self.hold_target_here()
            self._stall_hold_time_s = float(time_s)
            return
        while self._stall_samples and time_s - self._stall_samples[0][0] > window_s:
            self._stall_samples.popleft()

    def command(self, time_s: float, observation: ControlObservation | None) -> tuple[float, ...]:
        if time_s < self.config.operation_start_time_s or observation is None:
            return self._cruise_command()

        if self.config.signal_source == "shell_ground_truth":
            measured_x_m = observation.shell_x_m
            measured_vx_m_s = observation.shell_vx_m_s
        elif self.config.signal_source == "pitch_encoder_fusion":
            if self._fusion_encoder_origin_m is None:
                self._fusion_encoder_origin_m = observation.estimated_x_m
                self._fusion_pitch_origin_rad = observation.estimated_pitch_rad
                self._fusion_last_time_s = float(time_s)
                self._fusion_last_x_m = 0.0
            encoder_delta_m = observation.estimated_x_m - self._fusion_encoder_origin_m
            pitch_delta_rad = observation.estimated_pitch_rad - self._fusion_pitch_origin_rad
            # The attitude estimator's pitch sign is opposite the simulator's shell-tilt
            # convention; the positive coefficient below is empirical, not a geometry constant.
            measured_x_m = (
                self.config.fusion_encoder_position_coefficient * encoder_delta_m
                + self.config.fusion_pitch_position_coefficient * self.config.fusion_sphere_radius_m * pitch_delta_rad
            )
            if self._stall_pitch_only_base_measured_x_m is not None:
                measured_x_m = self._stall_pitch_only_base_measured_x_m + self.config.fusion_sphere_radius_m * (
                    observation.estimated_pitch_rad - (self._stall_pitch_only_base_pitch_rad or 0.0)
                )
            if self._fusion_last_time_s is not None and time_s > self._fusion_last_time_s:
                dt_s = time_s - self._fusion_last_time_s
                raw_velocity_m_s = (measured_x_m - self._fusion_last_x_m) / dt_s
                if self.config.fusion_velocity_time_constant_s == 0.0:
                    self._fusion_velocity_m_s = raw_velocity_m_s
                else:
                    blend = dt_s / (self.config.fusion_velocity_time_constant_s + dt_s)
                    self._fusion_velocity_m_s += blend * (raw_velocity_m_s - self._fusion_velocity_m_s)
            self._fusion_last_time_s = float(time_s)
            self._fusion_last_x_m = measured_x_m
            measured_vx_m_s = self._fusion_velocity_m_s
        else:
            measured_x_m = observation.estimated_x_m
            measured_vx_m_s = observation.estimated_vx_m_s
        if self._origin_x_m is None:
            self._origin_x_m = measured_x_m
        if self._roll_origin_rad is None:
            self._roll_origin_rad = observation.estimated_roll_rad
        if self._pitch_origin_rad is None:
            self._pitch_origin_rad = observation.estimated_pitch_rad
        if self._last_filter_time_s is not None and time_s > self._last_filter_time_s:
            self._integrated_yaw_rad += observation.imu_yaw_rate_rad_s * (time_s - self._last_filter_time_s)
            filter_dt_s = time_s - self._last_filter_time_s
            if self.config.servo_terminal_gyro_rate_time_constant_s == 0.0:
                self._filtered_pitch_rate_rad_s = observation.imu_pitch_rate_rad_s
            else:
                rate_blend = filter_dt_s / (self.config.servo_terminal_gyro_rate_time_constant_s + filter_dt_s)
                self._filtered_pitch_rate_rad_s += rate_blend * (
                    observation.imu_pitch_rate_rad_s - self._filtered_pitch_rate_rad_s
                )
        self._last_filter_time_s = float(time_s)

        directed_displacement_m = self.config.direction * (measured_x_m - self._origin_x_m)
        directed_speed_m_s = self.config.direction * measured_vx_m_s
        self._last_directed_displacement_m = float(directed_displacement_m)
        self._last_directed_speed_m_s = float(directed_speed_m_s)
        if self.config.servo_hold_at_first_observation and self._hold_target_displacement_m is None:
            self._hold_target_displacement_m = float(directed_displacement_m)
        self._update_low_speed_timer(float(time_s))
        self._update_stall_response(float(time_s), directed_displacement_m, measured_x_m, observation.estimated_pitch_rad)
        directed_reference_gap_m = self.config.direction * (observation.reference_x_m - observation.estimated_x_m)
        self._max_abs_reference_gap_m = max(self._max_abs_reference_gap_m, abs(directed_reference_gap_m))
        self._final_abs_reference_gap_m = abs(directed_reference_gap_m)
        target_displacement_m = (
            self.config.target_displacement_m
            if self._hold_target_displacement_m is None
            else self._hold_target_displacement_m
        )
        remaining_m = target_displacement_m - directed_displacement_m

        if self.config.terminal_mode == "servo":
            lateral_yaw_scale = 1.0
            if self.config.lateral_terminal_fade_distance_m > 0.0:
                lateral_yaw_scale = min(1.0, abs(remaining_m) / self.config.lateral_terminal_fade_distance_m)
            if (
                self._arrival_time_s is not None
                and time_s < self._arrival_time_s + self.config.servo_zero_hold_duration_s
            ):
                self._last_command_zero = True
                return self._with_lateral_yaw((0.0, 0.0), observation, lateral_yaw_scale)
            position_gain_scale = 1.0
            if self.config.servo_terminal_gain_fade_distance_m > 0.0:
                gain_fraction = min(1.0, abs(remaining_m) / self.config.servo_terminal_gain_fade_distance_m)
                position_gain_scale = self.config.servo_terminal_position_gain_scale + (
                    1.0 - self.config.servo_terminal_position_gain_scale
                ) * gain_fraction
            damping_scale = 1.0
            if self.config.servo_terminal_damping_fade_distance_m > 0.0:
                damping_scale = min(1.0, abs(remaining_m) / self.config.servo_terminal_damping_fade_distance_m)
            damping_speed_m_s = directed_speed_m_s
            if self.config.servo_terminal_damping_fade_distance_m > 0.0:
                gyro_fraction = 1.0 - damping_scale
                directed_gyro_speed_m_s = (
                    self.config.direction
                    * self.config.servo_terminal_gyro_velocity_coefficient_m_per_rad
                    * self._filtered_pitch_rate_rad_s
                )
                damping_speed_m_s = (
                    (1.0 - gyro_fraction) * directed_speed_m_s
                    + gyro_fraction * directed_gyro_speed_m_s
                )
            servo_speed_m_s = (
                self.config.servo_position_gain_per_s * position_gain_scale * remaining_m
                - self.config.servo_velocity_damping * damping_speed_m_s
            )
            servo_speed_m_s = max(
                -self.config.cruise_speed_m_s,
                min(self.config.cruise_speed_m_s, servo_speed_m_s),
            )
            if (
                self._hold_target_displacement_m is None
                and abs(remaining_m) <= self.config.arrival_tolerance_m
                and self._zero_speed_confirmed(float(time_s))
            ):
                if self._arrival_time_s is None:
                    self._arrival_time_s = float(time_s)
                    self._arrival_estimated_remaining_m = float(remaining_m)
                    self._arrival_estimated_speed_m_s = float(directed_speed_m_s)
                if not self._last_command_zero:
                    self._zero_command_count += 1
                self._last_command_zero = True
                return self._with_lateral_yaw((0.0, 0.0), observation, lateral_yaw_scale)
            self._last_command_zero = False
            self._max_profile_speed_m_s = max(self._max_profile_speed_m_s, abs(servo_speed_m_s))
            command_magnitude = max(
                abs(servo_speed_m_s) / self.config.normalized_command_full_scale_speed_m_s,
                self.config.firmware_zero_normalized_command_threshold,
            )
            nonzero_speed_sign = servo_speed_m_s if servo_speed_m_s != 0.0 else remaining_m
            return self._with_lateral_yaw(
                (self.config.direction * math.copysign(command_magnitude, nonzero_speed_sign), 0.0),
                observation,
                lateral_yaw_scale,
            )

        if self.config.terminal_mode == "trigger_hold":
            if self._arrival_time_s is not None:
                if not self._last_command_zero:
                    self._zero_command_count += 1
                self._last_command_zero = True
                return self._with_lateral_yaw((0.0, 0.0), observation)
            braking_distance_m = max(0.0, directed_speed_m_s) ** 2.0 / (2.0 * self.config.braking_acceleration_m_s2)
            predicted_stop_displacement_m = directed_displacement_m + braking_distance_m
            if predicted_stop_displacement_m >= self.config.target_displacement_m - self.config.arrival_tolerance_m:
                self._arrival_time_s = float(time_s)
                self._arrival_estimated_remaining_m = float(self.config.target_displacement_m - predicted_stop_displacement_m)
                self._arrival_estimated_speed_m_s = float(directed_speed_m_s)
                if not self._last_command_zero:
                    self._zero_command_count += 1
                self._last_command_zero = True
                return self._with_lateral_yaw((0.0, 0.0), observation)
            self._last_command_zero = False
            self._max_profile_speed_m_s = max(self._max_profile_speed_m_s, self.config.cruise_speed_m_s)
            return self._with_lateral_yaw(self._cruise_command(), observation)

        if (
            self.config.terminal_mode != "reference_aware"
            and abs(remaining_m) <= self.config.arrival_tolerance_m
            and abs(directed_speed_m_s) <= self.config.zero_speed_tolerance_m_s
        ):
            if self._arrival_time_s is None:
                self._arrival_time_s = float(time_s)
                self._arrival_estimated_remaining_m = float(remaining_m)
                self._arrival_estimated_speed_m_s = float(directed_speed_m_s)
            if not self._last_command_zero:
                self._zero_command_count += 1
            self._last_command_zero = True
            return self._with_lateral_yaw((0.0, 0.0), observation)

        braking_speed_m_s = math.sqrt(
            2.0 * self.config.braking_acceleration_m_s2 * abs(remaining_m)
        )
        profile_speed_m_s = math.copysign(
            min(self.config.cruise_speed_m_s, braking_speed_m_s),
            remaining_m,
        )
        speed_error_m_s = directed_speed_m_s - profile_speed_m_s
        if profile_speed_m_s >= 0.0:
            corrected_speed_m_s = profile_speed_m_s - max(0.0, speed_error_m_s)
        else:
            corrected_speed_m_s = profile_speed_m_s - min(0.0, speed_error_m_s)
        corrected_speed_m_s = max(
            -self.config.cruise_speed_m_s,
            min(self.config.cruise_speed_m_s, corrected_speed_m_s),
        )
        if self.config.terminal_mode == "reference_aware":
            gap_error_m = self.config.reference_gap_target_m - directed_reference_gap_m
            corrected_speed_m_s += gap_error_m / self.config.reference_gap_time_constant_s
            corrected_speed_m_s = max(
                -self.config.cruise_speed_m_s,
                min(self.config.cruise_speed_m_s, corrected_speed_m_s),
            )
            if (
                abs(remaining_m) <= self.config.arrival_tolerance_m
                and abs(directed_speed_m_s) <= self.config.zero_speed_tolerance_m_s
                and abs(directed_reference_gap_m) <= self.config.zero_reference_gap_tolerance_m
            ):
                if self._arrival_time_s is None:
                    self._arrival_time_s = float(time_s)
                    self._arrival_estimated_remaining_m = float(remaining_m)
                    self._arrival_estimated_speed_m_s = float(directed_speed_m_s)
                if not self._last_command_zero:
                    self._zero_command_count += 1
                self._last_command_zero = True
                return self._with_lateral_yaw((0.0, 0.0), observation)

        command_magnitude = abs(corrected_speed_m_s) / self.config.normalized_command_full_scale_speed_m_s
        self._max_profile_speed_m_s = max(self._max_profile_speed_m_s, abs(profile_speed_m_s))
        if command_magnitude == 0.0:
            if not self._last_command_zero:
                self._zero_command_count += 1
            self._last_command_zero = True
        else:
            self._last_command_zero = False
        return self._with_lateral_yaw((self.config.direction * math.copysign(command_magnitude, corrected_speed_m_s), 0.0), observation)

    def metrics(self) -> dict[str, float | bool | str | None]:
        uses_shell_truth = self.config.signal_source == "shell_ground_truth"
        if uses_shell_truth:
            position_signal = "simulator shell pose x (ground-truth diagnostic only)"
            velocity_signal = "simulator shell x velocity (ground-truth diagnostic only)"
        elif self.config.signal_source == "pitch_encoder_fusion":
            position_signal = "fused body-controller encoder odometry and complementary-filter pitch (firmware-internal real-robot signals; empirical calibration surrogate)"
            velocity_signal = "finite difference of fused position with first-order filtering (computed from firmware-internal real-robot signals)"
        else:
            position_signal = "body_controller_estimated_position_m (encoder odometry inside firmware; real-robot available internally, slip-sensitive)"
            velocity_signal = "body_controller_estimated_velocity_m_s (encoder odometry inside firmware; real-robot available internally, slip-sensitive)"
        return {
            "braking_mode": f"{self.config.terminal_mode}_{self.config.signal_source}",
            "braking_signal_source": self.config.signal_source,
            "braking_terminal_mode": self.config.terminal_mode,
            "braking_input_position_signal": position_signal,
            "braking_input_velocity_signal": velocity_signal,
            "braking_uses_shell_ground_truth": self.config.signal_source == "shell_ground_truth",
            "arrival_stop_command_time_s": self._arrival_time_s,
            "arrival_estimated_remaining_mm": None
            if self._arrival_estimated_remaining_m is None
            else 1000.0 * self._arrival_estimated_remaining_m,
            "arrival_estimated_speed_m_s": self._arrival_estimated_speed_m_s,
            "max_braking_profile_speed_m_s": self._max_profile_speed_m_s,
            "zero_command_episode_count": self._zero_command_count,
            "max_abs_reference_gap_mm": 1000.0 * self._max_abs_reference_gap_m,
            "final_abs_reference_gap_mm": None
            if self._final_abs_reference_gap_m is None
            else 1000.0 * self._final_abs_reference_gap_m,
            "controller_final_directed_displacement_mm": None
            if self._last_directed_displacement_m is None
            else 1000.0 * self._last_directed_displacement_m,
            "controller_final_directed_speed_m_s": self._last_directed_speed_m_s,
            "hold_target_displacement_mm": None
            if self._hold_target_displacement_m is None
            else 1000.0 * self._hold_target_displacement_m,
            "stall_hold_time_s": self._stall_hold_time_s,
        }
