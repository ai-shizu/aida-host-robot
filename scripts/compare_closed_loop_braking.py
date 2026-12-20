#!/usr/bin/env python3
"""Compare fixed-time and distance-speed braking for the fixed 50 mm two-wheel drive."""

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

from scripts.optimize_two_wheel_configuration import (  # noqa: E402
    DESIGN_NAMES,
    HOLDOUT_ENVIRONMENTS,
    TRAIN_ENVIRONMENTS,
    EnvironmentSpec,
    TrialSpec,
    control_only_design,
    parameters_for,
    score_case,
)
from scripts.validate_diff_drive_head_retention import operational_metrics  # noqa: E402
from simulation.drive3d.analysis import save_run  # noqa: E402
from simulation.drive3d.braking import DistanceSpeedBrakingConfig, DistanceSpeedBrakingController  # noqa: E402
from simulation.drive3d.firmware import build_firmware_bridge  # noqa: E402
from simulation.drive3d.runtime import Drive3DSimulator  # noqa: E402


@dataclass(frozen=True)
class ClosedLoopTrialSpec:
    braking_mode: str
    environment: EnvironmentSpec
    direction: str
    seed: int
    surface: str
    use_gpu: bool
    startup_time_s: float
    operation_duration_s: float
    drive_before_stop_s: float
    target_displacement_mm: float
    save_artifacts: bool
    output_dir: Path
    design: tuple[float, ...]
    reference_gap_target_m: float = 0.0005
    reference_gap_time_constant_s: float = 0.2
    fusion_encoder_position_coefficient: float = 0.8005
    fusion_pitch_position_coefficient: float = 0.831
    servo_position_gain_per_s: float = 0.8
    servo_velocity_damping: float = 0.5
    servo_terminal_damping_fade_distance_m: float = 0.0
    servo_terminal_position_gain_scale: float = 1.0
    servo_terminal_gain_fade_distance_m: float = 0.0
    zero_speed_tolerance_m_s: float = 0.002
    arrival_tolerance_m: float = 0.0005
    servo_zero_hold_duration_s: float = 0.0
    servo_zero_speed_confirmation_window_s: float = 0.0
    operation_torque_scale: float = 1.0
    centering_x_gain_scale: float = 1.0
    tilt_damping_x_gain_scale: float = 1.0
    outer_cruise_speed_scale: float = 1.0
    lateral_roll_to_yaw_gain_dps_per_rad: float = 0.0
    lateral_yaw_rate_damping: float = 0.0
    lateral_max_yaw_rate_dps: float = 15.0
    lateral_terminal_fade_distance_m: float = 0.0
    servo_terminal_gyro_velocity_coefficient_m_per_rad: float = 0.0
    servo_terminal_gyro_rate_time_constant_s: float = 0.01
    zero_hold_after_s: float = 0.0
    active_hold_after_s: float = 0.0
    servo_stall_hold_progress_tolerance_m: float = 0.0
    servo_stall_hold_window_s: float = 2.0
    servo_stall_pitch_only_position: bool = False


def candidate19_control_only_design(candidates_json: Path) -> dict[str, float]:
    payload = json.loads(candidates_json.read_text())
    summary = next((row for row in payload.get("design_summaries", []) if row["design_id"] == 19), None)
    if summary is None:
        raise ValueError(f"{candidates_json} has no design_id 19")
    return control_only_design(summary["design"])


def first_index_at_or_after(time_s: np.ndarray, target_s: float) -> int:
    return min(int(np.searchsorted(time_s, target_s)), len(time_s) - 1)


