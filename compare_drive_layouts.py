#!/usr/bin/env python3
"""Generate the drive-layout resimulation artifacts."""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import replace
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager

from simulate_bb8 import json_ready
from simulation.diff_drive_stability import StabilityParameters
from simulation.drive_layouts import campaign_markdown_table, run_layout_campaign

ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT = ROOT / "simulation" / "results" / "drive_layouts"
SENSITIVITY_KEYS = ("diff2", "car4", "x4_omni_0deg", "x4_omni_45deg", "x4_omni_90deg")


def japanese_font() -> None:
    font_path = ROOT / "fonts" / "NotoSansCJKjp-Regular.otf"
    if font_path.exists():
        font_manager.fontManager.addfont(str(font_path))
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=str(font_path)).get_name()


def write_summary_plot(result: dict[str, object], path: Path) -> None:
    japanese_font()
    rows = result["layouts"]
    labels = [
        {
            "diff2": "2輪",
            "car4": "車型4輪",
            "cross4_reference": "十字4輪",
            "x4_omni_0deg": "X 0°",
            "x4_omni_30deg": "X 30°",
            "x4_omni_45deg": "X 45°",
            "x4_omni_60deg": "X 60°",
            "x4_omni_90deg": "X 90°",
            "x4_diff_overlay": "X4へ2輪向き",
            "x2_diff_overlay": "X対角2輪",
        }[row["key"]]
        for row in rows
    ]
    x = np.arange(len(rows))
    colors = []
    for row in rows:
        if row["family"] in {"diff2", "x2_fixed_overlay"}:
            colors.append("#3c78c2")
        elif "fixed" in row["family"] or row["family"] == "car4":
            colors.append("#e08b32")
        else:
            colors.append("#6a55c8")

    def med(field: str) -> list[float]:
        return [row["summary"][field]["median"] for row in rows]

    def spread(field: str) -> list[list[float]]:
        return [
            [row["summary"][field]["median"] - row["summary"][field]["min"] for row in rows],
            [row["summary"][field]["max"] - row["summary"][field]["median"] for row in rows],
        ]

    fig, axes = plt.subplots(2, 2, figsize=(13, 7), constrained_layout=True)
    axes[0, 0].bar(x, med("max_tilt_rate_deg_s"), yerr=spread("max_tilt_rate_deg_s"), color=colors, capsize=3)
    axes[0, 0].set_title("最大スウェー速度（小さいほど良い）")
    axes[0, 0].set_ylabel("deg/s")
    axes[0, 1].bar(x, med("max_tilt_deg"), yerr=spread("max_tilt_deg"), color=colors, capsize=3)
    axes[0, 1].set_title("最大傾き（小さいほど良い）")
    axes[0, 1].set_ylabel("deg")
    axes[1, 0].bar(x, med("max_lateral_error_mm"), yerr=spread("max_lateral_error_mm"), color=colors, capsize=3)
    axes[1, 0].set_title("横方向誤差（小さいほど良い）")
    axes[1, 0].set_ylabel("mm")
    axes[1, 1].bar(x, med("max_abs_yaw_deg"), yerr=spread("max_abs_yaw_deg"), color=colors, capsize=3)
    axes[1, 1].set_title("ヨー保持誤差（小さいほど良い）")
    axes[1, 1].set_ylabel("deg")
    for axis in axes.flat:
        axis.set_xticks(x, labels, rotation=35, ha="right")
        axis.grid(axis="y", alpha=0.25)
    fig.savefig(path, dpi=180)
    plt.close(fig)


def write_orientation_plot(result: dict[str, object], path: Path) -> None:
    japanese_font()
    rows = result["x_orientation_sweep"]
    orientation = [row["orientation_deg"] for row in rows]
    planar = np.array([row["min_planar_max_nm"] * 1000.0 for row in rows])
    yaw = np.array([row["yaw_max_nm"] * 1000.0 for row in rows])
    pitch = np.array([row["required_axle_pitch_deg"] for row in rows])
    horizontal_error = np.array([row["horizontal_mount_tangency_error_deg"] for row in rows])
    slip = np.array([row["meridional_roller_slip"] for row in rows])
    fig, (axis, geometry_axis) = plt.subplots(2, 1, figsize=(8.5, 7.0), sharex=True, constrained_layout=True)
    axis.plot(orientation, planar, marker="o", label="平面トルク余裕（x/yの小さい方）", color="#3c78c2")
    axis.plot(orientation, yaw, marker="o", label="独立ヨートルク余裕", color="#c75b39")
    axis.set_ylabel("mN·m")
    axis.set_title("球面接地を入れたX型4輪のタイヤ方向（水平投影角）")
    axis.legend(loc="best")
    geometry_axis.plot(orientation, pitch, marker="o", label="接線に必要な車軸ピッチ", color="#6a55c8")
    geometry_axis.plot(orientation, horizontal_error, marker="s", label="水平車軸のままの接線誤差", color="#c75b39")
    geometry_axis.set_ylabel("deg")
    slip_axis = geometry_axis.twinx()
    slip_axis.plot(orientation, slip, marker="^", label="子午線方向ローラー滑り", color="#687082", linestyle="--")
    slip_axis.set_ylabel("0=なし、1=最大")
    slip_axis.set_ylim(0.0, 1.05)
    geometry_axis.set_xlabel("タイヤ方向の水平投影角（0°=放射、90°=接線）deg")
    geometry_axis.grid(alpha=0.25)
    axis.grid(alpha=0.25)
    lines, labels = geometry_axis.get_legend_handles_labels()
    slip_lines, slip_labels = slip_axis.get_legend_handles_labels()
    geometry_axis.legend(lines + slip_lines, labels + slip_labels, loc="upper left")
    fig.savefig(path, dpi=180)
    plt.close(fig)


