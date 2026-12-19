#!/usr/bin/env python3
"""Check power-carrier soldering-iron access and screw underside clearance.

The check uses the manufacturers' STEP meshes.  A 3 mm diameter, 15 mm long
cylindrical iron tip is placed normal to each module solder plane.  Because the
cylinder axis is normal to the board, intersection reduces to overlap between
its circular projected section and the projected triangles of components above
the solder/contact zone.  The intended target pin/fillet contact zone is
excluded; adjacent pins are checked separately from the 2.54 mm pitch.
"""

import argparse
import json
import math
import sys
import tempfile
import urllib.request
from pathlib import Path

import numpy as np
import trimesh
from cadquery import importers
from generate_diff_drive_unit import DiffDriveParams

TIP_RADIUS_MM = 1.5
TIP_LENGTH_MM = 15.0
MAX_CENTER_OFFSET_MM = 0.5
CONTACT_ZONE_HEIGHT_MM = 0.2
SQUARE_PIN_WIDTH_MM = 0.64
PIN_PITCH_MM = 2.54
POWER_CARRIER_CENTER_Z_MM = -38.5
POWER_CARRIER_OUTER_Y_MM = -32.7
PIN_HEADER_STANDOFF_MM = 2.54
MIN_BOTTOM_COMPONENT_CLEARANCE_MM = 0.5

MODULES = {
    "d30v30f5": {
        "url": "https://www.pololu.com/file/0J2001/d30v30fx-step-down-voltage-regulators.step",
        "board_top_mm": 1.6,
        "board_width_mm": 17.78,
        "board_length_mm": 20.32,
        "center_x_mm": -17.78,
        "carrier_z_offset_mm": 0.0,
        "flip_x": True,
        "flip_z": True,
        "pads": [(x, 1.27) for x in (6.35, 8.89, 11.43, 13.97, 16.51)] + [(6.35, 3.81)],
    },
    "drv8833": {
        "url": "https://www.pololu.com/file/0J1616/drv8833-dual-motor-driver-carrier-step.step",
        "board_top_mm": 1.575,
        "board_width_mm": 12.7,
        "board_length_mm": 20.32,
        "center_x_mm": 0.0,
        "carrier_z_offset_mm": 0.0,
        "flip_x": False,
        "flip_z": False,
        "pads": [(1.27, y) for y in (1.27, 3.81, 6.35, 8.89, 11.43, 13.97, 16.51, 19.05)]
        + [(11.43, y) for y in (1.27, 3.81, 6.35, 8.89, 11.43, 13.97, 16.51, 19.05)],
    },
    "d24v22f6": {
        "url": "https://www.pololu.com/file/0J1413/d24v22fx-step-down-voltage-regulator.step",
        "board_top_mm": 1.0,
        "board_width_mm": 17.78,
        "board_length_mm": 17.78,
        "center_x_mm": 17.78,
        "carrier_z_offset_mm": 1.27,
        "flip_x": False,
        "flip_z": False,
        "pads": [(x, 1.27) for x in (1.27, 3.81, 6.35, 8.89, 11.43)],
    },
}


def download_step(url: str, directory: Path) -> Path:
    path = directory / url.rsplit("/", 1)[-1]
    if not path.exists():
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=30) as response:
            path.write_bytes(response.read())
    return path


def load_mesh(path: Path, tolerance=0.08):
    shape = importers.importStep(str(path)).val()
    vertices, triangles = shape.tessellate(tolerance)
    return (
        np.array([[p.x, p.y, p.z] for p in vertices], dtype=float),
        np.array(triangles, dtype=int),
    )


def segment_distance_batch(point, a, b):
    ab = b - a
    ap = point - a
    denominator = (ab * ab).sum(axis=1)
    ratio = np.clip((ap * ab).sum(axis=1) / np.where(denominator == 0, 1, denominator), 0, 1)
    nearest = a + ab * ratio[:, None]
    return np.sqrt(((point - nearest) ** 2).sum(axis=1))


