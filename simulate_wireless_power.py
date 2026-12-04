#!/usr/bin/env python3
"""Run the AIDA head wireless-power simulations and regenerate their artifacts."""

from __future__ import annotations

import argparse
import json
import math
import os
from dataclasses import asdict
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib import font_manager
from matplotlib.colors import LogNorm
from matplotlib.patches import Rectangle

from simulation.wireless_power import (
    NDFEB_CONDUCTIVITY_S_PER_M,
    AxiGrid,
    capacitive_link_capacitance,
    capacitive_reactive_voltage_rms,
    combined_magnet_field,
    evaluate_link_impedance,
    magnet_centers,
    magnet_z_regions,
    make_scenarios,
    mutual_inductance_turns,
    simulate_series_series_link,
)

FONT_REGULAR = Path("fonts/NotoSansCJKjp-Regular.otf")
FONT_BOLD = Path("fonts/NotoSansCJKjp-Bold.otf")
RESULT_DIR = Path("simulation/results/wireless_power")


def setup_japanese_font() -> None:
    if FONT_REGULAR.exists():
        font_manager.fontManager.addfont(str(FONT_REGULAR))
    if FONT_BOLD.exists():
        font_manager.fontManager.addfont(str(FONT_BOLD))
    plt.rcParams["font.family"] = "Noto Sans CJK JP"
    plt.rcParams["axes.unicode_minus"] = False


