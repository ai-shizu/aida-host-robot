#!/usr/bin/env python3
"""Run the v6 head 0.75 m drop FEA for the current exported STLs.

The material model, voxel hex meshing, load distribution, and wood/concrete
stopping-distance scaling reuse the v4 high-precision verification helpers so
the current results remain comparable with the earlier v6 audit.  Only the
current head geometry is solved here; the old workspace-local v4/v5 reference
meshes are not inputs to this script.
"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

import numpy as np
import trimesh
import skfem
from skfem.helpers import sym_grad, trace
from scipy.sparse.linalg import spsolve

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "cad" / "output"
INERTIA_PATH = ROOT / "cad" / "v6_verification" / "head_inertia_v6.json"
OUTPUT_PATH = ROOT / "cad" / "v6_verification" / "drop_fea_v6.json"
V4_HELPERS = ROOT / "cad" / "v4_verification" / "scripts" / "verify_v4_hp.py"

src = V4_HELPERS.read_text()
a = src.index("def stl_to_skfem_hex")
b = src.index("fea_res = {}")
ns = dict(np=np, trimesh=trimesh, skfem=skfem, sym_grad=sym_grad, trace=trace, spsolve=spsolve)
exec(src[a:b], ns)
stl_to_skfem_hex = ns["stl_to_skfem_hex"]
solve_hex_elasticity = ns["solve_hex_elasticity"]
p995_max = ns["p995_max"]

E_BULK = 3500.0
NU = 0.35
SIGMA_Y_XY = 50.0
SIGMA_Y_Z = 25.0
TAU_Y_Z = 18.0
EFF_STRUCT = 0.65
EFF_SHELL = 0.90
DROP_HEIGHT_M = 0.75
WOOD_STOP_M = 0.0020
CONCRETE_STOP_M = 0.0010


def orient(part: str, mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    oriented = mesh.copy()
    if part == "aida_head_cosmetic_front":
        # Legacy print/drop orientation: rotate the assembly frame so the
        # front face points upward before the lowest 4 mm is fixed.
        oriented.apply_transform(trimesh.transformations.rotation_matrix(-np.pi / 2.0, [1.0, 0.0, 0.0]))
    oriented.apply_translation([0.0, 0.0, -oriented.bounds[0][2]])
    return oriented


def drop_case(path: Path, part: str, mass_g: float) -> dict:
    pitch, e_fac, f_frac = (1.8, EFF_SHELL, 1.00) if "cosmetic" in part else (2.0, EFF_STRUCT, 0.71)
    kinetic_energy_j = mass_g / 1000.0 * 9.81 * DROP_HEIGHT_M
    force_wood_n = 2.0 * kinetic_energy_j / WOOD_STOP_M
    force_concrete_n = 2.0 * kinetic_energy_j / CONCRETE_STOP_M
    mesh_hex, _ = stl_to_skfem_hex(str(path), pitch)
    points = mesh_hex.p.T
    fix = np.where(points[:, 2] <= points[:, 2].min() + 4.0)[0]
    load = np.where(points[:, 2] >= points[:, 2].max() - 4.0)[0]
    applied_force = force_wood_n * f_frac
    forces = {int(node): (0.0, 0.0, -applied_force / len(load)) for node in load}
    _u, vm, sz, tz = solve_hex_elasticity(mesh_hex, E_BULK * e_fac, NU, fix, forces)
    vm995 = p995_max(vm)[0]
    sz995 = p995_max(sz)[0]
    tz995 = p995_max(tz)[0]
    sf_wood = min(
        SIGMA_Y_XY / max(vm995, 1e-6),
        SIGMA_Y_Z / max(sz995, 1e-6),
        TAU_Y_Z / max(tz995, 1e-6),
    )
    sf_concrete = sf_wood * force_wood_n / force_concrete_n
    return {
        "part": part,
        "mass_g": float(mass_g),
        "hexes": int(mesh_hex.t.shape[1]),
        "F_wood_N": round(float(applied_force), 1),
        "vm995_MPa": round(float(vm995), 2),
        "sz995_MPa": round(float(sz995), 2),
        "tz995_MPa": round(float(tz995), 2),
        "SF_wood": round(float(sf_wood), 3),
        "SF_concrete": round(float(sf_concrete), 3),
        "pass_SF_concrete_gt_1": bool(sf_concrete > 1.0),
        "z_extent_mm": round(float(points[:, 2].max() - points[:, 2].min()), 2),
    }


def main() -> int:
    inertia = json.loads(INERTIA_PATH.read_text())
    cases = {
        "v6_1_nominal": float(inertia["nominal"]["mass_g"]),
        "v6_1_conservative": float(inertia["conservative"]["mass_g"]),
    }
    rows = []
    with tempfile.TemporaryDirectory(prefix="aida_v6_drop_") as tmp:
        tmpdir = Path(tmp)
        oriented_paths = {}
        for part in ("aida_head_core_m15x3", "aida_head_cosmetic_front"):
            mesh = trimesh.load(OUT_DIR / f"{part}.stl", force="mesh")
            oriented = orient(part, mesh)
            path = tmpdir / f"{part}_oriented.stl"
            oriented.export(path)
            oriented_paths[part] = path
        for case_name, mass_g in cases.items():
            for part, path in oriented_paths.items():
                row = drop_case(path, part, mass_g)
                row["case"] = case_name
                rows.append(row)
                print(row, flush=True)

    result = {
        "schema": "drop_fea_v6/v2",
        "generated_by": "cad/v6_verification/drop_fea_v6.py",
        "method": {
            "source": "v4 high-precision LC3 voxel-hex linear elasticity helper, current v6 STL geometry",
            "drop_height_m": DROP_HEIGHT_M,
            "wood_stop_m": WOOD_STOP_M,
            "concrete_stop_m": CONCRETE_STOP_M,
            "material": {"E_bulk_MPa": E_BULK, "nu": NU, "sigma_y_xy_MPa": SIGMA_Y_XY, "sigma_y_z_MPa": SIGMA_Y_Z, "tau_y_z_MPa": TAU_Y_Z},
            "effective_modulus_factors": {"structural_core": EFF_STRUCT, "cosmetic_shell": EFF_SHELL},
            "stress_percentile": 99.5,
            "pass_criterion": "SF_concrete > 1.0, matching the reference boundary stated in the v6 audit",
        },
        "inputs": {
            "head_inertia_json": str(INERTIA_PATH),
            "parts": ["aida_head_core_m15x3", "aida_head_cosmetic_front"],
            "mass_cases_g": cases,
        },
        "rows": rows,
        "pass_summary": {
            "per_case": {
                case_name: all(row["pass_SF_concrete_gt_1"] for row in rows if row["case"] == case_name)
                for case_name in cases
            },
        },
    }
    result["pass_summary"]["all_cases_pass"] = all(result["pass_summary"]["per_case"].values())
    OUTPUT_PATH.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"output": str(OUTPUT_PATH), "pass_summary": result["pass_summary"]}, indent=2))
    return 0 if result["pass_summary"]["all_cases_pass"] else 2


if __name__ == "__main__":
    sys.exit(main())
