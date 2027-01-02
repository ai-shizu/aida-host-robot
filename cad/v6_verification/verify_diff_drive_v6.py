#!/usr/bin/env python3
"""Strict gate for the current differential-drive production print set."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INPUT_PATH = ROOT / "cad" / "output" / "diff_drive_validation.json"
OUTPUT_PATH = ROOT / "cad" / "v6_verification" / "diff_drive_checks_v6.json"

PRODUCTION_PARTS = {
    "aida_diff_lower_chassis": "lower_chassis",
    "aida_diff_upper_frame": "frame",
    "aida_diff_mast_cap_m15x3": "mast_cap",
    "aida_diff_mast_servo_shaft": "mast_servo_shaft",
    "aida_diff_mast_horn_coupler": "mast_horn_coupler",
}


def main() -> int:
    data = json.loads(INPUT_PATH.read_text())

    printed_printed = data["printed_printed_interference"]
    printed_reference = data["printed_reference_interference"]
    reference_reference = data["reference_reference_interference"]
    overinsertion = data["motor_overinsertion_interference"]

    nonzero_printed_printed = [
        row for row in printed_printed if row["intersection_volume_mm3"] is None or row["intersection_volume_mm3"] > 1e-9
    ]
    nonzero_unintentional_reference = [
        row
        for row in printed_reference
        if row["intersection_volume_mm3"] is None
        or (row["intersection_volume_mm3"] > 1e-9 and "intentional" not in row)
    ]
    intentional_rows = [row for row in printed_reference if row["intersection_volume_mm3"] and "intentional" in row]
    unexpected_intentional = []
    for row in intentional_rows:
        bearing = row["printed_part"] == "frame" and row["reference_part"].startswith("reference_mast_bearing")
        screw = row["printed_part"] == "lower_chassis" and row["reference_part"].startswith("reference_frame_m3x10_screw")
        if not (bearing or screw):
            unexpected_intentional.append(row)

    stl_failures = []
    for part in PRODUCTION_PARTS:
        row = data["printed_stl"].get(part)
        if row is None or not row["watertight"] or row["solid_count"] != 1 or (row["volume_mm3"] or 0.0) <= 0.0:
            stl_failures.append({"part": part, "row": row})

    clearances = data["derived"]["mast_assembly_clearances"]
    # Positive clearance alone is not a production fit gate for a 0.4 mm
    # nozzle.  These minima are the design allowances already embodied in the
    # current CAD; tightening the check prevents a later geometry edit from
    # consuming the service/insertion margin without failing verification.
    clearance_requirements = {
        "coupler_insertion_clearance_mm": 0.80,
        "coupler_rotation_post_clearance_mm": 0.60,
        "servo_m2_nut_access_clearance_mm": 0.60,
        "coupler_upper_tie_vertical_clearance_mm": 1.50,
        "coupler_frame_link_vertical_clearance_mm": 2.00,
    }
    clearance_failures = {
        key: {"actual_mm": value, "required_min_mm": clearance_requirements.get(key, 0.0)}
        for key, value in clearances.items()
        if value < clearance_requirements.get(key, 0.0)
    }
    motor_rows = data["derived"]["motor_tolerance_clearances"]
    motor_requirements = {
        "wheel_axial_gap_mm": 0.70,
        "rear_stop_gap_mm": 0.45,
        "wheel_arch_overinsertion_margin_mm": 0.45,
    }
    motor_failures = [
        {
            **row,
            "requirements_mm": motor_requirements,
        }
        for row in motor_rows
        if any(row[key] < minimum for key, minimum in motor_requirements.items())
    ]
    power_failures = [key for key, value in data["power_carrier_mounting"]["pass"].items() if value is not True]
    boss_failures = [row for row in data["power_carrier_boss_mesh"] if row.get("pass") is not True]

    checks = {
        "printed_printed_interference_zero": not nonzero_printed_printed and all(row["pass"] is True for row in printed_printed),
        "printed_reference_no_unintentional_interference": not nonzero_unintentional_reference
        and not unexpected_intentional
        and all(row["pass"] is True for row in printed_reference),
        "reference_reference_interference_zero": all(row["pass"] is True and row["intersection_volume_mm3"] == 0 for row in reference_reference),
        "motor_overinsertion_interference_zero": all(row["pass"] is True and row["intersection_volume_mm3"] == 0 for row in overinsertion),
        "production_stl_watertight_single_solid": not stl_failures,
        "mast_assembly_clearances_meet_design_minima": not clearance_failures,
        "motor_tolerance_clearances_meet_design_minima": not motor_failures,
        "power_carrier_mounting_pass": not power_failures,
        "power_carrier_boss_mesh_pass": not boss_failures,
    }
    result = {
        "schema": "diff_drive_checks_v6/v1",
        "generated_by": "cad/v6_verification/verify_diff_drive_v6.py",
        "input": str(INPUT_PATH),
        "production_parts": sorted(PRODUCTION_PARTS),
        "checks": checks,
        "nonzero_printed_printed": nonzero_printed_printed,
        "nonzero_unintentional_reference": nonzero_unintentional_reference,
        "intentional_interference_rows": intentional_rows,
        "clearance_requirements_mm": clearance_requirements,
        "clearance_failures": clearance_failures,
        "motor_requirements_mm": motor_requirements,
        "motor_tolerance_failures": motor_failures,
        "power_failures": power_failures,
        "boss_failures": boss_failures,
        "pass": all(checks.values()),
    }
    OUTPUT_PATH.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps({"pass": result["pass"], "checks": checks, "output": str(OUTPUT_PATH)}, indent=2, ensure_ascii=False))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
