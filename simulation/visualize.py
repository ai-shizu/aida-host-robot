"""Plot and animation generation for the BB-8 control simulation."""

from __future__ import annotations

from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.animation import FuncAnimation, PillowWriter
from matplotlib.patches import Circle

from .scenarios import ScenarioMetrics, SimulationResult

ROOT = Path(__file__).resolve().parents[1]
FONT_PATH = ROOT / "fonts" / "NotoSansCJKjp-Regular.otf"
FONT_BOLD_PATH = ROOT / "fonts" / "NotoSansCJKjp-Bold.otf"
STAGE_RADIUS_M = 0.175


def font(size: float = 10, bold: bool = False) -> font_manager.FontProperties:
    path = FONT_BOLD_PATH if bold else FONT_PATH
    if path.exists():
        return font_manager.FontProperties(fname=str(path), size=size)
    return font_manager.FontProperties(size=size)


def _style_axes(ax: plt.Axes) -> None:
    ax.grid(True, linewidth=0.5, alpha=0.35)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)


def _set_torque_scale(ax: plt.Axes, result: SimulationResult) -> None:
    limit = result.params.torque_limit_nm * 1000.0
    peak = float(np.max(np.abs(result.torque_xy_nm))) * 1000.0
    if peak < 0.55 * limit:
        display_limit = max(1.0, peak * 1.25)
        ax.set_ylim(-display_limit, display_limit)
        ax.text(
            0.01,
            0.94,
            f"飽和上限 ±{limit:.0f} mN·m（図外）",
            transform=ax.transAxes,
            ha="left",
            va="top",
            fontproperties=font(7),
            color="#666666",
        )
    else:
        ax.set_ylim(-limit * 1.15, limit * 1.15)
        ax.axhline(limit, color="#777777", linestyle=":", linewidth=1)
        ax.axhline(-limit, color="#777777", linestyle=":", linewidth=1)


