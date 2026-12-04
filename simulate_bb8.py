#!/usr/bin/env python3
"""Run the BB-8 stabilization simulation and regenerate its result artifacts."""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict
from pathlib import Path

import numpy as np

from simulation.controller import DecoupledLQRController
from simulation.model import PhysicalParameters
from simulation.scenarios import (
    evaluate_result,
    metrics_pass,
    run_disturbance_scenario,
    run_parameter_sweep,
    run_waypoint_scenario,
)
from simulation.visualize import make_animation, plot_robustness, plot_timeseries


def json_ready(value):
    if isinstance(value, dict):
        return {key: json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_ready(item) for item in value]
    if isinstance(value, np.ndarray):
        return json_ready(value.tolist())
    if isinstance(value, (float, np.floating)):
        scalar = float(value)
        return scalar if math.isfinite(scalar) else None
    if isinstance(value, np.integer):
        return value.item()
    if isinstance(value, complex):
        return {"real": value.real, "imag": value.imag}
    return value


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--outdir",
        type=Path,
        default=Path("simulation/results"),
        help="directory for generated PNG/GIF/JSON artifacts",
    )
    parser.add_argument("--skip-animation", action="store_true", help="skip GIF generation")
    parser.add_argument("--skip-robustness", action="store_true", help="skip parameter-error sweep")
    parser.add_argument("--duration", type=float, default=5.0, help="waypoint simulation seconds")
    args = parser.parse_args()

    outdir: Path = args.outdir
    outdir.mkdir(parents=True, exist_ok=True)

    params = PhysicalParameters()
    controller = DecoupledLQRController(params)

    waypoint = run_waypoint_scenario(params, controller, duration_s=args.duration)
    waypoint_metrics = evaluate_result(waypoint)
    plot_timeseries(waypoint, waypoint_metrics, outdir / "bb8_waypoint_timeseries.png")

    disturbance = run_disturbance_scenario(params, controller)
    disturbance_metrics = evaluate_result(disturbance, reference_start_time_s=0.0)
    plot_timeseries(disturbance, disturbance_metrics, outdir / "bb8_disturbance_timeseries.png")

    passive = run_disturbance_scenario(params, controller, passive=True)
    passive_metrics = evaluate_result(passive, reference_start_time_s=0.0)

    if not args.skip_animation:
        make_animation(waypoint, outdir / "bb8_waypoint_animation.gif")

    robustness_rows = []
    robustness_pass_count = None
    if not args.skip_robustness:
        robustness_rows = run_parameter_sweep(params, controller)
        plot_robustness(robustness_rows, outdir / "bb8_parameter_robustness.png")
        robustness_pass_count = sum(
            metrics_pass(metrics, params.torque_limit_nm) for _, _, metrics in robustness_rows
        )

    payload = {
        "model_assumptions": {
            "description": (
                "Decoupled x/y planar rolling-sphere model: spherical shell plus "
                "bottom-heavy internal drive assembly, small-angle operation, "
                "torque saturation at the sphere-center equivalent torque."
            ),
            "parameters": asdict(params),
        },
        "controller": {
            "type": "decoupled continuous-time LQR with torque saturation",
            "gain": controller.gain,
            "closed_loop_eigenvalues": [complex(value) for value in controller.closed_loop_eigenvalues],
        },
        "waypoint": waypoint_metrics.to_dict(),
        "disturbance": disturbance_metrics.to_dict(),
        "passive_disturbance_comparison": passive_metrics.to_dict(),
        "parameter_robustness": [
            {"case": label, **metrics.to_dict()} for label, _, metrics in robustness_rows
        ],
    }
    with (outdir / "bb8_metrics.json").open("w", encoding="utf-8") as file:
        json.dump(json_ready(payload), file, ensure_ascii=False, indent=2)
        file.write("\n")

    print(
        "waypoint: "
        f"final error {waypoint_metrics.final_position_error_mm:.2f} mm, "
        f"settling {waypoint_metrics.settling_time_s:.2f} s, "
        f"max tilt {waypoint_metrics.max_total_tilt_deg:.1f} deg, "
        f"overshoot {waypoint_metrics.overshoot_mm:.1f} mm, "
        f"max motor torque {waypoint_metrics.max_motor_torque_nm * 1000:.2f} mN·m"
    )
    print(
        "disturbance: "
        f"final position error {disturbance_metrics.final_position_error_mm:.2f} mm, "
        f"final tilt {disturbance_metrics.final_total_tilt_deg:.2f} deg "
        f"(passive comparison {passive_metrics.final_total_tilt_deg:.2f} deg)"
    )
    if robustness_pass_count is not None:
        print(f"parameter robustness: {robustness_pass_count}/{len(robustness_rows)} cases passed")
    print(f"wrote artifacts to {outdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
