#!/usr/bin/env python3
"""Generate the two-wheel differential-cart stability comparison artifacts."""

from __future__ import annotations

import argparse
import json
import math
import os
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, replace
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager

from simulate_bb8 import json_ready
from simulation.diff_drive_stability import (
    COMBINED_SCENARIO,
    MEASURES,
    SCENARIOS,
    TRANSLATION_SCENARIO,
    CaseSpec,
    StabilityParameters,
    campaign_cases,
    evaluate_run,
    relative_to_baseline,
    simulate_stability_case,
    summarize_case,
    with_measures,
)

ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT = ROOT / "simulation" / "results" / "diff_drive_stability"


def japanese_font() -> None:
    font_path = ROOT / "fonts" / "NotoSansCJKjp-Regular.otf"
    if font_path.exists():
        font_manager.fontManager.addfont(str(font_path))
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=str(font_path)).get_name()


def _case_worker(payload: tuple[CaseSpec, tuple[int, ...]]) -> dict[str, object]:
    case, seeds = payload
    return summarize_case(case, seeds=seeds)


def _low_cg_sensitivity_worker(payload: tuple[str, StabilityParameters, tuple[int, ...]]) -> dict[str, object]:
    label, params, seeds = payload
    rows = [
        evaluate_run(
            simulate_stability_case(params, scenario=TRANSLATION_SCENARIO, seed=seed),
            params,
        )
        for seed in seeds
    ]
    return {
        "label": label,
        "com_offset_m": params.com_offset_m,
        "internal_inertia_kgm2": params.internal_inertia_kgm2,
        "internal_mass_kg": params.internal_mass_kg,
        "max_tilt_deg_median": float(np.median([row.max_tilt_deg for row in rows])),
        "max_tilt_rate_deg_s_median": float(np.median([row.max_tilt_rate_deg_s for row in rows])),
        "rms_tilt_rate_deg_s_median": float(np.median([row.rms_tilt_rate_deg_s for row in rows])),
        "max_planar_head_offset_mm_median": float(np.median([row.max_planar_head_before_detach_mm for row in rows])),
    }


def run_low_cg_sensitivity(seeds: tuple[int, ...], jobs: int) -> list[dict[str, object]]:
    base = StabilityParameters()
    variants = [
        ("ベースライン", base),
        ("重心だけ41mm", replace(base, com_offset_m=0.041)),
        ("分散配置だけ", replace(base, internal_inertia_kgm2=0.00135)),
        ("両方（低重心策）", with_measures(base, ("low_cg",))),
    ]
    payloads = [(label, params, seeds) for label, params in variants]
    if jobs <= 1:
        return [_low_cg_sensitivity_worker(payload) for payload in payloads]
    with ProcessPoolExecutor(max_workers=jobs) as executor:
        return list(executor.map(_low_cg_sensitivity_worker, payloads, chunksize=1))


def _alignment_sensitivity_worker(payload: tuple[float, tuple[int, ...]]) -> dict[str, object]:
    residual, seeds = payload
    params = replace(StabilityParameters(), magnet_yaw_residual_alignment=residual)
    rows = [
        evaluate_run(
            simulate_stability_case(params, scenario=COMBINED_SCENARIO, seed=seed),
            params,
        )
        for seed in seeds
    ]
    return {
        "magnet_yaw_residual_alignment": residual,
        "head_detach_seed_count": int(sum(row.head_detach_count > 0 for row in rows)),
        "head_detach_total_events": int(sum(row.head_detach_count for row in rows)),
        "max_head_effective_before_detach_mm_median": float(
            np.median([row.max_head_effective_before_detach_mm for row in rows])
        ),
    }


def run_alignment_sensitivity(seeds: tuple[int, ...], jobs: int) -> list[dict[str, object]]:
    residuals = (0.0, 0.05, 0.10, 0.15, 0.20)
    payloads = [(residual, seeds) for residual in residuals]
    if jobs <= 1:
        return [_alignment_sensitivity_worker(payload) for payload in payloads]
    with ProcessPoolExecutor(max_workers=jobs) as executor:
        return list(executor.map(_alignment_sensitivity_worker, payloads, chunksize=1))


