#!/usr/bin/env python3
"""Pre-purchase strength and insulation checks for the power carrier.

The geometric inputs are read from diff_drive_validation.json when present so
this check follows the generated design.  Material values and design loads are
explicit assumptions, not measurements; the JSON separates calculated evidence
from physical acceptance tests that still have to be performed.
"""

import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_INPUT = ROOT / "output" / "diff_drive_validation.json"
DEFAULT_OUTPUT = ROOT / "output" / "power_carrier_strength_check.json"

# Conservative mass budget.  Module masses are manufacturer nominal values;
# carrier mass uses FR-4 density about 1.85 g/cm3.  Pin headers, solder, and
# short wires are deliberately over-budgeted instead of measured.
MASS_BUDGET_G = {
    "pcb32_73_carrier_58x24x1p2": 3.1,
    "d30v30f5": 3.3,
    "d24v22f6": 2.3,
    "drv8833": 1.0,
    "pin_headers_solder_wires_allowance": 5.3,
}

DESIGN_SHOCK_G = 50.0
FRICTION_COEFFICIENT = 0.30

# PETG print allowables used only for conservative sizing margins.  They are
# lower than published printed coupon strengths to cover local infill, weld
# lines, and dimensional defects.  They are not material certifications.
PETG_ALLOWABLES_MPA = {
    "boss_bending_low": 10.0,
    "boss_bending_reference": 20.0,
    "boss_shear_low": 10.0,
    "thread_shear_low": 5.0,
    "interlayer_reference": 18.0,
}

M2 = {
    "major_diameter_mm": 2.0,
    "pitch_mm": 0.4,
    "pitch_diameter_mm": 1.74,
    "tap_drill_diameter_mm": 1.6,
    "tap_drill_thread_fraction": 0.77,
}

SOURCES = {
    "toray_boss_rules": "https://www.plastics.toray/technical/torelina/tec_027.html",
    "covestro_torque_rules": "https://www.covestro.com/media/1663/69d5352a9a59500c91d9fc69c4317aba5603951d4a9e7bdb7a35a9089e399d7e.pdf",
    "prusament_petg_tds": "https://prusament.com/wp-content/uploads/2022/10/PETG_Prusament_TDS_2021_10_EN.pdf",
    "sunco_misumi_screw": "https://jp.misumi-ec.com/vona2/detail/221303783818/?HissuCode=CSHELH-SUS-M2-8",
    "m2_thread_dimensions": "https://docs.encycam.com/en/reference/threads/m2x0-4",
}


def annular_section(d_outer, d_inner):
    inertia = math.pi / 64.0 * (d_outer**4 - d_inner**4)
    return {
        "bending_inertia_mm4": inertia,
        "section_modulus_mm3": inertia / (d_outer / 2.0),
        "shear_area_mm2": math.pi / 4.0 * (d_outer**2 - d_inner**2),
    }


def hoop_stress_for_radial_expansion(outer_radius, inner_radius, radial_expansion, modulus=2000.0, poisson=0.35):
    # Plane-stress thick-cylinder sensitivity.  This is not a prediction of
    # actual thread-forming displacement; it shows why insertion torque must be
    # measured rather than inferred.
    a = inner_radius
    b = outer_radius
    displacement_per_pressure = a / modulus * ((a * a + b * b) / (b * b - a * a) + poisson)
    pressure = radial_expansion / displacement_per_pressure
    hoop = pressure * (a * a + b * b) / (b * b - a * a)
    return {"pressure_mpa": pressure, "inner_hoop_stress_mpa": hoop}


