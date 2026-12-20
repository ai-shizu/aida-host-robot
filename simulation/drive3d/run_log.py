"""Body-firmware run-log schema, loading, replay, and divergence reporting."""

from __future__ import annotations

import csv
import math
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from .config import Drive3DParameters
    from .runtime import Drive3DLog, Drive3DSimulator

PAIR = re.compile(r"([A-Za-z_]+)=([^\s]+)")
ARRAY_KEY_NAMES = {
    "ref_v": ["x", "y"],
    "est_v": ["x", "y"],
    "cmd_v": ["x", "y"],
    "tilt": ["pitch", "roll"],
    "imu_a": ["x", "y", "z"],
    "imu_g": ["x", "y", "z"],
    "hr": ["startup", "centering", "torque_scale", "torque_limit_mnm", "acceleration_limit", "speed_limit"],
}
ARRAY_KEYS = {"duty", "target_w", "meas_w", "tof_mm", *ARRAY_KEY_NAMES}
ARRAY_LENGTHS = {
    "duty": 4,
    "target_w": 4,
    "meas_w": 4,
    "tof_mm": 3,
    "ref_v": 2,
    "est_v": 2,
    "cmd_v": 2,
    "tilt": 2,
    "imu_a": 3,
    "imu_g": 3,
    "hr": 6,
}
REQUIRED_KEYS = {"state", "ref_v", "est_v", "duty", "target_w", "meas_w", "tilt", "yaw_rate", "slip", "tof", "brake"}
SCALAR_KEYS = ["state", "time_ms", "cmd_yaw", "yaw_rate", "slip", "tof", "tof_valid", "imu_valid", "brake"]


def parse_telemetry_line(line: str, time_s: float) -> dict[str, str] | None:
    """Parse one key=value serial telemetry line into the flat CSV schema."""
    pairs = dict(PAIR.findall(line))
    if any(key not in pairs for key in REQUIRED_KEYS):
        return None
    if any(len(pairs[key].split(",")) != length for key, length in ARRAY_LENGTHS.items() if key in pairs):
        return None
    row = {"time_s": f"{time_s:.3f}"}
    for key in SCALAR_KEYS:
        row[key] = pairs.get(key, "")
    if row["time_ms"]:
        row["time_s"] = f"{float(row['time_ms']) * 0.001:.3f}"
    for key in sorted(ARRAY_KEYS):
        if key not in pairs:
            continue
        values = pairs[key].split(",")
        names = ARRAY_KEY_NAMES.get(key, [str(index) for index in range(len(values))])
        for name, value in zip(names, values, strict=False):
            row[f"{key}_{name}"] = value
    return row


def parse_telemetry_lines(lines: list[str], sample_period_s: float) -> list[dict[str, str]]:
    rows = []
    for line in lines:
        row = parse_telemetry_line(line.strip(), len(rows) * sample_period_s)
        if row is not None:
            rows.append(row)
    return rows


def telemetry_fieldnames(rows: list[dict[str, str]]) -> list[str]:
    names = ["time_s", *SCALAR_KEYS]
    for row in rows:
        for key in row:
            if key not in names:
                names.append(key)
    return names


@dataclass(frozen=True)
class RunLogSample:
    """One real body-firmware telemetry sample in host units."""

    time_s: float
    state: str
    target_wheel_speed_rad_s: np.ndarray
    measured_wheel_speed_rad_s: np.ndarray
    motor_duty: np.ndarray
    estimated_velocity_xy_m_s: np.ndarray
    tilt_pitch_roll_rad: np.ndarray
    command_velocity_xy: np.ndarray
    command_yaw_rate_dps: float
    imu_accel_m_s2: np.ndarray
    imu_gyro_rad_s: np.ndarray
    tof_range_mm: np.ndarray
    imu_valid: bool
    tof_valid_mask: int
    brake_requested: bool = False
    head_retention: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class RunLog:
    samples: tuple[RunLogSample, ...]

    @property
    def duration_s(self) -> float:
        return self.samples[-1].time_s - self.samples[0].time_s if len(self.samples) > 1 else 0.0

    def array(self, name: str) -> np.ndarray:
        return np.asarray([getattr(sample, name) for sample in self.samples], dtype=float)


