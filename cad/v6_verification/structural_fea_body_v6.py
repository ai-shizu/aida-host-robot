#!/usr/bin/env python3
"""Hollow tetrahedral structural screening for the production body print parts.

This replaces the legacy filled-voxel hex screening with gmsh tetrahedral
meshes of the hollow STEP B-reps.  Load cases LC1/LC2 retain the v3 service
loads and selection logic so the results remain comparable, while the mesh,
force balance, and multi-resolution convergence evidence are now explicit.
"""

from __future__ import annotations

import json
import math
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parent))
from drop_fea_v6 import (  # noqa: E402
    EFF_STRUCT,
    E_BULK,
    NU,
    OUT_DIR,
    SIGMA_Y_XY,
    SIGMA_Y_Z,
    TAU_Y_Z,
    UTILIZATION_CONVERGENCE_KEYS,
    material_utilization_keys,
    mesh_step,
    percentile995,
    solve_linear,
)

ROOT = Path(__file__).resolve().parents[2]
OUTPUT_PATH = ROOT / "cad" / "v6_verification" / "structural_fea_body_v6.json"

T_SERVO_NMM = 215.7
T_MOTOR_STALL_NMM = 78.5
T_MOTOR_SHOCK_NMM = 157.0

TORQUE_CASES = {
    "aida_diff_mast_servo_shaft": {
        "mesh_pairs": ((0.55, 1.10), (0.40, 0.80), (0.28, 0.56), (0.20, 0.40)),
        "fixed_bottom_height_mm": 4.5,
        "load_top_height_mm": 4.5,
    },
    "aida_diff_mast_horn_coupler": {
        # The first refinement pair is only marginally outside the 5% stress
        # convergence gate (about 5.1%).  Its stresses are tiny and the solve
        # is cheap, so resolve the numerics rather than weakening the gate.
        "mesh_pairs": ((0.36, 0.72), (0.25, 0.50), (0.18, 0.36)),
        "fixed_bottom_height_mm": 4.0,
        "load_top_height_mm": 3.5,
    },
    "aida_diff_mast_cap_m15x3": {
        "mesh_pairs": ((0.40, 0.80), (0.28, 0.56), (0.20, 0.40)),
        "fixed_bottom_height_mm": 4.5,
        "load_top_height_mm": 6.0,
    },
}

LOWER_MESH_PAIRS = ((0.85, 1.70), (0.62, 1.24), (0.45, 0.90))


def force_vector(mesh, nodal_forces: dict[int, tuple[float, float, float]]):
    rhs = np.zeros(3 * len(mesh.p.T))
    for node, force in nodal_forces.items():
        for axis in range(3):
            rhs[3 * int(node) + axis] += force[axis]
    return rhs


def stress_safety(result):
    weights = result["element_volumes"]
    vm995 = percentile995(result["vm"], weights)
    sz995 = percentile995(result["sz"], weights)
    tz995 = percentile995(result["tz"], weights)
    sf_xy = SIGMA_Y_XY / max(vm995, 1e-9)
    sf_z = min(SIGMA_Y_Z / max(sz995, 1e-9), TAU_Y_Z / max(tz995, 1e-9))
    xy_utilization = vm995 / SIGMA_Y_XY
    z_normal_utilization = sz995 / SIGMA_Y_Z
    z_shear_utilization = tz995 / TAU_Y_Z
    z_utilization = max(z_normal_utilization, z_shear_utilization)
    return {
        "vm995_MPa": round(float(vm995), 5),
        "sz995_MPa": round(float(sz995), 5),
        "tz995_MPa": round(float(tz995), 5),
        "xy_utilization": round(float(xy_utilization), 7),
        "z_normal_utilization": round(float(z_normal_utilization), 7),
        "z_shear_utilization": round(float(z_shear_utilization), 7),
        "z_interlayer_utilization": round(float(z_utilization), 7),
        "SF_xy": round(float(sf_xy), 5),
        "SF_z_interlayer": round(float(sf_z), 5),
        "SF_min": round(float(min(sf_xy, sf_z)), 5),
    }


