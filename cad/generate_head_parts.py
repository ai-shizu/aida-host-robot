#!/usr/bin/env python3
"""Parametric CAD generator for AIDA's magnetic head parts.

Units are millimetres.  Head-local coordinates share the drive-unit convention:
the body-sphere centre is at (0, 0, -75), so z=0 is the top centre of the
Ø150 mm acrylic sphere.  +Y is rearward and the face looks towards -Y.

The production head is split into a functional inner core and a two-piece
swappable BB-8-style cosmetic shell.  The core owns magnets, sphere-contact
pads and all electronics.  The cosmetic shell owns only the exterior shape,
the eye/camera trim bezels, panel rings and optional antenna sockets.
"""

from __future__ import annotations

import itertools
import json
import math
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import cadquery as cq
import matplotlib.pyplot as plt
import numpy as np
import trimesh
from matplotlib import font_manager
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate_drive_unit import (  # noqa: E402
    DriveParams,
    box,
    capsule_plate_xy,
    cyl_z,
    intersection_volume_mm3,
    mast_dimensions,
    union_all,
    write_3dm,
)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
RENDERS = ROOT / "renders"
OUT.mkdir(exist_ok=True)
RENDERS.mkdir(exist_ok=True)
font_path = ROOT.parent / "fonts" / "NotoSansCJKjp-Regular.otf"
if font_path.exists():
    font_manager.fontManager.addfont(str(font_path))
    plt.rcParams["font.family"] = "Noto Sans CJK JP"

DRIVE = DriveParams()
SPHERE_RADIUS = DRIVE.sphere_outer_diameter / 2.0
SPHERE_CENTER_Z = -SPHERE_RADIUS


@dataclass(frozen=True)
class HeadParams:
    # Sphere contact and magnetic coupling.
    general_shell_clearance: float = 1.5
    magnet_boss_clearance: float = 0.35
    magnet_edge_clearance: float = 0.35
    pad_land_clearance: float = 0.65
    ptfe_pad_thickness: float = 0.80
    ptfe_pad_diameter: float = 6.50

    # Functional core layout.
    base_radius: float = 30.5
    base_bottom_z: float = -4.0
    base_top_z: float = 4.0
    base_taper_start_z: float = 1.0
    base_taper_top_radius: float = 26.5
    tray_width: float = 44.0
    tray_depth: float = 33.0
    tray_front_y: float = -20.0
    tray_rear_y: float = 13.0
    tray_bottom_z: float = 3.2
    tray_top_z: float = 32.2
    wall: float = 1.4
    rear_cover_thickness: float = 1.2

    # Face layout.  The fixed black main eye is left/high and the camera is
    # right and slightly lower, close to BB-8's asymmetric photoreceptor
    # arrangement.  There is no display pod in the functional core.
    main_eye_center_x: float = -9.0
    main_eye_center_z: float = 24.0
    camera_center_x: float = 20.0
    camera_center_z: float = 22.0
    camera_pod_radius: float = 6.5
    camera_pod_depth: float = 12.0
    camera_pod_front_y: float = -26.0

    # Component envelopes, based on vendor mechanical models/datasheets.
    camera_module_size: float = 8.4
    camera_module_depth: float = 6.5
    battery_size: tuple[float, float, float] = (38.0, 21.0, 6.2)  # DTP502035 plus tolerance/initial-swelling allowance, x/y/z flat
    xiao_sense_size: tuple[float, float, float] = (22.5, 19.0, 8.8)  # x, y, z, flat
    # The XIAO stack is shifted rearward so the expansion-board microphone
    # duct clears the fixed JST-PH breakout at (3,-3,26).  The microphone
    # offset is the Seeed Eagle board position mapped into this head
    # orientation: expansion-board long axis along head Y, with the
    # microphone end toward the rear (+Y).
    xiao_center: tuple[float, float, float] = (3.0, -0.5, 16.0)
    microphone_offset_xy: tuple[float, float] = (0.7, 6.35)
    microphone_duct_inner_radius: float = 1.8
    microphone_duct_outer_radius: float = 2.6
    microphone_duct_shell_gap: float = 0.8
    head_battery_breakout_size: tuple[float, float, float] = (13.5, 10.5, 8.0)
    head_battery_breakout_center: tuple[float, float, float] = (3.0, -3.0, 26.0)
    head_battery_plug_envelope_size: tuple[float, float, float] = (10.0, 7.0, 7.0)

    # Cosmetic shell: hemispherical dome plus neck/flared lower collar.
    cosmetic_outer_radius: float = 45.5
    cosmetic_wall: float = 0.85
    cosmetic_sphere_center_z: float = 6.0
    cosmetic_neck_outer_radius: float = 32.5
    cosmetic_neck_inner_radius: float = 31.5
    cosmetic_neck_bottom_z: float = -8.0
    cosmetic_neck_top_z: float = 0.75
    cosmetic_flare_top_z: float = 3.75
    cosmetic_dome_base_z: float = 6.0
    core_cosmetic_clearance: float = 0.5
    cosmetic_split_y: float = 2.0
    main_bezel_outer_radius: float = 23.1
    main_bezel_inner_radius: float = 21.6
    main_bezel_depth: float = 12.0
    camera_bezel_outer_radius: float = 7.0
    camera_bezel_inner_radius: float = 4.8
    camera_bezel_depth: float = 11.0

    # Fixed black eye insert.  The insert is a separate black printed part
    # retained from the rear of the front cosmetic shell; no LCD is used.
    fixed_eye_radial_clearance: float = 0.22
    fixed_eye_flange_overlap: float = 1.5
    fixed_eye_flange_thickness: float = 1.2
    fixed_eye_foam_gap: float = 0.20
    fixed_eye_dome_radius: float = 15.5
    fixed_eye_cap_sphere_radius: float = 120.0
    fixed_eye_cap_protrusion: float = 0.70

    # Fasteners and print assumptions.
    screw_clearance_m2: float = 2.2
    screw_pilot_m2: float = 1.6
    screw_head_diameter_m2: float = 3.5
    shell_screw_z: float = -2.0
    screw_head_insertion_clearance: float = 0.75
    screw_pilot_m3: float = 2.5
    petg_density_g_cm3: float = 1.24
    effective_print_fill: float = 0.44  # 3 walls + 10-15% sparse infill estimate
    lwpla_expanded_density_g_cm3: float = 0.60  # foamed LW-PLA cosmetic shell


P = HeadParams()


def cyl_y(radius, height, center=(0, 0, 0)):
    return cq.Workplane("XZ").cylinder(height, radius).translate(center)


def sphere(radius, center=(0, 0, 0)):
    return cq.Workplane("XY").sphere(radius).translate(center)


def sphere_cutter(radius):
    return sphere(radius, (0, 0, SPHERE_CENTER_Z))


def cone_z(radius_bottom, radius_top, height, z_bottom=0.0):
    solid = cq.Solid.makeCone(radius_bottom, radius_top, height)
    return cq.Workplane(obj=solid).translate((0, 0, z_bottom))


def torus_z(major_radius, minor_radius, z):
    solid = cq.Solid.makeTorus(major_radius, minor_radius)
    return cq.Workplane(obj=solid).translate((0, 0, z))


def cylinder_along_vector(radius, height, direction, center=(0, 0, 0)):
    vec = np.array(direction, dtype=float)
    vec = vec / np.linalg.norm(vec)
    z = np.array([0.0, 0.0, 1.0])
    axis = np.cross(z, vec)
    n = np.linalg.norm(axis)
    obj = cq.Workplane("XY").cylinder(height, radius)
    if n > 1e-9:
        angle = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(z, vec))))))
        obj = obj.rotate((0, 0, 0), tuple(axis), angle)
    elif vec[2] < 0:
        obj = obj.rotate((0, 0, 0), (1, 0, 0), 180)
    return obj.translate(center)


def microphone_port_center():
    return (
        P.xiao_center[0] + P.microphone_offset_xy[0],
        P.xiao_center[1] + P.microphone_offset_xy[1],
        P.xiao_center[2] + P.xiao_sense_size[2] / 2.0,
    )


def cosmetic_inner_surface_z(x, y):
    inner_radius = P.cosmetic_outer_radius - P.cosmetic_wall
    return P.cosmetic_sphere_center_z + math.sqrt(max(0.0, inner_radius * inner_radius - x * x - y * y))


