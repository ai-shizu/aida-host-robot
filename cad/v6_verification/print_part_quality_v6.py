#!/usr/bin/env python3
"""Independent mesh, wall-thickness, and print-orientation checks for production parts.

This verifier intentionally works from exported STL meshes rather than the CAD
construction parameters.  Feature probes are placed on functional surfaces and
measure the first solid wall crossed by a ray; they are not a statistical
substitute for the dimensions that matter.
"""

from __future__ import annotations

import json
import math
import sys
from collections import Counter
from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[2]
CAD = ROOT / "cad"
OUT = CAD / "output"
OUTPUT_PATH = CAD / "v6_verification" / "print_part_quality_v6.json"
sys.path.insert(0, str(CAD))

import generate_head_parts as head_cad  # noqa: E402
import generate_diff_drive_unit as diff_cad  # noqa: E402

HEAD_PARTS = [
    "aida_head_core_m15x3",
    "aida_head_core_rear_cover",
    "aida_head_cosmetic_front",
    "aida_head_cosmetic_rear",
    "aida_head_antenna_mast",
]
BODY_PARTS = [
    "aida_diff_lower_chassis",
    "aida_diff_upper_frame",
    "aida_diff_mast_cap_m15x3",
    "aida_diff_mast_servo_shaft",
    "aida_diff_mast_horn_coupler",
]
PRODUCTION_PARTS = HEAD_PARTS + BODY_PARTS

# Print orientations used by the production slicing jobs.  Body parts are in
# the orientation documented in docs/v3_print_settings_and_assembly_20261229.md.
PRINT_ROTATE_X_DEG = {
    "aida_head_core_m15x3": 0.0,
    "aida_head_core_rear_cover": 90.0,
    "aida_head_cosmetic_front": -90.0,
    "aida_head_cosmetic_rear": 90.0,
    "aida_head_antenna_mast": 0.0,
    "aida_diff_lower_chassis": 0.0,
    "aida_diff_upper_frame": 0.0,
    "aida_diff_mast_cap_m15x3": 0.0,
    "aida_diff_mast_servo_shaft": 0.0,
    "aida_diff_mast_horn_coupler": 180.0,
}


def rotation_x_matrix(deg: float) -> np.ndarray:
    return trimesh.transformations.rotation_matrix(math.radians(deg), [1.0, 0.0, 0.0])


def unit(v):
    v = np.asarray(v, dtype=float)
    return v / np.linalg.norm(v)


def sorted_ray_hits(mesh: trimesh.Trimesh, origin, direction):
    origin = np.asarray(origin, dtype=float)
    direction = unit(direction)
    locations, ray_indices, _ = mesh.ray.intersects_location(
        origin[None, :], direction[None, :], multiple_hits=True
    )
    if len(locations) == 0:
        return []
    distances = (locations - origin) @ direction
    order = np.argsort(distances)
    return [(float(distances[i]), locations[i]) for i in order]


def wall_probe(mesh: trimesh.Trimesh, spec: dict):
    hits = sorted_ray_hits(mesh, spec["origin"], spec["direction"])
    result = {
        "name": spec["name"],
        "part": spec["part"],
        "origin_mm": [round(float(v), 5) for v in spec["origin"]],
        "direction": [round(float(v), 6) for v in unit(spec["direction"])],
        "expected_mm": spec["expected"],
        "min_mm": spec.get("min", spec["expected"] - 0.06),
        "max_mm": spec.get("max", spec["expected"] + 0.06),
        "hit_count": len(hits),
    }
    if len(hits) < 2:
        result.update({"pass": False, "measured_mm": None, "error": "fewer than two surface hits"})
        return result
    thickness = float(hits[1][0] - hits[0][0])
    result.update(
        {
            "measured_mm": round(thickness, 5),
            "first_hit_mm": [round(float(v), 5) for v in hits[0][1]],
            "second_hit_mm": [round(float(v), 5) for v in hits[1][1]],
            "pass": result["min_mm"] <= thickness <= result["max_mm"],
        }
    )
    return result


