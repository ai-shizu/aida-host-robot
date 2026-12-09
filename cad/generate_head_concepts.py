#!/usr/bin/env python3
"""Generate BB-8-inspired cosmetic head concept variants for owner selection.

The functional inner core, electronics layout, magnet coupling and rolling-sphere
interface are unchanged.  This generator varies only the replaceable cosmetic
shell silhouette, trim geometry and paint concept shown in the renders.
"""

from __future__ import annotations

import json
import math
import os
import sys
from dataclasses import dataclass
from pathlib import Path

os.environ.setdefault("PYOPENGL_PLATFORM", "egl")

import cadquery as cq
import numpy as np
import pyrender
import trimesh
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_drive_unit import box, cyl_z, intersection_volume_mm3, union_all  # noqa: E402
from generate_head_parts import (  # noqa: E402
    OUT,
    P,
    RENDERS,
    SPHERE_RADIUS,
    cyl_y,
    cylinder_along_vector,
    cut_for_sphere,
    estimate_cosmetic_shell_mass,
    gmsh_surface_mesh,
    make_cosmetic_shell_whole,
    make_reference_meshes,
    radial_direction,
    radial_point,
)

CONCEPT_OUT = OUT / "concepts"
CONCEPT_RENDERS = RENDERS / "concepts"
CONCEPT_OUT.mkdir(parents=True, exist_ok=True)
CONCEPT_RENDERS.mkdir(parents=True, exist_ok=True)

def fixed_non_shell_mass_g():
    validation_path = OUT / "head_validation.json"
    if not validation_path.exists():
        raise FileNotFoundError("run cad/generate_head_parts.py before generating concepts")
    printed = json.loads(validation_path.read_text(encoding="utf-8"))["printed_mass_estimate_g"]
    return (
        printed["aida_head_core_m15x3"]
        + printed["aida_head_core_rear_cover"]
        + 13.0
        + 5.0
        + 7.5
        + 0.7
        + 7.9
        + 2.5
    )


FIXED_NON_SHELL_MASS_G = fixed_non_shell_mass_g()
MAIN_OPEN_RADIUS = 21.6
CAMERA_OPEN_RADIUS = 4.8


@dataclass(frozen=True)
class AntennaSpec:
    x: float
    y: float
    length: float
    radius: float


@dataclass(frozen=True)
class ConceptSpec:
    key: str
    title: str
    short_label: str
    description: str
    caption: str
    sphere_radius: float
    sphere_center_z: float
    ring_zs: tuple[float, ...]
    paint_style: str
    antennas: tuple[AntennaSpec, ...]
    neck_radius: float = 32.5
    neck_bottom_z: float = -8.0
    neck_top_z: float = -2.0
    cone_top_z: float = 1.0
    dome_base_z: float = 6.0
    wall: float = 1.0


CONCEPTS = (
    ConceptSpec(
        key="canon",
        title="A. 劇中ドーム",
        short_label="A 劇中ドーム",
        description="半球・短円筒・逆円錐の三段構成。2本アンテナと橙リングを本物寄りに配置。",
        caption="三段構成・2本アンテナ・橙リング",
        sphere_radius=45.5,
        sphere_center_z=6.0,
        ring_zs=(8.0, 30.0),
        paint_style="faithful",
        antennas=(AntennaSpec(10.0, 3.0, 22.0, 0.75), AntennaSpec(16.0, 7.0, 13.0, 1.0)),
    ),
    ConceptSpec(
        key="compact",
        title="B. まん丸コンパクト",
        short_label="B コンパクト",
        description="一回り小さく、目の比率を大きく見せる最も愛嬌寄りの案。装飾は最小限。",
        caption="小型ドーム・大きな単眼・最小装飾",
        sphere_radius=44.5,
        sphere_center_z=2.0,
        ring_zs=(7.5, 27.0),
        paint_style="minimal",
        antennas=(AntennaSpec(10.0, 3.0, 17.0, 0.75), AntennaSpec(15.0, 6.0, 10.0, 0.9)),
    ),
    ConceptSpec(
        key="low_wide",
        title="C. ワイド低頭",
        short_label="C ワイド低頭",
        description="扁平な球冠で幅広・低重心に見せる案。太い橙のアイラインを正面に巻く。",
        caption="幅広低頭・太い橙アイライン",
        sphere_radius=50.0,
        sphere_center_z=-2.0,
        ring_zs=(8.0, 24.0),
        paint_style="wide_band",
        antennas=(AntennaSpec(11.0, 4.0, 15.0, 0.75), AntennaSpec(17.0, 8.0, 9.0, 0.9)),
    ),
    ConceptSpec(
        key="sharp_mech",
        title="D. シャープメカ",
        short_label="D シャープメカ",
        description="細高シルエットと灰パネルでメカ感を強めた案。橙は細いピンラインに抑制。",
        caption="細高・灰パネル・細い橙ライン",
        sphere_radius=43.5,
        sphere_center_z=7.0,
        ring_zs=(8.0, 31.0),
        paint_style="technical",
        antennas=(AntennaSpec(9.0, 3.0, 23.0, 0.7), AntennaSpec(14.0, 6.0, 14.0, 0.9)),
    ),
)


