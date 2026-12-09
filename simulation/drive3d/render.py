"""Trajectory rendering for the 3D drive simulation without requiring OpenGL."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import mujoco
import numpy as np
from matplotlib.animation import FFMpegWriter

from .config import Drive3DParameters
from .mjcf import generate_mjcf, wheel_geometry
from .runtime import quat_to_matrix


def _sphere_wireframe(center: np.ndarray, radius: float, rotation: np.ndarray) -> tuple[list[np.ndarray], list[np.ndarray], list[np.ndarray]]:
    lines_x: list[np.ndarray] = []
    lines_y: list[np.ndarray] = []
    lines_z: list[np.ndarray] = []
    angles = np.linspace(0.0, 2.0 * np.pi, 40)
    for latitude in (-0.75, -0.35, 0.0, 0.35, 0.75):
        ring = np.column_stack(
            [
                np.cos(latitude) * np.cos(angles),
                np.cos(latitude) * np.sin(angles),
                np.full_like(angles, np.sin(latitude)),
            ]
        )
        world = center + (rotation @ (radius * ring.T)).T
        lines_x.append(world[:, 0])
        lines_y.append(world[:, 1])
        lines_z.append(world[:, 2])
    for longitude in np.linspace(0.0, np.pi, 5)[:-1]:
        ring = np.column_stack(
            [
                np.cos(angles) * np.cos(longitude),
                np.cos(angles) * np.sin(longitude),
                np.sin(angles),
            ]
        )
        world = center + (rotation @ (radius * ring.T)).T
        lines_x.append(world[:, 0])
        lines_y.append(world[:, 1])
        lines_z.append(world[:, 2])
    return lines_x, lines_y, lines_z


def render_trajectory(
    qpos_snapshots: np.ndarray,
    time_s: np.ndarray,
    params: Drive3DParameters,
    output_path: Path,
    *,
    fps: int = 50,
) -> Path:
    """Render a compact explanatory 3D video from logged generalized positions."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    model = mujoco.MjModel.from_xml_string(generate_mjcf(params))
    shell_adr = int(model.jnt_qposadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, "shell_free")])
    chassis_adr = int(model.jnt_qposadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, "chassis_free")])
    head_adr = int(model.jnt_qposadr[mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_JOINT, "head_free")])
    stride = max(1, round((1.0 / max(fps, 1)) / params.control_dt_s))
    frames = np.arange(0, len(qpos_snapshots), stride)

    fig = plt.figure(figsize=(7.2, 5.4))
    ax = fig.add_subplot(111, projection="3d")
    writer = FFMpegWriter(fps=fps, bitrate=1600)
    radius = params.sphere_radius_m
    wheels = wheel_geometry(params)
    wheel_circle_angles = np.linspace(0.0, 2.0 * np.pi, 24)

    with writer.saving(fig, str(output_path), dpi=130):
        for frame_index in frames:
            qpos = qpos_snapshots[frame_index]
            shell_xyz = qpos[shell_adr : shell_adr + 3]
            shell_rot = quat_to_matrix(qpos[shell_adr + 3 : shell_adr + 7])
            chassis_xyz = qpos[chassis_adr : chassis_adr + 3]
            chassis_rot = quat_to_matrix(qpos[chassis_adr + 3 : chassis_adr + 7])
            head_xyz = qpos[head_adr : head_adr + 3]

            ax.clear()
            ring_x, ring_y, ring_z = _sphere_wireframe(shell_xyz, radius, shell_rot)
            for x_line, y_line, z_line in zip(ring_x, ring_y, ring_z, strict=True):
                ax.plot(x_line, y_line, z_line, color="#62b6e8", alpha=0.34, linewidth=0.8)

            keel = np.array([[-0.045, -0.021, -0.034], [0.045, 0.021, -0.016]])
            keel_world = chassis_xyz + (chassis_rot @ keel.T).T
            ax.plot(keel_world[:, 0], keel_world[:, 1], keel_world[:, 2], color="#e56b20", linewidth=5, solid_capstyle="round")
            mast = np.array([[0.0, 0.0, -0.01], [0.0, 0.0, 0.043]])
            mast_world = chassis_xyz + (chassis_rot @ mast.T).T
            ax.plot(mast_world[:, 0], mast_world[:, 1], mast_world[:, 2], color="#555555", linewidth=3)
            for wheel in wheels:
                wheel_center = chassis_xyz + chassis_rot @ np.asarray(wheel["position"])
                axle = chassis_rot @ np.asarray(wheel["axle"])
                axle /= max(np.linalg.norm(axle), 1e-9)
                basis_u = np.cross(axle, np.array([0.0, 0.0, 1.0]))
                if np.linalg.norm(basis_u) < 1e-6:
                    basis_u = np.cross(axle, np.array([1.0, 0.0, 0.0]))
                basis_u /= np.linalg.norm(basis_u)
                basis_v = np.cross(axle, basis_u)
                basis_v /= np.linalg.norm(basis_v)
                for strip_offset in (-0.0065, 0.0, 0.0065):
                    strip_center = wheel_center + axle * strip_offset
                    circle = (
                        strip_center[None, :]
                        + params.active_wheel_radius_m
                        * (
                            np.outer(np.cos(wheel_circle_angles), basis_u)
                            + np.outer(np.sin(wheel_circle_angles), basis_v)
                        )
                    )
                    ax.plot(circle[:, 0], circle[:, 1], circle[:, 2], color="#d92518", alpha=0.72, linewidth=1.1)
            ax.scatter([head_xyz[0]], [head_xyz[1]], [head_xyz[2]], s=180, color="#f0b42a", depthshade=False)

            center = shell_xyz.copy()
            ax.set_xlim(center[0] - 0.16, center[0] + 0.16)
            ax.set_ylim(center[1] - 0.16, center[1] + 0.16)
            ax.set_zlim(0.0, 0.25)
            ax.set_box_aspect((1.0, 1.0, 0.8))
            ax.set_xlabel("x [m]")
            ax.set_ylabel("y [m]")
            ax.set_zlabel("z [m]")
            ax.set_title(f"AIDA 3D drive simulation  t={time_s[frame_index]:.2f}s")
            ax.view_init(elev=18, azim=-58)
            writer.grab_frame()
    plt.close(fig)
    return output_path