def _yaw_servo_feedback_sensitivity_worker(payload: tuple[str, float, tuple[int, ...]]) -> dict[str, object]:
    feedback, initial_yaw_deg, seeds = payload
    params = with_measures(
        replace(
            StabilityParameters(),
            yaw_servo_feedback=feedback,
            yaw_servo_angle_limit_rad=math.radians(180.0),
            initial_head_yaw_rad=math.radians(initial_yaw_deg),
        ),
        ("mast_yaw_servo",),
    )
    rows = [
        evaluate_run(
            simulate_stability_case(params, scenario=COMBINED_SCENARIO, seed=seed),
            params,
        )
        for seed in seeds
    ]
    return {
        "yaw_servo_feedback": feedback,
        "initial_head_yaw_error_deg": initial_yaw_deg,
        "head_detach_seed_count": int(sum(row.head_detach_count > 0 for row in rows)),
        "final_abs_yaw_error_deg_median": float(np.median([row.final_abs_yaw_error_deg for row in rows])),
        "final_window_rms_yaw_error_deg_median": float(
            np.median([row.final_window_rms_yaw_error_deg for row in rows])
        ),
        "max_head_effective_before_detach_mm_median": float(
            np.median([row.max_head_effective_before_detach_mm for row in rows])
        ),
        "max_head_effective_before_detach_mm_min": float(
            min(row.max_head_effective_before_detach_mm for row in rows)
        ),
        "max_head_effective_before_detach_mm_max": float(
            max(row.max_head_effective_before_detach_mm for row in rows)
        ),
    }


def run_yaw_servo_feedback_sensitivity(seeds: tuple[int, ...], jobs: int) -> list[dict[str, object]]:
    payloads = [
        (feedback, initial_yaw_deg, seeds)
        for feedback in ("open_loop_chassis", "ideal_head")
        for initial_yaw_deg in (-15.0, -5.0, 0.0, 5.0, 15.0, 30.0, 45.0, 60.0)
    ]
    if jobs <= 1:
        return [_yaw_servo_feedback_sensitivity_worker(payload) for payload in payloads]
    with ProcessPoolExecutor(max_workers=jobs) as executor:
        return list(executor.map(_yaw_servo_feedback_sensitivity_worker, payloads, chunksize=1))


def _servo_rate_sensitivity_worker(payload: tuple[float, tuple[int, ...]]) -> dict[str, object]:
    rate_limit, seeds = payload
    params = with_measures(
        replace(
            StabilityParameters(),
            yaw_servo_rate_limit_rad_s=rate_limit,
            yaw_servo_angle_limit_rad=math.radians(90.0),
        ),
        ("mast_yaw_servo",),
    )
    rows = [
        evaluate_run(
            simulate_stability_case(params, scenario=COMBINED_SCENARIO, seed=seed),
            params,
        )
        for seed in seeds
    ]
    return {
        "yaw_servo_rate_limit_rad_s": rate_limit,
        "head_detach_seed_count": int(sum(row.head_detach_count > 0 for row in rows)),
        "max_abs_yaw_error_deg_median": float(np.median([row.max_abs_yaw_error_deg for row in rows])),
        "max_abs_yaw_error_deg_min": float(min(row.max_abs_yaw_error_deg for row in rows)),
        "max_abs_yaw_error_deg_max": float(max(row.max_abs_yaw_error_deg for row in rows)),
        "final_abs_yaw_error_deg_median": float(np.median([row.final_abs_yaw_error_deg for row in rows])),
        "max_head_effective_before_detach_mm_median": float(
            np.median([row.max_head_effective_before_detach_mm for row in rows])
        ),
    }


def run_servo_rate_sensitivity(seeds: tuple[int, ...], jobs: int) -> list[dict[str, object]]:
    payloads = [(rate_limit, seeds) for rate_limit in (2.0, 3.0, 5.0, 9.52)]
    if jobs <= 1:
        return [_servo_rate_sensitivity_worker(payload) for payload in payloads]
    with ProcessPoolExecutor(max_workers=jobs) as executor:
        return list(executor.map(_servo_rate_sensitivity_worker, payloads, chunksize=1))


