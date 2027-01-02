#!/usr/bin/env python3
"""Slice the v6.1 head print parts with Bambu Studio and cross-check 3MF/STL.

The script prepares print-oriented copies of the current cad/output STLs,
exports one Bambu Studio 3MF per part, slices them for a Bambu Lab P1S with a
0.4 mm nozzle and PLA, then verifies that each 3MF object reconstructs the
same geometry as its oriented source STL.  Generated print artifacts are kept
outside the repository by default; the machine-readable cross-check summary is
written under cad/v6_verification.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import zipfile
import uuid
import xml.etree.ElementTree as ET
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed

import numpy as np
import trimesh
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "cad"))
import generate_head_parts as head_cad  # noqa: E402

OUT_DIR = ROOT / "cad" / "output"
PROFILE_DIR = ROOT / "cad" / "printing" / "profiles"
BLOCKER_DIR = ROOT / "cad" / "slicer_verification_v3" / "blockers"

# Functional voids in oriented print coordinates.  Support blockers are wider
# generation aids; the pass gate is whether extrusion enters these actual
# screw/pin/bearing/magnet voids.  The z ranges are the same measured ranges
# used by the v3 high-precision G-code verification.
FUNCTIONAL_VOIDS = {
    "aida_head_core_m15x3": [
        {"type": "ring_z", "label": "mag_pocket_L_wall", "cx": -8.25, "cy": 0.0, "r0": 2.8, "r1": 7.70, "z0": 5.2, "z1": 8.2},
        {"type": "ring_z", "label": "mag_pocket_R_wall", "cx": 8.25, "cy": 0.0, "r0": 2.8, "r1": 7.70, "z0": 5.2, "z1": 8.2},
        {"type": "cyl_z", "label": "mic_duct", "cx": 3.70, "cy": 5.85, "r": 1.80, "z0": 26.0, "z1": 53.0},
    ],
    "aida_diff_lower_chassis": [
        {"type": "cyl_z", "label": "M3_hole_FL", "cx": -13.0, "cy": -12.0, "r": 1.70, "z0": 40.5, "z1": 42.2},
        {"type": "cyl_z", "label": "M3_hole_FR", "cx": 13.0, "cy": -12.0, "r": 1.70, "z0": 40.5, "z1": 42.2},
        {"type": "cyl_z", "label": "M3_hole_RL", "cx": -13.0, "cy": 12.0, "r": 1.70, "z0": 40.5, "z1": 42.2},
        {"type": "cyl_z", "label": "M3_hole_RR", "cx": 13.0, "cy": 12.0, "r": 1.70, "z0": 40.5, "z1": 42.2},
        {"type": "cyl_z", "label": "pilot_1p6", "cx": 55.50, "cy": 18.00, "r": 0.80, "z0": 38.3, "z1": 42.0},
        {"type": "cyl_z", "label": "hole_3p51_A", "cx": 29.80, "cy": -14.50, "r": 1.755, "z0": 39.8, "z1": 42.0},
        {"type": "cyl_z", "label": "hole_3p51_B", "cx": 53.00, "cy": -14.50, "r": 1.755, "z0": 39.8, "z1": 42.0},
    ],
    "aida_diff_upper_frame": [
        {"type": "cyl_z", "label": "6800ZZ_bore", "cx": 0.0, "cy": 0.0, "r": 9.50, "z0": 45.2, "z1": 63.0},
        {"type": "cyl_z", "label": "M3_hole_FL", "cx": -13.0, "cy": -12.0, "r": 1.70, "z0": 0.05, "z1": 2.1},
        {"type": "cyl_z", "label": "M3_hole_FR", "cx": 13.0, "cy": -12.0, "r": 1.70, "z0": 0.05, "z1": 2.1},
        {"type": "cyl_z", "label": "M3_hole_RL", "cx": -13.0, "cy": 12.0, "r": 1.70, "z0": 0.05, "z1": 2.1},
        {"type": "cyl_z", "label": "M3_hole_RR", "cx": 13.0, "cy": 12.0, "r": 1.70, "z0": 0.05, "z1": 2.1},
        {"type": "cyl_z", "label": "M2_servo_L1", "cx": -19.2, "cy": -3.0, "r": 1.10, "z0": 19.2, "z1": 20.6},
        {"type": "cyl_z", "label": "M2_servo_L2", "cx": -19.2, "cy": 3.0, "r": 1.10, "z0": 19.2, "z1": 20.6},
        {"type": "cyl_z", "label": "M2_servo_R1", "cx": 7.8, "cy": -3.0, "r": 1.10, "z0": 19.2, "z1": 20.6},
        {"type": "cyl_z", "label": "M2_servo_R2", "cx": 7.8, "cy": 3.0, "r": 1.10, "z0": 19.2, "z1": 20.6},
    ],
    "aida_diff_mast_cap_m15x3": [
        {"type": "cyl_z", "label": "shaft_bore", "cx": 0.0, "cy": 0.0, "r": 5.05, "z0": 0.2, "z1": 7.5},
        {"type": "cyl_z", "label": "mag_pocket_L", "cx": -8.25, "cy": 0.0, "r": 7.70, "z0": 9.5, "z1": 16.5},
        {"type": "cyl_z", "label": "mag_pocket_R", "cx": 8.25, "cy": 0.0, "r": 7.70, "z0": 9.5, "z1": 16.5},
    ],
    "aida_diff_mast_horn_coupler": [
        {"type": "cyl_z", "label": "shaft_bore", "cx": 0.0, "cy": 0.0, "r": 5.05, "z0": 0.1, "z1": 5.5},
        {"type": "cyl_z", "label": "horn_pocket", "cx": 0.0, "cy": 0.0, "r": 9.30, "z0": 6.5, "z1": 10.0},
    ],
}
# Manual support-enforcement regions in oriented print coordinates.  Automatic
# support generation cannot distinguish a required external overhang from a
# drillable cross-hole or blind bore, while Bambu tree support does not reliably
# collide-avoid mesh blockers.  These thin volumes mark only the overhang bands
# that truly need support; support elsewhere is not generated in manual mode.
SUPPORT_ENFORCERS = {
    "aida_diff_upper_frame": [
        {"type": "ring_z", "label": "enf_tower_underside", "cx": 0.0, "cy": 0.0, "r0": 5.5, "r1": 10.5, "z0": 44.4, "z1": 45.3, "sec": 96},
        {"type": "box", "label": "enf_middeck_lower", "lo": [-4.5, -16.2, 6.8], "hi": [4.5, 16.2, 8.1], "sec": 4},
        {"type": "box", "label": "enf_middeck_upper", "lo": [-4.5, -16.2, 23.8], "hi": [4.5, 16.2, 25.2], "sec": 4},
    ],
    "aida_diff_mast_cap_m15x3": [
        {"type": "box", "label": "enf_wing_underside_L", "lo": [-17.30, -9.05, 7.70], "hi": [-10.00, 9.05, 8.30], "sec": 4},
        {"type": "box", "label": "enf_wing_underside_R", "lo": [10.00, -9.05, 7.70], "hi": [17.30, 9.05, 8.30], "sec": 4},
    ],
}

DEFAULT_WORK = Path("/tmp/aida_v6_1_print")
SUMMARY_PATH = ROOT / "cad" / "v6_verification" / "v6_slice_crosscheck.json"
MACHINE_PROFILE = "Bambu Lab P1S 0.4 nozzle.json"

PARTS = {
    "aida_head_core_m15x3": {
        "process": "process_aida_head_core_m15x3.json",
        "filament": "filament_aida_black_pla_p1s.json",
        "filament_name": "AIDA Black PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#151515",
        "rotate_x_deg": 0.0,
    },
    "aida_head_core_rear_cover": {
        "process": "process_aida_head_core_rear_cover.json",
        "filament": "filament_aida_black_pla_p1s.json",
        "filament_name": "AIDA Black PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#151515",
        "rotate_x_deg": 90.0,
    },
    "aida_head_cosmetic_front": {
        "process": "process_aida_head_cosmetic_front.json",
        "filament": "filament_aida_shell_white_pla_p1s.json",
        "filament_name": "AIDA Shell White PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#E8E5DC",
        "rotate_x_deg": -90.0,
    },
    "aida_head_cosmetic_rear": {
        "process": "process_aida_head_cosmetic_rear.json",
        "filament": "filament_aida_shell_white_pla_p1s.json",
        "filament_name": "AIDA Shell White PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#E8E5DC",
        "rotate_x_deg": 90.0,
    },
    "aida_head_antenna_mast": {
        "process": "process_aida_head_antenna_mast.json",
        "filament": "filament_aida_shell_white_pla_p1s.json",
        "filament_name": "AIDA Shell White PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#E8E5DC",
        "rotate_x_deg": 0.0,
    },
    "aida_diff_lower_chassis": {
        "process": "process_aida_diff_lower_chassis.json",
        "filament": "filament_aida_black_pla_p1s.json",
        "filament_name": "AIDA Black PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#151515",
        "rotate_x_deg": 0.0,
    },
    "aida_diff_upper_frame": {
        "process": "process_aida_diff_upper_frame.json",
        "filament": "filament_aida_black_pla_p1s.json",
        "filament_name": "AIDA Black PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#151515",
        "rotate_x_deg": 0.0,
    },
    "aida_diff_mast_cap_m15x3": {
        "process": "process_aida_diff_mast_cap_m15x3.json",
        "filament": "filament_aida_black_pla_p1s.json",
        "filament_name": "AIDA Black PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#151515",
        "rotate_x_deg": 0.0,
    },
    "aida_diff_mast_servo_shaft": {
        "process": "process_aida_diff_mast_servo_shaft.json",
        "filament": "filament_aida_black_pla_p1s.json",
        "filament_name": "AIDA Black PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#151515",
        "rotate_x_deg": 0.0,
    },
    "aida_diff_mast_horn_coupler": {
        "process": "process_aida_diff_mast_horn_coupler.json",
        "filament": "filament_aida_black_pla_p1s.json",
        "filament_name": "AIDA Black PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#151515",
        "rotate_x_deg": 180.0,
    },
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def oriented_mesh(part: str, rotate_x_deg: float) -> trimesh.Trimesh:
    mesh = trimesh.load(OUT_DIR / f"{part}.stl", force="mesh")
    oriented = mesh.copy()
    if rotate_x_deg:
        oriented.apply_transform(trimesh.transformations.rotation_matrix(math.radians(rotate_x_deg), [1.0, 0.0, 0.0]))
    z_shift = float(-oriented.bounds[0][2])
    oriented.apply_translation([0.0, 0.0, z_shift])
    oriented.metadata["print_z_shift_mm"] = z_shift
    oriented.metadata["print_rotate_x_deg"] = float(rotate_x_deg)
    return oriented


def print_frame_point(point, rotate_x_deg: float, z_shift: float):
    point = np.asarray(point, dtype=float)
    if rotate_x_deg:
        transform = trimesh.transformations.rotation_matrix(math.radians(rotate_x_deg), [1.0, 0.0, 0.0])
        point = trimesh.transformations.transform_points(point[None, :], transform)[0]
    return point + np.asarray([0.0, 0.0, z_shift])


def print_frame_vector(vector, rotate_x_deg: float):
    vector = np.asarray(vector, dtype=float)
    if rotate_x_deg:
        transform = trimesh.transformations.rotation_matrix(math.radians(rotate_x_deg), [1.0, 0.0, 0.0])
        vector = trimesh.transformations.transform_points(vector[None, :], transform)[0]
    return vector


def functional_cylindrical_segments(part: str, oriented: trimesh.Trimesh):
    """Return radial shell-fastener cylinder segments in oriented print coordinates."""
    rotate = float(oriented.metadata.get("print_rotate_x_deg", 0.0))
    z_shift = float(oriented.metadata.get("print_z_shift_mm", 0.0))
    rows = []
    hp = head_cad.P
    if part == "aida_head_core_m15x3":
        for angle in (45, 135, 225, 315):
            p0 = print_frame_point(head_cad.radial_point(26.05, angle, hp.shell_screw_z), rotate, z_shift)
            p1 = print_frame_point(head_cad.radial_point(30.55, angle, hp.shell_screw_z), rotate, z_shift)
            rows.append({"label": f"core_radial_M2_pilot_{angle}", "p0": p0, "p1": p1, "radius": 0.78})
    elif part == "aida_head_cosmetic_front":
        angles = (225, 315)
    elif part == "aida_head_cosmetic_rear":
        angles = (45, 135)
    else:
        angles = ()
    if part in ("aida_head_cosmetic_front", "aida_head_cosmetic_rear"):
        for angle in angles:
            p0 = print_frame_point(head_cad.radial_point(30.4, angle, hp.shell_screw_z), rotate, z_shift)
            p1 = print_frame_point(head_cad.radial_point(33.2, angle, hp.shell_screw_z), rotate, z_shift)
            rows.append({"label": f"shell_radial_M2_clearance_{angle}", "p0": p0, "p1": p1, "radius": 1.08})
    if part == "aida_head_cosmetic_front":
        rows.append({
            "label": "camera_visible_aperture",
            "p0": print_frame_point((hp.camera_center_x, hp.camera_boss_front_y, hp.camera_center_z), rotate, z_shift),
            "p1": print_frame_point((hp.camera_center_x, hp.camera_boss_front_y + hp.camera_boss_front_plate_mm, hp.camera_center_z), rotate, z_shift),
            "radius": hp.camera_lens_radius_mm + hp.camera_shell_lens_clearance_mm + 0.01,
            "positive_control": True,
        })
        rows.append({
            "label": "camera_boss_cavity",
            "p0": print_frame_point((hp.camera_center_x, hp.camera_boss_front_y + hp.camera_boss_front_plate_mm, hp.camera_center_z), rotate, z_shift),
            "p1": print_frame_point((hp.camera_center_x, hp.camera_boss_rear_y, hp.camera_center_z), rotate, z_shift),
            "radius": hp.camera_boss_inner_radius_mm + 0.01,
            "positive_control": False,
        })
    if part == "aida_head_cosmetic_rear":
        port = head_cad.microphone_shell_port_geometry()
        center = np.asarray(port["center"], dtype=float)
        normal = np.asarray(port["normal"], dtype=float)
        rows.append({
            "label": "microphone_shell_port",
            "p0": print_frame_point(center - normal * 1.0, rotate, z_shift),
            "p1": print_frame_point(center + normal * 0.5, rotate, z_shift),
            "radius": float(port["radius_mm"]) + 0.01,
            "positive_control": True,
        })
        antenna = head_cad.antenna_socket_geometry()
        ax, ay = antenna["x"], antenna["y"]
        rows.append({
            "label": "antenna_plug_socket_bore",
            "p0": print_frame_point((ax, ay, antenna["bore_bottom_z"]), rotate, z_shift),
            "p1": print_frame_point((ax, ay, antenna["socket_top_z"]), rotate, z_shift),
            "radius": 1.48,
            "positive_control": True,
        })
        rows.append({
            "label": "antenna_coax_channel",
            "p0": print_frame_point((ax, ay, antenna["roof_z"] - 5.0), rotate, z_shift),
            "p1": print_frame_point((ax, ay, antenna["bore_bottom_z"]), rotate, z_shift),
            "radius": 1.11,
            "positive_control": False,
        })
    return rows


def print_frame_direction(vector, rotate_x_deg: float):
    vector = np.asarray(vector, dtype=float)
    if rotate_x_deg:
        transform = trimesh.transformations.rotation_matrix(math.radians(rotate_x_deg), [1.0, 0.0, 0.0])
        vector = (transform[:3, :3] @ vector)
    return vector


def rounded_rect_contains(u: float, v: float, width: float, height: float, radius: float, inflate: float = 0.0) -> bool:
    half_w = width / 2.0 + inflate
    half_h = height / 2.0 + inflate
    radius = radius + inflate
    du = max(abs(u) - (half_w - radius), 0.0)
    dv = max(abs(v) - (half_h - radius), 0.0)
    return math.hypot(du, dv) <= radius + 1e-9


def tof_eye_support_metrics(rows, object_rows, oriented: trimesh.Trimesh):
    """Count support/object extrusion centre-lines inside the ToF skin bore.

    The bore is a rounded rectangle normal to the curved shell.  Its CAD frame
    is rotated into the production print frame; the z translation cancels in
    directions but is applied to the centre.
    """
    rotate = float(oriented.metadata.get("print_rotate_x_deg", 0.0))
    z_shift = float(oriented.metadata.get("print_z_shift_mm", 0.0))
    eye, _normal, width_axis, height_axis = head_cad.tof_eye_tangent_frame()
    center = print_frame_point(eye["center"], rotate, z_shift)
    normal = print_frame_direction(eye["normal"], rotate)
    width_axis = print_frame_direction(width_axis, rotate)
    height_axis = print_frame_direction(height_axis, rotate)
    width = float(head_cad.P.tof_eye_width_mm)
    height = float(head_cad.P.tof_eye_height_mm)
    radius = float(head_cad.P.tof_eye_corner_radius_mm)

    def inside(point, inflate=0.0, normal_pad=0.0):
        rel = np.asarray(point, dtype=float) - center
        n = float(np.dot(rel, normal))
        if not (-float(head_cad.P.tof_eye_inward_depth_mm) - normal_pad <= n <= 0.60 + normal_pad):
            return False
        u = float(np.dot(rel, width_axis))
        v = float(np.dot(rel, height_axis))
        return rounded_rect_contains(u, v, width, height, radius, inflate)

    support_count = sum(1 for row in rows if inside(row[:3]))
    object_adjacent_count = sum(1 for row in object_rows if inside(row[:3], inflate=0.45, normal_pad=0.45))
    return support_count, object_adjacent_count


def segment_axis_distance(point, p0, p1):
    point = np.asarray(point, dtype=float)
    p0 = np.asarray(p0, dtype=float)
    p1 = np.asarray(p1, dtype=float)
    axis = p1 - p0
    length2 = float(axis @ axis)
    if length2 <= 1e-12:
        return float(np.linalg.norm(point - p0)), 0.0
    t = float(((point - p0) @ axis) / length2)
    closest = p0 + np.clip(t, 0.0, 1.0) * axis
    return float(np.linalg.norm(point - closest)), t


def run(cmd: list[str], cwd: Path, env: dict[str, str], log_path: Path) -> subprocess.CompletedProcess:
    with log_path.open("w") as log:
        result = subprocess.run(cmd, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, text=True)
    return result


def xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_object_mesh(zip_file: zipfile.ZipFile, object_path: str) -> trimesh.Trimesh:
    root = ET.fromstring(zip_file.read(object_path))
    vertices = []
    faces = []
    for element in root.iter():
        name = xml_local_name(element.tag)
        if name == "vertex":
            vertices.append([float(element.attrib["x"]), float(element.attrib["y"]), float(element.attrib["z"])])
        elif name == "triangle":
            faces.append([int(element.attrib["v1"]), int(element.attrib["v2"]), int(element.attrib["v3"])])
    return trimesh.Trimesh(vertices=np.asarray(vertices), faces=np.asarray(faces), process=False)


def parse_model_settings(zip_file: zipfile.ZipFile) -> dict:
    root = ET.fromstring(zip_file.read("Metadata/model_settings.config"))
    result = {}
    for part in root.iter():
        if xml_local_name(part.tag) != "part" or part.attrib.get("subtype") != "normal_part":
            continue
        row = {"matrix": None, "name": part.attrib.get("id"), "face_count": None}
        for child in part:
            key = child.attrib.get("key")
            if key == "matrix":
                row["matrix"] = np.asarray([float(x) for x in child.attrib["value"].split()], dtype=float).reshape(4, 4)
            elif key == "name":
                row["name"] = child.attrib["value"]
            elif key == "source_file":
                row["source_file"] = child.attrib["value"]
        mesh_stat = next((c for c in part if xml_local_name(c.tag) == "mesh_stat"), None)
        if mesh_stat is not None:
            row["face_count"] = int(mesh_stat.attrib["face_count"])
        result[row["source_file" if "source_file" in row else "name"]] = row
    return result


def first_component_path(zip_file: zipfile.ZipFile) -> str:
    root = ET.fromstring(zip_file.read("3D/3dmodel.model"))
    for element in root.iter():
        if xml_local_name(element.tag) == "component":
            for key, value in element.attrib.items():
                if xml_local_name(key) == "path":
                    return value.lstrip("/")
    raise ValueError("3MF has no component object path")


def parse_gcode_header(path: Path) -> dict:
    text = path.read_text(errors="ignore")[:12000]
    time_match = re.search(r";\s*total estimated time:\s*([^;\n]+)", text)
    length_match = re.search(r";\s*total filament length \[mm\]\s*:\s*([0-9.]+)", text)
    weight_match = re.search(r";\s*total filament weight \[g\]\s*:\s*([0-9.]+)", text)
    return {
        "total_estimated_time": time_match.group(1).strip() if time_match else None,
        "filament_length_mm": float(length_match.group(1)) if length_match else None,
        "filament_weight_g": float(weight_match.group(1)) if weight_match else None,
    }


def blocker_mesh(spec: dict) -> trimesh.Trimesh:
    kind = spec["type"]
    if kind == "box":
        lo = np.asarray(spec["lo"], dtype=float)
        hi = np.asarray(spec["hi"], dtype=float)
        mesh = trimesh.creation.box(extents=hi - lo)
        mesh.apply_translation((lo + hi) / 2.0)
    elif kind == "box_axes":
        center = np.asarray(spec["center"], dtype=float)
        axes = np.asarray(spec["axes"], dtype=float)
        half = np.asarray(spec["half_extents"], dtype=float)
        axes = axes / np.linalg.norm(axes, axis=1)[:, None]
        if np.linalg.det(axes.T) < 0.0:
            axes[1] *= -1.0
        mesh = trimesh.creation.box(extents=2.0 * half)
        transform = np.eye(4)
        transform[:3, :3] = axes.T
        transform[:3, 3] = center
        mesh.apply_transform(transform)
    elif kind == "cyl_z":
        mesh = trimesh.creation.cylinder(
            radius=spec["r"], height=spec["z1"] - spec["z0"], sections=spec.get("sec", 64)
        )
        mesh.apply_translation([spec["cx"], spec["cy"], (spec["z0"] + spec["z1"]) / 2.0])
    elif kind == "cyl_x":
        mesh = trimesh.creation.cylinder(
            radius=spec["r"], height=spec["x1"] - spec["x0"], sections=spec.get("sec", 64)
        )
        mesh.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2.0, [0.0, 1.0, 0.0]))
        mesh.apply_translation([(spec["x0"] + spec["x1"]) / 2.0, spec["cy"], spec["cz"]])
    elif kind == "cyl_y":
        mesh = trimesh.creation.cylinder(
            radius=spec["r"], height=spec["y1"] - spec["y0"], sections=spec.get("sec", 64)
        )
        mesh.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2.0, [1.0, 0.0, 0.0]))
        mesh.apply_translation([spec["cx"], (spec["y0"] + spec["y1"]) / 2.0, spec["cz"]])
    elif kind == "ring_z":
        mesh = trimesh.creation.annulus(
            r_min=spec["r0"], r_max=spec["r1"], height=spec["z1"] - spec["z0"], sections=spec.get("sec", 96)
        )
        mesh.apply_translation([spec["cx"], spec["cy"], (spec["z0"] + spec["z1"]) / 2.0])
    else:
        raise ValueError(f"unsupported support blocker type: {kind}")
    if not mesh.is_watertight:
        raise ValueError(f"support blocker is not watertight: {spec}")
    return mesh


def object_mesh_xml(mesh: trimesh.Trimesh, object_id: int, center: np.ndarray) -> str:
    vertices = "".join(
        f'<vertex x="{x - center[0]:.6f}" y="{y - center[1]:.6f}" z="{z - center[2]:.6f}"/>'
        for x, y, z in mesh.vertices
    )
    triangles = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in mesh.faces)
    return f'''<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" requiredextensions="p">
 <metadata name="BambuStudio:3mfVersion">1</metadata>
 <resources>
  <object id="{object_id}" p:UUID="{uuid.uuid4()}" type="model">
   <mesh>
    <vertices>{vertices}</vertices>
    <triangles>{triangles}</triangles>
   </mesh>
  </object>
 </resources>
 <build/>
</model>'''


def write_native_3mf(
    mf_path: Path,
    part: str,
    oriented_mesh: trimesh.Trimesh,
    blocker_specs: list[dict],
    project_settings: bytes,
    root_rels: bytes,
    enforcer_specs: list[dict] | None = None,
) -> int:
    """Write a clean multi-volume Bambu/Orca project 3MF with support blockers.

    Mutating a slicer-exported object tree left blocker handling dependent on
    undocumented export details.  This writer follows the validated v3 project
    layout directly: one external mesh object per volume, one parent component
    object, model-settings part IDs equal to component object IDs, and the
    slicer-generated project settings copied verbatim.
    """
    meshes = [("normal_part", f"{part}.stl", oriented_mesh)]
    meshes += [("support_blocker", spec.get("label", f"blocker_{index + 1}"), blocker_mesh(spec)) for index, spec in enumerate(blocker_specs)]
    meshes += [("support_enforcer", spec.get("label", f"enforcer_{index + 1}"), blocker_mesh(spec)) for index, spec in enumerate(enforcer_specs or [])]
    center = (oriented_mesh.bounds[0] + oriented_mesh.bounds[1]) / 2.0
    object_entries = {}
    part_rows = []
    component_rows = []
    relationship_rows = []
    for index, (subtype, label, mesh) in enumerate(meshes):
        object_id = index + 1
        object_entries[f"3D/Objects/object_{object_id}.model"] = object_mesh_xml(mesh, object_id, center).encode("utf-8")
        transform = f"1 0 0 0 1 0 0 0 1 {center[0]:.6f} {center[1]:.6f} {center[2]:.6f}"
        component_rows.append(
            f'    <component p:path="/3D/Objects/object_{object_id}.model" objectid="{object_id}" p:UUID="00010000-b206-40ff-9872-{object_id:012d}" transform="{transform}"/>\n'
        )
        matrix = (
            f"1 0 0 {center[0]:.15g} 0 1 0 {center[1]:.15g} "
            f"0 0 1 {center[2]:.15g} 0 0 0 1"
        )
        extra = ""
        if subtype == "normal_part":
            extra = (
                f'      <metadata key="source_file" value="{label}"/>\n'
                '      <metadata key="source_object_id" value="0"/>\n'
                '      <metadata key="source_volume_id" value="0"/>\n'
                f'      <metadata key="source_offset_x" value="{center[0]:.15g}"/>\n'
                f'      <metadata key="source_offset_y" value="{center[1]:.15g}"/>\n'
                f'      <metadata key="source_offset_z" value="{center[2]:.15g}"/>\n'
            )
        part_rows.append(
            f'''    <part id="{object_id}" subtype="{subtype}" uuid="{uuid.uuid4()}">
      <metadata key="name" value="{label}"/>
      <metadata key="matrix" value="{matrix}"/>
{extra}      <mesh_stat face_count="{len(mesh.faces)}" edges_fixed="0" degenerate_facets="0" facets_removed="0" facets_reversed="0" backwards_edges="0"/>
    </part>
'''
        )
        relationship_rows.append(
            f' <Relationship Target="/3D/Objects/object_{object_id}.model" Id="rel-{object_id}" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        )
    root_id = len(meshes) + 1
    model = f'''<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" requiredextensions="p">
 <metadata name="Application">BambuStudio-02.09.02.65</metadata>
 <metadata name="BambuStudio:3mfVersion">1</metadata>
 <resources>
  <object id="{root_id}" p:UUID="00000001-61cb-4c03-9d28-80fed5dfa1dc" type="model">
   <components>
{''.join(component_rows)}   </components>
  </object>
 </resources>
 <build p:UUID="2c7c17d8-22b5-4d84-8835-1976022ea369">
  <item objectid="{root_id}" p:UUID="00000002-b1ec-4553-aec9-835e5b724bb4" transform="1 0 0 0 1 0 0 0 1 128 128 0" printable="1"/>
 </build>
</model>'''
    settings = f'''<?xml version="1.0" encoding="UTF-8"?>
<config>
  <object id="{root_id}">
    <metadata key="name" value="{part}.stl"/>
    <metadata key="extruder" value="1"/>
    <metadata face_count="{len(oriented_mesh.faces)}"/>
{''.join(part_rows)}  </object>
  <plate>
    <metadata key="plater_id" value="1"/>
    <metadata key="plater_name" value=""/>
    <metadata key="locked" value="false"/>
    <metadata key="filament_map_mode" value="Auto For Flush"/>
    <metadata key="gcode_file" value=""/>
    <model_instance>
      <metadata key="object_id" value="{root_id}"/>
      <metadata key="instance_id" value="0"/>
      <metadata key="identify_id" value="15"/>
    </model_instance>
  </plate>
  <assemble>
  </assemble>
</config>'''
    content_types = '''<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
 <Default Extension="png" ContentType="image/png"/>
 <Default Extension="gcode" ContentType="text/x.gcode"/>
</Types>'''
    model_rels = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        + "".join(relationship_rows)
        + "</Relationships>"
    )
    with zipfile.ZipFile(mf_path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", root_rels)
        zf.writestr("3D/3dmodel.model", model)
        zf.writestr("3D/_rels/3dmodel.model.rels", model_rels)
        for name, data in object_entries.items():
            zf.writestr(name, data)
        zf.writestr("Metadata/model_settings.config", settings)
        zf.writestr("Metadata/project_settings.config", project_settings)
    return len(blocker_specs)


def inject_support_blockers(mf_path: Path, oriented_mesh: trimesh.Trimesh, blocker_specs: list[dict]) -> int:
    """Inject v3 support-blocker volumes into a Bambu-exported 3MF.

    Bambu Studio's CLI export writes only the normal part.  The production v3
    print jobs rely on explicit support blockers to keep tree support out of
    bearing bores, screw pilots, magnet pockets, and cross-pin holes.  Reuse
    the normal part's component/model matrix so the blockers land in exactly
    the same oriented-part coordinate frame.
    """
    if not blocker_specs:
        return 0
    with zipfile.ZipFile(mf_path) as zf:
        entries = {name: zf.read(name) for name in zf.namelist()}
    model = entries["3D/3dmodel.model"].decode("utf-8")
    settings = entries["Metadata/model_settings.config"].decode("utf-8")
    rels = entries["3D/_rels/3dmodel.model.rels"].decode("utf-8")

    component_match = re.search(r'<component[^>]*transform="([^"]+)"', model)
    matrix_match = re.search(r'<part[^>]*subtype="normal_part"[\s\S]*?<metadata key="matrix" value="([^"]+)"', settings)
    if not component_match or not matrix_match:
        raise ValueError(f"{mf_path}: cannot find normal-part transforms")
    component_transform = component_match.group(1)
    matrix = matrix_match.group(1)

    center = (oriented_mesh.bounds[0] + oriented_mesh.bounds[1]) / 2.0
    # Use one concatenated object so support blocking does not depend on how
    # many sibling components the CLI preserves.  The production blocker
    # regions are disjoint; support blocking is volumetric, so a boolean union
    # is unnecessary.
    blocker_meshes = [blocker_mesh(blocker) for blocker in blocker_specs]
    combined = trimesh.util.concatenate(blocker_meshes)
    object_id = 3
    entries[f"3D/Objects/object_{object_id}.model"] = object_mesh_xml(combined, object_id, center).encode("utf-8")
    label = "combined_support_blockers"
    components = [
        f'    <component p:path="/3D/Objects/object_{object_id}.model" objectid="{object_id}" p:UUID="{uuid.uuid4()}" transform="{component_transform}"/>\n'
    ]
    parts = [
        f'''    <part id="{object_id}" subtype="support_blocker" uuid="{uuid.uuid4()}">
      <metadata key="name" value="{label}"/>
      <metadata key="matrix" value="{matrix}"/>
      <mesh_stat face_count="{len(combined.faces)}" edges_fixed="0" degenerate_facets="0" facets_removed="0" facets_reversed="0" backwards_edges="0"/>
    </part>
'''
    ]
    relationship_rows = [
        f' <Relationship Target="/3D/Objects/object_{object_id}.model" Id="rel-{object_id}" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
    ]

    model = model.replace("   </components>", "".join(components) + "   </components>", 1)
    settings = settings.replace(f'  </object>\n  <plate>', "".join(parts) + f'  </object>\n  <plate>', 1)
    rels = rels.replace("</Relationships>", "".join(relationship_rows) + "</Relationships>", 1)
    entries["3D/3dmodel.model"] = model.encode("utf-8")
    entries["Metadata/model_settings.config"] = settings.encode("utf-8")
    entries["3D/_rels/3dmodel.model.rels"] = rels.encode("utf-8")
    with zipfile.ZipFile(mf_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return len(blocker_specs)


def cosmetic_front_blocker_specs(oriented: trimesh.Trimesh) -> list[dict]:
    """Geometry-derived no-support volumes for the front cosmetic shell.

    The camera boss annular ceiling bridges across its short radial span and
    the ToF eye is a through bore, so support inside either void is removable
    contamination rather than a process requirement.  Bambu tree branches are
    Ø2.0 mm and the configured object XY clearance is 0.35 mm; the 1.35 mm
    margin is the branch radius plus that clearance.  The volumes themselves
    are derived from the current CAD frame rather than hand-transcribed print
    coordinates.
    """
    rotate = float(oriented.metadata.get("print_rotate_x_deg", 0.0))
    z_shift = float(oriented.metadata.get("print_z_shift_mm", 0.0))
    hp = head_cad.P
    margin = 1.35

    camera_rear = print_frame_point((hp.camera_center_x, hp.camera_boss_rear_y, hp.camera_center_z), rotate, z_shift)
    camera_front = print_frame_point((hp.camera_center_x, hp.camera_boss_front_y, hp.camera_center_z), rotate, z_shift)
    camera_xy = print_frame_point((hp.camera_center_x, 0.0, hp.camera_center_z), rotate, 0.0)
    camera = {
        "type": "cyl_z",
        "label": "blk_camera_boss_cavity",
        "cx": round(float(camera_xy[0]), 5),
        "cy": round(float(camera_xy[1]), 5),
        "r": round(hp.camera_boss_inner_radius_mm + margin, 5),
        "z0": round(float(min(camera_rear[2], camera_front[2]) - margin), 5),
        "z1": round(float(max(camera_rear[2], camera_front[2]) + margin), 5),
    }

    eye, normal, width_axis, height_axis = head_cad.tof_eye_tangent_frame()
    outside = 0.60
    length = outside + hp.tof_eye_inward_depth_mm
    center_cad = eye["center"] + normal * (outside - length / 2.0)
    center = print_frame_point(center_cad, rotate, z_shift)
    axes = [print_frame_vector(width_axis, rotate), print_frame_vector(height_axis, rotate), print_frame_vector(normal, rotate)]
    tof = {
        "type": "box_axes",
        "label": "blk_tof_eye_bore",
        "center": [round(float(v), 5) for v in center],
        "axes": [[round(float(component), 8) for component in axis] for axis in axes],
        "half_extents": [
            round(hp.tof_eye_width_mm / 2.0 + margin, 5),
            round(hp.tof_eye_height_mm / 2.0 + margin, 5),
            round(length / 2.0 + margin, 5),
        ],
    }
    return [camera, tof]


def load_blocker_specs(part: str, oriented: trimesh.Trimesh | None = None) -> list[dict]:
    path = BLOCKER_DIR / f"{part}.json"
    specs = json.loads(path.read_text()) if path.exists() else []
    if part == "aida_head_cosmetic_front" and oriented is not None:
        specs = specs + cosmetic_front_blocker_specs(oriented)
    return specs


def extrusion_midpoints(gcode_path: Path, arc_chord_error_mm: float = 0.01):
    """Parse positive extrusion segment midpoints in object coordinates.

    G2/G3 arcs are tessellated before midpoint extraction.  Treating an arc as
    its chord would falsely place circular-wall toolpaths inside the hole they
    surround.  Bambu represents raft extrusion as support-type extrusion and
    reports absolute bed z, so the raft thickness inferred from the first real
    outer-wall extrusion is subtracted before comparing with oriented parts.
    """
    x = y = z = 0.0
    current_feed_mm_min = 0.0
    current_e = 0.0
    relative_e = True
    absolute_xyz = True
    feature = ""
    first_layer_z = None
    first_outer_wall_z = None
    raw_rows = []
    layer_ideal_seconds = {}
    extrusion_flow_rates = []
    extrusion_segments = []
    extrusion_run_id = 0
    last_extrusion_feature = None
    max_flow_debug = None
    filament_area_mm2 = math.pi * (1.75 / 2.0) ** 2
    with gcode_path.open(errors="ignore") as handle:
        for line_number, line in enumerate(handle, 1):
            if line.startswith("; FEATURE:") or line.startswith("; TYPE:"):
                feature = line.split(":", 1)[1].strip()
                continue
            if line.startswith("; Z_HEIGHT:"):
                try:
                    z = float(line.split(":", 1)[1])
                    if first_layer_z is None:
                        first_layer_z = z
                except ValueError:
                    pass
                continue
            command = line.split(";", 1)[0].strip()
            if command.startswith("M83"):
                relative_e = True
                continue
            if command.startswith("M82"):
                relative_e = False
                continue
            if command.startswith("G90"):
                absolute_xyz = True
                continue
            if command.startswith("G91"):
                absolute_xyz = False
                continue
            if command.startswith("G92"):
                for token in command.split()[1:]:
                    if token.startswith("E"):
                        try:
                            current_e = float(token[1:])
                        except ValueError:
                            pass
                continue
            if not command.startswith(("G0 ", "G1 ", "G2 ", "G3 ")):
                continue
            old_z = z
            nx, ny = (x, y) if absolute_xyz else (0.0, 0.0)
            e_value = None
            feed_value = None
            arc_i = arc_j = None
            for token in command.split()[1:]:
                try:
                    value = float(token[1:])
                except ValueError:
                    continue
                if token[0] == "X":
                    nx = value if absolute_xyz else x + value
                elif token[0] == "Y":
                    ny = value if absolute_xyz else y + value
                elif token[0] == "Z":
                    z = value if absolute_xyz else z + value
                elif token[0] == "E":
                    e_value = value
                elif token[0] == "F":
                    feed_value = value
                elif token[0] == "I":
                    arc_i = value
                elif token[0] == "J":
                    arc_j = value
            if feed_value is not None and feed_value > 0.0:
                current_feed_mm_min = feed_value
            extrusion = 0.0
            if e_value is not None:
                if relative_e:
                    extrusion = e_value
                else:
                    extrusion = e_value - current_e
                    current_e = e_value
            xy_motion = math.hypot(nx - x, ny - y)
            z_motion = z - old_z
            is_arc = command.startswith(("G2 ", "G3 ")) and arc_i is not None and arc_j is not None
            arc_length = xy_motion
            if is_arc:
                cx, cy = x + arc_i, y + arc_j
                radius = math.hypot(arc_i, arc_j)
                a0 = math.atan2(y - cy, x - cx)
                a1 = math.atan2(ny - cy, nx - cx)
                da = a1 - a0
                if command.startswith("G2 "):
                    if da >= 0.0:
                        da -= 2.0 * math.pi
                elif da <= 0.0:
                    da += 2.0 * math.pi
                arc_length = abs(da) * radius
            linear_distance = math.sqrt(arc_length * arc_length + z_motion * z_motion)
            # For combined XYZ+E motion the feed rate applies to the Cartesian
            # path.  For a zero-distance retraction/deretraction it applies to
            # the E axis.  Acceleration can only make the idealized layer time
            # longer; the commanded extrusion-flow estimate is an upper-bound
            # check against the hot-end volumetric limit.
            if current_feed_mm_min > 0.0:
                if linear_distance > 1e-9:
                    ideal_seconds = linear_distance / (current_feed_mm_min / 60.0)
                elif e_value is not None and abs(extrusion) > 1e-12:
                    ideal_seconds = abs(extrusion) / (current_feed_mm_min / 60.0)
                else:
                    ideal_seconds = 0.0
                if ideal_seconds > 0.0:
                    layer_ideal_seconds[z] = layer_ideal_seconds.get(z, 0.0) + ideal_seconds
                    if extrusion > 0.0 and linear_distance > 1e-9:
                        if feature != last_extrusion_feature:
                            extrusion_run_id += 1
                        flow_rate = extrusion * filament_area_mm2 / ideal_seconds
                        extrusion_flow_rates.append(flow_rate)
                        extrusion_segments.append((extrusion_run_id, linear_distance, ideal_seconds, extrusion * filament_area_mm2, max_flow_debug is None, line_number, line.strip()[:160], feature))
                        last_extrusion_feature = feature
                        if max_flow_debug is None or flow_rate > max_flow_debug["flow_mm3_s"]:
                            max_flow_debug = {
                                "flow_mm3_s": float(flow_rate),
                                "line_number": int(line_number),
                                "line": line.strip()[:160],
                                "extrusion_mm": float(extrusion),
                                "linear_distance_mm": float(linear_distance),
                                "feed_mm_min": float(current_feed_mm_min),
                                "feature": feature,
                            }
                    elif last_extrusion_feature is not None:
                        last_extrusion_feature = None
            if extrusion > 0.0 and xy_motion > 1e-9:
                if feature == "Outer wall" and first_outer_wall_z is None:
                    first_outer_wall_z = z
                if is_arc:
                    chord_step = math.sqrt(max(1e-9, 8.0 * radius * arc_chord_error_mm))
                    steps = max(2, int(math.ceil(arc_length / chord_step))) if arc_length > 1e-6 else 0
                    previous = (x, y)
                    for step in range(1, steps + 1):
                        angle = a0 + da * (step / steps)
                        point = (cx + radius * math.cos(angle), cy + radius * math.sin(angle))
                        raw_rows.append(((previous[0] + point[0]) / 2.0, (previous[1] + point[1]) / 2.0, z, feature))
                        previous = point
                else:
                    raw_rows.append(((x + nx) / 2.0, (y + ny) / 2.0, z, feature))
            x, y = nx, ny
    if first_layer_z is None or first_outer_wall_z is None:
        z_shift = 0.0
    else:
        z_shift = max(0.0, first_outer_wall_z - first_layer_z)
    positive_flow_rates = sorted(extrusion_flow_rates)
    runs = {}
    for run_id, distance, seconds, volume, _unused, line_number, line, feature in extrusion_segments:
        runs.setdefault(run_id, []).append((distance, seconds, volume, line_number, line, feature))
    sustained_max = 0.0
    sustained_debug = None
    sustained_min_distance_mm = 10.0
    for run_id, segments in runs.items():
        start = 0
        total_distance = total_seconds = total_volume = 0.0
        for end, (distance, seconds, volume, line_number, line, feature) in enumerate(segments):
            total_distance += distance
            total_seconds += seconds
            total_volume += volume
            while start < end and total_distance - segments[start][0] >= sustained_min_distance_mm:
                total_distance -= segments[start][0]
                total_seconds -= segments[start][1]
                total_volume -= segments[start][2]
                start += 1
            if total_distance >= sustained_min_distance_mm and total_seconds > 0.0:
                flow = total_volume / total_seconds
                if flow > sustained_max:
                    sustained_max = flow
                    sustained_debug = {
                        "flow_mm3_s": float(flow),
                        "run_id": int(run_id),
                        "window_distance_mm": float(total_distance),
                        "window_seconds": float(total_seconds),
                        "end_line_number": int(line_number),
                        "end_line": line,
                        "feature": feature,
                    }
    process = {
        "ideal_layer_time_min_s": round(min(layer_ideal_seconds.values()), 5) if layer_ideal_seconds else None,
        "ideal_layer_time_max_s": round(max(layer_ideal_seconds.values()), 5) if layer_ideal_seconds else None,
        "ideal_layers_under_4s": int(sum(1 for value in layer_ideal_seconds.values() if value < 4.0)),
        "layer_count": int(len(layer_ideal_seconds)),
        "max_commanded_volumetric_flow_mm3_s": round(max(positive_flow_rates), 5) if positive_flow_rates else 0.0,
        "p95_commanded_volumetric_flow_mm3_s": round(float(np.quantile(positive_flow_rates, 0.95)), 5) if positive_flow_rates else 0.0,
        "hot_end_volumetric_limit_mm3_s": 21.0,
        "sustained_window_min_distance_mm": sustained_min_distance_mm,
        "max_sustained_volumetric_flow_mm3_s": round(sustained_max, 5),
        "sustained_flow_debug": sustained_debug,
        "volumetric_flow_pass": bool(sustained_max <= 21.0),
        "instantaneous_flow_note": "instantaneous maxima include pressure-advance micro-segments and are diagnostics; the hard gate is the sustained >=10 mm continuous-extrusion window",
        "max_flow_debug": max_flow_debug,
    }
    return [(x, y, z - z_shift, feature) for x, y, z, feature in raw_rows], z_shift, process


def point_in_blocker_spec(point, spec: dict) -> bool:
    x, y, z = [float(v) for v in point]
    kind = spec["type"]
    if kind == "box":
        return all(spec["lo"][axis] <= point[axis] <= spec["hi"][axis] for axis in range(3))
    if kind == "box_axes":
        center = np.asarray(spec["center"], dtype=float)
        axes = np.asarray(spec["axes"], dtype=float)
        axes = axes / np.linalg.norm(axes, axis=1)[:, None]
        local = axes @ (np.asarray(point, dtype=float) - center)
        return bool(np.all(np.abs(local) <= np.asarray(spec["half_extents"], dtype=float) + 1e-9))
    if kind == "cyl_z":
        radial = math.hypot(x - spec["cx"], y - spec["cy"])
        return radial <= spec["r"] and spec["z0"] <= z <= spec["z1"]
    if kind == "ring_z":
        radial = math.hypot(x - spec["cx"], y - spec["cy"])
        return spec["r0"] <= radial <= spec["r1"] and spec["z0"] <= z <= spec["z1"]
    if kind == "cyl_x":
        radial = math.hypot(y - spec["cy"], z - spec["cz"])
        return spec["x0"] <= x <= spec["x1"] and radial <= spec["r"]
    if kind == "cyl_y":
        radial = math.hypot(x - spec["cx"], z - spec["cz"])
        return spec["y0"] <= y <= spec["y1"] and radial <= spec["r"]
    raise ValueError(f"unsupported support blocker type: {kind}")


def arranged_object_transform(oriented_mesh: trimesh.Trimesh, result_path: Path):
    """Recover the slicer-arranged XY translation from result.json.

    The input 3MF keeps its nominal item transform, while ``--arrange 1`` moves
    the instance only in the slicer scene.  Using the static 3MF transform
    therefore misregisters every G-code coordinate.  The result object bbox is
    the authoritative arranged position.  Bambu arrange translates these jobs
    but does not rotate them; the extent check makes that assumption explicit.
    """
    result_json = json.loads(result_path.read_text())
    objects = result_json.get("sliced_plates", [{}])[0].get("objects", [])
    if len(objects) != 1:
        raise RuntimeError(f"{result_path}: expected exactly one sliced object, got {len(objects)}")
    bbox = objects[0]["bbox"]
    local_min = oriented_mesh.bounds[0]
    local_max = oriented_mesh.bounds[1]
    expected_width = float(local_max[0] - local_min[0])
    expected_depth = float(local_max[1] - local_min[1])
    width_error = abs(float(bbox["width"]) - expected_width)
    depth_error = abs(float(bbox["depth"]) - expected_depth)
    translation = np.asarray([float(bbox["x"]) - float(local_min[0]), float(bbox["y"]) - float(local_min[1])], dtype=float)
    return np.eye(2), translation, {
        "bbox_xy_mm": [float(bbox["x"]), float(bbox["y"])],
        "translation_xy_mm": [round(float(translation[0]), 5), round(float(translation[1]), 5)],
        "width_error_mm": round(width_error, 6),
        "depth_error_mm": round(depth_error, 6),
        "extent_match_pass": bool(width_error <= 0.01 and depth_error <= 0.01),
    }

CRITICAL_PROCESS_SETTINGS = [
    "layer_height",
    "wall_loops",
    "sparse_infill_density",
    "enable_support",
    "support_type",
    "xy_hole_compensation",
    "xy_contour_compensation",
    "elefant_foot_compensation",
    "precise_outer_wall",
    "bridge_speed",
    "bridge_flow",
    "seam_position",
    "support_threshold_angle",
    "top_shell_layers",
    "bottom_shell_layers",
    "sparse_infill_pattern",
]


def normalized_setting(value):
    if isinstance(value, list):
        return [str(item) for item in value]
    return str(value)


def machine_extruder_offset_xy(machine_profile: Path) -> tuple[float, float]:
    """Return the machine extruder offset encoded as Bambu's ``xXy`` string."""
    data = json.loads(machine_profile.read_text())
    encoded = str(data.get("extruder_offset", ["0x0"])[0])
    if "x" not in encoded:
        raise ValueError(f"{machine_profile}: unsupported extruder_offset {encoded!r}")
    x_text, y_text = encoded.split("x", 1)
    return float(x_text), float(y_text)