def mesh_quality(mesh: trimesh.Trimesh):
    work = mesh.copy()
    work.process()
    edges = np.sort(work.edges, axis=1)
    edge_use = Counter(map(tuple, edges.tolist()))
    edge_hist = Counter(edge_use.values())
    duplicate_faces = len(work.faces) - len({tuple(sorted(face)) for face in work.faces})
    areas = work.area_faces
    nonmanifold_edges = sum(count for count in edge_use.values() if count != 2)
    return {
        "watertight": bool(work.is_watertight),
        "winding_consistent": bool(work.is_winding_consistent),
        "is_volume": bool(work.is_volume),
        "euler_number": int(work.euler_number),
        "vertices": int(len(work.vertices)),
        "faces": int(len(work.faces)),
        "volume_mm3": round(float(work.volume), 5),
        "surface_area_mm2": round(float(work.area), 5),
        "bounds_mm": np.round(work.bounds, 5).tolist(),
        "edge_use_histogram": {str(k): int(v) for k, v in sorted(edge_hist.items())},
        "nonmanifold_or_boundary_edges": int(nonmanifold_edges),
        "degenerate_faces_lt_1e-10_mm2": int(np.sum(areas < 1e-10)),
        "small_faces_lt_1e-6_mm2": int(np.sum(areas < 1e-6)),
        "duplicate_faces": int(duplicate_faces),
        "min_face_area_mm2": round(float(areas.min()), 8),
        "max_face_area_mm2": round(float(areas.max()), 5),
    }


def print_orientation_report(mesh: trimesh.Trimesh, rotate_x_deg: float):
    oriented = mesh.copy()
    oriented.apply_transform(rotation_x_matrix(rotate_x_deg))
    # Put the lowest point on the print bed, as the slicer does.  Rotation is
    # what matters; this translation only makes the bed-contact metric direct.
    oriented.apply_translation([0.0, 0.0, -oriented.bounds[0, 2]])
    normals = oriented.face_normals
    areas = oriented.area_faces
    nz = normals[:, 2]
    overhang_deg = np.full(len(nz), np.nan)
    downward = nz < -1e-9
    overhang_deg[downward] = np.degrees(np.arcsin(np.clip(-nz[downward], 0.0, 1.0)))

    def area_gt(angle):
        return float(np.sum(areas[downward & (overhang_deg > angle)]))

    zmin = oriented.vertices[:, 2].min()
    near_bed = np.abs(oriented.vertices[:, 2] - zmin) <= 0.03
    face_near_bed = np.all(near_bed[oriented.faces], axis=1)
    horizontal_down = face_near_bed & (nz < -0.95)
    bed_area = float(np.sum(areas[horizontal_down]))
    # Faces resting on the bed are supported by definition and are not print
    # overhangs.  Keep them in downward-facing area but exclude them from the
    # overhang-angle area metrics.
    downward = downward & ~horizontal_down
    min_x, min_y, min_z = oriented.bounds[0]
    max_x, max_y, max_z = oriented.bounds[1]
    return {
        "rotate_x_deg": rotate_x_deg,
        "oriented_extents_mm": [round(float(max_x - min_x), 4), round(float(max_y - min_y), 4), round(float(max_z - min_z), 4)],
        "downward_facing_area_mm2": round(float(np.sum(areas[downward])), 4),
        "overhang_area_gt45_mm2": round(area_gt(45.0), 4),
        "overhang_area_gt60_mm2": round(area_gt(60.0), 4),
        "overhang_area_gt75_mm2": round(area_gt(75.0), 4),
        "max_overhang_deg": round(float(np.nanmax(overhang_deg)) if np.any(downward) else 0.0, 4),
        "bed_contact_area_mm2": round(bed_area, 4),
        "bed_contact_faces": int(np.sum(horizontal_down)),
    }


