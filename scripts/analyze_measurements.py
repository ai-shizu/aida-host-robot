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


def telemetry_number(row: dict[str, str], key: str) -> float:
    return float(row.get(key) or 0.0)


def delta_over_yaw_coefficient(measured: list[float], yaw_rates: list[float]) -> float:
    denominator = sum(value * value for value in yaw_rates)
    if denominator <= 0.01:
        return math.nan
    return sum(delta * rate for delta, rate in zip(measured, yaw_rates, strict=True)) / denominator


def plateau_windows(values: list[float]) -> tuple[list[float], list[float]]:
    tail_count = max(1, math.ceil(len(values) * 0.3))
    if len(values) == 1:
        return values, values
    middle_start = max(0, len(values) - 2 * tail_count)
    middle = values[middle_start : len(values) - tail_count]
    if not middle:
        middle = values[:-tail_count] or values
    return middle, values[-tail_count:]


def summarize_bench_episode(
    bench: list[dict[str, str]], angle_rows: list[dict[str, str]]
) -> dict[str, object]:
    commanded = []
    measured = []
    yaw_rates = []
    for row in bench:
        commanded_x = (telemetry_number(row, "target_w_0") - telemetry_number(row, "target_w_1")) / 2.0
        commanded_y = (telemetry_number(row, "target_w_2") - telemetry_number(row, "target_w_3")) / 2.0
        measured_x = (telemetry_number(row, "meas_w_0") - telemetry_number(row, "meas_w_1")) / 2.0
        measured_y = (telemetry_number(row, "meas_w_2") - telemetry_number(row, "meas_w_3")) / 2.0
        commanded.append((commanded_x + commanded_y) / 2.0)
        measured.append((measured_x + measured_y) / 2.0)
        yaw_rates.append(telemetry_number(row, "yaw_rate"))

    angle_rates = [telemetry_number(row, "yaw_rate") for row in angle_rows]
    angle_times = [telemetry_number(row, "time_s") for row in angle_rows]
    yaw_angle = 0.0
    for index in range(1, len(angle_rows)):
        yaw_angle += 0.5 * (angle_rates[index - 1] + angle_rates[index]) * (angle_times[index] - angle_times[index - 1])

    coefficient = delta_over_yaw_coefficient(measured, yaw_rates)
    middle_rates, tail_rates = plateau_windows(yaw_rates)
    middle_measured, tail_measured = plateau_windows(measured)
    final_coefficient = delta_over_yaw_coefficient(tail_measured, tail_rates)
    middle_mean = statistics.fmean(middle_rates)
    tail_mean = statistics.fmean(tail_rates)
    plateau_ratio = math.nan
    if abs(middle_mean) > 0.01:
        plateau_ratio = tail_mean / middle_mean
    coefficient_ratio = math.nan
    if math.isfinite(final_coefficient) and abs(final_coefficient) > 1e-9:
        coefficient_ratio = coefficient / final_coefficient
    return {
        "sample_count": len(bench),
        "mean_commanded_wheel_delta_rad_s": statistics.fmean(commanded),
        "mean_measured_wheel_delta_rad_s": statistics.fmean(measured),
        "mean_yaw_rate_rad_s": statistics.fmean(yaw_rates),
        "peak_abs_yaw_rate_rad_s": max(abs(value) for value in yaw_rates),
        "estimated_yaw_rate_to_wheel_delta": coefficient,
        "final_yaw_rate_to_wheel_delta": final_coefficient,
        "regression_to_final_coefficient_ratio": coefficient_ratio,
        "late_plateau_ratio": plateau_ratio,
        "integrated_yaw_angle_rad": yaw_angle,
        "yaw_angle_samples": len(angle_rows),
        "start_time_s": angle_times[0],
        "end_time_s": angle_times[-1],
    }


