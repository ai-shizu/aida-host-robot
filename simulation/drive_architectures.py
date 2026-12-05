"""Reduced-order comparison of candidate AIDA sphere-drive architectures.

The comparison intentionally uses a small, inspectable model instead of the
production body controller.  It isolates the mechanical questions that decide
architecture choice: available planar torque, non-holonomic turning cost,
yaw authority, and the magnetic head coupling.  Dimensions and magnetic-force
calibration points come from ``cad/drive_unit_notes.md`` and
``docs/head-retention-2026-12-05.md``.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace

import numpy as np
from scipy.integrate import solve_ivp
from scipy.linalg import eigvals, solve_continuous_are

from .controller import MinimumJerkReference2D
from .model import PhysicalParameters, linearized_plant, planar_dynamics


@dataclass(frozen=True)
class ActuatorGeometry:
    sphere_outer_radius_m: float = 0.075
    wheel_radius_m: float = 0.01905
    wheel_horizontal_radius_m: float = 0.05264
    motor_rated_torque_nm: float = 0.0343
    motor_free_speed_rad_s: float = 18.8495559215
    wheel_shell_friction: float = 0.8
    omni_axial_friction: float = 0.03
    omni_preload_normal_n: float = 1.0
    diff_track_width_m: float = 0.055
    shell_ground_friction: float = 0.8
    shell_ground_contact_radius_m: float = 0.002


@dataclass(frozen=True)
class MagneticCoupling:
    head_mass_kg: float = 0.058
    magnet_spacing_m: float = 0.0165
    normal_force_n: float = 1.01
    lateral_offsets_m: tuple[float, ...] = (0.005, 0.010, 0.015, 0.020)
    lateral_forces_n: tuple[float, ...] = (0.19, 0.30, 0.34, 0.36)
    detach_lateral_m: float = 0.020625
    head_shell_friction: float = 0.15
    pad_effective_radius_m: float = 0.012
    torque_scale: float = 1.0
    gravity_m_s2: float = 9.81

    @property
    def magnet_radius_m(self) -> float:
        return self.magnet_spacing_m / 2.0

    @property
    def head_inertia_z_kgm2(self) -> float:
        # Waveshare/core mass is concentrated inside the 45.5 mm cosmetic head radius.
        return 0.5 * self.head_mass_kg * 0.0455**2

    def lateral_force_n(self, offset_m: float) -> float:
        offsets = np.asarray(self.lateral_offsets_m, dtype=float)
        forces = np.asarray(self.lateral_forces_n, dtype=float)
        if offset_m <= 0.0:
            return 0.0
        if offset_m < offsets[0]:
            # Magpylib points start at 5 mm.  Extend the first slope back to the
            # origin instead of treating the first 5 mm as force-free.
            return float(forces[0] * offset_m / offsets[0])
        return float(np.interp(offset_m, offsets, forces, right=forces[-1]))

    def yaw_torque_nm(self, relative_yaw_rad: float) -> float:
        """Approximate torque transmitted to the head by the two-magnet coupling.

        The φ15 pair is symmetric under a 180 degree swap.  The torque therefore
        has stable zeroes at 0/180 degrees and an unstable zero near 90 degrees.
        Magnitudes are anchored to the total pair lateral-force values reported
        in the head-retention note; ``torque_scale`` is kept for the sensitivity
        case where those values are interpreted as per-magnet forces.
        """
        sign = 1.0 if relative_yaw_rad >= 0.0 else -1.0
        phase = abs(relative_yaw_rad) % math.pi
        mirrored = phase > math.pi / 2.0
        local_phase = math.pi - phase if mirrored else phase
        radius = self.magnet_radius_m
        magnet_offset = radius * math.sin(local_phase)
        lateral_force = self.lateral_force_n(magnet_offset)
        magnitude = lateral_force * radius * math.cos(local_phase) * self.torque_scale
        direction = -sign if mirrored else sign
        return direction * magnitude

    def breakaway_friction_torque_nm(self, radius_m: float | None = None) -> float:
        radius = self.pad_effective_radius_m if radius_m is None else radius_m
        normal = self.head_mass_kg * self.gravity_m_s2 + self.normal_force_n
        return self.head_shell_friction * normal * radius


@dataclass(frozen=True)
class ArchitectureSpec:
    key: str
    label: str
    kind: str
    motor_count: int
    wheel_count: int
    planar_axis_torque_nm: float
    yaw_torque_nm: float
    yaw_rate_limit_rad_s: float
    controlled_yaw: bool
    shared_torque_vector: bool
    extra_mass_kg: float = 0.0

    @property
    def holonomic(self) -> bool:
        return self.kind in {"cross_omni", "pendulum"}


def production_plant_params() -> PhysicalParameters:
    """Planar plant parameters for the current lead-ballasted 150 mm design.

    PR #28 used a 0.577 kg ballasted chassis plus four 15 g wheels, so the
    internal mass is 0.637 kg.  Its low keel ballast lowers the effective COM
    by about 9.7 mm beyond the original 25 mm offset.
    """
    return PhysicalParameters(
        radius_m=0.075,
        shell_mass_kg=0.22,
        internal_mass_kg=0.637,
        payload_mass_kg=0.058,
        com_offset_m=0.0347,
        internal_inertia_kgm2=0.0012,
        rolling_damping_n_s_per_m=0.08,
        tilt_damping_nm_s_per_rad=0.0015,
        torque_limit_nm=0.03,
        wheel_radius_m=0.01905,
        motors_per_axis=2,
        motor_rated_torque_nm=0.0343,
    )


def architecture_specs(
    plant: PhysicalParameters | None = None,
    geometry: ActuatorGeometry | None = None,
) -> dict[str, ArchitectureSpec]:
    plant = production_plant_params() if plant is None else plant
    geometry = ActuatorGeometry() if geometry is None else geometry
    radius = geometry.sphere_outer_radius_m
    motor_force = geometry.motor_rated_torque_nm / geometry.wheel_radius_m
    omni_traction_force = min(
        motor_force,
        geometry.wheel_shell_friction * geometry.omni_preload_normal_n,
    )
    cross_axis_torque = 2.0 * radius * omni_traction_force

    diff_normal_per_wheel = plant.internal_mass_kg * plant.gravity_m_s2 / 2.0
    diff_traction_force = min(
        motor_force,
        geometry.wheel_shell_friction * diff_normal_per_wheel,
    )
    diff_axis_torque = 2.0 * radius * diff_traction_force
    diff_yaw_torque = diff_traction_force * geometry.diff_track_width_m
    diff_yaw_rate = (
        geometry.motor_free_speed_rad_s * geometry.wheel_radius_m / (geometry.diff_track_width_m / 2.0)
    )

    # Omni rollers are ideally free along their axles.  The parasitic value is
    # an upper bound from axial roller friction, not a controlled drive degree
    # of freedom; the production firmware correctly leaves the yaw coefficient
    # at zero until it is measured.
    cross_parasitic_yaw = (
        4.0
        * geometry.omni_axial_friction
        * geometry.omni_preload_normal_n
        * geometry.wheel_horizontal_radius_m
    )

    return {
        "cross_omni": ArchitectureSpec(
            key="cross_omni",
            label="4輪クロスオムニ（現行）",
            kind="cross_omni",
            motor_count=4,
            wheel_count=4,
            planar_axis_torque_nm=cross_axis_torque,
            yaw_torque_nm=cross_parasitic_yaw,
            yaw_rate_limit_rad_s=2.0,
            controlled_yaw=False,
            shared_torque_vector=False,
        ),
        "sphero_diff": ArchitectureSpec(
            key="sphero_diff",
            label="Sphero型2輪差速台車",
            kind="sphero_diff",
            motor_count=2,
            wheel_count=2,
            planar_axis_torque_nm=diff_axis_torque,
            yaw_torque_nm=diff_yaw_torque,
            yaw_rate_limit_rad_s=diff_yaw_rate,
            controlled_yaw=True,
            shared_torque_vector=False,
            extra_mass_kg=-0.030,
        ),
        "pendulum": ArchitectureSpec(
            key="pendulum",
            label="2軸振り子駆動",
            kind="pendulum",
            motor_count=2,
            wheel_count=0,
            planar_axis_torque_nm=geometry.motor_rated_torque_nm,
            yaw_torque_nm=0.0,
            yaw_rate_limit_rad_s=0.0,
            controlled_yaw=False,
            shared_torque_vector=True,
            extra_mass_kg=-0.060,
        ),
    }


class BenchmarkLQR:
    """Small LQR used only for architecture comparison, not for firmware."""

    def __init__(
        self,
        params: PhysicalParameters,
        state_weights: tuple[float, float, float, float] = (3000.0, 30.0, 100.0, 2.0),
        input_weight: float = 100.0,
    ) -> None:
        a_matrix, b_matrix = linearized_plant(params)
        q_matrix = np.diag(np.asarray(state_weights, dtype=float))
        r_matrix = np.array([[float(input_weight)]])
        solution = solve_continuous_are(a_matrix, b_matrix, q_matrix, r_matrix)
        self.gain = np.asarray(np.linalg.solve(r_matrix, b_matrix.T @ solution), dtype=float).reshape(-1)
        self.closed_loop_eigenvalues = eigvals(a_matrix - b_matrix @ self.gain.reshape(1, 4))

    def torques(self, state: np.ndarray, reference) -> np.ndarray:
        x, vx, theta_x, omega_x, y, vy, theta_y, omega_y = np.asarray(state, dtype=float)
        error_x = np.array([x - reference.x, vx - reference.vx, theta_x, omega_x])
        error_y = np.array([y - reference.y, vy - reference.vy, theta_y, omega_y])
        return np.array([-float(self.gain @ error_x), -float(self.gain @ error_y)])


def saturate_planar_torque(
    torque_xy: np.ndarray,
    spec: ArchitectureSpec,
    torque_cap_nm: float,
) -> np.ndarray:
    cap = min(float(torque_cap_nm), spec.planar_axis_torque_nm)
    torque = np.asarray(torque_xy, dtype=float).copy()
    if spec.shared_torque_vector:
        magnitude = float(np.linalg.norm(torque))
        if magnitude > cap and magnitude > 0.0:
            torque *= cap / magnitude
    else:
        torque = np.clip(torque, -cap, cap)
    if spec.kind == "sphero_diff":
        torque[1] = 0.0
    return torque


@dataclass
class PlanarRun:
    spec: ArchitectureSpec
    time_s: np.ndarray
    state: np.ndarray
    torque_xy_nm: np.ndarray
    reference_xy_m: np.ndarray
    target_xy_m: tuple[float, float]
    reference_end_time_s: float


@dataclass
class TranslationMetrics:
    final_position_error_mm: float
    settling_time_s: float
    task_time_s: float
    max_total_tilt_deg: float
    max_speed_m_s: float
    max_acceleration_m_s2: float
    max_axis_torque_mnm: float
    max_head_shear_n: float
    torque_saturated_fraction: float


def simulate_planar_waypoint(
    spec: ArchitectureSpec,
    params: PhysicalParameters,
    target_xy: tuple[float, float],
    *,
    move_duration_s: float = 1.5,
    duration_s: float | None = None,
    sample_rate_hz: float = 300.0,
    torque_cap_nm: float = 0.03,
) -> PlanarRun:
    duration_s = move_duration_s + 1.1 if duration_s is None else duration_s
    reference = MinimumJerkReference2D(target_xy=target_xy, start_time_s=0.2, duration_s=move_duration_s)
    controller = BenchmarkLQR(params)
    if np.max(np.real(controller.closed_loop_eigenvalues)) >= 0.0:
        raise ValueError("benchmark LQR is unstable")

    def rhs(_time: float, state: np.ndarray) -> np.ndarray:
        raw = controller.torques(state, reference.at(_time))
        torque = saturate_planar_torque(raw, spec, torque_cap_nm)
        x_plane = planar_dynamics(state[:4], torque[0], params)
        y_plane = planar_dynamics(state[4:], torque[1], params)
        return np.concatenate((x_plane, y_plane))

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
    torque = np.zeros((len(t_eval), 2))
    reference_xy = np.zeros((len(t_eval), 2))
    for index, (time_s, row) in enumerate(zip(t_eval, state, strict=True)):
        ref = reference.at(time_s)
        torque[index] = saturate_planar_torque(controller.torques(row, ref), spec, torque_cap_nm)
        reference_xy[index] = (ref.x, ref.y)

    return PlanarRun(
        spec=spec,
        time_s=t_eval,
        state=state,
        torque_xy_nm=torque,
        reference_xy_m=reference_xy,
        target_xy_m=target_xy,
        reference_end_time_s=reference.end_time_s,
    )


def evaluate_planar_run(
    run: PlanarRun,
    params: PhysicalParameters,
    torque_cap_nm: float,
    *,
    added_task_time_s: float = 0.0,
) -> TranslationMetrics:
    target = np.asarray(run.target_xy_m, dtype=float)
    position = run.state[:, [0, 4]]
    position_error = np.linalg.norm(position - target, axis=1)
    final_error = float(position_error[-1])
    beyond = np.flatnonzero((position_error > 0.005) & (run.time_s >= run.reference_end_time_s))
    if position_error[-1] > 0.005:
        settling = float("nan")
        task_time = float("nan")
    elif len(beyond) == 0:
        settling = 0.0
        task_time = float(run.reference_end_time_s + added_task_time_s)
    else:
        settling = float(run.time_s[beyond[-1]] - run.reference_end_time_s)
        task_time = float(run.reference_end_time_s + settling + added_task_time_s)

    total_tilt = np.linalg.norm(run.state[:, [2, 6]], axis=1)
    speed = np.linalg.norm(run.state[:, [1, 5]], axis=1)
    acceleration = np.zeros_like(speed)
    for index, row in enumerate(run.state):
        torque = run.torque_xy_nm[index]
        acceleration[index] = np.linalg.norm(
            [planar_dynamics(row[:4], torque[0], params)[1], planar_dynamics(row[4:], torque[1], params)[1]]
        )
    saturation_limit = min(torque_cap_nm, run.spec.planar_axis_torque_nm) - 1e-9
    if run.spec.shared_torque_vector:
        saturated = np.linalg.norm(run.torque_xy_nm, axis=1) >= saturation_limit
    else:
        saturated = np.max(np.abs(run.torque_xy_nm), axis=1) >= saturation_limit

    return TranslationMetrics(
        final_position_error_mm=1000.0 * final_error,
        settling_time_s=settling,
        task_time_s=task_time,
        max_total_tilt_deg=float(np.rad2deg(np.max(total_tilt))),
        max_speed_m_s=float(np.max(speed)),
        max_acceleration_m_s2=float(np.max(acceleration)),
        max_axis_torque_mnm=float(np.max(np.abs(run.torque_xy_nm)) * 1000.0),
        max_head_shear_n=float(params.payload_mass_kg * np.max(acceleration)),
        torque_saturated_fraction=float(np.mean(saturated)),
    )


def yaw_time_s(
    angle_rad: float,
    inertia_kgm2: float,
    torque_nm: float,
    rate_limit_rad_s: float,
) -> tuple[float, float]:
    """Bang-bang/trapezoidal yaw time and peak rate for a torque-limited joint."""
    angle = abs(float(angle_rad))
    if angle == 0.0:
        return 0.0, 0.0
    if torque_nm <= 0.0 or rate_limit_rad_s <= 0.0:
        return math.inf, math.inf
    alpha = torque_nm / inertia_kgm2
    time_to_limit = rate_limit_rad_s / alpha
    angle_during_accel = 0.5 * rate_limit_rad_s * time_to_limit
    if 2.0 * angle_during_accel >= angle:
        elapsed = 2.0 * math.sqrt(angle / alpha)
        peak = math.sqrt(angle * alpha)
    else:
        elapsed = 2.0 * time_to_limit + (angle - 2.0 * angle_during_accel) / rate_limit_rad_s
        peak = rate_limit_rad_s
    return elapsed, peak


def shell_ground_yaw_resistance_nm(
    plant: PhysicalParameters,
    geometry: ActuatorGeometry,
) -> float:
    total_mass = plant.shell_mass_kg + plant.internal_mass_kg + plant.payload_mass_kg
    return (
        geometry.shell_ground_friction
        * total_mass
        * plant.gravity_m_s2
        * geometry.shell_ground_contact_radius_m
    )


def magnetic_head_yaw_step(
    coupling: MagneticCoupling,
    *,
    target_yaw_rad: float = math.pi / 2.0,
    duration_s: float = 1.5,
    dt_s: float = 0.0005,
) -> dict[str, float | bool | str]:
    """Euler-integrate stick-slip head yaw under a prescribed mast yaw profile."""
    steps = round(duration_s / dt_s) + 1
    yaw = 0.0
    rate = 0.0
    breakaway = coupling.breakaway_friction_torque_nm()
    dynamic_friction = breakaway * 0.85
    rows = []
    detached = False
    stuck_time = 0.0
    max_abs_relative = 0.0
    max_abs_rate = 0.0

    for index in range(steps):
        t = index * dt_s
        u = min(1.0, t / duration_s)
        shape = 10.0 * u**3 - 15.0 * u**4 + 6.0 * u**5
        mast_yaw = target_yaw_rad * shape
        relative = mast_yaw - yaw
        magnetic_torque = coupling.yaw_torque_nm(relative)
        magnet_offset = coupling.magnet_radius_m * abs(math.sin(relative))
        detached = detached or magnet_offset > coupling.detach_lateral_m
        if detached:
            magnetic_torque = 0.0

        if abs(rate) < 1e-6 and abs(magnetic_torque) < breakaway:
            acceleration = 0.0
            rate = 0.0
            stuck_time += dt_s
            stuck = True
        else:
            friction_direction = rate if abs(rate) > 1e-6 else magnetic_torque
            friction = dynamic_friction * (1.0 if friction_direction >= 0.0 else -1.0)
            acceleration = (magnetic_torque - friction - 0.0002 * rate) / coupling.head_inertia_z_kgm2
            stuck = False

        if index < steps - 1:
            rate += acceleration * dt_s
            yaw += rate * dt_s
        max_abs_relative = max(max_abs_relative, abs(relative))
        max_abs_rate = max(max_abs_rate, abs(rate))
        rows.append((t, mast_yaw, yaw, relative, magnetic_torque, stuck))

    final_error = rows[-1][1] - rows[-1][2]
    return {
        "target_yaw_deg": float(np.rad2deg(target_yaw_rad)),
        "final_head_yaw_deg": float(np.rad2deg(rows[-1][2])),
        "final_error_deg": float(np.rad2deg(final_error)),
        "max_relative_deg": float(np.rad2deg(max_abs_relative)),
        "max_rate_dps": float(np.rad2deg(max_abs_rate)),
        "stuck_fraction": float(min(1.0, stuck_time / duration_s)),
        "detached": bool(detached),
        "breakaway_friction_mnm": float(breakaway * 1000.0),
        "max_magnetic_torque_mnm": float(max(abs(row[4]) for row in rows) * 1000.0),
        "followed": bool(abs(final_error) < math.radians(10.0) and not detached),
    }


def compare_architectures(
    *,
    target_xy: tuple[float, float] = (0.08, -0.04),
    move_duration_s: float = 1.5,
    torque_cap_nm: float = 0.03,
) -> dict[str, object]:
    plant = production_plant_params()
    geometry = ActuatorGeometry()
    specs = architecture_specs(plant, geometry)
    distance = float(np.linalg.norm(target_xy))
    bearing = math.atan2(target_xy[1], target_xy[0])
    yaw_inertia = 0.0015  # shell plus ballasted chassis, conservative rigid-assembly estimate
    ground_yaw = shell_ground_yaw_resistance_nm(plant, geometry)

    translation_rows: dict[str, object] = {}
    for key, spec in specs.items():
        if spec.kind == "sphero_diff":
            straight_spec = replace(spec, kind="cross_omni")
            run = simulate_planar_waypoint(
                straight_spec,
                plant,
                (distance, 0.0),
                move_duration_s=move_duration_s,
                torque_cap_nm=torque_cap_nm,
            )
            yaw_angle = abs(bearing)
            one_way_yaw, peak_rate = yaw_time_s(
                yaw_angle,
                yaw_inertia,
                max(spec.yaw_torque_nm - ground_yaw, 0.0),
                spec.yaw_rate_limit_rad_s,
            )
            metrics = evaluate_planar_run(run, plant, torque_cap_nm, added_task_time_s=2.0 * one_way_yaw)
            translation_rows[key] = {
                "spec": asdict(spec),
                "metrics": asdict(metrics),
                "straight_distance_m": distance,
                "bearing_deg": float(np.rad2deg(bearing)),
                "one_way_yaw_time_s": one_way_yaw,
                "peak_yaw_rate_dps": float(np.rad2deg(peak_rate)) if math.isfinite(peak_rate) else math.inf,
                "max_face_error_without_mast_yaw_deg": float(abs(np.rad2deg(bearing))),
            }
        else:
            run = simulate_planar_waypoint(
                spec,
                plant,
                target_xy,
                move_duration_s=move_duration_s,
                torque_cap_nm=torque_cap_nm,
            )
            metrics = evaluate_planar_run(run, plant, torque_cap_nm)
            translation_rows[key] = {
                "spec": asdict(spec),
                "metrics": asdict(metrics),
                "straight_distance_m": distance,
                "bearing_deg": float(np.rad2deg(bearing)),
                "one_way_yaw_time_s": 0.0 if not spec.controlled_yaw else None,
                "max_face_error_without_mast_yaw_deg": 0.0 if spec.holonomic else None,
            }

    yaw_rows: dict[str, object] = {}
    for key, spec in specs.items():
        net_yaw_torque = max(spec.yaw_torque_nm - ground_yaw, 0.0) if spec.controlled_yaw else 0.0
        yaw_90, yaw_peak = yaw_time_s(math.pi / 2.0, yaw_inertia, net_yaw_torque, spec.yaw_rate_limit_rad_s)
        yaw_rows[key] = {
            "controlled_yaw": spec.controlled_yaw,
            "ideal_yaw_torque_mnm": spec.yaw_torque_nm * 1000.0,
            "ground_resistance_mnm": ground_yaw * 1000.0,
            "net_yaw_torque_mnm": net_yaw_torque * 1000.0,
            "turn_90_time_s": yaw_90,
            "turn_90_peak_rate_dps": float(np.rad2deg(yaw_peak)) if math.isfinite(yaw_peak) else math.inf,
            "parasitic_only": bool(key == "cross_omni" and spec.yaw_torque_nm > 0.0),
        }

    coupling = MagneticCoupling()
    mast_yaw_cases = {
        "nominal_total_pair_r12mm": coupling,
        "low_friction_radius_r8mm": replace(coupling, pad_effective_radius_m=0.008),
        "per_magnet_interpretation_x2": replace(coupling, torque_scale=2.0),
        "optimistic_x2_r8mm": replace(coupling, torque_scale=2.0, pad_effective_radius_m=0.008),
    }
    mast_yaw_rows = {
        label: magnetic_head_yaw_step(case)
        for label, case in mast_yaw_cases.items()
    }

    lateral_5mm = coupling.lateral_force_n(0.005)
    retention_rows: dict[str, object] = {}
    for key, row in translation_rows.items():
        metrics = row["metrics"]
        max_accel = metrics["max_acceleration_m_s2"]
        retention_rows[key] = {
            "max_acceleration_m_s2": max_accel,
            "head_shear_at_max_accel_n": plant.payload_mass_kg * max_accel,
            "magnetic_restore_5mm_n": lateral_5mm,
            "static_shear_margin_at_5mm": lateral_5mm / max(plant.payload_mass_kg * max_accel, 1e-9),
            "normal_force_over_ballasted_internal_weight": coupling.normal_force_n / (plant.internal_mass_kg * plant.gravity_m_s2),
        }

    return {
        "assumptions": {
            "target_xy_m": target_xy,
            "move_duration_s": move_duration_s,
            "torque_cap_nm": torque_cap_nm,
            "plant": asdict(plant),
            "actuator_geometry": asdict(geometry),
            "magnetic_coupling": asdict(coupling),
            "yaw_inertia_kgm2": yaw_inertia,
            "notes": [
                "Planar translation uses the existing first-principles rolling-sphere plant, not production firmware.",
                "Cross-omni yaw torque is only a parasitic upper bound; ideal controlled yaw is zero.",
                "Pendulum drive is modeled as one 50:1 N20 gearmotor per tilt axis acting directly at the pivot.",
                "Magnetic yaw torque treats the published lateral forces as the total force of the two-magnet pair.",
            ],
        },
        "translation": translation_rows,
        "yaw_authority": yaw_rows,
        "mast_yaw_head_follow": mast_yaw_rows,
        "retention": retention_rows,
    }