def solve_static(mesh, rhs, fixed_nodes, elastic_modulus=E_BULK * EFF_STRUCT):
    # solve_linear constrains degrees of freedom, not node numbers.  Passing
    # node ids directly would clamp only the x translational dof of unrelated
    # low-numbered nodes and silently leave the intended section free.
    fixed_nodes = np.asarray(fixed_nodes, dtype=int)
    fixed = (fixed_nodes[:, None] * 3 + np.arange(3)[None, :]).ravel()
    result = solve_linear(mesh, elastic_modulus, rhs, fixed)
    row = stress_safety(result)
    row.update(
        {
            "nodes": int(len(mesh.p.T)),
            "tetrahedra": int(len(mesh.t.T)),
            "degrees_of_freedom": int(result["degrees_of_freedom"]),
            "solve_seconds": round(float(result["solve_seconds"]), 5),
            "fixed_nodes": int(len(fixed_nodes)),
            "max_displacement_mm": round(float(np.linalg.norm(result["u"], axis=1).max()), 5),
            "free_residual_inf_n": float(result["free_residual_inf_n"]),
        }
    )
    applied = result["applied_force_sum_n"]
    reaction = result["fixed_reaction_sum_n"]
    row["force_balance_error_n"] = round(float(np.linalg.norm(applied + reaction, ord=np.inf)), 8)
    return row


def torque_forces(mesh, torque_nmm: float, load_top_height_mm: float):
    points = mesh.p.T
    zmax = points[:, 2].max()
    load = np.where(points[:, 2] >= zmax - load_top_height_mm)[0]
    radial = np.hypot(points[load, 0], points[load, 1])
    valid = radial > 1.0
    load = load[valid]
    radial = radial[valid]
    if len(load) < 3:
        raise RuntimeError("torque load patch has fewer than three radial nodes")
    denominator = float(np.sum(radial**2))
    forces = {}
    for node, radius in zip(load, radial):
        tangential = torque_nmm * radius / denominator
        angle = math.atan2(points[node, 1], points[node, 0])
        forces[int(node)] = (-tangential * math.sin(angle), tangential * math.cos(angle), 0.0)
    return forces, len(load)


def solve_torque_case(part: str, spec: dict, mesh_pair):
    mesh, mesh_seconds, _mesh_frame = mesh_step(OUT_DIR / f"{part}.step", mesh_pair[0], mesh_pair[1], 0.0)
    points = mesh.p.T
    fixed = np.where(points[:, 2] <= points[:, 2].min() + spec["fixed_bottom_height_mm"])[0]
    forces, load_nodes = torque_forces(mesh, T_SERVO_NMM, spec["load_top_height_mm"])
    row = solve_static(mesh, force_vector(mesh, forces), fixed)
    row.update(
        {
            "load": "HS-5065MG stall torque 215.7 N·mm",
            "load_nodes": int(load_nodes),
            "mesh_hmin_mm": mesh_pair[0],
            "mesh_hmax_mm": mesh_pair[1],
            "mesh_seconds": round(mesh_seconds, 5),
        }
    )
    return row


def solve_lower_chassis(mesh_pair):
    part = "aida_diff_lower_chassis"
    mesh, mesh_seconds, _mesh_frame = mesh_step(OUT_DIR / f"{part}.step", mesh_pair[0], mesh_pair[1], 0.0)
    points = mesh.p.T
    fixed = np.where(points[:, 2] >= points[:, 2].max() - 3.0)[0]
    load = np.where((points[:, 2] <= points[:, 2].min() + 18.0) & (np.abs(points[:, 1]) >= 10.0))[0]
    if len(load) < 3:
        raise RuntimeError("lower-chassis load patch has fewer than three nodes")
    force_each = (2.0 * (T_MOTOR_SHOCK_NMM / 10.0)) / len(load)
    forces = {}
    for node in load:
        sign = 1.0 if points[node, 0] >= 0.0 else -1.0
        forces[int(node)] = (0.0, 0.0, sign * force_each)
    row = solve_static(mesh, force_vector(mesh, forces), fixed)
    z_wall = (18.0 * 2.5**2) / 6.0
    stress_stall = (T_MOTOR_STALL_NMM / 10.0) * 6.0 / z_wall
    stress_shock = (T_MOTOR_SHOCK_NMM / 10.0) * 6.0 / z_wall
    cradle_sf_stall = SIGMA_Y_Z / stress_stall
    cradle_sf_shock = SIGMA_Y_Z / stress_shock
    row.update(
        {
            "load": "two MG12A06E motors at 2x stall shock, 157 N·mm each, plus cradle cantilever bound",
            "mesh_hmin_mm": mesh_pair[0],
            "mesh_hmax_mm": mesh_pair[1],
            "mesh_seconds": round(mesh_seconds, 5),
            "load_nodes": int(len(load)),
            "cradle_bending_stall_MPa": round(float(stress_stall), 5),
            "cradle_bending_2xshock_MPa": round(float(stress_shock), 5),
            "cradle_SF_stall": round(float(cradle_sf_stall), 5),
            "cradle_SF_2xshock": round(float(cradle_sf_shock), 5),
        }
    )
    row["combined_SF_min"] = round(float(min(row["SF_min"], cradle_sf_shock)), 5)
    return row


