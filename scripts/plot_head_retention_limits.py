#!/usr/bin/env python3
"""Plot head-retention screen, validation, and static magnetic-coupling artifacts."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import numpy as np


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def plot_screen(screen: dict[str, Any], output: Path) -> None:
    rows = screen["design_summaries"]
    mass = np.asarray([1000.0 * row["mechanism"]["head_mass_kg"] for row in rows])
    normal = np.asarray([row["mechanism"]["magnet_force_scale"] for row in rows])
    lateral = np.asarray([row["mechanism"]["magnet_lateral_force_scale"] for row in rows])
    effective_lateral = normal * lateral
    practical = np.asarray([row["practical_retention_rate"] for row in rows])
    hard = np.asarray([row["by_environment"]["hard_narrow_contact"]["retention_rate"] for row in rows])
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5), constrained_layout=True)
    for ax, values, title in (
        (axes[0], practical, "nominal + high-rolling retention"),
        (axes[1], hard, "hard narrow stress retention"),
    ):
        scatter = ax.scatter(mass, effective_lateral, c=values, vmin=0.0, vmax=1.0, cmap="viridis", s=28 + 28 * normal)
        ax.scatter([58.0], [1.0], facecolors="none", edgecolors="red", linewidths=1.5, s=90, label="current 58 g / scale 1")
        ax.set_xlabel("head mass [g]")
        ax.set_ylabel("normal scale x lateral scale")
        ax.set_title(title)
        ax.grid(alpha=0.25)
        fig.colorbar(scatter, ax=ax, label="retention rate")
    axes[0].legend(loc="lower left", fontsize=8)
    fig.savefig(output, dpi=180)
    plt.close(fig)


def plot_static(static: dict[str, Any], output: Path) -> None:
    fig, axes = plt.subplots(1, 2, figsize=(11, 4.5), constrained_layout=True)
    for key, label in (("b15x3", "φ15×3"), ("a20x5", "φ20×5")):
        for direction, style in (("x_along_magnet_row", "-o"), ("y_across_magnet_row", "-s")):
            rows = static["curves"][key]["polarity"]["same"][direction]
            offsets = np.asarray([1000.0 * row["offset_m"] for row in rows])
            normal = np.asarray([row["attractive_normal_force_n"] for row in rows])
            restoring = np.asarray([-(row["force_x_n"] if direction.startswith("x") else row["force_y_n"]) for row in rows])
            axes[0].plot(offsets, normal, style, label=f"{label} {'x' if direction.startswith('x') else 'y'}")
            axes[1].plot(offsets, restoring, style, label=f"{label} {'x' if direction.startswith('x') else 'y'}")
    axes[0].set_title("attractive normal force")
    axes[1].set_title("lateral restoring force")
    for ax in axes:
        ax.set_xlabel("lateral offset [mm]")
        ax.set_ylabel("force [N]")
        ax.grid(alpha=0.25)
        ax.legend(fontsize=8)
    fig.savefig(output, dpi=180)
    plt.close(fig)


def plot_validation(validation: dict[str, Any], output: Path) -> None:
    rows = validation["mechanism_comparison"]
    labels = []
    for row in rows:
        mech = row["mechanism"]
        labels.append(f"{1000.0 * mech['head_mass_kg']:.0f}g\nN{mech['magnet_force_scale']:.1f} L{mech['magnet_lateral_force_scale']:.1f}")
    x = np.arange(len(rows))
    width = 0.35
    fig, ax = plt.subplots(figsize=(max(7.0, 1.2 * len(rows)), 4.5), constrained_layout=True)
    mean = [row["mean_retention_rate"] for row in rows]
    smooth = [row["smooth_mean_retention_rate"] if row["smooth_mean_retention_rate"] is not None else np.nan for row in rows]
    ax.bar(x - width / 2, mean, width, label="all conditions")
    ax.bar(x + width / 2, smooth, width, label="T4 smooth subset")
    ax.set_xticks(x, labels)
    ax.set_ylim(0.0, 1.05)
    ax.set_ylabel("retention rate")
    ax.set_title("selected-point validation")
    ax.grid(axis="y", alpha=0.25)
    ax.legend()
    fig.savefig(output, dpi=180)
    plt.close(fig)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--screen-json", type=Path, default=None)
    parser.add_argument("--static-json", type=Path, default=None)
    parser.add_argument("--validation-json", type=Path, default=None)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    outputs = []
    if args.screen_json is not None:
        path = args.output_dir / "head_retention_screen_scatter.png"
        plot_screen(load_json(args.screen_json), path)
        outputs.append(str(path))
    if args.static_json is not None:
        path = args.output_dir / "magnetic_head_coupling_curves.png"
        plot_static(load_json(args.static_json), path)
        outputs.append(str(path))
    if args.validation_json is not None:
        path = args.output_dir / "head_retention_validation_rates.png"
        plot_validation(load_json(args.validation_json), path)
        outputs.append(str(path))
    print(json.dumps({"outputs": outputs}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