def json_ready(value):
    if isinstance(value, dict):
        return {key: json_ready(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_ready(item) for item in value]
    if isinstance(value, np.ndarray):
        return json_ready(value.tolist())
    if isinstance(value, (float, np.floating)):
        scalar = float(value)
        return scalar if math.isfinite(scalar) else None
    if isinstance(value, np.integer):
        return value.item()
    if isinstance(value, complex):
        return {"real": value.real, "imag": value.imag}
    return value


def plot_geometry_static_field(scenario, path: Path) -> dict[str, float]:
    """Plot shell/coil/magnet geometry over the static magnet field magnitude."""
    x_mm = np.linspace(-45.0, 45.0, 111)
    z_mm = np.linspace(52.0, 90.0, 121)
    xx, zz = np.meshgrid(x_mm, z_mm)
    points = np.column_stack(
        [xx.ravel() * 1e-3, np.zeros(xx.size), zz.ravel() * 1e-3]
    )
    field = combined_magnet_field(
        points,
        scenario,
        radial_samples=16,
        angular_samples=24,
    )
    magnitude_mt = np.linalg.norm(field, axis=1).reshape(xx.shape) * 1e3

    # The surface-charge model is for external points.  Hide the interior of the
    # magnet rectangles, where the magnetization contribution requires a full model.
    magnet = scenario.magnet
    regions = magnet_z_regions(scenario)
    for region in regions.values():
        zmin_mm = (region[0] - magnet.thickness_m * 0.08) * 1e3
        zmax_mm = (region[1] + magnet.thickness_m * 0.08) * 1e3
        for x_sign in (-1.0, 1.0):
            center_mm = x_sign * magnet.center_radius_m * 1e3
            inside = (
                (xx >= center_mm - magnet.radius_m * 1e3)
                & (xx <= center_mm + magnet.radius_m * 1e3)
                & (zz >= zmin_mm)
                & (zz <= zmax_mm)
            )
            magnitude_mt[inside] = np.nan

    fig, ax = plt.subplots(figsize=(11.5, 5.2), constrained_layout=True)
    levels = np.logspace(0.0, 3.0, 31)
    contour = ax.contourf(
        xx,
        zz,
        magnitude_mt,
        levels=levels,
        norm=LogNorm(vmin=1.0, vmax=1000.0),
        cmap="magma",
        extend="both",
    )
    colorbar = fig.colorbar(contour, ax=ax, pad=0.02)
    colorbar.set_label("磁石が作る静磁界 |B| [mT]")

    shell = scenario.shell
    rho = np.linspace(-0.044, 0.044, 400)
    valid = np.abs(rho) < shell.inner_radius_m
    rho = rho[valid]
    ax.plot(rho * 1e3, shell.inner_z(rho) * 1e3, color="#1f77b4", lw=2.0, label="アクリル内面")
    ax.plot(rho * 1e3, shell.outer_z(rho) * 1e3, color="#08519c", lw=2.0, label="アクリル外面")

    for side, color, label in (
        ("tx", "#d62728", "送電コイル"),
        ("rx", "#ff7f0e", "受電コイル"),
    ):
        radii, z_turns = scenario.coil.turn_positions(shell, side)
        for x_sign in (-1.0, 1.0):
            ax.plot(
                x_sign * radii * 1e3,
                z_turns * 1e3,
                color=color,
                lw=4.0,
                alpha=0.85,
                solid_capstyle="round",
                label=label if x_sign == 1.0 else None,
            )
        if scenario.ferrite is not None:
            z_surface = scenario.coil.z_at_radius(shell, side, radii)
            direction = -1.0 if side == "tx" else 1.0
            for x_sign in (-1.0, 1.0):
                ax.plot(
                    x_sign * radii * 1e3,
                    (
                        z_surface
                        + direction
                        * (scenario.coil.wire_radius_m + scenario.ferrite.thickness_m / 2.0)
                    )
                    * 1e3,
                    color="#2ca02c",
                    lw=2.0,
                    alpha=0.9,
                    label="フェライト" if x_sign == 1.0 and side == "tx" else None,
                )

    for _name, (x_center, _, z_center) in magnet_centers(scenario):
        rect = Rectangle(
            (
                (x_center - magnet.radius_m) * 1e3,
                (z_center - magnet.thickness_m / 2.0) * 1e3,
            ),
            magnet.diameter_m * 1e3,
            magnet.thickness_m * 1e3,
            facecolor="#666666",
            edgecolor="black",
            linewidth=0.8,
            alpha=0.9,
        )
        ax.add_patch(rect)
    ax.axvline(0.0, color="#999999", lw=0.6, alpha=0.5)
    ax.set_xlim(-45.0, 45.0)
    ax.set_ylim(59.0, 86.0)
    ax.set_aspect("equal", adjustable="box")
    ax.set_xlabel("x [mm]")
    ax.set_ylabel("z [mm]")
    ax.set_title("Ø150×2.5mmアクリル球殻・磁石・環状コイル断面と静磁界")
    ax.legend(loc="lower left", fontsize=9)
    ax.grid(alpha=0.2)
    fig.savefig(path, dpi=180)
    plt.close(fig)

    # Worst-case static field along the x-z line of the ferrite annulus.  This
    # line passes through the magnet centers and is the conservative azimuth.
    probe_points = []
    if scenario.ferrite is not None:
        for side in ("tx", "rx"):
            radii = np.linspace(
                scenario.coil.inner_radius_m,
                scenario.coil.outer_radius_m,
                13,
            )
            z_surface = scenario.coil.z_at_radius(shell, side, radii)
            direction = -1.0 if side == "tx" else 1.0
            for radius, zpos in zip(radii, z_surface, strict=True):
                probe_points.append(
                    [
                        radius,
                        0.0,
                        zpos
                        + direction
                        * (scenario.coil.wire_radius_m + scenario.ferrite.thickness_m / 2.0),
                    ]
                )
    probe_field = combined_magnet_field(
        np.asarray(probe_points),
        scenario,
        radial_samples=16,
        angular_samples=24,
    )
    probe_magnitude = np.linalg.norm(probe_field, axis=1)
    return {
        "ferrite_static_field_max_mt": float(probe_magnitude.max() * 1e3),
        "ferrite_static_field_mean_mt": float(probe_magnitude.mean() * 1e3),
    }


def evaluate_scenarios(grid: AxiGrid, scenarios, frequency_hz: float):
    impedances = {}
    circuits = {}
    for key, scenario in scenarios.items():
        impedance = evaluate_link_impedance(grid, scenario, frequency_hz)
        circuit = simulate_series_series_link(
            impedance,
            frequency_hz,
            output_power_dc_w=2.0,
            output_voltage_v=5.0,
            tuning_frequency_hz=frequency_hz,
        )
        impedances[key] = impedance
        circuits[key] = circuit
    return impedances, circuits


def plot_scenario_summary(scenarios, impedances, circuits, path: Path) -> None:
    keys = list(scenarios)
    labels = [
        scenarios[key].name.replace("曲面コイル", "曲面\nコイル").replace("平面コイル", "平面\nコイル")
        for key in keys
    ]
    input_power = [circuits[key].input_power_w for key in keys]
    efficiency = [100.0 * circuits[key].efficiency for key in keys]
    eddy = [circuits[key].magnet_eddy_loss_w_estimate for key in keys]
    coupling = [impedances[key].coupling_coefficient for key in keys]

    x = np.arange(len(keys))
    fig, axes = plt.subplots(1, 3, figsize=(13.0, 4.4), constrained_layout=True)
    axes[0].bar(x, input_power, color="#3182bd")
    axes[0].set_title("2W受電に必要な球側入力")
    axes[0].set_ylabel("入力電力 [W]")
    axes[0].set_ylim(0.0, max(input_power) * 1.25)
    for pos, value in zip(x, input_power, strict=True):
        axes[0].text(pos, value + 0.08, f"{value:.2f}", ha="center", fontsize=9)

    axes[1].bar(x, efficiency, color="#31a354")
    axes[1].set_title("給電効率（整流0.88込み）")
    axes[1].set_ylabel("効率 [%]")
    axes[1].set_ylim(0.0, 100.0)
    for pos, value in zip(x, efficiency, strict=True):
        axes[1].text(pos, value + 2.0, f"{value:.0f}%", ha="center", fontsize=9)

    axes[2].bar(x - 0.18, eddy, width=0.36, color="#de2d26", label="磁石渦電流")
    axes[2].bar(x + 0.18, coupling, width=0.36, color="#756bb1", label="結合係数k")
    axes[2].set_title("磁石発熱と結合")
    axes[2].set_ylabel("W / 係数")
    axes[2].set_ylim(0.0, max(max(eddy) * 1.25, 0.8))
    axes[2].legend(fontsize=8)
    for pos, value in zip(x, eddy, strict=True):
        axes[2].text(pos - 0.18, value + 0.025, f"{value:.2f}", ha="center", fontsize=8)

    for ax in axes:
        ax.set_xticks(x)
        ax.set_xticklabels(labels, rotation=18, ha="right", fontsize=9)
        ax.grid(axis="y", alpha=0.25)
    fig.suptitle("頭部無線給電シナリオ比較（110kHz・5V・2W出力）", fontsize=14)
    fig.savefig(path, dpi=180)
    plt.close(fig)


def misalignment_sweep(scenarios, impedances, frequency_hz: float):
    offsets_mm = np.array([0.0, 2.0, 5.0, 10.0, 15.0])
    rows = {}
    for key, scenario in scenarios.items():
        tx_turns = scenario.coil.turn_positions(scenario.shell, "tx")
        rx_turns = scenario.coil.turn_positions(scenario.shell, "rx")
        aligned = mutual_inductance_turns(tx_turns, rx_turns, lateral_offset_m=0.0)
        entries = []
        for offset_mm in offsets_mm:
            if offset_mm == 0.0:
                ratio = 1.0
            else:
                mutual = mutual_inductance_turns(
                    tx_turns,
                    rx_turns,
                    lateral_offset_m=offset_mm * 1e-3,
                    angular_samples=96,
                )
                ratio = mutual / aligned
            circuit = simulate_series_series_link(
                impedances[key],
                frequency_hz,
                output_power_dc_w=2.0,
                output_voltage_v=5.0,
                tuning_frequency_hz=frequency_hz,
                mutual_scale=ratio,
            )
            entries.append(
                {
                    "offset_mm": float(offset_mm),
                    "mutual_ratio": float(ratio),
                    "circuit": circuit,
                }
            )
        rows[key] = entries
    return rows


def plot_misalignment(scenarios, rows, recommended_key: str, path: Path) -> None:
    fig, axes = plt.subplots(1, 3, figsize=(13.0, 4.2), constrained_layout=True)
    for key, entries in rows.items():
        offsets = [entry["offset_mm"] for entry in entries]
        ratios = [entry["mutual_ratio"] for entry in entries]
        axes[0].plot(offsets, ratios, marker="o", label=scenarios[key].name)
    axes[0].set_title("横ずれによる相互インダクタンス")
    axes[0].set_xlabel("横ずれ [mm]")
    axes[0].set_ylabel("M / M(0)")
    axes[0].set_ylim(0.0, 1.05)
    axes[0].grid(alpha=0.25)
    axes[0].legend(fontsize=8)

    recommended = rows[recommended_key]
    offsets = [entry["offset_mm"] for entry in recommended]
    input_power = [entry["circuit"].input_power_w for entry in recommended]
    efficiency = [100.0 * entry["circuit"].efficiency for entry in recommended]
    voltage = [entry["circuit"].inverter_voltage_rms_v for entry in recommended]
    current = [entry["circuit"].inverter_current_rms_a for entry in recommended]

    axes[1].plot(offsets, input_power, marker="o", color="#3182bd", label="入力電力")
    axes[1].set_ylabel("入力電力 [W]", color="#3182bd")
    axes[1].tick_params(axis="y", labelcolor="#3182bd")
    ax2 = axes[1].twinx()
    ax2.plot(offsets, efficiency, marker="s", color="#31a354", label="効率")
    ax2.set_ylabel("効率 [%]", color="#31a354")
    ax2.tick_params(axis="y", labelcolor="#31a354")
    ax2.set_ylim(0.0, 100.0)
    axes[1].set_title("推奨案の電力・効率")
    axes[1].set_xlabel("横ずれ [mm]")
    axes[1].grid(alpha=0.25)

    axes[2].plot(offsets, voltage, marker="o", color="#756bb1", label="電圧")
    axes[2].set_ylabel("インバータ電圧 RMS [V]", color="#756bb1")
    axes[2].tick_params(axis="y", labelcolor="#756bb1")
    ax3 = axes[2].twinx()
    ax3.plot(offsets, current, marker="s", color="#de2d26", label="電流")
    ax3.set_ylabel("インバータ電流 RMS [A]", color="#de2d26")
    ax3.tick_params(axis="y", labelcolor="#de2d26")
    axes[2].set_title("推奨案のインバータ動作点")
    axes[2].set_xlabel("横ずれ [mm]")
    axes[2].grid(alpha=0.25)

    fig.suptitle("頭部横ずれ耐性（5V・2W出力、フィラメント近似でMを換算）", fontsize=14)
    fig.savefig(path, dpi=180)
    plt.close(fig)


def frequency_sweep(grid: AxiGrid, scenario, frequencies_hz):
    rows = []
    for frequency in frequencies_hz:
        impedance = evaluate_link_impedance(grid, scenario, frequency)
        circuit = simulate_series_series_link(
            impedance,
            frequency,
            output_power_dc_w=2.0,
            output_voltage_v=5.0,
            tuning_frequency_hz=frequency,
        )
        rows.append(
            {
                "frequency_hz": float(frequency),
                "impedance": impedance,
                "circuit": circuit,
            }
        )
    return rows


def plot_frequency(rows, path: Path) -> None:
    frequencies = np.array([row["frequency_hz"] / 1e3 for row in rows])
    efficiency = np.array([100.0 * row["circuit"].efficiency for row in rows])
    input_power = np.array([row["circuit"].input_power_w for row in rows])
    voltage = np.array([row["circuit"].inverter_voltage_rms_v for row in rows])
    current = np.array([row["circuit"].inverter_current_rms_a for row in rows])
    eddy = np.array([row["circuit"].magnet_eddy_loss_w_estimate for row in rows])
    magnetic = np.array([row["circuit"].magnetic_loss_w for row in rows])

    fig, axes = plt.subplots(1, 3, figsize=(13.0, 4.2), constrained_layout=True)
    for ax in axes:
        ax.axvspan(110.0, 205.0, color="#c7e9c0", alpha=0.35, label="Qi 110–205kHz")
        ax.set_xlabel("周波数 [kHz]")
        ax.grid(alpha=0.25)

    axes[0].plot(frequencies, efficiency, marker="o", color="#31a354", label="効率")
    axes[0].set_ylabel("効率 [%]", color="#31a354")
    axes[0].tick_params(axis="y", labelcolor="#31a354")
    axes[0].set_ylim(0.0, 100.0)
    ax2 = axes[0].twinx()
    ax2.plot(frequencies, input_power, marker="s", color="#3182bd", label="入力")
    ax2.set_ylabel("入力電力 [W]", color="#3182bd")
    ax2.tick_params(axis="y", labelcolor="#3182bd")
    axes[0].set_title("効率と入力電力")

    axes[1].plot(frequencies, voltage, marker="o", color="#756bb1")
    axes[1].set_ylabel("インバータ電圧 RMS [V]", color="#756bb1")
    axes[1].tick_params(axis="y", labelcolor="#756bb1")
    ax3 = axes[1].twinx()
    ax3.plot(frequencies, current, marker="s", color="#de2d26")
    ax3.set_ylabel("電流 RMS [A]", color="#de2d26")
    ax3.tick_params(axis="y", labelcolor="#de2d26")
    axes[1].set_title("インバータ動作点")

    axes[2].plot(frequencies, eddy, marker="o", color="#de2d26", label="磁石渦電流")
    axes[2].plot(frequencies, magnetic, marker="s", color="#fd8d3c", label="磁性体損失合計")
    axes[2].set_ylabel("損失 [W]")
    axes[2].set_title("磁石・フェライト損失")
    axes[2].legend(fontsize=8)

    fig.suptitle("推奨案の周波数依存（各周波数で整合・5V・2W出力）", fontsize=14)
    fig.savefig(path, dpi=180)
    plt.close(fig)


def plot_capacitive_alternative(path: Path) -> list[dict[str, float]]:
    areas_cm2 = np.array([6.0, 10.0, 20.0, 40.0])
    frequencies_mhz = np.array([0.5, 1.0, 2.0, 4.0])
    rows = []
    fig, ax = plt.subplots(figsize=(7.2, 4.8), constrained_layout=True)
    for area in areas_cm2:
        voltages = []
        for frequency in frequencies_mhz:
            voltage = capacitive_reactive_voltage_rms(
                2.0,
                frequency * 1e6,
                area * 1e-4,
                0.0025,
                0.001,
            )
            voltages.append(voltage)
            rows.append(
                {
                    "plate_area_cm2": float(area),
                    "frequency_mhz": float(frequency),
                    "series_capacitance_pf": float(
                        capacitive_link_capacitance(
                            area * 1e-4,
                            0.0025,
                            0.001,
                        )
                        * 1e12
                    ),
                    "reactive_voltage_rms_v": float(voltage),
                }
            )
        ax.plot(frequencies_mhz, voltages, marker="o", label=f"{area:.0f} cm²")
    ax.set_yscale("log")
    ax.set_xlabel("周波数 [MHz]")
    ax.set_ylabel("2W級に必要な電圧 RMS目安 [V]")
    ax.set_title("容量結合方式の比較検討（理想共振でも高電圧）")
    ax.grid(which="both", alpha=0.25)
    ax.legend(title="電極面積")
    fig.savefig(path, dpi=180)
    plt.close(fig)
    return rows


def load_sweep(impedance, frequency_hz: float):
    rows = []
    for output_power in (0.5, 1.0, 2.0, 3.0):
        circuit = simulate_series_series_link(
            impedance,
            frequency_hz,
            output_power_dc_w=output_power,
            output_voltage_v=5.0,
            tuning_frequency_hz=frequency_hz,
        )
        rows.append({"output_power_dc_w": output_power, "circuit": circuit})
    return rows


def write_report(
    path: Path,
    scenarios,
    impedances,
    circuits,
    static_stats,
    frequency_rows,
    misalignment_rows,
    load_rows,
    capacitive_rows,
    recommended_key: str,
    grid_step_mm: float,
    outdir: Path,
) -> None:
    scenario_rows = []
    for key, scenario in scenarios.items():
        impedance = impedances[key]
        circuit = circuits[key]
        scenario_rows.append(
            "| "
            + scenario.name
            + f" | {impedance.coupling_coefficient:.2f} "
            + f"| {abs(impedance.mutual_inductance_h) * 1e6:.1f} "
            + f"| {circuit.input_power_w:.2f} "
            + f"| {100.0 * circuit.efficiency:.0f}% "
            + f"| {circuit.inverter_voltage_rms_v:.1f} "
            + f"| {circuit.inverter_current_rms_a:.2f} "
            + f"| {circuit.magnet_eddy_loss_w_estimate:.2f} |"
        )

    frequency_table_rows = []
    for row in frequency_rows:
        circuit = row["circuit"]
        frequency_table_rows.append(
            f"| {row['frequency_hz'] / 1e3:.0f} "
            f"| {circuit.input_power_w:.2f} "
            f"| {100.0 * circuit.efficiency:.0f}% "
            f"| {circuit.inverter_voltage_rms_v:.1f} "
            f"| {circuit.inverter_current_rms_a:.2f} "
            f"| {circuit.magnet_eddy_loss_w_estimate:.2f} |"
        )

    load_table_rows = []
    for row in load_rows:
        circuit = row["circuit"]
        load_table_rows.append(
            f"| {row['output_power_dc_w']:.1f} "
            f"| {circuit.input_power_w:.2f} "
            f"| {100.0 * circuit.efficiency:.0f}% "
            f"| {circuit.inverter_voltage_rms_v:.1f} "
            f"| {circuit.magnet_eddy_loss_w_estimate:.2f} |"
        )

    offsets = misalignment_rows[recommended_key]
    misalign_5mm = next(entry for entry in offsets if entry["offset_mm"] == 5.0)
    misalign_10mm = next(entry for entry in offsets if entry["offset_mm"] == 10.0)
    capacitive_worst = min(row["reactive_voltage_rms_v"] for row in capacitive_rows)
    capacitive_small = next(
        row
        for row in capacitive_rows
        if row["plate_area_cm2"] == 6.0 and row["frequency_mhz"] == 2.0
    )
    recommended_circuit = circuits[recommended_key]
    one_watt_circuit = next(
        row["circuit"] for row in load_rows if row["output_power_dc_w"] == 1.0
    )
    flat_coupling = impedances["phi15_flat_ferrite"].coupling_coefficient

    def artifact_link(filename: str) -> str:
        return os.path.relpath(
            (outdir / filename).resolve(),
            path.parent.resolve(),
        ).replace(os.sep, "/")

    report = f"""# AIDA 頭部無線給電シミュレーション（2026-12-04）

対象: Ø150mm・厚さ2.5mmアクリル球殻を挟み、球側マストから磁気結合ヘッドへバッテリーなしで給電する方式。磁石はφ15×3mm（間隔16.5mm）とφ20×5mm（間隔22mm）の2案、コイルは磁石列を囲む環状多ターンとする。再計算は `.venv/bin/python simulate_wireless_power.py` で行う。

## 結論

**条件付きで実現可能。** ただし「平面コイルを適当に置く」方式では余裕が小さく、次の4点が成立条件になる。

1. **コイルは球面に追従させる。** 剛体平面コイルは外周部で球面を避ける必要があり、結合係数が{flat_coupling:.2f}まで落ちて入力電力と磁石発熱が増える。柔らかいFPCまたは細線を球面/頭部下面に沿わせる。
2. **磁石列を囲む環状コイルにする。** φ15磁石では内径33.5mm・外径69mm・23ターンを基準にした。中央の磁石保持部とコイルを幹に重ねない。
3. **110kHz級の誘導給電にする。** 6.78MHz方式はNdFeB磁石の渦電流損を大きくする方向なので不適。Qiと同じ低周波帯の低めを使う。
4. **頭部平均消費電力を1W級以下、ピーク2W級に抑える。** スピーカーは球側へ移し、カメラ/Wi-Fi送信は間欠動作にする。常時顔表示+カメラ連続ストリーミングを無制限に行う設計にはしない。

推奨案（φ15磁石・曲面コイル・フェライト裏打ち・110kHz）で5V/2Wを受電したときの計算値は、球側入力**{recommended_circuit.input_power_w:.2f}W**、給電効率**{100.0 * recommended_circuit.efficiency:.0f}%**、インバータ**{recommended_circuit.inverter_voltage_rms_v:.1f}Vrms/{recommended_circuit.inverter_current_rms_a:.2f}Arms**、磁石渦電流損**{recommended_circuit.magnet_eddy_loss_w_estimate:.2f}W**である。1W出力なら入力**{one_watt_circuit.input_power_w:.2f}W**、磁石渦電流損**{one_watt_circuit.magnet_eddy_loss_w_estimate:.2f}W**まで下がる。したがって、連続負荷を1W級に設計できれば実機採用の余地がある。

## シナリオ比較（110kHz・5V・2W出力）

![シナリオ比較]({artifact_link('wireless_scenario_summary.png')})

| シナリオ | k | M [µH] | 入力 [W] | 効率 | 電圧 [Vrms] | 電流 [Arms] | 磁石渦電流損 [W] |
|---|---:|---:|---:|---:|---:|---:|---:|
{chr(10).join(scenario_rows)}

読み方:

- 平面コイルは入力電力と磁石渦電流損が増える。絶対に成立しないわけではないが、余裕が小さいので球面追従を推奨する。
- 理想化計算ではフェライトありの曲面コイルがおおむね良好だが、フェライトの透磁率は磁石の静磁界で低下し得る。電子回路保護にも使うためフェライトありから試し、なし案も比較測定する。
- φ20磁石はコイル内径が大きくなり結合係数は下がるが、この理想化計算ではφ15より効率が高く磁石渦電流損も低い。磁石径は無線給電ではなく、保持力・重量・静磁界の実測で決めてよい。軽量化を優先するならφ15、保持力を優先するならφ20である。

## 周波数依存（推奨案・各周波数で整合・5V・2W）

![周波数依存]({artifact_link('wireless_frequency.png')})

| 周波数 [kHz] | 入力 [W] | 効率 | 電圧 [Vrms] | 電流 [Arms] | 磁石渦電流損 [W] |
|---:|---:|---:|---:|---:|---:|
{chr(10).join(frequency_table_rows)}

低い周波数ほど磁石渦電流損は小さい。一方、Qi互換部品を使いやすいのは110–205kHzなので、**110kHz近辺**を初期値にする。300kHz級はインバータ電圧と磁性体損失が増え、今回の磁石共存構成には向かない。

## 負荷依存（推奨案・110kHz・5V）

| 出力 [W] | 入力 [W] | 効率 | 電圧 [Vrms] | 磁石渦電流損 [W] |
|---:|---:|---:|---:|---:|
{chr(10).join(load_table_rows)}

2Wはピーク容量として取れるが、常時2Wだと磁石発熱と球内入力電力が無視できない。頭部の電力設計は**平均0.5–1W、短時間2W**を目標にする。

## 横ずれ耐性

![横ずれ耐性]({artifact_link('wireless_misalignment.png')})

環状コイルは回転対称なので、マストと頭が同じヨー角で回る限りヨー回転自体では結合が変わらない。横ずれに対しては、5mmで相互インダクタンス**{100.0 * misalign_5mm['mutual_ratio']:.0f}%**、10mmで**{100.0 * misalign_10mm['mutual_ratio']:.0f}%**と計算された。2W出力維持に必要な入力は5mmずれでも**{misalign_5mm['circuit'].input_power_w:.2f}W**程度で、10mmずれでも**{misalign_10mm['circuit'].input_power_w:.2f}W**程度である。磁気結合が数mm級の位置決めをしてくれれば、横ずれは主要な破綻要因ではない。

## 磁石とフェライトの静磁界

![コイル・磁石配置と静磁界]({artifact_link('wireless_geometry_static_field.png')})

磁石列を避けたフェライト環上でも、φ15案の静磁界最大値は約**{static_stats['ferrite_static_field_max_mt']:.0f}mT**（平均約{static_stats['ferrite_static_field_mean_mt']:.0f}mT）と計算された。MnZn系フェライトの飽和磁束密度より低いが、内周端では透磁率低下があり得る。フェライトは磁石穴を開けた環状にし、磁石へ直接接触させない。φ20案ではさらに高いため、フェライト選定時は実測が必要。

## 容量結合・接触給電との比較

![容量結合との比較]({artifact_link('wireless_capacitive_alternative.png')})

アクリル2.5mmを挟む容量結合は、電極6cm²・2MHzでも2W級の無効電力を流すのに**約{capacitive_small['reactive_voltage_rms_v']:.0f}Vrms**、今回の sweep で最も楽な条件でも**約{capacitive_worst:.0f}Vrms**必要だった。人体接近・EMI・電極ずれを考えると、机上ロボットの頭部給電には現実的でない。球殻へ貫通端子を設ける接触給電は電気的には簡単だが、転がり面へ凹凸・摩耗・密封不良を作るため、初号機では採用しない。

## 推奨する実機案

1. **磁石はまずφ15×3mmで検討する。** 保持力不足が実測で確定した場合だけφ20×5mmへ上げる。無線給電そのものはどちらでも成立する。
2. **コイルは磁石列を囲む環状。** 推奨案の基準寸法は内径33.5mm・外径69mm・23ターン。リッツ線または相当の低損失線を使い、球面内側と頭部下面へ沿わせる。
3. **フェライトは0.3–0.5mmの高μ'低損失シート。** 磁石穴を開けた環状にして、コイル裏だけへ置く。中央全面を覆うと磁気保持力と磁石静磁界へ影響するので避ける。
4. **110kHz級の直列–直列共振。** 受電側はいったん5V出力でよい。高効率化したい場合は9–12V受電+小型降圧も比較する。
5. **スピーカーは球側へ置く。** 頭部はWaveshare丸液晶+必要時カメラに限定し、カメラ画像の連続ストリーミングは間欠化する。
6. **12/21の保持試験と同時に、ダミーヘッドへコイルだけを載せて測る。** 測定項目は開放電圧/短絡電流ではなく、共振状態での入力電力・5V負荷電力・磁石温度上昇・横ずれである。

## モデルの範囲と注意

- 軸対称磁気準静解析では、2個ずつのオフセンタ磁石を体積按分した環状導体として近似した。実機の局所発熱は3Dモデルか熱電対実測で確認する。
- ソルバは自由空間の多ターンフィラメント相互インダクタンスを解析解の約99%で再現する。有限境界による誤差は、コイル位置に合わせた非対称計算領域で抑えた。プロットと表は{grid_step_mm:.2f}mm格子の結果である。
- 横ずれ sweep はフィラメント相互インダクタンス比を有限要素結果へ掛けた近似。ずれ時の渦電流分布までは解いていない。
- 回路は基本波近似の直列–直列共振で、整流効率0.88を含む。実際のインバータ/整流制御、部品公差、熱設計は別途必要。
- コイル抵抗は低損失リッツ線を想定して0.25Ω/コイルとした。太さ・表皮効果が悪い線を使うと効率はさらに下がる。フェライトは線材中心ではなく線材表面から配置し、実際の接着厚・線径ばらつきは感度評価が必要である。
- 静磁界の表面磁荷モデルは磁石外部の評価用で、磁石内部の値はプロットから除いた。

## 参考にした公開値

- Qi誘導方式の動作周波数110–205kHz: STMicroelectronics「Wireless Charging in Consumer Applications」
- 焼結NdFeBの電気伝導率0.667MS/m: Eclipse Magnetics NdFeB datasheet
- 無線給電用フェライトでは高μ'・低μ''材料を選ぶ指針: Würth Elektronik ANP016「Going Wireless with Magnetic Shielding」
- ESP32-S3のWi-Fi動作電流（TX峰值283–340mA、RX約88mA）: Espressif ESP32-S3 datasheet
- OV2640 active power 125–140mW級: OmniVision OV2640 preliminary datasheet
"""

    path.write_text(report, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--outdir",
        type=Path,
        default=RESULT_DIR,
        help="directory for generated PNG/JSON artifacts",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("docs/wireless-power-2026-12.md"),
        help="Japanese markdown report to regenerate",
    )
    parser.add_argument(
        "--grid-step-mm",
        type=float,
        default=0.25,
        help="axisymmetric finite-difference grid step",
    )
    args = parser.parse_args()

    setup_japanese_font()
    outdir: Path = args.outdir
    outdir.mkdir(parents=True, exist_ok=True)

    frequency_hz = 110.0e3
    scenarios = make_scenarios()
    recommended_key = "phi15_curved_ferrite"
    grid = AxiGrid.create(step_m=args.grid_step_mm * 1e-3)

    print("evaluating axisymmetric scenarios")
    impedances, circuits = evaluate_scenarios(grid, scenarios, frequency_hz)

    print("plotting static field and geometry")
    static_stats = plot_geometry_static_field(
        scenarios[recommended_key],
        outdir / "wireless_geometry_static_field.png",
    )

    print("evaluating lateral misalignment")
    misalignment_rows = misalignment_sweep(scenarios, impedances, frequency_hz)
    plot_misalignment(
        scenarios,
        misalignment_rows,
        recommended_key,
        outdir / "wireless_misalignment.png",
    )

    print("evaluating frequency sweep")
    frequencies_hz = [80.0e3, 110.0e3, 150.0e3, 205.0e3, 300.0e3]
    frequency_rows = frequency_sweep(grid, scenarios[recommended_key], frequencies_hz)
    plot_frequency(frequency_rows, outdir / "wireless_frequency.png")

    print("plotting scenario summary and capacitive comparison")
    plot_scenario_summary(
        scenarios,
        impedances,
        circuits,
        outdir / "wireless_scenario_summary.png",
    )
    capacitive_rows = plot_capacitive_alternative(outdir / "wireless_capacitive_alternative.png")
    load_rows = load_sweep(impedances[recommended_key], frequency_hz)

    payload = {
        "assumptions": {
            "shell": asdict(scenarios[recommended_key].shell),
            "frequency_hz": frequency_hz,
            "axisymmetric_grid_step_mm": args.grid_step_mm,
            "output_voltage_v": 5.0,
            "target_peak_output_w": 2.0,
            "rectifier_efficiency": 0.88,
            "coil_ac_resistance_ohm_each": scenarios[recommended_key].coil.ac_resistance_ohm,
            "ndfeb_conductivity_s_per_m": NDFEB_CONDUCTIVITY_S_PER_M,
            "axisymmetric_magnet_approximation": (
                "two discrete magnets per side represented as an azimuthally weighted annulus"
            ),
        },
        "scenarios": {
            key: {
                "description": scenario.description,
                "magnet": asdict(scenario.magnet),
                "coil": asdict(scenario.coil),
                "impedance": asdict(impedances[key]),
                "circuit_2w": asdict(circuits[key]),
            }
            for key, scenario in scenarios.items()
        },
        "static_field": static_stats,
        "misalignment": {
            key: [
                {
                    "offset_mm": entry["offset_mm"],
                    "mutual_ratio": entry["mutual_ratio"],
                    "circuit": asdict(entry["circuit"]),
                }
                for entry in entries
            ]
            for key, entries in misalignment_rows.items()
        },
        "frequency_sweep": [
            {
                "frequency_hz": row["frequency_hz"],
                "impedance": asdict(row["impedance"]),
                "circuit": asdict(row["circuit"]),
            }
            for row in frequency_rows
        ],
        "load_sweep": [
            {
                "output_power_dc_w": row["output_power_dc_w"],
                "circuit": asdict(row["circuit"]),
            }
            for row in load_rows
        ],
        "capacitive_comparison": capacitive_rows,
    }
    with (outdir / "wireless_power_metrics.json").open("w", encoding="utf-8") as file:
        json.dump(json_ready(payload), file, ensure_ascii=False, indent=2)
        file.write("\n")

    write_report(
        args.report,
        scenarios,
        impedances,
        circuits,
        static_stats,
        frequency_rows,
        misalignment_rows,
        load_rows,
        capacitive_rows,
        recommended_key,
        args.grid_step_mm,
        outdir,
    )

    circuit = circuits[recommended_key]
    print(
        "recommended phi15 curved ferrite: "
        f"efficiency {100.0 * circuit.efficiency:.1f}%, "
        f"input {circuit.input_power_w:.2f} W, "
        f"inverter {circuit.inverter_voltage_rms_v:.1f} Vrms/"
        f"{circuit.inverter_current_rms_a:.2f} Arms, "
        f"magnet eddy {circuit.magnet_eddy_loss_w_estimate:.2f} W"
    )
    print(f"wrote artifacts to {outdir}")
    print(f"wrote report to {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
