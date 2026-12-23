"""Reduced-order yaw coupling model for a differential-drive spherical robot.

The model separates the internal chassis from the outer shell. Wheel torque is
an internal reaction torque between those bodies, while the ground can transmit
only a stick-slip friction torque to the shell. It is intended for sensitivity
analysis and experiment design, not as a substitute for a multibody contact
simulation or hardware measurement.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, replace

import numpy as np

from .diff_drive_stability import StabilityParameters
from .drive_architectures import ActuatorGeometry


@dataclass(frozen=True)
class YawCouplingParameters:
    chassis_inertia_z_kgm2: float
    shell_inertia_z_kgm2: float
    total_mass_kg: float
    wheel_radius_m: float
    track_width_m: float
    motor_rated_torque_nm: float
    motor_stall_torque_nm: float
    motor_no_load_speed_rad_s: float
    wheel_shell_friction: float
    wheel_normal_per_wheel_n: float
    shell_ground_friction: float
    shell_ground_contact_radius_m: float
    chassis_viscous_damping_nm_s_per_rad: float = 0.00002
    shell_viscous_damping_nm_s_per_rad: float = 0.00005
    ground_dynamic_friction_scale: float = 0.85
    usable_stall_torque_fraction: float = 0.437
    gravity_m_s2: float = 9.81

    def __post_init__(self) -> None:
        positive = {
            "chassis_inertia_z_kgm2": self.chassis_inertia_z_kgm2,
            "shell_inertia_z_kgm2": self.shell_inertia_z_kgm2,
            "total_mass_kg": self.total_mass_kg,
            "wheel_radius_m": self.wheel_radius_m,
            "track_width_m": self.track_width_m,
            "motor_rated_torque_nm": self.motor_rated_torque_nm,
            "motor_stall_torque_nm": self.motor_stall_torque_nm,
            "motor_no_load_speed_rad_s": self.motor_no_load_speed_rad_s,
            "wheel_shell_friction": self.wheel_shell_friction,
            "wheel_normal_per_wheel_n": self.wheel_normal_per_wheel_n,
            "shell_ground_friction": self.shell_ground_friction,
            "shell_ground_contact_radius_m": self.shell_ground_contact_radius_m,
        }
        for name, value in positive.items():
            if value <= 0.0:
                raise ValueError(f"{name} must be positive")
        nonnegative = {
            "chassis_viscous_damping_nm_s_per_rad": self.chassis_viscous_damping_nm_s_per_rad,
            "shell_viscous_damping_nm_s_per_rad": self.shell_viscous_damping_nm_s_per_rad,
            "ground_dynamic_friction_scale": self.ground_dynamic_friction_scale,
            "usable_stall_torque_fraction": self.usable_stall_torque_fraction,
        }
        for name, value in nonnegative.items():
            if value < 0.0:
                raise ValueError(f"{name} must be nonnegative")

    @property
    def static_ground_torque_nm(self) -> float:
        return (
            self.shell_ground_friction
            * self.total_mass_kg
            * self.gravity_m_s2
            * self.shell_ground_contact_radius_m
        )

    @property
    def dynamic_ground_torque_nm(self) -> float:
        return self.static_ground_torque_nm * self.ground_dynamic_friction_scale

    @property
    def traction_couple_torque_nm(self) -> float:
        tangential_force = self.wheel_shell_friction * self.wheel_normal_per_wheel_n
        return tangential_force * self.track_width_m

    def motor_speed_rad_s(self, relative_yaw_rate_rad_s: float) -> float:
        contact_speed_m_s = abs(relative_yaw_rate_rad_s) * self.track_width_m / 2.0
        return contact_speed_m_s / self.wheel_radius_m

    def motor_couple_torque_nm(self, relative_yaw_rate_rad_s: float) -> float:
        motor_speed = self.motor_speed_rad_s(relative_yaw_rate_rad_s)
        if motor_speed >= self.motor_no_load_speed_rad_s:
            return 0.0
        speed_scale = 1.0 - motor_speed / self.motor_no_load_speed_rad_s
        wheel_torque = self.motor_stall_torque_nm * self.usable_stall_torque_fraction * speed_scale
        return wheel_torque / self.wheel_radius_m * self.track_width_m

    def available_couple_torque_nm(self, relative_yaw_rate_rad_s: float) -> float:
        return min(
            self.motor_couple_torque_nm(relative_yaw_rate_rad_s),
            self.traction_couple_torque_nm,
        )


@dataclass(frozen=True)
class YawProfileTrace:
    time_s: np.ndarray
    chassis_angle_rad: np.ndarray
    chassis_rate_rad_s: np.ndarray
    required_torque_nm: np.ndarray
    available_torque_nm: np.ndarray
    torque_margin_nm: np.ndarray
    relative_yaw_rate_rad_s: np.ndarray
    shell_angle_rad: np.ndarray
    shell_rate_rad_s: np.ndarray
    shell_stuck: np.ndarray
    motor_speed_rad_s: np.ndarray
    profile_end_index: int


@dataclass(frozen=True)
class YawProfileEvaluation:
    duration_s: float
    feasible: bool
    min_torque_margin_mnm: float
    max_required_torque_mnm: float
    max_available_torque_mnm: float
    max_relative_yaw_rate_dps: float
    max_shell_rate_dps: float
    shell_angle_at_profile_end_deg: float
    shell_angle_after_settle_deg: float
    final_shell_rate_dps: float
    shell_stuck_fraction: float
    peak_motor_speed_rad_s: float


@dataclass(frozen=True)
class YawSensitivityRow:
    case: str
    chassis_inertia_z_kgm2: float
    usable_stall_torque_fraction: float
    shell_ground_friction: float
    ground_contact_radius_mm: float
    feasible: bool
    minimum_duration_s: float
    min_torque_margin_mnm: float
    max_required_torque_mnm: float
    max_relative_yaw_rate_dps: float
    max_shell_rate_dps: float
    shell_angle_at_profile_end_deg: float
    shell_angle_after_settle_deg: float
    shell_stuck_fraction: float


def default_yaw_parameters() -> YawCouplingParameters:
    plant = StabilityParameters().plant()
    geometry = ActuatorGeometry()
    shell_inertia = 2.0 / 3.0 * plant.shell_mass_kg * plant.radius_m**2
    # MG12A06E-060310-50 datasheet: 6 V, 50:1, no-load 310 rpm,
    # rated 180 rpm at 0.35 kgf*cm, stall torque 0.8 kgf*cm.
    stall_torque_nm = 0.8 * 0.0980665
    return YawCouplingParameters(
        chassis_inertia_z_kgm2=plant.internal_inertia_kgm2,
        shell_inertia_z_kgm2=shell_inertia,
        total_mass_kg=plant.shell_mass_kg + plant.internal_mass_kg + plant.payload_mass_kg,
        wheel_radius_m=geometry.diff_wheel_radius_m,
        track_width_m=geometry.diff_track_width_m,
        motor_rated_torque_nm=geometry.motor_rated_torque_nm,
        motor_stall_torque_nm=stall_torque_nm,
        motor_no_load_speed_rad_s=geometry.motor_no_load_speed_rad_s,
        wheel_shell_friction=geometry.wheel_shell_friction,
        wheel_normal_per_wheel_n=plant.internal_mass_kg * plant.gravity_m_s2 / 2.0,
        shell_ground_friction=geometry.shell_ground_friction,
        shell_ground_contact_radius_m=geometry.shell_ground_contact_radius_m,
        usable_stall_torque_fraction=geometry.motor_rated_torque_nm / stall_torque_nm,
    )


def minimum_jerk_profile(
    angle_rad: float,
    duration_s: float,
    dt_s: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    if angle_rad <= 0.0:
        raise ValueError("angle_rad must be positive")
    if duration_s <= 0.0:
        raise ValueError("duration_s must be positive")
    if dt_s <= 0.0:
        raise ValueError("dt_s must be positive")
    steps = round(duration_s / dt_s) + 1
    time = np.linspace(0.0, duration_s, steps)
    u = np.clip(time / duration_s, 0.0, 1.0)
    theta = angle_rad * (10.0 * u**3 - 15.0 * u**4 + 6.0 * u**5)
    omega = angle_rad / duration_s * (30.0 * u**2 - 60.0 * u**3 + 30.0 * u**4)
    alpha = angle_rad / duration_s**2 * (60.0 * u - 180.0 * u**2 + 120.0 * u**3)
    return time, theta, omega, alpha


def simulate_shell_response(
    params: YawCouplingParameters,
    time_s: np.ndarray,
    chassis_torque_nm: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Integrate shell yaw under reaction torque and stick-slip ground friction."""
    if len(time_s) != len(chassis_torque_nm):
        raise ValueError("time and torque arrays must have the same length")
    count = len(time_s)
    omega = np.zeros(count)
    theta = np.zeros(count)
    stuck = np.ones(count, dtype=bool)
    static_limit = params.static_ground_torque_nm
    dynamic_limit = params.dynamic_ground_torque_nm

    for index in range(count - 1):
        dt = float(time_s[index + 1] - time_s[index])
        drive_torque = -float(chassis_torque_nm[index])
        is_stuck = bool(stuck[index])
        if is_stuck:
            if abs(drive_torque) <= static_limit:
                alpha = 0.0
            else:
                direction = 1.0 if drive_torque >= 0.0 else -1.0
                alpha = (drive_torque - direction * dynamic_limit) / params.shell_inertia_z_kgm2
                is_stuck = False
        else:
            rate = omega[index]
            ground_torque = 0.0 if abs(rate) < 1e-12 else -math.copysign(dynamic_limit, rate)
            alpha = (
                drive_torque + ground_torque - params.shell_viscous_damping_nm_s_per_rad * rate
            ) / params.shell_inertia_z_kgm2

        next_omega = omega[index] + alpha * dt
        if not is_stuck and omega[index] * next_omega < 0.0 and abs(drive_torque) <= static_limit:
            next_omega = 0.0
            is_stuck = True
        omega[index + 1] = next_omega
        theta[index + 1] = theta[index] + next_omega * dt
        stuck[index + 1] = is_stuck

    return theta, omega, stuck