def bench_episodes(
    all_rows: list[dict[str, str]], settle_s: float, gap_s: float = 0.3
) -> list[tuple[list[dict[str, str]], list[dict[str, str]]]]:
    episodes = state_episodes(all_rows, "yaw_bench", gap_s)
    output = []
    for start, episode_bench in episodes:
        end_time = telemetry_number(episode_bench[-1], "time_s") + settle_s
        angle_rows = []
        for row in all_rows[start:]:
            if telemetry_number(row, "time_s") > end_time:
                break
            angle_rows.append(row)
        output.append((episode_bench, angle_rows))
    return output


def state_episodes(
    all_rows: list[dict[str, str]], state: str, gap_s: float = 0.3
) -> list[tuple[int, list[dict[str, str]]]]:
    episodes = []
    episode: list[dict[str, str]] = []
    episode_start = 0
    for index, row in enumerate(all_rows):
        if row.get("state") != state:
            continue
        if episode:
            previous_time = telemetry_number(episode[-1], "time_s")
            if index != episode_start + len(episode) or telemetry_number(row, "time_s") - previous_time > gap_s:
                episodes.append((episode_start, episode))
                episode = []
        if not episode:
            episode_start = index
        episode.append(row)
    if episode:
        episodes.append((episode_start, episode))
    return episodes


def signed_threshold_crossing(times: list[float], values: list[float], threshold: float) -> float:
    for time_s, value in zip(times, values, strict=True):
        if threshold >= 0.0 and value >= threshold:
            return time_s - times[0]
        if threshold < 0.0 and value <= threshold:
            return time_s - times[0]
    return math.nan


def summarize_wheelbench_episode(episode: list[dict[str, str]]) -> dict[str, object] | None:
    wheel_targets = [
        [telemetry_number(row, f"target_w_{wheel}") for wheel in range(4)]
        for row in episode
    ]
    first_targets = wheel_targets[0]
    wheel_index = max(range(4), key=lambda wheel: abs(first_targets[wheel]))
    if abs(first_targets[wheel_index]) < 0.001:
        return None
    times = [telemetry_number(row, "time_s") for row in episode]
    targets = [row_targets[wheel_index] for row_targets in wheel_targets]
    measured = [telemetry_number(row, f"meas_w_{wheel_index}") for row in episode]
    tail_count = max(1, math.ceil(len(measured) * 0.3))
    final_measured = statistics.fmean(measured[-tail_count:])
    target_speed = statistics.fmean(targets)
    tau = signed_threshold_crossing(times, measured, 0.632 * final_measured)
    return {
        "wheel_index": wheel_index,
        "sample_count": len(episode),
        "target_wheel_speed_rad_s": target_speed,
        "mean_measured_wheel_speed_rad_s": statistics.fmean(measured),
        "final_measured_wheel_speed_rad_s": final_measured,
        "final_to_target_speed_ratio": final_measured / target_speed if abs(target_speed) > 0.001 else math.nan,
        "steady_state_error_rad_s": target_speed - final_measured,
        "estimated_time_constant_s": tau,
        "peak_abs_measured_wheel_speed_rad_s": max(abs(value) for value in measured),
        "start_time_s": times[0],
        "end_time_s": times[-1],
    }


def summarize_wheelbench(all_rows: list[dict[str, str]]) -> dict[str, object]:
    episodes = []
    for _, episode_rows in state_episodes(all_rows, "wheel_bench"):
        episode = summarize_wheelbench_episode(episode_rows)
        if episode is not None:
            episodes.append(episode)
    condition_groups: dict[tuple[int, float], list[dict[str, object]]] = {}
    for episode in episodes:
        key = (
            int(episode["wheel_index"]),
            round(float(episode["target_wheel_speed_rad_s"]), 4),
        )
        condition_groups.setdefault(key, []).append(episode)
    conditions = []
    for (wheel_index, target), group in sorted(condition_groups.items()):
        ratios = [
            float(episode["final_to_target_speed_ratio"])
            for episode in group
            if math.isfinite(float(episode["final_to_target_speed_ratio"]))
        ]
        taus = [
            float(episode["estimated_time_constant_s"])
            for episode in group
            if math.isfinite(float(episode["estimated_time_constant_s"]))
        ]
        conditions.append({
            "wheel_index": wheel_index,
            "target_wheel_speed_rad_s": target,
            "direction": "positive" if target >= 0.0 else "negative",
            "episode_count": len(group),
            "median_final_to_target_speed_ratio": statistics.median(ratios) if ratios else math.nan,
            "median_estimated_time_constant_s": statistics.median(taus) if taus else math.nan,
        })
    return {
        "wheel_bench_samples": sum(int(episode["sample_count"]) for episode in episodes),
        "wheel_bench_episodes": len(episodes),
        "wheel_episodes": episodes,
        "wheel_conditions": conditions,
    }