def circle_fit(points_xy):
    xy = np.asarray(points_xy, dtype=float)
    if len(xy) < 8:
        return None
    a = np.column_stack([2.0 * xy[:, 0], 2.0 * xy[:, 1], np.ones(len(xy))])
    b = np.sum(xy * xy, axis=1)
    try:
        cx, cy, c = np.linalg.lstsq(a, b, rcond=None)[0]
    except np.linalg.LinAlgError:
        return None
    radius = math.sqrt(max(0.0, float(c + cx * cx + cy * cy)))
    residual = np.sqrt((xy[:, 0] - cx) ** 2 + (xy[:, 1] - cy) ** 2) - radius
    return {
        "center": [float(cx), float(cy)],
        "radius_mm": float(radius),
        "diameter_mm": 2.0 * radius,
        "max_abs_roundness_error_mm": float(np.max(np.abs(residual))),
        "rms_roundness_error_mm": float(np.sqrt(np.mean(residual * residual))),
        "points": int(len(xy)),
    }


def plane_basis(normal):
    n = unit(normal)
    helper = np.array([1.0, 0.0, 0.0]) if abs(n[0]) < 0.8 else np.array([0.0, 1.0, 0.0])
    u = unit(np.cross(n, helper))
    v = unit(np.cross(n, u))
    return n, u, v


def circular_feature_on_plane(mesh, center, normal, section_search_radius_mm=3.0):
    center = np.asarray(center, dtype=float)
    n, u, v = plane_basis(normal)
    lines = trimesh.intersections.mesh_plane(mesh, n, center)
    if len(lines) == 0:
        return {"pass": False, "error": "plane has no mesh intersections"}
    points3 = lines.reshape(-1, 3)
    vectors = points3 - center
    radial_distance = np.sqrt(np.sum((vectors - np.outer(vectors @ n, n)) ** 2, axis=1))
    selected = points3[radial_distance <= section_search_radius_mm]
    if len(selected) < 8:
        return {"pass": False, "error": "too few circle-section points", "points": int(len(selected))}
    rel = selected - center
    xy = np.column_stack([rel @ u, rel @ v])
    # A section plane through intersecting coaxial features can contain more
    # than the target cylindrical boundary (for example a transverse pin hole
    # crossing a shaft socket).  Use median-residual outlier rejection so the
    # fit follows the dominant circular boundary instead of unrelated section
    # fragments, while retaining every inlying tessellation point.
    for _ in range(3):
        fit = circle_fit(xy)
        if fit is None or len(xy) < 8:
            return {"pass": False, "error": "circle fit failed", "points": int(len(xy))}
        residual = np.sqrt((xy[:, 0] - fit["center"][0]) ** 2 + (xy[:, 1] - fit["center"][1]) ** 2) - fit["radius_mm"]
        median_abs = float(np.median(np.abs(residual)))
        keep = np.abs(residual) <= max(0.02, 4.0 * median_abs)
        if np.all(keep) or int(np.sum(keep)) < 8:
            break
        xy = xy[keep]
    fit = circle_fit(xy)
    if fit is None:
        return {"pass": False, "error": "circle fit failed", "points": int(len(selected))}
    center3 = center + u * fit["center"][0] + v * fit["center"][1]
    fit["center3_mm"] = [round(float(x), 5) for x in center3]
    fit["center_error_mm"] = round(float(np.linalg.norm(center3 - center)), 5)
    for key in ("radius_mm", "diameter_mm", "max_abs_roundness_error_mm", "rms_roundness_error_mm"):
        fit[key] = round(fit[key], 5)
    return fit


