#!/usr/bin/env python3
"""Calibrate pitch-plus-encoder odometry from saved drive3d trajectories."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np


def trajectory_samples(path: Path, operation_start_s: float, sphere_radius_m: float) -> tuple[np.ndarray, np.ndarray]:
    data = np.load(path)
    required = {"time_s", "shell_xyz_m", "estimated_xy_m", "estimated_roll_pitch_rad", "head_detached"}
    missing = sorted(required - set(data.files))
    if missing:
        raise ValueError(f"{path} is missing required arrays: {missing}")
    time_s = data["time_s"]
    start = min(int(np.searchsorted(time_s, operation_start_s)), len(time_s) - 1)
    moving = (time_s >= time_s[start] + 0.5) & ~data["head_detached"]
    encoder_delta_m = data["estimated_xy_m"][moving, 0] - data["estimated_xy_m"][start, 0]
    pitch_delta_rad = data["estimated_roll_pitch_rad"][moving, 1] - data["estimated_roll_pitch_rad"][start, 1]
    attitude_term_m = sphere_radius_m * pitch_delta_rad
    truth_delta_m = data["shell_xyz_m"][moving, 0] - data["shell_xyz_m"][start, 0]
    return np.column_stack([encoder_delta_m, attitude_term_m]), truth_delta_m


def roll_lateral_evaluation(path: Path, operation_start_s: float, sphere_radius_m: float) -> dict[str, float]:
    data = np.load(path)
    required = {"time_s", "shell_xyz_m", "estimated_roll_pitch_rad", "head_detached"}
    missing = sorted(required - set(data.files))
    if missing:
        raise ValueError(f"{path} is missing required arrays: {missing}")
    time_s = data["time_s"]
    start = min(int(np.searchsorted(time_s, operation_start_s)), len(time_s) - 1)
    moving = (time_s >= time_s[start] + 0.5) & ~data["head_detached"]
    roll_delta_rad = data["estimated_roll_pitch_rad"][moving, 0] - data["estimated_roll_pitch_rad"][start, 0]
    predicted_y_m = -sphere_radius_m * roll_delta_rad
    truth_y_m = data["shell_xyz_m"][moving, 1] - data["shell_xyz_m"][start, 1]
    error_mm = (predicted_y_m - truth_y_m) * 1000.0
    if len(truth_y_m) > 1 and np.std(roll_delta_rad) > 0.0 and np.std(truth_y_m) > 0.0:
        correlation = float(np.corrcoef(roll_delta_rad, truth_y_m)[0, 1])
    else:
        correlation = float("nan")
    return {
        "sample_count": float(len(truth_y_m)),
        "roll_lateral_rmse_mm": float(np.sqrt(np.mean(error_mm**2.0))),
        "roll_lateral_final_error_mm": float(error_mm[-1]),
        "roll_lateral_correlation": correlation,
    }


def fit_coefficients(sample_groups: list[tuple[np.ndarray, np.ndarray]]) -> np.ndarray:
    features = np.concatenate([features for features, _truth in sample_groups])
    truth = np.concatenate([truth for _features, truth in sample_groups])
    coefficients, *_ = np.linalg.lstsq(features, truth, rcond=None)
    return coefficients


def evaluate_groups(sample_groups: list[tuple[np.ndarray, np.ndarray]], coefficients: np.ndarray) -> list[dict[str, float]]:
    rows = []
    for features, truth in sample_groups:
        fused_error_mm = (features @ coefficients - truth) * 1000.0
        encoder_error_mm = (features[:, 0] - truth) * 1000.0
        rows.append(
            {
                "sample_count": float(len(truth)),
                "fused_position_rmse_mm": float(np.sqrt(np.mean(fused_error_mm**2.0))),
                "fused_final_error_mm": float(fused_error_mm[-1]),
                "encoder_position_rmse_mm": float(np.sqrt(np.mean(encoder_error_mm**2.0))),
                "encoder_final_error_mm": float(encoder_error_mm[-1]),
            }
        )
    return rows


def calibrate(paths: list[Path], operation_start_s: float, sphere_radius_m: float) -> dict[str, Any]:
    if not paths:
        raise ValueError("no trajectory files supplied")
    sample_groups = [trajectory_samples(path, operation_start_s, sphere_radius_m) for path in paths]
    coefficients = fit_coefficients(sample_groups)
    rows = evaluate_groups(sample_groups, coefficients)
    leave_one_out = []
    if len(sample_groups) > 1:
        for index in range(len(sample_groups)):
            fit = fit_coefficients([group for group_index, group in enumerate(sample_groups) if group_index != index])
            held_out = evaluate_groups([sample_groups[index]], fit)[0]
            leave_one_out.append(
                {
                    "held_out": paths[index].name,
                    "encoder_coefficient": float(fit[0]),
                    "pitch_coefficient": float(fit[1]),
                    "fused_position_rmse_mm": held_out["fused_position_rmse_mm"],
                    "fused_final_error_mm": held_out["fused_final_error_mm"],
                }
            )
    return {
        "model": "shell_x_delta = encoder_coefficient * encoder_x_delta + pitch_coefficient * sphere_radius * pitch_delta",
        "encoder_coefficient": float(coefficients[0]),
        "pitch_coefficient": float(coefficients[1]),
        "sphere_radius_m": sphere_radius_m,
        "operation_start_s": operation_start_s,
        "trajectory_count": len(paths),
        "mean_fused_position_rmse_mm": float(np.mean([row["fused_position_rmse_mm"] for row in rows])),
        "worst_fused_position_rmse_mm": float(np.max([row["fused_position_rmse_mm"] for row in rows])),
        "mean_encoder_position_rmse_mm": float(np.mean([row["encoder_position_rmse_mm"] for row in rows])),
        "per_trajectory": [dict(path=path.name, **row) for path, row in zip(paths, rows, strict=True)],
        "roll_lateral_per_trajectory": [
            dict(path=path.name, **roll_lateral_evaluation(path, operation_start_s, sphere_radius_m)) for path in paths
        ],
        "leave_one_out": leave_one_out,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trajectories", nargs="+", type=Path)
    parser.add_argument("--operation-start-s", type=float, default=10.0)
    parser.add_argument("--sphere-radius-m", type=float, default=0.075)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = calibrate(args.trajectories, args.operation_start_s, args.sphere_radius_m)
    text = json.dumps(result, indent=2) + "\n"
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text)
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