def build_minimum_jerk_yaw_trace(
    params: YawCouplingParameters,
    *,
    angle_rad: float = math.pi / 2.0,
    duration_s: float,
    dt_s: float = 0.0005,
    settle_s: float = 0.75,
) -> YawProfileTrace:
    profile_time, profile_theta, profile_omega, profile_alpha = minimum_jerk_profile(angle_rad, duration_s, dt_s)
    required_profile = (
        params.chassis_inertia_z_kgm2 * profile_alpha
        + params.chassis_viscous_damping_nm_s_per_rad * profile_omega
    )
    profile_end_index = len(profile_time) - 1

    settle_steps = max(0, round(settle_s / dt_s))
    time = np.concatenate([profile_time, profile_time[-1] + dt_s * np.arange(1, settle_steps + 1)])
    chassis_angle = np.concatenate([profile_theta, np.full(settle_steps, profile_theta[-1])])
    chassis_rate = np.concatenate([profile_omega, np.zeros(settle_steps)])
    required = np.concatenate([required_profile, np.zeros(settle_steps)])

    shell_theta, shell_omega, shell_stuck = simulate_shell_response(params, time, required)
    relative_rate = chassis_rate - shell_omega
    available = np.array([params.available_couple_torque_nm(rate) for rate in relative_rate])
    motor_speed = np.array([params.motor_speed_rad_s(rate) for rate in relative_rate])
    margin = available - np.abs(required)

    return YawProfileTrace(
        time_s=time,
        chassis_angle_rad=chassis_angle,
        chassis_rate_rad_s=chassis_rate,
        required_torque_nm=required,
        available_torque_nm=available,
        torque_margin_nm=margin,
        relative_yaw_rate_rad_s=relative_rate,
        shell_angle_rad=shell_theta,
        shell_rate_rad_s=shell_omega,
        shell_stuck=shell_stuck,
        motor_speed_rad_s=motor_speed,
        profile_end_index=profile_end_index,
    )


