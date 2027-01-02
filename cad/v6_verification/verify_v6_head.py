#!/usr/bin/env python3
"""Independent geometric and mass verification for the v6 head."""

from __future__ import annotations

import itertools
import json
import math
import sys
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import trimesh
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "cad"))
import generate_head_parts as g  # noqa: E402
from generate_drive_unit import mast_dimensions, triangulated_volume_mm3  # noqa: E402

OUT = ROOT / "cad" / "output"
JSON_OUT = Path(__file__).resolve().parent / "v6_head_checks.json"
HEAD_VALIDATION = OUT / "head_validation.json"
PRINTED = [
    "aida_head_core_m15x3",
    "aida_head_core_rear_cover",
    "aida_head_cosmetic_front",
    "aida_head_cosmetic_rear",
    "aida_head_antenna_mast",
]


def load_printed():
    return {
        name: trimesh.load(OUT / f"{name}.stl", force="mesh")
        for name in PRINTED
    }


def bounds_overlap(a, b):
    if a.bounds is None or b.bounds is None:
        return False
    return bool(np.all(a.bounds[1] >= b.bounds[0]) and np.all(b.bounds[1] >= a.bounds[0]))


def intersection_volume(a, b):
    if not bounds_overlap(a, b):
        return 0.0
    try:
        it = trimesh.boolean.intersection([a, b], engine="manifold")
        if it is None or it.is_empty:
            return 0.0
        return max(0.0, triangulated_volume_mm3(it))
    except Exception:
        return None


def interference_report(printed, refs):
    rows = []

    def add(kind, a_name, a, b_name, b):
        volume = intersection_volume(a, b)
        intentional = "reference_ptfe_contact_pads" in (a_name, b_name)
        rows.append(
            {
                "kind": kind,
                "part_a": a_name,
                "part_b": b_name,
                "intersection_volume_mm3": None if volume is None else round(volume, 6),
                "pass": None if volume is None else volume <= 1e-9,
                "intentional_contact": intentional,
            }
        )

    printed_items = list(printed.items())
    for (an, am), (bn, bm) in itertools.combinations(printed_items, 2):
        add("printed-printed", an, am, bn, bm)
    for pn, pm in printed_items:
        for rn, rm in refs:
            add("printed-reference", pn, pm, rn, rm)
    for (an, am), (bn, bm) in itertools.combinations(refs, 2):
        add("reference-reference", an, am, bn, bm)
    return rows


def mass_report(printed, refs):
    density_g_mm3 = 1.24e-3
    printed_items = [
        {
            "name": name,
            "mass_g": float(mesh.volume * density_g_mm3),
            "center_z_mm": float(mesh.center_mass[2]),
            "center_mm": [float(x) for x in mesh.center_mass],
        }
        for name, mesh in printed.items()
    ]

    # Same fixed-component remainder method as the independent delta check:
    # the legacy v5 printed mass/CoM is subtracted from the validated 59.67 g,
    # 12.82 mm assembly state.  These two values are the measured remainder.
    remainder = {"name": "fixed_components_remainder", "mass_g": 6.69, "center_z_mm": 3.77}
    base = printed_items + [remainder]

    refmap = dict(refs)
    ballast = g.ballast_spec()
    ballast_item = {
        "name": "reference_head_ballast",
        "mass_g": float(ballast["mass_g"]),
        "center_z_mm": float(ballast["center"][2]),
    }

    def z_of(ref_name, fallback):
        mesh = refmap.get(ref_name)
        if mesh is None or mesh.is_empty:
            return fallback
        return float(mesh.center_mass[2])

    def total(extra):
        items = base + extra
        mass = sum(x["mass_g"] for x in items)
        com_z = sum(x["mass_g"] * x["center_z_mm"] for x in items) / mass
        return {
            "mass_g": mass,
            "com_z_mm": com_z,
            "com_above_sphere_top_mm": com_z,
            "items": [
                {
                    "name": x["name"],
                    "mass_g": round(x["mass_g"], 4),
                    "center_z_mm": round(x["center_z_mm"], 4),
                    "moment_g_mm": round(x["mass_g"] * x["center_z_mm"], 4),
                }
                for x in items
            ],
        }

    tof_z = z_of("reference_vl53l5cx_pololu3417", float(g.P.tof_center[2]))
    harness_z = z_of("reference_vl53l5cx_i2c_harness", 36.0)
    coax_z = z_of("reference_ufl_113mm_wire_antenna", 49.0)
    epoxy_z = float(g.P.tof_center[2])

    ballast_items = [ballast_item] if ballast_item["mass_g"] > 0.0 else []
    nominal_extra = [
        *ballast_items,
        {"name": "tof_sensor", "mass_g": 0.5, "center_z_mm": tof_z},
        {"name": "tof_harness", "mass_g": 0.5, "center_z_mm": harness_z},
        {"name": "antenna_coax", "mass_g": 0.5, "center_z_mm": coax_z},
        {"name": "epoxy", "mass_g": 0.3, "center_z_mm": epoxy_z},
    ]
    conservative_extra = [
        *ballast_items,
        {"name": "tof_sensor", "mass_g": 0.6, "center_z_mm": tof_z},
        {"name": "tof_harness", "mass_g": 0.8, "center_z_mm": harness_z},
        {"name": "antenna_coax", "mass_g": 0.8, "center_z_mm": coax_z},
        {"name": "epoxy", "mass_g": 0.6, "center_z_mm": epoxy_z},
    ]
    return {
        "method": "v5 delta remainder, STL volume x 1.24 g/cm3, optional ballast and small parts itemized",
        "printed_only": total([]),
        "nominal": total(nominal_extra),
        "conservative": total(conservative_extra),
    }


def ray_hits(mesh, origin, direction):
    loc, _, _ = mesh.ray.intersects_location([origin], [direction])
    if not len(loc):
        return None
    return float(np.min(np.linalg.norm(loc - origin, axis=1)))


def batch_mesh_hit_distances(mesh, origins, directions):
    """Nearest positive ray/mesh distance for a batch of unit-direction rays."""
    origins = np.asarray(origins, dtype=float)
    directions = np.asarray(directions, dtype=float)
    directions = directions / np.linalg.norm(directions, axis=1)[:, None]
    locations, ray_indices, _ = mesh.ray.intersects_location(origins, directions, multiple_hits=True)
    distances_out = np.full(len(origins), np.inf)
    if len(locations) == 0:
        return distances_out
    distances = np.sum((locations - origins[ray_indices]) * directions[ray_indices], axis=1)
    valid = distances > 1e-8
    np.minimum.at(distances_out, ray_indices[valid], distances[valid])
    return distances_out


def batch_scene_hits(printed, origins, directions, include_sphere_table=True):
    """Nearest hit distance and object name for batches of optical rays."""
    origins = np.asarray(origins, dtype=float)
    directions = np.asarray(directions, dtype=float)
    directions = directions / np.linalg.norm(directions, axis=1)[:, None]
    best_t = np.full(len(origins), np.inf)
    best_name = np.full(len(origins), "", dtype=object)
    for name, mesh in printed.items():
        distances = batch_mesh_hit_distances(mesh, origins, directions)
        closer = distances < best_t
        best_t[closer] = distances[closer]
        best_name[closer] = name
    if include_sphere_table:
        center = np.array([0.0, 0.0, -75.0])
        radius = 75.0
        oc = origins - center
        b = np.sum(oc * directions, axis=1)
        c = np.sum(oc * oc, axis=1) - radius * radius
        disc = b * b - c
        hit_sphere = disc >= 0.0
        sphere_t = np.full(len(origins), np.inf)
        sphere_t[hit_sphere] = -b[hit_sphere] - np.sqrt(disc[hit_sphere])
        sphere_t[sphere_t <= 1e-8] = np.inf
        closer = sphere_t < best_t
        best_t[closer] = sphere_t[closer]
        best_name[closer] = "sphere"

        downward = directions[:, 2] < 0.0
        table_t = np.full(len(origins), np.inf)
        table_t[downward] = (-150.0 - origins[downward, 2]) / directions[downward, 2]
        table_t[table_t <= 1e-8] = np.inf
        closer = table_t < best_t
        best_t[closer] = table_t[closer]
        best_name[closer] = "table"
    best_name[~np.isfinite(best_t)] = ""
    return best_t, best_name


def sphere_hit(origin, direction):
    center = np.array([0.0, 0.0, -75.0])
    radius = 75.0
    oc = origin - center
    b = float(np.dot(oc, direction))
    c = float(np.dot(oc, oc) - radius * radius)
    disc = b * b - c
    if disc < 0:
        return None
    t = -b - math.sqrt(disc)
    return t if t > 1e-6 else None