def sphere_part(radius, center=(0, 0, 0)):
    return cq.Workplane("XY").sphere(radius).translate(center)


def cone_part(radius_bottom, radius_top, height, z_bottom):
    solid = cq.Solid.makeCone(radius_bottom, radius_top, height)
    return cq.Workplane(obj=solid).translate((0, 0, z_bottom))


def sphere_radius_at_z(radius, center_z, z):
    return math.sqrt(max(0.0, radius * radius - (z - center_z) ** 2))


def band_radius(spec: ConceptSpec, inset=0.0):
    radius = spec.sphere_radius - inset
    return sphere_radius_at_z(radius, spec.sphere_center_z, spec.dome_base_z)


def make_outer_contour(spec: ConceptSpec, inset=0.0, extend_bottom=False):
    radius = spec.sphere_radius - inset
    neck_radius = spec.neck_radius - inset
    base_radius = band_radius(spec, inset)
    neck_bottom = spec.neck_bottom_z - (2.0 if extend_bottom else 0.0)

    dome = sphere_part(radius, (0, 0, spec.sphere_center_z))
    dome = dome.cut(box((150.0, 150.0, 150.0), (0, 0, spec.dome_base_z - 75.0)))

    parts = [dome]
    if spec.dome_base_z > spec.cone_top_z:
        parts.append(
            cyl_z(
                base_radius,
                spec.dome_base_z - spec.cone_top_z,
                (0, 0, (spec.dome_base_z + spec.cone_top_z) / 2.0),
            )
        )
    if spec.cone_top_z > spec.neck_top_z:
        parts.append(
            cone_part(
                neck_radius,
                base_radius,
                spec.cone_top_z - spec.neck_top_z,
                spec.neck_top_z,
            )
        )
    parts.append(
        cyl_z(
            neck_radius,
            spec.neck_top_z - neck_bottom,
            (0, 0, (spec.neck_top_z + neck_bottom) / 2.0),
        )
    )
    return union_all(parts)


def front_surface_y(spec: ConceptSpec, x, z):
    rem = spec.sphere_radius**2 - x * x - (z - spec.sphere_center_z) ** 2
    return -math.sqrt(max(0.0, rem))


def top_surface_z(spec: ConceptSpec, x, y):
    rem = spec.sphere_radius**2 - x * x - y * y
    return spec.sphere_center_z + math.sqrt(max(0.0, rem))


def add_trim_bezel(shell, spec: ConceptSpec, outer_r, inner_r, depth, x, z):
    surface_y = front_surface_y(spec, x, z)
    front_y = surface_y - 0.65
    # Concept shells use a shallow cosmetic bezel.  The functional display and
    # camera remain supported by the inner core; a deep tunnel here only adds
    # mass and creates thin intersections with the curved dome.
    rear_y = min(surface_y + depth - 0.65, surface_y + 5.2, P.face_pod_front_y - 0.6)
    height = rear_y - front_y
    center_y = (front_y + rear_y) / 2.0
    ring = cyl_y(outer_r, height, (x, center_y, z))
    ring = ring.cut(cyl_y(inner_r, height + 1.0, (x, center_y, z)))
    return shell.union(ring)