def evaluate_minimum_jerk_yaw(
    params: YawCouplingParameters,
    *,
    angle_rad: float = math.pi / 2.0,
    duration_s: float,
    dt_s: float = 0.0005,
    settle_s: float = 0.75,
) -> YawProfileEvaluation:
    trace = build_minimum_jerk_yaw_trace(
        params,
        angle_rad=angle_rad,
        duration_s=duration_s,
        dt_s=dt_s,
        settle_s=settle_s,
    )
    end = trace.profile_end_index + 1
    margin = trace.torque_margin_nm[:end]
    relative_rate = trace.relative_yaw_rate_rad_s[:end]
    shell_rate_during_profile = trace.shell_rate_rad_s[:end]
    shell_stuck_during_profile = trace.shell_stuck[:end]

    return YawProfileEvaluation(
        duration_s=duration_s,
        feasible=bool(np.all(margin >= 0.0)),
        min_torque_margin_mnm=float(np.min(margin) * 1000.0),
        max_required_torque_mnm=float(np.max(np.abs(trace.required_torque_nm[:end])) * 1000.0),
        max_available_torque_mnm=float(np.max(trace.available_torque_nm[:end]) * 1000.0),
        max_relative_yaw_rate_dps=float(np.rad2deg(np.max(np.abs(relative_rate)))),
        max_shell_rate_dps=float(np.rad2deg(np.max(np.abs(shell_rate_during_profile)))),
        shell_angle_at_profile_end_deg=float(np.rad2deg(trace.shell_angle_rad[trace.profile_end_index])),
        shell_angle_after_settle_deg=float(np.rad2deg(trace.shell_angle_rad[-1])),
        final_shell_rate_dps=float(np.rad2deg(trace.shell_rate_rad_s[-1])),
        shell_stuck_fraction=float(np.mean(shell_stuck_during_profile)),
        peak_motor_speed_rad_s=float(np.max(trace.motor_speed_rad_s[:end])),
    )