def target_errors(
    arrays: dict[str, np.ndarray],
    operation_start_s: float,
    direction_sign: float,
    target_displacement_mm: float,
) -> dict[str, float]:
    start = first_index_at_or_after(arrays["time_s"], operation_start_s)
    target_xy_m = np.array([direction_sign * target_displacement_mm / 1000.0, 0.0])
    truth_relative_xy_m = arrays["shell_xyz_m"][-1, :2] - arrays["shell_xyz_m"][start, :2]
    estimate_relative_xy_m = arrays["estimated_xy_m"][-1, :2] - arrays["estimated_xy_m"][start, :2]
    final_window_start = first_index_at_or_after(arrays["time_s"], max(arrays["time_s"][-1] - 2.0, arrays["time_s"][0]))
    final_window_s = float(arrays["time_s"][-1] - arrays["time_s"][final_window_start])
    result = {
        "final_net_speed_mm_s": float(
            np.linalg.norm(arrays["shell_xyz_m"][-1, :2] - arrays["shell_xyz_m"][final_window_start, :2])
            / final_window_s
            * 1000.0
        ),
        "ground_truth_final_directed_displacement_mm": float(direction_sign * truth_relative_xy_m[0] * 1000.0),
        "ground_truth_final_target_error_mm": float(np.linalg.norm(truth_relative_xy_m - target_xy_m) * 1000.0),
        "encoder_final_directed_displacement_mm": float(direction_sign * estimate_relative_xy_m[0] * 1000.0),
        "encoder_final_target_error_mm": float(np.linalg.norm(estimate_relative_xy_m - target_xy_m) * 1000.0),
    }
    detached_indices = np.flatnonzero(arrays["head_detached"])
    if len(detached_indices):
        # Detachment can occur during startup; keep the actual last attached sample.
        last_attached = max(0, int(detached_indices[0]) - 1)
        truth_at_loss_xy_m = arrays["shell_xyz_m"][last_attached, :2] - arrays["shell_xyz_m"][start, :2]
        estimate_at_loss_xy_m = arrays["estimated_xy_m"][last_attached, :2] - arrays["estimated_xy_m"][start, :2]
        result["ground_truth_target_error_at_head_loss_mm"] = float(
            np.linalg.norm(truth_at_loss_xy_m - target_xy_m) * 1000.0
        )
        result["encoder_target_error_at_head_loss_mm"] = float(np.linalg.norm(estimate_at_loss_xy_m - target_xy_m) * 1000.0)
    return result


class ZeroHoldAfterPolicy:
    """Diagnostic policy that follows another policy, then commands zero once."""

    def __init__(self, inner: DistanceSpeedBrakingController, hold_time_s: float) -> None:
        self.inner = inner
        self.hold_time_s = hold_time_s

    def command(self, time_s: float, observation: Any) -> tuple[float, ...]:
        if time_s >= self.hold_time_s:
            return (0.0, 0.0, 0.0)
        return self.inner.command(time_s, observation)

    def metrics(self) -> dict[str, float | bool | str | None]:
        metrics = self.inner.metrics()
        metrics["zero_hold_after_s"] = self.hold_time_s
        return metrics


class ActiveHoldAfterPolicy:
    """Diagnostic policy that keeps servoing around the position held at a fixed time."""

    def __init__(self, inner: DistanceSpeedBrakingController, hold_time_s: float) -> None:
        self.inner = inner
        self.hold_time_s = hold_time_s
        self._hold_armed = False

    def command(self, time_s: float, observation: Any) -> tuple[float, ...]:
        if time_s >= self.hold_time_s and not self._hold_armed:
            self.inner.hold_target_here()
            self._hold_armed = True
        return self.inner.command(time_s, observation)

    def metrics(self) -> dict[str, float | bool | str | None]:
        metrics = self.inner.metrics()
        metrics["active_hold_after_s"] = self.hold_time_s
        return metrics