def microphone_duct_dimensions():
    x, y, port_z = microphone_port_center()
    bottom_z = port_z + 0.4  # foam/gasket thickness below the duct mouth
    top_z = cosmetic_inner_surface_z(x, y) - P.microphone_duct_shell_gap
    return {
        "center_x": x,
        "center_y": y,
        "port_z": port_z,
        "bottom_z": bottom_z,
        "top_z": top_z,
        "height": top_z - bottom_z,
    }


def microphone_hole_pattern():
    x, y, _ = microphone_port_center()
    holes = [(x, y, 0.9)]
    for angle in range(0, 360, 60):
        a = math.radians(angle)
        holes.append((x + 2.0 * math.cos(a), y + 2.0 * math.sin(a), 0.7))
    return holes


def validate_microphone_hole_antenna_clearance():
    antenna_bosses = [((10.0, 3.0), max(2.1, 0.75 + 1.25)), ((16.0, 7.0), max(2.1, 1.0 + 1.25))]
    clearances = []
    for hx, hy, hole_radius in microphone_hole_pattern():
        for (ax, ay), boss_radius in antenna_bosses:
            clearances.append(math.hypot(hx - ax, hy - ay) - boss_radius - hole_radius)
    if min(clearances) < 0.5:
        raise ValueError("microphone holes overlap an antenna boss")


def radial_point(radius, angle_deg, z):
    a = math.radians(angle_deg)
    return (radius * math.cos(a), radius * math.sin(a), z)


def radial_direction(angle_deg):
    a = math.radians(angle_deg)
    return (math.cos(a), math.sin(a), 0.0)


def sphere_surface_z(x, y, radius=SPHERE_RADIUS):
    rr = x * x + y * y
    return math.sqrt(max(0.0, radius * radius - rr)) - radius


def magnet_face_z(magnet_diameter, spacing):
    pocket_radius = magnet_diameter / 2.0 + 0.2
    innermost = max(abs(spacing / 2.0) - pocket_radius, 0.0)
    return sphere_surface_z(innermost, 0.0) + P.magnet_edge_clearance


def cut_for_sphere(part, clearance):
    return part.cut(sphere_cutter(SPHERE_RADIUS + clearance))


def add_magnet_boss_and_pockets(part, magnet_diameter, magnet_thickness, spacing, use_boss=True):
    mast = mast_dimensions(DRIVE, magnet_diameter, magnet_thickness)
    face_z = magnet_face_z(magnet_diameter, spacing)
    if use_boss:
        boss = capsule_plate_xy(
            mast["cap_length"],
            mast["cap_width"],
            8.0,
            (0, 0, 1.8),
        )
        boss = cut_for_sphere(boss, P.magnet_boss_clearance)
        part = part.union(boss)

    pocket_radius = magnet_diameter / 2.0 + 0.2
    pocket_depth = magnet_thickness + 0.3
    # The underside is spherical while the magnet face is flat.  Extend the
    # cylindrical cutter below the lowest sphere-clearance surface at the
    # pocket's outer edge; otherwise a shallow cutter only breaks through at
    # the inner edge and the magnet cannot be inserted.  The upper end remains
    # the correct flat pocket floor at face_z + pocket_depth.
    outermost = spacing / 2.0 + pocket_radius
    mouth_z = sphere_surface_z(outermost, 0.0) + P.magnet_edge_clearance - 0.20
    pocket_top_z = face_z + pocket_depth
    cutter_height = pocket_top_z - mouth_z
    cutter_center_z = (pocket_top_z + mouth_z) / 2.0
    for x in (-spacing / 2.0, spacing / 2.0):
        part = part.cut(cyl_z(pocket_radius, cutter_height, (x, 0, cutter_center_z)))

    centre_gap = face_z - sphere_surface_z(spacing / 2.0, 0.0)
    return part, {
        "spacing": spacing,
        "pocket_radius": pocket_radius,
        "pocket_depth": pocket_depth,
        "magnet_face_z": face_z,
        "centre_external_gap": centre_gap,
        "mast_total_magnetic_gap": mast["magnet_total_magnetic_gap"],
        "estimated_total_magnet_gap": mast["magnet_total_magnetic_gap"] + centre_gap,
    }


def add_contact_pads(part):
    # Three small spherical-contour lands.  Thin adhesive PTFE dots are applied
    # to these lands; the printed land is intentionally below the dot surface.
    positions = [(-18.0, -17.0), (18.0, -17.0), (0.0, 13.0)]
    pads = []
    for x, y in positions:
        pad = cyl_z(P.ptfe_pad_diameter / 2.0, 12.0, (x, y, 0.0))
        pad = cut_for_sphere(pad, P.pad_land_clearance)
        pads.append(pad)
    return part.union(union_all(pads)), positions


def gmsh_surface_mesh(step_path, min_size=0.20, max_size=1.20):
    """Create a conformal surface mesh from a STEP solid with gmsh.

    OCCT's direct STL export triangulates each face independently.  On the
    sphere-trimmed underside that leaves unsewed cracks, so gmsh is used for
    the print STL while the CadQuery STEP remains the exact CAD master.
    """
    import gmsh

    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("part")
        gmsh.model.occ.importShapes(str(step_path))
        gmsh.model.occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMin", min_size)
        gmsh.option.setNumber("Mesh.MeshSizeMax", max_size)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", 48)
        gmsh.model.mesh.generate(2)
        tags, coords, _ = gmsh.model.mesh.getNodes()
        vertices = np.asarray(coords, dtype=float).reshape(-1, 3)
        index = {int(tag): i for i, tag in enumerate(tags)}
        types, _, node_tags = gmsh.model.mesh.getElements(2)
        triangles = []
        for element_type, nodes in zip(types, node_tags, strict=False):
            if element_type != 2:  # triangle
                continue
            tri = np.asarray(nodes, dtype=np.uint64).reshape(-1, 3)
            triangles.append(np.vectorize(index.get)(tri))
        if not triangles:
            raise RuntimeError(f"gmsh produced no surface triangles for {step_path}")
        return trimesh.Trimesh(
            vertices=vertices,
            faces=np.vstack(triangles),
            process=False,
        )
    finally:
        gmsh.finalize()


def export_shape(part, stem: str, outdir=OUT):
    shape = part.val() if isinstance(part, cq.Workplane) else part
    step_path = outdir / f"{stem}.step"
    shape.exportStep(str(step_path))
    mesh = gmsh_surface_mesh(step_path)
    mesh.export(outdir / f"{stem}.stl")
    return shape


def make_dummy_head(magnet_diameter, magnet_thickness):
    mast = mast_dimensions(DRIVE, magnet_diameter, magnet_thickness)
    spacing = mast["spacing"]
    body = cyl_z(28.0, 30.0, (0, 0, 11.0))  # z -4..26
    body = cut_for_sphere(body, 0.60)
    body, magnet_info = add_magnet_boss_and_pockets(
        body, magnet_diameter, magnet_thickness, spacing, use_boss=False
    )

    # Flush-cover ballast cavity.  A central self-tapping M3 boss leaves most of
    # the cylindrical volume free for washers/lead weights while positively
    # retaining the lid during shock/stop tests.
    cavity_radius = 15.0
    cavity_floor_z = 7.0
    cavity_top_z = 23.5
    cavity_depth = cavity_top_z - cavity_floor_z
    body = body.cut(cyl_z(cavity_radius, cavity_depth, (0, 0, (cavity_floor_z + cavity_top_z) / 2.0)))
    body = body.cut(cyl_z(17.8, 2.5, (0, 0, 24.75)))
    boss = cyl_z(3.5, cavity_top_z - cavity_floor_z - 3.0, (0, 0, (cavity_floor_z + cavity_top_z - 3.0) / 2.0))
    body = body.union(boss)
    body = body.cut(cyl_z(P.screw_pilot_m3 / 2.0, 13.0, (0, 0, 15.5)))

    lid_disc = cyl_z(17.55, 2.5, (0, 0, 24.75))
    lid_plug = cyl_z(14.75, 1.2, (0, 0, 22.9))
    lid = lid_disc.union(lid_plug)
    lid = lid.cut(cyl_z(P.screw_clearance_m2 / 2.0 + 0.45, 5.0, (0, 0, 24.75)))

    cavity_volume_mm3 = (
        math.pi * cavity_radius**2 * cavity_depth
        - math.pi * 3.5**2 * (cavity_top_z - cavity_floor_z - 3.0)
    )
    return body, lid, {
        "spacing": spacing,
        "magnet": magnet_info,
        "ballast_cavity": {
            "radius": cavity_radius,
            "usable_depth": cavity_depth,
            "volume_mm3": cavity_volume_mm3,
            "steel_capacity_g": cavity_volume_mm3 * 7.85 / 1000.0,
            "lead_capacity_g": cavity_volume_mm3 * 11.34 / 1000.0,
        },
    }