def tof_report(printed):
    zone_x, zone_y, optical = g.tof_zone_frame()
    optical_centers = g.tof_optical_centers()
    rx_center = np.array(optical_centers["rx"], dtype=float)
    tx_center = np.array(optical_centers["tx"], dtype=float)
    blocked = []
    zone_rows = []
    lowest_row_hits = []
    zone_step = 45.0 / 8.0
    azimuth_samples_deg = []

    def direction_for(ah, av):
        direction = (
            optical * math.cos(ah) * math.cos(av)
            + zone_x * math.sin(ah) * math.cos(av)
            + zone_y * math.sin(av)
        )
        return direction / np.linalg.norm(direction)

    def cast_ray(origin, direction):
        hit = None
        for name, mesh in printed.items():
            t = ray_hits(mesh, origin, direction)
            if t is not None and (hit is None or t < hit[0]):
                hit = (t, name)
        ts = sphere_hit(origin, direction)
        if ts is not None and (hit is None or ts < hit[0]):
            hit = (ts, "sphere")
        if direction[2] < 0:
            tt = (-150.0 - origin[2]) / direction[2]
            if hit is None or tt < hit[0]:
                hit = (tt, "table")
        return hit

    def cast_zone_ray(ah, av):
        direction = direction_for(ah, av)
        return direction, cast_ray(rx_center, direction)

    for i in range(8):
        row = []
        for j in range(8):
            ah_center = -22.5 + (j + 0.5) * zone_step
            av_center = -22.5 + (i + 0.5) * zone_step
            ah = math.radians(ah_center)
            av = math.radians(av_center)
            direction, hit = cast_zone_ray(ah, av)
            sample_rows = []
            obstructing_samples = []
            # Receiver-zone centre and exact corner rays.  Emitter coverage is
            # verified separately and more strictly by the collector-exclusion
            # aperture rays below.
            for sx, sv in ((0.0, 0.0), (-0.5, -0.5), (-0.5, 0.5), (0.5, -0.5), (0.5, 0.5)):
                sah = math.radians(ah_center + sx * zone_step)
                sav = math.radians(av_center + sv * zone_step)
                sample_direction, sample_hit = cast_zone_ray(sah, sav)
                azimuth_samples_deg.append(float(math.degrees(math.atan2(sample_direction[0], -sample_direction[1]))))
                sample_entry = {
                    "offset": [sx, sv],
                    "hit": None if sample_hit is None else sample_hit[1],
                    "range_mm": None if sample_hit is None else round(sample_hit[0], 4),
                }
                sample_rows.append(sample_entry)
                if sample_hit is not None and sample_hit[1] not in ("table",):
                    obstructing_samples.append(sample_entry)
            if hit is None:
                entry = {"zone": [i, j], "hit": "none", "samples": sample_rows}
            else:
                point = rx_center + direction * hit[0]
                entry = {
                    "zone": [i, j],
                    "hit": hit[1],
                    "range_mm": round(hit[0], 4),
                    "point_mm": [round(float(x), 4) for x in point],
                    "samples": sample_rows,
                }
                lowest_row_index = 0 if zone_y[2] >= 0.0 else 7
                if i == lowest_row_index and hit[1] == "table":
                    lowest_row_hits.append(
                        {
                            "zone": [i, j],
                            "table_y_mm": float(point[1]),
                            "beyond_sphere_edge_mm": float(-75.0 - point[1]),
                            "range_mm": float(hit[0]),
                        }
                    )
            entry["obstructing_sample_count"] = len(obstructing_samples)
            entry["obstructing_samples"] = obstructing_samples
            row.append(entry)
            if obstructing_samples:
                blocked.append(
                    {
                        "zone": [i, j],
                        "center_hit": entry["hit"],
                        "obstructing_sample_count": len(obstructing_samples),
                        "obstructing_samples": obstructing_samples,
                    }
                )
        zone_rows.append(row)

    # The functional gate is the nominal 45 x 45 deg detection volume from
    # both separate optical centres.  ST's larger collector-exclusion volume
    # is sampled as engineering margin information: its datasheet dimensioning
    # rule is written for a close cover-glass aperture, while this design is
    # explicitly coverless and uses the black core baffle as the light trap.
    detection_blocked = []
    detection_sample_count = 0
    detection_step_deg = 0.5
    detection_axis = np.linspace(-22.5, 22.5, int(round(45.0 / detection_step_deg)) + 1)

    def directions_for_grid(ah_deg_values, av_deg_values):
        ah = np.radians(ah_deg_values)
        av = np.radians(av_deg_values)
        cosah = np.cos(ah)[:, None]
        cosav = np.cos(av)[:, None]
        sinah = np.sin(ah)[:, None]
        sinav = np.sin(av)[:, None]
        directions = (
            optical[None, :] * (cosah * cosav)
            + zone_x[None, :] * (sinah * cosav)
            + zone_y[None, :] * sinav
        )
        return directions / np.linalg.norm(directions, axis=1)[:, None]

    for optical_name, origin in (("rx", rx_center), ("tx", tx_center)):
        ah_grid, av_grid = np.meshgrid(detection_axis, detection_axis, indexing="ij")
        ah_flat = ah_grid.ravel()
        av_flat = av_grid.ravel()
        directions = directions_for_grid(ah_flat, av_flat)
        origins = np.repeat(origin[None, :], len(directions), axis=0)
        distances, hit_names = batch_scene_hits(printed, origins, directions)
        detection_sample_count += len(directions)
        for index in np.nonzero((hit_names != "") & (hit_names != "table"))[0]:
            detection_blocked.append(
                {
                    "optical_center": optical_name,
                    "angles_deg": [float(ah_flat[index]), float(av_flat[index])],
                    "hit": str(hit_names[index]),
                    "range_mm": round(float(distances[index]), 4),
                }
            )

    # ST defines a larger rectangular collector-exclusion volume of
    # 55.5 x 61 deg around the separate optical centres.  Dense sampled rays
    # quantify how much of that cover-glass margin volume remains clear in the
    # coverless printed aperture; the hard optical gate remains the nominal
    # detection envelope and all 64 receiver zones.
    exclusion_blocked = []
    exclusion_sample_count = 0
    exclusion_step_h_deg = 0.75
    exclusion_step_v_deg = 1.0
    exclusion_axis_h = np.linspace(
        -g.P.tof_exclusion_half_horizontal_deg,
        g.P.tof_exclusion_half_horizontal_deg,
        int(round(2.0 * g.P.tof_exclusion_half_horizontal_deg / exclusion_step_h_deg)) + 1,
    )
    exclusion_axis_v = np.linspace(
        -g.P.tof_exclusion_half_vertical_deg,
        g.P.tof_exclusion_half_vertical_deg,
        int(round(2.0 * g.P.tof_exclusion_half_vertical_deg / exclusion_step_v_deg)) + 1,
    )
    for optical_name, origin in (("rx", rx_center), ("tx", tx_center)):
        ah_grid, av_grid = np.meshgrid(exclusion_axis_h, exclusion_axis_v, indexing="ij")
        ah_flat = ah_grid.ravel()
        av_flat = av_grid.ravel()
        directions = directions_for_grid(ah_flat, av_flat)
        origins = np.repeat(origin[None, :], len(directions), axis=0)
        distances, hit_names = batch_scene_hits(printed, origins, directions)
        exclusion_sample_count += len(directions)
        for index in np.nonzero((hit_names != "") & (hit_names != "table"))[0]:
            exclusion_blocked.append(
                {
                    "optical_center": optical_name,
                    "angles_deg": [float(ah_flat[index]), float(av_flat[index])],
                    "hit": str(hit_names[index]),
                    "range_mm": round(float(distances[index]), 4),
                }
            )

    eye, _eye_normal, eye_width_axis, eye_height_axis = g.tof_eye_tangent_frame()
    camera_eye_distance = float(math.hypot(eye["center"][0] - g.P.camera_center_x, eye["center"][2] - g.P.camera_center_z))
    toward_camera = np.array(
        [g.P.camera_center_x - eye["center"][0], g.P.camera_center_z - eye["center"][2]],
        dtype=float,
    )
    toward_camera /= np.linalg.norm(toward_camera)
    width_xz = np.array([eye_width_axis[0], eye_width_axis[2]], dtype=float)
    height_xz = np.array([eye_height_axis[0], eye_height_axis[2]], dtype=float)
    # Conservative rectangular support radius in the camera direction in the
    # front-view XZ projection.  Corner rounding only reduces this value.
    eye_support_radius = (
        float(g.P.tof_eye_width_mm) / 2.0 * abs(float(np.dot(toward_camera, width_xz)))
        + float(g.P.tof_eye_height_mm) / 2.0 * abs(float(np.dot(toward_camera, height_xz)))
    )
    camera_eye_edge_clearance = camera_eye_distance - g.P.camera_boss_outer_radius_mm - eye_support_radius
    pass_receiver_zones = len(blocked) == 0
    pass_detection = len(detection_blocked) == 0
    pass_exclusion = len(exclusion_blocked) == 0
    return {
        "center_mm": [float(x) for x in np.array(g.P.tof_center, dtype=float)],
        "receiver_optical_center_mm": [float(x) for x in rx_center],
        "emitter_optical_center_mm": [float(x) for x in tx_center],
        "zone_horizontal_axis": [float(x) for x in zone_x],
        "zone_vertical_axis": [float(x) for x in zone_y],
        "lowest_row_index": int(0 if zone_y[2] >= 0.0 else 7),
        "tilt_down_deg": float(g.P.tof_tilt_down_deg),
        "yaw_left_deg": float(g.P.tof_yaw_left_deg),
        "roll_deg": float(g.P.tof_roll_deg),
        "azimuth_coverage_deg": [
            min(azimuth_samples_deg),
            max(azimuth_samples_deg),
        ],
        "azimuth_center_offset_deg": (min(azimuth_samples_deg) + max(azimuth_samples_deg)) / 2.0,
        "optical_axis_azimuth_deg": float(math.degrees(math.atan2(optical[0], -optical[1]))),
        "eye_center_mm": [float(x) for x in eye["center"]],
        "eye_axis_center_mm": [float(x) for x in eye["axis_center"]],
        "eye_width_mm": float(g.P.tof_eye_width_mm),
        "eye_height_mm": float(g.P.tof_eye_height_mm),
        "eye_corner_radius_mm": float(g.P.tof_eye_corner_radius_mm),
        "eye_support_radius_toward_camera_mm": eye_support_radius,
        "camera_eye_center_distance_xz_mm": camera_eye_distance,
        "camera_eye_edge_clearance_mm": camera_eye_edge_clearance,
        "eye_axis_distance_mm": float(eye["axis_distance_mm"]),
        "eye_note": "separate Rx/Tx optical centres; hard gate is the 45 x 45 deg detection envelope, with the 55.5 x 61 deg collector-exclusion envelope reported as coverless-aperture margin",
        "blocked_count": len(blocked),
        "blocked_zones": blocked,
        "optical_detection": {
            "half_angle_deg": 22.5,
            "angular_step_deg": detection_step_deg,
            "sample_count": int(detection_sample_count),
            "blocked_count": len(detection_blocked),
            "blocked_samples": detection_blocked,
            "pass": pass_detection,
        },
        "optical_exclusion": {
            "half_angles_deg": [
                float(g.P.tof_exclusion_half_horizontal_deg),
                float(g.P.tof_exclusion_half_vertical_deg),
            ],
            "angular_step_deg": [exclusion_step_h_deg, exclusion_step_v_deg],
            "sample_count": int(exclusion_sample_count),
            "blocked_count": len(exclusion_blocked),
            "blocked_samples": exclusion_blocked,
            "pass": pass_exclusion,
        },
        "lowest_row_table_hits": lowest_row_hits,
        "lowest_row_min_beyond_sphere_edge_mm": min((x["beyond_sphere_edge_mm"] for x in lowest_row_hits), default=None),
        "lowest_row_max_beyond_sphere_edge_mm": max((x["beyond_sphere_edge_mm"] for x in lowest_row_hits), default=None),
        "pass_blocked": pass_receiver_zones and pass_detection,
        "pass_lowest_row": bool(lowest_row_hits) and 150.0 <= min(x["beyond_sphere_edge_mm"] for x in lowest_row_hits) <= 170.0,
        "pass_eye_separation": camera_eye_edge_clearance >= 2.0,
        "pass_forward_centering": abs(float(g.P.tof_yaw_left_deg)) <= 5.0 and abs((min(azimuth_samples_deg) + max(azimuth_samples_deg)) / 2.0) <= 5.0,
        "zones": zone_rows,
    }