def _float(row: dict[str, str], key: str, default: float = 0.0) -> float:
    value = row.get(key, "")
    if value == "":
        return default
    try:
        return float(value)
    except ValueError:
        return default


def _vector(row: dict[str, str], prefix: str, count: int) -> np.ndarray:
    return np.asarray([_float(row, f"{prefix}_{index}") for index in range(count)], dtype=float)


def _xy(row: dict[str, str], prefix: str) -> np.ndarray:
    return np.asarray([_float(row, f"{prefix}_x"), _float(row, f"{prefix}_y")], dtype=float)


def _xyz(row: dict[str, str], prefix: str) -> np.ndarray:
    return np.asarray([_float(row, f"{prefix}_x"), _float(row, f"{prefix}_y"), _float(row, f"{prefix}_z")], dtype=float)


def sample_from_row(row: dict[str, str], fallback_time_s: float) -> RunLogSample:
    time_s = _float(row, "time_s", fallback_time_s)
    return RunLogSample(
        time_s=time_s,
        state=row.get("state", "unknown"),
        target_wheel_speed_rad_s=_vector(row, "target_w", 4),
        measured_wheel_speed_rad_s=_vector(row, "meas_w", 4),
        motor_duty=_vector(row, "duty", 4),
        estimated_velocity_xy_m_s=_xy(row, "est_v"),
        tilt_pitch_roll_rad=np.asarray([_float(row, "tilt_pitch"), _float(row, "tilt_roll")], dtype=float),
        command_velocity_xy=_xy(row, "cmd_v"),
        command_yaw_rate_dps=_float(row, "cmd_yaw"),
        imu_accel_m_s2=_xyz(row, "imu_a"),
        imu_gyro_rad_s=_xyz(row, "imu_g"),
        tof_range_mm=_vector(row, "tof_mm", 3),
        imu_valid=bool(_float(row, "imu_valid", 1.0)),
        tof_valid_mask=int(_float(row, "tof_valid", 7.0)),
        brake_requested=bool(_float(row, "brake")),
        head_retention={
            "startup": _float(row, "hr_startup"),
            "centering": _float(row, "hr_centering", 1.0),
            "torque_scale": _float(row, "hr_torque_scale", 1.0),
            "torque_limit_mnm": _float(row, "hr_torque_limit_mnm"),
            "acceleration_limit": _float(row, "hr_acceleration_limit"),
            "speed_limit": _float(row, "hr_speed_limit"),
        },
    )


def load_run_log(path: Path, *, sample_period_s: float = 0.1) -> RunLog:
    """Load a raw serial log or the flat CSV produced by parse_body_telemetry."""
    if path.suffix.lower() == ".csv":
        with path.open(newline="") as handle:
            rows = list(csv.DictReader(handle))
    else:
        rows = parse_telemetry_lines(path.read_text().splitlines(), sample_period_s)
    samples = tuple(sample_from_row(row, index * sample_period_s) for index, row in enumerate(rows))
    if len(samples) < 2:
        raise ValueError("run log needs at least two telemetry samples")
    times = [sample.time_s for sample in samples]
    if any(later <= earlier for earlier, later in zip(times, times[1:], strict=False)):
        raise ValueError("run log timestamps must be strictly increasing")
    return RunLog(samples)


def settle_simulator(simulator: Drive3DSimulator) -> None:
    """Bring contacts and the magnetic head to a static state before replay."""
    simulator.reset()
    settle_steps = int(round(simulator.params.settle_time_s / simulator.params.control_dt_s))
    zero_input = np.zeros(4)
    for _ in range(settle_steps):
        qpos, _qvel = simulator.state()
        shell_xyz, chassis_xyz, head_xyz = simulator.body_positions(qpos)
        _shell_quat, chassis_quat, _head_quat = simulator.body_quats(qpos)
        force_head, force_chassis, torque_chassis, torque_head, _lateral, _gap, _force = simulator.magnetic_state(
            shell_xyz,
            chassis_xyz,
            chassis_quat,
            head_xyz,
            _head_quat,
        )
        simulator.step_physics(zero_input, force_head, force_chassis, torque_chassis, torque_head)
    simulator.head_detached_latch = False
    simulator.previous_chassis_linear_velocity = None


