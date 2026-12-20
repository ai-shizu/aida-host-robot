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


class VelocityCommandPolicy(Protocol):
    """Closed-loop normalized velocity command source."""

    def command(self, time_s: float, observation: ControlObservation | None) -> tuple[float, float]:
        """Return the normalized x/y velocity command."""

    def metrics(self) -> dict[str, float | bool | str | None]:
        """Return controller metrics to merge into the simulation metrics."""