def policy_for(
    spec: ClosedLoopTrialSpec,
    design_values: dict[str, float],
    direction_sign: float,
    normalized_command_full_scale_speed_m_s: float,
) -> DistanceSpeedBrakingController:
    if spec.braking_mode.endswith("shell_truth"):
        signal_source = "shell_ground_truth"
    elif spec.braking_mode.endswith("fusion"):
        signal_source = "pitch_encoder_fusion"
    else:
        signal_source = "encoder_odometry"
    if spec.braking_mode.startswith("trigger_hold"):
        terminal_mode = "trigger_hold"
    elif spec.braking_mode.startswith("reference_aware"):
        terminal_mode = "reference_aware"
    elif spec.braking_mode.startswith("servo"):
        terminal_mode = "servo"
    else:
        terminal_mode = "continuous_profile"
    return DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=spec.startup_time_s,
            target_displacement_m=spec.target_displacement_mm / 1000.0,
            direction=direction_sign,
            cruise_speed_m_s=design_values["operation_speed_m_s"] * spec.outer_cruise_speed_scale,
            braking_acceleration_m_s2=design_values["operation_acceleration_m_s2"],
            signal_source=signal_source,
            normalized_command_full_scale_speed_m_s=normalized_command_full_scale_speed_m_s,
            terminal_mode=terminal_mode,
            reference_gap_target_m=spec.reference_gap_target_m,
            reference_gap_time_constant_s=spec.reference_gap_time_constant_s,
            fusion_encoder_position_coefficient=spec.fusion_encoder_position_coefficient,
            fusion_pitch_position_coefficient=spec.fusion_pitch_position_coefficient,
            servo_position_gain_per_s=spec.servo_position_gain_per_s,
            servo_velocity_damping=spec.servo_velocity_damping,
            servo_terminal_damping_fade_distance_m=spec.servo_terminal_damping_fade_distance_m,
            servo_terminal_position_gain_scale=spec.servo_terminal_position_gain_scale,
            servo_terminal_gain_fade_distance_m=spec.servo_terminal_gain_fade_distance_m,
            zero_speed_tolerance_m_s=spec.zero_speed_tolerance_m_s,
            arrival_tolerance_m=spec.arrival_tolerance_m,
            servo_zero_hold_duration_s=spec.servo_zero_hold_duration_s,
            servo_zero_speed_confirmation_window_s=spec.servo_zero_speed_confirmation_window_s,
            lateral_roll_to_yaw_gain_dps_per_rad=spec.lateral_roll_to_yaw_gain_dps_per_rad,
            lateral_yaw_rate_damping=spec.lateral_yaw_rate_damping,
            lateral_max_yaw_rate_dps=spec.lateral_max_yaw_rate_dps,
            lateral_terminal_fade_distance_m=spec.lateral_terminal_fade_distance_m,
            servo_terminal_gyro_velocity_coefficient_m_per_rad=spec.servo_terminal_gyro_velocity_coefficient_m_per_rad,
            servo_terminal_gyro_rate_time_constant_s=spec.servo_terminal_gyro_rate_time_constant_s,
            servo_stall_hold_progress_tolerance_m=spec.servo_stall_hold_progress_tolerance_m,
            servo_stall_hold_window_s=spec.servo_stall_hold_window_s,
            servo_stall_pitch_only_position=spec.servo_stall_pitch_only_position,
        )
    )


