#!/usr/bin/env python3
"""Isolate normal magnetic-force effects on fixed-50 mm rolling."""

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

from scripts.compare_closed_loop_braking import candidate19_control_only_design  # noqa: E402
from scripts.optimize_two_wheel_configuration import (  # noqa: E402
    DESIGN_NAMES,
    HOLDOUT_ENVIRONMENTS,
    EnvironmentSpec,
    TrialSpec,
    parameters_for,
    score_case,
)
from scripts.validate_diff_drive_head_retention import operational_metrics  # noqa: E402
from simulation.drive3d.config import MAGNET_SPECS, magnet_gap_force_scale  # noqa: E402
from simulation.drive3d.firmware import build_firmware_bridge  # noqa: E402
from simulation.drive3d.runtime import Drive3DSimulator  # noqa: E402


@dataclass(frozen=True)
class NormalForceTrial:
    normal_scale: float
    environment: EnvironmentSpec
    direction: str
    seed: int
    surface: str
    use_gpu: bool
    startup_time_s: float
    operation_duration_s: float
    drive_before_stop_s: float
    target_displacement_mm: float
    design: tuple[float, ...]


def first_index_at_or_after(time_s: np.ndarray, target_s: float) -> int:
    return min(int(np.searchsorted(time_s, target_s)), len(time_s) - 1)


def run_normal_force_trial(spec: NormalForceTrial) -> dict[str, Any]:
    design = np.asarray(spec.design, dtype=float)
    optimizer_spec = TrialSpec(
        design_id=0,
        round_index=0,
        design=spec.design,
        environment=spec.environment,
        direction=spec.direction,
        seed=spec.seed,
        surface=spec.surface,
        use_gpu=spec.use_gpu,
        startup_time_s=spec.startup_time_s,
        operation_duration_s=spec.operation_duration_s,
        drive_before_stop_s=spec.drive_before_stop_s,
        target_displacement_mm=spec.target_displacement_mm,
        use_final_position_objective=True,
    )
    params = parameters_for(design, spec.environment, optimizer_spec).with_overrides(
        magnet_normal_force_scale=spec.normal_scale
    )
    direction_sign = 1.0 if spec.direction == "forward_stop" else -1.0
    velocity = (0.5 * direction_sign, 0.0)
    stop_time_s = spec.startup_time_s + spec.drive_before_stop_s
    started = time.perf_counter()
    try:
        simulator = Drive3DSimulator(params, use_gpu=spec.use_gpu, seed=spec.seed)
        log, metrics = simulator.run(
            spec.startup_time_s + spec.operation_duration_s,
            velocity_command_xy=velocity,
            command_change_time_s=stop_time_s,
            command_after_xy=(0.0, 0.0),
        )
        arrays = log.arrays()
        combined: dict[str, Any] = dict(metrics)
        combined.update(operational_metrics(arrays, spec.startup_time_s, stop_time_s))
        start = first_index_at_or_after(arrays["time_s"], spec.startup_time_s)
        final_relative_xy_m = arrays["shell_xyz_m"][-1, :2] - arrays["shell_xyz_m"][start, :2]
        target_xy_m = np.array([direction_sign * spec.target_displacement_mm / 1000.0, 0.0])
        combined["final_directed_displacement_mm"] = float(direction_sign * final_relative_xy_m[0] * 1000.0)
        combined["directed_displacement_at_stop_command_mm"] = float(
            direction_sign * combined["displacement_at_stop_command_mm"]
        )
        combined["final_position_error_from_target_mm"] = float(np.linalg.norm(final_relative_xy_m - target_xy_m) * 1000.0)
        combined["simulation_end_time_s"] = spec.startup_time_s + spec.operation_duration_s
        scored = score_case(combined, spec.direction, spec.target_displacement_mm, use_final_position_objective=True)
        error = None
    except Exception as exc:
        combined = {"finite": False}
        scored = {"score": 1000.0, "success": False}
        error = f"{type(exc).__name__}: {exc}"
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
        "operation_max_speed_m_s",
        "displacement_at_stop_command_mm",
        "directed_displacement_at_stop_command_mm",
        "path_after_stop_while_attached_mm",
        "net_displacement_after_stop_while_attached_mm",
        "speed_at_stop_command_m_s",
        "final_speed_while_attached_m_s",
        "final_mean_speed_m_s",
        "final_directed_displacement_mm",
        "final_position_error_from_target_mm",
    ]
    return {
        "normal_scale": spec.normal_scale,
        "environment": asdict(spec.environment),
        "direction": spec.direction,
        "seed": spec.seed,
        "surface": spec.surface,
        "metrics": {key: combined.get(key) for key in compact_keys},
        "score": scored["score"],
        "legacy_stop_command_success": scored.get("success", False),
        "wall_time_s": time.perf_counter() - started,
        "error": error,
    }