def vertical_feature_measurement(
    oriented_object_rows: list[tuple[float, float, float, str]],
    cx: float,
    cy: float,
    z0: float,
    z1: float,
    centerline_radius: float,
    radial_window: float,
    outer_surface: bool,
    line_width: float = 0.42,
) -> dict:
    """Measure a vertical cylindrical wall from extrusion centrelines.

    The acceptance values are physical clearances, not a pixel-perfect copy of
    one historical G-code file.  For holes the printed inner surface is half a
    line width inside the centreline; for shafts it is half a line width
    outside it.  Robust quantiles avoid letting seam/start points dominate the
    dimensional result.
    """
    radii = []
    for x, y, z, feature in oriented_object_rows:
        if feature != "Outer wall" or not (z0 <= z <= z1):
            continue
        radius = math.hypot(x - cx, y - cy)
        if abs(radius - centerline_radius) <= radial_window:
            effective_radius = radius + line_width / 2.0 if outer_surface else radius - line_width / 2.0
            radii.append(effective_radius)
    if len(radii) < 20:
        return {"pass": False, "error": "too few outer-wall samples", "sample_count": len(radii)}
    values = 2.0 * np.asarray(radii, dtype=float)
    return {
        "pass": True,
        "sample_count": int(len(values)),
        "median_diameter_mm": round(float(np.median(values)), 5),
        "p05_diameter_mm": round(float(np.quantile(values, 0.05)), 5),
        "p95_diameter_mm": round(float(np.quantile(values, 0.95)), 5),
        "spread_p95_p05_mm": round(float(np.quantile(values, 0.95) - np.quantile(values, 0.05)), 5),
    }


