#!/usr/bin/env python3
"""Optimize the AIDA drive mechanism under geometry and manufacturing variation."""

from __future__ import annotations

import argparse
import json
import math
import os
from collections import defaultdict
from collections.abc import Iterable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager

from simulate_bb8 import json_ready
from simulation.diff_drive_stability import StabilityParameters
from simulation.drive_layouts import (
    DriveLayout,
    WheelContact,
    evaluate_layout_run,
    layout_registry,
    make_x_layout,
    perturb_layout_manufacturing,
    simulate_layout,
    spherical_contact_summary,
    wrench_capabilities,
    x_orientation_sweep,
)
from simulation.model import (
    PRODUCTION_DIFF_INTERNAL_MASS_KG,
    PRODUCTION_DIFF_TRACK_WIDTH_M,
    PRODUCTION_DIFF_WHEEL_RADIUS_M,
    PRODUCTION_DIFF_WHEEL_STAGGER_M,
)

ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT = ROOT / "simulation" / "results" / "drive_mechanism_optimization"
METRIC_NAMES = (
    "max_tilt_rate_deg_s",
    "max_tilt_deg",
    "max_lateral_error_mm",
    "final_position_error_mm",
    "max_abs_yaw_deg",
    "head_shear_margin_at_5mm",
)


def japanese_font() -> None:
    font_path = ROOT / "fonts" / "NotoSansCJKjp-Regular.otf"
    if font_path.exists():
        font_manager.fontManager.addfont(str(font_path))
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=str(font_path)).get_name()


def fixed_wheel(x_m: float, y_m: float, angle_deg: float, normal_n: float) -> WheelContact:
    return WheelContact(x_m, y_m, math.radians(angle_deg), normal_n, "fixed")


def make_diff_layout(track_half_m: float, internal_mass_kg: float = PRODUCTION_DIFF_INTERNAL_MASS_KG) -> DriveLayout:
    normal = internal_mass_kg * 9.81 / 2.0
    return DriveLayout(
        key=f"diff_track_{track_half_m * 2000.0:.0f}mm",
        label=f"2輪差速 トレッド{track_half_m * 2000.0:.0f}mm",
        family="diff2",
        wheel_radius_m=PRODUCTION_DIFF_WHEEL_RADIUS_M,
        wheels=(
            fixed_wheel(PRODUCTION_DIFF_WHEEL_STAGGER_M, track_half_m, 0.0, normal),
            fixed_wheel(-PRODUCTION_DIFF_WHEEL_STAGGER_M, -track_half_m, 0.0, normal),
        ),
    )


def make_car_layout(
    wheelbase_half_m: float,
    track_half_m: float,
    internal_mass_kg: float = PRODUCTION_DIFF_INTERNAL_MASS_KG,
) -> DriveLayout:
    normal = internal_mass_kg * 9.81 / 4.0
    return DriveLayout(
        key=f"car_wb{wheelbase_half_m * 2000.0:.0f}_tr{track_half_m * 2000.0:.0f}",
        label=f"車型4輪 ホイールベース{wheelbase_half_m * 2000.0:.0f}mm/トレッド{track_half_m * 2000.0:.0f}mm",
        family="car4",
        wheel_radius_m=PRODUCTION_DIFF_WHEEL_RADIUS_M,
        wheels=tuple(
            fixed_wheel(x, y, 0.0, normal)
            for x, y in (
                (wheelbase_half_m, track_half_m),
                (wheelbase_half_m, -track_half_m),
                (-wheelbase_half_m, track_half_m),
                (-wheelbase_half_m, -track_half_m),
            )
        ),
    )


def _evaluate_one(payload: tuple[str, DriveLayout, int, bool, StabilityParameters]) -> dict[str, object]:
    case, layout, seed, manufacturing, params = payload
    varied = layout
    if manufacturing:
        rng = np.random.default_rng(np.random.SeedSequence([seed, 7300 + len(layout.wheels)]))
        varied = perturb_layout_manufacturing(layout, rng)
    run = simulate_layout(
        varied,
        params,
        seed=seed,
        controller_layout=layout if manufacturing else None,
    )
    metrics = evaluate_layout_run(run, params)
    return {
        "case": case,
        "key": layout.key,
        "label": layout.label,
        "family": layout.family,
        "seed": seed,
        "manufacturing": manufacturing,
        "metrics": metrics,
    }


