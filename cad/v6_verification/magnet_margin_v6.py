#!/usr/bin/env python3
"""Regenerate v6 magnet-retention margins from current head mass properties.

The calculation is intentionally small and explicit.  It first reproduces the
legacy 09:51 JSON cases.  The output file is written only when that
reproduction check passes.
"""

from __future__ import annotations

import argparse
import json
import sys
import warnings
from pathlib import Path

import numpy as np
import magpylib as mp
from magpylib_force import getFT

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INERTIA = ROOT / "cad" / "v6_verification" / "head_inertia_v6.json"
DEFAULT_CHECKS = ROOT / "cad" / "v6_verification" / "v6_head_checks.json"
DEFAULT_OUTPUT = ROOT / "cad" / "v6_verification" / "magnet_margin_v6.json"

G = 9.81
PULL_N35_N = 1.0408
# This radius is reverse-engineered from the legacy lateral margins.  It is
# not the 0.075 m outer sphere radius used by scripts/magnet_sweep.py.
EFFECTIVE_RADIUS_M = 0.077586
EFFECTIVE_RADIUS_INTERVAL_M = [0.07758520856392213, 0.07758689949434751]
OFFSETS_MM = [5, 10, 15, 20]
MUS = [0.05, 0.08]

# Fixed purchased-coupling geometry from the v3/v4 CAD audit.  Resin and the
# acrylic sphere are nonmagnetic, so the CAD face-to-face distance is the
# magnetic separation in the surface-charge model.
MAGNET_DIAMETER_M = 0.015
MAGNET_THICKNESS_M = 0.003
MAGNET_CENTER_SPACING_M = 0.0165
N35_CONSERVATIVE_REMANENCE_T = 1.17
MEASURED_NOMINAL_CENTER_FORCE_N = 1.01
FORCE_MESH_PRODUCTION = 3000
FORCE_MESH_CONVERGENCE_CHECK = 1000
FORCE_FD_EPS_M = 2.0e-4

# Legacy rows transcribed from the now-unavailable magnet_sweep.json.  They are
# retained only as an independent regression comparison; production margins are
# regenerated below from the cylinder surface-charge model.
LEGACY_EMBEDDED_CURVE_ROWS = [
    {"offset_mm": 0.0, "fz_attraction_n": 1.0061254743491461, "x_restoring_n": -1.6292522886374172e-14, "y_restoring_n": 1.4316340810321265e-14},
    {"offset_mm": 5.0, "fz_attraction_n": 0.9293370656381584, "x_restoring_n": 0.19029842594083818, "y_restoring_n": 0.39681990686933505},
    {"offset_mm": 10.0, "fz_attraction_n": 0.7587358203075891, "x_restoring_n": 0.2989928491209708, "y_restoring_n": 0.5658508636392776},
    {"offset_mm": 15.0, "fz_attraction_n": 0.577526597676557, "x_restoring_n": 0.3422787090724029, "y_restoring_n": 0.49276494529883763},
    {"offset_mm": 20.0, "fz_attraction_n": 0.39385564516146226, "x_restoring_n": 0.3587884946285124, "y_restoring_n": 0.3207437725309694},
]

