"""Reduced-order model of the tilted three-omni-wheel sphere drive.

The geometry matches the Mechanism Lab concept: three 32 mm omni wheels at
120 degree azimuth spacing, touching the 145 mm inner shell at 45 degrees.
This is an actuator and low-order translation benchmark, not a multibody
contact simulation.  It answers whether the layout can produce forward rolling
torque and how much actuator margin it has next to the 32 mm two-wheel cart.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace

import numpy as np
from scipy.integrate import solve_ivp

from .controller import MinimumJerkReference2D
from .drive_architectures import BenchmarkLQR
from .model import PhysicalParameters, planar_dynamics

HEAD_SAFE_100MM_WAYPOINT_DURATION_S = 4.0


@dataclass(frozen=True)
class TriOmniActuator:
    sphere_outer_radius_m: float = 0.075
    shell_inner_radius_m: float = 0.0725
    wheel_radius_m: float = 0.016
    wheel_count: int = 3
    contact_tilt_rad: float = math.pi / 4.0
    motor_rated_torque_nm: float = 0.0343
    motor_rated_speed_rad_s: float = 18.8495559215
    motor_no_load_speed_rad_s: float = 32.4634753058
    wheel_shell_friction: float = 0.8
    gravity_m_s2: float = 9.81

    @property
    def motor_force_limit_n(self) -> float:
        return self.motor_rated_torque_nm / self.wheel_radius_m

    def traction_normal_per_wheel_n(self, internal_mass_kg: float) -> float:
        # Three equal contacts carry the internal unit through the vertical
        # component of the 45 degree contact normal.
        return internal_mass_kg * self.gravity_m_s2 / (self.wheel_count * math.cos(self.contact_tilt_rad))

    def traction_force_limit_n(self, internal_mass_kg: float) -> float:
        return self.wheel_shell_friction * self.traction_normal_per_wheel_n(internal_mass_kg)

    def force_limit_n(self, internal_mass_kg: float) -> float:
        return min(self.motor_force_limit_n, self.traction_force_limit_n(internal_mass_kg))


@dataclass(frozen=True)
class TriWheelGeometry:
    normal: np.ndarray
    axle: np.ndarray
    rolling: np.ndarray
    torque_coefficient: np.ndarray


def tri_wheel_layout() -> tuple[TriWheelGeometry, ...]:
    """Return contact geometry in x/right, y/up, z/forward coordinates."""
    q = math.sqrt(0.5)
    wheels = []
    for index in range(3):
        azimuth = index * 2.0 * math.pi / 3.0
        s = math.sin(azimuth)
        c = math.cos(azimuth)
        normal = np.array([s * q, -q, c * q], dtype=float)
        axle = np.array([s * q, q, c * q], dtype=float)
        rolling = np.cross(normal, axle)
        rolling /= np.linalg.norm(rolling)
        wheels.append(
            TriWheelGeometry(
                normal=normal,
                axle=axle,
                rolling=rolling,
                torque_coefficient=np.cross(normal, rolling),
            )
        )
    return tuple(wheels)


def torque_jacobian() -> np.ndarray:
    """Dimensionless matrix mapping wheel rolling forces to sphere torque."""
    return np.array([wheel.torque_coefficient for wheel in tri_wheel_layout()], dtype=float).T


def pure_axis_force_ratios(axis_angle_rad: float) -> np.ndarray:
    """Wheel forces for a unit horizontal rolling torque and zero yaw torque."""
    axis = np.array([math.cos(axis_angle_rad), 0.0, math.sin(axis_angle_rad)], dtype=float)
    return np.linalg.solve(torque_jacobian(), axis)


def directional_torque_capacity_nm(
    actuator: TriOmniActuator,
    internal_mass_kg: float,
    axis_angle_rad: float,
) -> float:
    ratios = pure_axis_force_ratios(axis_angle_rad)
    wheel_force_scale = 1.0 / float(np.max(np.abs(ratios)))
    return actuator.shell_inner_radius_m * wheel_force_scale * actuator.force_limit_n(internal_mass_kg)


def directional_capacity_sweep(
    actuator: TriOmniActuator,
    internal_mass_kg: float,
    *,
    sample_count: int = 121,
) -> dict[str, float]:
    angles = np.linspace(0.0, 2.0 * math.pi, sample_count, endpoint=False)
    capacities = np.array([directional_torque_capacity_nm(actuator, internal_mass_kg, angle) for angle in angles])
    return {
        "min_nm": float(np.min(capacities)),
        "max_nm": float(np.max(capacities)),
        "mean_nm": float(np.mean(capacities)),
        "min_at_deg": float(np.rad2deg(angles[np.argmin(capacities)])),
        "max_at_deg": float(np.rad2deg(angles[np.argmax(capacities)])),
        "min_over_max": float(np.min(capacities) / np.max(capacities)),
    }


def forward_kinematics(axis_angle_rad: float = 0.0) -> dict[str, object]:
    """Wheel-speed ratios for pure rolling about one horizontal axis."""
    axis = np.array([math.cos(axis_angle_rad), 0.0, math.sin(axis_angle_rad)], dtype=float)
    coupling = np.array([wheel.torque_coefficient @ axis for wheel in tri_wheel_layout()], dtype=float)
    scale = float(np.max(np.abs(coupling)))
    return {
        "axis_angle_deg": float(np.rad2deg(axis_angle_rad)),
        "wheel_surface_speed_coefficients": coupling.tolist(),
        "normalized_wheel_speeds": (coupling / scale).tolist(),
        "max_wheel_speed_fraction": scale,
    }


def rated_center_speed_m_s(
    actuator: TriOmniActuator,
    axis_angle_rad: float = 0.0,
    *,
    no_load: bool = False,
) -> float:
    motor_speed = actuator.motor_no_load_speed_rad_s if no_load else actuator.motor_rated_speed_rad_s
    wheel_surface_speed = motor_speed * actuator.wheel_radius_m
    coefficient = forward_kinematics(axis_angle_rad)["max_wheel_speed_fraction"]
    sphere_rate = wheel_surface_speed / (actuator.shell_inner_radius_m * coefficient)
    return float(sphere_rate * actuator.sphere_outer_radius_m)


@dataclass(frozen=True)
class TorqueAllocation:
    wheel_forces_n: np.ndarray
    motor_torques_nm: np.ndarray
    sphere_torque_xyz_nm: np.ndarray
    saturated: bool
    force_utilization: float


def allocate_sphere_torque(
    actuator: TriOmniActuator,
    internal_mass_kg: float,
    torque_x_nm: float,
    torque_z_nm: float,
    *,
    yaw_torque_nm: float = 0.0,
) -> TorqueAllocation:
    desired = np.array(
        [
            torque_x_nm / actuator.shell_inner_radius_m,
            yaw_torque_nm / actuator.shell_inner_radius_m,
            torque_z_nm / actuator.shell_inner_radius_m,
        ],
        dtype=float,
    )
    forces = np.linalg.solve(torque_jacobian(), desired)
    limit = actuator.force_limit_n(internal_mass_kg)
    utilization = float(np.max(np.abs(forces)) / limit) if limit > 0.0 else float("inf")
    saturated = utilization > 1.0
    if saturated:
        forces = forces / utilization
    torque = actuator.shell_inner_radius_m * torque_jacobian() @ forces
    return TorqueAllocation(
        wheel_forces_n=forces,
        motor_torques_nm=forces * actuator.wheel_radius_m,
        sphere_torque_xyz_nm=torque,
        saturated=bool(saturated),
        force_utilization=min(utilization, 1.0) if saturated else utilization,
    )


@dataclass
class TriForwardRun:
    time_s: np.ndarray
    state: np.ndarray
    reference_xz_m: np.ndarray
    desired_torque_xz_nm: np.ndarray
    actual_torque_xz_nm: np.ndarray
    wheel_forces_n: np.ndarray
    motor_torques_nm: np.ndarray
    saturated: np.ndarray
    target_xz_m: tuple[float, float]
    reference_end_time_s: float


def cap_vector(values: np.ndarray, cap_nm: float) -> np.ndarray:
    magnitude = float(np.linalg.norm(values))
    if magnitude <= cap_nm or magnitude == 0.0:
        return np.asarray(values, dtype=float).copy()
    return np.asarray(values, dtype=float) * (cap_nm / magnitude)


def simulate_tri_forward(
    plant: PhysicalParameters,
    actuator: TriOmniActuator,
    *,
    target_xz_m: tuple[float, float] = (0.10, 0.0),
    move_duration_s: float = 1.5,
    duration_s: float | None = None,
    sample_rate_hz: float = 300.0,
    torque_cap_nm: float = 0.03,
) -> TriForwardRun:
    """Closed-loop low-order forward-drive benchmark with tri-wheel allocation."""
    duration_s = move_duration_s + 1.1 if duration_s is None else duration_s
    reference = MinimumJerkReference2D(target_xy=target_xz_m, start_time_s=0.2, duration_s=move_duration_s)
    controller = BenchmarkLQR(plant)
    if np.max(np.real(controller.closed_loop_eigenvalues)) >= 0.0:
        raise ValueError("benchmark LQR is unstable")

    def allocate(raw: np.ndarray) -> tuple[np.ndarray, TorqueAllocation]:
        desired = cap_vector(raw, torque_cap_nm)
        allocation = allocate_sphere_torque(
            actuator,
            plant.internal_mass_kg,
            float(desired[0]),
            float(desired[1]),
        )
        actual = allocation.sphere_torque_xyz_nm[[0, 2]]
        return actual, allocation

    def rhs(time_s: float, state: np.ndarray) -> np.ndarray:
        raw = controller.torques(state, reference.at(time_s))
        actual, _ = allocate(raw)
        x_plane = planar_dynamics(state[:4], actual[0], plant)
        z_plane = planar_dynamics(state[4:], actual[1], plant)
        return np.concatenate((x_plane, z_plane))

    sample_count = round(duration_s * sample_rate_hz) + 1
    t_eval = np.linspace(0.0, duration_s, sample_count)
    solution = solve_ivp(
        rhs,
        (0.0, duration_s),
        np.zeros(8),
        method="DOP853",
        t_eval=t_eval,
        max_step=0.005,
        rtol=1e-9,
        atol=1e-11,
    )
    if not solution.success:
        raise RuntimeError(f"integration failed: {solution.message}")

    state = solution.y.T
    rows = []
    for time_s, row in zip(t_eval, state, strict=True):
        ref = reference.at(time_s)
        raw = controller.torques(row, ref)
        desired = cap_vector(raw, torque_cap_nm)
        actual, allocation = allocate(raw)
        rows.append((ref, desired, actual, allocation))

    return TriForwardRun(
        time_s=t_eval,
        state=state,
        reference_xz_m=np.array([(row[0].x, row[0].y) for row in rows], dtype=float),
        desired_torque_xz_nm=np.array([row[1] for row in rows], dtype=float),
        actual_torque_xz_nm=np.array([row[2] for row in rows], dtype=float),
        wheel_forces_n=np.array([row[3].wheel_forces_n for row in rows], dtype=float),
        motor_torques_nm=np.array([row[3].motor_torques_nm for row in rows], dtype=float),
        saturated=np.array([row[3].saturated for row in rows], dtype=bool),
        target_xz_m=target_xz_m,
        reference_end_time_s=reference.end_time_s,
    )


def evaluate_tri_forward(
    run: TriForwardRun,
    plant: PhysicalParameters,
    actuator: TriOmniActuator,
) -> dict[str, float | bool]:
    target = np.asarray(run.target_xz_m, dtype=float)
    position = run.state[:, [0, 4]]
    position_error = np.linalg.norm(position - target, axis=1)
    final_error = float(position_error[-1])
    acceleration = np.zeros(len(run.time_s))
    for index, row in enumerate(run.state):
        torque = run.actual_torque_xz_nm[index]
        acceleration[index] = np.linalg.norm(
            [planar_dynamics(row[:4], torque[0], plant)[1], planar_dynamics(row[4:], torque[1], plant)[1]]
        )
    lateral_error = run.state[:, 4] - run.reference_xz_m[:, 1]
    return {
        "final_position_error_mm": float(1000.0 * final_error),
        "final_forward_error_mm": float(1000.0 * (run.target_xz_m[0] - run.state[-1, 0])),
        "max_lateral_error_mm": float(1000.0 * np.max(np.abs(lateral_error))),
        "max_total_tilt_deg": float(np.rad2deg(np.max(np.linalg.norm(run.state[:, [2, 6]], axis=1)))),
        "max_speed_m_s": float(np.max(np.linalg.norm(run.state[:, [1, 5]], axis=1))),
        "max_acceleration_m_s2": float(np.max(acceleration)),
        "max_actual_torque_mnm": float(1000.0 * np.max(np.linalg.norm(run.actual_torque_xz_nm, axis=1))),
        "max_motor_torque_mnm": float(1000.0 * np.max(np.abs(run.motor_torques_nm))),
        "max_wheel_force_n": float(np.max(np.abs(run.wheel_forces_n))),
        "motor_rated_utilization": float(np.max(np.abs(run.motor_torques_nm)) / actuator.motor_rated_torque_nm),
        "force_saturated_fraction": float(np.mean(run.saturated)),
        "tracks_forward": bool(final_error < 0.005),
    }


def diff_drive_capacity_nm(
    actuator: TriOmniActuator,
    internal_mass_kg: float,
) -> float:
    normal_per_wheel = internal_mass_kg * actuator.gravity_m_s2 / 2.0
    traction = actuator.wheel_shell_friction * normal_per_wheel
    force = min(actuator.motor_force_limit_n, traction)
    return 2.0 * actuator.shell_inner_radius_m * force


def diff_drive_rated_center_speed_m_s(actuator: TriOmniActuator) -> float:
    wheel_surface_speed = actuator.motor_rated_speed_rad_s * actuator.wheel_radius_m
    sphere_rate = wheel_surface_speed / actuator.shell_inner_radius_m
    return float(sphere_rate * actuator.sphere_outer_radius_m)


def liquid_ballast_metrics(
    plant: PhysicalParameters,
    *,
    water_volume_ml: float = 12.0,
    tank_half_spacing_m: float = 0.034,
    max_front_fraction: float = 0.85,
) -> dict[str, float]:
    water_mass_kg = water_volume_ml / 1000.0
    total_mass = plant.shell_mass_kg + plant.internal_mass_kg + plant.payload_mass_kg + water_mass_kg
    max_water_cg_offset_m = tank_half_spacing_m * (2.0 * max_front_fraction - 1.0)
    cg_shift_m = water_mass_kg / total_mass * max_water_cg_offset_m
    gravity_torque_nm = water_mass_kg * plant.gravity_m_s2 * max_water_cg_offset_m
    return {
        "water_volume_ml": water_volume_ml,
        "water_mass_g": water_mass_kg * 1000.0,
        "tank_half_spacing_mm": tank_half_spacing_m * 1000.0,
        "max_front_fraction": max_front_fraction,
        "water_cg_max_offset_mm": max_water_cg_offset_m * 1000.0,
        "system_cg_shift_mm": cg_shift_m * 1000.0,
        "max_static_torque_mnm": gravity_torque_nm * 1000.0,
        "fraction_of_30mnm_drive_budget": gravity_torque_nm / 0.03,
    }


def compare_tilted_tri_omni() -> dict[str, object]:
    base_plant = PhysicalParameters()
    actuator = TriOmniActuator()
    # Hold mass constant until measured CAD mass properties exist.  This isolates
    # actuator geometry and avoids crediting the concepts with unmeasured mass reductions.
    tri_plant = replace(base_plant)
    diff_plant = replace(base_plant)

    capacities = directional_capacity_sweep(actuator, tri_plant.internal_mass_kg)
    diff_capacity = diff_drive_capacity_nm(actuator, diff_plant.internal_mass_kg)
    force_limit = actuator.force_limit_n(tri_plant.internal_mass_kg)
    runs = {}
    for label, duration in (
        ("head_safe_4s", HEAD_SAFE_100MM_WAYPOINT_DURATION_S),
        ("normal_1p5s", 1.5),
        ("aggressive_0p8s", 0.8),
    ):
        run = simulate_tri_forward(tri_plant, actuator, move_duration_s=duration)
        runs[label] = {
            "metrics": evaluate_tri_forward(run, tri_plant, actuator),
            "target_xz_m": run.target_xz_m,
            "move_duration_s": duration,
        }

    large_wheel = replace(actuator, wheel_radius_m=0.01905)
    large_wheel_capacity = directional_capacity_sweep(large_wheel, tri_plant.internal_mass_kg)
    return {
        "assumptions": {
            "tri_plant": asdict(tri_plant),
            "diff_plant": asdict(diff_plant),
            "actuator": asdict(actuator),
            "target": "100 mm forward, minimum-jerk reference, yaw torque constrained to zero",
            "limits": [
                "No multibody contact patch, roller stiffness, shell deformation, horizontal force closure, or motor electrical dynamics.",
                "Forward force uses quasi-static ideal omni rolling; axial roller motion is free and tangential force is limited by the motor and Coulomb traction.",
                "Closed-loop translation is the same planar rolling-sphere model as PR #33, with per-wheel allocation and saturation added.",
                "Yaw authority is kinematic actuator authority only; it is not a prediction that the magnetic head follows.",
            ],
        },
        "tri_omni": {
            "force_limit_n": force_limit,
            "motor_force_limit_n": actuator.motor_force_limit_n,
            "traction_force_limit_n": actuator.traction_force_limit_n(tri_plant.internal_mass_kg),
            "normal_per_wheel_n": actuator.traction_normal_per_wheel_n(tri_plant.internal_mass_kg),
            "torque_capacity": capacities,
            "capacity_over_diff_min": capacities["min_nm"] / diff_capacity,
            "capacity_over_diff_max": capacities["max_nm"] / diff_capacity,
            "forward_kinematics": forward_kinematics(0.0),
            "rated_center_speed_m_s": rated_center_speed_m_s(actuator),
            "no_load_center_speed_m_s": rated_center_speed_m_s(actuator, no_load=True),
            "forward_runs": runs,
        },
        "production_diff": {
            "torque_capacity_nm": diff_capacity,
            "force_limit_n": min(
                actuator.motor_force_limit_n,
                actuator.wheel_shell_friction * diff_plant.internal_mass_kg * actuator.gravity_m_s2 / 2.0,
            ),
            "rated_center_speed_m_s": diff_drive_rated_center_speed_m_s(actuator),
        },
        "sensitivity": {
            "tri_with_38mm_purchased_omni_wheels": large_wheel_capacity,
        },
        "liquid_ballast": liquid_ballast_metrics(tri_plant),
    }