def solve_torque_job(job):
    part, spec, mesh_pair = job
    return part, mesh_pair, solve_torque_case(part, spec, mesh_pair)


def solve_lower_job(mesh_pair):
    return mesh_pair, solve_lower_chassis(mesh_pair)


def convergence_rows(coarse, fine):
    out = {}
    for key in UTILIZATION_CONVERGENCE_KEYS:
        rel = abs(fine[key] - coarse[key]) / max(abs(fine[key]), 1e-9)
        out[key + "_relative_change"] = round(float(rel), 6)
    keys = material_utilization_keys(fine)
    out["material_utilization_keys"] = list(keys)
    out["mesh_converged_lt_5_percent"] = all(out[key + "_relative_change"] < 0.05 for key in keys)
    return out


def press_fit_analysis():
    mesh = trimesh.load(OUT_DIR / "aida_diff_upper_frame.stl", force="mesh").copy()
    mesh.apply_translation([0.0, 0.0, -mesh.bounds[0, 2]])
    section = mesh.section(plane_origin=[0.0, 0.0, 54.0], plane_normal=[0.0, 0.0, 1.0])
    vertices = section.vertices[:, :2]
    outer_diameter = 2.0 * float(np.percentile(np.hypot(vertices[:, 0], vertices[:, 1]), 95))
    inner_diameter = 19.000
    inner_radius = inner_diameter / 2.0
    outer_radius = outer_diameter / 2.0
    wall = outer_radius - inner_radius
    k_lame = (outer_radius**2 + inner_radius**2) / (outer_radius**2 - inner_radius**2)
    elastic_tower = E_BULK * (0.90 if wall <= 3.5 else EFF_STRUCT)

    def scenario(name, bore_diameter):
        interference = max(0.0, inner_diameter - bore_diameter)
        if interference == 0.0:
            pressure = hoop = vm = 0.0
            sf = 999.0
        else:
            pressure = (interference / 2.0) * elastic_tower / (inner_radius * (k_lame + NU))
            hoop = pressure * k_lame
            vm = math.sqrt(hoop**2 + pressure**2 + hoop * pressure)
            sf = SIGMA_Y_XY / vm
        return {
            "scenario": name,
            "bore_diameter_mm": round(float(bore_diameter), 5),
            "diametral_interference_mm": round(float(interference), 5),
            "contact_pressure_MPa": round(float(pressure), 5),
            "hoop_stress_MPa": round(float(hoop), 5),
            "von_mises_MPa": round(float(vm), 5),
            "SF_hoop": round(float(sf), 5),
            "pass_SF_gt_2": bool(sf > 2.0),
        }

    nominal = 18.900
    compensated = nominal + 2.0 * 0.08
    shrink = 0.004
    rows = [
        scenario("nominal bore without compensation or shrink", nominal),
        scenario("nominal bore with 0.4 percent PLA shrink", nominal * (1.0 - shrink)),
        scenario("current xy hole compensation +0.08 mm radius with 0.4 percent shrink", compensated * (1.0 - shrink)),
    ]
    return {
        "method": "Lame thick-cylinder comparative screen for rigid steel 6800ZZ OD 19.000 mm in PLA tower",
        "tower_outer_diameter_mm": round(float(outer_diameter), 5),
        "tower_wall_mm": round(float(wall), 5),
        "k_lame": round(float(k_lame), 5),
        "elastic_tower_MPa": round(float(elastic_tower), 5),
        "rows": rows,
        "pass": bool(all(row["pass_SF_gt_2"] for row in rows)),
    }


def magnet_preload_analysis():
    ceiling_mm = 1.5
    force_operating_n = 0.526
    force_snap_n = 25.0
    stress_operating = 0.75 * force_operating_n / (math.pi * ceiling_mm**2)
    stress_snap = 0.75 * force_snap_n / (math.pi * ceiling_mm**2)
    sf_operating = SIGMA_Y_Z / stress_operating
    sf_snap = SIGMA_Y_Z / stress_snap
    return {
        "method": "clamped-plate ceiling comparative bound used in the v3 audit",
        "stress_operating_MPa": round(float(stress_operating), 6),
        "stress_snap_MPa": round(float(stress_snap), 5),
        "SF_operating": round(float(sf_operating), 5),
        "SF_snap_handling": round(float(sf_snap), 5),
        "pass": bool(sf_operating > 2.0 and sf_snap > 1.0),
    }