def run_closed_loop_trial(spec: ClosedLoopTrialSpec) -> dict[str, Any]:
    direction_sign = 1.0 if spec.direction == "forward" else -1.0
    design = np.asarray(spec.design, dtype=float)
    if spec.operation_torque_scale != 1.0:
        design = design.copy()
        design[DESIGN_NAMES.index("operation_torque_nm")] *= spec.operation_torque_scale
    design_values = {name: float(value) for name, value in zip(DESIGN_NAMES, design, strict=True)}
    optimizer_spec = TrialSpec(
        design_id=0,
        round_index=0,
        design=spec.design,
        environment=spec.environment,
        direction=f"{spec.direction}_stop",
        seed=spec.seed,
        surface=spec.surface,
        use_gpu=spec.use_gpu,
        startup_time_s=spec.startup_time_s,
        operation_duration_s=spec.operation_duration_s,
        drive_before_stop_s=spec.drive_before_stop_s,
        target_displacement_mm=spec.target_displacement_mm,
    )
    params = parameters_for(design, spec.environment, optimizer_spec)
    if spec.centering_x_gain_scale != 1.0:
        params = replace(
            params,
            controller_head_retention_centering_x_gain_m_s_per_rad=(
                params.controller_head_retention_centering_x_gain_m_s_per_rad * spec.centering_x_gain_scale
            ),
        )
    if spec.tilt_damping_x_gain_scale != 1.0:
        params = replace(
            params,
            controller_head_retention_tilt_damping_x_gain_m_per_rad=(
                params.controller_head_retention_tilt_damping_x_gain_m_per_rad * spec.tilt_damping_x_gain_scale
            ),
        )
    fixed_stop_time_s = spec.startup_time_s + spec.drive_before_stop_s
    velocity = (0.5 * direction_sign, 0.0)
    policy = (
        policy_for(spec, design_values, direction_sign, params.controller_max_speed_m_s)
        if spec.braking_mode != "fixed_time"
        else None
    )
    if policy is not None and spec.zero_hold_after_s > 0.0:
        policy = ZeroHoldAfterPolicy(policy, spec.zero_hold_after_s)
    if policy is not None and spec.active_hold_after_s > 0.0:
        policy = ActiveHoldAfterPolicy(policy, spec.active_hold_after_s)
    started = time.perf_counter()
    simulator = Drive3DSimulator(params, use_gpu=spec.use_gpu, seed=spec.seed)
    log, metrics = simulator.run(
        spec.startup_time_s + spec.operation_duration_s,
        velocity_command_xy=(0.0, 0.0) if policy is not None else velocity,
        command_change_time_s=None if policy is not None else fixed_stop_time_s,
        command_after_xy=(0.0, 0.0),
        velocity_command_policy=policy,
    )
    arrays = log.arrays()
    if policy is None:
        stop_time_s = fixed_stop_time_s
    elif spec.zero_hold_after_s > 0.0:
        stop_time_s = spec.zero_hold_after_s
    else:
        stop_time_s = metrics.get("arrival_stop_command_time_s")
    combined: dict[str, Any] = dict(metrics)
    combined.update(operational_metrics(arrays, spec.startup_time_s, stop_time_s))
    combined.update(target_errors(arrays, spec.startup_time_s, direction_sign, spec.target_displacement_mm))
    combined["final_position_error_from_target_mm"] = combined["ground_truth_final_target_error_mm"]
    if "command_yaw_rate_dps" in arrays:
        combined["max_abs_command_yaw_rate_dps"] = float(np.max(np.abs(arrays["command_yaw_rate_dps"])))
        final_command_window = arrays["time_s"] >= arrays["time_s"][-1] - 0.5
        combined["final_mean_abs_command_yaw_rate_dps"] = float(np.mean(np.abs(arrays["command_yaw_rate_dps"][final_command_window])))
    combined["simulation_end_time_s"] = spec.startup_time_s + spec.operation_duration_s
    scored = score_case(combined, f"{spec.direction}_stop", spec.target_displacement_mm, use_final_position_objective=True)
    artifact_paths: dict[str, str] = {}
    if spec.save_artifacts:
        name = f"{spec.environment.key}_{spec.braking_mode}_{spec.direction}"
        artifact_paths = {
            key: str(path)
            for key, path in save_run(
                spec.output_dir / "runs",
                log,
                combined,
                params,
                xml=simulator.xml,
                name=name,
            ).items()
        }
    compact_keys = [
        "finite",
        "head_retained",
        "startup_retained",
        "first_detach_time_s",
        "detached_before_stop_command",
        "stop_performance_evaluable",
        "operation_max_tilt_deg",
        "operation_max_head_lateral_mm",
        "operation_dx_mm",
        "operation_dy_mm",
        "stop_command_time_s",
        "displacement_at_stop_command_mm",
        "path_after_stop_while_attached_mm",
        "net_displacement_after_stop_while_attached_mm",
        "speed_at_stop_command_m_s",
        "final_speed_while_attached_m_s",
        "final_mean_speed_m_s",
        "zero_command_episode_count",
        "hold_target_displacement_mm",
        "stall_hold_time_s",
        "active_hold_after_s",
        "zero_hold_after_s",
        "max_abs_command_yaw_rate_dps",
        "final_mean_abs_command_yaw_rate_dps",
        "final_net_speed_mm_s",
        "ground_truth_final_directed_displacement_mm",
        "ground_truth_final_target_error_mm",
        "encoder_final_directed_displacement_mm",
        "encoder_final_target_error_mm",
        "ground_truth_target_error_at_head_loss_mm",
        "encoder_target_error_at_head_loss_mm",
        "arrival_stop_command_time_s",
        "arrival_estimated_remaining_mm",
        "arrival_estimated_speed_m_s",
        "controller_final_directed_displacement_mm",
        "controller_final_directed_speed_m_s",
        "max_abs_reference_gap_mm",
        "final_abs_reference_gap_mm",
        "braking_input_position_signal",
        "braking_input_velocity_signal",
        "braking_signal_source",
        "braking_uses_shell_ground_truth",
        "backend",
    ]
    return {
        "braking_mode": spec.braking_mode,
        "environment": asdict(spec.environment),
        "direction": spec.direction,
        "seed": spec.seed,
        "surface": spec.surface,
        "design": design_values,
        "score": scored["score"],
        "legacy_stop_command_success": scored["success"],
        "optimizer_score_terms": scored,
        "arrival_commanded": policy is None or metrics.get("arrival_stop_command_time_s") is not None,
        "stop_time_used_for_metrics_s": stop_time_s,
        "metrics": {key: combined.get(key) for key in compact_keys},
        "artifact_paths": artifact_paths,
        "wall_time_s": time.perf_counter() - started,
    }


