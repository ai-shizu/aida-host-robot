#!/usr/bin/env python3
"""Run the bounded bead-vs-smooth inner-shell comparison and consolidate evidence."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
VALIDATE = ROOT / "scripts" / "validate_diff_drive_head_retention.py"

CASES = ["hold", "forward", "reverse", "forward_stop", "reverse_stop"]


def validation_command(output_dir: Path, *, surface: str, cases: list[str], physics_dt_s: float | None = None) -> list[str]:
    command = [
        str(ROOT / ".venv" / "bin" / "python"),
        str(VALIDATE),
        "--output-dir",
        str(output_dir),
        "--gpu",
        "--inner-surface-model",
        surface,
        "--rolling-frictions",
        "0.001",
        "--wheel-frictions",
        "1.0",
        "--tire-contact-half-widths",
        "0.0035",
        "--contact-time-constants",
        "0.02",
        "--tire-compressions",
        "0",
        "--magnet-force-scales",
        "1.0",
        "--cases",
        *cases,
        "--operation-duration-s",
        "4",
        "--drive-before-stop-s",
        "2",
        "--encoder-traction-fraction",
        "0",
        "--tilt-damping-x-gain",
        "0",
    ]
    if physics_dt_s is not None:
        command.extend(["--physics-dt-s", str(physics_dt_s)])
    return command


def run_validation(output_dir: Path, *, surface: str, cases: list[str], physics_dt_s: float | None = None) -> dict:
    output_dir.mkdir(parents=True, exist_ok=True)
    command = validation_command(output_dir, surface=surface, cases=cases, physics_dt_s=physics_dt_s)
    started = time.perf_counter()
    env = os.environ.copy()
    env.setdefault("XLA_PYTHON_CLIENT_MEM_FRACTION", "0.20")
    result = subprocess.run(command, cwd=ROOT, env=env, text=True, capture_output=True, check=False)
    (output_dir / "stdout.txt").write_text(result.stdout)
    (output_dir / "stderr.txt").write_text(result.stderr)
    if result.returncode != 0:
        raise RuntimeError(f"validation failed for {output_dir}; see stdout.txt and stderr.txt")
    summary_path = output_dir / "head_retention_validation.json"
    summary = json.loads(summary_path.read_text())
    summary["comparison_wall_time_s"] = time.perf_counter() - started
    return summary


def compact_row(row: dict) -> dict[str, object]:
    metrics = dict(row["metrics"])
    detach_time = metrics.get("first_detach_time_s")
    if (
        detach_time is not None
        and "operation_dx_at_first_detach_mm" not in metrics
        and row.get("paths", {}).get("npz")
        and detach_time >= row["operation_start_s"]
    ):
        arrays = np.load(row["paths"]["npz"])
        time_s = arrays["time_s"]
        shell = arrays["shell_xyz_m"]
        start = min(int(np.searchsorted(time_s, row["operation_start_s"])), len(time_s) - 1)
        detach = min(int(np.searchsorted(time_s, detach_time)), len(time_s) - 1)
        metrics["time_after_operation_at_first_detach_s"] = detach_time - row["operation_start_s"]
        metrics["operation_dx_at_first_detach_mm"] = float((shell[detach, 0] - shell[start, 0]) * 1000.0)
        metrics["operation_dy_at_first_detach_mm"] = float((shell[detach, 1] - shell[start, 1]) * 1000.0)
    keys = [
        "finite",
        "head_retained",
        "startup_retained",
        "first_detach_time_s",
        "time_after_operation_at_first_detach_s",
        "operation_dx_at_first_detach_mm",
        "operation_dy_at_first_detach_mm",
        "operation_dx_mm",
        "operation_dy_mm",
        "operation_max_tilt_deg",
        "operation_max_head_lateral_mm",
        "final_mean_speed_m_s",
        "detached_before_stop_command",
        "stop_performance_evaluable",
        "stop_command_time_s",
        "post_stop_observation_s",
        "attached_post_stop_observation_s",
        "displacement_at_stop_command_mm",
        "path_after_stop_command_mm",
        "path_after_stop_while_attached_mm",
        "net_displacement_after_stop_command_mm",
        "net_displacement_after_stop_while_attached_mm",
        "post_detach_path_after_stop_command_mm",
        "speed_at_stop_command_m_s",
        "max_speed_after_stop_while_attached_m_s",
        "mean_speed_after_stop_while_attached_m_s",
        "final_speed_while_attached_m_s",
        "smooth_max_control_penetration_mm",
        "smooth_max_control_penetration_before_detach_mm",
        "smooth_min_control_clearance_mm",
        "smooth_initial_min_clearance_mm",
    ]
    return {
        "case": row["case"],
        "seed": row.get("seed"),
        "surface": row["inner_surface_model"],
        "physics_dt_s": row["physics_dt_s"],
        "backend": row["backend"],
        **{key: metrics.get(key) for key in keys if key in metrics},
    }


def _max_norm_diff(a: np.ndarray, b: np.ndarray) -> float:
    diff = a - b
    if diff.ndim == 1:
        magnitudes = np.abs(diff)
    else:
        magnitudes = np.linalg.norm(diff.reshape(len(diff), -1), axis=1)
    return float(np.max(magnitudes))


def _array_key_diff(a: np.ndarray, b: np.ndarray, end: int, key: str, scale: float = 1.0) -> float:
    return scale * _max_norm_diff(a[key][:end], b[key][:end])


def stop_pair_consistency(rows: list[dict], comparison: str) -> list[dict[str, object]]:
    by_case = {row["case"]: row for row in rows}
    checks: list[dict[str, object]] = []
    for continuous_case, stop_case in (("forward", "forward_stop"), ("reverse", "reverse_stop")):
        continuous = by_case.get(continuous_case)
        stopping = by_case.get(stop_case)
        if continuous is None or stopping is None:
            continue
        continuous_arrays = np.load(continuous["paths"]["npz"])
        stopping_arrays = np.load(stopping["paths"]["npz"])
        stop_time_s = float(stopping["metrics"]["stop_command_time_s"])
        sample_count = min(len(continuous_arrays["time_s"]), len(stopping_arrays["time_s"]))
        # At the exact stop-time sample the runtime has already applied the
        # zero command before logging controller output.  Pre-stop consistency
        # therefore uses only samples strictly before the command time.
        end = min(
            int(np.searchsorted(continuous_arrays["time_s"][:sample_count], stop_time_s)),
            sample_count,
        )

        checks.append(
            {
                "comparison": comparison,
                "pair": f"{continuous_case}/{stop_case}",
                "continuous_seed": continuous.get("seed"),
                "stop_seed": stopping.get("seed"),
                "stop_command_time_s": stop_time_s,
                "pre_stop_sample_count": end,
                "max_time_grid_diff_s": _array_key_diff(continuous_arrays, stopping_arrays, end, "time_s"),
                "max_reference_velocity_diff_m_s": _array_key_diff(
                    continuous_arrays, stopping_arrays, end, "reference_velocity_xy_m_s"
                ),
                "max_encoder_reading_diff_rad_s": _array_key_diff(
                    continuous_arrays, stopping_arrays, end, "wheel_speed_rad_s"
                ),
                "max_motor_duty_diff": _array_key_diff(continuous_arrays, stopping_arrays, end, "motor_duty"),
                "max_shell_position_diff_mm": _array_key_diff(
                    continuous_arrays, stopping_arrays, end, "shell_xyz_m", 1000.0
                ),
                "max_head_lateral_diff_mm": _array_key_diff(
                    continuous_arrays, stopping_arrays, end, "head_lateral_m", 1000.0
                ),
            }
        )
    return checks


def markdown(rows: list[dict[str, object]], pair_checks: list[dict[str, object]]) -> str:
    lines = [
        "| surface | dt [ms] | case | startup retained | first detach [s] | directed dx [mm] | x at stop [mm] | stop evaluable | attached post-stop path [mm] | detached post-stop path [mm] | smooth penetration [mm] |",
        "|---|---:|---|---|---:|---:|---:|---|---:|---:|---:|",
    ]
    for row in rows:
        detach = row.get("first_detach_time_s")
        directed_dx = row.get("operation_dx_at_first_detach_mm", row.get("operation_dx_mm"))
        penetration_value = row.get("smooth_max_control_penetration_before_detach_mm", row.get("smooth_max_control_penetration_mm"))
        lines.append(
            "| {surface} | {dt:.1f} | {case} | {startup} | {detach} | {dx} | {xstop} | {stop} | {path} | {detached_path} | {penetration} |".format(
                surface=row["surface"],
                dt=1000.0 * row["physics_dt_s"],
                case=row["case"],
                startup=row.get("startup_retained"),
                detach="none" if detach in (None, -1.0) else f"{detach:.3f}",
                dx="n/a" if directed_dx is None else f"{directed_dx:.1f}",
                xstop="n/a" if row.get("displacement_at_stop_command_mm") is None else f"{row['displacement_at_stop_command_mm']:.1f}",
                stop=row.get("stop_performance_evaluable", "n/a"),
                path="n/a" if row.get("path_after_stop_while_attached_mm") is None else f"{row['path_after_stop_while_attached_mm']:.1f}",
                detached_path="n/a"
                if row.get("post_detach_path_after_stop_command_mm") is None
                else f"{row['post_detach_path_after_stop_command_mm']:.1f}",
                penetration="n/a" if penetration_value is None else f"{penetration_value:.3f}",
            )
        )
    if pair_checks:
        lines.extend(
            [
                "",
                "## Matched pre-stop consistency",
                "",
                "| comparison | pair | seeds | samples | max reference velocity diff [m/s] | max encoder diff [rad/s] | max shell position diff [mm] | max head lateral diff [mm] |",
                "|---|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for check in pair_checks:
            lines.append(
                "| {comparison} | {pair} | {seed}/{stop_seed} | {samples} | {reference:.3g} | {encoder:.3g} | {shell:.3g} | {lateral:.3g} |".format(
                    comparison=check["comparison"],
                    pair=check["pair"],
                    seed=check["continuous_seed"],
                    stop_seed=check["stop_seed"],
                    samples=check["pre_stop_sample_count"],
                    reference=check["max_reference_velocity_diff_m_s"],
                    encoder=check["max_encoder_reading_diff_rad_s"],
                    shell=check["max_shell_position_diff_mm"],
                    lateral=check["max_head_lateral_diff_mm"],
                )
            )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--skip-beads", action="store_true")
    parser.add_argument("--skip-dt-check", action="store_true")
    args = parser.parse_args()
    args.output_dir = args.output_dir.resolve()

    started = time.perf_counter()
    summaries: dict[str, dict] = {}
    if not args.skip_beads:
        summaries["beads_nominal"] = run_validation(args.output_dir / "beads_nominal", surface="beads", cases=CASES)
    summaries["smooth_nominal"] = run_validation(args.output_dir / "smooth_nominal", surface="smooth", cases=CASES)
    if not args.skip_dt_check:
        summaries["smooth_dt_half"] = run_validation(
            args.output_dir / "smooth_dt_half",
            surface="smooth",
            cases=["forward_stop"],
            physics_dt_s=0.0005,
        )

    rows = [compact_row(row) for summary in summaries.values() for row in summary["rows"]]
    pair_checks = [
        check
        for comparison, summary in summaries.items()
        for check in stop_pair_consistency(summary["rows"], comparison)
    ]
    payload = {
        "purpose": "bounded fixed-resolution comparison of discrete beads against a smooth continuous spherical interior",
        "hardware_controller_defaults": True,
        "simulation_sensor_model": "joint encoders (encoder_traction_fraction=0), matching PR64",
        "traction_proxy_effectiveness": 0.0,
        "tire_parameters_fixed_at_pr64_nominal": True,
        "no_bead_count_sweep": True,
        "matched_stop_case_seeds": {"forward/forward_stop": 1, "reverse/reverse_stop": 2},
        "pre_stop_consistency_scope": "samples strictly before the stop command; one sensor-noise realization per direction",
        "wall_time_s": time.perf_counter() - started,
        "summaries": summaries,
        "rows": rows,
        "pre_stop_pair_consistency": pair_checks,
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "smooth_inner_shell_comparison.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    (args.output_dir / "smooth_inner_shell_comparison.md").write_text(markdown(rows, pair_checks))
    print(args.output_dir / "smooth_inner_shell_comparison.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