def sensitivity_summary(base_params: StabilityParameters, seeds: tuple[int, ...], jobs: int) -> dict[str, object]:
    rows: dict[str, object] = {}
    for noise_scale in (0.0, 2.0):
        params = replace(base_params, traction_noise_nm=base_params.traction_noise_nm * noise_scale)
        rows[f"traction_noise_x{noise_scale:.1f}"] = run_layout_campaign(
            seeds,
            jobs,
            params=params,
            layout_keys=SENSITIVITY_KEYS,
        )["layouts"]
    for slip_scale in (0.025, 0.10):
        rows[f"slip_scale_{slip_scale:.3f}"] = run_layout_campaign(
            seeds,
            jobs,
            params=base_params,
            slip_velocity_scale_m_s=slip_scale,
            layout_keys=SENSITIVITY_KEYS,
        )["layouts"]
    rows["wheel_noise_load_invariant"] = run_layout_campaign(
        seeds,
        jobs,
        params=base_params,
        layout_keys=SENSITIVITY_KEYS,
        noise_normal_scaling_exponent=0.0,
    )["layouts"]
    return rows


def compact_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    compact = []
    for row in rows:
        compact.append(
            {
                "key": row["key"],
                "label": row["label"],
                "median": {
                    metric: row["summary"][metric]["median"]
                    for metric in (
                        "max_tilt_rate_deg_s",
                        "max_tilt_deg",
                        "max_lateral_error_mm",
                        "final_position_error_mm",
                        "max_abs_yaw_deg",
                        "head_shear_margin_at_5mm",
                    )
                },
                "spread": {
                    metric: {
                        "min": row["summary"][metric]["min"],
                        "max": row["summary"][metric]["max"],
                    }
                    for metric in ("max_tilt_rate_deg_s", "max_lateral_error_mm", "max_abs_yaw_deg")
                },
            }
        )
    return compact


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2, 3, 4])
    parser.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    parser.add_argument("--skip-sensitivity", action="store_true")
    args = parser.parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)

    seeds = tuple(int(seed) for seed in args.seeds)
    base_params = StabilityParameters()
    result = run_layout_campaign(seeds, args.jobs, params=base_params)
    result["fixed_layout_steering"] = "all-fixed layouts use yaw reference -80*y - 0.5*vy, clamped to +/-8 deg"
    result["sensitivity"] = (
        {
            label: compact_rows(rows)
            for label, rows in sensitivity_summary(base_params, seeds, args.jobs).items()
        }
        if not args.skip_sensitivity
        else {}
    )
    write_summary_plot(result, args.outdir / "drive_layout_summary.png")
    write_orientation_plot(result, args.outdir / "x_orientation_authority.png")
    (args.outdir / "drive_layout_metrics.json").write_text(
        json.dumps(json_ready(result), ensure_ascii=False, indent=2) + "\n"
    )
    (args.outdir / "drive_layout_table.md").write_text(campaign_markdown_table(result))

    print("drive layout comparison (median, 5 seeds)")
    for row in result["layouts"]:
        summary = row["summary"]
        print(
            f"{row['key']}: sway {summary['max_tilt_rate_deg_s']['median']:.1f}deg/s, "
            f"tilt {summary['max_tilt_deg']['median']:.1f}deg, "
            f"lateral {summary['max_lateral_error_mm']['median']:.2f}mm, "
            f"yaw {summary['max_abs_yaw_deg']['median']:.1f}deg"
        )
    print(f"wrote artifacts to {args.outdir}")
    return 0 if all(row["finite"] for row in result["layouts"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