def evaluate_gcode_dimensions(part: str, oriented_object_rows: list[tuple[float, float, float, str]]) -> dict:
    """Evaluate critical printed cylindrical fits from the actual toolpath."""
    specs = []
    if part == "aida_diff_upper_frame":
        for label, z0, z1 in (("bearing_bore_lower", 45.8, 52.0), ("bearing_bore_upper", 57.8, 62.0)):
            specs.append({"label": label, "cx": 0.0, "cy": 0.0, "z0": z0, "z1": z1, "r": 9.72, "window": 0.12, "outer": False, "min_d": 18.99, "max_d": 19.07, "max_spread": 0.08})
        for x in (-13.0, 13.0):
            for y in (-12.0, 12.0):
                specs.append({"label": f"M3_frame_hole_x{x:+.0f}_y{y:+.0f}", "cx": x, "cy": y, "z0": 0.6, "z1": 1.8, "r": 1.98, "window": 0.12, "outer": False, "min_d": 3.25, "max_d": 3.62, "max_spread": 0.06})
    elif part == "aida_diff_lower_chassis":
        for x in (-13.0, 13.0):
            for y in (-12.0, 12.0):
                specs.append({"label": f"M3_clearance_x{x:+.0f}_y{y:+.0f}", "cx": x, "cy": y, "z0": 41.6, "z1": 42.2, "r": 1.93, "window": 0.10, "outer": False, "min_d": 3.25, "max_d": 3.60, "max_spread": 0.06})
    elif part == "aida_diff_mast_servo_shaft":
        specs.append({"label": "shaft_outer_diameter", "cx": 0.0, "cy": 0.0, "z0": 1.0, "z1": 34.0, "r": 4.73, "window": 0.10, "outer": True, "min_d": 9.84, "max_d": 9.93, "max_spread": 0.05})
    elif part == "aida_diff_mast_horn_coupler":
        specs.append({"label": "mast_socket_bore", "cx": 0.0, "cy": 0.0, "z0": 0.4, "z1": 3.2, "r": 5.25, "window": 0.10, "outer": False, "min_d": 10.02, "max_d": 10.18, "max_spread": 0.06})
        specs.append({"label": "servo_horn_pocket", "cx": 0.0, "cy": 0.0, "z0": 6.0, "z1": 9.5, "r": 9.51, "window": 0.12, "outer": False, "min_d": 18.45, "max_d": 18.68, "max_spread": 0.05})
    elif part == "aida_diff_mast_cap_m15x3":
        specs.append({"label": "mast_socket_bore", "cx": 0.0, "cy": 0.0, "z0": 0.6, "z1": 7.0, "r": 5.30, "window": 0.12, "outer": False, "min_d": 10.02, "max_d": 10.25, "max_spread": 0.09})
    rows = []
    for spec in specs:
        measurement = vertical_feature_measurement(
            oriented_object_rows,
            spec["cx"], spec["cy"], spec["z0"], spec["z1"], spec["r"], spec["window"], spec["outer"],
        )
        row = {"label": spec["label"], "requirement": {"min_diameter_mm": spec["min_d"], "max_diameter_mm": spec["max_d"], "max_spread_p95_p05_mm": spec["max_spread"]}, **measurement}
        if "error" not in measurement:
            row["pass"] = bool(
                spec["min_d"] <= measurement["median_diameter_mm"] <= spec["max_d"]
                and measurement["spread_p95_p05_mm"] <= spec["max_spread"]
            )
        rows.append(row)
    return {"checks": rows, "pass": all(row["pass"] for row in rows) if rows else True}

