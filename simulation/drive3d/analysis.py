"""Metrics serialization and plots for the 3D AIDA drive simulation."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import numpy as np

from .config import Drive3DParameters
from .runtime import Drive3DLog


def serializable_metrics(metrics: dict[str, object]) -> dict[str, object]:
    return {
        key: (value.item() if isinstance(value, np.generic) else value)
        for key, value in metrics.items()
    }


def save_run(
    output_dir: Path,
    log: Drive3DLog,
    metrics: dict[str, object],
    params: Drive3DParameters,
    *,
    xml: str,
    name: str = "baseline",
) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    arrays = log.arrays()
    npz_path = output_dir / f"{name}_trajectory.npz"
    json_path = output_dir / f"{name}_metrics.json"
    xml_path = output_dir / f"{name}_model.xml"
    plot_path = output_dir / f"{name}_timeseries.png"
    np.savez_compressed(npz_path, **arrays)
    payload = {
        "metrics": serializable_metrics(metrics),
        "parameters": asdict(params),
    }
    json_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    xml_path.write_text(xml)
    plot_timeseries(arrays, metrics, plot_path)
    return {"npz": npz_path, "json": json_path, "xml": xml_path, "plot": plot_path}


def plot_timeseries(arrays: dict[str, np.ndarray], metrics: dict[str, object], output_path: Path) -> None:
    t = arrays["time_s"]
    shell = arrays["shell_xyz_m"]
    roll_pitch = arrays["roll_pitch_rad"]
    duty = arrays["motor_duty"]
    wheel = arrays["wheel_speed_rad_s"]
    head_lateral = arrays["head_lateral_m"] * 1000.0
    magnet = arrays["magnet_force_n"]

    fig, axes = plt.subplots(5, 1, figsize=(10, 12), sharex=True)
    fig.suptitle("AIDA 3D BB-8 drive closed-loop simulation")

    axes[0].plot(t, shell[:, 0] * 1000, label="x")
    axes[0].plot(t, shell[:, 1] * 1000, label="y")
    axes[0].set_ylabel("shell position [mm]")
    axes[0].legend(ncol=2)

    axes[1].plot(t, np.rad2deg(roll_pitch[:, 0]), label="roll")
    axes[1].plot(t, np.rad2deg(roll_pitch[:, 1]), label="pitch")
    axes[1].plot(t, np.rad2deg(np.linalg.norm(roll_pitch, axis=1)), label="total", linewidth=1.8)
    axes[1].set_ylabel("chassis tilt [deg]")
    axes[1].legend(ncol=3)

    for index in range(4):
        axes[2].plot(t, wheel[:, index], label=f"wheel {index}")
    axes[2].set_ylabel("encoder speed [rad/s]")
    axes[2].legend(ncol=4)

    for index in range(4):
        axes[3].plot(t, duty[:, index], label=f"wheel {index}")
    axes[3].set_ylabel("motor duty")
    axes[3].set_ylim(-1.05, 1.05)
    axes[3].legend(ncol=4)

    axes[4].plot(t, head_lateral, color="#9467bd", label="head lateral offset")
    axes[4].set_ylabel("head offset [mm]")
    axes[4].set_xlabel("time [s]")
    ax2 = axes[4].twinx()
    ax2.plot(t, magnet, color="#2ca02c", alpha=0.7, label="magnet force")
    ax2.set_ylabel("magnet force [N]")
    lines = axes[4].get_lines() + ax2.get_lines()
    axes[4].legend(lines, [line.get_label() for line in lines], loc="upper right")

    summary = (
        f"max tilt {float(metrics.get('max_tilt_deg', 0.0)):.1f} deg / "
        f"max head offset {float(metrics.get('max_head_lateral_mm', 0.0)):.1f} mm / "
        f"detaches {int(metrics.get('head_detach_count', 0))}"
    )
    fig.text(0.5, 0.955, summary, ha="center")
    for ax in axes:
        ax.grid(True, alpha=0.3)
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(output_path, dpi=170)
    plt.close(fig)


def write_sweep_summary(rows: list[dict[str, object]], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(rows, indent=2, ensure_ascii=False) + "\n")
