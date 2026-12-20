#!/usr/bin/env python3
"""Validate the asymmetric dual-D30 power-carrier proposal.

This is a verification-only variant.  It reuses the manufacturer-STEP triangle
checks from check_power_carrier_assembly.py, but models the right D30V30F5 as a
separate 90 degree rotated placement at carrier z offset +1.27 mm.
"""

import argparse
import json
import math
import sys
import tempfile
from pathlib import Path

import numpy as np
import trimesh
from check_power_carrier_assembly import (
    CONTACT_ZONE_HEIGHT_MM,
    MAX_CENTER_OFFSET_MM,
    MIN_BOTTOM_COMPONENT_CLEARANCE_MM,
    PIN_HEADER_STANDOFF_MM,
    PIN_PITCH_MM,
    POWER_CARRIER_CENTER_Z_MM,
    POWER_CARRIER_OUTER_Y_MM,
    SQUARE_PIN_WIDTH_MM,
    TIP_LENGTH_MM,
    TIP_RADIUS_MM,
    best_vertical_position,
    download_step,
    exact_distance,
    load_mesh,
    lower_chassis_intersection_volume,
    obstacle_triangles,
    underside_triangles,
)
from generate_diff_drive_unit import DiffDriveParams

D30V30F5_TYPE = {
    "url": "https://www.pololu.com/file/0J2001/d30v30fx-step-down-voltage-regulators.step",
    "board_top_mm": 1.6,
    "board_width_mm": 17.78,
    "board_length_mm": 20.32,
    "pads": [(x, 1.27) for x in (6.35, 8.89, 11.43, 13.97, 16.51)] + [(6.35, 3.81)],
}

MODULE_TYPE_DATA = {
    "d30v30f5": D30V30F5_TYPE,
    "drv8833": {
        "url": "https://www.pololu.com/file/0J1616/drv8833-dual-motor-driver-carrier-step.step",
        "board_top_mm": 1.575,
        "board_width_mm": 12.7,
        "board_length_mm": 20.32,
        "pads": [(1.27, y) for y in (1.27, 3.81, 6.35, 8.89, 11.43, 13.97, 16.51, 19.05)]
        + [(11.43, y) for y in (1.27, 3.81, 6.35, 8.89, 11.43, 13.97, 16.51, 19.05)],
    },
}

MODULE_INSTANCES = {
    "d30v30f5_logic": {
        **D30V30F5_TYPE,
        "center_x_mm": -17.78,
        "carrier_z_offset_mm": 0.0,
        "carrier_plane_rotation_deg": 180.0,
        "screw_indexes": (0, 1),
    },
    "drv8833": {
        **MODULE_TYPE_DATA["drv8833"],
        "center_x_mm": 0.0,
        "carrier_z_offset_mm": 0.0,
        "carrier_plane_rotation_deg": 0.0,
        "screw_indexes": (),
    },
    "d30v30f5_servo": {
        **D30V30F5_TYPE,
        "center_x_mm": 19.05,
        "carrier_z_offset_mm": 1.27,
        "carrier_plane_rotation_deg": 90.0,
        "screw_indexes": (2, 3),
    },
}


def rotated_centered_offsets(spec, local_x, local_y):
    a = local_x - spec["board_width_mm"] / 2.0
    b = local_y - spec["board_length_mm"] / 2.0
    rotation = round(spec["carrier_plane_rotation_deg"]) % 360
    if rotation == 0:
        return a, b
    if rotation == 90:
        return -b, a
    if rotation == 180:
        return -a, -b
    if rotation == 270:
        return b, -a
    raise ValueError(f"unsupported carrier-plane rotation {rotation}")


def module_local_to_carrier(spec, local_x, local_y):
    dx, dz = rotated_centered_offsets(spec, local_x, local_y)
    return spec["center_x_mm"] + dx, spec["carrier_z_offset_mm"] + dz


def screw_module_local_position(spec, carrier_x, carrier_z):
    dx = carrier_x - spec["center_x_mm"]
    dz = carrier_z - spec["carrier_z_offset_mm"]
    rotation = round(spec["carrier_plane_rotation_deg"]) % 360
    if rotation == 0:
        a, b = dx, dz
    elif rotation == 90:
        a, b = dz, -dx
    elif rotation == 180:
        a, b = -dx, -dz
    elif rotation == 270:
        a, b = -dz, dx
    else:
        raise ValueError(f"unsupported carrier-plane rotation {rotation}")
    return a + spec["board_width_mm"] / 2.0, b + spec["board_length_mm"] / 2.0