def camera_lens_front_y():
    # The reference lens barrel is 2.0 mm long along Y and centered 0.5 mm in
    # front of the square module face.  Its front therefore protrudes 1.0 mm
    # beyond camera_pod_front_y.  This is the physical pupil-side origin used
    # for the directional FOV gate; the legacy printed-pod-front origin is
    # reported separately so the verification change cannot hide a regression.
    return g.P.camera_pod_front_y - 1.0


def camera_fov_report(printed, origin_y, thresholds):
    origin = np.array([g.P.camera_center_x, origin_y, g.P.camera_center_z])
    angular_step_deg = 0.1
    scan_angles = np.arange(angular_step_deg, 80.0 + angular_step_deg / 2.0, angular_step_deg)
    result = {
        "origin_mm": [float(origin[0]), float(origin[1]), float(origin[2])],
        "directional_thresholds_deg": thresholds,
        "angular_step_deg": angular_step_deg,
    }
    for name, base in {
        "left": (-1.0, 0.0),
        "right": (1.0, 0.0),
        "up": (0.0, 1.0),
        "down": (0.0, -1.0),
        "diag": (0.7071, 0.7071),
    }.items():
        theta = np.radians(scan_angles)
        directions = np.column_stack(
            [
                base[0] * np.sin(theta),
                -np.cos(theta),
                base[1] * np.sin(theta),
            ]
        )
        origins = np.repeat(origin[None, :], len(directions), axis=0)
        distances, hit_names = batch_scene_hits(printed, origins, directions, include_sphere_table=False)
        blocked_indices = np.nonzero(hit_names != "")[0]
        if len(blocked_indices) == 0:
            clear_angle = 80.0
            blocker = None
            first_blocked_angle = None
        else:
            first = int(blocked_indices[0])
            first_blocked_angle = float(scan_angles[first])
            clear_angle = float(scan_angles[first] - angular_step_deg)
            blocker = [str(hit_names[first])]
        result[name] = {
            "clear_half_angle_deg": clear_angle,
            "first_blocked_angle_deg": first_blocked_angle,
            "blocker": blocker,
            "required_deg": thresholds[name],
            "pass": clear_angle >= thresholds[name],
        }
    result["pass"] = all(v["pass"] for k, v in result.items() if isinstance(v, dict) and "pass" in v)
    return result


def nearest_mesh_hit(mesh, origin, direction):
    return ray_hits(mesh, origin, direction)


def camera_aperture_report(printed, refs):
    refmap = dict(refs)
    shell = printed["aida_head_cosmetic_front"]
    cx = float(g.P.camera_center_x)
    cz = float(g.P.camera_center_z)
    lens_radius = float(g.P.camera_lens_radius_mm)
    design_radius = lens_radius + float(g.P.camera_shell_lens_clearance_mm)

    # Measure the cylindrical aperture wall at the middle of the flat front
    # plate.  Rays start at the camera axis in the empty bore and travel in the
    # XZ plane; the first shell hit is the printed opening radius at that
    # azimuth.  This avoids planar boss-face vertices, which span every radius
    # outside the hole and are not part of the aperture wall.
    aperture_mid_y = g.P.camera_boss_front_y + g.P.camera_boss_front_plate_mm / 2.0
    radius_rows = []
    radial_angles = np.linspace(0.0, 2.0 * math.pi, 128, endpoint=False)
    for angle in radial_angles:
        radial_direction = np.array([math.cos(angle), 0.0, math.sin(angle)])
        hit = nearest_mesh_hit(shell, np.array([cx, aperture_mid_y, cz]), radial_direction)
        if hit is not None:
            point = np.array([cx, aperture_mid_y, cz]) + radial_direction * hit
            radius_rows.append(
                {
                    "angle_deg": float(math.degrees(angle)),
                    "radius_mm": hit,
                    "x_mm": float(point[0]),
                    "z_mm": float(point[2]),
                }
            )
    if radius_rows:
        mesh_radius_min = float(min(row["radius_mm"] for row in radius_rows))
        mesh_radius_max = float(max(row["radius_mm"] for row in radius_rows))
        xy = np.array([[row["x_mm"], row["z_mm"]] for row in radius_rows])
        a_matrix = np.column_stack([xy[:, 0], xy[:, 1], np.ones(len(xy))])
        b_vector = -(xy[:, 0] ** 2 + xy[:, 1] ** 2)
        fit_a, fit_b, _fit_c = np.linalg.lstsq(a_matrix, b_vector, rcond=None)[0]
        fitted_center_x = float(-fit_a / 2.0)
        fitted_center_z = float(-fit_b / 2.0)
        center_offset = float(math.hypot(fitted_center_x - cx, fitted_center_z - cz))
    else:
        mesh_radius_min = None
        mesh_radius_max = None
        fitted_center_x = None
        fitted_center_z = None
        center_offset = None

    direction = np.array([0.0, 1.0, 0.0])
    samples = []
    core_names = {"aida_head_core_m15x3", "aida_head_core_rear_cover"}
    shell_names = {"aida_head_cosmetic_front", "aida_head_cosmetic_rear", "aida_head_antenna_mast"}
    camera_mesh = refmap["reference_camera_module"]
    test_meshes = list(printed.items()) + [("reference_camera_module", camera_mesh)]
    radial_positions = np.linspace(0.0, 0.995 * design_radius, 9)
    angles = np.linspace(0.0, 2.0 * math.pi, 72, endpoint=False)
    ray_rows = []
    for radius in radial_positions:
        for angle in angles:
            ray_rows.append((float(radius), float(angle), np.array([cx + radius * math.cos(angle), -60.0, cz + radius * math.sin(angle)])))
    origins = np.array([row[2] for row in ray_rows])
    directions = np.repeat(direction[None, :], len(origins), axis=0)
    distance_by_name = {
        name: batch_mesh_hit_distances(mesh, origins, directions)
        for name, mesh in test_meshes
    }
    names = list(distance_by_name)
    distance_matrix = np.vstack([distance_by_name[name] for name in names])
    for sample_index, (radius, angle, _origin) in enumerate(ray_rows):
        column = distance_matrix[:, sample_index]
        finite = np.isfinite(column)
        first = names[int(np.argmin(column))] if np.any(finite) else "none"
        camera_hit_distance = float(distance_by_name["reference_camera_module"][sample_index])
        camera_hit = bool(np.isfinite(camera_hit_distance))
        core_before_camera = any(
            bool(np.isfinite(distance_by_name[name][sample_index]))
            and (not camera_hit or distance_by_name[name][sample_index] < camera_hit_distance - 1e-6)
            for name in core_names
        )
        shell_hit = any(
            bool(np.isfinite(distance_by_name[name][sample_index]))
            and (not camera_hit or distance_by_name[name][sample_index] < camera_hit_distance - 1e-6)
            for name in shell_names
        )
        samples.append(
            {
                "radius_mm": round(radius, 4),
                "angle_deg": round(math.degrees(angle), 3),
                "first_hit": first,
                "camera_hit": camera_hit,
                "core_before_camera": core_before_camera,
                "shell_hit_inside_aperture": shell_hit,
                "pass": camera_hit and not core_before_camera and not shell_hit,
            }
        )

    clearance_min = None if mesh_radius_min is None else mesh_radius_min - lens_radius
    clearance_max = None if mesh_radius_max is None else mesh_radius_max - lens_radius
    clearance_pass = (
        clearance_min is not None
        and clearance_max is not None
        and center_offset is not None
        and 0.3 <= clearance_min <= 0.5
        and 0.3 <= clearance_max <= 0.5
        and clearance_max - clearance_min <= 0.05
        and center_offset <= 0.05
    )
    visibility_pass = all(row["pass"] for row in samples)
    lens_front_y = camera_lens_front_y()
    axial_recess_mm = lens_front_y - float(g.P.camera_boss_front_y)
    recess_pass = 0.15 <= axial_recess_mm <= 0.40
    return {
        "center_x_mm": cx,
        "center_z_mm": cz,
        "axis": "+Y in CAD coordinates; the camera looks toward -Y",
        "lens_rim_radius_mm": lens_radius,
        "design_opening_radius_mm": design_radius,
        "design_radial_clearance_mm": design_radius - lens_radius,
        "mesh_opening_radius_min_mm": mesh_radius_min,
        "mesh_opening_radius_max_mm": mesh_radius_max,
        "mesh_fitted_center_x_mm": fitted_center_x,
        "mesh_fitted_center_z_mm": fitted_center_z,
        "mesh_center_offset_from_camera_mm": center_offset,
        "mesh_radial_clearance_min_mm": clearance_min,
        "mesh_radial_clearance_max_mm": clearance_max,
        "lens_front_y_mm": lens_front_y,
        "boss_front_y_mm": float(g.P.camera_boss_front_y),
        "lens_axial_recess_mm": axial_recess_mm,
        "lens_axial_recess_pass": recess_pass,
        "front_parallel_ray_visibility": {
            "sample_count": len(samples),
            "pass_count": sum(1 for row in samples if row["pass"]),
            "failures": [row for row in samples if not row["pass"]][:12],
            "pass": visibility_pass,
            "note": "parallel +Y rays through the front aperture; the purchased camera mesh is an occluder, so the camera body/lens can hide the core",
        },
        "pass": bool(clearance_pass and visibility_pass and recess_pass),
    }


