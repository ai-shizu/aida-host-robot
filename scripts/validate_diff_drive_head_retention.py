#!/usr/bin/env python3
"""Validate differential-drive head retention, travel, and stopping in the 3D model."""

from __future__ import annotations

import argparse
import json
import sys
import time
from itertools import product
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from simulation.drive3d.analysis import save_run, serializable_metrics  # noqa: E402
from simulation.drive3d.config import DEFAULT_PARAMETERS  # noqa: E402
from simulation.drive3d.runtime import Drive3DSimulator  # noqa: E402


def first_index_at_or_after(time_s: np.ndarray, target_s: float) -> int:
    return min(int(np.searchsorted(time_s, target_s)), len(time_s) - 1)


def coefficient_label(value: float) -> str:
    return repr(value)


def operational_metrics(
    arrays: dict[str, np.ndarray], operation_start_s: float, command_change_time_s: float | None
) -> dict[str, float | bool]:
    time_s = arrays["time_s"]
    shell = arrays["shell_xyz_m"]
    speed = np.linalg.norm(arrays["shell_velocity_xy_m_s"], axis=1)
    tilt_deg = np.rad2deg(np.linalg.norm(arrays["roll_pitch_rad"], axis=1))
    detached = arrays["head_detached"]
    start = first_index_at_or_after(time_s, operation_start_s)
    op = slice(start, None)
    detach_indices = np.flatnonzero(detached)
    detach_time = float(time_s[detach_indices[0]]) if len(detach_indices) else None
    final_window = time_s >= time_s[-1] - 0.5
    startup_retained = bool(not np.any(detached[:start]))
    result: dict[str, float | bool] = {
        "head_retained": bool(not np.any(detached)),
        "startup_retained": startup_retained,
        "detached_before_operation_start": not startup_retained,
        "first_detach_time_s": detach_time,
        "operation_max_tilt_deg": float(np.max(tilt_deg[op])),
        "operation_final_tilt_deg": float(tilt_deg[-1]),
        "operation_max_head_lateral_mm": float(np.max(arrays["head_lateral_m"][op]) * 1000.0),
        "operation_dx_mm": float((shell[-1, 0] - shell[start, 0]) * 1000.0),
        "operation_dy_mm": float((shell[-1, 1] - shell[start, 1]) * 1000.0),
        "operation_max_speed_m_s": float(np.max(speed[op])),
        "final_mean_speed_m_s": float(np.mean(speed[final_window])),
    }
    if detach_time is not None and detach_time >= operation_start_s:
        detach = first_index_at_or_after(time_s, detach_time)
        result["time_after_operation_at_first_detach_s"] = detach_time - operation_start_s
        result["operation_dx_at_first_detach_mm"] = float((shell[detach, 0] - shell[start, 0]) * 1000.0)
        result["operation_dy_at_first_detach_mm"] = float((shell[detach, 1] - shell[start, 1]) * 1000.0)
    if command_change_time_s is not None:
        stop = first_index_at_or_after(time_s, command_change_time_s)
        segment_lengths = np.linalg.norm(np.diff(shell[stop:, :2], axis=0), axis=1)
        detached_before_stop = detach_time is not None and detach_time < command_change_time_s
        post_stop_observation_s = float(time_s[-1] - command_change_time_s)
        attached_end = len(time_s) - 1
        if detach_time is not None and detach_time >= command_change_time_s:
            attached_end = first_index_at_or_after(time_s, detach_time)
        attached_segment_lengths = np.linalg.norm(np.diff(shell[stop : attached_end + 1, :2], axis=0), axis=1)
        attached_post_stop_observation_s = (
            0.0 if detached_before_stop else float(time_s[attached_end] - command_change_time_s)
        )
        result["detached_before_stop_command"] = bool(detached_before_stop)
        result["post_stop_observation_s"] = post_stop_observation_s
        result["attached_post_stop_observation_s"] = attached_post_stop_observation_s
        result["stop_performance_evaluable"] = bool(
            not detached_before_stop and attached_post_stop_observation_s >= 0.5 - 1e-9
        )
        result["stop_command_time_s"] = float(command_change_time_s)
        result["displacement_at_stop_command_mm"] = float((shell[stop, 0] - shell[start, 0]) * 1000.0)
        result["path_after_stop_command_mm"] = float(np.sum(segment_lengths) * 1000.0)
        result["net_displacement_after_stop_command_mm"] = float(
            np.linalg.norm(shell[-1, :2] - shell[stop, :2]) * 1000.0
        )
        if not detached_before_stop:
            # ``attached_end`` is the first sample observed detached.  Speed
            # metrics use only samples strictly before that boundary; path
            # keeps the boundary segment as the conservative upper bound.
            speed_end = attached_end if detach_time is not None and detach_time >= command_change_time_s else attached_end + 1
            attached_speed = speed[stop:speed_end]
            result["path_after_stop_while_attached_mm"] = float(np.sum(attached_segment_lengths) * 1000.0)
            result["net_displacement_after_stop_while_attached_mm"] = float(
                np.linalg.norm(shell[attached_end, :2] - shell[stop, :2]) * 1000.0
            )
            if len(attached_speed):
                result["max_speed_after_stop_while_attached_m_s"] = float(np.max(attached_speed))
                result["mean_speed_after_stop_while_attached_m_s"] = float(np.mean(attached_speed))
                result["final_speed_while_attached_m_s"] = float(attached_speed[-1])
        if detach_time is not None:
            detached_start = first_index_at_or_after(time_s, max(detach_time, command_change_time_s))
            post_detach_segment_lengths = np.linalg.norm(np.diff(shell[detached_start:, :2], axis=0), axis=1)
            result["post_detach_path_after_stop_command_mm"] = float(np.sum(post_detach_segment_lengths) * 1000.0)
        result["speed_at_stop_command_m_s"] = float(speed[stop])
    return result


