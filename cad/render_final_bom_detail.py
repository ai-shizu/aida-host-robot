#!/usr/bin/env python3
"""Render the final-BOM power-mount and lower spherical-relief details."""

import sys
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Patch
import trimesh

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from generate_diff_drive_unit import P, make_diff_reference_meshes, plot_mesh, pololu9642_trimmer_access  # noqa: E402

OUT = ROOT / "renders"
OUT.mkdir(exist_ok=True)


def main():
    lower = trimesh.load_mesh(ROOT / "output" / "aida_diff_lower_chassis.stl", process=True)
    refs = dict(make_diff_reference_meshes(P))
    access = pololu9642_trimmer_access(P)["mesh"]

    fig = plt.figure(figsize=(16, 6), dpi=170)

    def setup(ax, xlim, ylim, zlim, title):
        ax.set_proj_type("ortho")
        ax.set_xlim(*xlim)
        ax.set_ylim(*ylim)
        ax.set_zlim(*zlim)
        ax.set_box_aspect((xlim[1] - xlim[0], ylim[1] - ylim[0], zlim[1] - zlim[0]))
        ax.set_axis_off()
        ax.set_title(title, fontsize=11, pad=7)

    # +Y regulator wing: view along the same side as the screwdriver so the
    # open access lane, cage floor, mounting boss, and wire channel are visible.
    ax = fig.add_subplot(131, projection="3d")
    setup(ax, (28, 63), (8, 37), (-28, -7), "9642ケージと+Yトリマアクセス")
    plot_mesh(ax, lower, "#62b66f", alpha=0.24)
    plot_mesh(ax, refs["reference_pololu9642_d30v30mas_servo"], "#e63946", alpha=0.95)
    plot_mesh(ax, refs["reference_pololu9642_vin_gnd_vout_wire_allowance"], "#2fbf9a", alpha=0.58)
    plot_mesh(ax, access, "#00c2ff", alpha=0.88)
    ax.view_init(elev=13, azim=78)
    ax.legend(
        handles=[
            Patch(facecolor="#62b66f", alpha=0.24, label="lower_chassis一体ケージ"),
            Patch(facecolor="#e63946", label="Pololu 9642包絡"),
            Patch(facecolor="#00c2ff", label="φ2.5×40ドライバ"),
            Patch(facecolor="#2fbf9a", alpha=0.58, label="VIN/GND/VOUT配線余裕"),
        ],
        loc="lower left",
        fontsize=7,
        frameon=True,
    )

    # -Y power wiring wing: view from the battery-connector side so the XT30U
    # shelf is not hidden behind the conservative vertical fuse envelope.
    ax2 = fig.add_subplot(132, projection="3d")
    setup(ax2, (22, 60), (-38, -4), (-40, -6), "XT30U棚と3369仮包絡ケージ")
    plot_mesh(ax2, lower, "#62b66f", alpha=0.24)
    plot_mesh(ax2, refs["reference_xt30u_mated_pair"], "#ff9f1c", alpha=0.96)
    plot_mesh(ax2, refs["reference_fuse3369_virtual_body"], "#9b5de5", alpha=0.78)
    plot_mesh(ax2, refs["reference_fuse3369_lower_lead_allowance"], "#c77dff", alpha=0.48)
    plot_mesh(ax2, refs["reference_fuse3369_upper_lead_allowance"], "#c77dff", alpha=0.48)
    ax2.view_init(elev=15, azim=-112)
    ax2.legend(
        handles=[
            Patch(facecolor="#ff9f1c", label="XT30U嵌合対"),
            Patch(facecolor="#9b5de5", alpha=0.78, label="3369本体仮包絡"),
            Patch(facecolor="#c77dff", alpha=0.48, label="3369リード仮包絡"),
        ],
        loc="lower right",
        fontsize=7,
        frameon=True,
    )

    ax3 = fig.add_subplot(133, projection="3d")
    setup(ax3, (-48, 62), (-38, 38), (-70, -8), "底面の半径71.2mm球面逃がし")
    plot_mesh(ax3, lower, "#62b66f", alpha=0.93)
    plot_mesh(ax3, refs["reference_battery_box_box18650_t74"], "#7a4fc9", alpha=0.34)
    ax3.view_init(elev=-38, azim=-48)

    path = OUT / "aida_diff_final_bom_power_mount_detail.png"
    fig.savefig(path, bbox_inches="tight", pad_inches=0.06, transparent=False)
    plt.close(fig)
    print(path)


if __name__ == "__main__":
    main()
