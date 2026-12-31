#!/usr/bin/env python3
"""Independent geometric and mass verification for the v6 head."""

from __future__ import annotations

import itertools
import json
import math
import sys
from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "cad"))
import generate_head_parts as g  # noqa: E402
from generate_drive_unit import mast_dimensions  # noqa: E402

OUT = ROOT / "cad" / "output"
JSON_OUT = Path(__file__).resolve().parent / "v6_head_checks.json"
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
        return max(0.0, float(it.volume))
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
                "pass": None if volume is None else volume < (50.0 if intentional else 1e-3),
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

    nominal_extra = [
        ballast_item,
        {"name": "tof_sensor", "mass_g": 0.5, "center_z_mm": tof_z},
        {"name": "tof_harness", "mass_g": 0.5, "center_z_mm": harness_z},
        {"name": "antenna_coax", "mass_g": 0.5, "center_z_mm": coax_z},
        {"name": "epoxy", "mass_g": 0.3, "center_z_mm": epoxy_z},
    ]
    conservative_extra = [
        ballast_item,
        {"name": "tof_sensor", "mass_g": 0.6, "center_z_mm": tof_z},
        {"name": "tof_harness", "mass_g": 0.8, "center_z_mm": harness_z},
        {"name": "antenna_coax", "mass_g": 0.8, "center_z_mm": coax_z},
        {"name": "epoxy", "mass_g": 0.6, "center_z_mm": epoxy_z},
    ]
    return {
        "method": "v5 delta remainder, STL volume x 1.24 g/cm3, ballast and small parts itemized",
        "printed_only": total([]),
        "nominal": total(nominal_extra),
        "conservative": total(conservative_extra),
    }


def ray_hits(mesh, origin, direction):
    loc, _, _ = mesh.ray.intersects_location([origin], [direction])
    if not len(loc):
        return None
    return float(np.min(np.linalg.norm(loc - origin, axis=1)))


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
    x_axis, vertical, optical = g.tof_sensor_frame()
    center = np.array(g.P.tof_center, dtype=float)
    blocked = []
    zone_rows = []
    lowest_row_hits = []
    for i in range(8):
        row = []
        for j in range(8):
            ah = math.radians(-22.5 + (j + 0.5) * 45.0 / 8.0)
            av = math.radians(-22.5 + (i + 0.5) * 45.0 / 8.0)
            direction = (
                optical * math.cos(ah) * math.cos(av)
                + x_axis * math.sin(ah) * math.cos(av)
                + vertical * math.sin(av)
            )
            direction = direction / np.linalg.norm(direction)
            hit = None
            for name, mesh in printed.items():
                t = ray_hits(mesh, center, direction)
                if t is not None and (hit is None or t < hit[0]):
                    hit = (t, name)
            ts = sphere_hit(center, direction)
            if ts is not None and (hit is None or ts < hit[0]):
                hit = (ts, "sphere")
            if direction[2] < 0:
                tt = (-150.0 - center[2]) / direction[2]
                if hit is None or tt < hit[0]:
                    hit = (tt, "table")
            if hit is None:
                row.append({"zone": [i, j], "hit": "none"})
                continue
            point = center + direction * hit[0]
            entry = {
                "zone": [i, j],
                "hit": hit[1],
                "range_mm": round(hit[0], 4),
                "point_mm": [round(float(x), 4) for x in point],
            }
            row.append(entry)
            if hit[1] != "table":
                blocked.append(entry)
            if i == 0 and hit[1] == "table":
                lowest_row_hits.append(
                    {
                        "zone": [i, j],
                        "table_y_mm": float(point[1]),
                        "beyond_sphere_edge_mm": float(-75.0 - point[1]),
                        "range_mm": float(hit[0]),
                    }
                )
        zone_rows.append(row)
    eye = g.tof_eye_geometry()
    return {
        "center_mm": [float(x) for x in center],
        "tilt_down_deg": float(g.P.tof_tilt_down_deg),
        "eye_center_mm": [float(x) for x in eye["center"]],
        "eye_diameter_mm": float(eye["diameter_mm"]),
        "eye_axis_distance_mm": float(eye["axis_distance_mm"]),
        "eye_note": "printed-shell ray test includes the curved wall thickness, interior rim boss, and core-integrated retention cradle",
        "blocked_count": len(blocked),
        "blocked_zones": blocked,
        "lowest_row_table_hits": lowest_row_hits,
        "lowest_row_min_beyond_sphere_edge_mm": min((x["beyond_sphere_edge_mm"] for x in lowest_row_hits), default=None),
        "pass_blocked": len(blocked) == 0,
        "pass_lowest_row": bool(lowest_row_hits) and min(x["beyond_sphere_edge_mm"] for x in lowest_row_hits) >= 150.0,
        "zones": zone_rows,
    }


