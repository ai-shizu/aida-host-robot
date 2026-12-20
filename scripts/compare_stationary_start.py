#!/usr/bin/env python3
"""Compare control-off and zero-command stationary starts for the fixed 50 mm drive."""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("XLA_PYTHON_CLIENT_MEM_FRACTION", "0.30")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.compare_closed_loop_braking import candidate19_control_only_design, first_index_at_or_after  # noqa: E402
from scripts.optimize_two_wheel_configuration import (  # noqa: E402
    DESIGN_NAMES,
    HOLDOUT_ENVIRONMENTS,
    EnvironmentSpec,
    TrialSpec,
    parameters_for,
)
from simulation.drive3d.analysis import save_run  # noqa: E402
from simulation.drive3d.braking import DistanceSpeedBrakingConfig, DistanceSpeedBrakingController  # noqa: E402
from simulation.drive3d.firmware import build_firmware_bridge  # noqa: E402
from simulation.drive3d.runtime import Drive3DSimulator  # noqa: E402

CONTROL_MODES = ("control_off", "zero_command", "active_servo_hold")


@dataclass(frozen=True)
class StationaryTrialSpec:
    control_mode: str
    environment: EnvironmentSpec
    seed: int
    surface: str
    use_gpu: bool
    startup_time_s: float
    operation_duration_s: float
    settle_time_s: float | None
    save_artifacts: bool
    output_dir: Path
    design: tuple[float, ...]
    centering_x_gain_scale: float = 1.0
    fusion_encoder_position_coefficient: float = 0.8005
    fusion_pitch_position_coefficient: float = 0.831
    fusion_sphere_radius_m: float = 0.075
    servo_position_gain_per_s: float = 2.0
    servo_velocity_damping: float = 0.5
    lateral_roll_to_yaw_gain_dps_per_rad: float = 150.0
    lateral_terminal_fade_distance_m: float = 0.002


class ZeroBeforeOperationPolicy:
    """Zero the diagnostic until the operation start, then delegate to the servo."""

    def __init__(self, inner: DistanceSpeedBrakingController, operation_start_time_s: float) -> None:
        self.inner = inner
        self.operation_start_time_s = operation_start_time_s

    def command(self, time_s: float, observation: Any) -> tuple[float, ...]:
        if time_s < self.operation_start_time_s or observation is None:
            return (0.0, 0.0, 0.0)
        return self.inner.command(time_s, observation)

    def metrics(self) -> dict[str, float | bool | str | None]:
        return self.inner.metrics()


def stationary_active_hold_policy(spec: StationaryTrialSpec) -> ZeroBeforeOperationPolicy:
    design_values = {name: float(value) for name, value in zip(DESIGN_NAMES, spec.design, strict=True)}
    inner = DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=spec.startup_time_s,
            target_displacement_m=0.030,
            direction=1.0,
            cruise_speed_m_s=design_values["operation_speed_m_s"],
            braking_acceleration_m_s2=design_values["operation_acceleration_m_s2"],
            arrival_tolerance_m=0.0,
            signal_source="pitch_encoder_fusion",
            fusion_encoder_position_coefficient=spec.fusion_encoder_position_coefficient,
            fusion_pitch_position_coefficient=spec.fusion_pitch_position_coefficient,
            fusion_sphere_radius_m=spec.fusion_sphere_radius_m,
            terminal_mode="servo",
            servo_position_gain_per_s=spec.servo_position_gain_per_s,
            servo_velocity_damping=spec.servo_velocity_damping,
            lateral_roll_to_yaw_gain_dps_per_rad=spec.lateral_roll_to_yaw_gain_dps_per_rad,
            lateral_terminal_fade_distance_m=spec.lateral_terminal_fade_distance_m,
            servo_hold_at_first_observation=True,
        )
    )
    return ZeroBeforeOperationPolicy(inner, spec.startup_time_s)


def _relative_xy(values: np.ndarray, start: int) -> np.ndarray:
    return values[:, :2] - values[start, :2]


