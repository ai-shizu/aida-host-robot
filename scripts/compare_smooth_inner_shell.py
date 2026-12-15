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
        "displacement_at_stop_command_mm",
        "path_after_stop_command_mm",
        "net_displacement_after_stop_command_mm",
        "speed_at_stop_command_m_s",
        "smooth_max_control_penetration_mm",
        "smooth_max_control_penetration_before_detach_mm",
        "smooth_min_control_clearance_mm",
        "smooth_initial_min_clearance_mm",
    ]
    return {
        "case": row["case"],
        "surface": row["inner_surface_model"],
        "physics_dt_s": row["physics_dt_s"],
        "backend": row["backend"],
        **{key: metrics.get(key) for key in keys if key in metrics},
    }


def markdown(rows: list[dict[str, object]]) -> str:
    lines = [
        "| surface | dt [ms] | case | startup retained | first detach [s] | directed dx [mm] | x at stop [mm] | stop evaluable | post-stop path [mm] | smooth penetration [mm] |",
        "|---|---:|---|---|---:|---:|---:|---|---:|---:|",
    ]
    for row in rows:
        detach = row.get("first_detach_time_s")
        directed_dx = row.get("operation_dx_at_first_detach_mm", row.get("operation_dx_mm"))
        penetration_value = row.get("smooth_max_control_penetration_before_detach_mm", row.get("smooth_max_control_penetration_mm"))
        lines.append(
            "| {surface} | {dt:.1f} | {case} | {startup} | {detach} | {dx} | {xstop} | {stop} | {path} | {penetration} |".format(
                surface=row["surface"],
                dt=1000.0 * row["physics_dt_s"],
                case=row["case"],
                startup=row.get("startup_retained"),
                detach="none" if detach in (None, -1.0) else f"{detach:.3f}",
                dx="n/a" if directed_dx is None else f"{directed_dx:.1f}",
                xstop="n/a" if row.get("displacement_at_stop_command_mm") is None else f"{row['displacement_at_stop_command_mm']:.1f}",
                stop=row.get("stop_performance_evaluable", "n/a"),
                path="n/a" if row.get("path_after_stop_command_mm") is None else f"{row['path_after_stop_command_mm']:.1f}",
                penetration="n/a" if penetration_value is None else f"{penetration_value:.3f}",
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
    payload = {
        "purpose": "bounded fixed-resolution comparison of discrete beads against a smooth continuous spherical interior",
        "hardware_controller_defaults": True,
        "simulation_sensor_model": "joint encoders (encoder_traction_fraction=0), matching PR64",
        "traction_proxy_effectiveness": 0.0,
        "tire_parameters_fixed_at_pr64_nominal": True,
        "no_bead_count_sweep": True,
        "wall_time_s": time.perf_counter() - started,
        "summaries": summaries,
        "rows": rows,
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "smooth_inner_shell_comparison.json").write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    (args.output_dir / "smooth_inner_shell_comparison.md").write_text(markdown(rows))
    print(args.output_dir / "smooth_inner_shell_comparison.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