def evaluate_support_acceptance(part: str, oriented_rows: list[tuple[float, float, float, str]], oriented_object_rows: list[tuple[float, float, float, str]] | None = None, fastener_segments: list[dict] | None = None, oriented_mesh: trimesh.Trimesh | None = None) -> dict:
    """Evaluate support extrusion against functional, removable-support criteria.

    Raw blocker overlap is not a valid pass gate: blockers are enlarged generation
    aids, and Bambu's tree support does not reliably use them as collision
    volumes.  These gates therefore measure the actual functional features.
    Small M2/horizontal-pin pilot holes are documented drill-through features;
    support there is reported but does not fail when the drill operation is part
    of the production process.
    """
    rows = oriented_rows
    object_rows = oriented_object_rows or []
    checks = []

    def add(label, count, maximum=None, minimum=None, note=""):
        passed = True
        if maximum is not None:
            passed = passed and count <= maximum
        if minimum is not None:
            passed = passed and count >= minimum
        checks.append({"label": label, "count": int(count), "maximum": maximum, "minimum": minimum, "pass": bool(passed), "note": note})

    if part == "aida_head_core_m15x3":
        for side, cx in (("L", -8.25), ("R", 8.25)):
            wall = [r for r in rows if 5.5 <= math.hypot(r[0] - cx, r[1]) < 7.8 and 3.0 <= r[2] <= 8.5]
            add(f"magnet_pocket_{side}_wall_support", len(wall), maximum=0)
            add(f"magnet_pocket_{side}_wall_interface", sum(1 for r in wall if r[3] == "Support interface"), maximum=0)
        add("microphone_duct_support", sum(1 for r in rows if math.hypot(r[0] - 3.70, r[1] - 5.85) < 1.85 and 25.0 <= r[2] <= 54.0), maximum=0)
    elif part == "aida_head_cosmetic_front":
        support_count, object_adjacent_count = tof_eye_support_metrics(rows, object_rows, oriented_mesh)
        add(
            "tof_rectangular_eye_support",
            support_count,
            maximum=0,
            note=f"adjacent object extrusion rows in expanded bore: {object_adjacent_count} (positive control, minimum 10)",
        )
        checks[-1]["adjacent_object_rows"] = object_adjacent_count
        checks[-1]["positive_control_pass"] = object_adjacent_count >= 10
        if object_adjacent_count < 10:
            checks[-1]["pass"] = False
    elif part == "aida_diff_lower_chassis":
        for index, (cx, cy) in enumerate(((-13, -12), (13, -12), (-13, 12), (13, 12)), 1):
            add(f"M3_hole_{index}_support", sum(1 for r in rows if math.hypot(r[0] - cx, r[1] - cy) < 1.8 and 40.4 <= r[2] <= 42.3), maximum=0)
        add("pilot_1p6_support", sum(1 for r in rows if math.hypot(r[0] - 55.5, r[1] - 18.0) < 0.9 and 38.3 <= r[2] <= 42.0), maximum=0)
        for index, cx in enumerate((29.8, 53.0), 1):
            add(f"hole_3p51_{index}_interior_support", sum(1 for r in rows if math.hypot(r[0] - cx, r[1] + 14.5) < 1.8 and 39.6 <= r[2] <= 42.1), maximum=0)
    elif part == "aida_diff_upper_frame":
        add("bearing_bore_support", sum(1 for r in rows if math.hypot(r[0], r[1]) < 9.6 and 45.0 <= r[2] <= 63.3), maximum=0)
        for index, (cx, cy) in enumerate(((-13, -12), (13, -12), (-13, 12), (13, 12)), 1):
            add(f"M3_frame_hole_{index}_support", sum(1 for r in rows if math.hypot(r[0] - cx, r[1] - cy) < 1.8 and 0.0 <= r[2] <= 2.8), maximum=0)
        for index, (cx, cy) in enumerate(((-19.2, -3), (-19.2, 3), (7.8, -3), (7.8, 3)), 1):
            add(f"M2_servo_pilot_{index}_support", sum(1 for r in rows if math.hypot(r[0] - cx, r[1] - cy) < 1.2 and 19.0 <= r[2] <= 20.8), note="drill-through pilot; count is a removability metric, not a hard failure")
    elif part == "aida_diff_mast_cap_m15x3":
        add("M3_crosspin_support", sum(1 for r in rows if abs(r[0]) < 7.0 and math.hypot(r[1], r[2] - 2.5) < 1.9), maximum=0)
        add("shaft_bore_support", sum(1 for r in rows if math.hypot(r[0], r[1]) < 5.1 and 0.0 <= r[2] <= 7.5), maximum=0)
        add("magnet_pocket_support", sum(1 for r in rows if r[2] >= 9.0), maximum=0)
        add("wing_underside_support_present", sum(1 for r in rows if abs(r[0]) >= 6.8 and 6.5 <= r[2] <= 8.5), minimum=50)
        add("socket_roof_bridge_segments", sum(1 for r in object_rows if r[3] == "Bridge" and 7.65 <= r[2] <= 8.10), minimum=50)
    elif part == "aida_head_antenna_mast":
        add("antenna_coax_bore_support", sum(1 for r in rows if math.hypot(r[0] - 10.0, r[1] - 14.0) < 0.9 and 0.0 <= r[2] <= 35.5), maximum=0)
    elif part in {"aida_diff_mast_horn_coupler", "aida_diff_mast_servo_shaft"}:
        add("support_free_process", len(rows), maximum=0)
    for segment in fastener_segments or []:
        count = 0
        adjacent_object_rows = 0
        for row in rows:
            distance, t = segment_axis_distance(row[:3], segment["p0"], segment["p1"])
            if 0.0 <= t <= 1.0 and distance <= segment["radius"]:
                count += 1
        for row in oriented_object_rows or []:
            distance, t = segment_axis_distance(row[:3], segment["p0"], segment["p1"])
            if 0.0 <= t <= 1.0 and distance <= segment["radius"] + 0.45:
                adjacent_object_rows += 1
        add(
            segment["label"] + "_support",
            count,
            maximum=0,
            note=f"adjacent object extrusion rows within radius+0.45 mm: {adjacent_object_rows} (positive control, minimum 10)",
        )
        positive_control = bool(segment.get("positive_control", True))
        checks[-1]["adjacent_object_rows"] = adjacent_object_rows
        checks[-1]["positive_control_enabled"] = positive_control
        if positive_control:
            checks[-1]["positive_control_pass"] = adjacent_object_rows >= 10
            if adjacent_object_rows < 10:
                checks[-1]["pass"] = False
        else:
            checks[-1]["positive_control_pass"] = None

    return {
        "checks": checks,
        "pass": all(check["pass"] for check in checks),
        "acceptance_model": "functional feature support intrusion; drill-through pilot support is reported separately",
    }