def make_core_front(magnet_diameter=15.0, magnet_thickness=3.0):
    # The lower cylindrical band carries the shell fastening holes.  Higher up
    # the base tapers inward so the BB-8 collar/flare can close over it without
    # a hard edge interfering at the transition into the dome.
    lower_base = cyl_z(
        P.base_radius,
        P.base_taper_start_z - P.base_bottom_z,
        (0, 0, (P.base_bottom_z + P.base_taper_start_z) / 2.0),
    )
    upper_base = cone_z(
        P.base_radius,
        P.base_taper_top_radius,
        P.base_top_z - P.base_taper_start_z,
        P.base_taper_start_z,
    )
    base = lower_base.union(upper_base)

    tray_h = P.tray_top_z - P.tray_bottom_z
    tray_center_y = (P.tray_front_y + P.tray_rear_y) / 2.0
    tray_center_z = (P.tray_bottom_z + P.tray_top_z) / 2.0
    tray = box((P.tray_width, P.tray_depth, tray_h), (0, tray_center_y, tray_center_z))
    tray = tray.edges("|Y").fillet(2.5)

    camera_center_y = P.camera_pod_front_y + P.camera_pod_depth / 2.0
    camera_pod = cyl_y(
        P.camera_pod_radius,
        P.camera_pod_depth,
        (P.camera_center_x, camera_center_y, P.camera_center_z),
    )

    # Short bridges make the camera pod, tray and circular magnetic base one
    # printable solid without making the whole core a heavy rectangular block.
    # The removed round display leaves the front-left volume empty; the black
    # BB-8 eye is carried by the cosmetic shell instead of this core.
    bridge = box((30.0, 17.0, 8.0), (-1.0, -14.0, 8.0))
    camera_bridge = box((14.0, 12.0, 12.0), (15.0, -15.0, 24.0))
    core = union_all([base, tray, camera_pod, bridge, camera_bridge])

    # Spherical underside, magnet pockets and PTFE-pad lands.
    core = cut_for_sphere(core, P.general_shell_clearance)
    mast = mast_dimensions(DRIVE, magnet_diameter, magnet_thickness)
    core, magnet_info = add_magnet_boss_and_pockets(core, magnet_diameter, magnet_thickness, mast["spacing"], use_boss=True)
    core, pad_positions = add_contact_pads(core)

    # Rear-open electronics cavity in the tray.
    inner_w = P.tray_width - 2.0 * P.wall
    inner_front = P.tray_front_y + P.wall
    # Extend the rear opening cutter well beyond every overlapping solid.
    # Ending it just behind the tray leaves a coincident sliver at the tray/base
    # transition and produces a non-manifold mesh edge.
    cavity_rear = P.tray_rear_y + 30.0
    cavity_depth = cavity_rear - inner_front
    cavity_y = (inner_front + cavity_rear) / 2.0
    cavity_bottom = P.tray_bottom_z + 1.4
    cavity_top = P.tray_top_z - P.wall
    cavity_h = cavity_top - cavity_bottom
    core = core.cut(box((inner_w, cavity_depth, cavity_h), (0, cavity_y, cavity_bottom + cavity_h / 2.0)))

    # Camera module pocket and circular lens aperture.  The Sense camera is
    # used unfolded on its FPC; the main XIAO stack stays inside the tray.
    camera_face_y = P.camera_pod_front_y + 0.5
    cam_pocket_depth = P.camera_module_depth + 0.8
    cam_pocket_center_y = camera_face_y + cam_pocket_depth / 2.0
    core = core.cut(
        box(
            (P.camera_module_size + 0.7, cam_pocket_depth, P.camera_module_size + 0.7),
            (P.camera_center_x, cam_pocket_center_y, P.camera_center_z),
        )
    )
    core = core.cut(
        cyl_y(
            4.0,
            7.0,
            (P.camera_center_x, P.camera_pod_front_y + 1.5, P.camera_center_z),
        )
    )
    # FPC exit relief below the camera module.
    core = core.cut(
        box(
            (5.5, cam_pocket_depth + 2.0, 8.0),
            (P.camera_center_x, cam_pocket_center_y + 0.8, P.camera_center_z - 6.0),
        )
    )

    # XIAO Sense microphone acoustic chimney.  The microphone itself is a
    # top-port MSM261D3526H1CPM on the Sense expansion board.  A foam ring
    # seals the 0.4 mm gap below the duct, while the duct passes through the
    # tray roof and ends just below the cosmetic shell's pinhole grille.
    mic = microphone_duct_dimensions()
    mic_center_z = (mic["bottom_z"] + mic["top_z"]) / 2.0
    mic_h = mic["height"]
    duct = cyl_z(P.microphone_duct_outer_radius, mic_h, (mic["center_x"], mic["center_y"], mic_center_z))
    duct = duct.cut(cyl_z(P.microphone_duct_inner_radius, mic_h + 0.4, (mic["center_x"], mic["center_y"], mic_center_z)))
    core = core.union(duct)
    core = core.cut(
        cyl_z(
            P.microphone_duct_inner_radius,
            mic_h + 0.8,
            (mic["center_x"], mic["center_y"], mic_center_z),
        )
    )

    # Rear cover screw bosses: four M2 self-tapping posts tied into the tray's
    # side/top/bottom walls.  The cover itself is a separate printed part.
    boss_positions = []
    for x in (-18.5, 18.5):
        for z in (14.5, 29.5):
            boss_positions.append((x, z))
            boss = cyl_y(3.1, 5.8, (x, P.tray_rear_y - 4.7, z))
            core = core.union(boss)
            core = core.cut(cyl_y(P.screw_pilot_m2 / 2.0, 6.5, (x, P.tray_rear_y - 4.0, z)))

    # Four radial M2 pilot holes in the circular base for the cosmetic shell's
    # radial screws.  Angles avoid the magnet centreline and the three pads.
    for angle in (45, 135, 225, 315):
        center = radial_point(P.base_radius - 3.2, angle, P.shell_screw_z)
        core = core.cut(cylinder_along_vector(P.screw_pilot_m2 / 2.0, 6.5, radial_direction(angle), center))

    # Reserve the hollow dome volume for the swappable shell.  This trims only
    # the thin outermost slivers of the face pods while leaving the electronics
    # envelopes untouched, and prevents a shell revision from inheriting hidden
    # nominal interference.
    cosmetic_inner_radius = P.cosmetic_outer_radius - P.cosmetic_wall - P.core_cosmetic_clearance
    core = core.intersect(sphere(cosmetic_inner_radius, (0, 0, P.cosmetic_sphere_center_z)))

    return core, {
        "magnet": magnet_info,
        "pad_positions": pad_positions,
        "cover_boss_positions": boss_positions,
        "camera_face_y": camera_face_y,
    }


def make_rear_cover():
    thickness = P.rear_cover_thickness
    width = P.tray_width - 2.0 * P.wall - 0.6
    z0 = P.tray_bottom_z + 1.8
    z1 = P.tray_top_z - P.wall - 0.3
    center_y = P.tray_rear_y - thickness / 2.0
    center_z = (z0 + z1) / 2.0
    cover = box((width, thickness, z1 - z0), (0, center_y, center_z))
    cover = cover.edges("|Y").fillet(2.0)
    for x in (-18.5, 18.5):
        for z in (14.5, 29.5):
            cover = cover.cut(cyl_y(P.screw_clearance_m2 / 2.0, thickness + 1.0, (x, center_y, z)))
    return cover