def make_concept_shell(spec: ConceptSpec):
    if spec.key == "canon":
        # Concept A was selected as the production shell.  Reuse the exact
        # production solid so its concept STL cannot drift from the CAD that
        # will actually be printed; the other concepts remain alternates.
        return make_cosmetic_shell_whole()

    outer = make_outer_contour(spec)
    inner = make_outer_contour(spec, inset=spec.wall, extend_bottom=True)
    shell = outer.cut(inner)
    shell = cut_for_sphere(shell, 1.20)

    shell = add_trim_bezel(
        shell,
        spec,
        23.1,
        MAIN_OPEN_RADIUS,
        12.0,
        P.display_center_x,
        P.display_center_z,
    )
    shell = add_trim_bezel(
        shell,
        spec,
        7.0,
        CAMERA_OPEN_RADIUS,
        11.0,
        P.camera_center_x,
        P.camera_center_z,
    )

    # BB-8's circumferential lines are represented as paint/decals in the
    # concept renderings rather than raised tori.  Keeping them out of the
    # printed shell avoids thin intersections with the eye apertures and keeps
    # the cosmetic skin manufacturable at 1 mm wall thickness.

    shell = shell.cut(
        cyl_y(
            MAIN_OPEN_RADIUS,
            55.0,
            (P.display_center_x, -22.5, P.display_center_z),
        )
    )
    shell = shell.cut(
        cyl_y(
            CAMERA_OPEN_RADIUS,
            55.0,
            (P.camera_center_x, -22.5, P.camera_center_z),
        )
    )

    for antenna in spec.antennas:
        z_surface = top_surface_z(spec, antenna.x, antenna.y)
        boss_height = 3.8
        boss_radius = max(2.1, antenna.radius + 1.25)
        boss_center_z = z_surface + boss_height / 2.0 - 0.75
        shell = shell.union(cyl_z(boss_radius, boss_height, (antenna.x, antenna.y, boss_center_z)))
        shell = shell.cut(
            cyl_z(
                antenna.radius + 0.15,
                boss_height - 0.6,
                (antenna.x, antenna.y, z_surface + boss_height / 2.0 - 0.25),
            )
        )

    for angle in (45, 135, 225, 315):
        center = radial_point(spec.neck_radius - 1.0, angle, -2.0)
        shell = shell.cut(
            cylinder_along_vector(
                P.screw_clearance_m2 / 2.0,
                14.0,
                radial_direction(angle),
                center,
            )
        )
    return shell


def split_concept_shell(shell):
    ysplit = P.cosmetic_split_y
    front_cutter = box((120.0, 90.0, 100.0), (0, ysplit - 45.0, 20.0))
    rear_cutter = box((120.0, 90.0, 100.0), (0, ysplit + 45.0, 20.0))
    return shell.intersect(front_cutter), shell.intersect(rear_cutter)


def export_shape_mesh(shape, stem):
    step_path = CONCEPT_OUT / f"{stem}.step"
    shape.exportStep(str(step_path))
    mesh = gmsh_surface_mesh(step_path, min_size=0.25, max_size=1.4)
    mesh.export(CONCEPT_OUT / f"{stem}.stl")
    return mesh


def export_concept(shell, spec: ConceptSpec):
    stem = f"aida_head_concept_{spec.key}_shell"
    front, rear = split_concept_shell(shell)
    meshes = {}
    for part_name, part in (("front", front), ("rear", rear)):
        shape = part.val() if isinstance(part, cq.Workplane) else part
        meshes[part_name] = export_shape_mesh(shape, f"{stem}_{part_name}")
    combined = trimesh.util.concatenate([meshes["front"], meshes["rear"]])
    return stem, combined, meshes


def load_core_meshes():
    core_path = OUT / "aida_head_core_m15x3.stl"
    cover_path = OUT / "aida_head_core_rear_cover.stl"
    if not core_path.exists() or not cover_path.exists():
        raise FileNotFoundError("run cad/generate_head_parts.py before generating concepts")
    return (
        trimesh.load_mesh(core_path, process=True),
        trimesh.load_mesh(cover_path, process=True),
    )


def reference_info():
    return {
        "display_face_y": P.face_pod_front_y + 0.6,
        "camera_face_y": P.face_pod_front_y + 0.5,
        "pad_positions": [(-18.0, -17.0), (18.0, -17.0), (0.0, 13.0)],
    }


def screw_probe_mesh(spec: ConceptSpec, angle):
    direction = np.array(radial_direction(angle), dtype=float)
    direction /= np.linalg.norm(direction)
    probe = trimesh.creation.cylinder(
        radius=P.screw_clearance_m2 * 0.45,
        height=13.5,
        sections=32,
    )
    probe.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], direction))
    probe.apply_translation(radial_point(spec.neck_radius - 1.0, angle, -2.0))
    return probe