def fit_horizontal_circle(mesh, z_mm, nominal_xy, nominal_radius_mm, tolerance_mm=0.08):
    lines = trimesh.intersections.mesh_plane(
        mesh,
        plane_normal=[0.0, 0.0, 1.0],
        plane_origin=[0.0, 0.0, z_mm],
    )
    if len(lines) == 0:
        raise RuntimeError(f"no horizontal STL intersection at z={z_mm}")
    points = lines.reshape(-1, 3)
    cx, cy = nominal_xy
    radial = np.hypot(points[:, 0] - cx, points[:, 1] - cy)
    selected = points[np.abs(radial - nominal_radius_mm) <= tolerance_mm]
    if len(selected) < 12:
        raise RuntimeError(
            f"too few circle samples at z={z_mm}, r={nominal_radius_mm}: {len(selected)}"
        )
    x = selected[:, 0]
    y = selected[:, 1]
    # x^2+y^2+a*x+b*y+c=0, solved as a linear least-squares circle fit.
    a_matrix = np.column_stack([x, y, np.ones_like(x)])
    b_vector = -(x * x + y * y)
    a_coef, b_coef, _c_coef = np.linalg.lstsq(a_matrix, b_vector, rcond=None)[0]
    center_x = -a_coef / 2.0
    center_y = -b_coef / 2.0
    fitted_radii = np.hypot(x - center_x, y - center_y)
    return {
        "z_mm": float(z_mm),
        "center_mm": [float(center_x), float(center_y)],
        "center_offset_mm": float(math.hypot(center_x - cx, center_y - cy)),
        "radius_mean_mm": float(fitted_radii.mean()),
        "radius_error_mm": float(abs(fitted_radii.mean() - nominal_radius_mm)),
        "radius_span_mm": float(fitted_radii.max() - fitted_radii.min()),
        "sample_count": int(len(selected)),
    }


def mast_report(printed):
    a = g.antenna_socket_geometry()
    mast_mesh = printed["aida_head_antenna_mast"]
    shell_mesh = printed["aida_head_cosmetic_rear"]
    nominal_xy = (float(a["x"]), float(a["y"]))
    circle_checks = {
        "mast_outer": fit_horizontal_circle(
            mast_mesh, 70.0, nominal_xy, g.P.antenna_mast_outer_diameter_mm / 2.0
        ),
        "mast_bore": fit_horizontal_circle(
            mast_mesh, 70.0, nominal_xy, g.P.antenna_mast_bore_diameter_mm / 2.0
        ),
        "mast_plug_outer": fit_horizontal_circle(mast_mesh, 52.5, nominal_xy, 2.85 / 2.0),
        "socket_outer": fit_horizontal_circle(
            shell_mesh, 52.5, nominal_xy, g.P.antenna_socket_diameter_mm / 2.0
        ),
        "socket_bore": fit_horizontal_circle(shell_mesh, 52.5, nominal_xy, 2.95 / 2.0),
        "coax_channel": fit_horizontal_circle(
            shell_mesh,
            48.0,
            nominal_xy,
            g.P.antenna_shell_coax_channel_diameter_mm / 2.0,
        ),
    }
    max_center_offset = max(row["center_offset_mm"] for row in circle_checks.values())
    max_radius_error = max(row["radius_error_mm"] for row in circle_checks.values())
    return {
        "bore_diameter_mm": float(g.P.antenna_mast_bore_diameter_mm),
        "outer_diameter_mm": float(g.P.antenna_mast_outer_diameter_mm),
        "height_above_dome_mm": float(g.P.antenna_mast_height_above_dome_mm),
        "exposed_tip_length_mm": float(a["mast_top_z"] - a["socket_top_z"]),
        "socket_top_z_mm": float(a["socket_top_z"]),
        "mast_top_z_mm": float(a["mast_top_z"]),
        "plug_diameter_mm": 2.85,
        "socket_bore_diameter_mm": 2.95,
        "plug_diametral_clearance_mm": 0.10,
        "center_xy_mm": list(nominal_xy),
        "circle_checks": circle_checks,
        "max_circle_center_offset_mm": float(max_center_offset),
        "max_circle_radius_error_mm": float(max_radius_error),
        "pass_centerlines": max_center_offset <= 0.02 and max_radius_error <= 0.02,
        "pass_exposed_tip": abs((a["mast_top_z"] - a["socket_top_z"]) - g.P.antenna_active_tip_length_mm) < 1e-6,
    }


def _closest_point_min_chunked(mesh, points, chunk=200):
    """Minimum exact triangle-surface distance from dense surface vertices.

    trimesh.proximity.closest_point can produce an empty r-tree candidate list
    when a query point lies exactly on a coplanar triangle-box boundary.  The
    nearest mesh vertex is always an upper bound on the true surface distance,
    so querying a slightly enlarged box of that radius is conservative and
    avoids that boundary-case failure without weakening the measurement.
    """
    del chunk  # retained in the worker signature's documentation history; queries are adaptive
    points = np.asarray(points, dtype=float)
    vertices = mesh.vertices[mesh.referenced_vertices]
    vertex_tree = cKDTree(vertices)
    triangles = mesh.triangles.view(np.ndarray)
    triangle_centroids = triangles.mean(axis=1)
    centroid_tree = cKDTree(triangle_centroids)
    # If a surface point is within D of the query, its triangle centroid is
    # within D plus the mesh-global maximum centroid-to-corner distance.  The
    # nearest vertex distance is an upper bound on D, so this centroid-ball
    # query is a conservative exact candidate filter.  Unlike triangle-box
    # r-tree intersection it has no coplanar-boundary empty-candidate case.
    centroid_corner_max = float(
        np.max(np.linalg.norm(triangles - triangle_centroids[:, None, :], axis=2))
    )
    best = float("inf")
    for point in points:
        vertex_distance = float(vertex_tree.query(point, k=1)[0])
        radius = vertex_distance + centroid_corner_max + 1e-7
        candidate_ids = centroid_tree.query_ball_point(point, radius)
        if not candidate_ids:
            raise RuntimeError("conservative triangle-centroid candidate query was empty")
        candidates = triangles[np.asarray(candidate_ids, dtype=int)]
        repeated = np.repeat(point[None, :], len(candidates), axis=0)
        closest = trimesh.triangles.closest_point(candidates, repeated)
        distances = np.linalg.norm(repeated - closest, axis=1)
        best = min(best, float(np.min(distances)))
    return best


