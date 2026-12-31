#!/usr/bin/env python3
"""Compute the final v6 head mass, center of mass, and inertia tensor.

The STL coordinate frame is millimetres with z=0 at the outer sphere top.
Printed parts use exact watertight STL mass properties at 1.24 g/cm^3.
Small audit allowances (ToF sensor, harness, coax, epoxy) are lumped point
masses at their CAD/reference-envelope centers.  Their self-inertia is small
compared with their parallel-axis contribution and is intentionally omitted.
The fixed-components remainder is likewise a measured 6.69 g lumped mass at
(0, 0, 3.77) mm; this is the lower-bound self-inertia model, while its
parallel-axis contribution is exact.  The lead ballast is the solid cylinder
specified by generate_head_parts.ballast_spec().
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "cad"))
import generate_head_parts as head_cad  # noqa: E402

OUT_DIR = ROOT / "cad" / "output"
CHECKS_PATH = ROOT / "cad" / "v6_verification" / "v6_head_checks.json"
OUTPUT_PATH = ROOT / "cad" / "v6_verification" / "head_inertia_v6.json"
DENSITY_G_MM3 = 1.24e-3
G_MM2_TO_KG_M2 = 1e-9

PRINTED_PARTS = (
    "aida_head_core_m15x3",
    "aida_head_core_rear_cover",
    "aida_head_cosmetic_front",
    "aida_head_cosmetic_rear",
    "aida_head_tof_bracket",
    "aida_head_antenna_mast",
)

NOMINAL_SMALL_MASSES_G = {
    "tof_sensor": 0.5,
    "tof_harness": 0.5,
    "antenna_coax": 0.5,
    "epoxy": 0.3,
}
CONSERVATIVE_SMALL_MASSES_G = {
    "tof_sensor": 0.6,
    "tof_harness": 0.8,
    "antenna_coax": 0.8,
    "epoxy": 0.6,
}
FIXED_REMAINDER_MASS_G = 6.69
FIXED_REMAINDER_CENTER_MM = np.array([0.0, 0.0, 3.77], dtype=float)


@dataclass(frozen=True)
class Component:
    """Mass/inertia of one rigid component in the STL head frame."""

    name: str
    mass_g: float
    center_mm: np.ndarray
    inertia_g_mm2_com: np.ndarray
    inertia_model: str

    def inertia_about_g_mm2(self, point_mm: np.ndarray) -> np.ndarray:
        displacement = np.asarray(self.center_mm, dtype=float) - np.asarray(point_mm, dtype=float)
        parallel_axis = self.mass_g * (
            float(np.dot(displacement, displacement)) * np.eye(3) - np.outer(displacement, displacement)
        )
        return self.inertia_g_mm2_com + parallel_axis


def point_component(name: str, mass_g: float, center_mm, inertia_model: str) -> Component:
    return Component(
        name=name,
        mass_g=float(mass_g),
        center_mm=np.asarray(center_mm, dtype=float),
        inertia_g_mm2_com=np.zeros((3, 3), dtype=float),
        inertia_model=inertia_model,
    )


def solid_cylinder_inertia_g_mm2(mass_g: float, radius_mm: float, height_mm: float) -> np.ndarray:
    transverse = mass_g * (3.0 * radius_mm**2 + height_mm**2) / 12.0
    axial = 0.5 * mass_g * radius_mm**2
    return np.diag([transverse, transverse, axial])


def load_printed_components() -> list[Component]:
    components = []
    for name in PRINTED_PARTS:
        mesh = trimesh.load(OUT_DIR / f"{name}.stl", force="mesh")
        mesh.density = DENSITY_G_MM3
        components.append(
            Component(
                name=name,
                mass_g=float(mesh.mass),
                center_mm=np.asarray(mesh.center_mass, dtype=float),
                inertia_g_mm2_com=np.asarray(mesh.moment_inertia, dtype=float),
                inertia_model="exact trimesh watertight STL mass properties at density 1.24e-3 g/mm^3",
            )
        )
    return components


def cad_reference_centers(printed: list[Component]) -> dict[str, np.ndarray]:
    harness = head_cad.mesh_path_tube(head_cad.tof_harness_points(), 0.8)
    coax = head_cad.mesh_path_tube(head_cad.antenna_coax_points(), 0.65)
    bracket = next(component for component in printed if component.name == "aida_head_tof_bracket")
    return {
        "fixed_components_remainder": FIXED_REMAINDER_CENTER_MM.copy(),
        "reference_head_ballast": np.asarray(head_cad.ballast_spec()["center"], dtype=float),
        "tof_sensor": np.asarray(head_cad.P.tof_center, dtype=float),
        "tof_harness": np.asarray(harness.center_mass, dtype=float),
        "antenna_coax": np.asarray(coax.center_mass, dtype=float),
        "epoxy": np.asarray(bracket.center_mm, dtype=float),
    }


def ballast_component() -> Component:
    spec = head_cad.ballast_spec()
    return Component(
        name="reference_head_ballast",
        mass_g=float(spec["mass_g"]),
        center_mm=np.asarray(spec["center"], dtype=float),
        inertia_g_mm2_com=solid_cylinder_inertia_g_mm2(
            float(spec["mass_g"]), float(spec["radius_mm"]), float(spec["height_mm"])
        ),
        inertia_model=(
            "solid lead cylinder from generate_head_parts.ballast_spec(): "
            f"radius {spec['radius_mm']} mm, height {spec['height_mm']} mm"
        ),
    )


def case_components(printed: list[Component], small_masses_g: dict[str, float]) -> list[Component]:
    centers = cad_reference_centers(printed)
    components = list(printed)
    components.append(
        point_component(
            "fixed_components_remainder",
            FIXED_REMAINDER_MASS_G,
            centers["fixed_components_remainder"],
            "measured lumped remainder point mass; self-inertia omitted, parallel-axis term included",
        )
    )
    components.append(ballast_component())
    for name, mass_g in small_masses_g.items():
        components.append(
            point_component(
                name,
                mass_g,
                centers[name],
                "small audit allowance point mass; self-inertia omitted, parallel-axis term included",
            )
        )
    return components


def combine_components(components: list[Component]) -> dict:
    total_mass_g = sum(component.mass_g for component in components)
    com_mm = sum(component.mass_g * component.center_mm for component in components) / total_mass_g
    inertia_g_mm2 = sum((component.inertia_about_g_mm2(com_mm) for component in components), np.zeros((3, 3)))
    inertia_kg_m2 = inertia_g_mm2 * G_MM2_TO_KG_M2
    return {
        "mass_g": float(total_mass_g),
        "com_mm": [float(value) for value in com_mm],
        "inertia_tensor_kg_m2_about_com": [[float(value) for value in row] for row in inertia_kg_m2],
        "diaginertia_kg_m2": [float(value) for value in np.diag(inertia_kg_m2)],
        "components": [
            {
                "name": component.name,
                "mass_g": component.mass_g,
                "center_mm": [float(value) for value in component.center_mm],
                "self_inertia_g_mm2_about_own_com": [
                    [float(value) for value in row] for row in component.inertia_g_mm2_com
                ],
                "inertia_model": component.inertia_model,
            }
            for component in components
        ],
    }


def comparison(case_name: str, computed: dict, checks: dict) -> dict:
    expected = checks["mass_com"][case_name]
    mass_delta_g = computed["mass_g"] - expected["mass_g"]
    com_z_delta_mm = computed["com_mm"][2] - expected["com_z_mm"]
    return {
        "expected_mass_g": float(expected["mass_g"]),
        "mass_delta_g": float(mass_delta_g),
        "mass_pass": abs(mass_delta_g) <= 0.01,
        "expected_com_z_mm": float(expected["com_z_mm"]),
        "com_z_delta_mm": float(com_z_delta_mm),
        "com_z_pass": abs(com_z_delta_mm) <= 0.01,
    }


def compute() -> dict:
    printed = load_printed_components()
    checks = json.loads(CHECKS_PATH.read_text())
    nominal = combine_components(case_components(printed, NOMINAL_SMALL_MASSES_G))
    conservative = combine_components(case_components(printed, CONSERVATIVE_SMALL_MASSES_G))
    result = {
        "metadata": {
            "coordinate_frame": "CAD/STL millimetres; z=0 at the outer sphere top; inertia output is kg*m^2 about the total center of mass",
            "printed_density_g_mm3": DENSITY_G_MM3,
            "printed_parts": list(PRINTED_PARTS),
            "fixed_components_remainder_model": (
                "6.69 g measured lumped remainder at (0, 0, 3.77) mm. "
                "It is modeled as a point mass because no component-level shape decomposition is available; "
                "self-inertia is therefore a lower bound and the parallel-axis contribution is exact."
            ),
            "small_component_model": (
                "ToF sensor, ToF harness, antenna coax, and epoxy are point masses at their CAD/reference-envelope "
                "centers. Their envelope self-inertia is negligible relative to their parallel-axis contribution."
            ),
            "ballast_model": "solid cylinder inertia using generate_head_parts.ballast_spec() radius 6.32 mm and height 4.0 mm",
            "source_checks": str(CHECKS_PATH.relative_to(ROOT)),
        },
        "nominal": nominal,
        "conservative": conservative,
        "checks_vs_v6_head_checks": {
            "nominal": comparison("nominal", nominal, checks),
            "conservative": comparison("conservative", conservative, checks),
        },
    }
    result["all_checks_pass"] = all(
        case["mass_pass"] and case["com_z_pass"] for case in result["checks_vs_v6_head_checks"].values()
    )
    return result


def main() -> int:
    result = compute()
    OUTPUT_PATH.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({
        "output": str(OUTPUT_PATH),
        "nominal_mass_g": result["nominal"]["mass_g"],
        "nominal_com_mm": result["nominal"]["com_mm"],
        "nominal_diaginertia_kg_m2": result["nominal"]["diaginertia_kg_m2"],
        "conservative_mass_g": result["conservative"]["mass_g"],
        "conservative_com_mm": result["conservative"]["com_mm"],
        "conservative_diaginertia_kg_m2": result["conservative"]["diaginertia_kg_m2"],
        "all_checks_pass": result["all_checks_pass"],
    }, indent=2))
    return 0 if result["all_checks_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
