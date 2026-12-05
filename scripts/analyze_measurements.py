#!/usr/bin/env python3
"""Summarize AIDA bench measurement CSV files as JSON."""

from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
from pathlib import Path


def rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def values(row: dict[str, str], *names: str) -> list[float]:
    return [float(row[name]) for name in names]


def summarize_yaw_inertia(path: Path) -> dict[str, object]:
    estimates = []
    for row in rows(path):
        mass, length, spacing, count, total_time = values(
            row, "mass_kg", "wire_length_m", "wire_spacing_m", "oscillation_count", "total_time_s"
        )
        period = total_time / count
        inertia = mass * 9.81 * spacing**2 * period**2 / (16.0 * math.pi**2 * length)
        estimates.append({"trial": row["trial"], "period_s": period, "yaw_inertia_kgm2": inertia})
    return {
        "trials": estimates,
        "median_yaw_inertia_kgm2": statistics.median(item["yaw_inertia_kgm2"] for item in estimates),
    }


def linear_fit(xs: list[float], ys: list[float]) -> tuple[float, float]:
    x_mean = statistics.fmean(xs)
    y_mean = statistics.fmean(ys)
    denominator = sum((x - x_mean) ** 2 for x in xs)
    if denominator == 0.0:
        raise ValueError("speed values must vary")
    slope = sum((x - x_mean) * (y - y_mean) for x, y in zip(xs, ys, strict=True)) / denominator
    return y_mean - slope * x_mean, slope


def summarize_motor_torque_speed(path: Path) -> dict[str, object]:
    points = []
    for row in rows(path):
        speed, radius, force = values(row, "motor_speed_rad_s", "lever_radius_m", "force_n")
        points.append((speed, radius * force))
    speeds = [point[0] for point in points]
    torques = [point[1] for point in points]
    intercept, slope = linear_fit(speeds, torques)
    no_load_speed = math.nan if slope >= 0.0 else -intercept / slope
    return {
        "points": [{"motor_speed_rad_s": speed, "torque_nm": torque} for speed, torque in points],
        "estimated_stall_torque_nm": intercept,
        "torque_speed_slope_nm_s_per_rad": slope,
        "estimated_no_load_speed_rad_s": no_load_speed,
    }


def summarize_shell_friction(path: Path) -> dict[str, object]:
    static_torques = []
    dynamic_torques = []
    for row in rows(path):
        radius, static_force, dynamic_force = values(
            row, "force_radius_m", "static_breakaway_force_n", "dynamic_force_n"
        )
        static_torques.append(radius * static_force)
        dynamic_torques.append(radius * dynamic_force)
    return {
        "median_static_yaw_torque_nm": statistics.median(static_torques),
        "median_dynamic_yaw_torque_nm": statistics.median(dynamic_torques),
        "trial_count": len(static_torques),
    }


def summarize_motor_step(path: Path) -> dict[str, object]:
    groups: dict[tuple[str, str], list[dict[str, str]]] = {}
    for row in rows(path):
        groups.setdefault((row["condition"], row["wheel"]), []).append(row)
    outputs = []
    for (condition, wheel), group in sorted(groups.items()):
        group.sort(key=lambda row: float(row["time_s"]))
        speeds = [float(row["wheel_speed_rad_s"]) for row in group]
        times = [float(row["time_s"]) for row in group]
        tail_count = max(1, len(speeds) // 5)
        steady = statistics.fmean(speeds[-tail_count:])
        target = 0.632 * steady
        tau = math.nan
        for time_s, speed in zip(times, speeds, strict=True):
            if speed >= target:
                tau = time_s - times[0]
                break
        outputs.append({
            "condition": condition,
            "wheel": wheel,
            "steady_speed_rad_s": steady,
            "estimated_time_constant_s": tau,
            "sample_count": len(group),
        })
    return {"groups": outputs}


def summarize_body_telemetry(path: Path, settle_s: float = 1.0) -> dict[str, object]:
    all_rows = rows(path)
    bench_indices = [index for index, row in enumerate(all_rows) if row.get("state") == "yaw_bench"]
    if not bench_indices:
        return {"yaw_bench_samples": 0}
    bench = [all_rows[index] for index in bench_indices]

    def number(row: dict[str, str], key: str) -> float:
        return float(row.get(key) or 0.0)

    commanded = []
    measured = []
    yaw_rates = []
    for row in bench:
        commanded_x = (number(row, "target_w_0") - number(row, "target_w_1")) / 2.0
        commanded_y = (number(row, "target_w_2") - number(row, "target_w_3")) / 2.0
        measured_x = (number(row, "meas_w_0") - number(row, "meas_w_1")) / 2.0
        measured_y = (number(row, "meas_w_2") - number(row, "meas_w_3")) / 2.0
        commanded.append((commanded_x + commanded_y) / 2.0)
        measured.append((measured_x + measured_y) / 2.0)
        yaw_rates.append(number(row, "yaw_rate"))

    first = bench_indices[0]
    last = bench_indices[-1]
    end_time = number(all_rows[last], "time_s") + settle_s
    angle_rows = []
    for row in all_rows[first:]:
        if number(row, "time_s") > end_time:
            break
        angle_rows.append(row)
    angle_rates = [number(row, "yaw_rate") for row in angle_rows]
    angle_times = [number(row, "time_s") for row in angle_rows]
    yaw_angle = 0.0
    for index in range(1, len(angle_rows)):
        yaw_angle += 0.5 * (angle_rates[index - 1] + angle_rates[index]) * (angle_times[index] - angle_times[index - 1])

    denominator = sum(value * value for value in yaw_rates)
    coefficient = math.nan
    if denominator > 0.01:
        coefficient = sum(delta * rate for delta, rate in zip(measured, yaw_rates, strict=True)) / denominator
    return {
        "yaw_bench_samples": len(bench),
        "mean_commanded_wheel_delta_rad_s": statistics.fmean(commanded),
        "mean_measured_wheel_delta_rad_s": statistics.fmean(measured),
        "mean_yaw_rate_rad_s": statistics.fmean(yaw_rates),
        "peak_abs_yaw_rate_rad_s": max(abs(value) for value in yaw_rates),
        "estimated_yaw_rate_to_wheel_delta": coefficient,
        "integrated_yaw_angle_rad": yaw_angle,
        "yaw_angle_samples": len(angle_rows),
        "settle_s": settle_s,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--yaw-inertia", type=Path)
    parser.add_argument("--motor-torque-speed", type=Path)
    parser.add_argument("--shell-friction", type=Path)
    parser.add_argument("--motor-step", type=Path)
    parser.add_argument("--telemetry", type=Path)
    parser.add_argument("--settle-s", type=float, default=1.0)
    args = parser.parse_args()
    output = {}
    if args.yaw_inertia:
        output["yaw_inertia"] = summarize_yaw_inertia(args.yaw_inertia)
    if args.motor_torque_speed:
        output["motor_torque_speed"] = summarize_motor_torque_speed(args.motor_torque_speed)
    if args.shell_friction:
        output["shell_friction"] = summarize_shell_friction(args.shell_friction)
    if args.motor_step:
        output["motor_step"] = summarize_motor_step(args.motor_step)
    if args.telemetry:
        output["telemetry"] = summarize_body_telemetry(args.telemetry, settle_s=args.settle_s)
    if not output:
        parser.error("at least one measurement CSV is required")
    print(json.dumps(output, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
