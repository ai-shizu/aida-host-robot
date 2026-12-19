"""Distance-and-speed braking supervision for drive3d target-motion trials."""

from __future__ import annotations

import math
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
        if self.signal_source not in {"encoder_odometry", "shell_ground_truth"}:
            raise ValueError("signal_source must be encoder_odometry or shell_ground_truth")
        if self.normalized_command_full_scale_speed_m_s <= 0.0:
            raise ValueError("normalized_command_full_scale_speed_m_s must be positive")


class DistanceSpeedBrakingController:
    """Closed-loop target approach using remaining distance and speed.

    The production inputs are the body controller's estimated position and velocity
    (bridge outputs 12 and 14), not the simulator's shell pose.  The output is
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

    def _cruise_command(self) -> tuple[float, float]:
        cruise_command = min(1.0, self.config.cruise_speed_m_s / self.config.normalized_command_full_scale_speed_m_s)
        return (self.config.direction * cruise_command, 0.0)

    def command(self, time_s: float, observation: ControlObservation | None) -> tuple[float, float]:
        if time_s < self.config.operation_start_time_s or observation is None:
            return self._cruise_command()

        if self.config.signal_source == "shell_ground_truth":
            measured_x_m = observation.shell_x_m
            measured_vx_m_s = observation.shell_vx_m_s
        else:
            measured_x_m = observation.estimated_x_m
            measured_vx_m_s = observation.estimated_vx_m_s
        if self._origin_x_m is None:
            self._origin_x_m = measured_x_m

        directed_displacement_m = self.config.direction * (measured_x_m - self._origin_x_m)
        directed_speed_m_s = self.config.direction * measured_vx_m_s
        remaining_m = self.config.target_displacement_m - directed_displacement_m

        if abs(remaining_m) <= self.config.arrival_tolerance_m:
            if self._arrival_time_s is None:
                self._arrival_time_s = float(time_s)
                self._arrival_estimated_remaining_m = float(remaining_m)
                self._arrival_estimated_speed_m_s = float(directed_speed_m_s)
            if not self._last_command_zero:
                self._zero_command_count += 1
            self._last_command_zero = True
            return (0.0, 0.0)

        braking_speed_m_s = math.sqrt(
            2.0 * self.config.braking_acceleration_m_s2 * abs(remaining_m)
        )
        profile_speed_m_s = math.copysign(
            min(self.config.cruise_speed_m_s, braking_speed_m_s),
            remaining_m,
        )
        speed_error_m_s = directed_speed_m_s - profile_speed_m_s
        if profile_speed_m_s >= 0.0:
            corrected_speed_m_s = max(0.0, profile_speed_m_s - max(0.0, speed_error_m_s))
        else:
            corrected_speed_m_s = min(0.0, profile_speed_m_s - min(0.0, speed_error_m_s))
        command_magnitude = abs(corrected_speed_m_s) / self.config.normalized_command_full_scale_speed_m_s
        self._max_profile_speed_m_s = max(self._max_profile_speed_m_s, abs(profile_speed_m_s))
        if command_magnitude == 0.0:
            if not self._last_command_zero:
                self._zero_command_count += 1
            self._last_command_zero = True
        else:
            self._last_command_zero = False
        return (self.config.direction * math.copysign(command_magnitude, corrected_speed_m_s), 0.0)

    def metrics(self) -> dict[str, float | bool | str | None]:
        uses_shell_truth = self.config.signal_source == "shell_ground_truth"
        position_signal = (
            "simulator shell pose x (ground-truth diagnostic only)"
            if uses_shell_truth
            else "body_controller_estimated_position_m (encoder odometry; real-robot available, slip-sensitive)"
        )
        velocity_signal = (
            "simulator shell x velocity (ground-truth diagnostic only)"
            if uses_shell_truth
            else "body_controller_estimated_velocity_m_s (encoder odometry; real-robot available, slip-sensitive)"
        )
        return {
            "braking_mode": f"distance_speed_{self.config.signal_source}",
            "braking_signal_source": self.config.signal_source,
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
        }
