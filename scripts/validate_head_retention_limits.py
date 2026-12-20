#!/usr/bin/env python3
"""Validate selected head-mass and magnetic-retention points across seeds, surfaces, and braking laws."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("XLA_PYTHON_CLIENT_MEM_FRACTION", "0.20")

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.compare_closed_loop_braking import candidate19_control_only_design  # noqa: E402
from scripts.optimize_two_wheel_configuration import DESIGN_NAMES  # noqa: E402
from scripts.screen_head_retention_limits import (  # noqa: E402
    MECHANISM_NAMES,
    SCREEN_ENVIRONMENTS,
    RetentionTrialSpec,
    mechanism_payload,
    run_specs_parallel,
)


def parse_mechanism(text: str) -> np.ndarray:
    parts = [float(part.strip()) for part in text.split(",")]
    if len(parts) != len(MECHANISM_NAMES):
        raise ValueError(f"--mechanism needs {len(MECHANISM_NAMES)} comma-separated values: {MECHANISM_NAMES}")
    return np.asarray(parts, dtype=float)


def summarize_trials(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str, str, str, str], list[dict[str, Any]]] = {}
    for row in rows:
        mech = row["mechanism"]
        key = (
            f"{mech['head_mass_kg']:.6f},{mech['magnet_force_scale']:.6f},{mech['magnet_lateral_force_scale']:.6f}",
            row["environment"]["key"],
            row["surface"],
            row["braking_mode"],
            row["direction"],
        )
        grouped.setdefault(key, []).append(row)
    summaries = []
    for (mechanism_key, environment, surface, braking_mode, direction), group in sorted(grouped.items()):
        retained = [bool(row["metrics"].get("head_retained")) for row in group]
        startup = [bool(row["metrics"].get("startup_retained")) for row in group]
        finite = [bool(row["metrics"].get("finite")) for row in group]
        detach_operation = [
            float(value)
            for row in group
            if (value := row["metrics"].get("time_after_operation_at_first_detach_s")) is not None
        ]
        detach_absolute = [
            float(value)
            for row in group
            if (value := row["metrics"].get("first_detach_time_s")) is not None and float(value) >= 0.0
        ]
        max_lateral = [
            float(row["metrics"].get("operation_max_head_lateral_mm") or 999.0)
            for row in group
        ]
        first = group[0]
        summaries.append(
            {
                "mechanism": first["mechanism"],
                "mechanism_key": mechanism_key,
                "environment": environment,
                "surface": surface,
                "braking_mode": braking_mode,
                "direction": direction,
                "trial_count": len(group),
                "finite_count": int(np.count_nonzero(finite)),
                "startup_retained_count": int(np.count_nonzero(startup)),
                "retained_count": int(np.count_nonzero(retained)),
                "retention_rate": float(np.mean(retained)),
                "min_first_detach_time_s": None if not detach_absolute else float(min(detach_absolute)),
                "min_time_after_operation_at_detach_s": None if not detach_operation else float(min(detach_operation)),
                "mean_time_after_operation_at_detach_s": None if not detach_operation else float(np.mean(detach_operation)),
                "mean_max_head_lateral_mm": float(np.mean(max_lateral)),
                "worst_max_head_lateral_mm": float(np.max(max_lateral)),
                "errors": [row["error"] for row in group if row.get("error")],
            }
        )
    return summaries


def mechanism_comparison(summaries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for row in summaries:
        grouped.setdefault(row["mechanism_key"], []).append(row)
    comparison = []
    for key, group in sorted(grouped.items()):
        practical = [row for row in group if row["environment"] != "hard_narrow_contact"]
        smooth = [row for row in group if row["surface"] == "smooth"]
        comparison.append(
            {
                "mechanism_key": key,
                "mechanism": group[0]["mechanism"],
                "condition_count": len(group),
                "mean_retention_rate": float(np.mean([row["retention_rate"] for row in group])),
                "min_retention_rate": float(np.min([row["retention_rate"] for row in group])),
                "practical_mean_retention_rate": None
                if not practical
                else float(np.mean([row["retention_rate"] for row in practical])),
                "smooth_mean_retention_rate": None
                if not smooth
                else float(np.mean([row["retention_rate"] for row in smooth])),
                "worst_max_head_lateral_mm": float(np.max([row["worst_max_head_lateral_mm"] for row in group])),
            }
        )
    return sorted(comparison, key=lambda row: (row["mean_retention_rate"], -row["worst_max_head_lateral_mm"]), reverse=True)


def markdown_report(payload: dict[str, Any]) -> str:
    lines = [
        "# Head-retention limit validation",
        "",
        "Selected mechanism points across noise seeds, contact conditions, surface models, and braking laws.",
        "",
        "| mechanism mass/normal/lateral | environment | surface | braking | direction | retained | min detach after op [s] | worst lateral [mm] |",
        "|---|---|---|---|---|---:|---:|---:|",
    ]
    for row in payload["condition_summaries"]:
        mech = row["mechanism"]
        detach = row["min_time_after_operation_at_detach_s"]
        lines.append(
            "| {mass:.1f}/{normal:.2f}/{lateral:.2f} | {env} | {surface} | {braking} | {direction} | {retained} | {detach} | {worst:.1f} |".format(
                mass=1000.0 * mech["head_mass_kg"],
                normal=mech["magnet_force_scale"],
                lateral=mech["magnet_lateral_force_scale"],
                env=row["environment"],
                surface=row["surface"],
                braking=row["braking_mode"],
                direction=row["direction"],
                retained=f"{row['retained_count']}/{row['trial_count']}",
                detach="none" if detach is None else f"{detach:.2f}",
                worst=row["worst_max_head_lateral_mm"],
            )
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--mechanism", action="append", default=[], help="mass_kg,normal_scale,lateral_scale")
    parser.add_argument("--include-baseline", action="store_true")
    parser.add_argument("--jobs-cpu", type=int, default=4)
    parser.add_argument("--jobs-gpu", type=int, default=2)
    parser.add_argument("--seed-offsets", type=int, nargs="+", default=[0, 20, 40])
    parser.add_argument("--environments", nargs="+", default=[row.key for row in SCREEN_ENVIRONMENTS])
    parser.add_argument("--braking-modes", nargs="+", default=["fixed_time", "distance_speed"])
    parser.add_argument("--surface-mode", choices=["beads", "smooth", "both"], default="both")
    parser.add_argument("--startup-time-s", type=float, default=10.0)
    parser.add_argument("--operation-duration-s", type=float, default=8.5)
    parser.add_argument("--drive-before-stop-s", type=float, default=3.5)
    parser.add_argument("--candidates-json", type=Path, default=ROOT / "docs/two-wheel-ml-screen-2026-12-19.json")
    args = parser.parse_args()

    mechanisms = [parse_mechanism(text) for text in args.mechanism]
    if args.include_baseline or not mechanisms:
        mechanisms.insert(0, np.asarray([0.058, 1.0, 1.0], dtype=float))
    environments = tuple(row for row in SCREEN_ENVIRONMENTS if row.key in args.environments)
    if len(environments) != len(args.environments):
        missing = sorted(set(args.environments) - {row.key for row in environments})
        raise ValueError(f"unknown environments: {missing}")
    control = candidate19_control_only_design(args.candidates_json)
    control_design = tuple(float(control[name]) for name in DESIGN_NAMES)

    cpu_specs: list[RetentionTrialSpec] = []
    gpu_specs: list[RetentionTrialSpec] = []
    surfaces = ["beads"] if args.surface_mode == "beads" else ["smooth"] if args.surface_mode == "smooth" else ["beads", "smooth"]
    design_id = 0
    for mechanism in mechanisms:
        for surface in surfaces:
            for seed_offset in args.seed_offsets:
                for environment in environments:
                    for braking_mode in args.braking_modes:
                        for direction in ("forward", "reverse"):
                            spec = RetentionTrialSpec(
                                design_id=design_id,
                                round_index=100,
                                mechanism=tuple(float(value) for value in mechanism),
                                control_design=control_design,
                                environment=environment,
                                direction=direction,
                                seed=seed_offset + (1 if direction == "forward" else 2),
                                surface=surface,
                                use_gpu=surface == "smooth",
                                startup_time_s=args.startup_time_s,
                                operation_duration_s=args.operation_duration_s,
                                drive_before_stop_s=args.drive_before_stop_s,
                                braking_mode=braking_mode,
                            )
                            (gpu_specs if surface == "smooth" else cpu_specs).append(spec)
        design_id += 1

    args.output_dir.mkdir(parents=True, exist_ok=True)
    started = time.perf_counter()
    rows: list[dict[str, Any]] = []
    if cpu_specs:
        rows.extend(run_specs_parallel(cpu_specs, args.jobs_cpu))
        print(f"cpu beads: {len(cpu_specs)} trials complete", flush=True)
    if gpu_specs:
        rows.extend(run_specs_parallel(gpu_specs, args.jobs_gpu))
        print(f"gpu smooth: {len(gpu_specs)} trials complete", flush=True)

    summaries = summarize_trials(rows)
    payload: dict[str, Any] = {
        "purpose": "Validate selected fixed-50 mm head-mass and magnetic-retention points across sensor-noise seeds, surfaces, contact cases, and frozen braking laws",
        "mechanism_names": MECHANISM_NAMES,
        "mechanisms": [mechanism_payload(row) for row in mechanisms],
        "candidate19_control_only_design": control,
        "protocol": {
            "seed_offsets": args.seed_offsets,
            "environments": args.environments,
            "braking_modes": args.braking_modes,
            "surface_mode": args.surface_mode,
            "startup_time_s": args.startup_time_s,
            "operation_duration_s": args.operation_duration_s,
            "drive_before_stop_s": args.drive_before_stop_s,
        },
        "wall_time_s": time.perf_counter() - started,
        "mechanism_comparison": mechanism_comparison(summaries),
        "condition_summaries": summaries,
        "trials": rows,
    }
    (args.output_dir / "head_retention_limit_validation.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    )
    (args.output_dir / "head_retention_limit_validation.md").write_text(markdown_report(payload))
    print(
        json.dumps(
            {
                "output_dir": str(args.output_dir),
                "trial_count": len(rows),
                "wall_time_s": payload["wall_time_s"],
                "mechanism_comparison": payload["mechanism_comparison"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0 if all(not row.get("error") for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