def shell_surface_y_on_dome(x, z, radius, center_z):
    dz = z - center_z
    rem = radius * radius - x * x - dz * dz
    return -math.sqrt(max(0.0, rem))


def face_bezel_dimensions(x, z, depth):
    surface_y = shell_surface_y_on_dome(
        x,
        z,
        P.cosmetic_outer_radius,
        P.cosmetic_sphere_center_z,
    )
    front_y = surface_y - 0.65
    rear_y = min(surface_y + depth - 0.65, surface_y + 5.2, P.camera_pod_front_y - 0.6)
    return {
        "surface_y": surface_y,
        "front_y": front_y,
        "rear_y": rear_y,
        "height": rear_y - front_y,
    }


def make_cosmetic_shell_whole():
    R = P.cosmetic_outer_radius
    cz = P.cosmetic_sphere_center_z
    wall = P.cosmetic_wall

    # Production shell A ("劇中ドーム"): a true hemispherical BB-8 dome,
    # with a short cylindrical transition and compact neck underneath.  The
    # neck is tall enough that an M2 screw head can be inserted below the
    # flared collar instead of being blocked by that overhang.
    def outer_contour():
        radius = P.cosmetic_outer_radius
        base_z = P.cosmetic_dome_base_z
        sphere_radius_at_base = math.sqrt(max(0.0, radius * radius - (base_z - cz) ** 2))
        transition_radius = max(P.cosmetic_neck_outer_radius, min(radius, sphere_radius_at_base))

        dome = sphere(radius, (0, 0, cz))
        lower_cut = box((2.5 * radius, 2.5 * radius, 80.0), (0, 0, base_z - 40.0))
        dome = dome.cut(lower_cut)
        transition = cyl_z(
            transition_radius,
            base_z - P.cosmetic_flare_top_z,
            (0, 0, (base_z + P.cosmetic_flare_top_z) / 2.0),
        )
        flare = cone_z(
            P.cosmetic_neck_outer_radius,
            transition_radius,
            P.cosmetic_flare_top_z - P.cosmetic_neck_top_z,
            P.cosmetic_neck_top_z,
        )
        neck = cyl_z(
            P.cosmetic_neck_outer_radius,
            P.cosmetic_neck_top_z - P.cosmetic_neck_bottom_z,
            (0, 0, (P.cosmetic_neck_top_z + P.cosmetic_neck_bottom_z) / 2.0),
        )
        return union_all([dome, transition, flare, neck])

    # Offset the complete outer contour as one CAD shell.  Unlike subtracting
    # a horizontally inset copy, this preserves the nominal wall normal to the
    # shallow flared collar, so the dome cannot separate from the neck in print.
    # The lowest neck face is removed so the core can enter.
    shell = outer_contour().faces("<Z").shell(-wall)

    # Keep the decorative lower rim clear of the rolling sphere.  The rim thus
    # follows the Ø150 mm curvature instead of becoming a second friction ring.
    shell = cut_for_sphere(shell, 1.20)

    # Shallow cosmetic trim bezels.  The camera remains supported by the inner
    # core, while the fixed black eye is a separate insert retained by the
    # front shell.  Deep tunnels here only add mass and create thin
    # intersections with the curved dome.
    def bezel(outer_r, inner_r, depth, x, z):
        dims = face_bezel_dimensions(x, z, depth)
        height = dims["height"]
        cy = (dims["front_y"] + dims["rear_y"]) / 2.0
        outer_c = cyl_y(outer_r, height, (x, cy, z))
        inner_c = cyl_y(inner_r, height + 1.0, (x, cy, z))
        return outer_c.cut(inner_c)

    main_bezel = bezel(
        P.main_bezel_outer_radius,
        P.main_bezel_inner_radius,
        P.main_bezel_depth,
        P.main_eye_center_x,
        P.main_eye_center_z,
    )
    cam_bezel = bezel(
        P.camera_bezel_outer_radius,
        P.camera_bezel_inner_radius,
        P.camera_bezel_depth,
        P.camera_center_x,
        P.camera_center_z,
    )
    shell = shell.union(main_bezel).union(cam_bezel)

    # BB-8's circumferential lines are paint/decals in the production finish
    # rather than raised tori.  This keeps the 1 mm printed skin manufacturable
    # and avoids thin boolean artifacts where those lines cross the eye apertures.
    shell = shell.cut(
        cyl_y(
            P.main_bezel_inner_radius,
            55.0,
            (P.main_eye_center_x, -22.5, P.main_eye_center_z),
        )
    )
    shell = shell.cut(
        cyl_y(
            P.camera_bezel_inner_radius,
            55.0,
            (P.camera_center_x, -22.5, P.camera_center_z),
        )
    )

    # Rear-entry seat for the fixed eye flange.  A plain cylinder flange would
    # otherwise intersect the curved dome material behind the shallow bezel.
    # The seat leaves axial and radial clearance for print tolerance and foam.
    eye_dims = face_bezel_dimensions(P.main_eye_center_x, P.main_eye_center_z, P.main_bezel_depth)
    flange_seat_radius = (
        P.main_bezel_inner_radius
        + P.fixed_eye_flange_overlap
        + P.fixed_eye_radial_clearance
    )
    flange_seat_front_y = eye_dims["rear_y"] + P.fixed_eye_foam_gap - 0.05
    flange_seat_depth = P.fixed_eye_flange_thickness + 0.15
    shell = shell.cut(
        cyl_y(
            flange_seat_radius,
            flange_seat_depth,
            (
                P.main_eye_center_x,
                flange_seat_front_y + flange_seat_depth / 2.0,
                P.main_eye_center_z,
            ),
        )
    )

    # Microphone pinhole grille in the cosmetic dome.  The holes sit directly
    # above the acoustic chimney and read as a small BB-8 panel vent rather
    # than a large speaker grille.
    R = P.cosmetic_outer_radius
    cz = P.cosmetic_sphere_center_z
    for hx, hy, hole_radius in microphone_hole_pattern():
        z_surface = cz + math.sqrt(max(0.0, R * R - hx * hx - hy * hy))
        shell = shell.cut(cyl_z(hole_radius, 12.0, (hx, hy, z_surface)))

    # Concept-A antenna sockets near the top/rear.  They accept 1.8–2.3 mm wire
    # or carbon rod; no antenna mass is included in the baseline budget.
    antenna_points = [(10.0, 3.0, 0.75, 4.5), (16.0, 7.0, 1.0, 3.5)]
    for x, y, rod_radius, boss_h in antenna_points:
        z_surface = cz + math.sqrt(max(0.0, R * R - x * x - y * y))
        boss = cyl_z(max(2.1, rod_radius + 1.25), boss_h, (x, y, z_surface + boss_h / 2.0 - 0.5))
        shell = shell.union(boss)
        shell = shell.cut(cyl_z(rod_radius + 0.15, boss_h - 0.5, (x, y, z_surface + boss_h / 2.0 - 0.2)))

    # Four radial clearance holes in the cylindrical neck.  They line up with
    # M2 pilot holes in the circular core base.  Two holes land on each shell half.
    for angle in (45, 135, 225, 315):
        center = radial_point(P.cosmetic_neck_outer_radius - 1.0, angle, P.shell_screw_z)
        shell = shell.cut(
            cylinder_along_vector(
                P.screw_clearance_m2 / 2.0,
                14.0,
                radial_direction(angle),
                center,
            )
        )
    return shell