def validate_concept(spec: ConceptSpec, meshes, core_mesh, cover_mesh, references):
    processed = {}
    for part_name, mesh in meshes.items():
        part = mesh.copy()
        part.process()
        processed[part_name] = part

    checks = []
    for part_name, part_mesh in (("core", core_mesh), ("rear_cover", cover_mesh)):
        volumes = [intersection_volume_mm3(shell_part, part_mesh) for shell_part in processed.values()]
        volume = None if any(value is None for value in volumes) else sum(volumes)
        checks.append(
            {
                "part": part_name,
                "intersection_volume_mm3": None if volume is None else round(volume, 3),
                "pass": None if volume is None else volume < 0.5,
            }
        )
    for ref_name, ref_mesh in references:
        volumes = [intersection_volume_mm3(shell_part, ref_mesh) for shell_part in processed.values()]
        volume = None if any(value is None for value in volumes) else sum(volumes)
        checks.append(
            {
                "part": ref_name,
                "intersection_volume_mm3": None if volume is None else round(volume, 3),
                "pass": None if volume is None else volume < 0.5,
            }
        )

    screw_intersection = 0.0
    screw_probe_failed = False
    for shell_part in processed.values():
        for angle in (45, 135, 225, 315):
            volume = intersection_volume_mm3(shell_part, screw_probe_mesh(spec, angle))
            if volume is None:
                screw_probe_failed = True
            else:
                screw_intersection += volume
    checks.append(
        {
            "part": "m2_screw_clearance",
            "intersection_volume_mm3": None if screw_probe_failed else round(screw_intersection, 3),
            "pass": None if screw_probe_failed else screw_intersection < 0.5,
        }
    )

    watertight_parts = {part_name: bool(part.is_watertight) for part_name, part in processed.items()}
    all_watertight = all(watertight_parts.values())
    volume_mm3 = sum(float(part.volume) for part in processed.values()) if all_watertight else None
    shell_mass = estimate_cosmetic_shell_mass(volume_mm3 or 0.0)
    total_mass = FIXED_NON_SHELL_MASS_G + shell_mass
    vertices = np.vstack([part.vertices for part in processed.values()])
    bounds = np.array([vertices.min(axis=0), vertices.max(axis=0)])
    return {
        "title": spec.title,
        "description": spec.description,
        "production_printable": spec.key == "canon",
        "archive_only": spec.key != "canon",
        "stl_watertight": all_watertight,
        "part_stl_watertight": watertight_parts,
        "shell_volume_mm3": None if volume_mm3 is None else round(volume_mm3, 1),
        "shell_mass_estimate_g": round(shell_mass, 2),
        "total_head_mass_estimate_g": round(total_mass, 2),
        "mass_target_pass": total_mass <= 60.0,
        "bounds_mm": {
            "x": [round(float(bounds[0, 0]), 2), round(float(bounds[1, 0]), 2)],
            "y": [round(float(bounds[0, 1]), 2), round(float(bounds[1, 1]), 2)],
            "z": [round(float(bounds[0, 2]), 2), round(float(bounds[1, 2]), 2)],
        },
        "interference": checks,
        "pass": bool(
            all_watertight
            and total_mass <= 60.0
            and all(row["pass"] is True for row in checks)
        ),
    }


def paint_colors(mesh, spec: ConceptSpec):
    centers = mesh.triangles_center
    colors = np.tile(np.array([244, 242, 233, 255], dtype=np.uint8), (len(centers), 1))
    orange = np.array([224, 104, 31, 255], dtype=np.uint8)
    deep_orange = np.array([195, 82, 24, 255], dtype=np.uint8)
    gray = np.array([139, 146, 148, 255], dtype=np.uint8)

    x = centers[:, 0]
    y = centers[:, 1]
    z = centers[:, 2]
    azimuth = np.degrees(np.arctan2(x, -y))
    abs_az = np.abs(azimuth)
    if spec.paint_style == "faithful":
        mask = (z >= 11.0) & (z <= 20.0) & (abs_az >= 48.0) & (abs_az <= 122.0)
        colors[mask] = orange
        mask = (z >= 13.0) & (z <= 24.0) & (abs_az >= 125.0)
        colors[mask] = gray
    elif spec.paint_style == "minimal":
        mask = (z >= 12.0) & (z <= 18.0) & (abs_az >= 72.0) & (abs_az <= 112.0)
        colors[mask] = gray
    elif spec.paint_style == "wide_band":
        mask = (z >= 14.0) & (z <= 19.4) & (abs_az <= 88.0)
        colors[mask] = orange
        mask = (z >= 10.0) & (z <= 21.0) & (abs_az >= 92.0) & (abs_az <= 145.0)
        colors[mask] = orange
    elif spec.paint_style == "technical":
        mask = (z >= 10.0) & (z <= 25.0) & (abs_az >= 38.0) & (abs_az <= 126.0)
        colors[mask] = gray
        mask = (z >= 25.0) & (z <= 35.0) & (abs_az >= 125.0)
        colors[mask] = gray

    return colors