# Legacy reference transcribed from magnet_margin_v6.json at commit ea288c3.
# Keeping it here makes the reproduction gate meaningful after regeneration.
PREVIOUS_CASES = {
    "v5_59.67": {
        "weight_N": 0.5854, "pull_over_weight_N35_1.0408": 1.778, "pull_over_weight_Br1.17_1.0061": 1.719,
        "normal_center_N": 1.6262, "x5_margin_vs_downslope": 5.045, "y5_margin_vs_downslope": 10.519,
        "x10_margin_vs_downslope": 3.963, "y10_margin_vs_downslope": 7.5, "x15_margin_vs_downslope": 3.024,
        "y15_margin_vs_downslope": 4.354, "x20_margin_vs_downslope": 2.378, "y20_margin_vs_downslope": 2.126,
        "breakaway_accel_mu0.05": 1.363, "breakaway_accel_mu0.08": 2.18,
    },
    "v6_nominal_67.354": {
        "weight_N": 0.6607, "pull_over_weight_N35_1.0408": 1.575, "pull_over_weight_Br1.17_1.0061": 1.523,
        "normal_center_N": 1.7016, "x5_margin_vs_downslope": 4.469, "y5_margin_vs_downslope": 9.319,
        "x10_margin_vs_downslope": 3.511, "y10_margin_vs_downslope": 6.644, "x15_margin_vs_downslope": 2.679,
        "y15_margin_vs_downslope": 3.857, "x20_margin_vs_downslope": 2.106, "y20_margin_vs_downslope": 1.883,
        "breakaway_accel_mu0.05": 1.263, "breakaway_accel_mu0.08": 2.021,
    },
    "v6_conservative_68.354": {
        "weight_N": 0.6706, "pull_over_weight_N35_1.0408": 1.552, "pull_over_weight_Br1.17_1.0061": 1.5,
        "normal_center_N": 1.7114, "x5_margin_vs_downslope": 4.404, "y5_margin_vs_downslope": 9.183,
        "x10_margin_vs_downslope": 3.459, "y10_margin_vs_downslope": 6.547, "x15_margin_vs_downslope": 2.64,
        "y15_margin_vs_downslope": 3.801, "x20_margin_vs_downslope": 2.076, "y20_margin_vs_downslope": 1.856,
        "breakaway_accel_mu0.05": 1.252, "breakaway_accel_mu0.08": 2.003,
    },
    "ref_46.16": {
        "weight_N": 0.4528, "pull_over_weight_N35_1.0408": 2.298, "pull_over_weight_Br1.17_1.0061": 2.222,
        "normal_center_N": 1.4936, "x5_margin_vs_downslope": 6.521, "y5_margin_vs_downslope": 13.598,
        "x10_margin_vs_downslope": 5.123, "y10_margin_vs_downslope": 9.695, "x15_margin_vs_downslope": 3.91,
        "y15_margin_vs_downslope": 5.629, "x20_margin_vs_downslope": 3.074, "y20_margin_vs_downslope": 2.748,
        "breakaway_accel_mu0.05": 1.618, "breakaway_accel_mu0.08": 2.589,
    },
}

LEGACY_MASSES_G = {
    "v5_59.67": 59.67,
    "v6_nominal_67.354": 67.35447238928347,
    "v6_conservative_68.354": 68.35447238928347,
    "ref_46.16": 46.16,
}

PASS_CRITERIA = {
    "pull_over_weight_N35_1.0408": "> 1.0",
    "pull_over_weight_Br1.17_1.0061": "> 1.0",
    "all_lateral_margins_vs_downslope": "> 1.0 at 5, 10, 15, and 20 mm in x and y",
    "breakaway_accel_mu0.05_and_mu0.08": "reported only; no numerical threshold is stated in docs/",
    "justification": [
        "docs/v6_head_sensors_audit_2026-12-31.md states that the old file is not current evidence and asks for hold/weight and lateral restore ratios, but gives no higher magnet-specific threshold.",
        "docs/v6_head_sensors_audit_2026-12-31.md uses SF > 1.0 as a reference pass boundary for drop cases while stating that no explicit limit exists. docs/v3_high_precision_validation_20261229.md treats magnet normal-force dispersion separately with a 0.95 N manufacturing check.",
        "A ratio named margin or pull/weight is physically insufficient at 1.0, so this script uses strict unit-margin pass gates and does not invent an undocumented safety factor.",
    ],
}


def load_json(path: Path):
    return json.loads(path.read_text())


