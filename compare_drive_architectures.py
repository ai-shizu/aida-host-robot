#!/usr/bin/env python3
"""Generate the reduced-order drive-architecture comparison artifacts."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager

from simulate_bb8 import json_ready
from simulation.drive_architectures import compare_architectures

ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT = ROOT / "simulation" / "results" / "drive_architecture"


def finite_or_none(value):
    return value if isinstance(value, (int, float)) and math.isfinite(value) else None


def flatten_translation(result: dict[str, object]) -> list[dict[str, object]]:
    rows = []
    for key, row in result["translation"].items():
        metrics = row["metrics"]
        spec = row["spec"]
        rows.append(
            {
                "architecture": key,
                "label": spec["label"],
                "motors": spec["motor_count"],
                "wheels": spec["wheel_count"],
                "planar_axis_torque_mnm": spec["planar_axis_torque_nm"] * 1000.0,
                "task_time_s": metrics["task_time_s"],
                "final_position_error_mm": metrics["final_position_error_mm"],
                "max_tilt_deg": metrics["max_total_tilt_deg"],
                "max_acceleration_m_s2": metrics["max_acceleration_m_s2"],
                "max_head_shear_n": metrics["max_head_shear_n"],
                "turn_90_time_s": result["yaw_authority"][key]["turn_90_time_s"],
                "net_yaw_torque_mnm": result["yaw_authority"][key]["net_yaw_torque_mnm"],
                "max_face_error_without_mast_yaw_deg": row["max_face_error_without_mast_yaw_deg"],
                "static_shear_margin_at_5mm": result["retention"][key]["static_shear_margin_at_5mm"],
            }
        )
    return rows


def write_summary_plot(rows: list[dict[str, object]], path: Path) -> None:
    font_path = ROOT / "fonts" / "NotoSansCJKjp-Regular.otf"
    if font_path.exists():
        font_manager.fontManager.addfont(str(font_path))
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=str(font_path)).get_name()
    labels = [row["architecture"] for row in rows]
    x = np.arange(len(labels))
    task_times = [row["task_time_s"] for row in rows]
    yaw_times = [
        row["turn_90_time_s"] if math.isfinite(row["turn_90_time_s"]) else np.nan
        for row in rows
    ]
    yaw_torque = [row["net_yaw_torque_mnm"] for row in rows]

    fig, axes = plt.subplots(1, 3, figsize=(11, 3.4), constrained_layout=True)
    axes[0].bar(x, task_times, color=["#e88c30", "#3478c8", "#7a57c7"])
    axes[0].set_title("89mm斜め移動の完了時間")
    axes[0].set_ylabel("s")
    axes[0].set_ylim(0, max(task_times) * 1.25)
    axes[1].bar(x, yaw_times, color=["#e88c30", "#3478c8", "#7a57c7"])
    axes[1].set_title("その場90°ヨー時間")
    axes[1].set_ylabel("s")
    axes[1].set_ylim(0, 1.0)
    for index, value in enumerate(yaw_times):
        if not math.isfinite(value):
            axes[1].text(index, 0.08, "不可", ha="center", fontsize=10)
    axes[2].bar(x, yaw_torque, color=["#e88c30", "#3478c8", "#7a57c7"])
    axes[2].set_title("地面摩擦控除後のヨートルク")
    axes[2].set_ylabel("mN·m")
    for axis in axes:
        axis.set_xticks(x, labels, rotation=15, ha="right")
        axis.grid(axis="y", alpha=0.25)
    fig.savefig(path, dpi=180)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)

    normal = compare_architectures(move_duration_s=1.5)
    head_safe = compare_architectures(move_duration_s=3.0)
    normal_rows = flatten_translation(normal)
    safe_rows = flatten_translation(head_safe)
    write_summary_plot(normal_rows, args.outdir / "drive_architecture_summary.png")

    payload = {
        "normal_1p5s_waypoint": normal,
        "head_safe_3s_waypoint": head_safe,
        "normal_table": normal_rows,
        "head_safe_table": safe_rows,
    }
    output = args.outdir / "drive_architecture_metrics.json"
    with output.open("w", encoding="utf-8") as file:
        json.dump(json_ready(payload), file, ensure_ascii=False, indent=2)
        file.write("\n")

    print("architecture comparison (1.5 s waypoint)")
    for row in normal_rows:
        yaw = row["turn_90_time_s"]
        yaw_text = "inf" if not math.isfinite(yaw) else f"{yaw:.2f}"
        print(
            f"{row['architecture']}: task {row['task_time_s']:.2f}s, "
            f"tilt {row['max_tilt_deg']:.1f}deg, yaw90 {yaw_text}s, "
            f"head margin {row['static_shear_margin_at_5mm']:.1f}x"
        )
    print(f"wrote artifacts to {args.outdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