def _servo_angle_sensitivity_worker(payload: tuple[float, tuple[int, ...]]) -> dict[str, object]:
    angle_limit_deg, seeds = payload
    params = with_measures(
        replace(StabilityParameters(), yaw_servo_angle_limit_rad=math.radians(angle_limit_deg)),
        ("mast_yaw_servo",),
    )
    rows = [
        evaluate_run(
            simulate_stability_case(params, scenario=COMBINED_SCENARIO, seed=seed),
            params,
        )
        for seed in seeds
    ]
    return {
        "yaw_servo_angle_limit_deg": angle_limit_deg,
        "head_detach_seed_count": int(sum(row.head_detach_count > 0 for row in rows)),
        "max_abs_yaw_error_deg_median": float(np.median([row.max_abs_yaw_error_deg for row in rows])),
        "final_abs_yaw_error_deg_median": float(np.median([row.final_abs_yaw_error_deg for row in rows])),
        "max_head_effective_before_detach_mm_median": float(
            np.median([row.max_head_effective_before_detach_mm for row in rows])
        ),
        "max_head_effective_before_detach_mm_min": float(
            min(row.max_head_effective_before_detach_mm for row in rows)
        ),
        "max_head_effective_before_detach_mm_max": float(
            max(row.max_head_effective_before_detach_mm for row in rows)
        ),
    }


def run_servo_angle_sensitivity(seeds: tuple[int, ...], jobs: int) -> list[dict[str, object]]:
    payloads = [(angle_limit_deg, seeds) for angle_limit_deg in (0.0, 5.0, 10.0, 15.0, 20.0, 25.0, 30.0, 45.0, 60.0, 90.0)]
    if jobs <= 1:
        return [_servo_angle_sensitivity_worker(payload) for payload in payloads]
    with ProcessPoolExecutor(max_workers=jobs) as executor:
        return list(executor.map(_servo_angle_sensitivity_worker, payloads, chunksize=1))


def run_parallel_campaign(seeds: tuple[int, ...], jobs: int) -> dict[str, object]:
    cases = campaign_cases()
    if jobs <= 1:
        rows = [summarize_case(case, seeds=seeds) for case in cases]
    else:
        with ProcessPoolExecutor(max_workers=jobs) as executor:
            rows = list(executor.map(_case_worker, [(case, seeds) for case in cases], chunksize=1))
    rows = relative_to_baseline(rows)
    return {
        "model": "reduced_order_two_wheel_diff_drive_screening_v1",
        "seed_count": len(seeds),
        "seeds_per_case": list(seeds),
        "scenarios": [asdict(scenario) for scenario in SCENARIOS],
        "measures": {
            key: {"label": spec.label, "rationale": spec.rationale}
            for key, spec in MEASURES.items()
        },
        "cases": rows,
        "low_cg_sensitivity": run_low_cg_sensitivity(seeds, jobs),
        "magnet_alignment_sensitivity": run_alignment_sensitivity(seeds, jobs),
        "yaw_servo_feedback_sensitivity": run_yaw_servo_feedback_sensitivity(seeds, jobs),
        "servo_rate_sensitivity": run_servo_rate_sensitivity(seeds, jobs),
        "servo_angle_sensitivity": run_servo_angle_sensitivity(seeds, jobs),
    }