def trial_specs(args: argparse.Namespace, design: dict[str, float]) -> list[ClosedLoopTrialSpec]:
    environments = tuple(row for row in (*HOLDOUT_ENVIRONMENTS, *TRAIN_ENVIRONMENTS) if row.key in args.environments)
    if len(environments) != len(args.environments):
        missing = sorted(set(args.environments) - {row.key for row in environments})
        raise ValueError(f"unknown environments: {missing}")
    design_tuple = tuple(float(design[name]) for name in DESIGN_NAMES)
    return [
        ClosedLoopTrialSpec(
            braking_mode=mode,
            environment=environment,
            direction=direction,
            seed=args.seed_offset + (1 if direction == "forward" else 2),
            surface=args.surface,
            use_gpu=args.gpu,
            startup_time_s=args.startup_time_s,
            operation_duration_s=args.operation_duration_s,
            drive_before_stop_s=args.drive_before_stop_s,
            target_displacement_mm=args.target_displacement_mm,
            save_artifacts=args.save_artifacts,
            output_dir=args.output_dir,
            design=design_tuple,
            reference_gap_target_m=args.reference_gap_target_mm / 1000.0,
            reference_gap_time_constant_s=args.reference_gap_time_constant_s,
            fusion_encoder_position_coefficient=args.fusion_encoder_coefficient,
            fusion_pitch_position_coefficient=args.fusion_pitch_coefficient,
            servo_position_gain_per_s=args.servo_position_gain_per_s,
            servo_velocity_damping=args.servo_velocity_damping,
            servo_terminal_damping_fade_distance_m=args.servo_terminal_damping_fade_mm / 1000.0,
            servo_terminal_position_gain_scale=args.servo_terminal_position_gain_scale,
            servo_terminal_gain_fade_distance_m=args.servo_terminal_gain_fade_mm / 1000.0,
            zero_speed_tolerance_m_s=args.zero_speed_tolerance_mm_s / 1000.0,
            arrival_tolerance_m=args.arrival_tolerance_mm / 1000.0,
            servo_zero_hold_duration_s=args.servo_zero_hold_s,
            servo_zero_speed_confirmation_window_s=args.servo_zero_speed_confirmation_window_s,
            operation_torque_scale=args.operation_torque_scale,
            centering_x_gain_scale=args.centering_x_gain_scale,
            tilt_damping_x_gain_scale=args.tilt_damping_x_gain_scale,
            outer_cruise_speed_scale=args.outer_cruise_speed_scale,
            lateral_roll_to_yaw_gain_dps_per_rad=args.lateral_roll_to_yaw_gain_dps_per_rad,
            lateral_yaw_rate_damping=args.lateral_yaw_rate_damping,
            lateral_max_yaw_rate_dps=args.lateral_max_yaw_rate_dps,
            lateral_terminal_fade_distance_m=args.lateral_terminal_fade_mm / 1000.0,
            servo_terminal_gyro_velocity_coefficient_m_per_rad=args.servo_terminal_gyro_velocity_coefficient_mm_per_rad / 1000.0,
            servo_terminal_gyro_rate_time_constant_s=args.servo_terminal_gyro_rate_time_constant_s,
            zero_hold_after_s=args.zero_hold_after_s,
            active_hold_after_s=args.active_hold_after_s,
            servo_stall_hold_progress_tolerance_m=args.servo_stall_hold_progress_tolerance_mm / 1000.0,
            servo_stall_hold_window_s=args.servo_stall_hold_window_s,
            servo_stall_pitch_only_position=args.servo_stall_pitch_only_position,
        )
        for environment in environments
        for mode in args.braking_modes
        for direction in args.directions
    ]


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        grouped.setdefault((row["environment"]["key"], row["braking_mode"]), []).append(row)
    summary: dict[str, Any] = {}
    for (environment, mode), group in sorted(grouped.items()):
        metrics = [row["metrics"] for row in group]
        post_stop_values = [
            row["path_after_stop_while_attached_mm"]
            for row in metrics
            if row.get("path_after_stop_while_attached_mm") is not None
        ]
        summary[f"{environment}/{mode}"] = {
            "trial_count": len(group),
            "head_retained_count": int(np.count_nonzero([row.get("head_retained") for row in metrics])),
            "legacy_stop_command_success_count": int(np.count_nonzero([row["legacy_stop_command_success"] for row in group])),
            "arrival_commanded_count": int(np.count_nonzero([row["arrival_commanded"] for row in group])),
            "mean_ground_truth_final_target_error_mm": float(
                np.mean([row["ground_truth_final_target_error_mm"] for row in metrics])
            ),
            "mean_encoder_final_target_error_mm": float(np.mean([row["encoder_final_target_error_mm"] for row in metrics])),
            "post_stop_measurement_count": len(post_stop_values),
            "mean_post_stop_path_mm": None if not post_stop_values else float(np.mean(post_stop_values)),
        }
    return summary