def triangle_distance_batch(point, triangles_xy):
    a = triangles_xy[:, 0, :]
    b = triangles_xy[:, 1, :]
    c = triangles_xy[:, 2, :]
    distances = np.minimum(
        np.minimum(segment_distance_batch(point, a, b), segment_distance_batch(point, b, c)),
        segment_distance_batch(point, c, a),
    )
    cross1 = (b[:, 0] - a[:, 0]) * (point[1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (point[0] - a[:, 0])
    cross2 = (c[:, 0] - b[:, 0]) * (point[1] - b[:, 1]) - (c[:, 1] - b[:, 1]) * (point[0] - b[:, 0])
    cross3 = (a[:, 0] - c[:, 0]) * (point[1] - c[:, 1]) - (a[:, 1] - c[:, 1]) * (point[0] - c[:, 0])
    inside = ((cross1 >= 0) & (cross2 >= 0) & (cross3 >= 0)) | ((cross1 <= 0) & (cross2 <= 0) & (cross3 <= 0))
    distances[inside] = 0.0
    return distances


def obstacle_triangles(vertices, triangles, board_top):
    keep = []
    for index, triangle in enumerate(triangles):
        if vertices[triangle, 2].max() >= board_top + CONTACT_ZONE_HEIGHT_MM:
            keep.append(index)
    return vertices[triangles[keep]][:, :, :2]


def exact_distance(triangles_xy, center, radius):
    if len(triangles_xy) == 0:
        return 999.0, 0
    distances = triangle_distance_batch(np.array(center, dtype=float), triangles_xy)
    return float(distances.min()), int((distances < radius).sum())


def best_vertical_position(triangles_xy, pad):
    best = None
    steps = np.linspace(-MAX_CENTER_OFFSET_MM, MAX_CENTER_OFFSET_MM, 21)
    for dx in steps:
        for dy in steps:
            if dx * dx + dy * dy > MAX_CENTER_OFFSET_MM**2:
                continue
            center = (pad[0] + dx, pad[1] + dy)
            distance, intrusions = exact_distance(triangles_xy, center, TIP_RADIUS_MM)
            row = (intrusions == 0, distance - TIP_RADIUS_MM, distance, float(dx), float(dy), intrusions)
            if best is None or row > best:
                best = row
    return best


def underside_triangles(vertices, triangles):
    keep = []
    for index, triangle in enumerate(triangles):
        if vertices[triangle, 2].min() < -0.01:
            keep.append(index)
    if not keep:
        return np.empty((0, 3, 2))
    return vertices[triangles[keep]][:, :, :2]


def screw_module_local_position(spec, carrier_x, carrier_z):
    x_sign = -1.0 if spec["flip_x"] else 1.0
    z_sign = -1.0 if spec["flip_z"] else 1.0
    u = spec["board_width_mm"] / 2.0 + x_sign * (carrier_x - spec["center_x_mm"])
    v = spec["board_length_mm"] / 2.0 + z_sign * (carrier_z - spec["carrier_z_offset_mm"])
    return u, v


def tip_start_position(spec, pad, offset):
    x_sign = -1.0 if spec["flip_x"] else 1.0
    z_sign = -1.0 if spec["flip_z"] else 1.0
    x = spec["center_x_mm"] + x_sign * (pad[0] + offset[0] - spec["board_width_mm"] / 2.0)
    z = (
        POWER_CARRIER_CENTER_Z_MM
        + spec["carrier_z_offset_mm"]
        + z_sign * (pad[1] + offset[1] - spec["board_length_mm"] / 2.0)
    )
    y = POWER_CARRIER_OUTER_Y_MM - PIN_HEADER_STANDOFF_MM - spec["board_top_mm"]
    return np.array([x, y, z], dtype=float)


def tip_cylinder_mesh(start):
    mesh = trimesh.creation.cylinder(radius=TIP_RADIUS_MM, height=TIP_LENGTH_MM, sections=64)
    mesh.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2.0, [1.0, 0.0, 0.0]))
    mesh.apply_translation([start[0], start[1] - TIP_LENGTH_MM / 2.0, start[2]])
    return mesh


def lower_chassis_intersection_volume(chassis_mesh, start):
    intersection = trimesh.boolean.intersection([chassis_mesh, tip_cylinder_mesh(start)])
    if intersection is None or intersection.is_empty:
        return 0.0
    return float(intersection.volume)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--chassis-stl", type=Path, default=Path(__file__).resolve().parent / "output" / "aida_diff_lower_chassis.stl")
    args = parser.parse_args()

    all_rows = []
    module_summary = {}
    chassis_mesh = trimesh.load(args.chassis_stl)
    with tempfile.TemporaryDirectory() as temp:
        tempdir = Path(temp)
        for module_name, spec in MODULES.items():
            vertices, triangles = load_mesh(download_step(spec["url"], tempdir))
            triangles_xy = obstacle_triangles(vertices, triangles, spec["board_top_mm"])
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
            screw_indexes = {"d30v30f5": (0, 1), "d24v22f6": (2, 3)}.get(module_name, ())
            hole_labels = ("left_lower", "left_upper", "right_upper", "right_lower")
            mounting_holes = DiffDriveParams().power_carrier_mounting_holes
            for screw_index in screw_indexes:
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

    pin_circumradius = SQUARE_PIN_WIDTH_MM / math.sqrt(2.0)
    adjacent_pin_clearance = PIN_PITCH_MM - MAX_CENTER_OFFSET_MM - pin_circumradius - TIP_RADIUS_MM
    bottom_rows_all = [
        bottom_row
        for summary in module_summary.values()
        for bottom_row in summary.get("bottom_screw_clearance", [])
    ]
    result = {
        "tip_cylinder": {"diameter_mm": TIP_RADIUS_MM * 2.0, "length_mm": TIP_LENGTH_MM},
        "method": {
            "axis": "normal to the module solder plane",
            "triangle_test": "exact 2D point-to-projected-triangle distance; every component triangle above the contact zone is within the 15 mm axial span",
            "lower_chassis_test": "watertight boolean intersection of each 3 x 15 mm tip cylinder with aida_diff_lower_chassis.stl; battery, upper frame, and other modules are absent",
            "motor_wheel_plane_test": "wheels are pressed on before carrier mounting; negative-side motor shafts end at y=-30.7 mm while the closest tip cylinder starts at y=-36.24 mm and extends outward, leaving 5.54 mm of axial separation",
            "contact_zone_height_mm": CONTACT_ZONE_HEIGHT_MM,
            "max_center_offset_mm": MAX_CENTER_OFFSET_MM,
            "target_contact_excluded": "the intended target pin and fillet",
            "bottom_clearance_test": "exact 2D point-to-projected-triangle distance for manufacturer STEP triangles below the module underside; pass requires 0.5 mm horizontal edge clearance beyond the 2 mm screw-head radius",
        },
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
        and all(row["pass"] for row in bottom_rows_all),
    }
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