def plot_timeseries(
    result: SimulationResult,
    metrics: ScenarioMetrics,
    output_path: Path,
) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    plt.rcParams["axes.unicode_minus"] = False
    t = result.time_s
    state = result.state

    fig, axes = plt.subplots(5, 1, figsize=(10, 12), sharex=True)
    fig.suptitle(
        "BB-8球体駆動 LQR安定化シミュレーション",
        fontproperties=font(15, bold=True),
    )

    ax = axes[0]
    ax.plot(t, state[:, 0] * 100, label="x", color="#1f77b4")
    ax.plot(t, state[:, 4] * 100, label="y", color="#d62728")
    ax.plot(t, result.reference_xy[:, 0] * 100, "--", color="#1f77b4", alpha=0.45, label="x目標")
    ax.plot(t, result.reference_xy[:, 1] * 100, "--", color="#d62728", alpha=0.45, label="y目標")
    ax.set_ylabel("位置 [cm]", fontproperties=font())
    ax.legend(prop=font(8), ncol=4, loc="upper right")
    _style_axes(ax)

    ax = axes[1]
    ax.plot(t, state[:, 1], label="vx", color="#1f77b4")
    ax.plot(t, state[:, 5], label="vy", color="#d62728")
    ax.set_ylabel("速度 [m/s]", fontproperties=font())
    ax.legend(prop=font(8), loc="upper right")
    _style_axes(ax)

    ax = axes[2]
    total_tilt = np.linalg.norm(state[:, [2, 6]], axis=1)
    ax.plot(t, np.rad2deg(state[:, 2]), label="x面", color="#1f77b4")
    ax.plot(t, np.rad2deg(state[:, 6]), label="y面", color="#d62728")
    ax.plot(t, np.rad2deg(total_tilt), label="合成", color="#222222", linewidth=1.8)
    ax.set_ylabel("内部機体の傾き [deg]", fontproperties=font())
    ax.legend(prop=font(8), ncol=3, loc="upper right")
    _style_axes(ax)

    ax = axes[3]
    ax.plot(t, result.torque_xy_nm[:, 0] * 1000, label="x軸", color="#1f77b4")
    ax.plot(t, result.torque_xy_nm[:, 1] * 1000, label="y軸", color="#d62728")
    _set_torque_scale(ax, result)
    ax.set_ylabel("球中心換算トルク [mN·m]", fontproperties=font())
    ax.legend(prop=font(8), loc="upper right")
    _style_axes(ax)

    ax = axes[4]
    acceleration = np.linalg.norm(result.acceleration_xy_m_s2, axis=1)
    shear = result.params.payload_mass_kg * acceleration
    ax.plot(t, acceleration, color="#2ca02c", label="加速度")
    ax.set_ylabel("加速度 [m/s²]", fontproperties=font())
    ax.set_xlabel("時間 [s]", fontproperties=font())
    ax2 = ax.twinx()
    ax2.plot(t, shear * 1000, color="#9467bd", alpha=0.75, label="頭部せん断力")
    ax2.set_ylabel("46.16g頭部のせん断力 [mN]", fontproperties=font())
    lines = ax.get_lines() + ax2.get_lines()
    ax.legend(lines, [line.get_label() for line in lines], prop=font(8), loc="upper right")
    _style_axes(ax)

    if result.target_xy == (0.0, 0.0):
        summary = (
            f"最終位置誤差 {metrics.final_position_error_mm:.2f} mm / "
            f"初期最大傾き {metrics.max_total_tilt_deg:.1f}° / "
            f"最終1秒の最大傾き {metrics.final_window_max_tilt_deg:.2f}°"
        )
    else:
        if np.isnan(metrics.settling_time_s):
            settling_summary = "整定未確認"
        elif metrics.settling_time_s == 0.0:
            settling_summary = "参照終了時に整定帯内"
        else:
            settling_summary = f"整定時間 {metrics.settling_time_s:.2f} s"
        summary = (
            f"最終位置誤差 {metrics.final_position_error_mm:.2f} mm / "
            f"{settling_summary} / "
            f"最大傾き {metrics.max_total_tilt_deg:.1f}° / "
            f"オーバーシュート {metrics.overshoot_mm:.1f} mm"
        )
    fig.text(0.5, 0.955, summary, ha="center", fontproperties=font(10))
    fig.tight_layout(rect=(0, 0, 1, 0.94))
    fig.savefig(output_path, dpi=180)
    plt.close(fig)