def replay_run_log(
    run_log: RunLog,
    params: Drive3DParameters | None = None,
    *,
    wheel_source: str = "target",
    use_gpu: bool = False,
    seed: int = 0,
) -> Drive3DLog:
    """Replay logged wheel commands open-loop through the merged 3D plant model.

    The logged firmware output is the input.  This isolates plant-model error
    (traction, shell contact, head retention) instead of running the same
    controller twice and hiding that error.
    """
    if wheel_source not in {"target", "measured", "duty"}:
        raise ValueError("wheel_source must be target, measured, or duty")
    from .config import DEFAULT_PARAMETERS
    from .runtime import Drive3DLog, Drive3DSimulator, quat_to_matrix, rotation_error_roll_pitch

    if params is None:
        params = DEFAULT_PARAMETERS
    simulator = Drive3DSimulator(params, use_gpu=use_gpu, seed=seed)
    settle_simulator(simulator)
    times = np.asarray([sample.time_s for sample in run_log.samples])
    times = times - times[0]
    duration_s = float(times[-1])
    steps = int(math.ceil(duration_s / params.control_dt_s))
    log = Drive3DLog()
    sample_index = 0

    for step in range(steps + 1):
        t = step * params.control_dt_s
        while sample_index + 1 < len(times) and times[sample_index + 1] <= t + 1e-9:
            sample_index += 1
        sample = run_log.samples[sample_index]
        if wheel_source == "target":
            commanded_wheel_speed = sample.target_wheel_speed_rad_s.astype(float)
        elif wheel_source == "measured":
            commanded_wheel_speed = sample.measured_wheel_speed_rad_s.astype(float)
        else:
            commanded_wheel_speed = sample.motor_duty.astype(float) * params.motor_rated_speed_rad_s
        if sample.brake_requested:
            commanded_wheel_speed = np.zeros(4)

        qpos, qvel = simulator.state()
        shell_xyz, chassis_xyz, head_xyz = simulator.body_positions(qpos)
        _shell_quat, chassis_quat, head_quat = simulator.body_quats(qpos)
        chassis_rotation = quat_to_matrix(chassis_quat)
        roll_pitch = np.array(rotation_error_roll_pitch(chassis_rotation))
        shell_velocity_xy = qvel[simulator.qveladr["shell"] : simulator.qveladr["shell"] + 2].copy()
        force_head, force_chassis, torque_chassis, torque_head, lateral, gap, magnet_force = simulator.magnetic_state(
            shell_xyz,
            chassis_xyz,
            chassis_quat,
            head_xyz,
            head_quat,
        )
        control_output = np.zeros(27)
        control_output[0:4] = commanded_wheel_speed
        control_output[4:8] = sample.motor_duty
        control_output[21] = -1.0
        contacts = int(simulator.data.ncon) if not simulator.use_gpu else -1
        log.append(
            float(t),
            shell_xyz,
            chassis_xyz,
            head_xyz,
            shell_velocity_xy,
            roll_pitch,
            qvel[simulator.wheel_qveladr].copy(),
            sample.imu_accel_m_s2,
            sample.imu_gyro_rad_s,
            sample.command_velocity_xy,
            control_output,
            lateral,
            gap,
            magnet_force,
            simulator.head_detached_latch,
            contacts,
            qpos,
        )
        if step == steps:
            break

        alpha = min(1.0, params.control_dt_s / max(params.motor_time_constant_s, 1e-5))
        simulator.motor_speed_state_rad_s += alpha * (commanded_wheel_speed - simulator.motor_speed_state_rad_s)
        traction, _force_magnitudes, _direction = simulator.traction_state(
            qpos,
            qvel,
            simulator.motor_speed_state_rad_s,
        )
        simulator.step_physics(
            simulator.motor_speed_state_rad_s.copy(),
            force_head,
            force_chassis,
            torque_chassis,
            torque_head,
            traction,
        )
    return log


def _interp_series(times: np.ndarray, values: np.ndarray, sample_times: np.ndarray) -> np.ndarray:
    columns = [np.interp(sample_times, times, values[:, column]) for column in range(values.shape[1])]
    return np.column_stack(columns)


