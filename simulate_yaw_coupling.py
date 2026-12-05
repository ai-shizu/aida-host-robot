#!/usr/bin/env python3
"""Generate sensitivity artifacts for the coupled differential-yaw model."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager

from simulate_bb8 import json_ready
from simulation.yaw_coupling import (
    build_minimum_jerk_yaw_trace,
    default_yaw_parameters,
    minimum_feasible_duration_s,
    minimum_stick_duration_s,
    run_sensitivity,
)

ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT = ROOT / "simulation" / "results" / "yaw_coupling"


def use_japanese_font() -> None:
    font_path = ROOT / "fonts" / "NotoSansCJKjp-Regular.otf"
    if font_path.exists():
        font_manager.fontManager.addfont(str(font_path))
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=str(font_path)).get_name()


def finite_or_none(value: float) -> float | None:
    return value if math.isfinite(value) else None


def write_summary_plot(payload: dict[str, object], path: Path) -> None:
    use_japanese_font()
    cases = payload["cases"]
    labels = [row["case"] for row in cases]
    durations = [row["minimum_duration_s"] for row in cases]
    shell_angles = [row["shell_angle_at_profile_end_deg"] for row in cases]
    nominal = payload["nominal_trace"]

    fig, axes = plt.subplots(1, 3, figsize=(12.5, 3.8), constrained_layout=True)
    x = np.arange(len(labels))
    axes[0].bar(x, durations, color="#3478c8")
    axes[0].set_title("90°ヨーのprofile feasible時間")
    axes[0].set_ylabel("s")
    axes[0].set_xticks(x, labels, rotation=35, ha="right")
    axes[0].grid(axis="y", alpha=0.25)

    axes[1].bar(x, shell_angles, color="#e88c30")
    axes[1].set_title("ヨー終了時のshell逆回転")
    axes[1].set_ylabel("deg")
    axes[1].set_xticks(x, labels, rotation=35, ha="right")
    axes[1].grid(axis="y", alpha=0.25)

    time = np.array(nominal["time_s"])
    end = int(nominal["profile_end_index"]) + 1
    axes[2].plot(time[:end], np.array(nominal["required_torque_mnm"])[:end], label="required", color="#7a57c7")
    axes[2].plot(time[:end], np.array(nominal["available_torque_mnm"])[:end], label="available", color="#3478c8")
    axes[2].plot(time[:end], -np.array(nominal["required_torque_mnm"])[:end], color="#7a57c7", alpha=0.35)
    axes[2].set_title("nominal minimum profileのtorque")
    axes[2].set_xlabel("s")
    axes[2].set_ylabel("mN·m")
    axes[2].grid(alpha=0.25)
    axes[2].legend()

    fig.savefig(path, dpi=180)
    plt.close(fig)


def trace_payload() -> dict[str, object]:
    params = default_yaw_parameters()
    duration, evaluation = minimum_feasible_duration_s(params)
    trace = build_minimum_jerk_yaw_trace(params, duration_s=duration)
    return {
        "duration_s": duration,
        "evaluation": evaluation.__dict__,
        "time_s": trace.time_s.tolist(),
        "profile_end_index": trace.profile_end_index,
        "chassis_angle_deg": np.rad2deg(trace.chassis_angle_rad).tolist(),
        "shell_angle_deg": np.rad2deg(trace.shell_angle_rad).tolist(),
        "chassis_rate_dps": np.rad2deg(trace.chassis_rate_rad_s).tolist(),
        "shell_rate_dps": np.rad2deg(trace.shell_rate_rad_s).tolist(),
        "required_torque_mnm": (trace.required_torque_nm * 1000.0).tolist(),
        "available_torque_mnm": (trace.available_torque_nm * 1000.0).tolist(),
        "torque_margin_mnm": (trace.torque_margin_nm * 1000.0).tolist(),
        "shell_stuck": trace.shell_stuck.astype(int).tolist(),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)

    sensitivity = run_sensitivity()
    nominal_trace = trace_payload()
    stick_duration = minimum_stick_duration_s(default_yaw_parameters())
    payload = {
        **sensitivity,
        "nominal_trace": nominal_trace,
        "shell_stick_minimum_duration_s": stick_duration,
    }
    for row in payload["cases"]:
        row["minimum_duration_s"] = finite_or_none(row["minimum_duration_s"])

    write_summary_plot(payload, args.outdir / "yaw_coupling_summary.png")
    output = args.outdir / "yaw_coupling_metrics.json"
    with output.open("w", encoding="utf-8") as file:
        json.dump(json_ready(payload), file, ensure_ascii=False, indent=2)
        file.write("\n")

    print("coupled differential yaw sensitivity (90 deg minimum-jerk profile)")
    print(f"shell stays stuck at or above: {stick_duration:.2f}s")
    for row in payload["cases"]:
        duration = row["minimum_duration_s"]
        duration_text = "infeasible" if duration is None else f"{duration:.2f}s"
        print(
            f"{row['case']}: {duration_text}, "
            f"shell at end {row['shell_angle_at_profile_end_deg']:.1f}deg, "
            f"stuck {row['shell_stuck_fraction']:.0%}"
        )
    print(f"wrote artifacts to {args.outdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