def rolling_evaluable(row: dict[str, Any]) -> bool:
    metrics = row["metrics"]
    return bool(
        metrics.get("finite")
        and metrics.get("head_retained")
        and metrics.get("stop_performance_evaluable")
    )


def metric_mean(rows: list[dict[str, Any]], key: str) -> float | None:
    values = [row["metrics"].get(key) for row in rows]
    values = [float(value) for value in values if value is not None]
    return None if not values else float(np.mean(values))


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    summary: dict[str, Any] = {}
    keys = sorted({(row["environment"]["key"], row["surface"]) for row in rows})
    metric_keys = [
        "operation_dx_mm",
        "operation_max_speed_m_s",
        "operation_max_tilt_deg",
        "operation_max_head_lateral_mm",
        "displacement_at_stop_command_mm",
        "directed_displacement_at_stop_command_mm",
        "path_after_stop_while_attached_mm",
        "final_speed_while_attached_m_s",
        "final_position_error_from_target_mm",
    ]
    for environment, surface in keys:
        group = [row for row in rows if row["environment"]["key"] == environment and row["surface"] == surface]
        by_scale = {
            scale: [row for row in group if row["normal_scale"] == scale]
            for scale in sorted({row["normal_scale"] for row in group})
        }
        label = f"{environment}/{surface}"
        evaluable_by_scale = {
            scale: [row for row in scale_rows if rolling_evaluable(row)]
            for scale, scale_rows in by_scale.items()
        }
        summary[label] = {
            "trial_count_by_scale": {str(scale): len(scale_rows) for scale, scale_rows in by_scale.items()},
            "evaluable_trial_count_by_scale": {
                str(scale): len(scale_rows) for scale, scale_rows in evaluable_by_scale.items()
            },
            "head_retained_count_by_scale": {
                str(scale): int(np.count_nonzero([row["metrics"].get("head_retained") for row in scale_rows]))
                for scale, scale_rows in by_scale.items()
            },
            "mean_metrics_by_scale": {
                str(scale): {key: metric_mean(scale_rows, key) for key in metric_keys}
                for scale, scale_rows in evaluable_by_scale.items()
            },
        }
        scales = sorted(by_scale)
        if len(scales) == 2:
            nominal, increased = scales
            summary[label]["increased_minus_nominal"] = {
                key: None
                if metric_mean(evaluable_by_scale[increased], key) is None or metric_mean(evaluable_by_scale[nominal], key) is None
                else metric_mean(evaluable_by_scale[increased], key) - metric_mean(evaluable_by_scale[nominal], key)
                for key in metric_keys
            }
    return summary