def _exact_clearance_worker(job):
    reference_name, printed_name, printed_mesh, reference_points = job
    return (
        reference_name,
        printed_name,
        _closest_point_min_chunked(printed_mesh, reference_points),
    )


def _segment_segment_distances(p1, q1, p2, q2):
    """Exact distances between batches of finite 3-D line segments."""
    p1 = np.asarray(p1, dtype=float)
    q1 = np.asarray(q1, dtype=float)
    p2 = np.asarray(p2, dtype=float)
    q2 = np.asarray(q2, dtype=float)
    d1 = q1 - p1
    d2 = q2 - p2
    r = p1 - p2
    a = np.einsum("ij,ij->i", d1, d1)
    e = np.einsum("ij,ij->i", d2, d2)
    b = np.einsum("ij,ij->i", d1, d2)
    c = np.einsum("ij,ij->i", d1, r)
    f = np.einsum("ij,ij->i", d2, r)
    denominator = a * e - b * b
    count = len(a)
    best = np.full(count, np.inf)

    def evaluate(s, t):
        nonlocal best
        difference = r + s[:, None] * d1 - t[:, None] * d2
        best = np.minimum(best, np.sqrt(np.einsum("ij,ij->i", difference, difference)))

    interior = denominator > 1e-15 * np.maximum(a * e, 1e-30)
    if np.any(interior):
        ids = np.flatnonzero(interior)
        s = (b[ids] * f[ids] - c[ids] * e[ids]) / denominator[ids]
        t = (f[ids] + b[ids] * s) / e[ids]
        inside = (s >= 0.0) & (s <= 1.0) & (t >= 0.0) & (t <= 1.0)
        if np.any(inside):
            inner_ids = ids[inside]
            ss = s[inside]
            tt = t[inside]
            difference = r[inner_ids] + ss[:, None] * d1[inner_ids] - tt[:, None] * d2[inner_ids]
            best[inner_ids] = np.minimum(best[inner_ids], np.sqrt(np.einsum("ij,ij->i", difference, difference)))
    for s_value in (0.0, 1.0):
        t = np.clip((f + b * s_value) / e, 0.0, 1.0)
        evaluate(np.full(count, s_value), t)
    for t_value in (0.0, 1.0):
        s = np.clip((b * t_value - c) / a, 0.0, 1.0)
        evaluate(s, np.full(count, t_value))
    return best


def exact_mesh_surface_distance(mesh_a, mesh_b):
    """Exact minimum distance between two triangulated surfaces.

    For disjoint piecewise-linear surfaces the minimum occurs at a
    vertex-triangle pair or an edge-edge pair.  The broadphase uses exact
    triangle-AABB separation and a fixed vertex-derived upper bound, so every
    pair capable of beating that bound is retained; the primitive evaluation is
    then exact rather than a point-cloud approximation.
    """
    mesh_a = mesh_a.copy()
    mesh_b = mesh_b.copy()
    mesh_a.remove_unreferenced_vertices()
    mesh_b.remove_unreferenced_vertices()
    triangles_a = mesh_a.triangles
    triangles_b = mesh_b.triangles
    nearest_b = cKDTree(mesh_b.vertices).query(mesh_a.vertices, k=1)[1]
    initial_best = float(np.linalg.norm(mesh_a.vertices - mesh_b.vertices[nearest_b], axis=1).min())

    centroids_a = triangles_a.mean(axis=1)
    centroids_b = triangles_b.mean(axis=1)
    corner_a = np.linalg.norm(triangles_a - centroids_a[:, None, :], axis=2).max(axis=1)
    corner_b = np.linalg.norm(triangles_b - centroids_b[:, None, :], axis=2).max(axis=1)
    candidate_lists = cKDTree(centroids_b).query_ball_point(
        centroids_a,
        initial_best + corner_a + corner_b.max(),
        workers=4,
    )
    counts = np.asarray([len(items) for items in candidate_lists], dtype=np.int64)
    ids_a = np.repeat(np.arange(len(triangles_a), dtype=np.int64), counts)
    if len(ids_a) == 0:
        return {"distance_mm": initial_best, "candidate_pairs": 0, "initial_vertex_upper_mm": initial_best}
    ids_b = np.concatenate([np.asarray(items, dtype=np.int64) for items in candidate_lists if len(items)])

    min_a = triangles_a.min(axis=1)
    max_a = triangles_a.max(axis=1)
    min_b = triangles_b.min(axis=1)
    max_b = triangles_b.max(axis=1)
    separation = np.maximum.reduce(
        (
            min_a[ids_a] - max_b[ids_b],
            min_b[ids_b] - max_a[ids_a],
            np.zeros((len(ids_a), 3)),
        )
    )
    keep = np.linalg.norm(separation, axis=1) <= initial_best + 1e-12
    ids_a = ids_a[keep]
    ids_b = ids_b[keep]
    if len(ids_a) == 0:
        return {"distance_mm": initial_best, "candidate_pairs": 0, "initial_vertex_upper_mm": initial_best}

    distances = []
    for corner in range(3):
        points = triangles_a[ids_a, corner, :]
        closest = trimesh.triangles.closest_point(triangles_b[ids_b], points)
        distances.append(np.linalg.norm(points - closest, axis=1))
    for corner in range(3):
        points = triangles_b[ids_b, corner, :]
        closest = trimesh.triangles.closest_point(triangles_a[ids_a], points)
        distances.append(np.linalg.norm(points - closest, axis=1))
    edge_ids = ((0, 1), (0, 2), (1, 2))
    for a0, a1 in edge_ids:
        for b0, b1 in edge_ids:
            distances.append(
                _segment_segment_distances(
                    triangles_a[ids_a, a0, :],
                    triangles_a[ids_a, a1, :],
                    triangles_b[ids_b, b0, :],
                    triangles_b[ids_b, b1, :],
                )
            )
    all_distances = np.min(np.vstack(distances), axis=0)
    closest_index = int(np.argmin(all_distances))
    pair = (int(ids_a[closest_index]), int(ids_b[closest_index]))
    return {
        "distance_mm": float(all_distances[closest_index]),
        "candidate_pairs": int(len(ids_a)),
        "initial_vertex_upper_mm": initial_best,
        "triangle_pair": pair,
        "centroid_a_mm": [float(v) for v in triangles_a[pair[0]].mean(axis=0)],
        "centroid_b_mm": [float(v) for v in triangles_b[pair[1]].mean(axis=0)],
    }


def validate_exact_mesh_surface_distance():
    cases = [
        (
            np.array([[0.0, 0.0, 0.0]]),
            np.array([[1.0, 0.0, 0.0]]),
            np.array([[0.0, 1.0, 0.0]]),
            np.array([[1.0, 1.0, 0.0]]),
            1.0,
        ),
        (
            np.array([[0.0, 0.0, 0.0]]),
            np.array([[1.0, 0.0, 0.0]]),
            np.array([[0.5, 0.0, 1.0]]),
            np.array([[0.5, 1.0, 1.0]]),
            1.0,
        ),
        (
            np.array([[0.0, 0.0, 0.0]]),
            np.array([[1.0, 0.0, 0.0]]),
            np.array([[2.0, 0.0, 1.0]]),
            np.array([[2.0, 1.0, 1.0]]),
            math.sqrt(2.0),
        ),
    ]
    segment_error = 0.0
    for p1, q1, p2, q2, expected in cases:
        measured = _segment_segment_distances(p1, q1, p2, q2)[0]
        segment_error = max(segment_error, abs(float(measured) - expected))
    box_a = trimesh.creation.box(extents=(1.0, 1.0, 1.0))
    box_b = trimesh.creation.box(extents=(1.0, 1.0, 1.0))
    box_b.apply_translation((0.0, 0.0, 1.75))
    mesh_error = abs(exact_mesh_surface_distance(box_a, box_b)["distance_mm"] - 0.75)
    return {
        "pass": bool(segment_error < 1e-9 and mesh_error < 1e-7),
        "segment_max_abs_error_mm": float(segment_error),
        "box_max_abs_error_mm": float(mesh_error),
    }


def printed_shell_core_clearance_report(printed):
    core = printed["aida_head_core_m15x3"]
    rows = []
    for part in ("aida_head_cosmetic_front", "aida_head_cosmetic_rear"):
        measurement = exact_mesh_surface_distance(core, printed[part])
        rows.append(
            {
                "printed_a": "aida_head_core_m15x3",
                "printed_b": part,
                **measurement,
            }
        )
    validation = validate_exact_mesh_surface_distance()
    minimum = min(row["distance_mm"] for row in rows)
    return {
        "method": "exact triangulated-surface distance over all vertex-triangle and edge-edge primitive pairs selected by a conservative AABB broadphase",
        "algorithm_validation": validation,
        "rows": rows,
        "min_clearance_mm": float(minimum),
        "required_clearance_mm": 0.25,
        "pass": bool(validation["pass"] and minimum >= 0.25),
    }


