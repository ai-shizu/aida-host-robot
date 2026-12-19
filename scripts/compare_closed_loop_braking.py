#!/usr/bin/env python3
"""Compare fixed-time and distance-speed braking for the fixed 50 mm two-wheel drive."""

from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import os
import sys
import time
from dataclasses import asdict, dataclass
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


def policy_for(
    spec: ClosedLoopTrialSpec,
    design_values: dict[str, float],
    direction_sign: float,
    normalized_command_full_scale_speed_m_s: float,
) -> DistanceSpeedBrakingController:
    return DistanceSpeedBrakingController(
        DistanceSpeedBrakingConfig(
            operation_start_time_s=spec.startup_time_s,
            target_displacement_m=spec.target_displacement_mm / 1000.0,
            direction=direction_sign,
            cruise_speed_m_s=design_values["operation_speed_m_s"],
            braking_acceleration_m_s2=design_values["operation_acceleration_m_s2"],
            signal_source="shell_ground_truth" if spec.braking_mode.endswith("shell_truth") else "encoder_odometry",
            normalized_command_full_scale_speed_m_s=normalized_command_full_scale_speed_m_s,
        )
    )


def run_closed_loop_trial(spec: ClosedLoopTrialSpec) -> dict[str, Any]:
    direction_sign = 1.0 if spec.direction == "forward" else -1.0
    design = np.asarray(spec.design, dtype=float)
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
    fixed_stop_time_s = spec.startup_time_s + spec.drive_before_stop_s
    velocity = (0.5 * direction_sign, 0.0)
    policy = (
        policy_for(spec, design_values, direction_sign, params.controller_max_speed_m_s)
        if spec.braking_mode != "fixed_time"
        else None
    )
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
    stop_time_s = fixed_stop_time_s if policy is None else metrics.get("arrival_stop_command_time_s")
    combined: dict[str, Any] = dict(metrics)
    combined.update(operational_metrics(arrays, spec.startup_time_s, stop_time_s))
    combined.update(target_errors(arrays, spec.startup_time_s, direction_sign, spec.target_displacement_mm))
    combined["final_position_error_from_target_mm"] = combined["ground_truth_final_target_error_mm"]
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
    environments = tuple(row for row in HOLDOUT_ENVIRONMENTS if row.key in args.environments)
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
        )
        for environment in environments
        for mode in args.braking_modes
        for direction in ("forward", "reverse")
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
        "Ground truth is the MuJoCo shell pose. The production-facing distance-speed mode uses only the body controller's encoder-odometry position and velocity, which are available on the real robot and are slip-sensitive. Rows named distance_speed_shell_truth are diagnostics that measure the same control law with simulator-only pose and velocity.",
        "",
        "| contact condition | braking | direction | head retained | stop command [s] | final target error, truth [mm] | final target error, encoder [mm] | truth error at head loss [mm] | post-stop path [mm] | end drift [mm/s] |",
        "|---|---|---:|---|---:|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        metrics = row["metrics"]
        end_speed = metrics.get("final_net_speed_mm_s")
        lines.append(
            "| {environment} | {mode} | {direction} | {head} | {stop} | {truth:.1f} | {encoder:.1f} | {loss_error} | {path} | {speed} |".format(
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
                loss_error="n/a"
                if metrics.get("ground_truth_target_error_at_head_loss_mm") is None
                else f"{metrics['ground_truth_target_error_at_head_loss_mm']:.1f}",
                path="n/a"
                if metrics.get("path_after_stop_while_attached_mm") is None
                else f"{metrics['path_after_stop_while_attached_mm']:.1f}",
                speed="n/a" if end_speed is None else f"{end_speed:.2f}",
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
        choices=["fixed_time", "distance_speed", "distance_speed_shell_truth"],
        default=["fixed_time", "distance_speed"],
    )
    parser.add_argument("--seed-offset", type=int, default=200)
    parser.add_argument("--startup-time-s", type=float, default=10.0)
    parser.add_argument("--operation-duration-s", type=float, default=8.5)
    parser.add_argument("--drive-before-stop-s", type=float, default=3.5)
    parser.add_argument("--target-displacement-mm", type=float, default=30.0)
    parser.add_argument("--save-artifacts", action="store_true")
    args = parser.parse_args()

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
            "production_input_position": "body-controller encoder-odometry estimated x position, not simulator ground truth",
            "production_input_velocity": "body-controller encoder-odometry estimated x velocity, not simulator ground truth",
            "diagnostic_input": "distance_speed_shell_truth uses simulator shell pose and velocity only to separate sensor error from control error",
            "profile_speed_m_s": "min(operation speed limit, sqrt(2 * operation acceleration limit * remaining distance))",
            "normalized_command_mapping": "profile speed divided by the body controller full-scale normalized speed of 0.2 m/s; the fixed-time baseline keeps the original saturated 0.5 command",
            "overspeed_correction": "subtract measured overspeed from the signed profile speed; commands may reverse sign when odometry overshoots the target",
            "arrival_behavior": "zero command inside a 0.5 mm tolerance, then continuous closed-loop correction if odometry drifts back outside it",
        },
        "contact_conditions": "holdout contact cases were not used to choose braking parameters; braking parameters come directly from candidate-19 operation acceleration and speed limits",
        "protocol": {
            "surface": args.surface,
            "gpu": args.gpu,
            "seed_offset": args.seed_offset,
            "startup_time_s": args.startup_time_s,
            "operation_duration_s": args.operation_duration_s,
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