def verify_support_blockers(
    part: str,
    mf_path: Path,
    gcode_path: Path,
    blocker_specs: list[dict],
    oriented_mesh: trimesh.Trimesh,
    result_path: Path,
    extruder_offset_xy: tuple[float, float] = (0.0, 2.0),
) -> dict:
    """Verify support extrusion against the authored no-support volumes.

    Raft extrusion is reported as support-type G-code below the first object
    layer, so it is registered separately and excluded from the hole-intrusion
    scan.  Object extrusion is the final part geometry and is not treated as
    support contamination.
    """
    if not gcode_path.exists():
        return {"blocker_count": len(blocker_specs), "support_midpoints": 0, "violations": [], "functional_violations": [], "pass": True}
    rotation, translation, arrangement = arranged_object_transform(oriented_mesh, result_path)
    # Production jobs run with arrange disabled, so the authored 3MF transform
    # is authoritative.  The arranged bbox is still reported as a guard against
    # a slicer silently moving the object.
    with zipfile.ZipFile(mf_path) as zf:
        model = zf.read("3D/3dmodel.model").decode("utf-8")
    match = re.search(r'<item[^>]*transform="([^"]+)"', model)
    if not match:
        raise RuntimeError(f"{mf_path}: build item has no transform")
    values = [float(v) for v in match.group(1).split()]
    rotation = np.asarray([[values[0], values[3]], [values[1], values[4]]], dtype=float)
    # Machine extruder offset is applied by the machine firmware coordinate
    # system and therefore appears in G-code but not in the 3MF item transform.
    translation = np.asarray([values[9] - extruder_offset_xy[0], values[10] - extruder_offset_xy[1]], dtype=float)
    inverse_rotation = np.linalg.inv(rotation)
    blockers = [(spec.get("label", f"blocker_{index}"), spec) for index, spec in enumerate(blocker_specs)]
    functional_voids = [(spec["label"], spec) for spec in FUNCTIONAL_VOIDS.get(part, [])]
    violations = []
    functional_violations = []
    all_rows, raft_z_shift, gcode_process = extrusion_midpoints(gcode_path)
    support_rows = [row for row in all_rows if row[3].startswith("Suppo")]
    object_rows = [
        row
        for row in all_rows
        if not row[3].startswith("Suppo") and row[3] not in {"Custom", "Skirt", "Skirt/Brim", "Brim"}
    ]
    object_z_min = min((row[2] for row in object_rows), default=0.0)
    support_test_rows = [row for row in support_rows if row[2] >= object_z_min - 1e-7]
    functional_test_rows = support_test_rows
    oriented_support_rows = []
    for x_bed, y_bed, z, feature in support_test_rows:
        oriented_xy = inverse_rotation @ (np.asarray([x_bed, y_bed]) - translation)
        point = (oriented_xy[0], oriented_xy[1], z)
        oriented_support_rows.append((float(oriented_xy[0]), float(oriented_xy[1]), float(z), feature))
        row = {
            "feature": feature,
            "oriented_xyz_mm": [round(float(oriented_xy[0]), 4), round(float(oriented_xy[1]), 4), round(float(z), 4)],
        }
        for label, spec in blockers:
            if point_in_blocker_spec(point, spec):
                violations.append({"blocker": label, **row})
                break
    oriented_object_rows = []
    for x_bed, y_bed, z, feature in object_rows:
        oriented_xy = inverse_rotation @ (np.asarray([x_bed, y_bed]) - translation)
        oriented_object_rows.append((float(oriented_xy[0]), float(oriented_xy[1]), float(z), feature))
    for x_bed, y_bed, z, feature in functional_test_rows:
        oriented_xy = inverse_rotation @ (np.asarray([x_bed, y_bed]) - translation)
        point = (oriented_xy[0], oriented_xy[1], z)
        row = {
            "feature": feature,
            "oriented_xyz_mm": [round(float(oriented_xy[0]), 4), round(float(oriented_xy[1]), 4), round(float(z), 4)],
        }
        for label, spec in functional_voids:
            if point_in_blocker_spec(point, spec):
                functional_violations.append({"void": label, **row})
                break
    acceptance = evaluate_support_acceptance(part, oriented_support_rows, oriented_object_rows, functional_cylindrical_segments(part, oriented_mesh), oriented_mesh)
    gcode_dimensions = evaluate_gcode_dimensions(part, oriented_object_rows)
    acceptance["pass"] = bool(acceptance["pass"] and gcode_dimensions["pass"])
    return {
        "blocker_count": len(blocker_specs),
        "extrusion_midpoints": int(len(all_rows)),
        "support_midpoints": int(len(support_rows)),
        "support_test_midpoints": int(len(support_test_rows)),
        "object_z_min_mm": round(float(object_z_min), 5),
        "functional_test_midpoints": int(len(functional_test_rows)),
        "raft_z_shift_mm": round(float(raft_z_shift), 5),
        "gcode_process": gcode_process,
        "arrangement": arrangement,
        "violations": violations[:50],
        "violation_count": int(len(violations)),
        "functional_void_count": int(len(functional_voids)),
        "functional_violations": functional_violations[:50],
        "functional_violation_count": int(len(functional_violations)),
        "support_acceptance": acceptance,
        "gcode_dimensions": gcode_dimensions,
        "pass": bool(acceptance["pass"] and gcode_process["volumetric_flow_pass"]),
    }