def write_summary_plot(result: dict[str, object], path: Path) -> None:
    japanese_font()
    cases = result["cases"]
    selected_keys = [
        "baseline",
        "single_low_cg",
        "single_passive_casters",
        "single_spring_preload",
        "single_s_curve",
        "single_imu_sway_damping",
        "single_mast_yaw_servo",
        "single_low_yaw_friction_support",
        "combo_mechanical",
        "combo_control",
        "combo_all_core",
        "combo_all_plus_extras",
    ]
    rows = [next(case for case in cases if case["key"] == key) for key in selected_keys]
    labels = [
        "base",
        "低重心",
        "キャスター",
        "プリロード",
        "S字",
        "IMU減衰",
        "ヨーサーボ",
        "低摩擦支点",
        "機械3策",
        "制御3策",
        "6策",
        "6+追加",
    ]
    sway = [row["summary"]["translation"]["max_tilt_rate_deg_s"]["median"] for row in rows]
    sway_err = [
        [
            row["summary"]["translation"]["max_tilt_rate_deg_s"]["median"]
            - row["summary"]["translation"]["max_tilt_rate_deg_s"]["min"]
            for row in rows
        ],
        [
            row["summary"]["translation"]["max_tilt_rate_deg_s"]["max"]
            - row["summary"]["translation"]["max_tilt_rate_deg_s"]["median"]
            for row in rows
        ],
    ]
    planar_head = [row["summary"]["translation"]["max_planar_head_before_detach_mm"]["median"] for row in rows]
    yaw_head = [row["summary"]["combined"]["max_head_effective_before_detach_mm"]["median"] for row in rows]
    tilt = [row["summary"]["translation"]["max_tilt_deg"]["median"] for row in rows]

    x = np.arange(len(rows))
    fig, axes = plt.subplots(1, 3, figsize=(14, 4.2), constrained_layout=True)

    colors = ["#777777"] + ["#5364df"] * 7 + ["#169dad", "#7a52cc", "#189a54", "#c77d1e"]
    axes[0].bar(x, sway, yerr=sway_err, color=colors, capsize=3)
    axes[0].set_title("最大スウェー速度（小さいほど良い）")
    axes[0].set_ylabel("deg/s")
    axes[0].set_xticks(x, labels, rotation=35, ha="right")
    axes[0].grid(axis="y", alpha=0.25)

    axes[1].bar(x - 0.18, planar_head, width=0.36, label="直進+段差の横ずれ", color="#5364df")
    axes[1].bar(x + 0.18, yaw_head, width=0.36, label="ヨー後直進の実効ずれ", color="#e5a13d")
    axes[1].axhline(20.625, color="#cc4444", linestyle="--", linewidth=1.0, label="φ15標準の離脱判定")
    axes[1].set_ylim(0.0, 26.0)
    axes[1].set_title("頭部ずれ（小さいほど良い）")
    axes[1].set_ylabel("mm")
    axes[1].set_xticks(x, labels, rotation=35, ha="right")
    axes[1].legend(fontsize=8)
    axes[1].grid(axis="y", alpha=0.25)

    axes[2].bar(x, tilt, color=colors)
    axes[2].set_title("最大傾き（参考）")
    axes[2].set_ylabel("deg")
    axes[2].set_xticks(x, labels, rotation=35, ha="right")
    axes[2].grid(axis="y", alpha=0.25)

    fig.savefig(path, dpi=180)
    plt.close(fig)


def markdown_table(result: dict[str, object]) -> str:
    seed_count = int(result["seed_count"])
    lines = [
        "| case | 最大スウェー速度 deg/s | 最大傾き deg | 直進頭部ずれ mm | ヨー後直進ずれ mm | 離脱seed |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for row in result["cases"]:
        summary = row["summary"]
        lines.append(
            "| {label} | {sway:.1f} | {tilt:.1f} | {planar:.2f} | {yaw:.2f} | {detach}/{seed_count} |".format(
                label=row["label"],
                sway=summary["translation"]["max_tilt_rate_deg_s"]["median"],
                tilt=summary["translation"]["max_tilt_deg"]["median"],
                planar=summary["translation"]["max_planar_head_before_detach_mm"]["median"],
                yaw=summary["combined"]["max_head_effective_before_detach_mm"]["median"],
                detach=summary["head_detach_seed_count"],
                seed_count=seed_count,
            )
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2, 3, 4])
    parser.add_argument("--jobs", type=int, default=min(4, os.cpu_count() or 1))
    args = parser.parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)

    seeds = tuple(int(seed) for seed in args.seeds)
    result = run_parallel_campaign(seeds, args.jobs)
    write_summary_plot(result, args.outdir / "diff_drive_stability_summary.png")
    metrics_path = args.outdir / "diff_drive_stability_metrics.json"
    metrics_path.write_text(json.dumps(json_ready(result), ensure_ascii=False, indent=2) + "\n")
    (args.outdir / "diff_drive_stability_table.md").write_text(markdown_table(result))

    baseline = next(row for row in result["cases"] if row["key"] == "baseline")
    best = next(row for row in result["cases"] if row["key"] == "combo_all_core")
    print(
        "diff-drive stability: "
        f"sway {baseline['summary']['translation']['max_tilt_rate_deg_s']['median']:.1f} -> "
        f"{best['summary']['translation']['max_tilt_rate_deg_s']['median']:.1f} deg/s, "
        f"combined head offset {baseline['summary']['combined']['max_head_effective_before_detach_mm']['median']:.1f} -> "
        f"{best['summary']['combined']['max_head_effective_before_detach_mm']['median']:.1f} mm"
    )
    print(f"wrote artifacts to {args.outdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