def minimum_feasible_duration_s(
    params: YawCouplingParameters,
    *,
    angle_rad: float = math.pi / 2.0,
    lower_s: float = 0.2,
    upper_s: float = 3.0,
    dt_s: float = 0.0005,
    tolerance_s: float = 0.01,
) -> tuple[float, YawProfileEvaluation]:
    upper = evaluate_minimum_jerk_yaw(params, angle_rad=angle_rad, duration_s=upper_s, dt_s=dt_s)
    if not upper.feasible:
        return math.inf, upper
    low = lower_s
    high = upper_s
    best = upper
    while high - low > tolerance_s:
        mid = (low + high) / 2.0
        evaluation = evaluate_minimum_jerk_yaw(params, angle_rad=angle_rad, duration_s=mid, dt_s=dt_s)
        if evaluation.feasible:
            best = evaluation
            high = mid
        else:
            low = mid
    final = evaluate_minimum_jerk_yaw(params, angle_rad=angle_rad, duration_s=high, dt_s=dt_s)
    return high, final if final.feasible else best


def minimum_stick_duration_s(
    params: YawCouplingParameters,
    *,
    angle_rad: float = math.pi / 2.0,
    lower_s: float = 0.2,
    upper_s: float = 3.0,
    dt_s: float = 0.0005,
    tolerance_s: float = 0.005,
) -> float:
    """Shortest profile whose required torque stays below shell static ground friction."""
    upper = evaluate_minimum_jerk_yaw(params, angle_rad=angle_rad, duration_s=upper_s, dt_s=dt_s)
    static_limit_mnm = params.static_ground_torque_nm * 1000.0
    if upper.max_required_torque_mnm > static_limit_mnm:
        return math.inf
    low = lower_s
    high = upper_s
    while high - low > tolerance_s:
        mid = (low + high) / 2.0
        evaluation = evaluate_minimum_jerk_yaw(params, angle_rad=angle_rad, duration_s=mid, dt_s=dt_s)
        if evaluation.max_required_torque_mnm <= static_limit_mnm:
            high = mid
        else:
            low = mid
    return high