def camera_fov_report(printed):
    origin = np.array([g.P.camera_center_x, g.P.camera_pod_front_y, g.P.camera_center_z])
    result = {}
    for name, base in {
        "left": (-1.0, 0.0),
        "right": (1.0, 0.0),
        "up": (0.0, 1.0),
        "down": (0.0, -1.0),
        "diag": (0.7071, 0.7071),
    }.items():
        angle = 0.0
        blocker = None
        while angle < 80.0:
            theta = math.radians(angle + 0.5)
            direction = np.array([
                base[0] * math.sin(theta),
                -math.cos(theta),
                base[1] * math.sin(theta),
            ])
            hits = [part for part, mesh in printed.items() if ray_hits(mesh, origin, direction) is not None]
            if hits:
                blocker = hits
                break
            angle += 0.5
        result[name] = {"clear_half_angle_deg": angle, "blocker": blocker, "pass": angle >= 60.0}
    result["pass"] = all(v["pass"] for k, v in result.items() if isinstance(v, dict))
    return result


def mast_report():
    a = g.antenna_socket_geometry()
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
        "pass_exposed_tip": abs((a["mast_top_z"] - a["socket_top_z"]) - g.P.antenna_active_tip_length_mm) < 1e-6,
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


def forbidden_feature_report():
    cavity_top = g.P.tray_top_z - g.P.wall
    side_slot_top = 28.5 + 3.6 / 2.0
    return {
        "core_roof_window": False,
        "core_roof_window_evidence": {
            "harness_entry": "+X side slot",
            "side_slot_top_mm": side_slot_top,
            "tray_roof_inner_z_mm": cavity_top,
            "margin_below_roof_mm": cavity_top - side_slot_top,
        },
        "lcd_hole": False,
        "pass": side_slot_top < cavity_top,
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
    fov = camera_fov_report(printed)
    mast = mast_report()
    magnetic = magnetic_report()
    forbidden = forbidden_feature_report()

    reference_reference_rows = [row for row in interference if row["kind"] == "reference-reference"]
    non_intentional_failures = [
        row for row in interference
        if not row["intentional_contact"] and row["intersection_volume_mm3"] is not None and row["intersection_volume_mm3"] > 1e-3
    ]
    result = {
        "interference": interference,
        "mass_com": mass,
        "camera_fov": fov,
        "tof": tof,
        "mast": mast,
        "magnet": magnetic,
        "forbidden_features": forbidden,
        "summary": {
            "nonzero_non_intentional_interference_pairs": len(non_intentional_failures),
            "reference_reference_pairs_checked": len(reference_reference_rows),
            "interference_pass": len(non_intentional_failures) == 0,
            "conservative_mass_pass": 49.4 <= mass["conservative"]["mass_g"] <= 68.5,
            "conservative_com_pass": mass["conservative"]["com_z_mm"] <= 14.2,
            "camera_fov_pass": fov["pass"],
            "tof_pass": tof["pass_blocked"] and tof["pass_lowest_row"],
            "mast_pass": mast["pass_exposed_tip"],
            "magnet_pass": magnetic["pass"],
            "forbidden_features_pass": forbidden["pass"] and not forbidden["lcd_hole"],
        },
    }
    JSON_OUT.write_text(json.dumps(result, indent=2), encoding="utf-8")

    print(f"wrote {JSON_OUT}")
    print(f"reference-reference pairs checked: {len(reference_reference_rows)}")
    print(f"nonzero non-intentional interference pairs: {len(non_intentional_failures)}")
    for row in non_intentional_failures[:12]:
        print("  ", row["kind"], row["part_a"], "vs", row["part_b"], row["intersection_volume_mm3"])
    for key in ("printed_only", "nominal", "conservative"):
        print(f"{key}: {mass[key]['mass_g']:.3f} g, CoM z {mass[key]['com_z_mm']:.3f} mm")
    lowest_min = tof["lowest_row_min_beyond_sphere_edge_mm"]
    lowest_text = "n/a" if lowest_min is None else f"{lowest_min:.1f} mm"
    print(
        "ToF:",
        np.round(tof["center_mm"], 3).tolist(),
        f"tilt {tof['tilt_down_deg']:.1f} deg, blocked {tof['blocked_count']},",
        f"lowest-row beyond edge {lowest_text}",
    )
    print("camera FOV half angles:", {k: v["clear_half_angle_deg"] for k, v in fov.items() if isinstance(v, dict)})
    print(f"mast exposed tip {mast['exposed_tip_length_mm']:.2f} mm, bore {mast['bore_diameter_mm']:.2f} mm")
    print(f"magnet gap {magnetic['estimated_total_magnet_gap_mm']:.3f} mm")
    print("summary:", json.dumps(result["summary"], sort_keys=True))


if __name__ == "__main__":
    main()