def path_angle_report(points):
    points = [np.asarray(point, dtype=float) for point in points]
    rows = []
    for index in range(1, len(points) - 1):
        incoming = points[index] - points[index - 1]
        outgoing = points[index + 1] - points[index]
        angle = math.degrees(
            math.acos(
                np.dot(incoming, outgoing)
                / max(np.linalg.norm(incoming) * np.linalg.norm(outgoing), 1e-30)
            )
        )
        rows.append(
            {
                "point_index": index,
                "direction_change_deg": float(angle),
                "incoming_length_mm": float(np.linalg.norm(incoming)),
                "outgoing_length_mm": float(np.linalg.norm(outgoing)),
            }
        )
    return {
        "max_direction_change_deg": float(max((row["direction_change_deg"] for row in rows), default=0.0)),
        "corners": rows,
    }


def cable_clearance_report(printed, refs):
    """Measure residual clearance around conservative cable envelopes.

    Boolean intersection proves that the envelopes do not overlap, but not how
    much print-tolerance margin remains.  A vertex/KD-tree screen selects only
    plausibly close pairs; those pairs are then measured with exact closest
    points on the printed triangle surface at every dense envelope vertex.  This
    is high-resolution sampled surface evidence, not a proof for continuous
    cable motion.  Positive clearance is useful margin even though flexible
    cables are allowed to touch their guide channels during assembly.
    """
    jobs = []
    screen_rows = []
    for reference_name, reference_mesh in refs:
        if reference_name not in {"reference_vl53l5cx_i2c_harness", "reference_ufl_113mm_wire_antenna"}:
            continue
        reference_points = np.asarray(reference_mesh.vertices, dtype=float)
        for printed_name, printed_mesh in printed.items():
            distances, _indices = cKDTree(printed_mesh.vertices).query(reference_points, k=1)
            screen_distance = float(np.min(distances))
            screen_rows.append(
                {
                    "reference": reference_name,
                    "printed_part": printed_name,
                    "vertex_screen_distance_mm": screen_distance,
                    "exact_measurement_required": bool(screen_distance < 2.0),
                }
            )
            if screen_distance < 2.0:
                jobs.append((reference_name, printed_name, printed_mesh, reference_points))

    exact_rows = []
    if jobs:
        with ProcessPoolExecutor(max_workers=len(jobs)) as pool:
            futures = [pool.submit(_exact_clearance_worker, job) for job in jobs]
            for future in as_completed(futures):
                reference_name, printed_name, distance = future.result()
                exact_rows.append(
                    {
                        "reference": reference_name,
                        "printed_part": printed_name,
                        "min_surface_clearance_mm": float(distance),
                        "pass": bool(distance >= 0.10),
                    }
                )
    exact_rows.sort(key=lambda row: (row["reference"], row["printed_part"]))
    harness_angles = path_angle_report(g.tof_harness_points())
    coax_angles = path_angle_report(g.antenna_coax_points())
    return {
        "method": (
            "vertex KD-tree screen, then exact closest-point-on-printed-surface measurement at dense "
            "reference-envelope vertices for close pairs; minimum 0.10 mm residual envelope clearance"
        ),
        "screen_rows": screen_rows,
        "exact_rows": exact_rows,
        "exact_pairs_checked": int(len(exact_rows)),
        "min_exact_surface_clearance_mm": float(min((row["min_surface_clearance_mm"] for row in exact_rows), default=float("inf"))),
        "tof_harness_centerline_angles": harness_angles,
        "antenna_coax_centerline_angles": coax_angles,
        "centerline_note": (
            "Reference centerlines are conservative routing envelopes, not a claimed minimum bend-radius "
            "model.  The exact U.FL pigtail bend rating is not fixed by the current generic BOM entry and "
            "must be checked against the purchased cable before production assembly."
        ),
        "pass": bool(exact_rows) and all(row["pass"] for row in exact_rows),
    }


def tof_baffle_clearance_report(printed):
    """Measure the close printed-core/printed-shell packaging gap at the ToF baffle.

    Zero boolean overlap alone would still allow a nominal near-contact that is
    impossible to assemble with FDM tolerances.  A vertex-only screen missed an
    edge-edge contact margin during the exhaustive audit, so the baffle surface
    triangles are isolated in carrier coordinates and their exact piecewise-linear
    mesh distance to the shell is measured.  The purchased-carrier gap is the
    conservative envelope front-to-baffle-rear distance in the carrier frame.
    """
    core = printed["aida_head_core_m15x3"]
    shell = printed["aida_head_cosmetic_front"]
    long_axis, short_axis, optical = g.tof_sensor_frame()
    center = np.asarray(g.P.tof_center, dtype=float)
    centroids = core.triangles.mean(axis=1)
    local = np.column_stack(
        (
            (centroids - center) @ long_axis,
            (centroids - center) @ short_axis,
            (centroids - center) @ optical,
        )
    )
    front_n = float(g.P.tof_baffle_front_n_mm)
    rear_n = front_n - float(g.P.tof_baffle_thickness_mm)
    half_long = float(g.P.tof_baffle_long_mm) / 2.0
    half_short = float(g.P.tof_baffle_short_mm) / 2.0
    selected_faces = np.flatnonzero(
        (local[:, 2] >= rear_n - 1e-3)
        & (local[:, 2] <= front_n + 1e-3)
        & (np.abs(local[:, 0]) <= half_long + 1e-3)
        & (np.abs(local[:, 1]) <= half_short + 1e-3)
    )
    if len(selected_faces) < 100:
        raise RuntimeError(f"ToF baffle clearance selection has only {len(selected_faces)} faces")
    baffle_surface = core.submesh([selected_faces], append=True)
    exact = exact_mesh_surface_distance(baffle_surface, shell)
    exact_distance = exact["distance_mm"]
    carrier_front_n = float(g.P.tof_carrier_envelope_thickness_mm) / 2.0
    carrier_gap = rear_n - carrier_front_n
    return {
        "method": "exact triangulated-surface distance from the isolated ToF baffle plate to the cosmetic-front shell",
        "baffle_faces_in_plate": int(len(selected_faces)),
        "candidate_triangle_pairs": exact["candidate_pairs"],
        "closest_triangle_centroids_mm": {
            "baffle": exact.get("centroid_a_mm"),
            "shell": exact.get("centroid_b_mm"),
        },
        "min_shell_clearance_mm": float(exact_distance),
        "required_shell_clearance_mm": 0.25,
        "carrier_front_envelope_n_mm": float(carrier_front_n),
        "baffle_rear_n_mm": float(rear_n),
        "purchased_carrier_clearance_mm": float(carrier_gap),
        "required_purchased_carrier_clearance_mm": float(g.P.tof_pocket_clearance_mm),
        "pass": bool(exact_distance >= 0.25 and carrier_gap >= g.P.tof_pocket_clearance_mm),
    }


def antenna_assembly_report(interference):
    antenna = g.antenna_socket_geometry()
    coax_diameter = g.P.antenna_coax_diameter_mm
    envelope_radius = g.P.antenna_reference_envelope_radius_mm

    cover_thickness = g.P.rear_cover_thickness
    cover_center_y = g.P.tray_rear_y - cover_thickness / 2.0
    cover_y_min = cover_center_y - cover_thickness / 2.0
    cover_y_max = cover_center_y + cover_thickness / 2.0
    cover_top_z = g.P.tray_top_z - g.P.wall - 0.3
    notch_depth = g.P.rear_cover_antenna_notch_depth_mm
    notch_z_min = cover_top_z - notch_depth
    notch_z_max = cover_top_z
    notch_half_width = g.P.rear_cover_antenna_notch_width_mm / 2.0

    points = [np.array(point, dtype=float) for point in g.antenna_coax_points()]
    samples = []
    for start, end in zip(points, points[1:]):
        for fraction in np.linspace(0.0, 1.0, 101):
            point = start + (end - start) * fraction
            if cover_y_min - 1e-9 <= point[1] <= cover_y_max + 1e-9:
                samples.append(point)
    if len(samples) < 2:
        raise RuntimeError("antenna coax path does not cross the rear-cover notch thickness")

    notch_margins = {
        "x_side_mm": min(notch_half_width - abs(point[0]) - envelope_radius for point in samples),
        "z_bottom_mm": min(point[2] - notch_z_min - envelope_radius for point in samples),
        "z_top_mm": min(notch_z_max - point[2] - envelope_radius for point in samples),
    }
    min_notch_margin = float(min(notch_margins.values()))

    ufl_rows = [
        row
        for row in interference
        if row["kind"] == "printed-reference"
        and (
            row["part_a"] == "reference_ufl_113mm_wire_antenna"
            or row["part_b"] == "reference_ufl_113mm_wire_antenna"
        )
    ]
    insertion_interference_pass = bool(ufl_rows) and all(
        row["pass"] and row["intersection_volume_mm3"] == 0.0 for row in ufl_rows
    )

    mast_bore_clearance = g.P.antenna_mast_bore_diameter_mm - coax_diameter
    shell_channel_clearance = g.P.antenna_shell_coax_channel_diameter_mm - coax_diameter
    plug_diametral_clearance = 2.95 - 2.85
    plug_bond_area = math.pi * 2.85 * g.P.antenna_plug_depth_mm
    active_tip_length = antenna["mast_top_z"] - antenna["socket_top_z"]
    wire_tip_recess = antenna["mast_top_z"] - points[-1][2]

    checks = {
        "insertion_interference_pass": insertion_interference_pass,
        "mast_bore_insertion_clearance_pass": mast_bore_clearance >= 0.5,
        "shell_channel_insertion_clearance_pass": shell_channel_clearance >= 0.5,
        "rear_cover_notch_margin_pass": min_notch_margin >= 0.2,
        "plug_slip_fit_pass": 0.05 <= plug_diametral_clearance <= 0.2,
        "plug_bond_area_pass": plug_bond_area >= 30.0,
        "active_tip_length_pass": abs(active_tip_length - g.P.antenna_active_tip_length_mm) < 1e-6,
    }
    return {
        "coax_nominal_diameter_mm": float(coax_diameter),
        "reference_envelope_radius_mm": float(envelope_radius),
        "mast_bore_diametral_clearance_mm": float(mast_bore_clearance),
        "shell_channel_diametral_clearance_mm": float(shell_channel_clearance),
        "plug_diametral_clearance_mm": float(plug_diametral_clearance),
        "plug_depth_mm": float(g.P.antenna_plug_depth_mm),
        "plug_cylindrical_bond_area_mm2": float(plug_bond_area),
        "active_tip_length_mm": float(active_tip_length),
        "reference_wire_tip_recess_mm": float(wire_tip_recess),
        "rear_cover_notch": {
            "width_mm": float(g.P.rear_cover_antenna_notch_width_mm),
            "depth_from_top_edge_mm": float(notch_depth),
            "cover_y_range_mm": [float(cover_y_min), float(cover_y_max)],
            "z_range_mm": [float(notch_z_min), float(notch_z_max)],
            "sample_count": int(len(samples)),
            "centerline_z_range_mm": [
                float(min(point[2] for point in samples)),
                float(max(point[2] for point in samples)),
            ],
            "envelope_margins_mm": {key: float(value) for key, value in notch_margins.items()},
            "min_envelope_margin_mm": float(min_notch_margin),
        },
        "printed_reference_rows_checked": int(len(ufl_rows)),
        "requirements": {
            "minimum_coax_diametral_clearance_mm": 0.5,
            "minimum_notch_envelope_margin_mm": 0.2,
            "plug_slip_fit_diametral_clearance_range_mm": [0.05, 0.2],
            "minimum_plug_cylindrical_bond_area_mm2": 30.0,
        },
        "checks": checks,
        "pass": all(checks.values()),
        "note": "Geometry/insertion verification only. Epoxy is required for the mast plug and rear-cover strain relief; adhesive strength is not part of this pass criterion.",
    }