def evaluate_many(
    jobs_spec: Iterable[tuple[str, DriveLayout, bool]],
    seeds: Iterable[int],
    params: StabilityParameters,
    jobs: int,
) -> list[dict[str, object]]:
    payloads = [
        (case, layout, int(seed), manufacturing, params)
        for case, layout, manufacturing in jobs_spec
        for seed in seeds
    ]
    if jobs <= 1:
        return [_evaluate_one(payload) for payload in payloads]
    with ProcessPoolExecutor(max_workers=jobs) as executor:
        return list(executor.map(_evaluate_one, payloads, chunksize=1))


def summarize_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    grouped: dict[tuple[str, str], list[dict[str, object]]] = defaultdict(list)
    for row in rows:
        grouped[(row["case"], row["key"])].append(row)
    output = []
    for (case, key), group in grouped.items():
        first = group[0]
        summary: dict[str, dict[str, float]] = {}
        for metric in METRIC_NAMES:
            values = np.asarray([row["metrics"][metric] for row in group], dtype=float)
            summary[metric] = {
                "median": float(np.median(values)),
                "p90": float(np.quantile(values, 0.9)),
                "max": float(np.max(values)),
            }
        output.append(
            {
                "case": case,
                "key": key,
                "label": first["label"],
                "family": first["family"],
                "run_count": len(group),
                "finite": all(bool(row["metrics"]["finite"]) for row in group),
                "summary": summary,
            }
        )
    return output


def orientation_candidates() -> list[tuple[str, DriveLayout, bool]]:
    return [
        (
            "orientation_dynamics",
            make_x_layout(
                f"x4_omni_{orientation:.0f}deg",
                f"X型4輪オムニ 水平投影{orientation:.0f}°",
                float(orientation),
            ),
            False,
        )
        for orientation in (0, 15, 30, 45, 50, 55, 60, 65, 75, 90)
    ]


def contact_elevation_candidates() -> list[tuple[str, DriveLayout, bool]]:
    rows: list[tuple[str, DriveLayout, bool]] = []
    for elevation in (-5.0, -10.0, -20.0, -30.0):
        for orientation in (45.0, 60.0):
            layout = make_x_layout(
                f"x{orientation:.0f}_elev{abs(elevation):.0f}",
                f"X{orientation:.0f}° 接触仰角{elevation:.0f}°",
                orientation,
            )
            rows.append(("contact_elevation", replace(layout, omni_contact_elevation_deg=elevation), False))
    return rows


def preload_candidates() -> list[tuple[str, DriveLayout, bool]]:
    rows: list[tuple[str, DriveLayout, bool]] = []
    for preload in (0.5, 1.0, 2.0):
        rows.append(
            (
                "omni_preload",
                make_x_layout(
                    f"x45_preload_{preload:.1f}n",
                    f"X45° プリロード{preload:.1f}N/輪",
                    45.0,
                    preload_n=preload,
                ),
                False,
            )
        )
    return rows


def robustness_candidates() -> list[tuple[str, DriveLayout, bool]]:
    layouts = layout_registry()
    keys = ("diff2", "car4", "x4_omni_0deg", "x4_omni_30deg", "x4_omni_45deg", "x4_omni_60deg")
    return [("manufacturing", layouts[key], True) for key in keys]


def friction_candidates() -> list[tuple[str, DriveLayout, bool]]:
    layouts = layout_registry()
    cases: list[tuple[str, DriveLayout, bool]] = []
    for key in ("diff2", "car4", "x4_omni_0deg", "x4_omni_30deg", "x4_omni_45deg", "x4_omni_60deg"):
        layout = layouts[key]
        cases.append(("friction_nominal", layout, False))
        cases.append(("traction_friction_0.6", replace(layout, traction_friction=0.6), False))
        if layout.family in {"diff2", "car4"}:
            cases.append(("low_fixed_side_0.4", replace(layout, fixed_side_friction=0.4), False))
        else:
            cases.append(("high_omni_axial_0.08", replace(layout, omni_axial_friction=0.08), False))
    return cases


def geometry_candidates() -> list[tuple[str, DriveLayout, bool]]:
    rows: list[tuple[str, DriveLayout, bool]] = [
        ("fixed_geometry", make_diff_layout(track_half), False)
        for track_half in (0.020, PRODUCTION_DIFF_TRACK_WIDTH_M / 2.0, 0.035)
    ]
    for wheelbase_half in (0.025, 0.035, 0.045):
        for track_half in (0.020, PRODUCTION_DIFF_TRACK_WIDTH_M / 2.0, 0.035):
            rows.append(("fixed_geometry", make_car_layout(wheelbase_half, track_half), False))
    return rows