def _window_peak_to_peak(values: np.ndarray) -> float:
    if len(values) == 0:
        return 0.0
    return float(np.max(values) - np.min(values))


def _max_or_none(values: np.ndarray) -> float | None:
    if values.size == 0:
        return None
    return float(np.max(values))


def stationary_metrics(
    arrays: dict[str, np.ndarray],
    startup_time_s: float,
    *,
    fusion_encoder_position_coefficient: float = 0.8005,
    fusion_pitch_position_coefficient: float = 0.831,
    fusion_sphere_radius_m: float = 0.075,
) -> dict[str, float | bool | None]:
    time_s = arrays["time_s"]
    start = first_index_at_or_after(time_s, startup_time_s)
    final2_start = first_index_at_or_after(time_s, max(time_s[-1] - 2.0, time_s[0]))
    final2_s = max(float(time_s[-1] - time_s[final2_start]), 1e-9)
    op = slice(start, None)

    shell_rel_mm = _relative_xy(arrays["shell_xyz_m"], start) * 1000.0
    encoder_rel_mm = _relative_xy(arrays["estimated_xy_m"], start) * 1000.0
    measurement_rel_mm = encoder_rel_mm - shell_rel_mm

    encoder_x_rel_m = arrays["estimated_xy_m"][:, 0] - arrays["estimated_xy_m"][start, 0]
    pitch_rel_rad = arrays["estimated_roll_pitch_rad"][:, 1] - arrays["estimated_roll_pitch_rad"][start, 1]
    pitch_x_rel_mm = fusion_sphere_radius_m * pitch_rel_rad * 1000.0
    fusion_x_rel_mm = (
        fusion_encoder_position_coefficient * encoder_x_rel_m
        + fusion_pitch_position_coefficient * fusion_sphere_radius_m * pitch_rel_rad
    ) * 1000.0
    truth_x_rel_mm = (arrays["shell_xyz_m"][:, 0] - arrays["shell_xyz_m"][start, 0]) * 1000.0
    fusion_error_mm = fusion_x_rel_mm - truth_x_rel_mm
    pitch_error_mm = pitch_x_rel_mm - truth_x_rel_mm

    true_roll_pitch_deg = np.rad2deg(arrays["roll_pitch_rad"])
    estimated_roll_pitch_deg = np.rad2deg(arrays["estimated_roll_pitch_rad"])
    true_attitude_delta_deg = true_roll_pitch_deg - true_roll_pitch_deg[start]
    estimated_attitude_delta_deg = estimated_roll_pitch_deg - estimated_roll_pitch_deg[start]
    attitude_error_deg = estimated_attitude_delta_deg - true_attitude_delta_deg
    speed_mm_s = np.linalg.norm(arrays["shell_velocity_xy_m_s"], axis=1) * 1000.0
    tilt_deg = np.linalg.norm(true_roll_pitch_deg, axis=1)
    detached = arrays["head_detached"]
    detach_indices = np.flatnonzero(detached)
    attached_end = max(0, int(detach_indices[0]) - 1) if len(detach_indices) else len(time_s) - 1
    final_window = time_s >= time_s[-1] - 0.5
    duty = arrays["motor_duty"]
    target_wheel_speed = arrays["target_wheel_speed_rad_s"]
    command_x = arrays["command_normalized_xy"][:, 0]

    startup_shell_mm = np.linalg.norm(arrays["shell_xyz_m"][start, :2] - arrays["shell_xyz_m"][0, :2]) * 1000.0
    startup_encoder_mm = np.linalg.norm(arrays["estimated_xy_m"][start, :2] - arrays["estimated_xy_m"][0, :2]) * 1000.0
    startup_mask = time_s <= time_s[start]
    startup_path_mm = float(np.sum(np.linalg.norm(np.diff(arrays["shell_xyz_m"][: start + 1, :2], axis=0), axis=1)) * 1000.0)
    return {
        "head_retained": bool(not np.any(detached)),
        "startup_retained": bool(not np.any(detached[:start])),
        "first_detach_time_s": float(time_s[detach_indices[0]]) if len(detach_indices) else None,
        "startup_net_displacement_mm": float(startup_shell_mm),
        "startup_path_mm": startup_path_mm,
        "startup_final_speed_mm_s": float(speed_mm_s[start]),
        "startup_max_speed_mm_s": float(np.max(speed_mm_s[startup_mask])),
        "startup_max_tilt_deg": float(np.max(tilt_deg[: start + 1])),
        "startup_max_head_lateral_mm": float(np.max(arrays["head_lateral_m"][: start + 1]) * 1000.0),
        "startup_encoder_displacement_mm": float(startup_encoder_mm),
        "operation_final_x_mm": float(shell_rel_mm[-1, 0]),
        "operation_final_y_mm": float(shell_rel_mm[-1, 1]),
        "operation_final_xy_mm": float(np.linalg.norm(shell_rel_mm[-1])),
        "operation_path_mm": float(np.sum(np.linalg.norm(np.diff(shell_rel_mm[start:], axis=0), axis=1))),
        "operation_max_speed_mm_s": float(np.max(speed_mm_s[op])),
        "operation_max_tilt_deg": float(np.max(tilt_deg[op])),
        "operation_max_head_lateral_mm": float(np.max(arrays["head_lateral_m"][op]) * 1000.0),
        "final_mean_speed_mm_s": float(np.mean(speed_mm_s[final2_start:])),
        "final_net_speed_mm_s": float(np.linalg.norm(shell_rel_mm[-1] - shell_rel_mm[final2_start]) / final2_s),
        "final_x_peak_to_peak_mm": float(_window_peak_to_peak(arrays["shell_xyz_m"][final2_start:, 0] * 1000.0)),
        "final_y_peak_to_peak_mm": float(_window_peak_to_peak(arrays["shell_xyz_m"][final2_start:, 1] * 1000.0)),
        "final_tilt_peak_to_peak_deg": float(_window_peak_to_peak(tilt_deg[final2_start:])),
        "final_tilt_deg": float(tilt_deg[-1]),
        "final_encoder_x_mm": float(encoder_rel_mm[-1, 0]),
        "final_encoder_y_mm": float(encoder_rel_mm[-1, 1]),
        "final_encoder_xy_mm": float(np.linalg.norm(encoder_rel_mm[-1])),
        "final_measurement_error_xy_mm": float(np.linalg.norm(measurement_rel_mm[-1])),
        "max_measurement_error_xy_mm": _max_or_none(np.linalg.norm(measurement_rel_mm[start : attached_end + 1], axis=1)),
        "attached_final_xy_mm": float(np.linalg.norm(shell_rel_mm[attached_end])),
        "attached_final_measurement_error_xy_mm": float(np.linalg.norm(measurement_rel_mm[attached_end])),
        "attached_final_tilt_deg": float(tilt_deg[attached_end]),
        "attached_final_speed_mm_s": float(speed_mm_s[attached_end]),
        "final_fusion_x_mm": float(fusion_x_rel_mm[-1]),
        "final_fusion_error_x_mm": float(fusion_error_mm[-1]),
        "attached_final_fusion_error_x_mm": float(fusion_error_mm[attached_end]),
        "max_abs_fusion_error_x_mm": _max_or_none(np.abs(fusion_error_mm[start : attached_end + 1])),
        "final_pitch_x_mm": float(pitch_x_rel_mm[-1]),
        "final_pitch_error_x_mm": float(pitch_error_mm[-1]),
        "max_abs_pitch_error_x_mm": _max_or_none(np.abs(pitch_error_mm[start : attached_end + 1])),
        "final_estimated_roll_error_deg": float(attitude_error_deg[-1, 0]),
        "final_estimated_pitch_error_deg": float(attitude_error_deg[-1, 1]),
        "max_abs_estimated_roll_error_deg": _max_or_none(np.abs(attitude_error_deg[start : attached_end + 1, 0])),
        "max_abs_estimated_pitch_error_deg": _max_or_none(np.abs(attitude_error_deg[start : attached_end + 1, 1])),
        "operation_mean_abs_command_x": float(np.mean(np.abs(command_x[op]))),
        "final_mean_command_x": float(np.mean(command_x[final_window])),
        "operation_zero_command_fraction": float(np.mean(np.abs(command_x[op]) < 1e-9)),
        "operation_max_abs_duty": float(np.max(np.abs(duty[op]))),
        "final_mean_abs_duty": float(np.mean(np.abs(duty[final_window]))),
        "operation_max_abs_target_wheel_speed_rad_s": float(np.max(np.abs(target_wheel_speed[op]))),
    }