def _divergence_windows(
    times: np.ndarray,
    errors: np.ndarray,
    threshold: float,
    *,
    kind: str,
    max_windows: int = 5,
) -> list[dict[str, float | str]]:
    above = errors > threshold
    windows: list[dict[str, float | str]] = []
    start: int | None = None
    for index, active in enumerate(above):
        if active and start is None:
            start = index
        if start is not None and (not active or index == len(above) - 1):
            end = index if active else index - 1
            segment = errors[start : end + 1]
            worst_offset = int(np.argmax(segment))
            worst = start + worst_offset
            windows.append(
                {
                    "kind": kind,
                    "start_s": float(times[start]),
                    "end_s": float(times[end]),
                    "duration_s": float(times[end] - times[start]),
                    "max_error": float(segment[worst_offset]),
                    "worst_time_s": float(times[worst]),
                }
            )
            start = None
    return sorted(windows, key=lambda item: float(item["max_error"]), reverse=True)[:max_windows]


def compare_replay(
    run_log: RunLog,
    simulation_log: Drive3DLog,
    *,
    velocity_tolerance_m_s: float = 0.02,
    tilt_tolerance_deg: float = 2.0,
    wheel_tolerance_rad_s: float = 0.5,
) -> dict[str, object]:
    """Align real telemetry with replay output and summarize divergence."""
    arrays = simulation_log.arrays()
    sim_times = arrays["time_s"]
    real_times = np.asarray([sample.time_s for sample in run_log.samples])
    real_times = real_times - real_times[0]
    valid = real_times <= sim_times[-1] + 1e-9
    if not np.any(valid):
        raise ValueError("no real samples overlap the replay time range")
    real_times = real_times[valid]
    samples = run_log.samples[: len(real_times)]

    real_velocity = np.asarray([sample.estimated_velocity_xy_m_s for sample in samples])
    real_tilt_pitch_roll = np.asarray([sample.tilt_pitch_roll_rad for sample in samples])
    real_wheels = np.asarray([sample.measured_wheel_speed_rad_s for sample in samples])
    target_wheels = np.asarray([sample.target_wheel_speed_rad_s for sample in samples])
    sim_velocity = _interp_series(sim_times, arrays["shell_velocity_xy_m_s"], real_times)
    sim_roll_pitch = _interp_series(sim_times, arrays["roll_pitch_rad"], real_times)
    sim_wheels = _interp_series(sim_times, arrays["wheel_speed_rad_s"], real_times)
    sim_head_lateral = np.interp(real_times, sim_times, arrays["head_lateral_m"])

    velocity_error = np.linalg.norm(sim_velocity - real_velocity, axis=1)
    real_tilt_roll_pitch = -real_tilt_pitch_roll[:, ::-1]
    tilt_error_deg = np.rad2deg(np.linalg.norm(sim_roll_pitch - real_tilt_roll_pitch, axis=1))
    wheel_error = np.max(np.abs(sim_wheels - real_wheels), axis=1)
    real_tracking_error = np.max(np.abs(real_wheels - target_wheels), axis=1)
    commanded = _interp_series(sim_times, arrays["target_wheel_speed_rad_s"], real_times)
    sim_tracking_error = np.max(np.abs(sim_wheels - commanded), axis=1)

    head_retention_values = [sample.head_retention for sample in samples]
    finite = bool(np.all(np.isfinite(arrays["shell_xyz_m"])) and np.all(np.isfinite(sim_velocity)))
    windows = [
        *_divergence_windows(real_times, velocity_error, velocity_tolerance_m_s, kind="velocity"),
        *_divergence_windows(real_times, tilt_error_deg, tilt_tolerance_deg, kind="tilt"),
        *_divergence_windows(real_times, wheel_error, wheel_tolerance_rad_s, kind="wheel_speed"),
    ]
    windows.sort(key=lambda item: float(item["start_s"]))
    return {
        "finite": finite,
        "duration_s": float(real_times[-1]),
        "sample_count": int(len(real_times)),
        "velocity_error_m_s": {
            "rms": float(np.sqrt(np.mean(velocity_error**2))),
            "max": float(np.max(velocity_error)),
            "max_time_s": float(real_times[int(np.argmax(velocity_error))]),
            "final": float(velocity_error[-1]),
        },
        "tilt_error_deg": {
            "rms": float(np.sqrt(np.mean(tilt_error_deg**2))),
            "max": float(np.max(tilt_error_deg)),
            "max_time_s": float(real_times[int(np.argmax(tilt_error_deg))]),
            "final": float(tilt_error_deg[-1]),
        },
        "wheel_speed_error_rad_s": {
            "rms": float(np.sqrt(np.mean(wheel_error**2))),
            "max": float(np.max(wheel_error)),
            "max_time_s": float(real_times[int(np.argmax(wheel_error))]),
        },
        "wheel_tracking_error_rad_s": {
            "real_max": float(np.max(real_tracking_error)),
            "real_rms": float(np.sqrt(np.mean(real_tracking_error**2))),
            "simulated_max": float(np.max(sim_tracking_error)),
            "simulated_rms": float(np.sqrt(np.mean(sim_tracking_error**2))),
        },
        "simulated_head": {
            "max_lateral_mm": float(np.max(arrays["head_lateral_m"]) * 1000.0),
            "max_lateral_at_logged_samples_mm": float(np.max(sim_head_lateral) * 1000.0),
            "final_lateral_mm": float(arrays["head_lateral_m"][-1] * 1000.0),
            "detach_count": int(np.count_nonzero(arrays["head_detached"] & ~np.roll(arrays["head_detached"], 1))),
            "detached_final": bool(arrays["head_detached"][-1]),
        },
        "real_head_retention_state": {
            "startup_fraction": float(np.mean([value["startup"] for value in head_retention_values])),
            "centering_fraction": float(np.mean([value["centering"] for value in head_retention_values])),
            "final_torque_scale": float(head_retention_values[-1]["torque_scale"]),
            "min_speed_limit_m_s": float(np.min([value["speed_limit"] for value in head_retention_values])),
        },
        "real_input_state": {
            "max_command_speed_normalized": float(
                np.max(np.linalg.norm([sample.command_velocity_xy for sample in samples], axis=1))
            ),
            "max_command_yaw_rate_dps": float(np.max(np.abs([sample.command_yaw_rate_dps for sample in samples]))),
            "imu_valid_fraction": float(np.mean([sample.imu_valid for sample in samples])),
            "tof_all_valid_fraction": float(np.mean([sample.tof_valid_mask == 0b111 for sample in samples])),
        },
        "thresholds": {
            "velocity_m_s": float(velocity_tolerance_m_s),
            "tilt_deg": float(tilt_tolerance_deg),
            "wheel_speed_rad_s": float(wheel_tolerance_rad_s),
        },
        "divergence_windows": windows,
    }