def magnetic_report():
    mast = mast_dimensions(g.DRIVE, 15.0, 3.0)
    face_z = g.magnet_face_z(15.0, mast["spacing"])
    centre_gap = face_z - g.sphere_surface_z(mast["spacing"] / 2.0, 0.0)
    gap = mast["magnet_total_magnetic_gap"] + centre_gap
    return {
        "estimated_total_magnet_gap_mm": float(gap),
        "pass": abs(gap - 18.03) < 0.03,
    }


def forbidden_feature_report(printed):
    """Mesh-based roof-window and LCD-hole checks.

    The roof scan casts a dense vertical grid through the tray roof.  The
    microphone chimney is an intentional through-roof acoustic duct, so the
    scan excludes the collar footprint but then verifies the duct sidewall
    directly with radial rays.  The LCD scan looks for unexplained openings in
    the front cosmetic shell after masking only the designed camera/ToF/edge
    features.
    """
    cavity_top = g.P.tray_top_z - g.P.wall
    side_slot_top = 28.5 + 3.6 / 2.0
    core = printed["aida_head_core_m15x3"]

    step = 0.25
    xs = np.arange(-20.4, 20.41, step)
    ys = np.arange(-18.4, 11.61, step)
    xx, yy = np.meshgrid(xs, ys, indexing="ij")
    origins = np.column_stack([xx.ravel(), yy.ravel(), np.full(xx.size, 35.0)])
    directions = np.tile(np.array([[0.0, 0.0, -1.0]]), (len(origins), 1))
    distances = batch_mesh_hit_distances(core, origins, directions)
    first_z = 35.0 - distances
    roof_open = first_z < 31.9
    mic_xy = np.array(
        [
            g.P.xiao_center[0] + g.P.microphone_offset_xy[0],
            g.P.xiao_center[1] + g.P.microphone_offset_xy[1],
        ]
    )
    xy = np.column_stack([xx.ravel(), yy.ravel()])
    mic_radius = np.linalg.norm(xy - mic_xy, axis=1)
    mic_exclusion_radius = g.P.microphone_collar_base_radius + 0.2
    unexpected_roof = roof_open & (mic_radius > mic_exclusion_radius)
    unexpected_roof_count = int(np.sum(unexpected_roof))

    # Verify the intentional microphone duct wall itself.  At each height the
    # first radial hit is the bore wall and the second is the outer duct wall;
    # nearby roof/collar material may only increase the measured thickness.
    sidewall_rows = []
    angles = np.linspace(0.0, 2.0 * math.pi, 64, endpoint=False)
    for z in (21.0, 25.0, 28.0, 31.0, 32.5, 34.0):
        inner_radii = []
        thicknesses = []
        for angle in angles:
            direction = np.array([math.cos(angle), math.sin(angle), 0.0])
            origin = np.array([mic_xy[0], mic_xy[1], z])
            locations, _, _ = core.ray.intersects_location(origin[None, :], direction[None, :], multiple_hits=True)
            if len(locations) < 2:
                continue
            ts = np.sort((locations - origin) @ direction)
            ts = ts[ts > 1e-8]
            if len(ts) >= 2:
                inner_radii.append(float(ts[0]))
                thicknesses.append(float(ts[1] - ts[0]))
        sidewall_rows.append(
            {
                "z_mm": z,
                "ray_count": int(len(inner_radii)),
                "inner_radius_min_mm": None if not inner_radii else round(min(inner_radii), 5),
                "inner_radius_max_mm": None if not inner_radii else round(max(inner_radii), 5),
                "wall_thickness_min_mm": None if not thicknesses else round(min(thicknesses), 5),
                "pass": len(inner_radii) == len(angles)
                and min(inner_radii) >= 1.65
                and max(inner_radii) <= 1.95
                and min(thicknesses) >= 1.2,
            }
        )
    mic_sidewall_pass = all(row["pass"] for row in sidewall_rows)

    # Directional front scan for unintended shell apertures.  The masks are
    # intentionally conservative: the camera boss, rounded ToF eye, and lower
    # neck/flare transition are designed features, while any remaining open
    # pixel cluster is treated as an unintended aperture/LCD-hole candidate.
    shell = printed["aida_head_cosmetic_front"]
    scan_step = 0.35
    scan_xs = np.arange(-42.0, 42.01, scan_step)
    scan_zs = np.arange(0.0, 51.51, scan_step)
    sx, sz = np.meshgrid(scan_xs, scan_zs, indexing="ij")
    radius = g.P.cosmetic_outer_radius
    center_z = g.P.cosmetic_sphere_center_z
    inside = sx * sx + (sz - center_z) ** 2 < (radius - 1.0) ** 2
    xv = sx[inside]
    zv = sz[inside]
    origins = np.column_stack([xv, np.full(len(xv), -60.0), zv])
    directions = np.tile(np.array([[0.0, 1.0, 0.0]]), (len(origins), 1))
    shell_distances = batch_mesh_hit_distances(shell, origins, directions)
    expected_y = -np.sqrt(np.maximum(0.0, radius * radius - xv * xv - (zv - center_z) ** 2))
    hit_y = -60.0 + shell_distances
    behind_surface = hit_y - expected_y
    open_pixels = (~np.isfinite(shell_distances)) | (behind_surface > 0.6)

    camera_mask = np.hypot(xv - g.P.camera_center_x, zv - g.P.camera_center_z) <= 10.5
    eye, _eye_normal, eye_width_axis, eye_height_axis = g.tof_eye_tangent_frame()
    dx = xv - eye["center"][0]
    dz = zv - eye["center"][2]
    eye_u = dx * eye_width_axis[0] + dz * eye_width_axis[2]
    eye_v = dx * eye_height_axis[0] + dz * eye_height_axis[2]
    tof_mask = (np.abs(eye_u) <= g.P.tof_eye_width_mm / 2.0 + 0.8) & (
        np.abs(eye_v) <= g.P.tof_eye_height_mm / 2.0 + 0.8
    )
    edge_mask = zv <= 4.5
    unexplained = open_pixels & ~camera_mask & ~tof_mask & ~edge_mask
    unexplained_count = int(np.sum(unexplained))
    unexplained_area = float(unexplained_count * scan_step * scan_step)

    roof_pass = unexpected_roof_count == 0 and mic_sidewall_pass and side_slot_top < cavity_top
    lcd_pass = unexplained_count == 0
    return {
        "core_roof_window": unexpected_roof_count > 0,
        "core_roof_window_evidence": {
            "method": "0.25 mm vertical ray grid over tray roof; first hit below z=31.9 mm is open",
            "grid_ray_count": int(len(origins)),
            "unexpected_open_grid_points": unexpected_roof_count,
            "unexpected_open_area_approx_mm2": float(unexpected_roof_count * step * step),
            "microphone_exclusion_radius_mm": float(mic_exclusion_radius),
            "microphone_duct_sidewall": sidewall_rows,
            "harness_entry": "+X side slot",
            "side_slot_top_mm": side_slot_top,
            "tray_roof_inner_z_mm": cavity_top,
            "margin_below_roof_mm": cavity_top - side_slot_top,
        },
        "lcd_hole": unexplained_count > 0,
        "lcd_hole_evidence": {
            "method": "0.35 mm parallel-front ray scan of cosmetic front shell; openings behind the nominal sphere are clustered after masking designed features",
            "scan_ray_count": int(len(xv)),
            "unexplained_open_grid_points": unexplained_count,
            "unexplained_open_area_approx_mm2": unexplained_area,
            "camera_designed_open_points": int(np.sum(open_pixels & camera_mask)),
            "tof_designed_open_points": int(np.sum(open_pixels & tof_mask)),
            "edge_transition_open_points": int(np.sum(open_pixels & edge_mask)),
        },
        "pass": bool(roof_pass and lcd_pass),
    }