def run_stationary_trial(spec: StationaryTrialSpec) -> dict[str, Any]:
    if spec.control_mode not in CONTROL_MODES:
        raise ValueError(f"unknown control mode {spec.control_mode}")
    optimizer_spec = TrialSpec(
        design_id=0,
        round_index=0,
        design=spec.design,
        environment=spec.environment,
        direction="forward_stop",
        seed=spec.seed,
        surface=spec.surface,
        use_gpu=spec.use_gpu,
        startup_time_s=spec.startup_time_s,
        operation_duration_s=spec.operation_duration_s,
        drive_before_stop_s=0.0,
        target_displacement_mm=0.0,
    )
    params = parameters_for(np.asarray(spec.design, dtype=float), spec.environment, optimizer_spec)
    if spec.centering_x_gain_scale != 1.0:
        params = replace(
            params,
            controller_head_retention_centering_x_gain_m_s_per_rad=(
                params.controller_head_retention_centering_x_gain_m_s_per_rad * spec.centering_x_gain_scale
            ),
        )
    if spec.settle_time_s is not None:
        params = replace(params, settle_time_s=spec.settle_time_s)
    if spec.control_mode == "control_off":
        params = replace(params, wheel_motor_actuators_enabled=False)

    started = time.perf_counter()
    simulator = Drive3DSimulator(params, use_gpu=spec.use_gpu, seed=spec.seed)
    simulation_end_s = spec.startup_time_s + spec.operation_duration_s
    policy = stationary_active_hold_policy(spec) if spec.control_mode == "active_servo_hold" else None
    log, base_metrics = simulator.run(
        simulation_end_s,
        velocity_command_xy=(0.0, 0.0, 0.0),
        velocity_command_policy=policy,
    )
    arrays = log.arrays()
    metrics = dict(base_metrics)
    metrics.update(
        stationary_metrics(
            arrays,
            spec.startup_time_s,
            fusion_encoder_position_coefficient=spec.fusion_encoder_position_coefficient,
            fusion_pitch_position_coefficient=spec.fusion_pitch_position_coefficient,
            fusion_sphere_radius_m=spec.fusion_sphere_radius_m,
        )
    )
    artifact_paths: dict[str, str] = {}
    if spec.save_artifacts:
        name = f"{spec.environment.key}_{spec.control_mode}_seed{spec.seed}"
        artifact_paths = {
            key: str(path)
            for key, path in save_run(
                spec.output_dir / "runs",
                log,
                metrics,
                params,
                xml=simulator.xml,
                name=name,
            ).items()
        }
    return {
        "control_mode": spec.control_mode,
        "environment": asdict(spec.environment),
        "seed": spec.seed,
        "surface": spec.surface,
        "metrics": metrics,
        "artifact_paths": artifact_paths,
        "wall_time_s": time.perf_counter() - started,
    }