def tip_start_position(spec, pad, offset):
    carrier_x, carrier_z = module_local_to_carrier(spec, pad[0] + offset[0], pad[1] + offset[1])
    z = POWER_CARRIER_CENTER_Z_MM + carrier_z
    y = POWER_CARRIER_OUTER_Y_MM - PIN_HEADER_STANDOFF_MM - spec["board_top_mm"]
    return np.array([carrier_x, y, z], dtype=float)


def wire_exit_strip_rows(spec, triangles_xy):
    rows = []
    wire_radius = 0.8
    placement_allowance = 0.2
    for pad in spec["pads"][:5]:
        distances = []
        for step in range(14):
            local_y = pad[1] * step / 13.0
            distance, _ = exact_distance(triangles_xy, (pad[0], local_y), wire_radius + placement_allowance)
            distances.append(distance)
        min_distance = min(distances)
        rows.append(
            {
                "pad_module_local_xy_mm": [round(pad[0], 3), round(pad[1], 3)],
                "path": "straight from the pad to the adjacent board edge in local -y, then +x in the carrier frame",
                "min_component_center_distance_mm": round(min_distance, 3),
                "margin_past_wire_radius_mm": round(min_distance - wire_radius, 3),
                "margin_after_0p2mm_placement_allowance_mm": round(min_distance - wire_radius - placement_allowance, 3),
                "pass": min_distance >= wire_radius + placement_allowance,
            }
        )
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument(
        "--chassis-stl",
        type=Path,
        default=Path(__file__).resolve().parent / "output" / "power_carrier_dual_d30_validation" / "aida_diff_lower_chassis.stl",
    )
    args = parser.parse_args()

    all_rows = []
    module_summary = {}
    chassis_mesh = trimesh.load(args.chassis_stl)
    mesh_cache = {}
    with tempfile.TemporaryDirectory() as temp:
        tempdir = Path(temp)
        for module_name, spec in MODULE_INSTANCES.items():
            type_key = "d30v30f5" if module_name.startswith("d30v30f5") else module_name
            if type_key not in mesh_cache:
                mesh_cache[type_key] = load_mesh(download_step(MODULE_TYPE_DATA[type_key]["url"], tempdir))
            vertices, triangles = mesh_cache[type_key]
            triangles_xy = obstacle_triangles(vertices, triangles, spec["board_top_mm"])
            if module_name == "d30v30f5_servo":
                servo_triangles_xy = triangles_xy
            underside_xy = underside_triangles(vertices, triangles)
            rows = []
            for pad in spec["pads"]:
                feasible, margin, distance, dx, dy, intrusions = best_vertical_position(triangles_xy, pad)
                chassis_volume = lower_chassis_intersection_volume(chassis_mesh, tip_start_position(spec, pad, (dx, dy)))
                row = {
                    "module": module_name,
                    "pad_module_local_xy_mm": [round(pad[0], 3), round(pad[1], 3)],
                    "tip_center_offset_xy_mm": [round(dx, 3), round(dy, 3)],
                    "nearest_triangle_center_distance_mm": round(distance, 3),
                    "radial_margin_mm": round(margin, 3),
                    "intruding_triangles": intrusions,
                    "lower_chassis_intersection_volume_mm3": round(chassis_volume, 6),
                    "pass": bool(feasible) and chassis_volume == 0.0,
                }
                rows.append(row)
                all_rows.append(row)
            bottom_rows = []
            hole_labels = ("left_lower", "left_upper", "right_upper", "right_lower")
            mounting_holes = DiffDriveParams().power_carrier_mounting_holes
            for screw_index in spec["screw_indexes"]:
                carrier_x, carrier_z = mounting_holes[screw_index]
                local_position = screw_module_local_position(spec, carrier_x, carrier_z)
                distance, intrusions = exact_distance(underside_xy, local_position, 2.0)
                edge_clearance = distance - 2.0
                bottom_rows.append(
                    {
                        "screw_position": hole_labels[screw_index],
                        "carrier_relative_xz_mm": [carrier_x, carrier_z],
                        "module_local_xy_mm": [round(local_position[0], 3), round(local_position[1], 3)],
                        "nearest_bottom_triangle_center_distance_mm": round(distance, 3),
                        "horizontal_edge_clearance_mm": round(edge_clearance, 3),
                        "intruding_triangles_at_screw_head_radius": intrusions,
                        "pass": edge_clearance >= MIN_BOTTOM_COMPONENT_CLEARANCE_MM,
                    }
                )
            module_summary[module_name] = {
                "pad_count": len(rows),
                "pass": all(row["pass"] for row in rows) and all(row["pass"] for row in bottom_rows),
                "min_radial_margin_mm": round(min(row["radial_margin_mm"] for row in rows), 3),
                "bottom_screw_clearance": bottom_rows,
            }

    servo_strip_rows = wire_exit_strip_rows(MODULE_INSTANCES["d30v30f5_servo"], servo_triangles_xy)
    wire_strip_pass = all(row["pass"] for row in servo_strip_rows)

    pin_circumradius = SQUARE_PIN_WIDTH_MM / math.sqrt(2.0)
    adjacent_pin_clearance = PIN_PITCH_MM - MAX_CENTER_OFFSET_MM - pin_circumradius - TIP_RADIUS_MM
    bottom_rows_all = [
        bottom_row
        for summary in module_summary.values()
        for bottom_row in summary.get("bottom_screw_clearance", [])
    ]
    nominal_standoff_gap = PIN_HEADER_STANDOFF_MM - 1.1
    d30_nominal_protrusion = 0.55
    vertical_gap = nominal_standoff_gap - d30_nominal_protrusion
    result = {
        "layout": {
            "name": "dual_d30_rotated_asymmetric_validation",
            "validation_only": True,
            "carrier_outline_x_mm": [-29.0, 30.5],
            "carrier_width_mm": 59.5,
            "wheel_contact_spacing_mm": 50.0,
            "right_d30": {
                "center_x_mm": 19.05,
                "carrier_z_offset_mm": 1.27,
                "carrier_plane_rotation_deg": 90.0,
                "terminal_column_x_mm": 27.94,
                "terminal_z_mm": [-1.27, 1.27, 3.81, 6.35, 8.89],
                "pg_terminal_xz_mm": [25.4, -1.27],
            },
        },
        "tip_cylinder": {"diameter_mm": TIP_RADIUS_MM * 2.0, "length_mm": TIP_LENGTH_MM},
        "method": {
            "axis": "normal to the module solder plane",
            "triangle_test": "exact 2D point-to-projected-triangle distance in each module-local frame; rotation is applied only when placing the tip in the carrier frame",
            "lower_chassis_test": "watertight boolean intersection of each 3 x 15 mm tip cylinder with the asymmetric validation run's aida_diff_lower_chassis.stl; battery, upper frame, and other modules are absent",
            "contact_zone_height_mm": CONTACT_ZONE_HEIGHT_MM,
            "max_center_offset_mm": MAX_CENTER_OFFSET_MM,
            "target_contact_excluded": "the intended target pin and fillet",
            "bottom_clearance_test": "exact projected-triangle clearance is retained as a horizontal screening value only; it is not the insulation acceptance rule",
        },
        "vertical_insulation_acceptance": {
            "rule": "measure actual screw-head-to-module-bottom standoff G and conductive protrusion P; require G-P >= 0.500 mm including measurement error",
            "nominal_standoff_gap_mm": round(nominal_standoff_gap, 3),
            "official_step_d30_reference_protrusion_mm": d30_nominal_protrusion,
            "reference_protrusion_scope": "left_lower screw neighborhood in the existing official-STEP review; it is not a measured per-screw worst P",
            "nominal_vertical_gap_mm": round(vertical_gap, 3),
            "nominal_margin_over_0p5mm": round(vertical_gap - 0.5, 3),
            "measured_status": "undetermined; pin-header standoff, screw-head height, solder, and assembly variation are not measured",
        },
        "wire_exit_strip_check": {
            "wire_outer_diameter_mm": 1.6,
            "wire_radius_mm": 0.8,
            "placement_allowance_mm": 0.2,
            "minimum_centerline_bend_radius_mm": 8.0,
            "rows": servo_strip_rows,
            "pass": wire_strip_pass,
        },
        "target_pad_count": len(all_rows),
        "adjacent_pin_check": {
            "pitch_mm": PIN_PITCH_MM,
            "square_pin_width_mm": SQUARE_PIN_WIDTH_MM,
            "minimum_clearance_mm": round(adjacent_pin_clearance, 3),
            "pass": adjacent_pin_clearance > 0.0,
        },
        "modules": module_summary,
        "rows": all_rows,
        "pass": all(row["pass"] for row in all_rows)
        and adjacent_pin_clearance > 0.0
        and wire_strip_pass
        and all(row["pass"] for row in bottom_rows_all),
    }
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
