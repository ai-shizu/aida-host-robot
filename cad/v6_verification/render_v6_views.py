#!/usr/bin/env python3
"""Render v6 head inspection views from the exported STLs without changing CAD geometry."""

from pathlib import Path
import sys

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import trimesh
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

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


def add_mesh(ax, mesh, color):
    coll = Poly3DCollection(
        mesh.vertices[mesh.faces],
        facecolors=[color],
        edgecolors=["none"],
        linewidths=0,
        alpha=1.0,
        shade=True,
        zsort="average",
    )
    ax.add_collection3d(coll)


def setup(ax, xlim, ylim, zlim):
    ax.set_proj_type("ortho")
    ax.set_xlim(*xlim)
    ax.set_ylim(*ylim)
    ax.set_zlim(*zlim)
    ax.set_box_aspect((xlim[1] - xlim[0], ylim[1] - ylim[0], zlim[1] - zlim[0]))
    ax.set_axis_off()


def render(meshes, path, elev, azim, xlim, ylim, zlim, kinds, colors=None):
    fig = plt.figure(figsize=(8, 8), dpi=170)
    ax = fig.add_subplot(111, projection="3d")
    setup(ax, xlim, ylim, zlim)
    colors = colors or {}
    for kind in kinds:
        add_mesh(ax, meshes[kind], colors.get(kind, PARTS.get(kind, (None, "#666666"))[1]))
    ax.view_init(elev=elev, azim=azim)
    fig.savefig(path, bbox_inches="tight", pad_inches=0.03, transparent=False)
    plt.close(fig)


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
    meshes["reference_tof_carrier"] = refs["reference_vl53l5cx_pololu3417"]


def render_black_core_views(meshes):
    add_reference_sensor_meshes(meshes)
    black_colors = {
        "core": "#151515",
        "cover": "#1d1d1d",
        "shell_front": "#e8e5dc",
        "shell_rear": "#e8e5dc",
        "mast": "#d8d8d2",
        "reference_camera_module": "#282828",
        "reference_tof_carrier": "#24354d",
    }
    kinds = ["core", "cover", "shell_front", "shell_rear", "mast", "reference_camera_module", "reference_tof_carrier"]
    render(
        meshes, DOCS_V6 / "v6_black_front.png", 4, -90,
        (-39, 39), (-48, 5), (-5, 55), kinds, black_colors,
    )
    render(
        meshes, DOCS_V6 / "v6_black_front_closeup.png", 5, -90,
        (-31, 14), (-45, 0), (4, 49), kinds, black_colors,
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
        (-31, 14), (-45, 0), (4, 49), exterior,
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