def summarize_body_telemetry(path: Path, settle_s: float = 1.0) -> dict[str, object]:
    all_rows = rows(path)
    episodes = [
        summarize_bench_episode(bench, angle_rows) for bench, angle_rows in bench_episodes(all_rows, settle_s)
    ]
    wheelbench = summarize_wheelbench(all_rows)
    if not episodes:
        return {"yaw_bench_samples": 0, "yaw_bench_episodes": 0, **wheelbench}

    def finite_values(key: str) -> list[float]:
        return [float(episode[key]) for episode in episodes if math.isfinite(float(episode[key]))]

    condition_groups: dict[float, list[dict[str, object]]] = {}
    for episode in episodes:
        key = round(float(episode["mean_commanded_wheel_delta_rad_s"]), 4)
        condition_groups.setdefault(key, []).append(episode)
    conditions = []
    for delta, group in sorted(condition_groups.items()):
        group_final = [
            float(episode["final_yaw_rate_to_wheel_delta"])
            for episode in group
            if math.isfinite(float(episode["final_yaw_rate_to_wheel_delta"]))
        ]
        group_yaw = [float(episode["mean_yaw_rate_rad_s"]) for episode in group]
        conditions.append({
            "commanded_wheel_delta_rad_s": delta,
            "direction": "positive" if delta >= 0.0 else "negative",
            "episode_count": len(group),
            "median_final_yaw_rate_to_wheel_delta": statistics.median(group_final) if group_final else math.nan,
            "median_mean_yaw_rate_rad_s": statistics.median(group_yaw),
        })

    coefficients = finite_values("estimated_yaw_rate_to_wheel_delta")
    final_coefficients = finite_values("final_yaw_rate_to_wheel_delta")
    coefficient_ratios = finite_values("regression_to_final_coefficient_ratio")
    plateau_ratios = finite_values("late_plateau_ratio")
    angles = finite_values("integrated_yaw_angle_rad")
    return {
        "yaw_bench_samples": sum(int(episode["sample_count"]) for episode in episodes),
        "yaw_bench_episodes": len(episodes),
        "episodes": episodes,
        "conditions": conditions,
        "mean_commanded_wheel_delta_rad_s": statistics.fmean(
            float(episode["mean_commanded_wheel_delta_rad_s"]) for episode in episodes
        ),
        "mean_measured_wheel_delta_rad_s": statistics.fmean(
            float(episode["mean_measured_wheel_delta_rad_s"]) for episode in episodes
        ),
        "mean_yaw_rate_rad_s": statistics.fmean(float(episode["mean_yaw_rate_rad_s"]) for episode in episodes),
        "peak_abs_yaw_rate_rad_s": max(float(episode["peak_abs_yaw_rate_rad_s"]) for episode in episodes),
        "estimated_yaw_rate_to_wheel_delta": statistics.median(coefficients) if coefficients else math.nan,
        "final_yaw_rate_to_wheel_delta": statistics.median(final_coefficients) if final_coefficients else math.nan,
        "regression_to_final_coefficient_ratio": statistics.median(coefficient_ratios) if coefficient_ratios else math.nan,
        "late_plateau_ratio": statistics.median(plateau_ratios) if plateau_ratios else math.nan,
        "integrated_yaw_angle_rad": statistics.median(angles) if angles else math.nan,
        "settle_s": settle_s,
        **wheelbench,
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
