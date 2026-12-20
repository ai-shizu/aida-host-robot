#!/usr/bin/env python3
"""Compute static two-magnet head-coupling force curves and mass margins."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from simulation.drive3d.config import DEFAULT_PARAMETERS, MAGNET_SPECS  # noqa: E402

N35_REMANENCE_T = 1.17
MU0 = 4.0e-7 * np.pi
OFFSETS_M = np.asarray([0.0, 0.005, 0.010, 0.015, 0.020], dtype=float)
HEAD_MASSES_KG = np.asarray([0.025, 0.040, 0.058, 0.070, 0.100], dtype=float)


def cylinder(magnetization_z: float, diameter_m: float, thickness_m: float, position: tuple[float, float, float]):
    import magpylib as mp

    return mp.magnet.Cylinder(magnetization=(0.0, 0.0, magnetization_z), dimension=(diameter_m, thickness_m), position=position)


def pair_force(
    *,
    diameter_m: float,
    thickness_m: float,
    spacing_m: float,
    gap_m: float,
    displacement_xy_m: tuple[float, float],
    opposite_polarity: bool,
    meshing: tuple[int, int, int],
) -> dict[str, float | list[float]]:
    import magpylib as mp

    magnetization_z = N35_REMANENCE_T / MU0
    sources = []
    targets = []
    dx, dy = displacement_xy_m
    for index, x in enumerate((-spacing_m / 2.0, spacing_m / 2.0)):
        polarity = -1.0 if opposite_polarity and index == 1 else 1.0
        z_magnetization = polarity * magnetization_z
        sources.append(cylinder(z_magnetization, diameter_m, thickness_m, (x, 0.0, 0.0)))
        targets.append(cylinder(z_magnetization, diameter_m, thickness_m, (x + dx, dy, gap_m + thickness_m)))
    force, torque = mp.getFT(sources, mp.Collection(*targets), meshing=meshing, eps=2.0e-4)
    total_force = np.sum(np.asarray(force, dtype=float), axis=0)
    total_torque = np.sum(np.asarray(torque, dtype=float), axis=0)
    return {
        "force_x_n": float(total_force[0]),
        "force_y_n": float(total_force[1]),
        "force_z_n": float(total_force[2]),
        "attractive_normal_force_n": float(max(0.0, -total_force[2])),
        "torque_x_nm": float(total_torque[0]),
        "torque_y_nm": float(total_torque[1]),
        "torque_z_nm": float(total_torque[2]),
    }


def force_curves(meshing: tuple[int, int, int]) -> dict[str, Any]:
    curves: dict[str, Any] = {}
    for key, spec in MAGNET_SPECS.items():
        polarity_rows: dict[str, Any] = {}
        for polarity_key, opposite in (("same", False), ("opposite", True)):
            directions: dict[str, Any] = {}
            for direction in ("x_along_magnet_row", "y_across_magnet_row"):
                rows = []
                for offset in OFFSETS_M:
                    displacement = (float(offset), 0.0) if direction == "x_along_magnet_row" else (0.0, float(offset))
                    force = pair_force(
                        diameter_m=spec.diameter_m,
                        thickness_m=spec.thickness_m,
                        spacing_m=spec.center_spacing_m,
                        gap_m=spec.total_gap_m,
                        displacement_xy_m=displacement,
                        opposite_polarity=opposite,
                        meshing=meshing,
                    )
                    rows.append({"offset_m": float(offset), **force})
                directions[direction] = rows
            polarity_rows[polarity_key] = directions
        curves[key] = {
            "diameter_m": spec.diameter_m,
            "thickness_m": spec.thickness_m,
            "center_spacing_m": spec.center_spacing_m,
            "total_gap_m": spec.total_gap_m,
            "catalog_pair_pull_n": spec.catalog_pair_pull_n,
            "documented_nominal_force_n": spec.measured_nominal_force_n,
            "detach_lateral_m": spec.center_spacing_m * DEFAULT_PARAMETERS.magnet_detach_lateral_scale,
            "polarity": polarity_rows,
        }
    return curves


def mesh_convergence_rows() -> list[dict[str, float | tuple[int, int, int]]]:
    rows = []
    spec = MAGNET_SPECS["b15x3"]
    for meshing in ((8, 2, 2), (16, 3, 3), (24, 4, 3)):
        for offset in (0.0, 0.005):
            force = pair_force(
                diameter_m=spec.diameter_m,
                thickness_m=spec.thickness_m,
                spacing_m=spec.center_spacing_m,
                gap_m=spec.total_gap_m,
                displacement_xy_m=(offset, 0.0),
                opposite_polarity=False,
                meshing=meshing,
            )
            rows.append(
                {
                    "meshing": meshing,
                    "offset_m": offset,
                    "attractive_normal_force_n": force["attractive_normal_force_n"],
                    "x_restoring_force_n": -force["force_x_n"],
                }
            )
    return rows


def gap_sensitivity_rows(meshing: tuple[int, int, int]) -> list[dict[str, float | str]]:
    rows = []
    for key, spec in MAGNET_SPECS.items():
        for delta_mm in (-2.0, -1.0, 0.0, 1.0, 2.0, 5.0):
            gap = spec.total_gap_m + delta_mm / 1000.0
            for offset in (0.0, 0.010):
                force = pair_force(
                    diameter_m=spec.diameter_m,
                    thickness_m=spec.thickness_m,
                    spacing_m=spec.center_spacing_m,
                    gap_m=gap,
                    displacement_xy_m=(offset, 0.0),
                    opposite_polarity=False,
                    meshing=meshing,
                )
                rows.append(
                    {
                        "option": key,
                        "gap_delta_mm": delta_mm,
                        "total_gap_m": gap,
                        "x_offset_m": offset,
                        "attractive_normal_force_n": force["attractive_normal_force_n"],
                        "x_restoring_force_n": -force["force_x_n"],
                    }
                )
    return rows


def mass_margin_table(curves: dict[str, Any]) -> list[dict[str, float | None]]:
    rows = []
    gravity = DEFAULT_PARAMETERS.gravity_m_s2
    sphere_radius = DEFAULT_PARAMETERS.sphere_radius_m
    x_curve = curves["b15x3"]["polarity"]["same"]["x_along_magnet_row"]
    for mass in HEAD_MASSES_KG:
        for row in x_curve:
            offset = float(row["offset_m"])
            slope_force = float(mass * gravity * offset / sphere_radius)
            restoring = abs(float(row["force_x_n"]))
            rows.append(
                {
                    "head_mass_kg": float(mass),
                    "offset_m": offset,
                    "downslope_force_n": slope_force,
                    "x_restoring_force_n": restoring,
                    "static_force_margin": None if slope_force == 0.0 else restoring / slope_force,
                    "attractive_normal_force_n": float(row["attractive_normal_force_n"]),
                }
            )
    return rows


def write_markdown(payload: dict[str, Any], path: Path) -> None:
    lines = [
        "# Static magnetic head-coupling curves",
        "",
        "Magpylib surface-charge cylinder calculation, N35 remanence 1.17 T. Positive x is along the two-magnet row; force signs are forces on the external head-magnet collection. Attractive normal force is positive downward toward the mast.",
        "",
        "| option | polarity | direction | offset [mm] | attractive normal [N] | restoring along displacement [N] | z torque [mN·m] |",
        "|---|---|---|---:|---:|---:|---:|",
    ]
    for option, option_row in payload["curves"].items():
        for polarity, directions in option_row["polarity"].items():
            for direction, rows in directions.items():
                for row in rows:
                    restoring = -row["force_x_n"] if direction == "x_along_magnet_row" else -row["force_y_n"]
                    lines.append(
                        "| {option} | {polarity} | {direction} | {offset:.1f} | {normal:.3f} | {restoring:.3f} | {torque:.2f} |".format(
                            option=option,
                            polarity=polarity,
                            direction="x" if direction.startswith("x") else "y",
                            offset=1000.0 * row["offset_m"],
                            normal=row["attractive_normal_force_n"],
                            restoring=restoring,
                            torque=1000.0 * row["torque_z_nm"],
                        )
                    )
    path.write_text("\n".join(lines) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--mesh-nphi", type=int, default=16)
    parser.add_argument("--mesh-nr", type=int, default=3)
    parser.add_argument("--mesh-nh", type=int, default=3)
    args = parser.parse_args()

    meshing = (args.mesh_nphi, args.mesh_nr, args.mesh_nh)
    curves = force_curves(meshing)
    internal_weight_n = (
        DEFAULT_PARAMETERS.with_overrides(drive_layout="differential2").total_internal_mass_kg
        * DEFAULT_PARAMETERS.gravity_m_s2
    )
    normal_load = {}
    for key, row in curves.items():
        centered = row["polarity"]["same"]["x_along_magnet_row"][0]["attractive_normal_force_n"]
        normal_load[key] = {
            "center_attraction_n": centered,
            "fraction_of_differential_internal_weight": centered / internal_weight_n,
        }
    payload = {
        "purpose": "Static magnetic force curves and mass-dependent downslope margins for the fixed two-magnet head coupling",
        "model": {
            "remanence_t": N35_REMANENCE_T,
            "meshing": meshing,
            "media": "resin and acrylic treated as nonmagnetic; total face separation is the CAD effective magnetic gap",
            "force_reference": "sum of forces on the two external head-side magnets from both internal mast-side magnets",
        },
        "offsets_m": OFFSETS_M.tolist(),
        "head_masses_kg": HEAD_MASSES_KG.tolist(),
        "curves": curves,
        "mesh_convergence_b15x3_same_polarity_x": mesh_convergence_rows(),
        "gap_sensitivity_same_polarity_x": gap_sensitivity_rows(meshing),
        "normal_load_relative_to_internal_weight": normal_load,
        "mass_margin_table_b15x3_same_polarity_x": mass_margin_table(curves),
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "magnetic_head_coupling_static.json").write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    )
    write_markdown(payload, args.output_dir / "magnetic_head_coupling_static.md")
    print(json.dumps({"output_dir": str(args.output_dir), "normal_load": normal_load}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