def domed_lens_mesh(radius, depth_scale, center):
    mesh = trimesh.creation.uv_sphere(radius=radius, count=(64, 32))
    mesh.vertices[:, 1] *= depth_scale
    mesh.apply_translation(center)
    return mesh


def make_lens_meshes(spec: ConceptSpec):
    main_radius = 19.0
    main_depth_scale = 0.20
    main_y = front_surface_y(spec, P.display_center_x, P.display_center_z) - 2.10
    cam_y = front_surface_y(spec, P.camera_center_x, P.camera_center_z) - 1.15
    main = domed_lens_mesh(
        main_radius,
        main_depth_scale,
        (P.display_center_x, main_y, P.display_center_z),
    )
    camera = domed_lens_mesh(
        4.15,
        0.24,
        (P.camera_center_x, cam_y, P.camera_center_z),
    )
    iris = trimesh.creation.torus(major_radius=7.6, minor_radius=0.24, major_sections=64, minor_sections=8)
    iris.apply_transform(trimesh.transformations.rotation_matrix(math.radians(90), [1, 0, 0]))
    iris_y = main_y - main_radius * main_depth_scale - 0.08
    iris.apply_translation((P.display_center_x, iris_y, P.display_center_z))
    return main, camera, iris


def ring_y_mesh(inner_radius, outer_radius, depth, center, sections=128):
    cx, cy, cz = center
    vertices = []
    for y in (cy - depth / 2.0, cy + depth / 2.0):
        for radius in (outer_radius, inner_radius):
            for i in range(sections):
                angle = 2.0 * math.pi * i / sections
                vertices.append((cx + radius * math.cos(angle), y, cz + radius * math.sin(angle)))

    def idx(layer, ring, i):
        return layer * 2 * sections + ring * sections + (i % sections)

    faces = []
    for i in range(sections):
        j = (i + 1) % sections
        faces.extend([
            (idx(0, 0, i), idx(1, 0, i), idx(1, 0, j)),
            (idx(0, 0, i), idx(1, 0, j), idx(0, 0, j)),
            (idx(0, 1, i), idx(1, 1, j), idx(1, 1, i)),
            (idx(0, 1, i), idx(0, 1, j), idx(1, 1, j)),
            (idx(0, 0, i), idx(0, 0, j), idx(0, 1, j)),
            (idx(0, 0, i), idx(0, 1, j), idx(0, 1, i)),
            (idx(1, 0, i), idx(1, 1, i), idx(1, 1, j)),
            (idx(1, 0, i), idx(1, 1, j), idx(1, 0, j)),
        ])
    return trimesh.Trimesh(vertices=np.asarray(vertices), faces=np.asarray(faces), process=False)


def contour_radius_at_z(spec: ConceptSpec, z, outset=0.0):
    base_radius = band_radius(spec)
    if z >= spec.dome_base_z:
        radius = sphere_radius_at_z(spec.sphere_radius, spec.sphere_center_z, z)
    elif z >= spec.cone_top_z:
        radius = base_radius
    elif z >= spec.neck_top_z:
        fraction = (z - spec.neck_top_z) / max(1e-6, spec.cone_top_z - spec.neck_top_z)
        radius = spec.neck_radius + (base_radius - spec.neck_radius) * fraction
    else:
        radius = spec.neck_radius
    return radius + outset