def write_orientation_plot(summary: list[dict[str, object]], sweep: list[dict[str, object]], path: Path) -> None:
    japanese_font()
    orientation = np.asarray([row["orientation_deg"] for row in sweep])
    planar = np.asarray([row["min_planar_max_nm"] * 1000.0 for row in sweep])
    yaw = np.asarray([row["yaw_max_nm"] * 1000.0 for row in sweep])
    pitch = np.asarray([row["required_axle_pitch_deg"] for row in sweep])
    horizontal_error = np.asarray([row["horizontal_mount_tangency_error_deg"] for row in sweep])
    dynamic = {
        int(row["key"].split("_")[-1].replace("deg", "")): row
        for row in summary
        if row["case"] == "orientation_dynamics"
    }
    dynamic_orientation = sorted(dynamic)
    lateral = [dynamic[value]["summary"]["max_lateral_error_mm"]["median"] for value in dynamic_orientation]
    sway = [dynamic[value]["summary"]["max_tilt_rate_deg_s"]["median"] for value in dynamic_orientation]

    fig, axes = plt.subplots(3, 1, figsize=(8.5, 9.0), sharex=True, constrained_layout=True)
    axes[0].plot(orientation, planar, marker="o", color="#3c78c2", label="平面トルク余裕")
    axes[0].plot(orientation, yaw, marker="o", color="#c75b39", label="独立ヨートルク余裕")
    axes[0].set_ylabel("mN·m")
    axes[0].set_title("球面接地を入れたX型オムニ角度スイープ")
    axes[0].legend()
    axes[1].plot(orientation, pitch, marker="o", color="#6a55c8", label="接線に必要な車軸ピッチ")
    axes[1].plot(orientation, horizontal_error, marker="s", color="#687082", label="水平車軸のままの接線誤差")
    axes[1].set_ylabel("deg")
    axes[1].legend()
    axes[2].plot(dynamic_orientation, lateral, marker="o", color="#2e8b57", label="横誤差中央値")
    axes[2].set_ylabel("mm", color="#2e8b57")
    sway_axis = axes[2].twinx()
    sway_axis.plot(dynamic_orientation, sway, marker="s", color="#c75b39", label="スウェー速度中央値")
    sway_axis.set_ylabel("deg/s", color="#c75b39")
    lines, labels = axes[2].get_legend_handles_labels()
    sway_lines, sway_labels = sway_axis.get_legend_handles_labels()
    axes[2].legend(lines + sway_lines, labels + sway_labels, loc="best")
    axes[2].set_xlabel("タイヤ方向の水平投影角（0°=放射、90°=接線）deg")
    for axis in axes:
        axis.grid(alpha=0.25)
    fig.savefig(path, dpi=180)
    plt.close(fig)


def write_robustness_plot(summary: list[dict[str, object]], path: Path) -> None:
    japanese_font()
    rows = [row for row in summary if row["case"] == "manufacturing"]
    short_labels = {
        "diff2": "2輪",
        "car4": "車型4輪",
        "x4_omni_0deg": "X0°",
        "x4_omni_30deg": "X30°",
        "x4_omni_45deg": "X45°",
        "x4_omni_60deg": "X60°",
    }
    labels = [short_labels.get(row["key"], row["label"]) for row in rows]
    x = np.arange(len(rows))
    lateral = [row["summary"]["max_lateral_error_mm"]["p90"] for row in rows]
    yaw = [row["summary"]["max_abs_yaw_deg"]["p90"] for row in rows]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.2), constrained_layout=True)
    axes[0].bar(x, lateral, color="#3c78c2")
    axes[0].set_title("製造ばらつき時の横誤差 p90")
    axes[0].set_ylabel("mm")
    axes[1].bar(x, yaw, color="#c75b39")
    axes[1].set_title("製造ばらつき時のヨー誤差 p90")
    axes[1].set_ylabel("deg")
    for axis in axes:
        axis.set_xticks(x, labels, rotation=25, ha="right")
        axis.grid(axis="y", alpha=0.25)
    fig.savefig(path, dpi=180)
    plt.close(fig)