def sensitivity_cases(base: YawCouplingParameters | None = None) -> dict[str, YawCouplingParameters]:
    base = default_yaw_parameters() if base is None else base
    return {
        "nominal": base,
        "high_inertia": replace(base, chassis_inertia_z_kgm2=base.chassis_inertia_z_kgm2 * 1.25),
        "low_inertia": replace(base, chassis_inertia_z_kgm2=base.chassis_inertia_z_kgm2 * 0.75),
        "low_motor_torque": replace(base, usable_stall_torque_fraction=base.usable_stall_torque_fraction * 0.75),
        "high_motor_torque": replace(base, usable_stall_torque_fraction=min(0.75, base.usable_stall_torque_fraction * 1.5)),
        "low_ground_friction": replace(base, shell_ground_friction=base.shell_ground_friction * 0.5),
        "high_ground_friction": replace(base, shell_ground_friction=base.shell_ground_friction * 1.5),
        "small_ground_contact": replace(base, shell_ground_contact_radius_m=base.shell_ground_contact_radius_m * 0.5),
        "large_ground_contact": replace(base, shell_ground_contact_radius_m=base.shell_ground_contact_radius_m * 1.5),
        "conservative_combination": replace(
            base,
            chassis_inertia_z_kgm2=base.chassis_inertia_z_kgm2 * 1.25,
            usable_stall_torque_fraction=base.usable_stall_torque_fraction * 0.75,
            shell_ground_friction=base.shell_ground_friction * 0.5,
            shell_ground_contact_radius_m=base.shell_ground_contact_radius_m * 0.5,
        ),
        "favorable_combination": replace(
            base,
            chassis_inertia_z_kgm2=base.chassis_inertia_z_kgm2 * 0.75,
            usable_stall_torque_fraction=min(0.75, base.usable_stall_torque_fraction * 1.5),
            shell_ground_friction=base.shell_ground_friction * 1.5,
            shell_ground_contact_radius_m=base.shell_ground_contact_radius_m * 1.5,
        ),
    }


def sensitivity_row(
    case: str,
    params: YawCouplingParameters,
    *,
    angle_rad: float,
    dt_s: float,
) -> YawSensitivityRow:
    duration, evaluation = minimum_feasible_duration_s(params, angle_rad=angle_rad, dt_s=dt_s)
    return YawSensitivityRow(
        case=case,
        chassis_inertia_z_kgm2=params.chassis_inertia_z_kgm2,
        usable_stall_torque_fraction=params.usable_stall_torque_fraction,
        shell_ground_friction=params.shell_ground_friction,
        ground_contact_radius_mm=params.shell_ground_contact_radius_m * 1000.0,
        feasible=math.isfinite(duration),
        minimum_duration_s=duration,
        min_torque_margin_mnm=evaluation.min_torque_margin_mnm,
        max_required_torque_mnm=evaluation.max_required_torque_mnm,
        max_relative_yaw_rate_dps=evaluation.max_relative_yaw_rate_dps,
        max_shell_rate_dps=evaluation.max_shell_rate_dps,
        shell_angle_at_profile_end_deg=evaluation.shell_angle_at_profile_end_deg,
        shell_angle_after_settle_deg=evaluation.shell_angle_after_settle_deg,
        shell_stuck_fraction=evaluation.shell_stuck_fraction,
    )


def run_sensitivity(
    *,
    angle_rad: float = math.pi / 2.0,
    dt_s: float = 0.0005,
) -> dict[str, object]:
    rows = [
        sensitivity_row(case, params, angle_rad=angle_rad, dt_s=dt_s)
        for case, params in sensitivity_cases().items()
    ]
    return {
        "model": "two_inertia_reaction_torque_with_shell_ground_stick_slip",
        "target_yaw_deg": float(np.rad2deg(angle_rad)),
        "parameters": asdict(default_yaw_parameters()),
        "cases": [asdict(row) for row in rows],
    }