def main():
    printed = load_printed()
    refs = g.make_reference_meshes(
        {
            "camera_face_y": g.P.camera_pod_front_y + 0.5,
            "pad_positions": [(-18.0, -17.0), (18.0, -17.0), (0.0, 13.0)],
        }
    )
    interference = interference_report(printed, refs)
    mass = mass_report(printed, refs)
    tof = tof_report(printed)
    fov_thresholds = {"left": 62.5, "right": 63.0, "up": 63.0, "down": 60.5, "diag": 62.5}
    fov = camera_fov_report(printed, camera_lens_front_y(), fov_thresholds)
    fov_legacy = camera_fov_report(printed, g.P.camera_pod_front_y, fov_thresholds)
    aperture = camera_aperture_report(printed, refs)
    mast = mast_report(printed)
    antenna_assembly = antenna_assembly_report(interference)
    cable_clearance = cable_clearance_report(printed, refs)
    tof_baffle_clearance = tof_baffle_clearance_report(printed)
    shell_core_clearance = printed_shell_core_clearance_report(printed)
    magnetic = magnetic_report()
    forbidden = forbidden_feature_report(printed)

    reference_reference_rows = [row for row in interference if row["kind"] == "reference-reference"]
    unknown_interference = [row for row in interference if row["intersection_volume_mm3"] is None]
    nonzero_interference = [
        row for row in interference
        if row["intersection_volume_mm3"] is not None and row["intersection_volume_mm3"] > 1e-9
    ]
    non_intentional_failures = [
        row for row in nonzero_interference
        if not row["intentional_contact"]
    ]
    head_validation = json.loads(HEAD_VALIDATION.read_text())
    screw_head_insertion = head_validation["m2_screw_head_insertion"]
    screw_clearance = head_validation["m2_screw_clearance"]
    screw_stack = head_validation["m2x6_shell_screw_radial_stack"]
    fastener_pass = bool(
        screw_head_insertion["pass"]
        and screw_stack["pass"]
        and screw_clearance["pass"]
        and screw_clearance["intersection_volume_mm3"] <= 1e-9
    )
    result = {
        "interference": interference,
        "mass_com": mass,
        "camera_fov": fov,
        "camera_fov_legacy_pod_origin": fov_legacy,
        "camera_aperture": aperture,
        "tof": tof,
        "mast": mast,
        "antenna_assembly": antenna_assembly,
        "cable_clearance": cable_clearance,
        "tof_baffle_clearance": tof_baffle_clearance,
        "shell_core_clearance": shell_core_clearance,
        "magnet": magnetic,
        "fasteners": {
            "m2_screw_clearance": screw_clearance,
            "m2_screw_head_insertion": screw_head_insertion,
            "m2x6_shell_screw_radial_stack": screw_stack,
        },
        "forbidden_features": forbidden,
        "summary": {
            "nonzero_interference_pairs": len(nonzero_interference),
            "nonzero_non_intentional_interference_pairs": len(non_intentional_failures),
            "reference_reference_pairs_checked": len(reference_reference_rows),
            "unknown_interference_pairs": len(unknown_interference),
            "interference_pass": len(nonzero_interference) == 0 and len(unknown_interference) == 0,
            "conservative_mass_pass": 49.4 <= mass["conservative"]["mass_g"] <= 68.5,
            "conservative_com_pass": mass["conservative"]["com_z_mm"] <= 14.2,
            "camera_fov_pass": fov["pass"],
            "camera_aperture_pass": aperture["pass"],
            "tof_pass": (
                tof["pass_blocked"]
                and tof["pass_lowest_row"]
                and tof["pass_eye_separation"]
                and tof["pass_forward_centering"]
            ),
            "mast_pass": mast["pass_exposed_tip"] and mast["pass_centerlines"],
            "antenna_assembly_pass": antenna_assembly["pass"],
            "cable_clearance_pass": cable_clearance["pass"],
            "tof_baffle_clearance_pass": tof_baffle_clearance["pass"],
            "shell_core_clearance_pass": shell_core_clearance["pass"],
            "magnet_pass": magnetic["pass"],
            "fastener_pass": fastener_pass,
            "forbidden_features_pass": forbidden["pass"] and not forbidden["lcd_hole"],
        },
    }
    pass_keys = [key for key in result["summary"] if key.endswith("_pass")]
    result["summary"]["all_pass"] = all(bool(result["summary"][key]) for key in pass_keys)
    JSON_OUT.write_text(json.dumps(result, indent=2), encoding="utf-8")

    print(f"wrote {JSON_OUT}")
    print(f"reference-reference pairs checked: {len(reference_reference_rows)}")
    print(f"nonzero interference pairs: {len(nonzero_interference)}")
    print(f"nonzero non-intentional interference pairs: {len(non_intentional_failures)}")
    for row in nonzero_interference[:12]:
        print("  ", row["kind"], row["part_a"], "vs", row["part_b"], row["intersection_volume_mm3"])
    for key in ("printed_only", "nominal", "conservative"):
        print(f"{key}: {mass[key]['mass_g']:.3f} g, CoM z {mass[key]['com_z_mm']:.3f} mm")
    lowest_min = tof["lowest_row_min_beyond_sphere_edge_mm"]
    lowest_text = "n/a" if lowest_min is None else f"{lowest_min:.1f} mm"
    print(
        "ToF:",
        np.round(tof["center_mm"], 3).tolist(),
        f"tilt {tof['tilt_down_deg']:.1f} deg, yaw-left {tof['yaw_left_deg']:.1f} deg,",
        f"blocked {tof['blocked_count']}, rect-eye {tof['eye_width_mm']:.1f}x{tof['eye_height_mm']:.1f} mm,",
        f"detection blocked {tof['optical_detection']['blocked_count']}/{tof['optical_detection']['sample_count']},",
        f"exclusion-margin blocked {tof['optical_exclusion']['blocked_count']}/{tof['optical_exclusion']['sample_count']},",
        f"lowest-row beyond edge {lowest_text}",
    )
    print("camera FOV half angles (lens-front):", {k: v["clear_half_angle_deg"] for k, v in fov.items() if isinstance(v, dict) and "clear_half_angle_deg" in v})
    print("camera FOV half angles (legacy pod-front):", {k: v["clear_half_angle_deg"] for k, v in fov_legacy.items() if isinstance(v, dict) and "clear_half_angle_deg" in v})
    print(
        "camera aperture:",
        f"radius {aperture['mesh_opening_radius_min_mm']}..{aperture['mesh_opening_radius_max_mm']} mm,",
        f"clearance {aperture['mesh_radial_clearance_min_mm']}..{aperture['mesh_radial_clearance_max_mm']} mm,",
        f"center offset {aperture['mesh_center_offset_from_camera_mm']} mm,",
        f"front visibility {aperture['front_parallel_ray_visibility']['pass_count']}/{aperture['front_parallel_ray_visibility']['sample_count']}, recess {aperture['lens_axial_recess_mm']:.2f} mm",
    )
    print(f"mast exposed tip {mast['exposed_tip_length_mm']:.2f} mm, bore {mast['bore_diameter_mm']:.2f} mm, max center offset {mast['max_circle_center_offset_mm']:.4f} mm")
    print(
        "antenna assembly:",
        f"mast-bore clearance {antenna_assembly['mast_bore_diametral_clearance_mm']:.2f} mm,",
        f"notch min margin {antenna_assembly['rear_cover_notch']['min_envelope_margin_mm']:.3f} mm,",
        f"plug bond area {antenna_assembly['plug_cylindrical_bond_area_mm2']:.2f} mm2,",
        f"pass {antenna_assembly['pass']}",
    )
    print(
        "ToF baffle clearance:",
        f"shell {tof_baffle_clearance['min_shell_clearance_mm']:.3f} mm,",
        f"carrier {tof_baffle_clearance['purchased_carrier_clearance_mm']:.3f} mm",
    )
    print(
        "core/shell exact clearance:",
        f"min {shell_core_clearance['min_clearance_mm']:.3f} mm,",
        "rows",
        {row["printed_b"]: round(row["distance_mm"], 3) for row in shell_core_clearance["rows"]},
    )
    print(f"magnet gap {magnetic['estimated_total_magnet_gap_mm']:.3f} mm")
    print("summary:", json.dumps(result["summary"], sort_keys=True))
    return 0 if result["summary"]["all_pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