def axisymmetric_band_mesh(spec: ConceptSpec, z_low, z_high, outset=0.30, sections=128):
    z_steps = max(2, min(12, int((z_high - z_low) * 4.0) + 1))
    zs = np.linspace(z_low, z_high, z_steps)
    vertices = []
    for z in zs:
        radius = contour_radius_at_z(spec, float(z), outset)
        for i in range(sections):
            angle = 2.0 * math.pi * i / sections
            vertices.append((radius * math.cos(angle), radius * math.sin(angle), float(z)))
    faces = []
    for row in range(z_steps - 1):
        for i in range(sections):
            j = (i + 1) % sections
            a = row * sections + i
            b = row * sections + j
            c = (row + 1) * sections + j
            d = (row + 1) * sections + i
            faces.extend([(a, c, b), (a, d, c)])
    return trimesh.Trimesh(vertices=np.asarray(vertices), faces=np.asarray(faces), process=False)


def make_paint_band_meshes(spec: ConceptSpec):
    bands = []
    if spec.paint_style == "faithful":
        bands.extend([
            (axisymmetric_band_mesh(spec, 5.7, 9.5), "orange"),
            (axisymmetric_band_mesh(spec, 29.3, 30.8), "deep"),
        ])
    elif spec.paint_style == "minimal":
        bands.extend([
            (axisymmetric_band_mesh(spec, 6.2, 7.8), "orange"),
            (axisymmetric_band_mesh(spec, 26.4, 27.5), "orange"),
        ])
    elif spec.paint_style == "wide_band":
        bands.append((axisymmetric_band_mesh(spec, 5.8, 9.4), "gray"))
    elif spec.paint_style == "technical":
        bands.extend([
            (axisymmetric_band_mesh(spec, 6.5, 7.4), "deep"),
            (axisymmetric_band_mesh(spec, 30.4, 31.3), "deep"),
        ])
    return bands


def make_trim_render_meshes(spec: ConceptSpec):
    main_y = front_surface_y(spec, P.display_center_x, P.display_center_z) - 1.00
    cam_y = front_surface_y(spec, P.camera_center_x, P.camera_center_z) - 0.65
    dark = [
        ring_y_mesh(21.2, 23.2, 1.5, (P.display_center_x, main_y, P.display_center_z)),
        ring_y_mesh(4.7, 7.2, 1.4, (P.camera_center_x, cam_y, P.camera_center_z)),
    ]
    accent = []
    if spec.paint_style in {"faithful", "minimal"}:
        accent.append(
            ring_y_mesh(23.1, 24.0, 0.9, (P.display_center_x, main_y + 0.20, P.display_center_z), sections=128)
        )
    for z in spec.ring_zs:
        if z < spec.dome_base_z:
            ring_radius = band_radius(spec) - 0.05
        else:
            ring_radius = sphere_radius_at_z(spec.sphere_radius, spec.sphere_center_z, z) - 0.05
        if ring_radius > 1.0:
            ring = trimesh.creation.torus(major_radius=ring_radius, minor_radius=0.32, major_sections=128, minor_sections=10)
            ring.apply_translation((0, 0, z))
            accent.append(ring)
    return dark, accent


def make_antenna_meshes(spec: ConceptSpec):
    meshes = []
    for antenna in spec.antennas:
        z0 = top_surface_z(spec, antenna.x, antenna.y) + 1.8
        rod = trimesh.creation.cylinder(
            radius=antenna.radius,
            height=antenna.length,
            sections=20,
        )
        rod.apply_translation((antenna.x, antenna.y, z0 + antenna.length / 2.0))
        meshes.append(rod)
        cap = trimesh.creation.cylinder(radius=antenna.radius * 1.25, height=1.4, sections=20)
        cap.apply_translation((antenna.x, antenna.y, z0 + antenna.length + 0.4))
        meshes.append(cap)
    return meshes


def look_at(eye, target, up=(0, 0, 1)):
    eye = np.asarray(eye, dtype=float)
    target = np.asarray(target, dtype=float)
    up = np.asarray(up, dtype=float)
    forward = target - eye
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, up)
    right /= np.linalg.norm(right)
    true_up = np.cross(right, forward)
    pose = np.eye(4)
    pose[:3, 0] = right
    pose[:3, 1] = true_up
    pose[:3, 2] = -forward
    pose[:3, 3] = eye
    return pose


def add_light(scene, intensity, eye):
    light = pyrender.DirectionalLight(color=np.ones(3), intensity=intensity)
    scene.add(light, pose=look_at(eye, (0, 0, 15.0)))