def feature_specs():
    specs = []
    # Rear-cover M2 clearance holes, measured on the mid-thickness plane.
    for x in (-17.2, 17.2):
        for z in (8.5, 27.3):
            specs.append(
                {
                    "part": "aida_head_core_rear_cover",
                    "name": f"M2 clearance hole x{x:+.1f} z{z:.1f}",
                    "kind": "circle",
                    "center": [x, 12.4, z],
                    "normal": [0.0, 1.0, 0.0],
                    "expected_diameter_mm": 2.2,
                    "min_diameter_mm": 2.16,
                    "max_diameter_mm": 2.24,
                    "max_roundness_error_mm": 0.01,
                }
            )
    # The four radial neck-screw holes in each cosmetic shell half.  Each hole
    # belongs to one half; both halves are measured where present.
    hp = head_cad.P
    # Measure at the middle of the 1 mm radial neck wall.  The cutter centre
    # is at the inner wall surface; sectioning there would produce only a
    # tangent edge rather than the functional cylindrical hole.
    hole_owner = {
        45: "aida_head_cosmetic_rear",
        135: "aida_head_cosmetic_rear",
        225: "aida_head_cosmetic_front",
        315: "aida_head_cosmetic_front",
    }
    for angle, part in hole_owner.items():
        direction = np.asarray(head_cad.radial_direction(angle), dtype=float)
        center = np.asarray(head_cad.radial_point(hp.cosmetic_neck_outer_radius - 0.5, angle, hp.shell_screw_z), dtype=float)
        specs.append(
            {
                "part": part,
                "name": f"neck M2 clearance hole {angle} deg",
                "kind": "circle",
                "center": center.tolist(),
                "normal": direction.tolist(),
                "expected_diameter_mm": hp.screw_clearance_m2,
                "min_diameter_mm": 2.16,
                "max_diameter_mm": 2.24,
                "max_roundness_error_mm": 0.01,
                "section_search_radius_mm": 2.0,
            }
        )
    # Four radial M2 tapping pilots in the structural core base.  These are
    # measured normal to their radial axes; shell clearance holes alone do not
    # prove that the screw engagement cylinder survived CAD export.
    for angle in (45, 135, 225, 315):
        direction = np.asarray(head_cad.radial_direction(angle), dtype=float)
        center = np.asarray(head_cad.radial_point(28.3, angle, head_cad.P.shell_screw_z), dtype=float)
        specs.append(
            {
                "part": "aida_head_core_m15x3",
                "name": f"core radial M2 pilot {angle} deg",
                "kind": "circle",
                "center": center.tolist(),
                "normal": direction.tolist(),
                "expected_diameter_mm": head_cad.P.screw_pilot_m2,
                "min_diameter_mm": head_cad.P.screw_pilot_m2 - 0.02,
                "max_diameter_mm": head_cad.P.screw_pilot_m2 + 0.02,
                "max_roundness_error_mm": 0.01,
                "section_search_radius_mm": 2.0,
            }
        )
    # Body bearing bores.  The CAD bore is intentionally 18.9 mm; slicer hole
    # compensation and the separate press-fit validation account for the final
    # printed effective diameter.
    for z, label in ((30.5, "lower"), (40.5, "upper")):
        specs.append(
            {
                "part": "aida_diff_upper_frame",
                "name": f"6800ZZ bore {label}",
                "kind": "circle",
                "center": [0.0, 0.0, z],
                "normal": [0.0, 0.0, 1.0],
                "expected_diameter_mm": 18.9,
                "min_diameter_mm": 18.88,
                "max_diameter_mm": 18.92,
                "max_roundness_error_mm": 0.015,
                "section_search_radius_mm": 10.5,
            }
        )
    # Mast shaft outside diameter in an unperforated section.
    specs.append(
        {
            "part": "aida_diff_mast_servo_shaft",
            "name": "mast shaft outer diameter",
            "kind": "circle",
            "center": [0.0, 0.0, 30.0],
            "normal": [0.0, 0.0, 1.0],
            "expected_diameter_mm": 9.9,
            "min_diameter_mm": 9.88,
            "max_diameter_mm": 9.92,
            "max_roundness_error_mm": 0.012,
            "section_search_radius_mm": 5.5,
        }
    )
    # Lower-chassis frame-fastener clearance cylinders and 45 degree cone
    # sections.  These dimensions prove that the M3 shafts have positive radial
    # clearance even though the fully seated flat-head cone intentionally
    # touches the printed countersink.
    dp = diff_cad.P
    fastener = diff_cad.frame_fastener_dimensions(dp)
    for x in (-dp.frame_fastener_hole_x, dp.frame_fastener_hole_x):
        for y in (-dp.frame_fastener_hole_y, dp.frame_fastener_hole_y):
            specs.append(
                {
                    "part": "aida_diff_lower_chassis",
                    "name": f"frame M3 clearance hole x{x:+.0f} y{y:+.0f}",
                    "kind": "circle",
                    "center": [x, y, -20.0],
                    "normal": [0.0, 0.0, 1.0],
                    "expected_diameter_mm": dp.screw_clearance,
                    "min_diameter_mm": dp.screw_clearance - 0.02,
                    "max_diameter_mm": dp.screw_clearance + 0.02,
                    "max_roundness_error_mm": 0.01,
                    "section_search_radius_mm": 2.6,
                }
            )
            cone_z = -22.0
            cone_radius = fastener["countersink_r"] - (cone_z - (dp.frame_bottom_z - 3.0))
            specs.append(
                {
                    "part": "aida_diff_lower_chassis",
                    "name": f"frame M3 countersink cone x{x:+.0f} y{y:+.0f}",
                    "kind": "circle",
                    "center": [x, y, cone_z],
                    "normal": [0.0, 0.0, 1.0],
                    "expected_diameter_mm": 2.0 * cone_radius,
                    "min_diameter_mm": 2.0 * cone_radius - 0.02,
                    "max_diameter_mm": 2.0 * cone_radius + 0.02,
                    "max_roundness_error_mm": 0.01,
                    "section_search_radius_mm": 3.0,
                }
            )
    # Mast mechanical interfaces.  Robust section fitting isolates the target
    # cylindrical boundary where coaxial sockets and transverse pin holes meet.
    specs.extend(
        [
            {
                "part": "aida_diff_mast_servo_shaft",
                "name": "mast shaft M3 coupler pin hole",
                "kind": "circle",
                "center": [0.0, 0.0, dp.mast_coupler_pin_z],
                "normal": [1.0, 0.0, 0.0],
                "expected_diameter_mm": 3.2,
                "min_diameter_mm": 3.18,
                "max_diameter_mm": 3.22,
                "max_roundness_error_mm": 0.01,
                "section_search_radius_mm": 2.6,
            },
            {
                "part": "aida_diff_mast_servo_shaft",
                "name": "mast shaft M3 cap cross-pin hole",
                "kind": "circle",
                "center": [0.0, 0.0, dp.mast_crosspin_z],
                "normal": [1.0, 0.0, 0.0],
                "expected_diameter_mm": 3.4,
                "min_diameter_mm": 3.38,
                "max_diameter_mm": 3.42,
                "max_roundness_error_mm": 0.01,
                "section_search_radius_mm": 2.8,
            },
            {
                "part": "aida_diff_mast_cap_m15x3",
                "name": "mast cap shaft socket",
                "kind": "circle",
                "center": [0.0, 0.0, 46.0],
                "normal": [0.0, 0.0, 1.0],
                "expected_diameter_mm": 10.2,
                "min_diameter_mm": 10.18,
                "max_diameter_mm": 10.22,
                "max_roundness_error_mm": 0.015,
                "section_search_radius_mm": 6.2,
            },
            {
                "part": "aida_diff_mast_horn_coupler",
                "name": "servo horn pocket",
                "kind": "circle",
                "center": [0.0, 0.0, dp.mast_coupler_bottom_z + 2.0],
                "normal": [0.0, 0.0, 1.0],
                "expected_diameter_mm": 2.0 * dp.mast_coupler_horn_pocket_radius,
                "min_diameter_mm": 2.0 * dp.mast_coupler_horn_pocket_radius - 0.02,
                "max_diameter_mm": 2.0 * dp.mast_coupler_horn_pocket_radius + 0.02,
                "max_roundness_error_mm": 0.015,
                "section_search_radius_mm": 10.4,
            },
            {
                "part": "aida_diff_mast_horn_coupler",
                "name": "horn coupler shaft socket",
                "kind": "circle",
                "center": [0.0, 0.0, 20.0],
                "normal": [0.0, 0.0, 1.0],
                "expected_diameter_mm": dp.mast_shaft_diameter + 0.2,
                "min_diameter_mm": dp.mast_shaft_diameter + 0.18,
                "max_diameter_mm": dp.mast_shaft_diameter + 0.22,
                "max_roundness_error_mm": 0.015,
                "section_search_radius_mm": 6.2,
            },
            {
                "part": "aida_head_antenna_mast",
                "name": "antenna mast coax bore",
                "kind": "circle",
                "center": [10.0, 14.0, 70.0],
                "normal": [0.0, 0.0, 1.0],
                "expected_diameter_mm": hp.antenna_mast_bore_diameter_mm,
                "min_diameter_mm": hp.antenna_mast_bore_diameter_mm - 0.02,
                "max_diameter_mm": hp.antenna_mast_bore_diameter_mm + 0.02,
                "max_roundness_error_mm": 0.01,
                "section_search_radius_mm": 1.3,
            },
        ]
    )
    return specs