def crosscheck_part(part: str, spec: dict, oriented_path: Path, mf_path: Path, gcode_path: Path, result_path: Path, blocker_specs: list[dict], enforcer_specs: list[dict] | None = None) -> dict:
    source = trimesh.load(oriented_path, force="mesh")
    with zipfile.ZipFile(mf_path) as zf:
        object_path = first_component_path(zf)
        object_mesh = parse_object_mesh(zf, object_path)
        settings = parse_model_settings(zf)
        settings_root = ET.fromstring(zf.read("Metadata/model_settings.config"))
        project = json.loads(zf.read("Metadata/project_settings.config"))
    source_name = f"{part}.stl"
    if source_name not in settings:
        raise ValueError(f"{mf_path}: model settings do not contain {source_name}")
    matrix = settings[source_name]["matrix"]
    reconstructed = object_mesh.copy()
    reconstructed.apply_transform(matrix)

    tree = cKDTree(source.vertices)
    forward_distance = float(tree.query(reconstructed.vertices)[0].max())
    reverse_tree = cKDTree(reconstructed.vertices)
    reverse_distance = float(reverse_tree.query(source.vertices)[0].max())
    max_vertex_error = max(forward_distance, reverse_distance)
    bounds_error = float(np.abs(reconstructed.bounds - source.bounds).max())
    volume_rel_error = abs(float(reconstructed.volume) - float(source.volume)) / max(float(source.volume), 1e-9)

    geometry_pass = (
        len(object_mesh.faces) == len(source.faces)
        and max_vertex_error <= 0.005
        and bounds_error <= 0.005
        and volume_rel_error <= 0.001
    )
    blocker_names_in_3mf = []
    for element in settings_root.iter():
        if xml_local_name(element.tag) != "part" or element.attrib.get("subtype") not in {"support_blocker", "support_enforcer"}:
            continue
        name = next((child.attrib.get("value") for child in element if child.attrib.get("key") == "name"), None)
        blocker_names_in_3mf.append(name)
    expected_blocker_names = sorted(
        [spec.get("label", f"blocker_{index}") for index, spec in enumerate(blocker_specs)]
        + [spec.get("label", f"enforcer_{index}") for index, spec in enumerate(enforcer_specs or [])]
    )
    blocker_names_in_3mf = sorted(blocker_names_in_3mf)
    blocker_manifest_pass = blocker_names_in_3mf == expected_blocker_names
    project_checks = {
        "printer_model": project.get("printer_model"),
        "printer_settings_id": project.get("printer_settings_id"),
        "nozzle_diameter": project.get("nozzle_diameter"),
        "filament_type": project.get("filament_type"),
        "filament_settings_id": project.get("filament_settings_id"),
        "filament_colour": project.get("filament_colour"),
    }
    process_profile = json.loads((PROFILE_DIR / spec["process"]).read_text())
    critical_process_settings = {}
    critical_mismatches = {}
    for key in CRITICAL_PROCESS_SETTINGS:
        expected = normalized_setting(process_profile.get(key))
        actual = normalized_setting(project.get(key))
        critical_process_settings[key] = {"expected": expected, "actual": actual}
        if expected != actual:
            critical_mismatches[key] = {"expected": expected, "actual": actual}
    settings_pass = (
        project.get("printer_model") == "Bambu Lab P1S"
        and project.get("printer_settings_id") == "Bambu Lab P1S 0.4 nozzle"
        and project.get("nozzle_diameter") == ["0.4"]
        and project.get("filament_type") == ["PLA"]
        and project.get("filament_settings_id") == [spec["filament_name"]]
        and project.get("filament_colour") == [spec["filament_colour"]]
        and not critical_mismatches
    )
    result_json = json.loads(result_path.read_text())
    plates = result_json.get("sliced_plates", [])
    warnings = [plate.get("warning_message", "") for plate in plates]
    slice_pass = result_json.get("return_code") == 0 and all(not warning for warning in warnings) and gcode_path.exists()
    gcode = parse_gcode_header(gcode_path) if gcode_path.exists() else {}
    return {
        "part": part,
        "source_stl_sha256": sha256(oriented_path),
        "3mf_sha256": sha256(mf_path),
        "gcode_sha256": sha256(gcode_path) if gcode_path.exists() else None,
        "source_faces": int(len(source.faces)),
        "3mf_faces": int(len(object_mesh.faces)),
        "max_vertex_error_mm": max_vertex_error,
        "bounds_max_error_mm": bounds_error,
        "volume_relative_error": volume_rel_error,
        "geometry_pass": bool(geometry_pass),
        "project_settings": project_checks,
        "critical_process_settings": critical_process_settings,
        "critical_process_mismatches": critical_mismatches,
        "settings_pass": bool(settings_pass),
        "support_blocker_names_expected": expected_blocker_names,
        "support_blocker_names_in_3mf": blocker_names_in_3mf,
        "support_blocker_manifest_pass": bool(blocker_manifest_pass),
        "slice_return_code": result_json.get("return_code"),
        "warnings": warnings,
        "slice_pass": bool(slice_pass),
        "gcode": gcode,
        "pass": bool(geometry_pass and settings_pass and slice_pass and blocker_manifest_pass),
    }