def make_fixed_eye_insert():
    dims = face_bezel_dimensions(P.main_eye_center_x, P.main_eye_center_z, P.main_bezel_depth)
    shaft_radius = P.main_bezel_inner_radius - P.fixed_eye_radial_clearance
    shaft_front_y = dims["front_y"] + 0.05
    shaft_rear_y = dims["rear_y"] + P.fixed_eye_foam_gap
    shaft_height = shaft_rear_y - shaft_front_y
    shaft_center_y = (shaft_front_y + shaft_rear_y) / 2.0

    insert = cyl_y(
        shaft_radius,
        shaft_height,
        (P.main_eye_center_x, shaft_center_y, P.main_eye_center_z),
    )

    flange_radius = P.main_bezel_inner_radius + P.fixed_eye_flange_overlap
    flange_front_y = shaft_rear_y
    flange_center_y = flange_front_y + P.fixed_eye_flange_thickness / 2.0
    flange = cyl_y(
        flange_radius,
        P.fixed_eye_flange_thickness,
        (P.main_eye_center_x, flange_center_y, P.main_eye_center_z),
    )
    insert = insert.union(flange)

    # A shallow spherical cap makes the black insert read as BB-8's optical
    # lens instead of a flat blanking plug.  The cap is clipped to a central
    # cylinder so the outer registration rim remains cylindrical and printable.
    cap_front_y = shaft_front_y - P.fixed_eye_cap_protrusion
    cap_sphere_center_y = cap_front_y + P.fixed_eye_cap_sphere_radius
    cap_slab_rear_y = shaft_front_y + 1.6
    cap_slab_front_y = cap_front_y - 0.2
    cap_slab_height = cap_slab_rear_y - cap_slab_front_y
    cap = sphere(
        P.fixed_eye_cap_sphere_radius,
        (P.main_eye_center_x, cap_sphere_center_y, P.main_eye_center_z),
    )
    cap_clip = cyl_y(
        P.fixed_eye_dome_radius,
        cap_slab_height,
        (
            P.main_eye_center_x,
            (cap_slab_front_y + cap_slab_rear_y) / 2.0,
            P.main_eye_center_z,
        ),
    )
    insert = insert.union(cap.intersect(cap_clip))

    metadata = {
        "shaft_radius": shaft_radius,
        "shaft_front_y": shaft_front_y,
        "shaft_rear_y": shaft_rear_y,
        "flange_radius": flange_radius,
        "flange_front_y": flange_front_y,
        "flange_rear_y": flange_front_y + P.fixed_eye_flange_thickness,
        "radial_clearance_per_side": P.fixed_eye_radial_clearance,
        "foam_gap_to_bezel_rear": P.fixed_eye_foam_gap,
        "cap_protrusion": P.fixed_eye_cap_protrusion,
        "bezel": dims,
    }
    return insert, metadata


def split_cosmetic_shell(shell):
    ysplit = P.cosmetic_split_y
    front_cutter = box((120.0, 90.0, 100.0), (0, ysplit - 45.0, 20.0))
    rear_cutter = box((120.0, 90.0, 100.0), (0, ysplit + 45.0, 20.0))
    front = shell.intersect(front_cutter)
    rear = shell.intersect(rear_cutter)
    return front, rear


def make_reference_meshes(core_info):
    refs = []
    camera_face_y = core_info["camera_face_y"]
    cam = trimesh.creation.box((8.0, P.camera_module_depth, 8.0))
    cam.apply_translation((P.camera_center_x, camera_face_y + P.camera_module_depth / 2.0, P.camera_center_z))
    lens = trimesh.creation.cylinder(radius=3.0, height=2.0, sections=32)
    lens.apply_transform(trimesh.transformations.rotation_matrix(math.radians(90), [1, 0, 0]))
    lens.apply_translation((P.camera_center_x, camera_face_y - 0.5, P.camera_center_z))
    refs.append(("reference_camera_module", trimesh.boolean.union([cam, lens])))

    # Layered tray contents: battery low in the tray, XIAO stack above and
    # behind it.  Both keep >=0.8 mm nominal clearance in y.
    bat_size = P.battery_size
    bat = trimesh.creation.box(bat_size)
    bat.apply_translation((0.0, -6.0, 7.8))
    refs.append(("reference_dtp502035_lipo", bat))

    xiao_size = P.xiao_sense_size
    xiao = trimesh.creation.box(xiao_size)
    xiao.apply_translation(P.xiao_center)
    refs.append(("reference_xiao_sense_stack", xiao))

    breakout = trimesh.creation.box(P.head_battery_breakout_size)
    breakout.apply_translation(P.head_battery_breakout_center)
    refs.append(("reference_head_battery_breakout", breakout))

    bx, by, bz = P.head_battery_breakout_center
    plug_x0 = bx + P.head_battery_breakout_size[0] / 2.0
    plug_size = P.head_battery_plug_envelope_size
    plug = trimesh.creation.box(plug_size)
    plug.apply_translation((plug_x0 + plug_size[0] / 2.0, by, bz))
    refs.append(("reference_head_battery_plug_wire", plug))

    # PTFE contact dots on the printed lands, shown as purchased sacrificial pads.
    pad_meshes = []
    for x, y in core_info["pad_positions"]:
        z_surface = sphere_surface_z(x, y) + P.pad_land_clearance - P.ptfe_pad_thickness / 2.0
        pad = trimesh.creation.cylinder(radius=P.ptfe_pad_diameter / 2.0 - 0.2, height=P.ptfe_pad_thickness, sections=32)
        pad.apply_translation((x, y, z_surface))
        pad_meshes.append(pad)
    refs.append(("reference_ptfe_contact_pads", trimesh.util.concatenate(pad_meshes)))
    return refs


def make_sphere_reference():
    s = trimesh.creation.icosphere(subdivisions=4, radius=SPHERE_RADIUS)
    s.apply_translation((0, 0, SPHERE_CENTER_Z))
    return s


def validate_stls(names_shapes):
    rows = {}
    for stem, shape in names_shapes.items():
        mesh = trimesh.load_mesh(OUT / f"{stem}.stl", process=True)
        rows[stem] = {
            "watertight": bool(mesh.is_watertight),
            "solid_count": len(shape.Solids()),
            "volume_mm3": round(float(mesh.volume), 1) if mesh.is_watertight else None,
            "bounds_mm": {
                "x": [round(float(mesh.bounds[0, 0]), 2), round(float(mesh.bounds[1, 0]), 2)],
                "y": [round(float(mesh.bounds[0, 1]), 2), round(float(mesh.bounds[1, 1]), 2)],
                "z": [round(float(mesh.bounds[0, 2]), 2), round(float(mesh.bounds[1, 2]), 2)],
            },
        }
    return rows


def interference_checks(printed_meshes, reference_meshes):
    rows = []
    for printed_name, printed_mesh in printed_meshes:
        pm = printed_mesh.copy()
        pm.process()
        for ref_name, ref_mesh in reference_meshes:
            volume = intersection_volume_mm3(pm, ref_mesh)
            intentional_contact = ref_name == "reference_ptfe_contact_pads"
            threshold = 50.0 if intentional_contact else 0.5
            rows.append(
                {
                    "printed_part": printed_name,
                    "reference_part": ref_name,
                    "intersection_volume_mm3": None if volume is None else round(volume, 3),
                    "pass": None if volume is None else volume < threshold,
                    "intentional_contact": intentional_contact,
                }
            )
    return rows


def plot_mesh(ax, mesh, color, alpha=1.0):
    v = np.asarray(mesh.vertices)
    f = np.asarray(mesh.faces)
    coll = Poly3DCollection(
        v[f],
        facecolors=[color],
        edgecolors=["none"],
        alpha=alpha,
        linewidths=0,
        shade=True,
    )
    ax.add_collection3d(coll)


def setup_ax(ax, title, lim=58):
    ax.set_proj_type("ortho")
    ax.set_xlim(-lim, lim)
    ax.set_ylim(-lim, lim)
    ax.set_zlim(-lim, lim)
    ax.set_box_aspect((1, 1, 1))
    ax.set_axis_off()
    ax.set_title(title, fontsize=13, pad=8)


def render_views(items, output_prefix, lim=58):
    colors = {
        "core": "#f2a93b",
        "cover": "#d88b32",
        "shell": "#e8e5dc",
        "dummy": "#72a7d8",
        "lid": "#4f8fdd",
        "eye": "#05070a",
        "camera": "#303030",
        "battery": "#7a4fc9",
        "xiao": "#1f77b4",
        "speaker": "#d62728",
        "breakout": "#2ca02c",
        "plugwire": "#9467bd",
        "pads": "#f5f5f5",
        "sphere": "#9fd8ff",
    }
    views = [
        ("iso", 22, -58, "組立等角図"),
        ("front", 4, -90, "正面図"),
        ("bottom", -55, -90, "下面図"),
    ]
    paths = []
    for suffix, elev, azim, title in views:
        fig = plt.figure(figsize=(9, 9), dpi=160)
        ax = fig.add_subplot(111, projection="3d")
        setup_ax(ax, title, lim)
        for kind, mesh in items:
            # The translucent sphere fills the whole lower view and hides the
            # shallow magnet-pocket mouths in matplotlib's painter ordering.
            if suffix == "bottom" and kind == "sphere":
                continue
            if kind == "sphere":
                plot_mesh(ax, mesh, colors[kind], alpha=0.10)
            elif kind == "shell":
                plot_mesh(ax, mesh, colors[kind], alpha=0.72)
            elif kind in colors:
                plot_mesh(ax, mesh, colors[kind], alpha=1.0)
        ax.view_init(elev=elev, azim=azim)
        path = RENDERS / f"{output_prefix}_{suffix}.png"
        fig.savefig(path, bbox_inches="tight", pad_inches=0.05, transparent=False)
        plt.close(fig)
        paths.append(path)
    return paths