def markdown_table(rows: list[dict[str, object]]) -> str:
    lines = [
        "| wheel friction | rolling coefficient | tire half width [mm] | compression [mm] | contact tc [s] | magnet scale | case | retained | first detach [s] | op dx [mm] | op dy [mm] | dx at stop [mm] | post-stop path [mm] | stop evaluable | final speed [m/s] | max tilt [deg] |",
        "|---:|---:|---:|---:|---:|---:|---|---|---:|---:|---:|---:|---:|---|---|---:|",
    ]
    for row in rows:
        metrics = row["metrics"]
        lines.append(
            "| {wheel:.4f} | {rolling:.4f} | {width:.2f} | {compression:.2f} | {tc:.3f} | {magnet:.2f} | {case} | {retained} | {detach} | {dx:.1f} | {dy:.1f} | {dx_stop} | {stop} | {stop_evaluable} | {speed:.3f} | {tilt:.1f} |".format(
                wheel=row["wheel_friction"],
                rolling=row["rolling_friction"],
                width=1000.0 * row["tire_contact_half_width_m"],
                compression=1000.0 * row["tire_compression_m"],
                tc=row["contact_time_constant_s"],
                magnet=row["magnet_force_scale"],
                case=row["case"],
                retained="yes" if metrics["head_retained"] else "no",
                detach="none" if metrics["first_detach_time_s"] is None else f"{metrics['first_detach_time_s']:.2f}",
                dx=metrics["operation_dx_mm"],
                dy=metrics["operation_dy_mm"],
                dx_stop="n/a"
                if "displacement_at_stop_command_mm" not in metrics
                else f"{metrics['displacement_at_stop_command_mm']:.1f}",
                stop="n/a"
                if "path_after_stop_command_mm" not in metrics
                else f"{metrics['path_after_stop_command_mm']:.1f}",
                stop_evaluable="n/a"
                if "stop_performance_evaluable" not in metrics
                else (
                    "yes"
                    if metrics["stop_performance_evaluable"]
                    else ("no (detached first)" if metrics["detached_before_stop_command"] else "no (short observation)")
                ),
                speed=metrics["final_mean_speed_m_s"],
                tilt=metrics["operation_max_tilt_deg"],
            )
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--gpu", action="store_true")
    parser.add_argument("--rolling-frictions", type=float, nargs="+", default=[0.0001, 0.001, 0.01])
    parser.add_argument("--bead-count", type=int, default=3072)
    parser.add_argument("--inner-surface-model", choices=["beads", "smooth"], default="beads")
    parser.add_argument("--physics-dt-s", type=float, default=None)
    parser.add_argument("--startup-time-s", type=float, default=None)
    parser.add_argument("--torque-ramp-s", type=float, default=None)
    parser.add_argument("--encoder-traction-fraction", type=float, default=None)
    parser.add_argument("--startup-torque-nm", type=float, default=None)
    parser.add_argument("--operation-torque-nm", type=float, default=None)
    parser.add_argument("--startup-tilt-gain-scale", type=float, default=None)
    parser.add_argument("--startup-tilt-rate-gain-scale", type=float, default=None)
    parser.add_argument("--centering-x-gain", type=float, default=None)
    parser.add_argument("--centering-y-gain", type=float, default=None)
    parser.add_argument("--tilt-damping-x-gain", type=float, default=None)
    parser.add_argument("--tilt-damping-y-gain", type=float, default=None)
    parser.add_argument("--wheel-frictions", type=float, nargs="+", default=[1.0])
    parser.add_argument("--tire-contact-half-widths", type=float, nargs="+", default=[0.0035])
    parser.add_argument("--contact-time-constants", type=float, nargs="+", default=[0.02])
    parser.add_argument("--tire-compressions", type=float, nargs="+", default=[0.0])
    parser.add_argument("--magnet-force-scales", type=float, nargs="+", default=[1.0])
    parser.add_argument("--operation-duration-s", type=float, default=8.0)
    parser.add_argument("--drive-before-stop-s", type=float, default=4.0)
    parser.add_argument("--seed-offset", type=int, default=0)
    parser.add_argument(
        "--cases", nargs="+", choices=["hold", "forward", "reverse", "forward_stop", "reverse_stop"], default=None
    )
    args = parser.parse_args()

    overrides = {
        "drive_layout": "differential2",
        "traction_effectiveness": 0.0,
        "inner_bead_count": args.bead_count,
        "inner_surface_model": args.inner_surface_model,
    }
    if args.physics_dt_s is not None:
        overrides["physics_dt_s"] = args.physics_dt_s
    if args.startup_time_s is not None:
        overrides["controller_head_retention_startup_time_s"] = args.startup_time_s
    if args.torque_ramp_s is not None:
        overrides["controller_head_retention_torque_ramp_s"] = args.torque_ramp_s
    if args.encoder_traction_fraction is not None:
        overrides["encoder_traction_fraction"] = args.encoder_traction_fraction
    if args.startup_torque_nm is not None:
        overrides["controller_head_retention_torque_limit_nm"] = args.startup_torque_nm
    if args.operation_torque_nm is not None:
        overrides["controller_head_retention_operation_torque_limit_nm"] = args.operation_torque_nm
    if args.startup_tilt_gain_scale is not None:
        overrides["controller_head_retention_tilt_gain_scale"] = args.startup_tilt_gain_scale
    if args.startup_tilt_rate_gain_scale is not None:
        overrides["controller_head_retention_tilt_rate_gain_scale"] = args.startup_tilt_rate_gain_scale
    if args.centering_x_gain is not None:
        overrides["controller_head_retention_centering_x_gain_m_s_per_rad"] = args.centering_x_gain
    if args.centering_y_gain is not None:
        overrides["controller_head_retention_centering_y_gain_m_s_per_rad"] = args.centering_y_gain
    if args.tilt_damping_x_gain is not None:
        overrides["controller_head_retention_tilt_damping_x_gain_m_per_rad"] = args.tilt_damping_x_gain
    if args.tilt_damping_y_gain is not None:
        overrides["controller_head_retention_tilt_damping_y_gain_m_per_rad"] = args.tilt_damping_y_gain
    base = DEFAULT_PARAMETERS.with_overrides(**overrides)
    startup_s = base.controller_head_retention_startup_time_s
    duration_s = startup_s + args.operation_duration_s
    stop_time_s = startup_s + args.drive_before_stop_s
    if args.seed_offset < 0:
        raise ValueError("seed_offset must be non-negative")
    cases = [
        ("hold", (0.0, 0.0), None, (0.0, 0.0), args.seed_offset),
        ("forward", (0.5, 0.0), None, (0.0, 0.0), args.seed_offset + 1),
        ("reverse", (-0.5, 0.0), None, (0.0, 0.0), args.seed_offset + 2),
        # Stop cases reuse the continuous-drive seed so their pre-stop sensor
        # noise realization and feedback trajectory are directly comparable.
        ("forward_stop", (0.5, 0.0), stop_time_s, (0.0, 0.0), args.seed_offset + 1),
        ("reverse_stop", (-0.5, 0.0), stop_time_s, (0.0, 0.0), args.seed_offset + 2),
    ]
    if args.cases is not None:
        cases = [case for case in cases if case[0] in args.cases]
    rows: list[dict[str, object]] = []
    args.output_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    parameter_rows = product(
        args.wheel_frictions,
        args.rolling_frictions,
        args.tire_contact_half_widths,
        args.contact_time_constants,
        args.tire_compressions,
        args.magnet_force_scales,
    )
    for (
        wheel_friction,
        rolling,
        tire_half_width,
        contact_time_constant,
        tire_compression,
        magnet_force_scale,
    ) in parameter_rows:
        params = base.with_overrides(
            shell_floor_rolling_friction=rolling,
            differential_wheel_friction=wheel_friction,
            differential_tire_contact_half_width_m=tire_half_width,
            differential_tire_radial_compression_m=tire_compression,
            internal_contact_time_constant_s=contact_time_constant,
            magnet_force_scale=magnet_force_scale,
        )
        for case_name, velocity, change_time, after, seed in cases:
            case_started = time.perf_counter()
            simulator = Drive3DSimulator(params, use_gpu=args.gpu, seed=seed)
            log, metrics = simulator.run(
                duration_s,
                velocity_command_xy=velocity,
                command_change_time_s=change_time,
                command_after_xy=after,
            )
            arrays = log.arrays()
            combined = dict(metrics)
            combined.update(operational_metrics(arrays, startup_s, change_time))
            name = (
                f"wheel_{coefficient_label(wheel_friction)}_roll_{coefficient_label(rolling)}"
                f"_width_{coefficient_label(tire_half_width)}_tc_{coefficient_label(contact_time_constant)}"
                f"_compression_{coefficient_label(tire_compression)}"
                f"_magnet_{coefficient_label(magnet_force_scale)}"
                f"_surface_{args.inner_surface_model}_dt_{coefficient_label(params.physics_dt_s)}"
                f"_seed_{seed}_{case_name}"
            )
            paths = save_run(args.output_dir, log, combined, params, xml=simulator.xml, name=name)
            row = {
                "rolling_friction": rolling,
                "wheel_friction": wheel_friction,
                "tire_contact_half_width_m": tire_half_width,
                "contact_time_constant_s": contact_time_constant,
                "tire_compression_m": tire_compression,
                "magnet_force_scale": magnet_force_scale,
                "case": case_name,
                "seed": seed,
                "inner_surface_model": args.inner_surface_model,
                "physics_dt_s": params.physics_dt_s,
                "backend": metrics["backend"],
                "duration_s": duration_s,
                "operation_start_s": startup_s,
                "wall_time_s": time.perf_counter() - case_started,
                "metrics": serializable_metrics(combined),
                "paths": {key: str(value) for key, value in paths.items()},
            }
            rows.append(row)
            print(
                f"{name}: retained={combined['head_retained']} detach={combined['first_detach_time_s']} "
                f"dx={combined['operation_dx_mm']:.1f}mm final_speed={combined['final_mean_speed_m_s']:.3f}m/s"
            )

    summary = {
        "backend": rows[0]["backend"] if rows else None,
        "duration_s": duration_s,
        "operation_start_s": startup_s,
        "stop_time_s": stop_time_s,
        "wall_time_s": time.perf_counter() - started,
        "rows": rows,
    }
    summary_json = json.dumps(summary, indent=2, ensure_ascii=False) + "\n"
    summary_md = markdown_table(rows)
    (args.output_dir / "head_retention_validation.json").write_text(summary_json)
    (args.output_dir / "head_retention_validation.md").write_text(summary_md)
    seed_suffix = f"head_retention_validation_seed_offset_{args.seed_offset}"
    (args.output_dir / f"{seed_suffix}.json").write_text(summary_json)
    (args.output_dir / f"{seed_suffix}.md").write_text(summary_md)
    print(f"summary: {args.output_dir / f'{seed_suffix}.md'}")
    return 0 if all(bool(row["metrics"]["finite"]) for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
