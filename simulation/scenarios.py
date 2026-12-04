"""Executable scenarios and numerical metrics for the BB-8 control simulation."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import numpy as np
from scipy.integrate import solve_ivp

from .controller import (
    ControlCommand,
    DecoupledLQRController,
    FirstOrderReference2D,
    MinimumJerkReference2D,
    StaticReference2D,
)
from .model import PhysicalParameters, planar_dynamics


@dataclass
class SimulationResult:
    name: str
    time_s: np.ndarray
    state: np.ndarray  # columns: x,vx,theta_x,omega_x,y,vy,theta_y,omega_y
    reference_xy: np.ndarray
    torque_xy_nm: np.ndarray
    motor_torques_nm: np.ndarray
    acceleration_xy_m_s2: np.ndarray
    target_xy: tuple[float, float]
    reference_end_time_s: float
    params: PhysicalParameters


@dataclass
class ScenarioMetrics:
    final_position_error_mm: float
    final_window_max_position_error_mm: float
    settling_time_s: float
    overshoot_mm: float
    max_total_tilt_deg: float
    final_total_tilt_deg: float
    final_window_max_tilt_deg: float
    max_speed_m_s: float
    max_acceleration_m_s2: float
    max_axis_torque_nm: float
    max_motor_torque_nm: float
    motor_torque_rated_fraction: float
    max_head_shear_n: float
    finite: bool

    def to_dict(self) -> dict[str, float | bool]:
        return asdict(self)


def simulate_closed_loop(
    params: PhysicalParameters,
    controller: DecoupledLQRController,
    reference: MinimumJerkReference2D | FirstOrderReference2D | StaticReference2D,
    initial_state: np.ndarray | None = None,
    duration_s: float = 5.0,
    sample_rate_hz: float = 500.0,
    name: str = "simulation",
) -> SimulationResult:
    if initial_state is None:
        initial_state = np.zeros(8)
    initial_state = np.asarray(initial_state, dtype=float)
    if initial_state.shape != (8,):
        raise ValueError("initial_state must have shape (8,)")

    sample_count = int(round(duration_s * sample_rate_hz)) + 1
    t_eval = np.linspace(0.0, duration_s, sample_count)

    def rhs(time_s: float, state: np.ndarray) -> np.ndarray:
        command = controller.command(state, reference.at(time_s))
        x_plane = planar_dynamics(state[:4], command.torque_x_nm, params)
        y_plane = planar_dynamics(state[4:], command.torque_y_nm, params)
        return np.concatenate((x_plane, y_plane))

    solution = solve_ivp(
        rhs,
        (0.0, duration_s),
        initial_state,
        method="DOP853",
        t_eval=t_eval,
        max_step=0.005,
        rtol=1e-9,
        atol=1e-11,
    )
    if not solution.success:
        raise RuntimeError(f"integration failed: {solution.message}")

    state = solution.y.T
    reference_xy = np.zeros((len(t_eval), 2))
    torque_xy = np.zeros((len(t_eval), 2))
    motor_torques = np.zeros((len(t_eval), 4))
    acceleration_xy = np.zeros((len(t_eval), 2))

    for index, (time_s, state_row) in enumerate(zip(t_eval, state)):
        ref = reference.at(time_s)
        command = controller.command(state_row, ref)
        x_plane = planar_dynamics(state_row[:4], command.torque_x_nm, params)
        y_plane = planar_dynamics(state_row[4:], command.torque_y_nm, params)
        reference_xy[index] = (ref.x, ref.y)
        torque_xy[index] = (command.torque_x_nm, command.torque_y_nm)
        motor_torques[index] = command.motor_torques_nm
        acceleration_xy[index] = (x_plane[1], y_plane[1])

    return SimulationResult(
        name=name,
        time_s=t_eval,
        state=state,
        reference_xy=reference_xy,
        torque_xy_nm=torque_xy,
        motor_torques_nm=motor_torques,
        acceleration_xy_m_s2=acceleration_xy,
        target_xy=(float(reference.target[0]), float(reference.target[1])),
        reference_end_time_s=float(getattr(reference, "end_time_s", 0.0)),
        params=params,
    )


def evaluate_result(
    result: SimulationResult,
    reference_start_time_s: float | None = None,
    settle_tolerance_m: float = 0.005,
) -> ScenarioMetrics:
    state = result.state
    time_s = result.time_s
    target = np.asarray(result.target_xy, dtype=float)
    position = state[:, [0, 4]]
    position_error = np.linalg.norm(position - target, axis=1)
    final_error = float(position_error[-1])

    reference_end_time = result.reference_end_time_s
    if reference_start_time_s is not None:
        reference_end_time = reference_start_time_s
    beyond_tolerance = np.flatnonzero(
        (position_error > settle_tolerance_m) & (time_s >= reference_end_time)
    )
    if time_s[-1] < reference_end_time or position_error[-1] > settle_tolerance_m:
        settling_time = float("nan")
    elif len(beyond_tolerance) == 0:
        settling_time = 0.0
    else:
        settling_time = float(time_s[beyond_tolerance[-1]] - reference_end_time)

    target_distance = float(np.linalg.norm(target))
    if target_distance > 0:
        unit_target = target / target_distance
        progress = position @ unit_target
        overshoot = max(0.0, float(np.max(progress) - target_distance))
    else:
        overshoot = 0.0

    total_tilt = np.linalg.norm(state[:, [2, 6]], axis=1)
    speed = np.linalg.norm(state[:, [1, 5]], axis=1)
    acceleration = np.linalg.norm(result.acceleration_xy_m_s2, axis=1)
    max_axis_torque = float(np.max(np.abs(result.torque_xy_nm)))
    max_motor_torque = float(np.max(np.abs(result.motor_torques_nm)))
    final_window_start = max(0.0, time_s[-1] - min(1.0, time_s[-1] / 2.0))
    final_window = time_s >= final_window_start

    return ScenarioMetrics(
        final_position_error_mm=1000.0 * final_error,
        final_window_max_position_error_mm=1000.0 * float(np.max(position_error[final_window])),
        settling_time_s=settling_time,
        overshoot_mm=1000.0 * overshoot,
        max_total_tilt_deg=float(np.rad2deg(np.max(total_tilt))),
        final_total_tilt_deg=float(np.rad2deg(total_tilt[-1])),
        final_window_max_tilt_deg=float(np.rad2deg(np.max(total_tilt[final_window]))),
        max_speed_m_s=float(np.max(speed)),
        max_acceleration_m_s2=float(np.max(acceleration)),
        max_axis_torque_nm=max_axis_torque,
        max_motor_torque_nm=max_motor_torque,
        motor_torque_rated_fraction=max_motor_torque / result.params.motor_rated_torque_nm,
        max_head_shear_n=float(result.params.payload_mass_kg * np.max(acceleration)),
        finite=bool(np.all(np.isfinite(state)) and np.all(np.isfinite(result.torque_xy_nm))),
    )


def run_waypoint_scenario(
    params: PhysicalParameters,
    controller: DecoupledLQRController,
    duration_s: float = 5.0,
    move_duration_s: float = 3.0,
    sample_rate_hz: float = 500.0,
) -> SimulationResult:
    reference = MinimumJerkReference2D(
        target_xy=(0.08, -0.04),
        start_time_s=0.2,
        duration_s=move_duration_s,
    )
    return simulate_closed_loop(
        params,
        controller,
        reference,
        duration_s=duration_s,
        sample_rate_hz=sample_rate_hz,
        name="waypoint",
    )


class _PassiveController:
    def __init__(self, params: PhysicalParameters) -> None:
        self.params = params

    def command(self, state: np.ndarray, reference) -> ControlCommand:  # noqa: ANN001
        del state, reference
        return ControlCommand(0.0, 0.0, np.zeros(4))


def run_disturbance_scenario(
    params: PhysicalParameters,
    controller: DecoupledLQRController,
    duration_s: float = 4.0,
    sample_rate_hz: float = 500.0,
    passive: bool = False,
) -> SimulationResult:
    reference = StaticReference2D(target_xy=(0.0, 0.0))
    initial_state = np.array([0.0, 0.0, 0.15, 0.0, 0.0, 0.0, -0.12, 0.0])
    active_controller = _PassiveController(params) if passive else controller
    return simulate_closed_loop(
        params,
        active_controller,
        reference,
        initial_state=initial_state,
        duration_s=duration_s,
        sample_rate_hz=sample_rate_hz,
        name="passive_disturbance" if passive else "disturbance",
    )


def parameter_sweep_cases(params: PhysicalParameters) -> list[tuple[str, PhysicalParameters]]:
    def scaled(**factors: float) -> PhysicalParameters:
        changes = {
            "shell_mass_kg": params.shell_mass_kg * factors.get("shell", 1.0),
            "internal_mass_kg": params.internal_mass_kg * factors.get("internal", 1.0),
            "com_offset_m": params.com_offset_m * factors.get("com", 1.0),
            "internal_inertia_kgm2": params.internal_inertia_kgm2 * factors.get("inertia", 1.0),
            "rolling_damping_n_s_per_m": params.rolling_damping_n_s_per_m
            * factors.get("rolling_damping", 1.0),
            "tilt_damping_nm_s_per_rad": params.tilt_damping_nm_s_per_rad * factors.get("tilt_damping", 1.0),
        }
        return replace(params, **changes)

    return [
        ("nominal", params),
        ("shell -10%", scaled(shell=0.90)),
        ("shell +10%", scaled(shell=1.10)),
        ("internal mass -15%", scaled(internal=0.85)),
        ("internal mass +15%", scaled(internal=1.15)),
        ("COM offset -20%", scaled(com=0.80)),
        ("COM offset +20%", scaled(com=1.20)),
        ("inertia -25%", scaled(inertia=0.75)),
        ("inertia +25%", scaled(inertia=1.25)),
        ("damping -50%", scaled(rolling_damping=0.5, tilt_damping=0.5)),
        ("damping +50%", scaled(rolling_damping=1.5, tilt_damping=1.5)),
        (
            "corner: heavy, low COM, low damping",
            scaled(internal=1.15, com=0.80, inertia=0.75, rolling_damping=0.5, tilt_damping=0.5),
        ),
        (
            "corner: light, high COM, high inertia",
            scaled(internal=0.85, com=1.20, inertia=1.25, rolling_damping=1.5, tilt_damping=1.5),
        ),
    ]


def run_parameter_sweep(
    nominal_params: PhysicalParameters,
    controller: DecoupledLQRController,
    duration_s: float = 4.5,
    sample_rate_hz: float = 300.0,
) -> list[tuple[str, SimulationResult, ScenarioMetrics]]:
    """Run the waypoint scenario with one fixed nominal controller on perturbed plants."""
    rows = []
    for label, params in parameter_sweep_cases(nominal_params):
        result = run_waypoint_scenario(
            params,
            controller,
            duration_s=duration_s,
            sample_rate_hz=sample_rate_hz,
        )
        rows.append((label, result, evaluate_result(result)))
    return rows


def metrics_pass(metrics: ScenarioMetrics, torque_limit_nm: float) -> bool:
    return bool(
        metrics.finite
        and metrics.final_position_error_mm < 5.0
        and metrics.max_total_tilt_deg < 15.0
        and metrics.settling_time_s < 3.5
        and metrics.max_axis_torque_nm <= torque_limit_nm + 1e-12
    )