def render_concept(spec: ConceptSpec, shell_mesh, view):
    scene = pyrender.Scene(bg_color=np.array([250, 250, 247, 255]), ambient_light=np.array([0.34, 0.34, 0.34]))
    colored_shell = shell_mesh.copy()
    face_colors = paint_colors(colored_shell, spec)
    vertex_colors = np.zeros((len(colored_shell.vertices), 4), dtype=np.float64)
    vertex_counts = np.zeros(len(colored_shell.vertices), dtype=np.float64)
    for corner in range(3):
        np.add.at(vertex_colors, colored_shell.faces[:, corner], face_colors)
        np.add.at(vertex_counts, colored_shell.faces[:, corner], 1.0)
    vertex_colors /= np.maximum(vertex_counts[:, None], 1.0)
    colored_shell.visual.vertex_colors = vertex_colors.astype(np.uint8)
    scene.add(pyrender.Mesh.from_trimesh(colored_shell, smooth=True))

    lens_material = pyrender.MetallicRoughnessMaterial(
        baseColorFactor=(0.004, 0.007, 0.009, 1.0),
        metallicFactor=0.28,
        roughnessFactor=0.12,
    )
    dark_material = pyrender.MetallicRoughnessMaterial(
        baseColorFactor=(0.08, 0.085, 0.09, 1.0),
        metallicFactor=0.35,
        roughnessFactor=0.35,
        doubleSided=True,
    )
    trim_material = pyrender.MetallicRoughnessMaterial(
        baseColorFactor=(0.24, 0.26, 0.27, 1.0),
        metallicFactor=0.15,
        roughnessFactor=0.42,
        doubleSided=True,
    )
    accent_material = pyrender.MetallicRoughnessMaterial(
        baseColorFactor=(0.88, 0.39, 0.09, 1.0),
        metallicFactor=0.0,
        roughnessFactor=0.52,
        doubleSided=True,
    )
    for mesh in make_lens_meshes(spec):
        scene.add(pyrender.Mesh.from_trimesh(mesh, material=lens_material, smooth=True))
    dark_trim, accent_trim = make_trim_render_meshes(spec)
    for mesh in dark_trim:
        scene.add(pyrender.Mesh.from_trimesh(mesh, material=trim_material, smooth=True))
    for mesh in accent_trim:
        scene.add(pyrender.Mesh.from_trimesh(mesh, material=accent_material, smooth=True))
    paint_materials = {
        "orange": accent_material,
        "deep": pyrender.MetallicRoughnessMaterial(
            baseColorFactor=(0.72, 0.25, 0.055, 1.0),
            metallicFactor=0.0,
            roughnessFactor=0.55,
            doubleSided=True,
        ),
        "gray": trim_material,
    }
    for mesh, color_key in make_paint_band_meshes(spec):
        scene.add(pyrender.Mesh.from_trimesh(mesh, material=paint_materials[color_key], smooth=True))
    for mesh in make_antenna_meshes(spec):
        scene.add(pyrender.Mesh.from_trimesh(mesh, material=dark_material, smooth=True))

    sphere_mesh = trimesh.creation.icosphere(subdivisions=4, radius=SPHERE_RADIUS)
    sphere_mesh.apply_translation((0, 0, -SPHERE_RADIUS))
    sphere_material = pyrender.MetallicRoughnessMaterial(
        baseColorFactor=(0.74, 0.87, 0.94, 0.24),
        metallicFactor=0.0,
        roughnessFactor=0.18,
        alphaMode="BLEND",
    )
    scene.add(pyrender.Mesh.from_trimesh(sphere_mesh, material=sphere_material, smooth=True))

    add_light(scene, 3.8, (-90, -130, 120))
    add_light(scene, 1.8, (100, -80, 55))
    add_light(scene, 1.2, (0, 100, 110))

    if view == "front":
        eye = (0, -220, 23)
        target = (-2, 0, 18)
    elif view == "side":
        eye = (210, -10, 25)
        target = (0, 0, 18)
    else:
        eye = (-88, -224, 52)
        target = (0, -2, 17)
    camera = pyrender.PerspectiveCamera(yfov=np.radians(32))
    scene.add(camera, pose=look_at(eye, target))

    renderer = pyrender.OffscreenRenderer(900, 900)
    try:
        color, _ = renderer.render(scene, flags=pyrender.RenderFlags.RGBA)
    finally:
        renderer.delete()
    path = CONCEPT_RENDERS / f"aida_head_concept_{spec.key}_{view}.png"
    Image.fromarray(color).save(path)
    return path