def plot_robustness(rows: list[tuple[str, SimulationResult, ScenarioMetrics]], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    labels = [label for label, _, _ in rows]
    final_errors = [metrics.final_position_error_mm for _, _, metrics in rows]
    max_tilts = [metrics.max_total_tilt_deg for _, _, metrics in rows]
    settling = [metrics.settling_time_s for _, _, metrics in rows]
    x = np.arange(len(labels))

    fig, axes = plt.subplots(3, 1, figsize=(11, 9), sharex=True)
    fig.suptitle("固定LQRゲインに対するパラメータ誤差ロバスト性", fontproperties=font(14, bold=True))

    axes[0].bar(x, final_errors, color="#1f77b4")
    axes[0].axhline(5.0, color="#d62728", linestyle="--", linewidth=1, label="判定 5mm")
    axes[0].set_ylabel("最終位置誤差 [mm]", fontproperties=font())
    axes[0].legend(prop=font(8))

    axes[1].bar(x, max_tilts, color="#ff7f0e")
    axes[1].axhline(15.0, color="#d62728", linestyle="--", linewidth=1, label="判定 15°")
    axes[1].set_ylabel("最大傾き [deg]", fontproperties=font())
    axes[1].legend(prop=font(8))

    axes[2].bar(x, settling, color="#2ca02c")
    axes[2].axhline(3.5, color="#d62728", linestyle="--", linewidth=1, label="判定 3.5s")
    axes[2].set_ylabel("整定時間 [s]", fontproperties=font())
    axes[2].set_xlabel("パラメータ条件", fontproperties=font())
    axes[2].legend(prop=font(8))

    axes[2].set_xticks(x)
    axes[2].set_xticklabels(labels, rotation=35, ha="right", fontproperties=font(8))
    for ax in axes:
        _style_axes(ax)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(output_path, dpi=180)
    plt.close(fig)


def make_animation(result: SimulationResult, output_path: Path, fps: int = 24) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    plt.rcParams["axes.unicode_minus"] = False
    state = result.state
    time_s = result.time_s
    radius = result.params.radius_m

    fig = plt.figure(figsize=(11.5, 7.2))
    grid = fig.add_gridspec(3, 2, width_ratios=(1.15, 1.0), height_ratios=(1.0, 1.0, 0.78))
    ax_top = fig.add_subplot(grid[:, 0])
    ax_xz = fig.add_subplot(grid[0, 1])
    ax_yz = fig.add_subplot(grid[1, 1])
    ax_tau = fig.add_subplot(grid[2, 1])

    fig.suptitle("BB-8球体駆動：ウェイポイント追従と姿勢安定化", fontproperties=font(14, bold=True))

    ax_top.set_title("上面図（ステージ半径17.5cm）", fontproperties=font(10, bold=True))
    ax_top.add_patch(Circle((0, 0), STAGE_RADIUS_M, fill=False, color="#777777", linewidth=1.2))
    ax_top.plot(
        result.target_xy[0],
        result.target_xy[1],
        marker="x",
        markersize=9,
        color="#d62728",
        linewidth=2,
    )
    path_line, = ax_top.plot([], [], color="#1f77b4", linewidth=1.5, alpha=0.8)
    sphere_top = Circle((0, 0), radius, facecolor="#dceeff", edgecolor="#1f77b4", linewidth=1.8, alpha=0.85)
    ax_top.add_patch(sphere_top)
    center_top, = ax_top.plot([], [], marker="o", markersize=3, color="#1f77b4")
    ax_top.set_xlim(-0.19, 0.19)
    ax_top.set_ylim(-0.19, 0.19)
    ax_top.set_aspect("equal")
    ax_top.set_xlabel("x [m]", fontproperties=font())
    ax_top.set_ylabel("y [m]", fontproperties=font())
    ax_top.grid(True, linewidth=0.5, alpha=0.35)

    def setup_side(ax: plt.Axes, label: str) -> tuple[Circle, Circle, object, object, object]:
        ax.set_title(f"{label}-z面", fontproperties=font(10, bold=True))
        ax.axhline(0, color="#8b6f4e", linewidth=2)
        sphere = Circle((0, radius), radius, facecolor="#f4f9ff", edgecolor="#1f77b4", linewidth=1.7)
        ax.add_patch(sphere)
        head = Circle((0, radius * 2.0 + 0.025), 0.025, facecolor="#ffe0c2", edgecolor="#555555", linewidth=1.0)
        ax.add_patch(head)
        body_line, = ax.plot([], [], color="#333333", linewidth=2.4)
        com_point, = ax.plot([], [], marker="o", markersize=5, color="#ff7f0e")
        trace, = ax.plot([], [], color="#1f77b4", linewidth=0.8, alpha=0.45)
        ax.set_xlim(-0.17, 0.17)
        ax.set_ylim(0, 0.205)
        ax.set_aspect("equal")
        ax.set_xlabel(f"{label} [m]", fontproperties=font())
        ax.set_ylabel("z [m]", fontproperties=font())
        ax.grid(True, linewidth=0.5, alpha=0.3)
        return sphere, head, body_line, com_point, trace

    sphere_x, head_x, body_x, com_x, trace_x = setup_side(ax_xz, "x")
    sphere_y, head_y, body_y, com_y, trace_y = setup_side(ax_yz, "y")
    ax_xz.axvline(result.target_xy[0], color="#d62728", linestyle="--", linewidth=1, alpha=0.6)
    ax_yz.axvline(result.target_xy[1], color="#d62728", linestyle="--", linewidth=1, alpha=0.6)

    ax_tau.set_title("球中心換算トルク", fontproperties=font(10, bold=True))
    ax_tau.plot(time_s, result.torque_xy_nm[:, 0] * 1000, color="#1f77b4", alpha=0.18)
    ax_tau.plot(time_s, result.torque_xy_nm[:, 1] * 1000, color="#d62728", alpha=0.18)
    tau_x_line, = ax_tau.plot([], [], color="#1f77b4", label="x軸")
    tau_y_line, = ax_tau.plot([], [], color="#d62728", label="y軸")
    time_cursor = ax_tau.axvline(0, color="#222222", linewidth=0.8)
    ax_tau.set_xlim(0, time_s[-1])
    _set_torque_scale(ax_tau, result)
    ax_tau.set_xlabel("時間 [s]", fontproperties=font())
    ax_tau.set_ylabel("[mN·m]", fontproperties=font())
    ax_tau.legend(prop=font(8), loc="upper right")
    _style_axes(ax_tau)

    status = fig.text(
        0.5,
        0.935,
        "",
        ha="center",
        fontproperties=font(10),
    )

    stride = max(1, round(1.0 / (fps * (time_s[1] - time_s[0]))))
    frame_indices = list(range(0, len(time_s), stride))
    if frame_indices[-1] != len(time_s) - 1:
        frame_indices.append(len(time_s) - 1)

    def update(frame_index: int):
        row = state[frame_index]
        x, vx, theta_x, _, y, vy, theta_y, _ = row
        current_time = time_s[frame_index]

        sphere_top.center = (x, y)
        center_top.set_data([x], [y])
        path_line.set_data(state[: frame_index + 1, 0], state[: frame_index + 1, 4])

        def update_side(sphere, head, body_line, com_point, trace, horizontal, theta, column):
            center_z = radius
            sphere.center = (horizontal, center_z)
            down_x = np.sin(theta)
            down_z = -np.cos(theta)
            half_length = 0.050
            bottom = (horizontal + down_x * half_length, center_z + down_z * half_length)
            top = (horizontal - down_x * half_length, center_z - down_z * half_length)
            body_line.set_data([bottom[0], top[0]], [bottom[1], top[1]])
            com = (
                horizontal + down_x * result.params.com_offset_m,
                center_z + down_z * result.params.com_offset_m,
            )
            com_point.set_data([com[0]], [com[1]])
            head_radius = 0.025
            head.center = (
                horizontal - down_x * (radius + head_radius),
                center_z - down_z * (radius + head_radius),
            )
            trace.set_data(state[: frame_index + 1, column], np.full(frame_index + 1, radius))

        update_side(sphere_x, head_x, body_x, com_x, trace_x, x, theta_x, 0)
        update_side(sphere_y, head_y, body_y, com_y, trace_y, y, theta_y, 4)

        tau_x_line.set_data(time_s[: frame_index + 1], result.torque_xy_nm[: frame_index + 1, 0] * 1000)
        tau_y_line.set_data(time_s[: frame_index + 1], result.torque_xy_nm[: frame_index + 1, 1] * 1000)
        time_cursor.set_xdata([current_time, current_time])

        total_tilt_deg = np.rad2deg(np.hypot(theta_x, theta_y))
        speed = np.hypot(vx, vy)
        status.set_text(
            f"t={current_time:.2f}s   位置=({x * 100:.1f}, {y * 100:.1f})cm   "
            f"速度={speed:.2f}m/s   傾き={total_tilt_deg:.1f}°"
        )
        return (
            sphere_top,
            center_top,
            path_line,
            sphere_x,
            head_x,
            body_x,
            com_x,
            trace_x,
            sphere_y,
            head_y,
            body_y,
            com_y,
            trace_y,
            tau_x_line,
            tau_y_line,
            time_cursor,
            status,
        )

    animation = FuncAnimation(
        fig,
        update,
        frames=frame_indices,
        interval=1000 / fps,
        blit=False,
    )
    fig.tight_layout(rect=(0, 0, 1, 0.91))
    animation.save(output_path, writer=PillowWriter(fps=fps), dpi=90)
    plt.close(fig)
