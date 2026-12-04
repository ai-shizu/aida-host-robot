"""LQR stabilization and reference generation for the BB-8 simulation."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.linalg import eigvals, solve_continuous_are

from .model import PhysicalParameters, linearized_plant, motor_torques_nm


@dataclass(frozen=True)
class Reference2D:
    x: float
    y: float
    vx: float
    vy: float
    ax: float = 0.0
    ay: float = 0.0


class MinimumJerkReference2D:
    """Finite-duration waypoint reference with zero endpoint velocity/acceleration."""

    def __init__(
        self,
        target_xy: tuple[float, float],
        start_time_s: float = 0.2,
        duration_s: float = 3.0,
        start_xy: tuple[float, float] = (0.0, 0.0),
    ) -> None:
        if duration_s <= 0:
            raise ValueError("duration_s must be positive")
        self.target = np.asarray(target_xy, dtype=float)
        self.start = np.asarray(start_xy, dtype=float)
        self.start_time_s = float(start_time_s)
        self.duration_s = float(duration_s)
        self.end_time_s = self.start_time_s + self.duration_s

    def at(self, time_s: float) -> Reference2D:
        elapsed = time_s - self.start_time_s
        delta = self.target - self.start
        if elapsed <= 0:
            position = self.start
            velocity = np.zeros(2)
            acceleration = np.zeros(2)
        elif elapsed >= self.duration_s:
            position = self.target
            velocity = np.zeros(2)
            acceleration = np.zeros(2)
        else:
            u = elapsed / self.duration_s
            shape = 10.0 * u**3 - 15.0 * u**4 + 6.0 * u**5
            shape_velocity = (30.0 * u**2 - 60.0 * u**3 + 30.0 * u**4) / self.duration_s
            shape_acceleration = (60.0 * u - 180.0 * u**2 + 120.0 * u**3) / self.duration_s**2
            position = self.start + delta * shape
            velocity = delta * shape_velocity
            acceleration = delta * shape_acceleration
        return Reference2D(
            x=float(position[0]),
            y=float(position[1]),
            vx=float(velocity[0]),
            vy=float(velocity[1]),
            ax=float(acceleration[0]),
            ay=float(acceleration[1]),
        )


class StaticReference2D:
    """Constant position reference, used for hold/disturbance scenarios."""

    def __init__(self, target_xy: tuple[float, float] = (0.0, 0.0)) -> None:
        self.target = np.asarray(target_xy, dtype=float)
        self.start = self.target.copy()
        self.start_time_s = 0.0
        self.end_time_s = 0.0

    def at(self, time_s: float) -> Reference2D:
        del time_s
        return Reference2D(
            x=float(self.target[0]),
            y=float(self.target[1]),
            vx=0.0,
            vy=0.0,
        )


class FirstOrderReference2D:
    """Simple exponential waypoint reference kept for comparison experiments."""

    def __init__(
        self,
        target_xy: tuple[float, float],
        start_time_s: float = 0.2,
        time_constant_s: float = 0.8,
        start_xy: tuple[float, float] = (0.0, 0.0),
    ) -> None:
        if time_constant_s <= 0:
            raise ValueError("time_constant_s must be positive")
        self.target = np.asarray(target_xy, dtype=float)
        self.start = np.asarray(start_xy, dtype=float)
        self.start_time_s = float(start_time_s)
        self.time_constant_s = float(time_constant_s)
        self.end_time_s = self.start_time_s + 5.0 * self.time_constant_s

    def at(self, time_s: float) -> Reference2D:
        elapsed = time_s - self.start_time_s
        if elapsed <= 0:
            position = self.start
            velocity = np.zeros(2)
        else:
            decay = np.exp(-elapsed / self.time_constant_s)
            delta = self.target - self.start
            position = self.start + delta * (1.0 - decay)
            velocity = delta * decay / self.time_constant_s
        return Reference2D(
            x=float(position[0]),
            y=float(position[1]),
            vx=float(velocity[0]),
            vy=float(velocity[1]),
        )


@dataclass(frozen=True)
class ControlCommand:
    torque_x_nm: float
    torque_y_nm: float
    motor_torques_nm: np.ndarray


class DecoupledLQRController:
    """One LQR gain set cloned into the x-z and y-z planes."""

    def __init__(
        self,
        params: PhysicalParameters,
        state_weights: tuple[float, float, float, float] = (3000.0, 30.0, 100.0, 2.0),
        input_weight: float = 100.0,
    ) -> None:
        self.params = params
        a_matrix, b_matrix = linearized_plant(params)
        q_matrix = np.diag(np.asarray(state_weights, dtype=float))
        r_matrix = np.array([[float(input_weight)]])
        if input_weight <= 0:
            raise ValueError("input_weight must be positive")

        riccati_solution = solve_continuous_are(a_matrix, b_matrix, q_matrix, r_matrix)
        gain = np.linalg.solve(r_matrix, b_matrix.T @ riccati_solution)
        self.gain = np.asarray(gain, dtype=float).reshape(-1)
        if self.gain.shape != (4,):
            raise ValueError("unexpected LQR gain shape")

        # First-row inverse of the linearized translational equation.  It is an
        # approximate feedforward term because the zero-tilt coupling is ignored.
        self.velocity_damping_coefficient = float(a_matrix[1, 1])
        self.acceleration_input_coefficient = float(b_matrix[1, 0])

        closed_loop = a_matrix - b_matrix @ self.gain.reshape(1, 4)
        self.closed_loop_eigenvalues = eigvals(closed_loop)
        if np.max(np.real(self.closed_loop_eigenvalues)) >= 0:
            raise ValueError("LQR design did not produce a stable closed loop")

    def axis_torque_nm(
        self,
        position: float,
        velocity: float,
        theta: float,
        omega: float,
        reference_position: float,
        reference_velocity: float,
        reference_acceleration: float = 0.0,
    ) -> float:
        error = np.array(
            [
                position - reference_position,
                velocity - reference_velocity,
                theta,
                omega,
            ],
            dtype=float,
        )
        feedforward = (
            reference_acceleration
            - self.velocity_damping_coefficient * reference_velocity
        ) / self.acceleration_input_coefficient
        torque = feedforward - float(self.gain @ error)
        return float(
            np.clip(torque, -self.params.torque_limit_nm, self.params.torque_limit_nm)
        )

    def command(self, state: np.ndarray, reference: Reference2D) -> ControlCommand:
        x, vx, theta_x, omega_x, y, vy, theta_y, omega_y = np.asarray(state, dtype=float)
        torque_x = self.axis_torque_nm(
            x, vx, theta_x, omega_x, reference.x, reference.vx, reference.ax
        )
        torque_y = self.axis_torque_nm(
            y, vy, theta_y, omega_y, reference.y, reference.vy, reference.ay
        )
        return ControlCommand(
            torque_x_nm=torque_x,
            torque_y_nm=torque_y,
            motor_torques_nm=motor_torques_nm(torque_x, torque_y, self.params),
        )