def magnet_cylinder(x_m: float, y_m: float, z_m: float):
    return mp.magnet.Cylinder(
        dimension=(MAGNET_DIAMETER_M, MAGNET_THICKNESS_M),
        polarization=(0.0, 0.0, N35_CONSERVATIVE_REMANENCE_T),
        position=(x_m, y_m, z_m),
    )


def pair_force(gap_m: float, dx_m: float, dy_m: float, meshing: int):
    """Total force on the two head-side magnets from the two mast-side magnets."""
    sources = []
    targets = []
    for x_m in (-MAGNET_CENTER_SPACING_M / 2.0, MAGNET_CENTER_SPACING_M / 2.0):
        sources.append(magnet_cylinder(x_m, 0.0, 0.0))
        target = magnet_cylinder(x_m + dx_m, dy_m, gap_m + MAGNET_THICKNESS_M)
        target.meshing = meshing
        targets.append(target)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        force_torque = getFT(sources, targets, eps=FORCE_FD_EPS_M, squeeze=False)
    return np.sum(force_torque[:, 0, :], axis=0)


def compute_curve(gap_mm: float, meshing: int = FORCE_MESH_PRODUCTION):
    gap_m = gap_mm / 1000.0
    rows = []
    for offset_mm in [0.0] + [float(v) for v in OFFSETS_MM]:
        offset_m = offset_mm / 1000.0
        x_force = pair_force(gap_m, offset_m, 0.0, meshing)
        y_force = pair_force(gap_m, 0.0, offset_m, meshing)
        rows.append(
            {
                "offset_mm": float(offset_mm),
                # Legacy margin rows used the along-row (x) normal attraction.
                # The across-row attraction is retained explicitly because it
                # differs materially at large offsets even though it is not the
                # normal-center pull gate.
                "fz_attraction_n": float(max(0.0, -x_force[2])),
                "fz_attraction_x_offset_n": float(max(0.0, -x_force[2])),
                "fz_attraction_y_offset_n": float(max(0.0, -y_force[2])),
                "x_restoring_n": float(-x_force[0]),
                "y_restoring_n": float(-y_force[1]),
                "x_force_on_head_magnets_n": [float(v) for v in x_force],
                "y_force_on_head_magnets_n": [float(v) for v in y_force],
            }
        )
    return rows


def mesh_convergence_report(gap_mm: float, production_rows=None):
    coarse = curve_by_offset(compute_curve(gap_mm, FORCE_MESH_CONVERGENCE_CHECK))
    fine = curve_by_offset(production_rows) if production_rows is not None else curve_by_offset(compute_curve(gap_mm, FORCE_MESH_PRODUCTION))
    rows = []
    checks = [(0, "fz_attraction_n"), (20, "fz_attraction_n"), (20, "x_restoring_n"), (20, "y_restoring_n")]
    for offset, key in checks:
        coarse_value = coarse[offset][key]
        fine_value = fine[offset][key]
        rel = abs(fine_value - coarse_value) / max(abs(fine_value), 1e-12)
        rows.append(
            {
                "offset_mm": offset,
                "quantity": key,
                "mesh1000": float(coarse_value),
                "mesh3000": float(fine_value),
                "relative_change": float(rel),
                "pass": bool(rel < 0.005),
            }
        )
    return {
        "method": "magpylib-force target discretization convergence, 1000 versus 3000 target cells per magnet",
        "rows": rows,
        "pass": bool(all(row["pass"] for row in rows)),
    }