def wall_specs():
    hp = head_cad.P
    # Exact inward normal sampling of the spherical cosmetic skin.
    x, z = -15.0, 30.0
    y = -math.sqrt(hp.cosmetic_outer_radius**2 - x * x - (z - hp.cosmetic_sphere_center_z) ** 2)
    sphere_point = np.array([x, y, z], dtype=float)
    sphere_normal = unit(sphere_point - np.array([0.0, 0.0, hp.cosmetic_sphere_center_z]))
    sphere_origin = sphere_point + sphere_normal * 0.2

    # Matching rear-half spherical skin sample.
    rear_y = math.sqrt(hp.cosmetic_outer_radius**2 - x * x - (z - hp.cosmetic_sphere_center_z) ** 2)
    rear_sphere_point = np.array([x, rear_y, z], dtype=float)
    rear_sphere_normal = unit(rear_sphere_point - np.array([0.0, 0.0, hp.cosmetic_sphere_center_z]))
    rear_sphere_origin = rear_sphere_point + rear_sphere_normal * 0.2

    # ToF baffle plate in local carrier coordinates, at a surviving solid area.
    x_axis, short_axis, optical = head_cad.tof_sensor_frame()
    tof_center = np.asarray(head_cad.P.tof_center, dtype=float)
    baffle_x, baffle_v = 8.0, -5.0
    baffle_origin = tof_center + x_axis * baffle_x + short_axis * baffle_v + optical * 5.0

    eye, eye_normal, eye_width_axis, eye_height_axis = head_cad.tof_eye_tangent_frame()
    eye_center = np.asarray(eye["center"], dtype=float)
    eye_normal = np.asarray(eye_normal, dtype=float)
    eye_width_axis = np.asarray(eye_width_axis, dtype=float)
    eye_height_axis = np.asarray(eye_height_axis, dtype=float)
    eye_patch_point = eye_center - eye_width_axis * 8.0 + eye_height_axis * 4.0
    eye_patch_origin = eye_patch_point + eye_normal * 1.5
    reinforced_neck_expected = hp.cosmetic_wall + hp.cosmetic_lower_reinforcement_thickness_mm
    eye_patch_expected = hp.cosmetic_wall + hp.tof_eye_reinforcement_thickness_mm
    mast_d = diff_cad.mast_dimensions(diff_cad.P, 15.0, 3.0)
    specs = [
        {"part": "aida_head_core_m15x3", "name": "core tray roof", "origin": [-5.0, 0.0, 35.0], "direction": [0, 0, -1], "expected": 1.4},
        {"part": "aida_head_core_m15x3", "name": "core front wall", "origin": [-5.0, -23.0, 15.0], "direction": [0, 1, 0], "expected": 1.4},
        {"part": "aida_head_core_m15x3", "name": "core side wall", "origin": [25.0, 0.0, 15.0], "direction": [-1, 0, 0], "expected": 1.4},
        {"part": "aida_head_core_m15x3", "name": "ToF baffle plate", "origin": baffle_origin.tolist(), "direction": (-optical).tolist(), "expected": hp.tof_baffle_thickness_mm},
        {"part": "aida_head_core_rear_cover", "name": "rear cover plate", "origin": [0.0, 14.0, 15.0], "direction": [0, -1, 0], "expected": 1.2},
        {"part": "aida_head_cosmetic_front", "name": "camera boss front plate", "origin": [12.0, -45.0, 22.0], "direction": [0, 1, 0], "expected": hp.camera_boss_front_plate_mm},
        {"part": "aida_head_cosmetic_front", "name": "cosmetic dome skin", "origin": sphere_origin.tolist(), "direction": (-sphere_normal).tolist(), "expected": 0.85, "min": 0.80, "max": 0.90},
        {"part": "aida_head_cosmetic_front", "name": "ToF eye hidden reinforcement", "origin": eye_patch_origin.tolist(), "direction": (-eye_normal).tolist(), "expected": eye_patch_expected, "min": eye_patch_expected - 0.08, "max": eye_patch_expected + 0.08},
        {"part": "aida_head_cosmetic_front", "name": "cosmetic neck skin", "origin": [35.0, 0.0, -1.0], "direction": [-1, 0, 0], "expected": reinforced_neck_expected, "min": reinforced_neck_expected - 0.05, "max": reinforced_neck_expected + 0.05},
        {"part": "aida_head_cosmetic_rear", "name": "rear cosmetic dome skin", "origin": rear_sphere_origin.tolist(), "direction": (-rear_sphere_normal).tolist(), "expected": 0.85, "min": 0.80, "max": 0.90},
        {"part": "aida_head_cosmetic_rear", "name": "rear cosmetic neck skin", "origin": [35.0, 3.0, -1.0], "direction": [-1, 0, 0], "expected": reinforced_neck_expected, "min": reinforced_neck_expected - 0.05, "max": reinforced_neck_expected + 0.05},
        {"part": "aida_head_antenna_mast", "name": "antenna mast tube wall", "origin": [14.0, 14.0, 70.0], "direction": [-1, 0, 0], "expected": 0.9, "min": 0.86, "max": 0.94},
        {"part": "aida_diff_upper_frame", "name": "upper frame deck", "origin": [0.0, 10.0, -15.0], "direction": [0, 0, -1], "expected": 2.5},
        {"part": "aida_diff_upper_frame", "name": "bearing tower post radial wall", "origin": [15.0, 13.5, 35.0], "direction": [-1, 0, 0], "expected": 4.5},
        {"part": "aida_diff_lower_chassis", "name": "lower chassis frame flange", "origin": [0.0, 0.0, -25.0], "direction": [0, 0, 1], "expected": 3.0},
        {"part": "aida_diff_lower_chassis", "name": "lower chassis battery side plate", "origin": [30.0, 28.0, -55.0], "direction": [0, -1, 0], "expected": 3.0},
        {"part": "aida_diff_mast_horn_coupler", "name": "horn coupler end wall", "origin": [0.0, 0.0, 22.0], "direction": [0, 0, -1], "expected": 2.0},
        {"part": "aida_diff_mast_cap_m15x3", "name": "left magnet pocket floor", "origin": [-mast_d["spacing"] / 2.0, 0.0, mast_d["cap_top"] - 0.1], "direction": [0, 0, -1], "expected": 1.5},
        {"part": "aida_diff_mast_cap_m15x3", "name": "right magnet pocket floor", "origin": [mast_d["spacing"] / 2.0, 0.0, mast_d["cap_top"] - 0.1], "direction": [0, 0, -1], "expected": 1.5},
    ]
    return specs


