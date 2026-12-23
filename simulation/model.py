"""Planar rolling-sphere dynamics used by the BB-8 stabilization simulation.

The model is a first-principles approximation, not a final multibody model of the
robot.  Each horizontal translation axis is represented by a rolling spherical
shell plus a bottom-heavy internal drive assembly.  The drive assembly is a rigid
pendulum whose center of mass is ``com_offset_m`` below the sphere center.  Motor
torque acts between that assembly and the shell.  The x and y axes are treated as
decoupled; this is reasonable for the small tilt angles targeted here and keeps
the control problem transparent enough to validate before hardware tests.

For one plane, x is sphere-center translation and theta is the forward tilt of
the internal assembly.  Positive actuator torque tau drives the shell forward;
because forward rolling and forward pendulum tilt have opposite rotational
senses, the reaction torque on the internal assembly is positive in theta.
With A = effective translation mass, B = mass/length coupling, C = pendulum
inertia, and G = m g d, the nonlinear equations integrated here are::

    [A      B cos(theta)] [x_ddot    ]   [tau/R - c_x x_dot + B sin(theta) theta_dot^2]
    [B cos(theta)      C] [theta_ddot] = [tau - c_theta theta_dot - G sin(theta)       ]
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

PRODUCTION_HEAD_MASS_G = 46.16
PRODUCTION_HEAD_MASS_KG = PRODUCTION_HEAD_MASS_G / 1000.0
PRODUCTION_DIFF_WHEEL_RADIUS_M = 0.016
PRODUCTION_DIFF_TRACK_WIDTH_M = 0.050
PRODUCTION_DIFF_WHEEL_STAGGER_M = 0.0065
PRODUCTION_DIFF_INTERNAL_MASS_KG = 0.607
PRODUCTION_DIFF_COM_OFFSET_M = 0.030
PRODUCTION_DIFF_INTERNAL_INERTIA_KGM2 = 0.0011


@dataclass(frozen=True)
class PhysicalParameters:
    # Production 150 mm sphere and lead-ballasted lower drive selected in the
    # December 2026 architecture comparison.  The internal mass is the 0.577 kg
    # ballasted chassis plus four 15 g wheels; the low ballast moves the
    # effective COM 34.7 mm below the sphere center.  These values remain
    # calibration placeholders until the Hard Bot measurements arrive.
    radius_m: float = 0.075
    shell_mass_kg: float = 0.22
    internal_mass_kg: float = 0.637
    payload_mass_kg: float = PRODUCTION_HEAD_MASS_KG  # magnetic head, treated as translational payload
    com_offset_m: float = 0.0347
    internal_inertia_kgm2: float = 0.0012  # about the internal assembly's own COM

    # Losses and actuator limits.  The torque is the equivalent torque about the
    # sphere center, not the torque at one motor output shaft.
    rolling_damping_n_s_per_m: float = 0.08
    tilt_damping_nm_s_per_rad: float = 0.0015
    torque_limit_nm: float = 0.03

    # 38.1 mm omni wheels and the MG12A06E-060310-50 6 V, 50:1 motor selected in
    # the BOM.  Rated torque 0.35 kgf*cm = 0.0343 N*m at the output shaft.
    wheel_radius_m: float = 0.01905
    motors_per_axis: int = 2
    motor_rated_torque_nm: float = 0.0343

    gravity_m_s2: float = 9.81

    def __post_init__(self) -> None:
        positive = {
            "radius_m": self.radius_m,
            "shell_mass_kg": self.shell_mass_kg,
            "internal_mass_kg": self.internal_mass_kg,
            "com_offset_m": self.com_offset_m,
            "internal_inertia_kgm2": self.internal_inertia_kgm2,
            "rolling_damping_n_s_per_m": self.rolling_damping_n_s_per_m,
            "tilt_damping_nm_s_per_rad": self.tilt_damping_nm_s_per_rad,
            "torque_limit_nm": self.torque_limit_nm,
            "wheel_radius_m": self.wheel_radius_m,
        }
        for name, value in positive.items():
            if value <= 0:
                raise ValueError(f"{name} must be positive")
        if self.com_offset_m >= self.radius_m:
            raise ValueError("com_offset_m must be inside the sphere radius")
        if self.motors_per_axis < 1:
            raise ValueError("motors_per_axis must be at least one")

    @property
    def shell_inertia_kgm2(self) -> float:
        return (2.0 / 3.0) * self.shell_mass_kg * self.radius_m**2

    @property
    def translation_mass(self) -> float:
        """Effective mass A, including shell spin inertia through the no-slip constraint."""
        return (
            self.shell_mass_kg
            + self.internal_mass_kg
            + self.payload_mass_kg
            + self.shell_inertia_kgm2 / self.radius_m**2
        )

    @property
    def coupling(self) -> float:
        """Mass-length coupling B = m d."""
        return self.internal_mass_kg * self.com_offset_m

    @property
    def pendulum_inertia(self) -> float:
        """Internal assembly inertia C about the sphere center."""
        return self.internal_inertia_kgm2 + self.internal_mass_kg * self.com_offset_m**2

    @property
    def gravity_stiffness(self) -> float:
        """Restoring coefficient G = m g d for the bottom-heavy drive assembly."""
        return self.internal_mass_kg * self.gravity_m_s2 * self.com_offset_m

    @property
    def mass_determinant(self) -> float:
        det = self.translation_mass * self.pendulum_inertia - self.coupling**2
        if det <= 0:
            raise ValueError("mass matrix is not positive definite")
        return det

    @property
    def shell_torque_per_motor_torque(self) -> float:
        """Ideal leverage from one wheel-shaft torque to torque about the sphere center."""
        return self.radius_m / self.wheel_radius_m


def planar_dynamics(
    state: np.ndarray,
    torque_nm: float,
    params: PhysicalParameters,
    disturbance_force_n: float = 0.0,
) -> np.ndarray:
    """Return [x_dot, x_ddot, theta_dot, theta_ddot] for one motion plane."""
    _, velocity, theta, omega = np.asarray(state, dtype=float)

    mass_matrix = np.array(
        [
            [params.translation_mass, params.coupling * np.cos(theta)],
            [params.coupling * np.cos(theta), params.pendulum_inertia],
        ]
    )
    rhs = np.array(
        [
            torque_nm / params.radius_m
            - params.rolling_damping_n_s_per_m * velocity
            + disturbance_force_n
            + params.coupling * np.sin(theta) * omega**2,
            torque_nm
            - params.tilt_damping_nm_s_per_rad * omega
            - params.gravity_stiffness * np.sin(theta),
        ]
    )
    x_ddot, theta_ddot = np.linalg.solve(mass_matrix, rhs)
    return np.array([velocity, x_ddot, omega, theta_ddot], dtype=float)


def linearized_plant(params: PhysicalParameters) -> tuple[np.ndarray, np.ndarray]:
    """Linearize one planar axis around x_dot=theta=theta_dot=tau=0.

    The state order is [x, x_dot, theta, theta_dot] and input is equivalent
    sphere-center torque in N*m.
    """
    a_eff = params.translation_mass
    b = params.coupling
    c = params.pendulum_inertia
    det = params.mass_determinant
    g_stiffness = params.gravity_stiffness
    cx = params.rolling_damping_n_s_per_m
    ct = params.tilt_damping_nm_s_per_rad

    a_matrix = np.array(
        [
            [0.0, 1.0, 0.0, 0.0],
            [0.0, -c * cx / det, b * g_stiffness / det, b * ct / det],
            [0.0, 0.0, 0.0, 1.0],
            [0.0, b * cx / det, -a_eff * g_stiffness / det, -a_eff * ct / det],
        ],
        dtype=float,
    )
    b_matrix = np.array(
        [
            [0.0],
            [(c / params.radius_m - b) / det],
            [0.0],
            [(a_eff - b / params.radius_m) / det],
        ],
        dtype=float,
    )
    return a_matrix, b_matrix


def motor_torques_nm(
    axis_torque_x_nm: float,
    axis_torque_y_nm: float,
    params: PhysicalParameters,
) -> np.ndarray:
    """Allocate equivalent sphere torques to the cross-type wheel pairs.

    The return order is [x_pair_a, x_pair_b, y_pair_a, y_pair_b].  The sign at
    each physical motor depends on mounting orientation, so the magnitudes are
    the useful part for actuator margin checks.
    """
    per_motor_scale = 1.0 / (
        params.motors_per_axis * params.shell_torque_per_motor_torque
    )
    return np.array(
        [
            axis_torque_x_nm * per_motor_scale,
            axis_torque_x_nm * per_motor_scale,
            axis_torque_y_nm * per_motor_scale,
            axis_torque_y_nm * per_motor_scale,
        ],
        dtype=float,
    )