def legacy_curve_comparison(curve):
    rows = []
    for legacy in LEGACY_EMBEDDED_CURVE_ROWS:
        offset = int(round(legacy["offset_mm"]))
        current = curve[offset]
        row = {"offset_mm": float(offset)}
        worst = 0.0
        for key in ("fz_attraction_n", "x_restoring_n", "y_restoring_n"):
            denominator = max(abs(float(legacy[key])), 1e-9)
            rel = abs(float(current[key]) - float(legacy[key])) / denominator if denominator > 1e-8 else abs(float(current[key]) - float(legacy[key]))
            row[key + "_relative_difference"] = float(rel)
            worst = max(worst, rel)
        row["max_relative_difference"] = float(worst)
        row["pass"] = bool(worst < 0.01)
        rows.append(row)
    return {
        "comparison": "regenerated Br=1.17 T surface-charge curve versus transcribed legacy magnet_sweep rows; informational regression check, 1% tolerance",
        "rows": rows,
        "pass": bool(all(row["pass"] for row in rows)),
    }


def curve_by_offset(rows):
    return {int(round(row["offset_mm"])): row for row in rows}


def round3(value: float) -> float:
    return round(value, 3)


def compute_case(mass_g: float, curve, com_mm=None):
    mass_kg = mass_g / 1000.0
    weight = mass_kg * G
    center_pull_br117 = curve[0]["fz_attraction_n"]
    normal_center = weight + PULL_N35_N
    out = {
        "weight_N": round(weight, 4),
        "pull_over_weight_N35_1.0408": round3(PULL_N35_N / weight),
        "pull_over_weight_Br1.17_1.0061": round3(center_pull_br117 / weight),
        "pull_over_weight_Br1.17_surface_model": round3(center_pull_br117 / weight),
        "normal_center_N": round(normal_center, 4),
    }
    lateral_keys = []
    lateral_com_keys = []
    horizontal_com_mm = None
    if com_mm is not None:
        horizontal_com_mm = float((float(com_mm[0]) ** 2 + float(com_mm[1]) ** 2) ** 0.5)
        out["horizontal_com_mm"] = round(horizontal_com_mm, 5)
    for off_mm in OFFSETS_MM:
        downslope = weight * (off_mm / 1000.0) / EFFECTIVE_RADIUS_M
        row = curve[off_mm]
        for axis in ("x", "y"):
            key = f"{axis}{off_mm}_margin_vs_downslope"
            out[key] = round3(row[f"{axis}_restoring_n"] / downslope)
            lateral_keys.append(key)
        if horizontal_com_mm is not None:
            # First-order conservative gravity bias: align the horizontal CoM
            # with the magnetic offset direction.  The magnetic restoring
            # force still comes from the geometric magnet offset, while the
            # gravity demand uses offset + horizontal CoM.  This is the small-
            # angle rolling-head torque balance; it is intentionally worst-
            # direction rather than a claim that the CoM is always aligned.
            effective_offset_mm = off_mm + horizontal_com_mm
            downslope_com = weight * (effective_offset_mm / 1000.0) / EFFECTIVE_RADIUS_M
            out[f"offset{off_mm}_effective_worst_mm"] = round(effective_offset_mm, 5)
            for axis in ("x", "y"):
                key = f"{axis}{off_mm}_margin_vs_downslope_com_worst"
                out[key] = round3(row[f"{axis}_restoring_n"] / downslope_com)
                lateral_com_keys.append(key)
    for mu in MUS:
        out[f"breakaway_accel_mu{mu}"] = round3(mu * normal_center / mass_kg)
    out["pass_flags"] = {
        "pull_over_weight_N35_gt_1": out["pull_over_weight_N35_1.0408"] > 1.0,
        "pull_over_weight_Br1.17_gt_1": out["pull_over_weight_Br1.17_1.0061"] > 1.0,
        "all_lateral_margins_gt_1": all(out[key] > 1.0 for key in lateral_keys),
    }
    if lateral_com_keys:
        out["pass_flags"]["all_lateral_margins_com_worst_gt_1"] = all(out[key] > 1.0 for key in lateral_com_keys)
    out["pass"] = all(out["pass_flags"].values())
    return out


