#!/usr/bin/env python3
"""Render v6 head inspection views from the exported STLs without changing CAD geometry."""

from pathlib import Path
import sys

import math

import numpy as np
from PIL import Image
import pyrender
import trimesh

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "cad" / "output"
DOCS_V6 = ROOT / "docs" / "assets" / "v6"
sys.path.insert(0, str(ROOT / "cad"))
import generate_head_parts as head_cad  # noqa: E402

PARTS = {
    "core": ("aida_head_core_m15x3.stl", "#f2a93b"),
    "cover": ("aida_head_core_rear_cover.stl", "#d88b32"),
    "shell_front": ("aida_head_cosmetic_front.stl", "#e8e5dc"),
    "shell_rear": ("aida_head_cosmetic_rear.stl", "#e8e5dc"),
    "mast": ("aida_head_antenna_mast.stl", "#d8d8d2"),
}


def load_meshes():
    return {kind: trimesh.load(OUT / filename, force="mesh") for kind, (filename, _color) in PARTS.items()}


def rgba(hex_color):
    value = hex_color.lstrip("#")
    return np.array([int(value[i:i + 2], 16) / 255.0 for i in (0, 2, 4)] + [1.0])


def camera_pose(eye, target):
    eye = np.asarray(eye, dtype=float)
    target = np.asarray(target, dtype=float)
    forward = target - eye
    forward /= np.linalg.norm(forward)
    up = np.array([0.0, 0.0, 1.0])
    if abs(float(np.dot(forward, up))) > 0.95:
        up = np.array([0.0, -1.0, 0.0])
    x_axis = np.cross(forward, up)
    x_axis /= np.linalg.norm(x_axis)
    z_axis = (eye - target) / np.linalg.norm(eye - target)
    y_axis = np.cross(z_axis, x_axis)
    y_axis /= np.linalg.norm(y_axis)
    pose = np.eye(4)
    pose[:3, 0] = x_axis
    pose[:3, 1] = y_axis
    pose[:3, 2] = z_axis
    pose[:3, 3] = eye
    return pose


def render(meshes, path, elev, azim, xlim, ylim, zlim, kinds, colors=None):
    """Render a true depth-buffered orthographic view.

    The previous matplotlib renderer composited each mesh collection separately,
    which could paint internal parts over the shell.  pyrender uses the depth
    buffer, so holes show only geometry that is visible along real rays.
    """
    colors = colors or {}
    scene = pyrender.Scene(bg_color=np.ones(4), ambient_light=[0.45, 0.45, 0.45])
    for kind in kinds:
        color = colors.get(kind, PARTS.get(kind, (None, "#666666"))[1])
        material = pyrender.MetallicRoughnessMaterial(
            baseColorFactor=rgba(color),
            metallicFactor=0.0,
            roughnessFactor=0.85,
            doubleSided=True,
        )
        scene.add(pyrender.Mesh.from_trimesh(meshes[kind], material=material, smooth=False))

    center = np.array(
        [
            (xlim[0] + xlim[1]) / 2.0,
            (ylim[0] + ylim[1]) / 2.0,
            (zlim[0] + zlim[1]) / 2.0,
        ]
    )
    elev_rad = math.radians(elev)
    azim_rad = math.radians(azim)
    direction = np.array(
        [
            math.cos(elev_rad) * math.cos(azim_rad),
            math.cos(elev_rad) * math.sin(azim_rad),
            math.sin(elev_rad),
        ]
    )
    eye = center + direction * 250.0
    pose = camera_pose(eye, center)

    corners = np.array([[x, y, z] for x in xlim for y in ylim for z in zlim])
    camera_rotation_inv = pose[:3, :3].T
    projected = (corners - eye) @ camera_rotation_inv.T
    margin = 1.04
    xmag = float(np.max(np.abs(projected[:, 0])) * margin)
    ymag = float(np.max(np.abs(projected[:, 1])) * margin)
    camera = pyrender.OrthographicCamera(xmag=xmag, ymag=ymag, znear=1.0, zfar=500.0)
    scene.add(camera, pose=pose)
    scene.add(pyrender.DirectionalLight(color=np.ones(3), intensity=1.2), pose=pose)

    renderer = pyrender.OffscreenRenderer(1057, 1057)
    try:
        color, depth = renderer.render(scene)
    finally:
        renderer.delete()
    color = color.copy()
    color[depth == 0.0] = 255
    Image.fromarray(color).save(path)


