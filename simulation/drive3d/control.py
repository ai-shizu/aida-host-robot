"""Velocity-command control hooks for drive3d simulations."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ControlObservation:
    """Estimated and simulator signals at one control instant."""

    estimated_x_m: float
    estimated_vx_m_s: float
    estimated_pitch_rad: float
    reference_x_m: float
    shell_x_m: float
    shell_vx_m_s: float
    estimated_roll_rad: float = 0.0
    imu_yaw_rate_rad_s: float = 0.0
    imu_pitch_rate_rad_s: float = 0.0
    shell_y_m: float = 0.0
    shell_vy_m_s: float = 0.0


class VelocityCommandPolicy(Protocol):
    """Closed-loop normalized velocity command source."""

    def command(self, time_s: float, observation: ControlObservation | None) -> tuple[float, ...]:
        """Return normalized x/y velocity plus optional yaw rate in deg/s."""

    def metrics(self) -> dict[str, float | bool | str | None]:
        """Return controller metrics to merge into the simulation metrics."""