def comparison_timeseries(
    run_log: RunLog,
    simulation_log: Drive3DLog,
) -> list[dict[str, float]]:
    """Per-real-sample real/simulated values for plotting or calibration notebooks."""
    arrays = simulation_log.arrays()
    sim_times = arrays["time_s"]
    real_times = np.asarray([sample.time_s for sample in run_log.samples])
    real_times = real_times - real_times[0]
    valid = real_times <= sim_times[-1] + 1e-9
    real_times = real_times[valid]
    samples = run_log.samples[: len(real_times)]
    sim_velocity = _interp_series(sim_times, arrays["shell_velocity_xy_m_s"], real_times)
    sim_roll_pitch = _interp_series(sim_times, arrays["roll_pitch_rad"], real_times)
    rows = []
    for index, sample in enumerate(samples):
        real_pitch, real_roll = sample.tilt_pitch_roll_rad
        rows.append(
            {
                "time_s": float(real_times[index]),
                "real_vx_m_s": float(sample.estimated_velocity_xy_m_s[0]),
                "real_vy_m_s": float(sample.estimated_velocity_xy_m_s[1]),
                "sim_vx_m_s": float(sim_velocity[index, 0]),
                "sim_vy_m_s": float(sim_velocity[index, 1]),
                "real_pitch_deg": float(np.rad2deg(real_pitch)),
                "real_roll_deg": float(np.rad2deg(real_roll)),
                "sim_pitch_deg": float(np.rad2deg(-sim_roll_pitch[index, 1])),
                "sim_roll_deg": float(np.rad2deg(-sim_roll_pitch[index, 0])),
            }
        )
    return rows