def main():
    input_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_INPUT
    output_path = Path(sys.argv[2]) if len(sys.argv) > 2 else DEFAULT_OUTPUT
    data = json.loads(input_path.read_text(encoding="utf-8"))
    mounting = data["power_carrier_mounting"]

    boss_height = mounting["power_carrier_boss_height_mm"]
    pilot_diameter = mounting["pilot_hole_diameter_mm"]
    screw_engagement = mounting["screw_engagement_mm"]

    mass_budget_g = dict(MASS_BUDGET_G)
    if mounting.get("power_carrier_layout") == "dual_d30_rotated_validation":
        mass_budget_g.pop("pcb32_73_carrier_58x24x1p2")
        mass_budget_g.pop("d30v30f5")
        mass_budget_g.pop("d24v22f6")
        mass_budget_g = {
            "pcb32_73_carrier_59p5x24x1p2": round(3.1 * 59.5 / 58.0, 2),
            "d30v30f5_logic": 3.3,
            "d30v30f5_servo": 3.3,
            "drv8833": 1.0,
            "pin_headers_solder_wires_allowance": 5.3,
        }

    total_mass_g = sum(mass_budget_g.values())
    mass_kg = total_mass_g / 1000.0
    static_load_n = mass_kg * 9.80665
    shock_load_n = static_load_n * DESIGN_SHOCK_G

    thread_shear_area = math.pi * M2["pitch_diameter_mm"] * screw_engagement * M2["tap_drill_thread_fraction"]
    thread_capacity_low_n = thread_shear_area * PETG_ALLOWABLES_MPA["thread_shear_low"]
    required_clamp_two_screw_n = (shock_load_n / 2.0) / FRICTION_COEFFICIENT

    boss_diameters = sorted({row["boss_diameter_mm"] for row in mounting["rows"]})
    boss_rows = []
    for label, diameter in (
        ("lower", min(boss_diameters)),
        ("upper", max(boss_diameters)),
    ):
        section = annular_section(diameter, pilot_diameter)
        bending_capacity_low = PETG_ALLOWABLES_MPA["boss_bending_low"] * section["section_modulus_mm3"] / boss_height
        bending_capacity_reference = PETG_ALLOWABLES_MPA["boss_bending_reference"] * section["section_modulus_mm3"] / boss_height
        shear_capacity_low = PETG_ALLOWABLES_MPA["boss_shear_low"] * section["shear_area_mm2"]
        boss_rows.append(
            {
                "boss": label,
                "outer_diameter_mm": diameter,
                "pilot_wall_mm": (diameter - pilot_diameter) / 2.0,
                "section": {key: round(value, 3) for key, value in section.items()},
                "bending_capacity_at_10mpa_n": round(bending_capacity_low, 2),
                "bending_capacity_at_20mpa_n": round(bending_capacity_reference, 2),
                "root_shear_capacity_at_10mpa_n": round(shear_capacity_low, 2),
                "margin_two_screw_share_at_50g_10mpa": round(bending_capacity_low / (shock_load_n / 2.0), 2),
                "margin_single_screw_at_50g_10mpa": round(bending_capacity_low / shock_load_n, 2),
            }
        )

    hoop_rows = []
    for label, diameter in (("lower", min(boss_diameters)), ("upper", max(boss_diameters))):
        for expansion in (0.01, 0.02):
            row = hoop_stress_for_radial_expansion(diameter / 2.0, pilot_diameter / 2.0, expansion)
            hoop_rows.append(
                {
                    "boss": label,
                    "assumed_radial_expansion_mm": expansion,
                    "pressure_mpa": round(row["pressure_mpa"], 2),
                    "inner_hoop_stress_mpa": round(row["inner_hoop_stress_mpa"], 2),
                    "interlayer_reference_mpa": PETG_ALLOWABLES_MPA["interlayer_reference"],
                    "meaning": "elastic sensitivity only; actual threaded assembly depends on cutting, yielding, print fusion, and torque",
                }
            )

    position_error_mm = {
        "screw_radial_clearance_at_max_hole_and_2mm_major_diameter": round((mounting["mounting_hole_diameter_mm"] + 0.10 - 2.0) / 2.0, 2),
        "boss_position_acceptance_limit": 0.10,
        "carrier_drill_center_error_allowance": 0.10,
        "pin_and_header_float_allowance": 0.06,
    }
    total_position_error = sum(position_error_mm.values())
    underside_nominal_margin = mounting["bottom_side_evidence"]["minimum_horizontal_edge_clearance_mm"]
    terminal_edge_margin = mounting["min_terminal_pad_edge_clearance_mm"]
    # Measured from the official D30V30F5 STEP mesh during this review: the
    # nearest underside triangles at left_lower protrude 0.55 mm below the
    # module underside.  This is nominal manufacturer geometry, not a tolerance.
    d30_nearest_underside_protrusion_mm = 0.55
    horizontal_margin_after_error = underside_nominal_margin - total_position_error
    nominal_vertical_component = mounting["screw_head_to_module_bottom_gap_mm"] - d30_nearest_underside_protrusion_mm
    # Use the vertical component alone as the acceptance condition.  The
    # horizontal value is only a screening estimate because an undersized M2
    # screw has more radial play in the carrier hole.
    required_vertical_component = 0.5
    nominal_3d_after_linear_error = math.sqrt(horizontal_margin_after_error**2 + nominal_vertical_component**2)

    insulation_incoming_inspection = (
        "pin-header standoff, screw-head height, solder variation, and per-screw conductive protrusion"
        if mounting.get("power_carrier_layout") == "dual_d30_rotated_validation"
        else "pin-header standoff, screw-head height, solder variation, and the undimensioned second-GND land"
    )

    result = {
        "decision_shape": {
            "question": "Can the PR #68 power-carrier bosses and insulation be accepted before purchase?",
            "calculated_result": "operational strength passes the conservative 50 g sizing case if threads are formed cleanly and the annular boss is printed densely; insulation is geometrically promising but not closed without screw/header dimensional inspection",
            "purchase_blocker": False,
            "unclosed_before_print": "thread-forming torque, boss cracking, stripping torque, creep-driven preload loss, vibration, and drop resistance are not measurable from CAD",
        },
        "sources": SOURCES,
        "mass_budget_g": {**mass_budget_g, "total_upper_bound": round(total_mass_g, 2)},
        "load_case": {
            "design_shock_g": DESIGN_SHOCK_G,
            "static_load_n": round(static_load_n, 3),
            "shock_load_n": round(shock_load_n, 3),
            "load_direction": "normal gravity and rolling inertia act mainly in the carrier x-z plane, transverse to the y-axis screws; screw tension is mainly assembly preload and unusual impact/handling load",
            "load_share_interpretation": "two-screw share is the design check; single-screw values are a sensitivity case, not a predicted load distribution",
        },
        "fastener_compatibility": {
            "screw_type": "metric coarse full-thread machine screw, not a plastic-specific thread-forming screw",
            "direct_drive_assessment": "not closed by calculation: published plastic-fastening guidance favors cutting-notched or higher-pitch plastic screws and requires measured insertion/stripping torque",
            "recommended_assembly": "use the printed 1.6 mm pilot as the standard M2x0.4 tap-drill hole and hand-tap the PETG before first screw insertion; the 9.5 mm blind pilot gives room for a 6.8 mm screw engagement, but confirm the actual tap chamfer and reach",
            "additional_part_required": False,
            "additional_tool_recommended": "M2 hand tap; if unavailable, direct screw insertion is only a first-article experiment and is not a validated assembly method",
        },
        "thread": {
            "pilot_diameter_mm": pilot_diameter,
            "m2_tap_drill_note": "1.6 mm is the standard M2x0.4 cutting-tap drill and gives about 77 percent thread engagement",
            "engagement_length_mm": screw_engagement,
            "conservative_thread_shear_area_mm2": round(thread_shear_area, 2),
            "pullout_capacity_at_5mpa_n": round(thread_capacity_low_n, 2),
            "required_friction_clamp_per_screw_two_screw_share_n": round(required_clamp_two_screw_n, 2),
            "friction_clamp_margin_at_5mpa": round(thread_capacity_low_n / required_clamp_two_screw_n, 2),
            "torque_rule": "measure insertion torque ME and stripping torque MU on printed material; choose tightening torque MA with MA >= 1.2*ME and MA <= 0.5*MU",
        },
        "bosses": boss_rows,
        "boss_design_rule_comparison": {
            "toray_standard_boss_outer_diameter": "2.5 x nominal screw diameter = 5.0 mm for M2",
            "toray_standard_depth": "2.5 x nominal screw diameter = 5.0 mm for M2",
            "upper_boss_diameter_mm": 5.0,
            "lower_boss_diameter_mm": mounting["lower_boss_diameter_mm"],
            "screw_engagement_mm": screw_engagement,
            "assessment": "upper bosses meet the rule-of-thumb diameter; lower bosses are 2.0 x M2 because of tire clearance, so assembly cracking must be closed by a printed coupon or first-article torque test",
        },
        "hoop_stress_sensitivity": hoop_rows,
        "insulation": {
            "position_error_budget_mm": position_error_mm,
            "total_linear_error_budget_mm": round(total_position_error, 2),
            "d30_underside_nominal_horizontal_margin_mm": underside_nominal_margin,
            "d30_underside_margin_after_linear_error_mm": round(horizontal_margin_after_error, 3),
            "d30_nearest_underside_protrusion_mm_official_step_nominal": d30_nearest_underside_protrusion_mm,
            "d30_nominal_vertical_component_mm": round(nominal_vertical_component, 3),
            "d30_required_vertical_component_for_0p5mm_3d_mm": round(required_vertical_component, 3),
            "d30_allowable_vertical_dimension_loss_mm": round(nominal_vertical_component - required_vertical_component, 3),
            "d30_nominal_3d_distance_after_linear_error_mm": round(nominal_3d_after_linear_error, 3),
            "horizontal_margin_note": "0.137 mm is only a screening value for a full-size 2.0 mm screw major diameter; measure horizontal clearance directly if it is needed because an undersized screw has more radial play",
            "d30_insulation_boundary": "measure actual screw-to-module-bottom standoff G and nearest conductive protrusion P; independent of horizontal screw position, 0.5 mm 3D separation is assured when G-P >= 0.500 mm",
            "implemented_terminal_edge_margin_after_linear_error_mm": round(terminal_edge_margin - total_position_error, 3),
            "implemented_terminal_nominal_edge_margin_mm": terminal_edge_margin,
            "nominal_vertical_air_gap_to_module_bottom_mm": mounting["screw_head_to_module_bottom_gap_mm"],
            "second_gnd_rule": ("not present in the dual-D30 validation layout" if mounting.get("power_carrier_layout") == "dual_d30_rotated_validation" else "leave the land empty; no pin, solder, jumper, or added carrier hole; measure land outer diameter before assembly"),
            "continuity_acceptance": "before first power, every screw must measure open to 5V, 6V, GND, and signal nodes on a DMM high-resistance range; 5V-GND and 6V-GND must not be shorted",
            "assessment": f"not closed before purchase: official STEP nominal geometry gives about {nominal_3d_after_linear_error:.2f} mm 3D separation using the screening horizontal value and allows {nominal_vertical_component - required_vertical_component:.3f} mm of vertical dimension loss under the position-independent vertical acceptance rule, but {insulation_incoming_inspection} require incoming inspection",
        },
        "required_print_conditions": [
            "PETG lower chassis, 60 percent or higher infill",
            "at least 3 wall loops, and inspect the slice so the approximately 1.2 mm annular lower boss wall is solid rather than sparse infill",
            "measure the printed pilot and ream it to the intended M2 tap-drill diameter if the horizontal printed hole is small or oval",
            "no power driver on the M2 screws",
            "hand-tap the M2 threads before final assembly unless a sacrificial direct-drive coupon proves the lower-risk insertion/stripping torque window",
        ],
        "required_physical_acceptance_tests": [
            "printed coupon or first article: no cracking, whitening, delamination, or stripping after seating plus the selected torque increment",
            "measure insertion and stripping torque and apply the 1.2ME/0.5MU window before final assembly",
            f"proof-check thread retention; 20 N axial per screw on a sacrificial coupon covers the {shock_load_n:.2f} N full-assembly 50 g load with margin",
            "vibration/rolling and drop tests on the assembled unit",
            "DMM continuity/insulation checks before first power",
        ],
        "pass": {
            "calculated_operational_strength": all(row["margin_two_screw_share_at_50g_10mpa"] > 1.0 for row in boss_rows) and thread_capacity_low_n / required_clamp_two_screw_n > 1.0,
            "insulation_nominal_3d_geometry": nominal_3d_after_linear_error >= 0.5 and terminal_edge_margin - total_position_error > 0.0,
            "insulation_closed_before_purchase": False,
            "assembly_torque_closed_by_calculation": False,
            "physical_validation_complete": False,
        },
    }

    output_path.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["pass"]["calculated_operational_strength"] and result["pass"]["insulation_nominal_3d_geometry"] else 1


if __name__ == "__main__":
    sys.exit(main())