def pair_comparisons(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    comparisons = []
    grouped: dict[tuple[str, int], dict[str, dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault((row["environment"]["key"], int(row["seed"])), {})[row["control_mode"]] = row
    for (environment, seed), pair in sorted(grouped.items()):
        if "control_off" not in pair or "zero_command" not in pair:
            continue
        off = pair["control_off"]["metrics"]
        zero = pair["zero_command"]["metrics"]
        comparisons.append(
            {
                "environment": environment,
                "seed": seed,
                "control_induced_final_xy_difference_mm": float(
                    np.linalg.norm(
                        np.array([zero["operation_final_x_mm"], zero["operation_final_y_mm"]])
                        - np.array([off["operation_final_x_mm"], off["operation_final_y_mm"]])
                    )
                ),
                "control_induced_final_speed_difference_mm_s": float(zero["final_net_speed_mm_s"] - off["final_net_speed_mm_s"]),
                "zero_minus_off_final_tilt_deg": float(zero["final_tilt_deg"] - off["final_tilt_deg"]),
                "control_off_measurement_error_xy_mm": off["final_measurement_error_xy_mm"],
                "zero_command_measurement_error_xy_mm": zero["final_measurement_error_xy_mm"],
            }
        )
    return comparisons


def markdown_report(rows: list[dict[str, Any]], comparisons: list[dict[str, Any]]) -> str:
    lines = [
        "# Stationary-start control baseline",
        "",
        "`control_off` removes the wheel velocity actuators while keeping passive wheel contact, joint damping, friction loss, sensors, and firmware estimation active; its duty columns are unapplied requests, included only as measurements of what the firmware would have done. `zero_command` keeps the production controller enabled with a sustained zero translation/yaw command. `active_servo_hold` keeps zero through startup, then uses the existing centering-0.5 encoder+pitch servo to hold the fused position at the operation boundary with arrival-zero disabled. Shell pose is simulator ground truth; encoder, pitch, fusion, duty, and attitude-estimate rows are firmware-internal real-robot signals. Final net/mean speed and peak-to-peak values use the last 2 s; final duty uses the last 0.5 s.",
        "",
        "| contact condition | seed | mode | head retained | startup net [mm] | op final xy [mm] | op path [mm] | final net/mean speed [mm/s] | final x/y p-p [mm] | final tilt p-p [deg] | attached encoder err xy [mm] | attached fusion err x [mm] | max tilt [deg] | mean final duty |",
        "|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        metrics = row["metrics"]
        lines.append(
            "| {environment} | {seed} | {mode} | {head} | {startup:.2f} | {xy:.2f} | {path:.2f} | {speed:.2f}/{meanspeed:.2f} | {xpp:.2f}/{ypp:.2f} | {tiltpp:.2f} | {encerr:.2f} | {fusionerr:.2f} | {tilt:.2f} | {duty:.3f} |".format(
                environment=row["environment"]["key"],
                seed=row["seed"],
                mode=row["control_mode"],
                head="yes" if metrics["head_retained"] else "no",
                startup=metrics["startup_net_displacement_mm"],
                xy=metrics["operation_final_xy_mm"],
                path=metrics["operation_path_mm"],
                speed=metrics["final_net_speed_mm_s"],
                meanspeed=metrics["final_mean_speed_mm_s"],
                xpp=metrics["final_x_peak_to_peak_mm"],
                ypp=metrics["final_y_peak_to_peak_mm"],
                tiltpp=metrics["final_tilt_peak_to_peak_deg"],
                encerr=metrics.get("attached_final_measurement_error_xy_mm", metrics["final_measurement_error_xy_mm"]),
                fusionerr=metrics.get("attached_final_fusion_error_x_mm", metrics["final_fusion_error_x_mm"]),
                tilt=metrics["operation_max_tilt_deg"],
                duty=metrics["final_mean_abs_duty"],
            )
        )
    lines.extend(
        [
            "",
            "## Paired zero-command minus control-off differences",
            "",
            "| contact condition | seed | final xy difference [mm] | final speed difference [mm/s] | final tilt difference [deg] | off encoder err xy [mm] | zero encoder err xy [mm] |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for row in comparisons:
        lines.append(
            "| {environment} | {seed} | {xy:.2f} | {speed:.2f} | {tilt:.2f} | {off:.2f} | {zero:.2f} |".format(
                environment=row["environment"],
                seed=row["seed"],
                xy=row["control_induced_final_xy_difference_mm"],
                speed=row["control_induced_final_speed_difference_mm_s"],
                tilt=row["zero_minus_off_final_tilt_deg"],
                off=row["control_off_measurement_error_xy_mm"],
                zero=row["zero_command_measurement_error_xy_mm"],
            )
        )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--candidates-json", type=Path, default=ROOT / "docs/two-wheel-ml-screen-2026-12-19.json")
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--surface", choices=["smooth", "beads"], default="smooth")
    parser.add_argument("--environments", nargs="+", default=[row.key for row in HOLDOUT_ENVIRONMENTS])
    parser.add_argument("--control-modes", nargs="+", choices=CONTROL_MODES, default=list(CONTROL_MODES))
    parser.add_argument("--seed-offsets", nargs="+", type=int, default=[200, 600, 800])
    parser.add_argument("--startup-time-s", type=float, default=10.0)
    parser.add_argument("--operation-duration-s", type=float, default=18.5)
    parser.add_argument("--settle-time-s", type=float, default=None)
    parser.add_argument("--centering-x-gain-scale", type=float, default=0.5)
    parser.add_argument("--save-artifacts", action="store_true")
    args = parser.parse_args()
    if args.surface == "smooth" and not args.gpu:
        raise ValueError("smooth inner-surface trials require --gpu")
    environments = tuple(row for row in HOLDOUT_ENVIRONMENTS if row.key in args.environments)
    if len(environments) != len(args.environments):
        missing = sorted(set(args.environments) - {row.key for row in environments})
        raise ValueError(f"unknown environments: {missing}")
    design = candidate19_control_only_design(args.candidates_json)
    design_tuple = tuple(float(design[name]) for name in DESIGN_NAMES)
    specs = [
        StationaryTrialSpec(
            control_mode=control_mode,
            environment=environment,
            # Stationary rows have no direction; use the forward-row noise stream
            # for each seed offset so they sample the same seed family as the
            # preceding long-running directional trials.
            seed=seed_offset + 1,
            surface=args.surface,
            use_gpu=args.gpu,
            startup_time_s=args.startup_time_s,
            operation_duration_s=args.operation_duration_s,
            settle_time_s=args.settle_time_s,
            save_artifacts=args.save_artifacts,
            output_dir=args.output_dir,
            design=design_tuple,
            centering_x_gain_scale=args.centering_x_gain_scale,
        )
        for seed_offset in args.seed_offsets
        for environment in environments
        for control_mode in args.control_modes
    ]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    build_firmware_bridge()
    if args.jobs <= 1:
        rows = [run_stationary_trial(spec) for spec in specs]
    else:
        with mp.Pool(processes=args.jobs) as pool:
            rows = pool.map(run_stationary_trial, specs, chunksize=1)
    comparisons = pair_comparisons(rows)
    payload = {
        "purpose": "Identify whether rocking, measurement error, or control-induced motion appears without any driving command from a stationary start",
        "control_modes": {
            "control_off": "wheel velocity actuators omitted; passive wheel contact, damping, friction loss, sensors, and firmware estimation remain active, while logged duty is an unapplied firmware request",
            "zero_command": "production body controller remains enabled with zero translation and yaw command",
            "active_servo_hold": "after startup, the existing centering-0.5 encoder+pitch servo holds the fused position measured at the operation boundary with arrival-zero disabled",
        },
        "startup_time_s": args.startup_time_s,
        "operation_duration_s": args.operation_duration_s,
        "settle_time_s": args.settle_time_s,
        "centering_x_gain_scale": args.centering_x_gain_scale,
        "seed_offsets": args.seed_offsets,
        "noise_seed_rule": "seed offset + 1, matching the forward-row noise stream because stationary rows have no direction",
        "rows": rows,
        "paired_comparisons": comparisons,
        "wall_time_s": time.perf_counter() - started,
    }
    (args.output_dir / "stationary_start_comparison.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    (args.output_dir / "stationary_start_comparison.md").write_text(markdown_report(rows, comparisons))
    print(json.dumps({"trial_count": len(rows), "output_dir": str(args.output_dir)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