def markdown_report(
    summary: list[dict[str, object]],
    sweep: list[dict[str, object]],
    friction_summary: list[dict[str, object]],
) -> str:
    lines = [
        "# 駆動機構最適化サマリ",
        "",
        "## 製造ばらつきを入れた直進性",
        "",
        "| 機構 | スウェー中央値 deg/s | 横誤差中央値 mm | 横誤差p90 mm | 最終位置誤差p90 mm | ヨーp90 deg |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for row in [row for row in summary if row["case"] == "manufacturing"]:
        values = row["summary"]
        lines.append(
            f"| {row['label']} | {values['max_tilt_rate_deg_s']['median']:.1f} | "
            f"{values['max_lateral_error_mm']['median']:.2f} | {values['max_lateral_error_mm']['p90']:.2f} | "
            f"{values['final_position_error_mm']['p90']:.2f} | {values['max_abs_yaw_deg']['p90']:.1f} |"
        )
    lines.extend(
        [
            "",
            "## X型オムニの角度",
            "",
            "| 水平投影角 | 平面トルク mN·m | ヨー mN·m | 接線内マウント回転 deg | 必要車軸ピッチ deg | 水平車軸の接線誤差 deg | 子午線ローラー滑り | 動的横誤差 mm |",
            "|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    dynamic = {row["key"]: row for row in summary if row["case"] == "orientation_dynamics"}
    sweep_by_orientation = {int(row["orientation_deg"]): row for row in sweep}
    dynamic_orientations = sorted(int(key.removeprefix("x4_omni_").removesuffix("deg")) for key in dynamic)
    for orientation in dynamic_orientations:
        row = sweep_by_orientation[orientation]
        key = f"x4_omni_{orientation}deg"
        lateral = dynamic[key]["summary"]["max_lateral_error_mm"]["median"]
        lines.append(
            f"| {row['orientation_deg']:.0f}° | {row['min_planar_max_nm'] * 1000.0:.1f} | "
            f"{row['yaw_max_nm'] * 1000.0:.1f} | {row['mount_orientation_deg']:.1f} | {row['required_axle_pitch_deg']:.1f} | "
            f"{row['horizontal_mount_tangency_error_deg']:.1f} | {row['meridional_roller_slip']:.2f} | {lateral:.2f} |"
        )
    lines.extend(
        [
            "",
            "## X型オムニの接触仰角",
            "",
            "| 機構 | 平面トルク mN·m | ヨー mN·m | 必要車軸ピッチ deg | 子午線ローラー滑り | 横誤差中央値 mm | スウェー中央値 deg/s |",
            "|---|---:|---:|---:|---:|---:|---:|",
        ]
    )
    elevation_layouts = {layout.key: layout for _case, layout, _manufacturing in contact_elevation_candidates()}
    for row in [row for row in summary if row["case"] == "contact_elevation"]:
        layout = elevation_layouts[row["key"]]
        capability = wrench_capabilities(layout)
        safety = spherical_contact_summary(layout)
        values = row["summary"]
        lines.append(
            f"| {row['label']} | {min(capability['planar_x_max_nm'], capability['planar_y_max_nm']) * 1000.0:.1f} | "
            f"{capability['yaw_max_nm'] * 1000.0:.1f} | {safety['required_axle_pitch_deg']:.1f} | {safety['meridional_roller_slip']:.2f} | "
            f"{values['max_lateral_error_mm']['median']:.2f} | {values['max_tilt_rate_deg_s']['median']:.1f} |"
        )
    lines.extend(
        [
            "",
            "## X45°のプリロード",
            "",
            "| プリロード | 平面トルク mN·m | ヨー mN·m | 横誤差中央値 mm | スウェー中央値 deg/s | 最大傾き中央値 deg |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    preload_layouts = {layout.key: layout for _case, layout, _manufacturing in preload_candidates()}
    for row in [row for row in summary if row["case"] == "omni_preload"]:
        layout = preload_layouts[row["key"]]
        capability = wrench_capabilities(layout)
        values = row["summary"]
        preload = layout.wheels[0].normal_force_n
        lines.append(
            f"| {preload:.1f}N/輪 | {min(capability['planar_x_max_nm'], capability['planar_y_max_nm']) * 1000.0:.1f} | "
            f"{capability['yaw_max_nm'] * 1000.0:.1f} | {values['max_lateral_error_mm']['median']:.2f} | "
            f"{values['max_tilt_rate_deg_s']['median']:.1f} | {values['max_tilt_deg']['median']:.1f} |"
        )
    lines.extend(
        [
            "",
            "## 固定輪の寸法スイープ",
            "",
            "| 機構 | スウェー中央値 deg/s | 最大傾き中央値 deg | 横誤差中央値 mm | ヨー中央値 deg | 独立ヨー mN·m |",
            "|---|---:|---:|---:|---:|---:|",
        ]
    )
    for row in [row for row in summary if row["case"] == "fixed_geometry"]:
        layout_key = row["key"]
        layout = next((candidate for _case, candidate, _manufacturing in geometry_candidates() if candidate.key == layout_key), None)
        yawcap = wrench_capabilities(layout)["yaw_max_nm"] * 1000.0 if layout is not None else 0.0
        values = row["summary"]
        lines.append(
            f"| {row['label']} | {values['max_tilt_rate_deg_s']['median']:.1f} | "
            f"{values['max_tilt_deg']['median']:.1f} | {values['max_lateral_error_mm']['median']:.2f} | "
            f"{values['max_abs_yaw_deg']['median']:.1f} | {yawcap:.1f} |"
        )
    lines.extend(["", "## 摩擦条件の感度", ""])
    for case in sorted({row["case"] for row in friction_summary}):
        lines.append(f"### {case}")
        lines.extend(
            [
                "",
                "| 機構 | 横誤差中央値 mm | ヨー中央値 deg | スウェー中央値 deg/s |",
                "|---|---:|---:|---:|",
            ]
        )
        for row in [row for row in friction_summary if row["case"] == case]:
            values = row["summary"]
            lines.append(
                f"| {row['label']} | {values['max_lateral_error_mm']['median']:.2f} | "
                f"{values['max_abs_yaw_deg']['median']:.1f} | {values['max_tilt_rate_deg_s']['median']:.1f} |"
            )
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2, 3, 4])
    parser.add_argument("--robust-seeds", type=int, nargs="+", default=list(range(12)))
    parser.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1))
    parser.add_argument("--skip-friction", action="store_true")
    args = parser.parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)

    params = StabilityParameters()
    seeds = tuple(int(seed) for seed in args.seeds)
    robust_seeds = tuple(int(seed) for seed in args.robust_seeds)
    orientation_rows = evaluate_many(orientation_candidates(), seeds, params, args.jobs)
    elevation_rows = evaluate_many(contact_elevation_candidates(), seeds, params, args.jobs)
    preload_rows = evaluate_many(preload_candidates(), seeds, params, args.jobs)
    robust_rows = evaluate_many(robustness_candidates(), robust_seeds, params, args.jobs)
    geometry_rows = evaluate_many(geometry_candidates(), seeds, params, args.jobs)
    friction_rows = [] if args.skip_friction else evaluate_many(friction_candidates(), seeds, params, args.jobs)
    all_rows = orientation_rows + elevation_rows + preload_rows + robust_rows + geometry_rows + friction_rows
    summary = summarize_rows(all_rows)
    friction_summary = summarize_rows(friction_rows)
    sweep = x_orientation_sweep()

    write_orientation_plot(summary, sweep, args.outdir / "x_orientation_spherical_optimization.png")
    write_robustness_plot(summary, args.outdir / "manufacturing_robustness.png")
    report = markdown_report(summary, sweep, friction_summary)
    (args.outdir / "optimization_summary.md").write_text(report + "\n")
    payload = {
        "model": "spherical_contact_manufacturing_mechanism_optimization_v2_nominal_controller",
        "controller_allocation": "nominal uncalibrated layout; plant uses the perturbed manufacturing instance",
        "fixed_layout_steering": "all-fixed layouts use yaw reference -80*y - 0.5*vy, clamped to +/-8 deg",
        "manufacturing_variation": {
            "motor_torque_tolerance": 0.05,
            "mount_angle_tolerance_deg": 1.5,
            "normal_force_tolerance": 0.15,
            "wheel_radius_tolerance": 0.01,
        },
        "seeds": list(seeds),
        "robust_seeds": list(robust_seeds),
        "summary": summary,
        "x_orientation_sweep": sweep,
        "spherical_contact_notes": spherical_contact_summary(layout_registry()["x4_omni_45deg"]),
        "raw_rows": all_rows,
    }
    (args.outdir / "optimization_metrics.json").write_text(
        json.dumps(json_ready(payload), ensure_ascii=False, indent=2) + "\n"
    )
    print(report)
    print(f"wrote artifacts to {args.outdir}")
    return 0 if all(row["finite"] for row in summary) else 1


if __name__ == "__main__":
    raise SystemExit(main())