def add_reference_sensor_meshes(meshes):
    refs = dict(
        head_cad.make_reference_meshes(
            {
                "camera_face_y": head_cad.P.camera_pod_front_y + 0.5,
                "pad_positions": [(-18.0, -17.0), (18.0, -17.0), (0.0, 13.0)],
            }
        )
    )
    meshes["reference_camera_module"] = refs["reference_camera_module"]

    # Visual-only VL53L5CX carrier approximation.  Verification correctly uses
    # a solid 3.0 mm envelope, but painting that envelope as one PCB-colored block
    # makes the render look like a solid rectangular slab.  The purchased part
    # actually has a thin green PCB with a smaller black 6.4 x 3.0 x 1.5 mm sensor module on
    # the optical face.  Keep that distinction in the render while leaving the
    # conservative collision envelope unchanged.
    long_axis, short_axis, optical = head_cad.tof_sensor_frame()
    center = np.asarray(head_cad.P.tof_center, dtype=float)
    pcb = head_cad.mesh_oriented_box(
        (
            head_cad.P.tof_carrier_width_mm,
            head_cad.P.tof_carrier_height_mm,
            0.8,
        ),
        center + optical * -0.4,
        long_axis,
        short_axis,
        optical,
    )
    # Pololu STEP topography puts the black 6.4 x 3.0 mm package centre at
    # approximately (long, short)=(-0.05, +1.294) mm, not exactly at the
    # midpoint of the Rx/Tx optical centres.
    sensor_x = -0.05
    sensor_v = 1.294
    sensor_center = center + long_axis * sensor_x + short_axis * sensor_v + optical * 0.75
    sensor = head_cad.mesh_oriented_box(
        (3.0, 6.4, 1.5),
        sensor_center,
        long_axis,
        short_axis,
        optical,
    )
    meshes["visual_tof_pcb"] = pcb
    meshes["visual_tof_module"] = sensor


def render_black_core_views(meshes):
    add_reference_sensor_meshes(meshes)
    black_colors = {
        "core": "#151515",
        "cover": "#1d1d1d",
        "shell_front": "#e8e5dc",
        "shell_rear": "#e8e5dc",
        "mast": "#d8d8d2",
        "reference_camera_module": "#282828",
        "visual_tof_pcb": "#1f7a46",
        "visual_tof_module": "#090909",
    }
    kinds = ["core", "cover", "shell_front", "shell_rear", "mast", "reference_camera_module", "visual_tof_pcb", "visual_tof_module"]
    render(
        meshes, DOCS_V6 / "v6_black_front.png", 4, -90,
        (-39, 39), (-48, 5), (-5, 55), kinds, black_colors,
    )
    render(
        meshes, DOCS_V6 / "v6_black_front_closeup.png", 5, -90,
        (-24, 20), (-45, 0), (4, 49), kinds, black_colors,
    )
    render(
        meshes, DOCS_V6 / "v6_black_iso.png", 24, -58,
        (-42, 42), (-48, 28), (-6, 70), kinds, black_colors,
    )


def main():
    DOCS_V6.mkdir(parents=True, exist_ok=True)
    meshes = load_meshes()
    exterior = ["core", "cover", "shell_front", "shell_rear", "mast"]
    render(
        meshes, DOCS_V6 / "v6_top.png", 82, -90,
        (-34, 34), (-34, 34), (24, 82), exterior,
    )
    render(
        meshes, DOCS_V6 / "v6_front_closeup.png", 5, -90,
        (-24, 20), (-45, 0), (4, 49), exterior,
    )
    mic = np.array([3.838362686339967, 6.068762625699677, 50.92980182552583])
    r = 15.0
    render(
        meshes, DOCS_V6 / "v6_mic_closeup.png", 72, -100,
        (mic[0] - r, mic[0] + r), (mic[1] - r, mic[1] + r), (mic[2] - r, mic[2] + r),
        exterior,
    )
    render_black_core_views(meshes)
    print("wrote", DOCS_V6)


if __name__ == "__main__":
    main()
