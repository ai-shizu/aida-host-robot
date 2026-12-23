"""Screen stability upgrades for the production two-wheel differential cart.

This is a reduced-order comparison model, not a replacement for the MuJoCo
contact model or hardware measurements.  It combines the PR #33 planar
rolling-sphere plant with the PR #34 two-wheel geometry and the magnetic
coupling calibration used by the earlier simulations.  The purpose is to rank
stability measures under one reproducible disturbance scenario before the
physical cart exists.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, replace

import numpy as np
from scipy.linalg import eigvals, solve_continuous_are

from .controller import MinimumJerkReference2D
from .drive_architectures import MagneticCoupling
from .model import (
    PRODUCTION_DIFF_COM_OFFSET_M,
    PRODUCTION_DIFF_INTERNAL_INERTIA_KGM2,
    PRODUCTION_DIFF_INTERNAL_MASS_KG,
    PRODUCTION_DIFF_WHEEL_RADIUS_M,
    PRODUCTION_HEAD_MASS_KG,
    PhysicalParameters,
    linearized_plant,
)


@dataclass(frozen=True)
class StabilityParameters:
    """Explicit physical and control inputs for one simulated cart."""

    sphere_radius_m: float = 0.075
    shell_mass_kg: float = 0.22
    internal_mass_kg: float = PRODUCTION_DIFF_INTERNAL_MASS_KG
    head_mass_kg: float = PRODUCTION_HEAD_MASS_KG
    com_offset_m: float = PRODUCTION_DIFF_COM_OFFSET_M
    internal_inertia_kgm2: float = PRODUCTION_DIFF_INTERNAL_INERTIA_KGM2
    rolling_damping_n_s_per_m: float = 0.08
    tilt_damping_nm_s_per_rad: float = 0.0015
    torque_limit_nm: float = 0.030
    wheel_radius_m: float = PRODUCTION_DIFF_WHEEL_RADIUS_M
    gravity_m_s2: float = 9.81

    caster_tilt_stiffness_nm_per_rad: float = 0.0
    caster_tilt_damping_nm_s_per_rad: float = 0.0
    caster_rolling_resistance_n_s_per_m: float = 0.0
    traction_noise_nm: float = 0.0018
    traction_noise_tau_s: float = 0.045
    bump_torque_nm: float = 0.0055

    reference_profile: str = "trapezoid"
    imu_sway_damping_scale: float = 0.0

    yaw_servo: bool = False
    yaw_servo_feedback: str = "open_loop_chassis"
    initial_head_yaw_rad: float = 0.0
    yaw_servo_time_constant_s: float = 0.055
    yaw_servo_rate_limit_rad_s: float = 5.0
    yaw_servo_angle_limit_rad: float = math.radians(60.0)
    head_yaw_damping_nm_s_per_rad: float = 0.00012

    magnet_spacing_m: float = 0.0165
    magnet_normal_force_n: float = 1.01
    magnet_lateral_force_scale: float = 1.0
    magnet_yaw_residual_alignment: float = 0.0
    head_shell_friction: float = 0.15
    pad_effective_radius_m: float = 0.012
    head_lateral_damping_n_s_per_m: float = 0.18
    mast_height_above_shell_center_m: float = 0.070

    def __post_init__(self) -> None:
        positive = {
            "sphere_radius_m": self.sphere_radius_m,
            "shell_mass_kg": self.shell_mass_kg,
            "internal_mass_kg": self.internal_mass_kg,
            "head_mass_kg": self.head_mass_kg,
            "com_offset_m": self.com_offset_m,
            "internal_inertia_kgm2": self.internal_inertia_kgm2,
            "torque_limit_nm": self.torque_limit_nm,
            "wheel_radius_m": self.wheel_radius_m,
            "magnet_spacing_m": self.magnet_spacing_m,
            "magnet_normal_force_n": self.magnet_normal_force_n,
        }
        for name, value in positive.items():
            if value <= 0.0:
                raise ValueError(f"{name} must be positive")
        if self.reference_profile not in {"trapezoid", "s_curve"}:
            raise ValueError("reference_profile must be trapezoid or s_curve")
        if not 0.0 <= self.magnet_yaw_residual_alignment <= 1.0:
            raise ValueError("magnet_yaw_residual_alignment must be between 0 and 1")
        if self.yaw_servo_feedback not in {"open_loop_chassis", "ideal_head"}:
            raise ValueError("yaw_servo_feedback must be open_loop_chassis or ideal_head")
        if self.yaw_servo_angle_limit_rad < 0.0:
            raise ValueError("yaw_servo_angle_limit_rad must be nonnegative")
        if self.magnet_lateral_force_scale <= 0.0:
            raise ValueError("magnet_lateral_force_scale must be positive")

    def plant(self) -> PhysicalParameters:
        return PhysicalParameters(
            radius_m=self.sphere_radius_m,
            shell_mass_kg=self.shell_mass_kg,
            internal_mass_kg=self.internal_mass_kg,
            payload_mass_kg=self.head_mass_kg,
            com_offset_m=self.com_offset_m,
            internal_inertia_kgm2=self.internal_inertia_kgm2,
            rolling_damping_n_s_per_m=self.rolling_damping_n_s_per_m
            + self.caster_rolling_resistance_n_s_per_m,
            tilt_damping_nm_s_per_rad=self.tilt_damping_nm_s_per_rad,
            torque_limit_nm=self.torque_limit_nm,
            wheel_radius_m=self.wheel_radius_m,
            motors_per_axis=2,
            gravity_m_s2=self.gravity_m_s2,
        )

    def magnetic_coupling(self) -> MagneticCoupling:
        return MagneticCoupling(
            head_mass_kg=self.head_mass_kg,
            magnet_spacing_m=self.magnet_spacing_m,
            normal_force_n=self.magnet_normal_force_n,
            detach_lateral_m=1.25 * self.magnet_spacing_m,
            head_shell_friction=self.head_shell_friction,
            pad_effective_radius_m=self.pad_effective_radius_m,
            torque_scale=self.magnet_lateral_force_scale,
            gravity_m_s2=self.gravity_m_s2,
        )


@dataclass(frozen=True)
class MeasureSpec:
    key: str
    label: str
    rationale: str
    apply: Callable[[StabilityParameters], StabilityParameters]

    def with_measure(self, params: StabilityParameters) -> StabilityParameters:
        return self.apply(params)


MEASURES: dict[str, MeasureSpec] = {
    "low_cg": MeasureSpec(
        key="low_cg",
        label="低重心バッテリー/バラスト",
        rationale="電池と錘を最下部へ分散配置し、復元トルクとピッチ慣性を増やす",
        apply=lambda p: replace(
            p,
            com_offset_m=0.041,
            internal_inertia_kgm2=0.00135,
        ),
    ),
    "passive_casters": MeasureSpec(
        key="passive_casters",
        label="前後パッシブボールキャスター",
        rationale="前後転覆モードに受動剛性と減衰を足す",
        apply=lambda p: replace(
            p,
            caster_tilt_stiffness_nm_per_rad=0.045,
            caster_tilt_damping_nm_s_per_rad=0.005,
            caster_rolling_resistance_n_s_per_m=0.018,
            traction_noise_nm=p.traction_noise_nm * 0.82,
        ),
    ),
    "spring_preload": MeasureSpec(
        key="spring_preload",
        label="ばね式車輪プリロード",
        rationale="接触荷重変動によるけん引ノイズを31%へ減らす",
        apply=lambda p: replace(
            p,
            traction_noise_nm=p.traction_noise_nm * 0.31,
        ),
    ),
    "s_curve": MeasureSpec(
        key="s_curve",
        label="S字加速度プロファイル",
        rationale="加速度段差による重心振り子励起を減らす",
        apply=lambda p: replace(p, reference_profile="s_curve"),
    ),
    "imu_sway_damping": MeasureSpec(
        key="imu_sway_damping",
        label="IMUスウェー減衰",
        rationale="傾き角速度を制御へ追加して揺れを積極減衰する",
        apply=lambda p: replace(p, imu_sway_damping_scale=1.0),
    ),
    "mast_yaw_servo": MeasureSpec(
        key="mast_yaw_servo",
        label="マスト頭部ヨーサーボ",
        rationale="磁石列をシャーシヨーへ逆方向へ回し、±60°の角度制限内で磁気結合ずれを減らす",
        apply=lambda p: replace(p, yaw_servo=True),
    ),
    "light_head": MeasureSpec(
        key="light_head",
        label="軽量ヘッド40g級",
        rationale="頭部慣性とパッド摩擦を下げる追加案",
        apply=lambda p: replace(p, head_mass_kg=0.040),
    ),
    "wide_magnet_spacing": MeasureSpec(
        key="wide_magnet_spacing",
        label="磁石間隔24mm",
        rationale="横ずれ許容量とヨー結合レバーアームを増やす追加案",
        apply=lambda p: replace(p, magnet_spacing_m=0.024),
    ),
    "low_yaw_friction_support": MeasureSpec(
        key="low_yaw_friction_support",
        label="低ヨー摩擦の頭部支点",
        rationale="パッド摩擦半径を4mm級へ下げ、磁気ヨー追従を助ける追加案",
        apply=lambda p: replace(p, pad_effective_radius_m=0.004),
    ),
}

CORE_MEASURE_KEYS = (
    "low_cg",
    "passive_casters",
    "spring_preload",
    "s_curve",
    "imu_sway_damping",
    "mast_yaw_servo",
)
EXTRA_MEASURE_KEYS = ("light_head", "wide_magnet_spacing", "low_yaw_friction_support")


def with_measures(base: StabilityParameters, keys: Iterable[str]) -> StabilityParameters:
    params = base
    for key in keys:
        params = MEASURES[key].with_measure(params)
    return params


class TrapezoidalReference1D:
    """Acceleration-limited trapezoidal or triangular position reference."""

    def __init__(
        self,
        distance_m: float,
        *,
        start_time_s: float,
        duration_s: float,
        accel_fraction: float = 0.22,
    ) -> None:
        if distance_m <= 0.0 or duration_s <= 0.0:
            raise ValueError("distance and duration must be positive")
        self.distance_m = float(distance_m)
        self.start_time_s = float(start_time_s)
        self.duration_s = float(duration_s)
        ramp = max(1e-6, min(duration_s / 2.0, accel_fraction * duration_s))
        cruise = duration_s - 2.0 * ramp
        velocity = distance_m / (cruise + ramp)
        if velocity <= 0.0 or not math.isfinite(velocity):
            raise ValueError("invalid trapezoid reference")
        self.ramp_s = ramp
        self.cruise_s = cruise
        self.peak_velocity_m_s = velocity
        self.acceleration_m_s2 = velocity / ramp
        self.end_time_s = self.start_time_s + duration_s

    def at(self, time_s: float) -> tuple[float, float]:
        t = time_s - self.start_time_s
        if t <= 0.0:
            return 0.0, 0.0
        if t >= self.duration_s:
            return self.distance_m, 0.0
        a = self.acceleration_m_s2
        v_peak = self.peak_velocity_m_s
        ramp = self.ramp_s
        cruise_end = self.duration_s - ramp
        if t < ramp:
            return 0.5 * a * t * t, a * t
        if t < cruise_end:
            pos = 0.5 * v_peak * ramp + v_peak * (t - ramp)
            return pos, v_peak
        down = t - cruise_end
        pos = self.distance_m - 0.5 * a * (ramp - down) ** 2
        vel = v_peak - a * down
        return pos, max(0.0, vel)


@dataclass(frozen=True)
class ControllerGains:
    position: float
    velocity: float
    tilt: float
    tilt_rate: float


def design_controller_gains(params: StabilityParameters) -> ControllerGains:
    plant = params.plant()
    a_matrix, b_matrix = linearized_plant(plant)
    q_matrix = np.diag(np.array([3000.0, 30.0, 100.0, 2.0]))
    r_matrix = np.array([[100.0]])
    riccati = solve_continuous_are(a_matrix, b_matrix, q_matrix, r_matrix)
    gain = np.asarray(np.linalg.solve(r_matrix, b_matrix.T @ riccati), dtype=float).reshape(-1)
    closed_loop = a_matrix - b_matrix @ gain.reshape(1, 4)
    if np.max(np.real(eigvals(closed_loop))) >= 0.0:
        raise ValueError("stability controller design is unstable")
    return ControllerGains(
        position=float(gain[0]),
        velocity=float(gain[1]),
        tilt=float(gain[2]),
        tilt_rate=float(gain[3]),
    )


@dataclass(frozen=True)
class ScenarioSpec:
    key: str
    duration_s: float
    translation_distance_m: float
    move_start_s: float
    move_duration_s: float
    yaw_angle_rad: float
    yaw_start_s: float
    yaw_duration_s: float


TRANSLATION_SCENARIO = ScenarioSpec(
    key="translation_bump",
    duration_s=4.0,
    translation_distance_m=0.12,
    move_start_s=0.25,
    move_duration_s=2.2,
    yaw_angle_rad=0.0,
    yaw_start_s=0.0,
    yaw_duration_s=1.0,
)
YAW_SCENARIO = ScenarioSpec(
    key="in_place_yaw",
    duration_s=3.0,
    translation_distance_m=0.0,
    move_start_s=0.0,
    move_duration_s=1.0,
    yaw_angle_rad=math.pi / 2.0,
    yaw_start_s=0.25,
    yaw_duration_s=1.25,
)
COMBINED_SCENARIO = ScenarioSpec(
    key="yaw_then_translation",
    duration_s=5.2,
    translation_distance_m=0.12,
    move_start_s=1.55,
    move_duration_s=2.2,
    yaw_angle_rad=math.pi / 2.0,
    yaw_start_s=0.25,
    yaw_duration_s=1.25,
)
SCENARIOS = (TRANSLATION_SCENARIO, YAW_SCENARIO, COMBINED_SCENARIO)


def _smooth_noise(
    rng: np.random.Generator,
    *,
    count: int,
    dt_s: float,
    sigma: float,
    tau_s: float,
) -> np.ndarray:
    if sigma == 0.0:
        return np.zeros(count)
    alpha = math.exp(-dt_s / tau_s)
    drive = sigma * math.sqrt(max(0.0, 1.0 - alpha * alpha))
    noise = np.zeros(count)
    for index in range(1, count):
        noise[index] = alpha * noise[index - 1] + drive * rng.normal()
    return noise


def _interp_noise(time_values: np.ndarray, values: np.ndarray, t: float) -> float:
    return float(np.interp(t, time_values, values))


def _pulse(t: float, start: float, duration: float) -> float:
    if t < start or t > start + duration:
        return 0.0
    u = (t - start) / duration
    return math.sin(math.pi * u) ** 2


def wrap_pi(angle_rad: float) -> float:
    return (angle_rad + math.pi) % (2.0 * math.pi) - math.pi


@dataclass(frozen=True)
class StabilityRun:
    scenario: str
    time_s: np.ndarray
    state: np.ndarray
    reference_x_m: np.ndarray
    reference_y_m: np.ndarray
    torque_x_nm: np.ndarray
    torque_y_nm: np.ndarray
    head_effective_offset_m: np.ndarray
    head_detached: np.ndarray
    yaw_error_rad: np.ndarray
    servo_angle_rad: np.ndarray
    noise_x_nm: np.ndarray
    noise_y_nm: np.ndarray


def _make_reference(
    scenario: ScenarioSpec,
    params: StabilityParameters,
) -> MinimumJerkReference2D | TrapezoidalReference1D | None:
    if scenario.translation_distance_m == 0.0:
        return None
    if params.reference_profile == "s_curve":
        move_yaw, _ = _yaw_profile_at(scenario, scenario.move_start_s)
        return MinimumJerkReference2D(
            target_xy=(
                scenario.translation_distance_m * math.cos(move_yaw),
                scenario.translation_distance_m * math.sin(move_yaw),
            ),
            start_time_s=scenario.move_start_s,
            duration_s=scenario.move_duration_s,
        )
    return TrapezoidalReference1D(
        scenario.translation_distance_m,
        start_time_s=scenario.move_start_s,
        duration_s=scenario.move_duration_s,
    )


def _yaw_profile_at(scenario: ScenarioSpec, t: float) -> tuple[float, float]:
    if scenario.yaw_angle_rad == 0.0:
        return 0.0, 0.0
    elapsed = t - scenario.yaw_start_s
    duration = scenario.yaw_duration_s
    angle = scenario.yaw_angle_rad
    if elapsed <= 0.0:
        return 0.0, 0.0
    if elapsed >= duration:
        return angle, 0.0
    u = elapsed / duration
    shape = 10.0 * u**3 - 15.0 * u**4 + 6.0 * u**5
    rate_shape = (30.0 * u**2 - 60.0 * u**3 + 30.0 * u**4) / duration
    return angle * shape, angle * rate_shape


def simulate_stability_case(
    params: StabilityParameters,
    *,
    scenario: ScenarioSpec = TRANSLATION_SCENARIO,
    seed: int = 0,
    sample_rate_hz: float = 500.0,
) -> StabilityRun:
    """Run one deterministic reduced-order stability scenario."""
    dt_s = 1.0 / sample_rate_hz
    sample_count = int(round(scenario.duration_s * sample_rate_hz)) + 1
    time_values = np.linspace(0.0, scenario.duration_s, sample_count)
    rng = np.random.default_rng(seed)
    noise_dt_s = 0.001
    noise_count = int(round(scenario.duration_s / noise_dt_s)) + 1
    noise_times = np.linspace(0.0, scenario.duration_s, noise_count)
    noise_x = _smooth_noise(
        rng,
        count=noise_count,
        dt_s=noise_dt_s,
        sigma=params.traction_noise_nm,
        tau_s=params.traction_noise_tau_s,
    )
    noise_y = _smooth_noise(
        rng,
        count=noise_count,
        dt_s=noise_dt_s,
        sigma=params.traction_noise_nm,
        tau_s=params.traction_noise_tau_s,
    )
    gains = design_controller_gains(params)
    magnetic = params.magnetic_coupling()
    head_inertia_z = magnetic.head_inertia_z_kgm2
    breakaway_friction = magnetic.breakaway_friction_torque_nm()
    detached_latch = [False]
    plant = params.plant()
    mass_a = plant.translation_mass
    coupling_b = plant.coupling
    inertia_c = plant.pendulum_inertia
    gravity_stiffness = plant.gravity_stiffness
    rolling_damping = plant.rolling_damping_n_s_per_m
    base_tilt_damping = params.tilt_damping_nm_s_per_rad
    caster_stiffness = params.caster_tilt_stiffness_nm_per_rad
    caster_damping = params.caster_tilt_damping_nm_s_per_rad
    reference = _make_reference(scenario, params)

    move_yaw, _ = _yaw_profile_at(scenario, scenario.move_start_s)
    move_forward_x = math.cos(move_yaw)
    move_forward_y = math.sin(move_yaw)

    def reference_at(t: float) -> tuple[float, float, float, float]:
        if reference is None:
            return 0.0, 0.0, 0.0, 0.0
        sample = reference.at(t)
        if isinstance(sample, tuple):
            position, velocity = sample
            return (
                position * move_forward_x,
                position * move_forward_y,
                velocity * move_forward_x,
                velocity * move_forward_y,
            )
        return sample.x, sample.y, sample.vx, sample.vy

    def rhs(t: float, state: np.ndarray) -> np.ndarray:
        (
            x,
            vx,
            theta_x,
            omega_x,
            y,
            vy,
            theta_y,
            omega_y,
            head_x,
            head_vx,
            head_y,
            head_vy,
            head_yaw,
            head_yaw_rate,
            servo_angle,
        ) = state
        ref_x, ref_y, ref_vx, ref_vy = reference_at(t)
        chassis_yaw, _chassis_yaw_rate = _yaw_profile_at(scenario, t)
        forward_x = math.cos(chassis_yaw)
        forward_y = math.sin(chassis_yaw)
        position_error = (x - ref_x) * forward_x + (y - ref_y) * forward_y
        velocity_error = (vx - ref_vx) * forward_x + (vy - ref_vy) * forward_y
        forward_tilt = theta_x * forward_x + theta_y * forward_y
        forward_tilt_rate = omega_x * forward_x + omega_y * forward_y
        control_forward = -gains.position * position_error - gains.velocity * velocity_error
        control_forward += -gains.tilt * forward_tilt
        if params.imu_sway_damping_scale:
            control_forward += -params.imu_sway_damping_scale * gains.tilt_rate * forward_tilt_rate
        control_forward = float(np.clip(control_forward, -params.torque_limit_nm, params.torque_limit_nm))
        noise_tx = _interp_noise(noise_times, noise_x, t)
        noise_ty = _interp_noise(noise_times, noise_y, t)
        torque_x = control_forward * forward_x + noise_tx
        torque_y = control_forward * forward_y + noise_ty

        bump_x = params.bump_torque_nm * (
            _pulse(t, 0.95, 0.055) - 0.65 * _pulse(t, 1.65, 0.05)
        )
        bump_y = params.bump_torque_nm * (
            0.75 * _pulse(t, 1.20, 0.06) - 0.55 * _pulse(t, 2.15, 0.055)
        )
        def axis_derivative(
            velocity: float,
            theta: float,
            omega: float,
            torque_nm: float,
            external_pendulum_torque_nm: float,
            axis_tilt_damping_nm_s_per_rad: float,
        ) -> tuple[float, float]:
            cosine = math.cos(theta)
            coupling_cos = coupling_b * cosine
            determinant = mass_a * inertia_c - coupling_cos * coupling_cos
            translation_rhs = (
                torque_nm / params.sphere_radius_m
                - rolling_damping * velocity
                + coupling_b * math.sin(theta) * omega * omega
            )
            pendulum_rhs = (
                torque_nm
                - axis_tilt_damping_nm_s_per_rad * omega
                - gravity_stiffness * math.sin(theta)
                + external_pendulum_torque_nm
            )
            position_ddot = (inertia_c * translation_rhs - coupling_cos * pendulum_rhs) / determinant
            theta_ddot = (mass_a * pendulum_rhs - coupling_cos * translation_rhs) / determinant
            return position_ddot, theta_ddot

        caster_forward_torque = -caster_stiffness * forward_tilt - caster_damping * forward_tilt_rate
        caster_torque_x = caster_forward_torque * forward_x
        caster_torque_y = caster_forward_torque * forward_y
        x_ddot, theta_x_ddot = axis_derivative(
            vx,
            theta_x,
            omega_x,
            torque_x,
            bump_x + caster_torque_x,
            base_tilt_damping,
        )
        y_ddot, theta_y_ddot = axis_derivative(
            vy,
            theta_y,
            omega_y,
            torque_y,
            bump_y + caster_torque_y,
            base_tilt_damping,
        )
        dxdt = (vx, x_ddot, omega_x, theta_x_ddot)
        dydt = (vy, y_ddot, omega_y, theta_y_ddot)

        if params.yaw_servo:
            if params.yaw_servo_feedback == "ideal_head":
                desired_servo = wrap_pi(head_yaw - chassis_yaw)
            else:
                desired_servo = wrap_pi(-chassis_yaw)
            desired_servo = float(
                np.clip(desired_servo, -params.yaw_servo_angle_limit_rad, params.yaw_servo_angle_limit_rad)
            )
            servo_rate = (desired_servo - servo_angle) / params.yaw_servo_time_constant_s
            servo_rate = float(
                np.clip(servo_rate, -params.yaw_servo_rate_limit_rad_s, params.yaw_servo_rate_limit_rad_s)
            )
        else:
            servo_rate = 0.0
        mast_yaw = chassis_yaw + servo_angle
        yaw_error = wrap_pi(mast_yaw - head_yaw)
        magnetic_yaw_torque = magnetic.yaw_torque_nm(yaw_error)
        yaw_friction = breakaway_friction * math.tanh(head_yaw_rate / 0.035)
        yaw_acceleration = (
            magnetic_yaw_torque
            - yaw_friction
            - params.head_yaw_damping_nm_s_per_rad * head_yaw_rate
        ) / head_inertia_z
        if abs(head_yaw_rate) < 0.01 and abs(magnetic_yaw_torque) < 0.8 * breakaway_friction:
            yaw_acceleration = 0.0

        # The two-magnet pair has an unstable yaw zero near 90 degrees.  Use
        # zero residual lateral restoring force there as the conservative
        # screening case; the orthogonal-axis force is still unmeasured.
        alignment_scale = max(params.magnet_yaw_residual_alignment, math.cos(yaw_error) ** 2)
        offset = math.hypot(head_x, head_y)
        yaw_tangential_offset = 0.5 * params.magnet_spacing_m * math.sin(yaw_error)
        if math.hypot(offset, yaw_tangential_offset) > magnetic.detach_lateral_m:
            detached_latch[0] = True
        if offset > 1e-12:
            magnetic_force_mag = (
                magnetic.lateral_force_n(offset)
                * params.magnet_lateral_force_scale
                * alignment_scale
            )
            magnetic_force_x = -magnetic_force_mag * head_x / offset
            magnetic_force_y = -magnetic_force_mag * head_y / offset
        else:
            magnetic_force_x = 0.0
            magnetic_force_y = 0.0
        if detached_latch[0]:
            magnetic_force_x = 0.0
            magnetic_force_y = 0.0

        anchor_ax = x_ddot + params.mast_height_above_shell_center_m * theta_x_ddot
        anchor_ay = y_ddot + params.mast_height_above_shell_center_m * theta_y_ddot
        damping = params.head_lateral_damping_n_s_per_m
        head_ax = (
            magnetic_force_x - damping * head_vx
        ) / params.head_mass_kg - anchor_ax - params.gravity_m_s2 * math.sin(theta_x)
        head_ay = (
            magnetic_force_y - damping * head_vy
        ) / params.head_mass_kg - anchor_ay - params.gravity_m_s2 * math.sin(theta_y)

        return np.array(
            [
                dxdt[0],
                dxdt[1],
                dxdt[2],
                dxdt[3],
                dydt[0],
                dydt[1],
                dydt[2],
                dydt[3],
                head_vx,
                head_ax,
                head_vy,
                head_ay,
                head_yaw_rate,
                yaw_acceleration,
                servo_rate,
            ],
            dtype=float,
        )

    initial = np.zeros(15)
    initial[12] = params.initial_head_yaw_rad
    integration_dt_s = 0.001
    sample_interval = int(round(dt_s / integration_dt_s))
    if not math.isclose(sample_interval * integration_dt_s, dt_s, rel_tol=0.0, abs_tol=1e-12):
        raise ValueError("sample_rate_hz must divide the 1 ms integration step")
    integration_steps = int(round(scenario.duration_s / integration_dt_s))
    state = np.zeros((sample_count, 15))
    current = initial.copy()
    state[0] = current
    for step in range(integration_steps):
        t = step * integration_dt_s
        first = rhs(t, current)
        midpoint = rhs(t + 0.5 * integration_dt_s, current + 0.5 * integration_dt_s * first)
        current = current + integration_dt_s * midpoint
        sample_index = (step + 1) // sample_interval
        if (step + 1) % sample_interval == 0 and sample_index < sample_count:
            state[sample_index] = current

    reference_x = np.zeros(sample_count)
    reference_y = np.zeros(sample_count)
    torque_x_values = np.zeros(sample_count)
    torque_y_values = np.zeros(sample_count)
    effective_offset = np.zeros(sample_count)
    detached = np.zeros(sample_count, dtype=bool)
    yaw_error_values = np.zeros(sample_count)
    noise_x_values = np.zeros(sample_count)
    noise_y_values = np.zeros(sample_count)
    detach_latch = False
    magnet_radius = params.magnet_spacing_m / 2.0
    for index, (t, row) in enumerate(zip(time_values, state, strict=True)):
        ref_x, ref_y, ref_vx, ref_vy = reference_at(t)
        reference_x[index] = ref_x
        reference_y[index] = ref_y
        noise_tx = _interp_noise(noise_times, noise_x, t)
        noise_ty = _interp_noise(noise_times, noise_y, t)
        noise_x_values[index] = noise_tx
        noise_y_values[index] = noise_ty
        chassis_yaw, _ = _yaw_profile_at(scenario, t)
        forward_x = math.cos(chassis_yaw)
        forward_y = math.sin(chassis_yaw)
        position_error = (row[0] - ref_x) * forward_x + (row[4] - ref_y) * forward_y
        velocity_error = (row[1] - ref_vx) * forward_x + (row[5] - ref_vy) * forward_y
        forward_tilt = row[2] * forward_x + row[6] * forward_y
        forward_tilt_rate = row[3] * forward_x + row[7] * forward_y
        control_forward = -gains.position * position_error - gains.velocity * velocity_error
        control_forward += -gains.tilt * forward_tilt
        if params.imu_sway_damping_scale:
            control_forward += -params.imu_sway_damping_scale * gains.tilt_rate * forward_tilt_rate
        control_forward = float(np.clip(control_forward, -params.torque_limit_nm, params.torque_limit_nm))
        torque_x_values[index] = control_forward * forward_x
        torque_y_values[index] = control_forward * forward_y

        mast_yaw = chassis_yaw + row[14]
        yaw_error = wrap_pi(mast_yaw - row[12])
        yaw_error_values[index] = yaw_error
        planar_offset = math.hypot(row[8], row[10])
        yaw_tangential = magnet_radius * math.sin(yaw_error)
        effective = math.hypot(planar_offset, yaw_tangential)
        effective_offset[index] = effective
        if effective > magnetic.detach_lateral_m:
            detach_latch = True
        detached[index] = detach_latch

    return StabilityRun(
        scenario=scenario.key,
        time_s=time_values,
        state=state,
        reference_x_m=reference_x,
        reference_y_m=reference_y,
        torque_x_nm=torque_x_values,
        torque_y_nm=torque_y_values,
        head_effective_offset_m=effective_offset,
        head_detached=detached,
        yaw_error_rad=yaw_error_values,
        servo_angle_rad=state[:, 14].copy(),
        noise_x_nm=noise_x_values,
        noise_y_nm=noise_y_values,
    )


@dataclass(frozen=True)
class ScenarioMetrics:
    scenario: str
    max_tilt_deg: float
    rms_tilt_deg: float
    max_tilt_rate_deg_s: float
    rms_tilt_rate_deg_s: float
    final_window_max_tilt_deg: float
    max_head_effective_offset_mm: float
    max_planar_head_offset_mm: float
    max_head_effective_before_detach_mm: float
    max_planar_head_before_detach_mm: float
    head_detach_count: int
    head_detached_final: bool
    first_detach_time_s: float | None
    final_position_error_mm: float
    max_speed_m_s: float
    max_control_torque_mnm: float
    max_abs_yaw_error_deg: float
    final_abs_yaw_error_deg: float
    final_window_rms_yaw_error_deg: float
    max_servo_angle_deg: float
    finite: bool


def evaluate_run(run: StabilityRun, params: StabilityParameters) -> ScenarioMetrics:
    state = run.state
    tilt = np.linalg.norm(state[:, [2, 6]], axis=1)
    tilt_rate = np.linalg.norm(state[:, [3, 7]], axis=1)
    final_window = run.time_s >= run.time_s[-1] - 0.6
    planar_head = np.linalg.norm(state[:, [8, 10]], axis=1)
    detached = run.head_detached
    transitions = detached & ~np.roll(detached, 1)
    count = int(np.count_nonzero(transitions))
    if len(detached) and detached[0]:
        count = max(1, count)
    first_detach = None
    before_detach = np.ones(len(detached), dtype=bool)
    if count:
        first_detach_index = int(np.argmax(detached))
        first_detach = float(run.time_s[first_detach_index])
        before_detach = np.arange(len(detached)) < first_detach_index
    if not np.any(before_detach):
        before_detach[0] = True
    return ScenarioMetrics(
        scenario=run.scenario,
        max_tilt_deg=float(np.rad2deg(np.max(tilt))),
        rms_tilt_deg=float(np.rad2deg(np.sqrt(np.mean(tilt * tilt)))),
        max_tilt_rate_deg_s=float(np.rad2deg(np.max(tilt_rate))),
        rms_tilt_rate_deg_s=float(np.rad2deg(np.sqrt(np.mean(tilt_rate * tilt_rate)))),
        final_window_max_tilt_deg=float(np.rad2deg(np.max(tilt[final_window]))),
        max_head_effective_offset_mm=float(np.max(run.head_effective_offset_m) * 1000.0),
        max_planar_head_offset_mm=float(np.max(planar_head) * 1000.0),
        max_head_effective_before_detach_mm=float(np.max(run.head_effective_offset_m[before_detach]) * 1000.0),
        max_planar_head_before_detach_mm=float(np.max(planar_head[before_detach]) * 1000.0),
        head_detach_count=count,
        head_detached_final=bool(detached[-1]),
        first_detach_time_s=first_detach,
        final_position_error_mm=float(
            math.hypot(state[-1, 0] - run.reference_x_m[-1], state[-1, 4] - run.reference_y_m[-1]) * 1000.0
        ),
        max_speed_m_s=float(np.max(np.linalg.norm(state[:, [1, 5]], axis=1))),
        max_control_torque_mnm=float(
            np.max(np.linalg.norm(np.column_stack((run.torque_x_nm, run.torque_y_nm)), axis=1)) * 1000.0
        ),
        max_abs_yaw_error_deg=float(np.rad2deg(np.max(np.abs(run.yaw_error_rad)))),
        final_abs_yaw_error_deg=float(np.rad2deg(abs(run.yaw_error_rad[-1]))),
        final_window_rms_yaw_error_deg=float(
            np.rad2deg(np.sqrt(np.mean(run.yaw_error_rad[final_window] ** 2)))
        ),
        max_servo_angle_deg=float(np.rad2deg(np.max(np.abs(run.servo_angle_rad)))),
        finite=bool(np.all(np.isfinite(state))),
    )


@dataclass(frozen=True)
class CaseSpec:
    key: str
    label: str
    measure_keys: tuple[str, ...]
    kind: str


def campaign_cases() -> list[CaseSpec]:
    cases = [CaseSpec("baseline", "ベースライン", (), "baseline")]
    cases.extend(
        CaseSpec(
            f"single_{key}",
            MEASURES[key].label,
            (key,),
            "single_core" if key in CORE_MEASURE_KEYS else "single_extra",
        )
        for key in (*CORE_MEASURE_KEYS, *EXTRA_MEASURE_KEYS)
    )
    cases.extend(
        [
            CaseSpec(
                "combo_mechanical",
                "機械系3策（低重心+キャスター+プリロード）",
                ("low_cg", "passive_casters", "spring_preload"),
                "combination",
            ),
            CaseSpec(
                "combo_control",
                "制御系3策（S字+IMU減衰+ヨーサーボ）",
                ("s_curve", "imu_sway_damping", "mast_yaw_servo"),
                "combination",
            ),
            CaseSpec(
                "combo_all_core",
                "提案6策すべて",
                CORE_MEASURE_KEYS,
                "combination",
            ),
            CaseSpec(
                "combo_all_plus_extras",
                "提案6策+追加3案",
                (*CORE_MEASURE_KEYS, *EXTRA_MEASURE_KEYS),
                "combination",
            ),
        ]
    )
    return cases


def summarize_case(
    case: CaseSpec,
    *,
    seeds: Iterable[int] = (0, 1, 2, 3, 4),
    base: StabilityParameters | None = None,
) -> dict[str, object]:
    base = StabilityParameters() if base is None else base
    params = with_measures(base, case.measure_keys)
    rows: list[dict[str, object]] = []
    scenario_rows: dict[str, list[ScenarioMetrics]] = {scenario.key: [] for scenario in SCENARIOS}
    for seed in seeds:
        per_seed = {"seed": int(seed)}
        for scenario in SCENARIOS:
            run = simulate_stability_case(params, scenario=scenario, seed=seed)
            metrics = evaluate_run(run, params)
            scenario_rows[scenario.key].append(metrics)
            per_seed[scenario.key] = asdict(metrics)
        rows.append(per_seed)

    def values(scenario: str, field: str) -> np.ndarray:
        return np.asarray([getattr(row, field) for row in scenario_rows[scenario]], dtype=float)

    def medspread(scenario: str, field: str) -> dict[str, float]:
        data = values(scenario, field)
        return {
            "median": float(np.median(data)),
            "min": float(np.min(data)),
            "max": float(np.max(data)),
        }

    translation = TRANSLATION_SCENARIO.key
    yaw = YAW_SCENARIO.key
    combined = COMBINED_SCENARIO.key
    detach_total = [
        int(sum(row.head_detach_count for row in rows_pair))
        for rows_pair in zip(
            scenario_rows[translation],
            scenario_rows[yaw],
            scenario_rows[combined],
            strict=True,
        )
    ]
    summary = {
        "key": case.key,
        "label": case.label,
        "kind": case.kind,
        "measures": list(case.measure_keys),
        "parameters": asdict(params),
        "seeds": rows,
        "summary": {
            "translation": {
                "max_tilt_deg": medspread(translation, "max_tilt_deg"),
                "rms_tilt_deg": medspread(translation, "rms_tilt_deg"),
                "max_tilt_rate_deg_s": medspread(translation, "max_tilt_rate_deg_s"),
                "rms_tilt_rate_deg_s": medspread(translation, "rms_tilt_rate_deg_s"),
                "final_window_max_tilt_deg": medspread(translation, "final_window_max_tilt_deg"),
                "max_planar_head_before_detach_mm": medspread(translation, "max_planar_head_before_detach_mm"),
                "final_position_error_mm": medspread(translation, "final_position_error_mm"),
                "max_control_torque_mnm": medspread(translation, "max_control_torque_mnm"),
            },
            "yaw": {
                "max_head_effective_before_detach_mm": medspread(yaw, "max_head_effective_before_detach_mm"),
                "max_abs_yaw_error_deg": medspread(yaw, "max_abs_yaw_error_deg"),
                "max_servo_angle_deg": medspread(yaw, "max_servo_angle_deg"),
            },
            "combined": {
                "max_head_effective_before_detach_mm": medspread(combined, "max_head_effective_before_detach_mm"),
                "max_planar_head_before_detach_mm": medspread(combined, "max_planar_head_before_detach_mm"),
                "max_tilt_rate_deg_s": medspread(combined, "max_tilt_rate_deg_s"),
                "max_abs_yaw_error_deg": medspread(combined, "max_abs_yaw_error_deg"),
            },
            "worst_head_effective_before_detach_mm": {
                "median": float(
                    np.median(
                        [
                            max(row.max_head_effective_before_detach_mm for row in rows_pair)
                            for rows_pair in zip(
                                scenario_rows[translation],
                                scenario_rows[yaw],
                                scenario_rows[combined],
                                strict=True,
                            )
                        ]
                    )
                ),
                "min": float(
                    min(
                        max(row.max_head_effective_before_detach_mm for row in rows_pair)
                        for rows_pair in zip(
                            scenario_rows[translation],
                            scenario_rows[yaw],
                            scenario_rows[combined],
                            strict=True,
                        )
                    )
                ),
                "max": float(
                    max(
                        max(row.max_head_effective_before_detach_mm for row in rows_pair)
                        for rows_pair in zip(
                            scenario_rows[translation],
                            scenario_rows[yaw],
                            scenario_rows[combined],
                            strict=True,
                        )
                    )
                ),
            },
            "head_detach_seed_count": int(np.count_nonzero(detach_total)),
            "head_detach_total_events": int(sum(detach_total)),
        },
    }
    return summary


def relative_to_baseline(campaign: list[dict[str, object]]) -> list[dict[str, object]]:
    baseline = next(row for row in campaign if row["key"] == "baseline")
    base_tilt = baseline["summary"]["translation"]["max_tilt_deg"]["median"]
    base_sway_rate = baseline["summary"]["translation"]["max_tilt_rate_deg_s"]["median"]
    base_head = baseline["summary"]["worst_head_effective_before_detach_mm"]["median"]
    base_detach = max(1, baseline["summary"]["head_detach_total_events"])
    output = []
    for row in campaign:
        tilt = row["summary"]["translation"]["max_tilt_deg"]["median"]
        sway_rate = row["summary"]["translation"]["max_tilt_rate_deg_s"]["median"]
        head = row["summary"]["worst_head_effective_before_detach_mm"]["median"]
        copied = dict(row)
        copied["relative"] = {
            "max_tilt_ratio_vs_baseline": float(tilt / base_tilt),
            "max_tilt_rate_ratio_vs_baseline": float(sway_rate / base_sway_rate),
            "max_tilt_rate_reduction_percent_vs_baseline": float((1.0 - sway_rate / base_sway_rate) * 100.0),
            "max_tilt_reduction_percent_vs_baseline": float((1.0 - tilt / base_tilt) * 100.0),
            "worst_head_offset_ratio_vs_baseline": float(head / base_head),
            "worst_head_offset_reduction_percent_vs_baseline": float((1.0 - head / base_head) * 100.0),
            "head_detach_event_ratio_vs_baseline": float(row["summary"]["head_detach_total_events"] / base_detach),
        }
        output.append(copied)
    return output