def main():
    meshes = {}
    missing = []
    for name in PRODUCTION_PARTS:
        path = OUT / f"{name}.stl"
        if not path.exists():
            missing.append(str(path))
            continue
        meshes[name] = trimesh.load_mesh(path, process=True)

    result = {
        "schema": "print_part_quality_v6/v1",
        "generated_by": "cad/v6_verification/print_part_quality_v6.py",
        "production_parts": PRODUCTION_PARTS,
        "missing_files": missing,
        "mesh_quality": {},
        "wall_thickness_probes": [],
        "critical_circular_features": [],
        "print_orientation": {},
        "pass": False,
    }
    if missing:
        OUTPUT_PATH.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
        print(json.dumps({"pass": False, "missing_files": missing}, indent=2))
        return 1

    mesh_pass = True
    for name, mesh in meshes.items():
        quality = mesh_quality(mesh)
        quality["pass"] = bool(
            quality["watertight"]
            and quality["winding_consistent"]
            and quality["is_volume"]
            and quality["nonmanifold_or_boundary_edges"] == 0
            and quality["degenerate_faces_lt_1e-10_mm2"] == 0
            and quality["duplicate_faces"] == 0
            and quality["volume_mm3"] > 0.0
        )
        mesh_pass &= quality["pass"]
        result["mesh_quality"][name] = quality
        result["print_orientation"][name] = print_orientation_report(mesh, PRINT_ROTATE_X_DEG[name])

    wall_results = [wall_probe(meshes[spec["part"]], spec) for spec in wall_specs()]
    result["wall_thickness_probes"] = wall_results

    feature_results = []
    for spec in feature_specs():
        measurement = circular_feature_on_plane(
            meshes[spec["part"]],
            spec["center"],
            spec["normal"],
            spec.get("section_search_radius_mm", 3.0),
        )
        row = {
            "part": spec["part"],
            "name": spec["name"],
            "expected_diameter_mm": spec["expected_diameter_mm"],
            "measurement": measurement,
        }
        if "error" in measurement:
            row["pass"] = bool(spec.get("optional_if_no_intersection", False))
            row["optional_note"] = "feature is absent from this shell half or not intersected by the probe plane"
        else:
            row["pass"] = bool(
                spec["min_diameter_mm"] <= measurement["diameter_mm"] <= spec["max_diameter_mm"]
                and measurement["max_abs_roundness_error_mm"] <= spec["max_roundness_error_mm"]
            )
        feature_results.append(row)
    result["critical_circular_features"] = feature_results

    wall_pass = all(row["pass"] for row in wall_results)
    feature_pass = all(row["pass"] for row in feature_results)
    result["summary"] = {
        "mesh_quality_pass": mesh_pass,
        "wall_thickness_probe_pass": wall_pass,
        "critical_circular_feature_pass": feature_pass,
        "wall_probe_failures": [row["name"] for row in wall_results if not row["pass"]],
        "feature_failures": [row["name"] for row in feature_results if not row["pass"]],
    }
    result["pass"] = bool(not missing and mesh_pass and wall_pass and feature_pass)
    OUTPUT_PATH.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        json.dumps(
            {
                "pass": result["pass"],
                "mesh_quality_pass": mesh_pass,
                "wall_probe_failures": result["summary"]["wall_probe_failures"],
                "feature_failures": result["summary"]["feature_failures"],
                "output": str(OUTPUT_PATH),
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