def crop_square(path):
    img = Image.open(path).convert("RGB")
    bbox = img.getbbox()
    if bbox:
        img = img.crop(bbox)
    side = min(img.size)
    left = (img.width - side) // 2
    top = (img.height - side) // 2
    return img.crop((left, top, left + side, top + side))


def load_font(size, bold=False):
    name = "NotoSansCJKjp-Bold.otf" if bold else "NotoSansCJKjp-Regular.otf"
    path = Path(__file__).resolve().parent.parent / "fonts" / name
    return ImageFont.truetype(str(path), size)


def compose_comparison(render_paths, validation):
    tile = 560
    pad = 40
    gap = 24
    label_h = 58
    title_h = 48
    width = pad * 2 + tile * 2 + gap
    height = pad + title_h + (label_h + tile) * 2 + gap + pad
    sheet = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(sheet)
    title_font = load_font(24, bold=True)
    label_font = load_font(18, bold=True)
    caption_font = load_font(14)
    draw.text((pad, pad), "AIDA 頭部外装: 本番Aと代替案（既存コア・50〜60g制約）", fill="black", font=title_font)

    for idx, spec in enumerate(CONCEPTS):
        row = idx // 2
        col = idx % 2
        x0 = pad + col * (tile + gap)
        y0 = pad + title_h + row * (label_h + tile + gap)
        mass = validation["concepts"][spec.key]["total_head_mass_estimate_g"]
        label = spec.short_label + ("（本番）" if spec.key == "canon" else "（代替案）")
        draw.text((x0, y0), label, fill="black", font=label_font)
        draw.text((x0, y0 + 25), f"総量想定 {mass:.1f}g / {spec.caption}", fill="#666666", font=caption_font)
        img = crop_square(render_paths[spec.key]).resize((tile, tile), Image.Resampling.LANCZOS)
        y_img = y0 + label_h
        sheet.paste(img, (x0, y_img))
        draw.rectangle((x0, y_img, x0 + tile - 1, y_img + tile - 1), outline=(0, 0, 0), width=1)

    path = CONCEPT_RENDERS / "aida_head_concept_comparison.png"
    sheet.save(path)
    return path


def main():
    core_mesh, cover_mesh = load_core_meshes()
    references = make_reference_meshes(reference_info())
    validation = {
        "production_concept": "canon",
        "archive_note": "B/C/D are pre-selection visual archives and are not printable on the final microphone-duct core.",
        "fixed_non_shell_mass_estimate_g": round(FIXED_NON_SHELL_MASS_G, 2),
        "mass_target_g": [50.0, 60.0],
        "interface": {
            "display_center_xz": [P.display_center_x, P.display_center_z],
            "camera_center_xz": [P.camera_center_x, P.camera_center_z],
            "main_open_radius": MAIN_OPEN_RADIUS,
            "camera_open_radius": CAMERA_OPEN_RADIUS,
            "neck_radius": 32.5,
            "magnet_core": "existing aida_head_core_m15x3; two offset phi15x3 magnets",
        },
        "concepts": {},
    }
    iso_render_paths = {}
    output_rows = {}

    for spec in CONCEPTS:
        shell = make_concept_shell(spec)
        stem, mesh, part_meshes = export_concept(shell, spec)
        validation["concepts"][spec.key] = validate_concept(spec, part_meshes, core_mesh, cover_mesh, references)
        for view in ("iso", "front", "side"):
            render_concept(spec, mesh, view)
        iso_render_paths[spec.key] = CONCEPT_RENDERS / f"aida_head_concept_{spec.key}_iso.png"
        output_rows[spec.key] = {
            "front_step": str(CONCEPT_OUT / f"{stem}_front.step"),
            "front_stl": str(CONCEPT_OUT / f"{stem}_front.stl"),
            "rear_step": str(CONCEPT_OUT / f"{stem}_rear.step"),
            "rear_stl": str(CONCEPT_OUT / f"{stem}_rear.stl"),
            "mass_g": validation["concepts"][spec.key]["total_head_mass_estimate_g"],
            "pass": validation["concepts"][spec.key]["pass"],
        }

    comparison = compose_comparison(iso_render_paths, validation)
    validation_path = CONCEPT_OUT / "head_concept_validation.json"
    validation["comparison_render"] = str(comparison)
    validation_path.write_text(json.dumps(validation, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"outputs": output_rows, "comparison": str(comparison), "validation": str(validation_path)}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