def main() -> int:
    started = time.time()
    cases = {}
    convergence = {}
    torque_results = {}
    lower_results = {}
    jobs = [(part, spec, pair) for part, spec in TORQUE_CASES.items() for pair in spec["mesh_pairs"]]
    with ProcessPoolExecutor(max_workers=len(jobs) + len(LOWER_MESH_PAIRS)) as pool:
        futures = [pool.submit(solve_torque_job, job) for job in jobs]
        futures.extend(pool.submit(solve_lower_job, pair) for pair in LOWER_MESH_PAIRS)
        for future in as_completed(futures):
            result = future.result()
            if len(result) == 3:
                part, mesh_pair, row = result
                torque_results[(part, mesh_pair)] = row
            else:
                mesh_pair, row = result
                lower_results[mesh_pair] = row

    for part, spec in TORQUE_CASES.items():
        levels = [torque_results[(part, pair)] for pair in spec["mesh_pairs"]]
        coarse = levels[-2]
        fine = levels[-1]
        cases[f"LC1_servo_stall_{part}"] = {
            "mesh_levels": levels,
            "coarse": coarse,
            "fine": fine,
            "pass": bool(fine["SF_min"] > 2.0 and fine["force_balance_error_n"] < 1e-3),
        }
        convergence[part] = convergence_rows(coarse, fine)

    coarse_lower = lower_results[LOWER_MESH_PAIRS[-2]]
    fine_lower = lower_results[LOWER_MESH_PAIRS[-1]]
    cases["LC2_motor_shock_aida_diff_lower_chassis"] = {
        "mesh_levels": [lower_results[pair] for pair in LOWER_MESH_PAIRS],
        "coarse": coarse_lower,
        "fine": fine_lower,
        "pass": bool(fine_lower["combined_SF_min"] > 2.0 and fine_lower["force_balance_error_n"] < 1e-3),
    }
    convergence["aida_diff_lower_chassis"] = convergence_rows(coarse_lower, fine_lower)

    pin_force = (T_SERVO_NMM / 4.95) / 2.0
    pin_bearing = pin_force / (3.2 * 3.35)
    analytical = {
        "LC1_cross_pin_bearing": {
            "force_per_side_N": round(float(pin_force), 5),
            "bearing_stress_MPa": round(float(pin_bearing), 5),
            "SF": round(float(SIGMA_Y_XY / pin_bearing), 5),
            "pass": bool(SIGMA_Y_XY / pin_bearing > 2.0),
        },
        "LC4_magnet_preload_head_core": magnet_preload_analysis(),
        "LC5_bearing_pressfit_upper_frame": press_fit_analysis(),
    }

    mesh_convergence_pass = all(row["mesh_converged_lt_5_percent"] for row in convergence.values())
    fea_pass = all(case["pass"] for case in cases.values())
    analytical_pass = all(row["pass"] for row in analytical.values())
    result = {
        "schema": "structural_fea_body_v6/v1",
        "generated_by": "cad/v6_verification/structural_fea_body_v6.py",
        "method": {
            "mesh": "gmsh tetrahedral hollow STEP mesh; no voxel filling",
            "solver": "scikit-fem TetP1 linear elasticity",
            "stress_percentile": 99.5,
            "pass_criterion": "service-load SF > 2.0, force balance residual < 1e-3 N, final-refinement material failure-mode utilization change <5% (modes within half of controlling utilization)",
            "limitations": [
                "Linear static comparative screening; it is not nonlinear contact, fatigue, creep, or impact certification.",
                "LC1/LC2 load-patch selection follows the v3 audit so results remain comparable; exact screw/horn contact pressure is not modeled.",
            ],
        },
        "cases": cases,
        "mesh_convergence": convergence,
        "analytical_cases": analytical,
        "pass_summary": {
            "fea_cases_pass": bool(fea_pass),
            "mesh_convergence_pass": bool(mesh_convergence_pass),
            "analytical_cases_pass": bool(analytical_pass),
            "all_cases_pass": bool(fea_pass and mesh_convergence_pass and analytical_pass),
        },
        "runtime_seconds": round(time.time() - started, 5),
    }
    OUTPUT_PATH.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"output": str(OUTPUT_PATH), "pass_summary": result["pass_summary"], "runtime_seconds": result["runtime_seconds"]}, indent=2))
    return 0 if result["pass_summary"]["all_cases_pass"] else 2


if __name__ == "__main__":
    sys.exit(main())