def reproduction_check(curve):
    details = {}
    for name, stored in PREVIOUS_CASES.items():
        computed = compute_case(LEGACY_MASSES_G[name], curve)
        deltas = {}
        for key, stored_value in stored.items():
            computed_value = computed[key]
            deltas[key] = abs(computed_value - stored_value)
        deltas = {}
        for key, stored_value in stored.items():
            computed_value = computed[key]
            deltas[key] = abs(computed_value - stored_value) / max(abs(stored_value), 1e-9)
        max_delta = max(deltas.values())
        worst = max(deltas, key=deltas.get)
        details[name] = {
            "pass": max_delta <= 0.01,
            "max_relative_delta_on_stored_rounding": max_delta,
            "worst_key": worst,
            "computed": {key: computed[key] for key in stored},
        }
    return {
        "pass": all(item["pass"] for item in details.values()),
        "tolerance_relative": 0.01,
        "comparison": "stored rounded legacy ratios compared with regenerated values; relative tolerance is required because lateral margins are order-10 dimensionless ratios, while the independent force-curve comparison is gated separately at 1%",
        "cases": details,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inertia", type=Path, default=DEFAULT_INERTIA)
    parser.add_argument("--checks", type=Path, default=DEFAULT_CHECKS)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()

    inertia = load_json(args.inertia)
    checks = load_json(args.checks)
    magnet_gap_mm = float(checks["magnet"]["estimated_total_magnet_gap_mm"])
    rows = compute_curve(magnet_gap_mm)
    curve = curve_by_offset(rows)
    mesh_convergence = mesh_convergence_report(magnet_gap_mm, production_rows=rows)
    legacy_comparison = legacy_curve_comparison(curve)
    center_force_n = curve[0]["fz_attraction_n"]
    catalog_reference = {
        "measured_nominal_center_force_n": MEASURED_NOMINAL_CENTER_FORCE_N,
        "computed_center_force_n": float(center_force_n),
        "relative_difference": float(abs(center_force_n - MEASURED_NOMINAL_CENTER_FORCE_N) / MEASURED_NOMINAL_CENTER_FORCE_N),
    }
    catalog_reference["pass"] = bool(catalog_reference["relative_difference"] < 0.02)
    curve_source = {
        "kind": "regenerated_magpylib_surface_charge",
        "br_t": N35_CONSERVATIVE_REMANENCE_T,
        "magnet_diameter_mm": MAGNET_DIAMETER_M * 1000.0,
        "magnet_thickness_mm": MAGNET_THICKNESS_M * 1000.0,
        "center_spacing_mm": MAGNET_CENTER_SPACING_M * 1000.0,
        "gap_mm": magnet_gap_mm,
        "meshing_per_target_magnet": FORCE_MESH_PRODUCTION,
        "finite_difference_eps_m": FORCE_FD_EPS_M,
    }
    if not (mesh_convergence["pass"] and legacy_comparison["pass"] and catalog_reference["pass"]):
        print("magnetic force-curve validation failed; output not written", file=sys.stderr)
        print(json.dumps({"mesh_convergence": mesh_convergence, "legacy_comparison": legacy_comparison, "catalog_reference": catalog_reference}, indent=2), file=sys.stderr)
        return 1

    reproduction = reproduction_check(curve)
    print("reproduction_check")
    for name, item in reproduction["cases"].items():
        print(f"  {name}: pass={item['pass']} max_rel_delta={item['max_relative_delta_on_stored_rounding']:.6f} worst={item['worst_key']}")
    print(f"  overall_pass={reproduction['pass']}")
    if not reproduction["pass"]:
        print("reproduction failed; output not written", file=sys.stderr)
        return 1

    current = {}
    for input_name, case_name in (("nominal", "v6_1_nominal"), ("conservative", "v6_1_conservative")):
        mass_g = float(inertia[input_name]["mass_g"])
        com_mm = [float(v) for v in inertia[input_name]["com_mm"]]
        case = compute_case(mass_g, curve, com_mm=com_mm)
        case["input_mass_g"] = mass_g
        case["input_com_mm"] = com_mm
        current[case_name] = case

    cases = {
        "v5_59.67": compute_case(LEGACY_MASSES_G["v5_59.67"], curve),
        "ref_46.16": compute_case(LEGACY_MASSES_G["ref_46.16"], curve),
        "v6_1_nominal": current["v6_1_nominal"],
        "v6_1_conservative": current["v6_1_conservative"],
    }
    pass_summary = {
        "per_case": {name: {"pass": case["pass"], **case["pass_flags"]} for name, case in cases.items()},
    }
    pass_summary["all_cases_pass"] = all(item["pass"] for item in pass_summary["per_case"].values())

    result = {
        "schema": "magnet_margin_v6/v2",
        "generated_by": "cad/v6_verification/magnet_margin_v6.py",
        "inputs": {
            "head_inertia_json": str(args.inertia),
            "v6_head_checks_json": str(args.checks),
            "magnet_model": curve_source,
            "magnet_gap_mm": checks["magnet"]["estimated_total_magnet_gap_mm"],
            "magnetic_curve_rows": rows,
            "magnetic_mesh_convergence": mesh_convergence,
            "magnetic_catalog_reference_check": catalog_reference,
            "legacy_curve_comparison": legacy_comparison,
            "nominal": {"mass_g": inertia["nominal"]["mass_g"], "com_mm": inertia["nominal"]["com_mm"]},
            "conservative": {"mass_g": inertia["conservative"]["mass_g"], "com_mm": inertia["conservative"]["com_mm"]},
        },
        "method": {
            "weight_N": "mass_kg * 9.81",
            "pull_over_weight_N35_1.0408": "1.0408 / weight_N using unrounded weight",
            "pull_over_weight_Br1.17_1.0061": "center fz_attraction_n regenerated from the Br 1.17 T surface-charge cylinder model / weight_N using unrounded weight",
            "normal_center_N": "weight_N + 1.0408",
            "lateral_margin_vs_downslope": "restoring_force_N / (weight_N * offset_m / effective_radius_m)",
            "lateral_margin_vs_downslope_com_worst": "restoring_force_N / (weight_N * (offset_m + horizontal_com_m) / effective_radius_m); worst-direction first-order rolling torque balance",
            "breakaway_accel": "mu * normal_center_N / mass_kg, in m/s^2",
            "effective_radius_m": EFFECTIVE_RADIUS_M,
            "effective_radius_reverse_engineering": {
                "approximate_value_m": 0.0776,
                "rounding_feasible_interval_m": EFFECTIVE_RADIUS_INTERVAL_M,
                "note": "The chosen radius lies inside the interval that reproduces every legacy three-decimal lateral margin. It is a legacy-model calibration constant, not a measured geometry dimension.",
            },
            "mass_only_caveat": "Legacy ratio rows use mass only for regression comparison. Current v6.1 pass gates additionally use the horizontal center-of-mass magnitude as a conservative worst-direction gravity bias. Vertical-CoM coupled nonlinear contact dynamics and magnet-to-magnet angular compliance are still outside this linear margin model.",
            "magnetic_force_model": "magpylib surface-charge cylinders, same-polarity pair, nonmagnetic resin/acrylic, Br=1.17 T conservative N35 lower value; center force cross-checked against the 1.01 N measured nominal catalog value and target-mesh convergence",
            "horizontal_com_accounted_for": True,
        },
        "pass_criteria": PASS_CRITERIA,
        "reproduction_check": reproduction,
        "cases": cases,
        "pass_summary": pass_summary,
        "previous_cases": PREVIOUS_CASES,
    }
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    print(f"wrote {args.output}")
    print("pass_summary")
    for name, item in pass_summary["per_case"].items():
        print(f"  {name}: pass={item['pass']}")
    print(f"  all_cases_pass={pass_summary['all_cases_pass']}")
    return 0 if pass_summary["all_cases_pass"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
