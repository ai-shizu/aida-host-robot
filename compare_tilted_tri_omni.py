#!/usr/bin/env python3
"""Generate the tilted three-omni forward-drive comparison artifacts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager

from simulate_bb8 import json_ready
from simulation.model import PhysicalParameters
from simulation.tilted_tri_omni import (
    TriOmniActuator,
    compare_tilted_tri_omni,
    simulate_tri_forward,
)

ROOT = Path(__file__).resolve().parent
DEFAULT_OUTPUT = ROOT / "simulation" / "results" / "tilted_tri_omni"


def japanese_font() -> None:
    font_path = ROOT / "fonts" / "NotoSansCJKjp-Regular.otf"
    if font_path.exists():
        font_manager.fontManager.addfont(str(font_path))
        plt.rcParams["font.family"] = font_manager.FontProperties(fname=str(font_path)).get_name()


def write_summary_plot(result: dict[str, object], path: Path) -> None:
    japanese_font()
    actuator = TriOmniActuator()
    plant = PhysicalParameters(internal_mass_kg=result["assumptions"]["tri_plant"]["internal_mass_kg"])
    run = simulate_tri_forward(plant, actuator, move_duration_s=1.5)
    capacity = result["tri_omni"]["torque_capacity"]
    diff_nm = result["production_diff"]["torque_capacity_nm"]
    liquid_mnm = result["liquid_ballast"]["max_static_torque_mnm"]

    fig, axes = plt.subplots(1, 3, figsize=(11.5, 3.5), constrained_layout=True)

    axes[0].plot(run.time_s, run.reference_xz_m[:, 0] * 1000.0, "--", color="#777777", label="参照")
    axes[0].plot(run.time_s, run.state[:, 0] * 1000.0, color="#5364df", label="3輪シミュレーション")
    axes[0].set_title("100mm直進応答")
    axes[0].set_xlabel("s")
    axes[0].set_ylabel("mm")
    axes[0].legend()
    axes[0].grid(alpha=0.25)

    for wheel_index in range(3):
        axes[1].plot(
            run.time_s,
            run.motor_torques_nm[:, wheel_index] * 1000.0,
            label=f"wheel {wheel_index}",
        )
    axes[1].axhline(34.3, color="#cc4444", linestyle="--", linewidth=1.0, label="N20定格")
    axes[1].set_title("直進時のモータートルク")
    axes[1].set_xlabel("s")
    axes[1].set_ylabel("mN·m")
    axes[1].legend()
    axes[1].grid(alpha=0.25)

    labels = ["3輪 最小方向", "3輪 最大方向", "2輪差速", "液体バラスト静的上限"]
    values = [capacity["min_nm"] * 1000.0, capacity["max_nm"] * 1000.0, diff_nm * 1000.0, liquid_mnm]
    colors = ["#5364df", "#8a96ff", "#317cff", "#169dad"]
    axes[2].bar(np.arange(len(values)), values, color=colors)
    axes[2].axhline(30.0, color="#cc4444", linestyle="--", linewidth=1.0)
    axes[2].text(3.1, 31.0, "安全運用30mN·m", color="#cc4444", va="bottom", fontsize=8)
    axes[2].set_xticks(np.arange(len(values)), labels, rotation=18, ha="right")
    axes[2].set_title("球心まわりトルク能力")
    axes[2].set_ylabel("mN·m")
    axes[2].grid(axis="y", alpha=0.25)

    fig.savefig(path, dpi=180)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)

    result = compare_tilted_tri_omni()
    write_summary_plot(result, args.outdir / "tilted_tri_omni_summary.png")
    output = args.outdir / "tilted_tri_omni_metrics.json"
    with output.open("w", encoding="utf-8") as file:
        json.dump(json_ready(result), file, ensure_ascii=False, indent=2)
        file.write("\n")

    capacity = result["tri_omni"]["torque_capacity"]
    metrics = result["tri_omni"]["forward_runs"]["normal_1p5s"]["metrics"]
    print(
        "tilted tri omni: "
        f"forward capacity {capacity['min_nm'] * 1000.0:.1f}-{capacity['max_nm'] * 1000.0:.1f} mN·m, "
        f"diff {result['production_diff']['torque_capacity_nm'] * 1000.0:.1f} mN·m, "
        f"100mm final error {metrics['final_position_error_mm']:.2f}mm, "
        f"motor use {metrics['motor_rated_utilization'] * 100.0:.1f}%"
    )
    print(f"wrote artifacts to {args.outdir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