def estimate_printed_mass(volume_mm3):
    return volume_mm3 / 1000.0 * P.petg_density_g_cm3 * P.effective_print_fill


def estimate_cosmetic_shell_mass(volume_mm3):
    # The cosmetic shell is a thin non-structural skin, so slicer infill is not
    # a meaningful saving; the saving comes from expanded/foamed LW-PLA instead.
    return volume_mm3 / 1000.0 * P.lwpla_expanded_density_g_cm3


def write_notes(validation, mass_rows, magnetic_rows):
    content = f"""# AIDA 磁気ヘッド CADメモ（2026-12-23）

コード: `cad/generate_head_parts.py`（CadQuery）。単位はすべてmm。座標は球心を(0,0,-75)に置き、z=0をØ150球の頂点、顔の正面を-Yとする。

## 構成

1. **12/21保持試験ダミー頭部**: φ20×5用とφ15×3用の2種類。マストと同じ2個オフセット磁石ポケットを持ち、上部にバラスト室とフタを持つ。
2. **量産機能インナーコア**: φ15×3磁石、低摩擦パッドランド、XIAO Senseカメラ/PDMマイク、DTP502035 LiPo、JST-PH電池 breakout を保持する。丸型LCDとそのポケットは廃止した。スピーカーは本体側配置へ移したため頭部には置かない。外観は後から変更しない前提の機能部品。
3. **交換式BB-8風コスメティックシェル（本番=概念A「劇中ドーム」）**: 半球ドーム、短円筒/逆円錐の下部遷移、大型メインアイベゼル、小型カメラポート、塗装/デカールで表現する周方向パネルライン、2本のアンテナソケットを持つ。front/rearの2分割で、機能コアを分解せず外装を変えやすくした。
4. **固定黒アイ挿入部**: 大型メインアイベゼルへ後方から入れる別印刷の黒い光学レンズ形状。表示器ではなく、浅い球面キャップと後方フランジを持つ固定部品。

## 主要寸法・クリアランス

| 項目 | 値 |
|---|---:|
| 球外径 / 半径 | 150 / 75 |
| コア底面の一般クリアランス | {P.general_shell_clearance:.2f} |
| 磁石ボス下面クリアランス | {P.magnet_boss_clearance:.2f} |
| PTFEパッド用印刷ランド高さ | {P.pad_land_clearance:.2f}（0.8厚PTFEドット想定） |
| コア磁石 | φ15×3×2、中心間隔{magnetic_rows['production']['spacing']:.1f} |
| コア磁石ポケット | φ{(15.4):.1f}・深さ{magnetic_rows['production']['pocket_depth']:.1f} |
| 推定磁石面間ギャップ（コア） | {magnetic_rows['production']['estimated_total_magnet_gap']:.2f} |
| φ20ダミー磁石間隔 / 推定ギャップ | {magnetic_rows['dummy_m20']['spacing']:.1f} / {magnetic_rows['dummy_m20']['estimated_total_magnet_gap']:.2f} |
| φ15ダミー磁石間隔 / 推定ギャップ | {magnetic_rows['dummy_m15']['spacing']:.1f} / {magnetic_rows['dummy_m15']['estimated_total_magnet_gap']:.2f} |
| 固定黒アイ挿入部 | 軸径{(2*(P.main_bezel_inner_radius-P.fixed_eye_radial_clearance)):.2f}、フランジ径{(2*(P.main_bezel_inner_radius+P.fixed_eye_flange_overlap)):.2f}、片側半径隙間{P.fixed_eye_radial_clearance:.2f} |
| 固定黒アイレンズ | 中央球面キャップ径{(2*P.fixed_eye_dome_radius):.1f}、前面突出{P.fixed_eye_cap_protrusion:.2f} |
| XIAO Sense envelope | {P.xiao_sense_size[0]:.1f}×{P.xiao_sense_size[1]:.1f}×{P.xiao_sense_size[2]:.1f}（カメラはFPCを展開） |
| DTP502035 LiPo envelope | {P.battery_size[0]:.1f}×{P.battery_size[1]:.1f}×{P.battery_size[2]:.1f} |
| JST-PH breakout envelope | {P.head_battery_breakout_size[0]:.1f}×{P.head_battery_breakout_size[1]:.1f}×{P.head_battery_breakout_size[2]:.1f}、中心{P.head_battery_breakout_center}、プラグ/線曲げは+Xへ10mm |
| XIAOマイク音孔中心 | x={microphone_port_center()[0]:.2f}、y={microphone_port_center()[1]:.2f}、z={microphone_port_center()[2]:.2f} |
| マイク音抜き穴 | 外装ドーム中央1×Ø1.8+周囲6×Ø1.4。コアはØ3.6の一体音響チムニー |
| コア基部 | 下部外径{(2*P.base_radius):.1f}、上部テーパ端外径{(2*P.base_taper_top_radius):.1f} |
| コア/外装ドームの公称クリアランス | {P.core_cosmetic_clearance:.2f} |
| コスメティックシェル | ドーム半径{P.cosmetic_outer_radius:.1f}、壁厚{P.cosmetic_wall:.2f}、ネック外径{(2*P.cosmetic_neck_outer_radius):.1f} |

磁石ギャップは、マスト側メモの「マスト磁石上面から球外面まで」に、頭部側磁石中心位置での球外面〜磁石面距離を加えた概算。オフセット磁石は球面に対して平面なので、内側縁での擦過を避ける0.35mmクリアランスを優先している。実測で弱すぎる場合は `magnet_edge_clearance` を0.25まで下げるか、磁石ポケットを局部球面に傾ける改版が必要。

## 重量 budget（コアはPETG・壁+sparse infillを実効{P.effective_print_fill:.2f}係数、外装は発泡LW-PLA{P.lwpla_expanded_density_g_cm3:.2f}g/cm³で概算）

| 部品 | 概算重量(g) |
|---|---:|
"""
    for name, mass in mass_rows:
        content += f"| {name} | {mass:.1f} |\n"
    content += """| XIAO ESP32S3 Sense（基板+拡張、実測待ち） | 5.0 |
| DTP502035 300mAh LiPo | 7.5 |
| Adafruit 1862 JST-PH breakout | 0.7 |
| φ15×3ネオジム×2 | 7.9 |
| PTFEパッド・M2ねじ・配線/接着剤 | 2.5 |
| **合計（φ15コア構成）** | **{total_mass:.1f}** |

丸型LCD 13.0gとコア側ポケットを削除し、小型の固定黒アイ挿入部へ置き換えた。総重量は発泡LW-PLA外装と黒PETG挿入部を前提した概算で、実印刷後に実測へ置き換える。

φ20×5磁石×2はφ15×3より約15.8g重いため、50〜60g目標ではφ15×3を本線とする。φ20は保持試験で必要と判明した場合だけ検討し、その場合は外装の薄肉化または小型化が必要になる。

## マイク音孔・頭部電池コネクタ

- スピーカーは電装設計どおり本体側へ置く。頭部コアと外装にはLF-K2828B112A用の大きな音抜き穴を残さない。
- XIAO Sense拡張ボードのMSM261D3526H1CPMはtop-portマイク。Seeed Eagleボード上のMIC1位置(x=1.905,y=20.955、ボード中心から-6.35mm)を、このCADでは拡張ボード長手をhead Y、マイク側を後方+Yへ向ける向きでx=3.70, y=5.85へ配置する。
- マイク上面へ厚さ0.4mmのfoam ringを置き、Ø3.6内径/Ø5.2外径の印刷音響チムニーで外装ドーム裏まで導く。ドーム側は中央Ø1.8、周囲6×Ø1.4の7穴で、BB-8風の小さいパネルベントとする。
- JST-PH breakoutは中心(3,-3,26)、コネクタ嵌合方向+X。基板envelope13.5×10.5×8mmと+X側10mmのプラグ/線曲げenvelopeを干渉検証へ入れた。実装は薄いfoam tapeで固定し、分岐線は熱収縮チューブとKaptonでストレインリリーフする。
- トレイ天面高さはスピーカー廃止後の電装高さへ合わせてz=32.2へ下げた。コネクタ上面z=30との間に0.8mmの公称隙間がある。

## バラスト室

- 有効径30.0、深さ16.5、中央M3保持ボスを差し引いた有効容積は検証JSON参照。
- 鋼ワッシャーだけでも100g級まで調整できる容量。50〜60g/100gの試験前に、印刷後のダミー+磁石+フタを実測し、差分をワッシャー/鉛錘で調整する。
- フタは中央M3×16セルフタッピングねじ1本で固定する。

## 印刷・組立注意

- 推奨材料はコア/ダミーがPETG、コスメティックシェルがcolorFabb LW-PLA。コアは3 walls・10〜15% infill、シェルは0.4mmノズルで2〜3 walls・infill 0%を目安にする。LW-PLAの発泡倍率で密度は変わるため、重量 budget は実測で更新する。PETGだけではシェルが約10g重くなる。
- 磁石はマストへ引かれる方向に抜けるため、ポケット内で必ずエポキシ接着する。ポケット深さには0.3mmの接着剤/位置決め代を入れてある。左右で同じ磁化向きにし、同じX位置のマスト側と頭部側も同じ磁化向きに入れる。接着前にマスト側と吸着向きを合わせて確認する。
- コア底面の3箇所のランドに厚さ0.8mmのPTFEドットを貼る。ランドは球面半径75へ倣っている。0.13mm厚のフッ素樹脂テープ1枚では所定の接触面にならないので使わない。
- コスメティックシェルはfront/rearの2分割。ネック部の4つの径方向M2クリアランス穴をコア底のφ1.6パイロット穴へ合わせ、M2セルフタッピングねじで固定する。フレア開始位置はねじ頭挿入のため1.0mm上空へ逃がしてある。シームはBB-8のパネルラインとして扱う。周方向ラインと橙/灰パネルは印刷形状へ起こさず、塗装またはデカールで再現する。シェル壁は水平オフセットではなく外形全体の法線方向シェルで作り、浅いフレアでも公称壁厚を確保する。
- 固定黒アイ挿入部は黒PETGで印刷し、フランジ下面をベッドへ置いて光学ドーム側を上にする。frontシェル裏側からメインアイベゼルへ入れ、フランジとベゼル背面の0.20mm隙間へ圧縮foam tapeまたは少量のシリコン接着剤を入れ、前方へ抜けないことを確認する。表示器は入らない。
- XIAO拡張ボードはマイクが後方+Yへ来る向きで固定する。向きを変えると音響チムニーとマイク位置がずれるため、実機組立時は基板シルクとカメラFPCの向きで確認する。
- XIAO SenseカメラはFPCを展開し、カメラモジュールだけを前面ポケットへ入れる。メイン基板/拡張基板はトレイ内に foam tape または薄いベルクロで固定する。
- コスメティックシェルは見た目用であり、磁石・電装の保持はすべてインナーコア側に持たせている。外形を変えるときは `cosmetic_*` パラメータと bezel/antenna/panel 部分だけ変更すればよい。

## 検証結果

`cad/output/head_validation.json` にSTL watertight判定、部品体積、参照部品との交差体積、重量概算を出力した。参照部品は公称/販売者CADの簡略 envelopeであり、実機到着後に実測値へ更新する。特にXIAO Sense重量、拡張ボード実厚、JST-PH breakout半田高さは実測が必要。マイク音響特性そのものはCAD検証対象外で、ここでは音孔と通気路の機械干渉だけを確認している。
""".replace("{total_mass:.1f}", f"{sum(m for _, m in mass_rows) + 5.0 + 7.5 + 0.7 + 7.9 + 2.5:.1f}")
    (ROOT / "head_notes.md").write_text(content, encoding="utf-8")