def markdown_report(rows: list[dict[str, Any]], scale: float) -> str:
    lines = [
        "# Normal magnetic force isolation on rolling",
        "",
        "The lateral restoring-force calibration is unchanged. Only the normal component of magnetic attraction is scaled.",
        "",
        "| environment | surface | scale | direction | seed | retained | rolling-evaluable | stop displacement [mm] | post-stop path [mm] | final planar error [mm] | max speed [m/s] | max tilt [deg] |",
        "|---|---|---:|---|---:|---|---|---:|---:|---:|---:|---:|",
    ]
    for row in rows:
        metrics = row["metrics"]
        def fmt(key: str, metrics: dict[str, Any] = metrics) -> str:
            value = metrics.get(key)
            return "n/a" if value is None else f"{float(value):.1f}"
        lines.append(
            "| {env} | {surface} | {scale:.3f} | {direction} | {seed} | {retained} | {evaluable} | {stop} | {path} | {error} | {speed} | {tilt} |".format(
                env=row["environment"]["key"],
                surface=row["surface"],
                scale=row["normal_scale"],
                direction=row["direction"],
                seed=row["seed"],
                retained="yes" if metrics.get("head_retained") else "no",
                evaluable="yes" if rolling_evaluable(row) else "no",
                stop=fmt("directed_displacement_at_stop_command_mm"),
                path=fmt("path_after_stop_while_attached_mm"),
                error=fmt("final_position_error_from_target_mm"),
                speed="n/a" if metrics.get("operation_max_speed_m_s") is None else f"{metrics['operation_max_speed_m_s']:.3f}",
                tilt=fmt("operation_max_tilt_deg"),
            )
        )
    lines.append("")
    lines.append(
        f"Increased normal scale: {scale:.6f}, from the ideal-magnet normal-force ratio at the 16.014 mm magnet-face spacing."
    )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--candidates-json", type=Path, default=ROOT / "docs/two-wheel-ml-screen-2026-12-19.json")
    parser.add_argument("--jobs", type=int, default=None)
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--surface", choices=["beads", "smooth"], default="beads")
    parser.add_argument("--environments", nargs="+", default=[row.key for row in HOLDOUT_ENVIRONMENTS])
    parser.add_argument("--seed-offsets", type=int, nargs="+", default=[100])
    parser.add_argument("--startup-time-s", type=float, default=10.0)
    parser.add_argument("--operation-duration-s", type=float, default=8.5)
    parser.add_argument("--drive-before-stop-s", type=float, default=3.5)
    parser.add_argument("--target-displacement-mm", type=float, default=30.0)
    parser.add_argument("--increased-normal-scale", type=float, default=1.308)
    args = parser.parse_args()

    if args.surface == "smooth" and not args.gpu:
        raise ValueError("smooth inner-surface trials require --gpu")
    jobs = args.jobs if args.jobs is not None else (1 if args.gpu else 4)
    spec = MAGNET_SPECS["b15x3"]
    gap_power_scale = magnet_gap_force_scale(spec, spec.total_gap_m - 0.002, 2.2062145660470014)
    increased_scale = args.increased_normal_scale
    environments = tuple(row for row in HOLDOUT_ENVIRONMENTS if row.key in args.environments)
    if len(environments) != len(args.environments):
        missing = sorted(set(args.environments) - {row.key for row in environments})
        raise ValueError(f"unknown environments: {missing}")
    design_values = candidate19_control_only_design(args.candidates_json)
    design = tuple(float(design_values[name]) for name in DESIGN_NAMES)
    specs = [
        NormalForceTrial(
            normal_scale=normal_scale,
            environment=environment,
            direction=direction,
            seed=seed_offset + (1 if direction == "forward_stop" else 2),
            surface=args.surface,
            use_gpu=args.gpu,
            startup_time_s=args.startup_time_s,
            operation_duration_s=args.operation_duration_s,
            drive_before_stop_s=args.drive_before_stop_s,
            target_displacement_mm=args.target_displacement_mm,
            design=design,
        )
        for seed_offset in args.seed_offsets
        for environment in environments
        for normal_scale in (1.0, increased_scale)
        for direction in ("forward_stop", "reverse_stop")
    ]
    args.output_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    build_firmware_bridge()
    if jobs <= 1:
        rows = [run_normal_force_trial(spec) for spec in specs]
    else:
        with mp.Pool(processes=jobs) as pool:
            rows = pool.map(run_normal_force_trial, specs, chunksize=1)
    rows.sort(key=lambda row: (row["surface"], row["environment"]["key"], row["seed"], row["direction"], row["normal_scale"]))
    payload = {
        "purpose": "Isolate the rolling effect of increased normal magnetic attraction while leaving lateral restoring force unchanged",
        "mechanism": "current fixed 50 mm contact spacing, 58 g head, phi15 magnet option b15x3",
        "normal_force_model": {
            "nominal_gap_m": spec.total_gap_m,
            "shortened_gap_m": spec.total_gap_m - 0.002,
            "nominal_force_n": spec.measured_nominal_force_n,
            "increased_force_n": spec.measured_nominal_force_n * increased_scale,
            "increased_scale": increased_scale,
            "increased_scale_source": "ideal-magnet normal-force ratio at 16.014 mm magnet-face spacing",
            "gap_power_scale_for_reference": gap_power_scale,
            "gap_power_placeholder": 2.2062145660470014,
        },
        "control": "candidate-19 control-only fixed-time stop protocol, same as the fixed-50 mm validation baseline",
        "protocol": {
            "surface": args.surface,
            "gpu": args.gpu,
            "jobs": jobs,
            "environments": args.environments,
            "seed_offsets": args.seed_offsets,
            "startup_time_s": args.startup_time_s,
            "operation_duration_s": args.operation_duration_s,
            "drive_before_stop_s": args.drive_before_stop_s,
            "target_displacement_mm": args.target_displacement_mm,
        },
        "summary": summarize(rows),
        "trials": rows,
        "wall_time_s": time.perf_counter() - started,
    }
    (args.output_dir / "magnetic_normal_force_comparison.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    (args.output_dir / "magnetic_normal_force_comparison.md").write_text(markdown_report(rows, increased_scale))
    print(json.dumps({"output_dir": str(args.output_dir), "trial_count": len(rows), "wall_time_s": payload["wall_time_s"]}))
    return 0 if all(row["metrics"].get("finite") for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