def markdown_report(rows: list[dict[str, Any]]) -> str:
    lines = [
        "# Closed-loop braking comparison on the fixed 50 mm drive",
        "",
        "Ground truth is the MuJoCo shell pose. Production-facing rows use encoder odometry or its empirical fusion with firmware pitch; rows ending in shell_truth are diagnostics that use simulator-only pose and velocity to separate sensing from control.",
        "",
        "| contact condition | braking | direction | head retained | stop command [s] | final target error, truth [mm] | final target error, encoder [mm] | controller x [mm] | max reference gap [mm] | truth error at head loss [mm] | post-stop path [mm] | end drift [mm/s] | mean speed [mm/s] |",
        "|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        metrics = row["metrics"]
        end_speed = metrics.get("final_net_speed_mm_s")
        lines.append(
            "| {environment} | {mode} | {direction} | {head} | {stop} | {truth:.1f} | {encoder:.1f} | {controller_x} | {gap} | {loss_error} | {path} | {speed} | {mean_speed} |".format(
                environment=row["environment"]["key"],
                mode=row["braking_mode"],
                direction=row["direction"],
                head="yes" if metrics.get("head_retained") else "no",
                stop="none"
                if row.get("stop_time_used_for_metrics_s") is None
                else f"{row['stop_time_used_for_metrics_s']:.2f}",
                truth=float("nan")
                if metrics.get("ground_truth_final_target_error_mm") is None
                else metrics["ground_truth_final_target_error_mm"],
                encoder=float("nan")
                if metrics.get("encoder_final_target_error_mm") is None
                else metrics["encoder_final_target_error_mm"],
                controller_x="n/a"
                if metrics.get("controller_final_directed_displacement_mm") is None
                else f"{metrics['controller_final_directed_displacement_mm']:.1f}",
                gap="n/a"
                if metrics.get("max_abs_reference_gap_mm") is None
                else f"{metrics['max_abs_reference_gap_mm']:.1f}",
                loss_error="n/a"
                if metrics.get("ground_truth_target_error_at_head_loss_mm") is None
                else f"{metrics['ground_truth_target_error_at_head_loss_mm']:.1f}",
                path="n/a"
                if metrics.get("path_after_stop_while_attached_mm") is None
                else f"{metrics['path_after_stop_while_attached_mm']:.1f}",
                speed="n/a" if end_speed is None else f"{end_speed:.2f}",
                mean_speed="n/a"
                if metrics.get("final_mean_speed_m_s") is None
                else f"{1000.0 * metrics['final_mean_speed_m_s']:.2f}",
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
    parser.add_argument(
        "--braking-modes",
        nargs="+",
        choices=[
            "fixed_time",
            "distance_speed",
            "distance_speed_shell_truth",
            "distance_speed_fusion",
            "trigger_hold",
            "trigger_hold_shell_truth",
            "trigger_hold_fusion",
            "reference_aware_shell_truth",
            "reference_aware_fusion",
            "servo",
            "servo_shell_truth",
            "servo_fusion",
        ],
        default=["fixed_time", "distance_speed"],
    )
    parser.add_argument("--seed-offset", type=int, default=200)
    parser.add_argument("--directions", nargs="+", choices=["forward", "reverse"], default=["forward", "reverse"])
    parser.add_argument("--startup-time-s", type=float, default=10.0)
    parser.add_argument("--operation-duration-s", type=float, default=8.5)
    parser.add_argument("--zero-hold-after-s", type=float, default=0.0)
    parser.add_argument("--active-hold-after-s", type=float, default=0.0)
    parser.add_argument("--servo-stall-hold-progress-tolerance-mm", type=float, default=0.0)
    parser.add_argument("--servo-stall-hold-window-s", type=float, default=2.0)
    parser.add_argument("--servo-stall-pitch-only-position", action="store_true")
    parser.add_argument("--drive-before-stop-s", type=float, default=3.5)
    parser.add_argument("--target-displacement-mm", type=float, default=30.0)
    parser.add_argument("--save-artifacts", action="store_true")
    parser.add_argument("--reference-gap-target-mm", type=float, default=0.5)
    parser.add_argument("--reference-gap-time-constant-s", type=float, default=0.2)
    parser.add_argument("--fusion-encoder-coefficient", type=float, default=0.8005)
    parser.add_argument("--fusion-pitch-coefficient", type=float, default=0.831)
    parser.add_argument("--servo-position-gain-per-s", type=float, default=0.8)
    parser.add_argument("--servo-velocity-damping", type=float, default=0.5)
    parser.add_argument("--servo-terminal-damping-fade-mm", type=float, default=0.0)
    parser.add_argument("--servo-terminal-position-gain-scale", type=float, default=1.0)
    parser.add_argument("--servo-terminal-gain-fade-mm", type=float, default=0.0)
    parser.add_argument("--zero-speed-tolerance-mm-s", type=float, default=2.0)
    parser.add_argument("--arrival-tolerance-mm", type=float, default=0.5)
    parser.add_argument("--servo-zero-hold-s", type=float, default=0.0)
    parser.add_argument("--servo-zero-speed-confirmation-window-s", type=float, default=0.0)
    parser.add_argument("--operation-torque-scale", type=float, default=1.0)
    parser.add_argument("--centering-x-gain-scale", type=float, default=1.0)
    parser.add_argument("--tilt-damping-x-gain-scale", type=float, default=1.0)
    parser.add_argument("--outer-cruise-speed-scale", type=float, default=1.0)
    parser.add_argument("--lateral-roll-to-yaw-gain-dps-per-rad", type=float, default=0.0)
    parser.add_argument("--lateral-yaw-rate-damping", type=float, default=0.0)
    parser.add_argument("--lateral-max-yaw-rate-dps", type=float, default=15.0)
    parser.add_argument("--lateral-terminal-fade-mm", type=float, default=0.0)
    parser.add_argument("--servo-terminal-gyro-velocity-coefficient-mm-per-rad", type=float, default=0.0)
    parser.add_argument("--servo-terminal-gyro-rate-time-constant-s", type=float, default=0.01)
    args = parser.parse_args()
    if args.zero_hold_after_s > 0.0 and args.active_hold_after_s > 0.0:
        parser.error("--zero-hold-after-s and --active-hold-after-s are mutually exclusive")
    if args.zero_hold_after_s > 0.0 and "fixed_time" in args.braking_modes:
        parser.error("--zero-hold-after-s cannot be applied to fixed_time trials")
    if args.active_hold_after_s > 0.0 and any(not mode.startswith("servo") for mode in args.braking_modes):
        parser.error("--active-hold-after-s requires servo braking modes")
    simulation_end_s = args.startup_time_s + args.operation_duration_s
    for option, hold_time_s in (("--zero-hold-after-s", args.zero_hold_after_s), ("--active-hold-after-s", args.active_hold_after_s)):
        if hold_time_s > 0.0 and not args.startup_time_s <= hold_time_s < simulation_end_s:
            parser.error(f"{option} must be inside the simulated operation interval")

    if args.surface == "smooth" and not args.gpu:
        raise ValueError("smooth inner-surface trials require --gpu")
    design = candidate19_control_only_design(args.candidates_json)
    specs = trial_specs(args, design)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    build_firmware_bridge()
    if args.jobs <= 1:
        rows = [run_closed_loop_trial(spec) for spec in specs]
    else:
        with mp.Pool(processes=args.jobs) as pool:
            rows = pool.map(run_closed_loop_trial, specs, chunksize=1)
    payload = {
        "purpose": "Determine whether the fixed 50 mm drive can stop at a 30 mm target without losing the head when braking uses remaining distance and speed instead of fixed time",
        "baseline": "original candidate-19 control-only settings on the fixed 50 mm mechanism, fixed-time zero command",
        "braking_law": {
            "production_input_position": "body-controller encoder odometry, or its empirical fusion with complementary-filter pitch; never simulator ground truth in production rows",
            "production_input_velocity": "encoder odometry velocity or a filtered finite difference of the fused position; never simulator ground truth in production rows",
            "diagnostic_input": "shell_truth rows use simulator shell pose and velocity only to separate sensor error from control error",
            "continuous_profile_speed_m_s": "min(operation speed limit, sqrt(2 * operation acceleration limit * remaining distance))",
            "continuous_overspeed_correction": "subtract positive speed error from the profile speed and clamp to the operation speed limit; the command may reverse sign to brake instead of using a zero command",
            "servo_speed_m_s": "position gain times remaining distance minus velocity damping times directed speed, clamped to the operation speed limit",
            "normalized_command_mapping": "control speed divided by the body controller full-scale normalized speed of 0.2 m/s; the fixed-time baseline keeps the original saturated 0.5 command",
            "arrival_behavior": "nonzero control modes zero inside a 0.5 mm position tolerance only when the speed estimate is within the configured tolerance, then resume correction if the estimate drifts back outside it",
            "servo_position_gain_per_s": args.servo_position_gain_per_s,
            "servo_velocity_damping": args.servo_velocity_damping,
            "servo_terminal_damping_fade_mm": args.servo_terminal_damping_fade_mm,
            "servo_terminal_position_gain_scale": args.servo_terminal_position_gain_scale,
            "servo_terminal_gain_fade_mm": args.servo_terminal_gain_fade_mm,
            "tilt_damping_x_gain_scale": args.tilt_damping_x_gain_scale,
            "outer_cruise_speed_scale": args.outer_cruise_speed_scale,
            "lateral_roll_to_yaw_gain_dps_per_rad": args.lateral_roll_to_yaw_gain_dps_per_rad,
            "lateral_yaw_rate_damping": args.lateral_yaw_rate_damping,
            "lateral_max_yaw_rate_dps": args.lateral_max_yaw_rate_dps,
            "lateral_terminal_fade_mm": args.lateral_terminal_fade_mm,
            "servo_terminal_gyro_velocity_coefficient_m_per_rad": args.servo_terminal_gyro_velocity_coefficient_mm_per_rad / 1000.0,
            "servo_terminal_gyro_rate_time_constant_s": args.servo_terminal_gyro_rate_time_constant_s,
            "zero_speed_tolerance_mm_s": args.zero_speed_tolerance_mm_s,
            "arrival_tolerance_mm": args.arrival_tolerance_mm,
            "servo_zero_hold_s": args.servo_zero_hold_s,
            "servo_zero_speed_confirmation_window_s": args.servo_zero_speed_confirmation_window_s,
            "fusion_encoder_position_coefficient": args.fusion_encoder_coefficient,
            "fusion_pitch_position_coefficient": args.fusion_pitch_coefficient,
            "centering_x_gain_scale": args.centering_x_gain_scale,
            "operation_torque_scale": args.operation_torque_scale,
        },
        "contact_conditions": "holdout contact cases were not used to fit the fusion coefficients; the reported coefficients come from separate train contact trajectories when the calibrated defaults are used",
        "protocol": {
            "surface": args.surface,
            "gpu": args.gpu,
            "seed_offset": args.seed_offset,
            "startup_time_s": args.startup_time_s,
            "operation_duration_s": args.operation_duration_s,
            "zero_hold_after_s": args.zero_hold_after_s,
            "active_hold_after_s": args.active_hold_after_s,
            "servo_stall_hold_progress_tolerance_mm": args.servo_stall_hold_progress_tolerance_mm,
            "servo_stall_hold_window_s": args.servo_stall_hold_window_s,
            "servo_stall_pitch_only_position": args.servo_stall_pitch_only_position,
            "drive_before_stop_s": args.drive_before_stop_s,
            "target_displacement_mm": args.target_displacement_mm,
            "candidate_json": str(args.candidates_json.relative_to(ROOT)) if args.candidates_json.is_relative_to(ROOT) else str(args.candidates_json),
        },
        "candidate19_control_only_design": design,
        "summary": summarize(rows),
        "trials": rows,
        "wall_time_s": time.perf_counter() - started,
    }
    (args.output_dir / "closed_loop_braking_comparison.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    )
    (args.output_dir / "closed_loop_braking_comparison.md").write_text(markdown_report(rows))
    print(json.dumps({"output_dir": str(args.output_dir), "trial_count": len(rows), "wall_time_s": payload["wall_time_s"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