def main():
    validate_microphone_hole_antenna_clearance()

    # Dummy heads, one per mast magnet variant.
    dummy20, dummy_lid20, dummy20_info = make_dummy_head(20.0, 5.0)
    dummy15, dummy_lid15, dummy15_info = make_dummy_head(15.0, 3.0)
    # The same lid geometry is generated twice in memory; export one shared lid.
    core, core_info = make_core_front(15.0, 3.0)
    rear_cover = make_rear_cover()
    cosmetic_whole = make_cosmetic_shell_whole()
    cosmetic_front, cosmetic_rear = split_cosmetic_shell(cosmetic_whole)
    fixed_eye, fixed_eye_info = make_fixed_eye_insert()

    shapes = {
        "aida_dummy_head_m20x5": export_shape(dummy20, "aida_dummy_head_m20x5"),
        "aida_dummy_head_m15x3": export_shape(dummy15, "aida_dummy_head_m15x3"),
        "aida_dummy_ballast_lid": export_shape(dummy_lid20, "aida_dummy_ballast_lid"),
        "aida_head_core_m15x3": export_shape(core, "aida_head_core_m15x3"),
        "aida_head_core_rear_cover": export_shape(rear_cover, "aida_head_core_rear_cover"),
        "aida_head_cosmetic_front": export_shape(cosmetic_front, "aida_head_cosmetic_front"),
        "aida_head_cosmetic_rear": export_shape(cosmetic_rear, "aida_head_cosmetic_rear"),
        "aida_head_fixed_eye_insert": export_shape(fixed_eye, "aida_head_fixed_eye_insert"),
    }

    # STEP assemblies: dummy m20 and production core/cosmetic shell.  Individual
    # STEP files remain the print masters.
    dummy_assy = cq.Assembly(name="aida_dummy_head_m20x5")
    dummy_assy.add(dummy20.val(), name="dummy_head_m20x5")
    dummy_assy.add(dummy_lid20.val(), name="ballast_lid")
    dummy_assy.save(str(OUT / "aida_dummy_head_m20x5_assembly.step"), "STEP")

    prod_assy = cq.Assembly(name="aida_production_head")
    prod_assy.add(core.val(), name="functional_inner_core_m15x3")
    prod_assy.add(rear_cover.val(), name="rear_cover")
    prod_assy.add(cosmetic_front.val(), name="cosmetic_shell_front")
    prod_assy.add(cosmetic_rear.val(), name="cosmetic_shell_rear")
    prod_assy.add(fixed_eye.val(), name="fixed_black_eye_insert")
    prod_assy.save(str(OUT / "aida_production_head_assembly.step"), "STEP")

    # Mesh assemblies for Rhino.  Use the same conformal gmsh meshes as the
    # print STLs so watertight validation, interference checks, renders and
    # Rhino all inspect exactly the exported geometry.
    exported_meshes = {
        stem: trimesh.load_mesh(OUT / f"{stem}.stl", process=True)
        for stem in shapes
    }
    core_mesh = exported_meshes["aida_head_core_m15x3"]
    cover_mesh = exported_meshes["aida_head_core_rear_cover"]
    cosmetic_front_mesh = exported_meshes["aida_head_cosmetic_front"]
    cosmetic_rear_mesh = exported_meshes["aida_head_cosmetic_rear"]
    fixed_eye_mesh = exported_meshes["aida_head_fixed_eye_insert"]
    dummy20_mesh = exported_meshes["aida_dummy_head_m20x5"]
    dummy15_mesh = exported_meshes["aida_dummy_head_m15x3"]
    lid_mesh = exported_meshes["aida_dummy_ballast_lid"]

    write_3dm(
        [
            ("functional_inner_core", core_mesh),
            ("rear_cover", cover_mesh),
            ("cosmetic_shell_front", cosmetic_front_mesh),
            ("cosmetic_shell_rear", cosmetic_rear_mesh),
            ("fixed_black_eye_insert", fixed_eye_mesh),
        ],
        OUT / "aida_production_head_assembly.3dm",
    )
    write_3dm(
        [("dummy_head_m20x5", dummy20_mesh), ("ballast_lid", lid_mesh)],
        OUT / "aida_dummy_head_m20x5_assembly.3dm",
    )
    write_3dm(
        [("dummy_head_m15x3", dummy15_mesh), ("ballast_lid", lid_mesh)],
        OUT / "aida_dummy_head_m15x3_assembly.3dm",
    )

    stl_validation = validate_stls(shapes)
    references = make_reference_meshes(core_info)
    sphere_mesh = make_sphere_reference()
    printed_for_interference = [
        ("core", core_mesh),
        ("rear_cover", cover_mesh),
        ("cosmetic_front", cosmetic_front_mesh),
        ("cosmetic_rear", cosmetic_rear_mesh),
        ("fixed_eye_insert", fixed_eye_mesh),
    ]
    interference = interference_checks(printed_for_interference, references)

    # Printed parts must also be mutually assemblable.  In particular, the
    # cosmetic shell is split for serviceability but must not share material
    # with the functional core or its rear cover.
    printed_pair_interference = []
    for (name_a, mesh_a), (name_b, mesh_b) in itertools.combinations(printed_for_interference, 2):
        volume = intersection_volume_mm3(mesh_a, mesh_b)
        printed_pair_interference.append(
            {
                "part_a": name_a,
                "part_b": name_b,
                "intersection_volume_mm3": None if volume is None else round(volume, 3),
                "pass": None if volume is None else volume < 0.5,
            }
        )

    reference_pair_interference = []
    electronic_references = [
        (name, mesh)
        for name, mesh in references
        if name != "reference_ptfe_contact_pads"
    ]
    for (name_a, mesh_a), (name_b, mesh_b) in itertools.combinations(electronic_references, 2):
        volume = intersection_volume_mm3(mesh_a, mesh_b)
        reference_pair_interference.append(
            {
                "part_a": name_a,
                "part_b": name_b,
                "intersection_volume_mm3": None if volume is None else round(volume, 3),
                "pass": None if volume is None else volume < 0.5,
            }
        )

    # Verify that the radial M2 screws can actually pass through the split
    # cosmetic neck into the core pilots.  The probes are slightly narrower
    # than the nominal clearance holes and follow the full screw path.
    def screw_probe_mesh(angle):
        direction = np.array(radial_direction(angle), dtype=float)
        direction /= np.linalg.norm(direction)
        probe = trimesh.creation.cylinder(
            radius=P.screw_clearance_m2 * 0.45,
            height=13.5,
            sections=32,
        )
        probe.apply_transform(trimesh.geometry.align_vectors([0, 0, 1], direction))
        probe.apply_translation(radial_point(P.cosmetic_neck_outer_radius - 1.0, angle, P.shell_screw_z))
        return probe

    screw_intersection = 0.0
    screw_probe_failed = False
    for angle in (45, 135, 225, 315):
        probe = screw_probe_mesh(angle)
        for mesh in (cosmetic_front_mesh, cosmetic_rear_mesh):
            volume = intersection_volume_mm3(probe, mesh)
            if volume is None:
                screw_probe_failed = True
            else:
                screw_intersection += volume
    screw_clearance_check = {
        "part": "m2_screw_clearance",
        "intersection_volume_mm3": None if screw_probe_failed else round(screw_intersection, 3),
        "pass": None if screw_probe_failed else screw_intersection < 0.5,
    }
    screw_head_clearance = P.cosmetic_neck_top_z - (P.shell_screw_z + P.screw_head_diameter_m2 / 2.0)
    screw_head_insertion_check = {
        "part": "m2_screw_head_insertion",
        "clearance_below_flare_mm": round(screw_head_clearance, 3),
        "required_clearance_mm": P.screw_head_insertion_clearance,
        "pass": screw_head_clearance >= P.screw_head_insertion_clearance,
    }

    mic = microphone_duct_dimensions()
    mic_center_z = (mic["bottom_z"] + mic["top_z"]) / 2.0
    mic_probe = trimesh.creation.cylinder(
        radius=P.microphone_duct_inner_radius - 0.05,
        height=mic["height"] + 0.2,
        sections=32,
    )
    mic_probe.apply_translation((mic["center_x"], mic["center_y"], mic_center_z))
    mic_bore_volume = intersection_volume_mm3(mic_probe, core_mesh)
    microphone_bore_check = {
        "part": "microphone_acoustic_bore",
        "blocked_volume_mm3": None if mic_bore_volume is None else round(mic_bore_volume, 3),
        "pass": None if mic_bore_volume is None else mic_bore_volume < 0.05,
    }

    printed_mass = {
        name: (
            estimate_cosmetic_shell_mass(row["volume_mm3"] or 0.0)
            if "cosmetic" in name
            else estimate_printed_mass(row["volume_mm3"] or 0.0)
        )
        for name, row in stl_validation.items()
    }

    validation = {
        "params": asdict(P),
        "magnetic": {
            "production": core_info["magnet"],
            "dummy_m20": dummy20_info["magnet"],
            "dummy_m15": dummy15_info["magnet"],
        },
        "fixed_eye_insert": fixed_eye_info,
        "microphone": {
            "port_center": list(microphone_port_center()),
            "duct": microphone_duct_dimensions(),
            "shell_holes": microphone_hole_pattern(),
        },
        "dummy_ballast": {
            "m20": dummy20_info["ballast_cavity"],
            "m15": dummy15_info["ballast_cavity"],
        },
        "printed_stl": stl_validation,
        "printed_mass_estimate_g": {k: round(v, 2) for k, v in printed_mass.items()},
        "component_interference": interference,
        "printed_part_interference": printed_pair_interference,
        "reference_part_interference": reference_pair_interference,
        "m2_screw_clearance": screw_clearance_check,
        "m2_screw_head_insertion": screw_head_insertion_check,
        "microphone_bore": microphone_bore_check,
    }
    (OUT / "head_validation.json").write_text(json.dumps(validation, indent=2, ensure_ascii=False), encoding="utf-8")

    # Renders.  Production render includes translucent body sphere and the two
    # cosmetic shell halves; dummy render shows the m20 test article and lid.
    production_items = [
        ("core", core_mesh),
        ("cover", cover_mesh),
        ("shell", cosmetic_front_mesh),
        ("shell", cosmetic_rear_mesh),
        ("eye", fixed_eye_mesh),
        ("sphere", sphere_mesh),
    ]
    for name, mesh in references:
        if name == "reference_camera_module":
            production_items.append(("camera", mesh))
        elif name == "reference_dtp502035_lipo":
            production_items.append(("battery", mesh))
        elif name == "reference_xiao_sense_stack":
            production_items.append(("xiao", mesh))
        elif name == "reference_head_battery_breakout":
            production_items.append(("breakout", mesh))
        elif name == "reference_head_battery_plug_wire":
            production_items.append(("plugwire", mesh))
        elif name == "reference_ptfe_contact_pads":
            production_items.append(("pads", mesh))
    production_render_paths = render_views(production_items, "aida_production_head", lim=58)

    dummy_items = [
        ("dummy", dummy20_mesh),
        ("lid", lid_mesh),
        ("sphere", sphere_mesh),
    ]
    dummy_render_paths = render_views(dummy_items, "aida_dummy_head_m20x5", lim=48)

    mass_rows = [
        ("機能インナーコア", printed_mass["aida_head_core_m15x3"]),
        ("リアカバー", printed_mass["aida_head_core_rear_cover"]),
        ("コスメティックシェル front", printed_mass["aida_head_cosmetic_front"]),
        ("コスメティックシェル rear", printed_mass["aida_head_cosmetic_rear"]),
        ("固定黒アイ挿入部", printed_mass["aida_head_fixed_eye_insert"]),
    ]
    write_notes(validation, mass_rows, validation["magnetic"])

    print(json.dumps({
        "outputs": sorted(x.name for x in OUT.iterdir() if x.is_file() and ("head" in x.name or "dummy" in x.name)),
        "renders": [str(x) for x in production_render_paths + dummy_render_paths],
        "watertight": {k: v["watertight"] for k, v in stl_validation.items()},
        "printed_mass_estimate_g": validation["printed_mass_estimate_g"],
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