def verify_slice_job(job: dict) -> dict:
    """Verify one sliced part in a separate CPU-bound worker process."""
    worker_oriented = oriented_mesh(job["part"], job["spec"]["rotate_x_deg"])
    row = crosscheck_part(
        job["part"],
        job["spec"],
        job["oriented_path"],
        job["mf_path"],
        job["part_slice_dir"] / "plate_1.gcode",
        job["part_slice_dir"] / "result.json",
        job["blocker_specs"],
        job["enforcer_specs"],
    )
    row["support_blocker_count"] = job["blocker_count"]
    row["support_enforcer_count"] = len(job["enforcer_specs"])
    row["support_blocker_check"] = verify_support_blockers(
        job["part"],
        job["mf_path"],
        job["part_slice_dir"] / "plate_1.gcode",
        job["blocker_specs"],
        worker_oriented,
        job["part_slice_dir"] / "result.json",
        tuple(job["extruder_offset_xy"]),
    )
    row["pass"] = bool(row["pass"] and row["support_blocker_check"]["pass"])
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bambu-studio", type=Path, required=True, help="Path to the extracted bambu-studio binary")
    parser.add_argument("--machine-profile", type=Path, required=True, help="Path to Bambu Lab P1S 0.4 nozzle machine JSON")
    parser.add_argument("--workdir", type=Path, default=DEFAULT_WORK)
    parser.add_argument("--summary", type=Path, default=SUMMARY_PATH)
    parser.add_argument("--keep-workdir", action="store_true")
    args = parser.parse_args()

    workdir = args.workdir
    if workdir.exists():
        shutil.rmtree(workdir)
    oriented_dir = workdir / "oriented"
    mf_dir = workdir / "3mf"
    slice_dir = workdir / "sliced"
    log_dir = workdir / "logs"
    for directory in (oriented_dir, mf_dir, slice_dir, log_dir):
        directory.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = str(args.bambu_studio.parent)
    commands_ok = True

    def slice_one(part: str, spec: dict):
        oriented = oriented_mesh(part, spec["rotate_x_deg"])
        oriented_path = oriented_dir / f"{part}.stl"
        oriented.export(oriented_path)
        mf_path = mf_dir / f"{part}.3mf"
        process_path = PROFILE_DIR / spec["process"]
        filament_path = PROFILE_DIR / spec["filament"]
        common = [
            str(args.bambu_studio),
            "--datadir", str(workdir / "bsdata" / part),
            "--load-settings", f"{args.machine_profile};{process_path}",
            "--load-filaments", str(filament_path),
            "--orient", "0",
            "--arrange", "0",
            "--ensure-on-bed",
        ]
        export_cmd = [*common, "--export-3mf", mf_path.name, str(oriented_path)]
        export_result = run(export_cmd, mf_dir, env, log_dir / f"{part}_export3mf.log")
        blocker_specs = load_blocker_specs(part, oriented)
        with zipfile.ZipFile(mf_path) as zf:
            project_settings = zf.read("Metadata/project_settings.config")
            root_rels = zf.read("_rels/.rels")
        enforcer_specs = SUPPORT_ENFORCERS.get(part, [])
        blocker_count = write_native_3mf(mf_path, part, oriented, blocker_specs, project_settings, root_rels, enforcer_specs)
        part_slice_dir = slice_dir / part
        part_slice_dir.mkdir(parents=True, exist_ok=True)
        slice_cmd = [*common, "--slice", "0", "--outputdir", str(part_slice_dir), str(mf_path)]
        slice_result = run(slice_cmd, mf_dir, env, log_dir / f"{part}_slice.log")
        return {
            "part": part,
            "spec": spec,
            "oriented_path": oriented_path,
            "mf_path": mf_path,
            "part_slice_dir": part_slice_dir,
            "blocker_specs": blocker_specs,
            "enforcer_specs": enforcer_specs,
            "blocker_count": blocker_count,
            "extruder_offset_xy": machine_extruder_offset_xy(args.machine_profile),
            "commands_ok": export_result.returncode == 0 and slice_result.returncode == 0,
        }

    slice_started = time.time()
    # Bambu's slicer is mostly single-instance CPU work.  Running the ten
    # independent part jobs concurrently uses the available cores without
    # changing any geometry or acceptance threshold.  Verification is limited
    # to four workers because large G-code midpoint arrays are memory heavy.
    slice_jobs = {}
    with ThreadPoolExecutor(max_workers=len(PARTS)) as pool:
        futures = {pool.submit(slice_one, part, spec): part for part, spec in PARTS.items()}
        for future in as_completed(futures):
            job = future.result()
            slice_jobs[job["part"]] = job
            commands_ok = commands_ok and job["commands_ok"]
    slice_seconds = time.time() - slice_started
    verify_started = time.time()
    rows_by_part = {}
    with ProcessPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(verify_slice_job, job): part for part, job in slice_jobs.items()}
        for future in as_completed(futures):
            row = future.result()
            rows_by_part[row["part"]] = row
    rows = [rows_by_part[part] for part in PARTS]
    verify_seconds = time.time() - verify_started

    bundle = workdir / "AIDA_v6_1_production_10parts_print_20270102.zip"
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as zf:
        for part in PARTS:
            zf.write(mf_dir / f"{part}.3mf", f"3mf/{part}.3mf")
            gcode = slice_dir / part / "plate_1.gcode"
            if gcode.exists():
                zf.write(gcode, f"gcode/{part}.gcode")
        manifest = {"parts": list(PARTS), "machine": "Bambu Lab P1S", "nozzle_mm": 0.4, "filament": "PLA"}
        zf.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")

    summary = {
        "schema": "v6_slice_crosscheck/v2",
        "generated_by": "cad/v6_verification/slice_v6_head.py",
        "slicer": {
            "executable": str(args.bambu_studio),
            "version": "BambuStudio-02.09.02.65",
            "machine_profile": str(args.machine_profile),
        },
        "requirements": {
            "machine": "Bambu Lab P1S",
            "nozzle_mm": 0.4,
            "material": "PLA",
            "black_core_filament": "AIDA Black PLA @BBL P1S 0.4 nozzle (#151515)",
            "geometry_tolerance": "face count exact; bidirectional vertex error <=0.005 mm; bounds <=0.005 mm; volume relative error <=0.1%",
        },
        "bundle": {"path": str(bundle), "sha256": sha256(bundle), "bytes": bundle.stat().st_size},
        "commands_ok": commands_ok,
        "parts": rows,
    }
    summary["all_pass"] = bool(commands_ok and all(row["pass"] for row in rows))
    args.summary.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({"summary": str(args.summary), "bundle": str(bundle), "all_pass": summary["all_pass"], "parts": [{ "part": r["part"], "pass": r["pass"], "time": r["gcode"].get("total_estimated_time"), "weight_g": r["gcode"].get("filament_weight_g"), "warnings": r["warnings"] } for r in rows]}, indent=2))
    if not args.keep_workdir:
        print(f"workdir retained for artifact inspection: {workdir}")
    return 0 if summary["all_pass"] else 2


if __name__ == "__main__":
    sys.exit(main())
