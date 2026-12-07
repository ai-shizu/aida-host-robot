#!/usr/bin/env python3
"""Replay a body-firmware run log in the merged 3D simulator and report divergence."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from simulation.drive3d.analysis import serializable_metrics  # noqa: E402
from simulation.drive3d.config import DEFAULT_PARAMETERS  # noqa: E402
from simulation.drive3d.run_log import compare_replay, comparison_timeseries, load_run_log, replay_run_log  # noqa: E402


def write_timeseries(path: Path, rows: list[dict[str, float]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path, help="raw serial log or CSV from parse_body_telemetry.py")
    parser.add_argument("--wheel-source", choices=("target", "measured", "duty"), default="target")
    parser.add_argument("--gpu", action="store_true", help="use MJX CUDA stepping when the CUDA extra is installed")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--output-json", type=Path, help="write the divergence report here")
    parser.add_argument("--timeseries-csv", type=Path, help="write aligned real/simulated samples here")
    parser.add_argument("--velocity-tolerance", type=float, default=0.02)
    parser.add_argument("--tilt-tolerance-deg", type=float, default=2.0)
    parser.add_argument("--wheel-tolerance", type=float, default=0.5)
    args = parser.parse_args()

    try:
        run_log = load_run_log(args.log)
        replay = replay_run_log(run_log, DEFAULT_PARAMETERS, wheel_source=args.wheel_source, use_gpu=args.gpu, seed=args.seed)
        report = compare_replay(
            run_log,
            replay,
            velocity_tolerance_m_s=args.velocity_tolerance,
            tilt_tolerance_deg=args.tilt_tolerance_deg,
            wheel_tolerance_rad_s=args.wheel_tolerance,
        )
        report["input"] = str(args.log)
        report["wheel_source"] = args.wheel_source
        report["backend"] = "mjx-cuda" if args.gpu else "mujoco-cpu"
        report = serializable_metrics(report)
    except (ValueError, RuntimeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_text(payload + "\n")
    if args.timeseries_csv:
        write_timeseries(args.timeseries_csv, comparison_timeseries(run_log, replay))
    print(payload)
    return 0 if report["finite"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
