#!/usr/bin/env python3
"""Parametric CAD generator for AIDA's magnetic head parts.

Units are millimetres.  Head-local coordinates share the drive-unit convention:
the body-sphere centre is at (0, 0, -75), so z=0 is the top centre of the
Ø150 mm acrylic sphere.  +Y is rearward and the face looks towards -Y.

The production head is split into a functional inner core and a two-piece
swappable BB-8-style cosmetic shell.  The core owns magnets, sphere-contact
pads and all electronics.  The cosmetic shell owns only the exterior shape,
the camera trim bezel, panel rings and optional antenna sockets.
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

    # Functional core layout.  The base radius is printed-side packaging: it
    # preserves >=0.5 mm assembly clearance inside the reinforced cosmetic neck
    # while keeping the measured M2 screw pilot engagement above 3.5 mm.
    base_radius: float = 30.15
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
    rear_cover_antenna_notch_width_mm: float = 4.4
    rear_cover_antenna_notch_depth_mm: float = 2.4

    # Face layout.  The production exterior is smooth where the round LCD
    # used to be; only the small camera aperture remains on the face.
    camera_center_x: float = 8.0  # v6.1: +X offset on the v5 camera side; 8 mm is visible without large shell-geometry asymmetry
    camera_center_z: float = 22.0
    camera_pod_radius: float = 7.7  # v6.1: minimum housing radius for the square camera pocket plus >=1.2 mm wall at its corners
    camera_pod_depth: float = 10.0
    camera_pod_front_y: float = -40.35  # v6.1: lens front is 1.0 mm ahead of this face, with a shallow 0.25 mm protective recess behind the boss face
    camera_neck_radius: float = 5.2
    camera_neck_rear_y: float = -17.8

    # Component envelopes, based on vendor mechanical models/datasheets.
    camera_module_size: float = 8.3  # v6: pocket 9.0 for 8.5 mm OV5640 module (+0.25/side) ; was 8.4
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
    microphone_duct_outer_radius: float = 3.2
    microphone_duct_shell_gap: float = 0.8
    microphone_shell_port_diameter: float = 3.0
    microphone_collar_base_radius: float = 4.5
    microphone_collar_top_z: float = 34.8
    roof_cross_rib_width: float = 1.6
    roof_cross_rib_height: float = 1.8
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
    # Drop-load reinforcement bonded into the inside of the lower neck/flare.
    # It follows the same contour as the base shell instead of becoming a
    # floating washer: a second, thicker contour shell is unioned only below
    # the reinforcement top.  The 0.75 mm thickness is the measured mass/
    # stiffness trade-off after mesh-refined drop FEA; the printed core base
    # radius is reduced in parallel so the M2 screw-stack clearance is retained.
    cosmetic_lower_reinforcement_thickness_mm: float = 0.75
    cosmetic_lower_reinforcement_top_z: float = 10.0
    cosmetic_transition_fillet_radius_mm: float = 2.0
    tof_eye_reinforcement_thickness_mm: float = 1.0
    # The hidden eye reinforcement is deliberately asymmetric but not absent at
    # the upper rim: mesh-refined drop FEA found a severe upper-rim hotspot,
    # while the lower/camera-side rim still carries the larger share.  The
    # reduced 1.0 mm layer plus the recentered black baffle preserves assembly
    # clearance instead of using the original unfit 1.4 mm uniform flange.
    tof_eye_reinforcement_margin_width_camera_mm: float = 3.0
    tof_eye_reinforcement_margin_width_outer_mm: float = 1.0
    tof_eye_reinforcement_margin_upper_mm: float = 1.0
    tof_eye_reinforcement_margin_lower_mm: float = 4.0
    camera_bezel_outer_radius: float = 16.5
    camera_bezel_inner_radius: float = 4.8
    camera_aperture_rear_radius: float = 3.7
    camera_aperture_half_angle: float = 50.0
    camera_lens_radius_mm: float = 3.0  # purchased OV5640 lens rim; fixed dimensions, matched on the printed side
    camera_shell_lens_clearance_mm: float = 0.32
    camera_boss_inner_radius_mm: float = 8.0
    camera_boss_outer_radius_mm: float = 9.0
    camera_boss_front_y: float = -41.60
    camera_boss_rear_y: float = -33.75
    # One millimetre is the minimum production wall that preserves the fixed
    # 0.25 mm lens recess while leaving a nonzero axial assembly gap to the
    # camera pod behind the boss.
    camera_boss_front_plate_mm: float = 1.0
    camera_shell_aperture_clearance: float = 0.25  # legacy cone clearance inside the core aperture
    camera_bezel_depth: float = 11.0  # legacy parameter; no raised camera bezel is used in v6.1

    # Fasteners and print assumptions.
    screw_clearance_m2: float = 2.2
    screw_pilot_m2: float = 1.6
    screw_head_diameter_m2: float = 3.5
    shell_screw_z: float = -1.75
    screw_head_insertion_clearance: float = 0.75
    shell_screw_shaft_diameter_mm: float = 2.0
    shell_screw_length_mm: float = 6.0
    shell_screw_min_engagement_mm: float = 3.5
    screw_pilot_m3: float = 2.5
    petg_density_g_cm3: float = 1.24
    effective_print_fill: float = 0.44  # legacy fallback only; v6 uses slicer-calibrated per-part fill
    lwpla_expanded_density_g_cm3: float = 0.60  # legacy LW-PLA cosmetic estimate, superseded in v6

    # ST VL53L5CX on Pololu #3417 (12.7 x 17.8 mm carrier).  The sensor stays
    # on the opposite side of the face from the x=+8 camera.  The old 22 deg
    # left yaw is removed so the 45 deg FoV is centred on the forward axis.
    # The carrier is rolled about its optical axis as part of the packaging
    # solution that keeps the fixed-size Pololu board inside the curved shell;
    # that roll is represented explicitly in the zone-mapping frame.
    tof_center: tuple[float, float, float] = (-10.0, -35.0, 15.0)
    tof_tilt_down_deg: float = 13.0121
    tof_yaw_left_deg: float = 0.0
    tof_roll_deg: float = -60.0
    tof_carrier_width_mm: float = 17.8
    tof_carrier_height_mm: float = 12.7
    tof_carrier_envelope_thickness_mm: float = 3.0
    tof_fov_half_angle_deg: float = 22.5
    tof_exclusion_half_horizontal_deg: float = 27.75
    tof_exclusion_half_vertical_deg: float = 30.5
    # Optical-centre offsets in carrier-local (long-axis x, short-axis v),
    # derived from the official Pololu #3417 STEP model and ST optical outline.
    # The VL53L5CX receiver and emitter are separate apertures 4 mm apart on
    # the carrier's short dimension; the carrier centre is not an optical centre.
    tof_rx_offset_xv_mm: tuple[float, float] = (-0.15, -0.396)
    tof_tx_offset_xv_mm: tuple[float, float] = (-0.15, 3.604)
    tof_eye_center_xz_mm: tuple[float, float] = (-8.70, 13.00)
    # Rounded-rectangle optical window.  Width follows the receiver-to-emitter
    # direction; height follows the perpendicular zone-vertical direction.
    tof_eye_width_mm: float = 15.5
    tof_eye_height_mm: float = 12.0
    tof_eye_corner_radius_mm: float = 1.8
    # A 3.0 mm inward optical bore is the measured minimum robust depth after
    # adding the hidden reinforcement: 2.5 mm blocks detection rays, 2.75 mm
    # already restores the unblocked exclusion margin, and the extra 0.25 mm is
    # retained as print/assemble tolerance because its mass and stiffness cost
    # are negligible.
    tof_eye_inward_depth_mm: float = 3.0
    tof_pocket_clearance_mm: float = 0.2
    tof_retention_wall_mm: float = 1.3
    tof_root_radius_mm: float = 1.7
    # Black core-integrated optical baffle just behind the shell window.  It
    # minimizes visible green carrier solder mask while staying outside the nominal
    # 45 x 45 deg detection envelope.
    # The plate is centred in the available optical cavity instead of being
    # pressed against either side: its rear face keeps 0.45 mm nominal clearance
    # to the fixed purchased-carrier envelope (minimum requirement 0.2 mm),
    # while the front face keeps a verified assembly clearance to the shell.
    tof_baffle_front_n_mm: float = 3.04
    tof_baffle_thickness_mm: float = 1.2
    tof_baffle_long_mm: float = 20.8
    tof_baffle_short_mm: float = 18.0
    tof_baffle_aperture_width_mm: float = 7.4
    tof_baffle_aperture_height_mm: float = 3.8
    tof_baffle_aperture_rear_width_mm: float = 5.6
    tof_baffle_aperture_rear_height_mm: float = 2.7
    tof_baffle_aperture_corner_radius_mm: float = 1.0

    # 2.4 GHz quarter-wave wire antenna in the decorative BB-8 mast.  The
    # mast is a separate printable part retained in a stepped socket in the
    # rear cosmetic shell, away from the front ToF wiring.
    antenna_socket_xy: tuple[float, float] = (10.0, 14.0)
    antenna_mast_height_above_dome_mm: float = 36.0
    antenna_mast_outer_diameter_mm: float = 3.8
    antenna_mast_bore_diameter_mm: float = 2.0
    antenna_socket_diameter_mm: float = 6.0
    antenna_socket_height_mm: float = 6.0
    antenna_plug_depth_mm: float = 4.5
    antenna_coax_diameter_mm: float = 1.13
    antenna_shell_coax_channel_diameter_mm: float = 2.2
    antenna_reference_envelope_radius_mm: float = 0.65
    antenna_active_tip_length_mm: float = 31.0

    # The former low lead slug is superseded by contour-following lower shell
    # reinforcement.  Keeping the parameters at zero height preserves the
    # audited interface while making clear that no separate purchased ballast
    # part is present in production v6.1.
    ballast_center: tuple[float, float, float] = (0.0, -19.0, 1.75)
    ballast_radius_mm: float = 6.32
    ballast_height_mm: float = 0.0
    ballast_density_g_cm3: float = 11.34


P = HeadParams()

FIXED_HEAD_COMPONENT_MASS_G = {
    "XIAO ESP32S3 Sense（基板+拡張、実測待ち）": 5.0,
    "DTP502035 300mAh LiPo": 7.5,
    "Adafruit 1862 JST-PH breakout": 0.7,
    "φ15×3ネオジム×2": 7.9,
    "PTFEパッド・M2ねじ・配線/接着剤": 2.5,
}


def cyl_y(radius, height, center=(0, 0, 0)):
    return cq.Workplane("XZ").cylinder(height, radius).translate(center)


def sphere(radius, center=(0, 0, 0)):
    return cq.Workplane("XY").sphere(radius).translate(center)


def sphere_cutter(radius):
    return sphere(radius, (0, 0, SPHERE_CENTER_Z))


def cone_z(radius_bottom, radius_top, height, z_bottom=0.0):
    solid = cq.Solid.makeCone(radius_bottom, radius_top, height)
    return cq.Workplane(obj=solid).translate((0, 0, z_bottom))


def camera_aperture_cone(start_y, end_y, start_radius, half_angle_deg, x, z):
    """Conical cutter opening toward -Y (front). start_y is the rear (small) end."""
    import math as _m
    length = start_y - end_y
    end_radius = start_radius + length * _m.tan(_m.radians(half_angle_deg))
    # makeCone base at z=0 radius radius_bottom; rotate so axis points to -Y: +Z -> -Y
    solid = cq.Solid.makeCone(start_radius, end_radius, length)
    wp = cq.Workplane(obj=solid).rotate((0, 0, 0), (1, 0, 0), 90)
    return wp.translate((x, start_y, z))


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


def cone_along_vector(radius_start, radius_end, height, direction, start):
    """Cone/frustum whose local +Z axis runs along direction from start."""
    vec = np.array(direction, dtype=float)
    vec = vec / np.linalg.norm(vec)
    z = np.array([0.0, 0.0, 1.0])
    axis = np.cross(z, vec)
    n = np.linalg.norm(axis)
    obj = cq.Workplane(obj=cq.Solid.makeCone(float(radius_start), float(radius_end), float(height)))
    if n > 1e-9:
        angle = math.degrees(math.acos(max(-1.0, min(1.0, float(np.dot(z, vec))))))
        obj = obj.rotate((0, 0, 0), tuple(axis), angle)
    elif vec[2] < 0:
        obj = obj.rotate((0, 0, 0), (1, 0, 0), 180)
    return obj.translate(tuple(float(v) for v in start))


def unit(vec):
    arr = np.asarray(vec, dtype=float)
    return arr / np.linalg.norm(arr)


def oriented_box(size, center, x_axis, y_axis, z_axis):
    """Axis-aligned box in a local frame, centred at ``center``."""
    plane = cq.Plane(
        origin=tuple(float(v) for v in center),
        xDir=tuple(float(v) for v in unit(x_axis)),
        normal=tuple(float(v) for v in unit(z_axis)),
    )
    return cq.Workplane(plane).box(float(size[0]), float(size[1]), float(size[2]), centered=True)


def oriented_cylinder(radius, height, center, z_axis):
    plane = cq.Plane(
        origin=tuple(float(v) for v in center),
        xDir=(1.0, 0.0, 0.0),
        normal=tuple(float(v) for v in unit(z_axis)),
    )
    return cq.Workplane(plane).cylinder(float(height), float(radius), centered=True)


def frame_transform(x_axis, y_axis, z_axis, center):
    transform = np.eye(4)
    transform[:3, 0] = unit(x_axis)
    transform[:3, 1] = unit(y_axis)
    transform[:3, 2] = unit(z_axis)
    transform[:3, 3] = np.asarray(center, dtype=float)
    return transform


def rounded_rect_prism(width, height, corner_radius, length, center, x_axis, z_axis):
    """Rounded-rectangle prism in a CadQuery plane.

    The rectangle width lies along ``x_axis`` and the prism normal along
    ``z_axis``.  ``length`` is the total extrusion length centred at ``center``.
    """
    plane = cq.Plane(
        origin=tuple(float(v) for v in center),
        xDir=tuple(float(v) for v in unit(x_axis)),
        normal=tuple(float(v) for v in unit(z_axis)),
    )
    x = float(width) / 2.0
    y = float(height) / 2.0
    r = float(corner_radius)
    solid = (
        cq.Workplane(plane)
        .moveTo(-x + r, -y)
        .lineTo(x - r, -y)
        .radiusArc((x, -y + r), -r)
        .lineTo(x, y - r)
        .radiusArc((x - r, y), -r)
        .lineTo(-x + r, y)
        .radiusArc((-x, y - r), -r)
        .lineTo(-x, -y + r)
        .radiusArc((-x + r, -y), -r)
        .close()
        .extrude(float(length) / 2.0, both=True)
    )
    if not solid.val().isValid():
        raise ValueError("invalid rounded rectangle prism")
    return solid


def rounded_rect_wire(width, height, corner_radius, plane):
    x = float(width) / 2.0
    y = float(height) / 2.0
    r = float(corner_radius)
    return (
        cq.Workplane(plane)
        .moveTo(-x + r, -y)
        .lineTo(x - r, -y)
        .radiusArc((x, -y + r), -r)
        .lineTo(x, y - r)
        .radiusArc((x - r, y), -r)
        .lineTo(-x + r, y)
        .radiusArc((-x, y - r), -r)
        .lineTo(-x, -y + r)
        .radiusArc((-x + r, -y), -r)
        .close()
        .val()
    )


def rounded_rect_frustum(
    rear_size,
    front_size,
    corner_radius,
    length,
    center,
    x_axis,
    z_axis,
):
    """Ruled rounded-rectangle frustum centred on ``center``.

    ``rear_size`` is the sensor-side cross-section and ``front_size`` the
    outward cross-section.  Both are (width, height), with width along x_axis.
    """
    z = unit(z_axis)
    x = unit(x_axis)
    center = np.asarray(center, dtype=float)
    half = float(length) / 2.0
    wires = []
    for sign, size in ((-1.0, rear_size), (1.0, front_size)):
        plane = cq.Plane(
            origin=tuple(float(v) for v in center + z * (sign * half)),
            xDir=tuple(float(v) for v in x),
            normal=tuple(float(v) for v in z),
        )
        wires.append(rounded_rect_wire(size[0], size[1], corner_radius, plane))
    solid = cq.Workplane(obj=cq.Solid.makeLoft(wires, True))
    if not solid.val().isValid():
        raise ValueError("invalid rounded rectangle frustum")
    return solid


def mesh_oriented_box(size, center, x_axis, y_axis, z_axis):
    mesh = trimesh.creation.box(tuple(float(v) for v in size))
    mesh.apply_transform(frame_transform(x_axis, y_axis, z_axis, center))
    return mesh


def mesh_path_tube(points, radius, sections=16):
    """Watertight capsule-chain envelope for a cable/harness reference path."""
    pieces = []
    pts = [np.asarray(p, dtype=float) for p in points]
    for a, b in zip(pts[:-1], pts[1:], strict=False):
        vec = b - a
        length = float(np.linalg.norm(vec))
        if length < 1e-6:
            continue
        cyl = trimesh.creation.cylinder(radius=radius, height=length, sections=sections)
        cyl.apply_transform(trimesh.geometry.align_vectors([0.0, 0.0, 1.0], vec / length))
        cyl.apply_translation((a + b) / 2.0)
        pieces.append(cyl)
    for p in pts:
        pieces.append(trimesh.creation.icosphere(subdivisions=2, radius=radius).copy().apply_translation(p))
    if len(pieces) == 1:
        return pieces[0]
    return trimesh.boolean.union(pieces, engine="manifold")


def tof_sensor_frame():
    """Carrier-local frame: long board axis, short board axis, optical normal."""
    tilt = math.radians(P.tof_tilt_down_deg)
    yaw = math.radians(P.tof_yaw_left_deg)
    roll = math.radians(P.tof_roll_deg)
    optical = unit((
        -math.sin(yaw) * math.cos(tilt),
        -math.cos(yaw) * math.cos(tilt),
        -math.sin(tilt),
    ))
    horizontal0 = unit((math.cos(yaw), -math.sin(yaw), 0.0))
    vertical0 = unit(np.cross(optical, horizontal0))
    if vertical0[2] < 0.0:
        vertical0 = -vertical0
    long_axis = unit(horizontal0 * math.cos(roll) + vertical0 * math.sin(roll))
    short_axis = unit(-horizontal0 * math.sin(roll) + vertical0 * math.cos(roll))
    return long_axis, short_axis, optical


def tof_zone_frame():
    """VL53L5CX zone axes: horizontal Tx-Rx axis, vertical zone axis, optical.

    On the Pololu carrier the sensor's horizontal (receiver-to-emitter) axis
    runs across the 12.7 mm short board dimension.  The zone vertical axis is
    therefore the 17.8 mm long board dimension.  Its sign is not arbitrary:
    in the device top view, (receiver-to-emitter) x (device-up) points along
    the outward optical axis.  The mechanical frame satisfies
    long x short = optical, so with +short defined as receiver-to-emitter,
    device-up is -long.  This sign determines which raw ZoneID rows are the
    physical table-side rows after the receiver-lens image flip.
    """
    long_axis, short_axis, optical = tof_sensor_frame()
    return short_axis, -long_axis, optical


def tof_optical_centers():
    """Receiver/emitter optical centres on the exposed sensor surface."""
    long_axis, short_axis, optical = tof_sensor_frame()
    center = np.asarray(P.tof_center, dtype=float)
    surface_offset = P.tof_carrier_envelope_thickness_mm / 2.0

    def at(offset_xv):
        x_off, v_off = offset_xv
        return center + long_axis * x_off + short_axis * v_off + optical * surface_offset

    return {
        "rx": at(P.tof_rx_offset_xv_mm),
        "tx": at(P.tof_tx_offset_xv_mm),
    }


def tof_local_point(x, v, n):
    x_axis, vertical, optical = tof_sensor_frame()
    center = np.asarray(P.tof_center, dtype=float)
    return tuple(center + x_axis * x + vertical * v + optical * n)


def tof_eye_geometry():
    """Rounded-rectangular ToF eye in the spherical cosmetic skin.

    The bore centre is approximately at the optical-axis hit point in Z and
    shifted in X toward the midpoint of the separate Rx/Tx optical centres.
    Its size was selected against both the 45 x 45 deg detection envelope and
    ST's 55.5 x 61 deg collector-exclusion envelope while preserving at least
    2 mm of projected edge separation from the camera boss.
    """
    _, _, optical = tof_sensor_frame()
    center = np.asarray(P.tof_center, dtype=float)
    sphere_center = np.array([0.0, 0.0, P.cosmetic_sphere_center_z])

    def forward_sphere_distance(origin, direction, radius):
        oc = origin - sphere_center
        aa = float(np.dot(direction, direction))
        bb = 2.0 * float(np.dot(oc, direction))
        cc = float(np.dot(oc, oc) - radius**2)
        root = math.sqrt(max(0.0, bb * bb - 4.0 * aa * cc))
        return max((-bb + s * root) / (2.0 * aa) for s in (-1.0, 1.0))

    axis_t = forward_sphere_distance(center, optical, P.cosmetic_outer_radius)
    inner_axis_t = forward_sphere_distance(
        center,
        optical,
        P.cosmetic_outer_radius - P.cosmetic_wall,
    )
    axis_eye = center + optical * axis_t

    eye_x, eye_z = P.tof_eye_center_xz_mm
    dz = eye_z - P.cosmetic_sphere_center_z
    yy = P.cosmetic_outer_radius**2 - eye_x * eye_x - dz * dz
    if yy <= 0.0:
        raise ValueError("ToF eye centre is outside the cosmetic sphere")
    eye = np.array([eye_x, -math.sqrt(yy), eye_z], dtype=float)
    normal = unit(eye - sphere_center)

    return {
        "center": eye,
        "normal": normal,
        "axis_center": axis_eye,
        "axis_distance_mm": axis_t,
        "inner_axis_distance_mm": inner_axis_t,
        "width_mm": P.tof_eye_width_mm,
        "height_mm": P.tof_eye_height_mm,
        "corner_radius_mm": P.tof_eye_corner_radius_mm,
    }


def tof_eye_tangent_frame():
    """Eye centre, shell normal, and rounded-rectangle tangent axes."""
    eye = tof_eye_geometry()
    normal = np.asarray(eye["normal"], dtype=float)
    _, short_axis, _ = tof_sensor_frame()
    width_axis = short_axis - normal * float(np.dot(short_axis, normal))
    width_axis = unit(width_axis)
    height_axis = unit(np.cross(normal, width_axis))
    return eye, normal, width_axis, height_axis


def tof_rect_eye_cutter():
    """Deep rounded-rectangle skin bore centred on the local shell normal.

    Width follows the receiver-to-emitter direction projected into the shell
    tangent plane.  The cutter intentionally continues beyond the nominal thin
    wall because oblique edge rays cross the curved shell well behind the outer
    surface.
    """
    eye, normal, width_axis, _height_axis = tof_eye_tangent_frame()
    outside = 0.60
    inward_depth = P.tof_eye_inward_depth_mm
    length = outside + inward_depth
    center = tuple(
        eye["center"] + normal * (outside - length / 2.0)
    )
    solid = rounded_rect_prism(
        P.tof_eye_width_mm,
        P.tof_eye_height_mm,
        P.tof_eye_corner_radius_mm,
        length,
        center,
        width_axis,
        normal,
    )
    if not solid.val().isValid():
        raise ValueError("invalid ToF rectangular eye cutter")
    return solid


def tof_shell_mount_frame():
    """Tangent frame at the reinforced ToF wire/mount location on the dome."""
    x0, y0, z0 = 0.0, -15.0, 49.0
    rr = P.cosmetic_outer_radius**2 - x0 * x0 - (z0 - P.cosmetic_sphere_center_z) ** 2
    y_surface = -math.sqrt(max(rr, 0.0))
    surface = np.array([x0, y_surface, z0])
    normal = unit((surface - np.array([0.0, 0.0, P.cosmetic_sphere_center_z])) / P.cosmetic_outer_radius)
    tangent = unit(np.cross(normal, (1.0, 0.0, 0.0)))
    if tangent[2] < 0.0:
        tangent = -tangent
    return surface, np.array([1.0, 0.0, 0.0]), tangent, normal


def tof_wire_shell_frame():
    """Local shell frame for the low VL53L5CX harness grommet."""
    z = 43.5
    dz = z - P.cosmetic_sphere_center_z
    y = -math.sqrt(max(0.0, P.cosmetic_outer_radius**2 - dz * dz))
    surface = np.array([0.0, y, z], dtype=float)
    center = np.array([0.0, 0.0, P.cosmetic_sphere_center_z])
    normal = unit(surface - center)
    x_axis = np.array([1.0, 0.0, 0.0])
    tangent = unit(np.cross(normal, x_axis))
    return surface, x_axis, tangent, normal


def antenna_socket_geometry():
    x, y = P.antenna_socket_xy
    rr = P.cosmetic_outer_radius**2 - x * x - y * y
    roof_z = P.cosmetic_sphere_center_z + math.sqrt(max(rr, 0.0))
    socket_top_z = roof_z + P.antenna_socket_height_mm - 1.0
    bore_bottom_z = socket_top_z - P.antenna_plug_depth_mm
    mast_top_z = roof_z + P.antenna_mast_height_above_dome_mm
    return {
        "x": x,
        "y": y,
        "roof_z": roof_z,
        "socket_top_z": socket_top_z,
        "bore_bottom_z": bore_bottom_z,
        "mast_top_z": mast_top_z,
        "mast_length_mm": mast_top_z - bore_bottom_z,
    }


def ballast_spec():
    volume_mm3 = math.pi * P.ballast_radius_mm**2 * P.ballast_height_mm
    return {
        "center": P.ballast_center,
        "radius_mm": P.ballast_radius_mm,
        "height_mm": P.ballast_height_mm,
        "density_g_cm3": P.ballast_density_g_cm3,
        "volume_mm3": volume_mm3,
        "mass_g": volume_mm3 * P.ballast_density_g_cm3 / 1000.0,
    }


def make_tof_retention_cradle():
    """Core-integrated U-pocket for the internal VL53L5CX carrier.

    The carrier slides into the open +sensor-vertical end before the cosmetic
    shell is fitted.  Nominal clearance is 0.2 mm per side.  Retention does
    not use flexing printed tabs: a thin compressed foam/adhesive pad on the
    back plate holds the carrier after insertion, which is appropriate for PLA.
    """
    x_axis, vertical, optical = tof_sensor_frame()
    center = np.asarray(P.tof_center, dtype=float)
    clear = P.tof_pocket_clearance_mm
    wall = P.tof_retention_wall_mm
    hw = P.tof_carrier_width_mm / 2.0
    hh = P.tof_carrier_height_mm / 2.0
    ht = P.tof_carrier_envelope_thickness_mm / 2.0

    def at(x, v, n):
        return center + x_axis * x + vertical * v + optical * n

    def ob(size, x, v, n):
        return oriented_box(size, at(x, v, n), x_axis, vertical, optical)

    cavity_x = hw + clear
    cavity_v = hh + clear
    back_inner = -(ht + clear)
    back_outer = back_inner - 1.4
    front_inner = ht + clear
    front_outer = front_inner + 0.75
    rail_outer_x = cavity_x + wall
    rail_center_x = cavity_x + wall / 2.0
    end_outer_v = cavity_v + wall
    end_center_v = cavity_v + wall / 2.0

    pieces = [
        # Back plate: 1.4 mm thick, outside the carrier by the nominal pocket clearance.
        ob((2.0 * rail_outer_x, 2.0 * cavity_v, 1.4), 0.0, 0.0, (back_inner + back_outer) / 2.0),
    ]
    # Side rails run the full slide-in length and are 1.3 mm thick.
    rail_front_outer = max(front_outer, P.tof_baffle_front_n_mm)
    rail_v_len = end_outer_v + cavity_v
    rail_v_center = (end_outer_v - cavity_v) / 2.0
    rail_n_center = (back_outer + rail_front_outer) / 2.0
    rail_n_len = rail_front_outer - back_outer
    for sx in (-1.0, 1.0):
        pieces.append(
            ob((wall, rail_v_len, rail_n_len), sx * rail_center_x, rail_v_center, rail_n_center)
        )
    # Closed end opposite the insertion direction.
    pieces.append(
        ob((2.0 * rail_outer_x, wall, rail_n_len), 0.0, -end_center_v, rail_n_center)
    )
    # Front edge lips retain the board in the optical direction without entering
    # the 0.2 mm clearance envelope.  The +v end remains open for insertion.
    lip_n_center = front_inner + 0.75 / 2.0
    lip_v_len = 2.0 * cavity_v - wall
    lip_v_center = -wall / 2.0
    for sx in (-1.0, 1.0):
        pieces.append(
            ob((0.8, lip_v_len, 0.75), sx * (cavity_x - 0.4), lip_v_center, lip_n_center)
        )
    pieces.append(
        ob((2.0 * cavity_x, 0.8, 0.75), 0.0, -(cavity_v - 0.4), lip_n_center)
    )
    # The open end remains unobstructed for insertion.  PLA is too brittle for
    # the former thin snap-gate tabs, so final retention is the compressed
    # foam/adhesive pad described above rather than a printed flexure.

    # Forward optical baffle.  It is part of the black functional core and is
    # positioned close in front of the purchased module, so the green solder
    # mask of the Pololu carrier is not the dominant visible face of the eye.
    # The plate is above the carrier insertion envelope and is supported by
    # the extended side rails; only its rounded-rectangle optical aperture is
    # open.  The outer blank dimensions are in (long-board, short-board,
    # normal) cradle coordinates; aperture width follows the receiver-to-
    # emitter (short-board) direction.
    baffle_front = P.tof_baffle_front_n_mm
    baffle_thickness = P.tof_baffle_thickness_mm
    baffle_center_n = baffle_front - baffle_thickness / 2.0
    baffle = ob(
        (P.tof_baffle_long_mm, P.tof_baffle_short_mm, baffle_thickness),
        0.0,
        0.0,
        baffle_center_n,
    )
    aperture_x = (P.tof_rx_offset_xv_mm[0] + P.tof_tx_offset_xv_mm[0]) / 2.0
    aperture_v = (P.tof_rx_offset_xv_mm[1] + P.tof_tx_offset_xv_mm[1]) / 2.0
    aperture_center = at(aperture_x, aperture_v, baffle_center_n)
    aperture = rounded_rect_frustum(
        (P.tof_baffle_aperture_rear_width_mm, P.tof_baffle_aperture_rear_height_mm),
        (P.tof_baffle_aperture_width_mm, P.tof_baffle_aperture_height_mm),
        P.tof_baffle_aperture_corner_radius_mm,
        baffle_thickness + 0.1,
        aperture_center,
        vertical,
        optical,
    )
    pieces.append(baffle.cut(aperture))

    # Three short cylindrical roots tie the floating pocket into the tray front
    # wall without entering the electronics cavity (their +Y ends stop inside
    # the 1.4 mm wall).  Diameter 3.4 mm is a drop-load root-cause fix: the
    # previous Ø2.8 mm cantilevers produced the largest mesh-resolved bending
    # stress in the hollow-core drop FEA.
    roots = []
    for lx, lv in ((-7.0, -3.0), (0.0, -3.0), (7.0, -3.0)):
        a = at(lx, lv, back_outer)
        b = np.array([a[0], -19.35, a[2]])
        vec = b - a
        length = float(np.linalg.norm(vec))
        if length > 0.1:
            roots.append(cylinder_along_vector(P.tof_root_radius_mm, length + 0.25, vec, tuple((a + b) / 2.0)))
    cradle = union_all([*pieces, *roots])

    # The shell's circular camera boss is fixed purchased-camera packaging on
    # the opposite side of the face.  The forward cradle is the adaptable
    # printed part, so its camera-facing edge is relieved around the boss
    # envelope instead of relying on hidden nominal interference.
    boss_clearance_radius = P.camera_boss_outer_radius_mm + 0.3
    boss_cut_front_y = P.camera_boss_front_y - 0.3
    boss_cut_rear_y = P.camera_boss_rear_y + 0.3
    cradle = cradle.cut(
        cyl_y(
            boss_clearance_radius,
            boss_cut_rear_y - boss_cut_front_y,
            (
                P.camera_center_x,
                (boss_cut_front_y + boss_cut_rear_y) / 2.0,
                P.camera_center_z,
            ),
        )
    )

    # The correctly oriented carrier reaches close to the flared lower shell.
    # Keep the printed alignment cradle inside the neck-clearance cylinder in
    # that low band instead of letting the outer rail/lip corners touch the
    # shell.  This removes only the extreme printed-corner material; the
    # purchased carrier envelope itself is unchanged.
    low_band = box((92.0, 92.0, 6.0), (0.0, 0.0, 1.7))
    neck_clearance = cyl_z(
        P.cosmetic_neck_inner_radius - 0.5,
        6.0,
        (0.0, 0.0, 1.7),
    )
    cradle = cradle.cut(low_band.cut(neck_clearance))
    return cradle


def microphone_port_center():
    return (
        P.xiao_center[0] + P.microphone_offset_xy[0],
        P.xiao_center[1] + P.microphone_offset_xy[1],
        P.xiao_center[2] + P.xiao_sense_size[2] / 2.0,
    )


def cosmetic_inner_surface_z(x, y):
    inner_radius = P.cosmetic_outer_radius - P.cosmetic_wall
    return P.cosmetic_sphere_center_z + math.sqrt(max(0.0, inner_radius * inner_radius - x * x - y * y))


def cosmetic_outer_surface_z(x, y):
    outer_radius = P.cosmetic_outer_radius
    return P.cosmetic_sphere_center_z + math.sqrt(max(0.0, outer_radius * outer_radius - x * x - y * y))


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


def microphone_shell_port_geometry():
    """Single exterior microphone port, normal to the spherical cosmetic dome."""
    target_x, target_y, _ = microphone_port_center()
    chimney_top_z = microphone_duct_dimensions()["top_z"]
    x, y = target_x, target_y
    residual = 0.0
    for _iteration in range(12):
        z = cosmetic_outer_surface_z(x, y)
        normal = np.array([x, y, z - P.cosmetic_sphere_center_z], dtype=float) / P.cosmetic_outer_radius
        along_axis = (chimney_top_z - z) / normal[2]
        residual_x = x + normal[0] * along_axis - target_x
        residual_y = y + normal[1] * along_axis - target_y
        residual = math.hypot(residual_x, residual_y)
        x -= residual_x
        y -= residual_y
        if residual < 1e-9:
            break
    if residual >= 1e-6:
        raise ValueError("microphone shell-port alignment did not converge")
    z = cosmetic_outer_surface_z(x, y)
    surface = np.array([x, y, z], dtype=float)
    sphere_center = np.array([0.0, 0.0, P.cosmetic_sphere_center_z])
    normal = unit(surface - sphere_center)
    radius = P.microphone_shell_port_diameter / 2.0
    return {
        "center": tuple(float(v) for v in surface),
        "normal": tuple(float(v) for v in normal),
        "radius_mm": float(radius),
        "diameter_mm": float(P.microphone_shell_port_diameter),
        "axis_tilt_from_vertical_deg": float(math.degrees(math.acos(max(-1.0, min(1.0, normal[2]))))),
        "outer_xy_offset_from_duct_mm": float(math.hypot(x - target_x, y - target_y)),
        "axis_error_at_chimney_top_mm": float(residual),
    }


def microphone_hole_pattern():
    center = microphone_shell_port_geometry()["center"]
    return [(center[0], center[1], P.microphone_shell_port_diameter / 2.0)]


def validate_microphone_hole_antenna_clearance():
    antenna = antenna_socket_geometry()
    socket_radius = P.antenna_socket_diameter_mm / 2.0
    clearances = []
    for hx, hy, hole_radius in microphone_hole_pattern():
        clearances.append(math.hypot(hx - antenna["x"], hy - antenna["y"]) - socket_radius - hole_radius)
    if min(clearances) < 0.5:
        raise ValueError("microphone port is too close to the antenna socket")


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
    camera_housing = cyl_y(
        P.camera_pod_radius,
        P.camera_pod_depth,
        (P.camera_center_x, camera_center_y, P.camera_center_z),
    )
    neck_front_y = P.camera_pod_front_y + P.camera_pod_depth - 0.4
    neck_height = P.camera_neck_rear_y - neck_front_y
    camera_neck = cyl_y(
        P.camera_neck_radius,
        neck_height,
        (P.camera_center_x, (neck_front_y + P.camera_neck_rear_y) / 2.0, P.camera_center_z),
    )
    camera_pod = camera_housing.union(camera_neck)

    # The low bridge ties the tray into the circular magnetic base.  The
    # forward camera housing reaches the tray through its own 10.4 mm diameter
    # neck, avoiding the much heavier v6 rectangular camera bridge.
    bridge = box((30.0, 17.0, 8.0), (-1.0, -14.0, 8.0))
    core = union_all([base, tray, camera_pod, bridge])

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

    # v6.1 has no production lead-ballast pocket.  The optional interface is
    # retained for experiments, but zero-height production ballast leaves the
    # low core base solid instead of carrying an empty stress-concentrating pocket.
    ballast = ballast_spec()
    if ballast["mass_g"] > 0.0:
        bx, by, bz = ballast["center"]
        pocket_bottom = bz - P.ballast_height_mm / 2.0
        pocket_top = cavity_bottom + 0.05
        pocket_h = pocket_top - pocket_bottom
        core = core.cut(
            cyl_z(
                P.ballast_radius_mm + 0.15,
                pocket_h,
                (bx, by, (pocket_bottom + pocket_top) / 2.0),
            )
        )

    # Side entry slot for the VL53L5CX harness.  The tray roof remains solid;
    # the harness enters through the +X wall below the roof and above the
    # battery/XIAO envelopes.
    core = core.cut(
        box(
            (4.4, 5.0, 3.6),
            (P.tray_width / 2.0 - P.wall / 2.0, -12.0, 28.5),
        )
    )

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
    # v6 conical lens aperture: starts behind the lens front and opens forward
    # at 50 deg half-angle so the lens diagonal FOV is not clipped.
    core = core.cut(
        camera_aperture_cone(
            P.camera_pod_front_y + 2.2,
            P.camera_pod_front_y - 14.0,
            P.camera_aperture_rear_radius,
            P.camera_aperture_half_angle,
            P.camera_center_x,
            P.camera_center_z,
        )
    )
    # FPC exit relief below the camera module.
    # v6: the pod moved forward; keep the relief's front end 1.4 mm behind the
    # pod front face so no 0.3 mm skin remains (v5 skin was 0.8 mm).
    relief_rear_y = cam_pocket_center_y + 0.8 + (cam_pocket_depth + 2.0) / 2.0
    relief_front_y = P.camera_pod_front_y + 1.4
    core = core.cut(
        box(
            (5.5, relief_rear_y - relief_front_y, 8.0),
            (P.camera_center_x, (relief_rear_y + relief_front_y) / 2.0, P.camera_center_z - 6.0),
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
    reinforcements = [duct]
    collar_h = P.microphone_collar_top_z - P.tray_top_z
    if collar_h > 0.0 and P.microphone_collar_base_radius > P.microphone_duct_outer_radius + 0.01:
        collar = cone_z(
            P.microphone_collar_base_radius,
            P.microphone_duct_outer_radius,
            collar_h,
            P.tray_top_z,
        ).translate((mic["center_x"], mic["center_y"], 0.0))
        reinforcements.append(collar)
    if P.roof_cross_rib_width > 0.0 and P.roof_cross_rib_height > 0.0:
        rib_z = P.tray_top_z + P.roof_cross_rib_height / 2.0 - 0.2
        cross_rib = box(
            (P.tray_width - 0.4, P.roof_cross_rib_width, P.roof_cross_rib_height),
            (0.0, mic["center_y"], rib_z),
        )
        reinforcements.append(cross_rib)
    core = core.union(union_all(reinforcements))
    core = core.cut(
        cyl_z(
            P.microphone_duct_inner_radius,
            mic_h + 0.8,
            (mic["center_x"], mic["center_y"], mic_center_z),
        )
    )

    # Rear cover screw bosses: four M2 self-tapping posts tied into the tray's
    # side/top/bottom walls.  The cover itself is a separate printed part.
    # AID-35 fix: moved inward/down so the rear-cover holes are closed circles
    # with >= 1.8 mm edge wall; lower bosses drop below the XIAO stack.
    boss_positions = []
    for x in (-COVER_BOSS_X, COVER_BOSS_X):
        for z in (COVER_BOSS_Z_LOW, COVER_BOSS_Z_HIGH):
            boss_positions.append((x, z))
            boss = cyl_y(3.1, 5.8, (x, P.tray_rear_y - 4.7, z))
            core = core.union(boss)
            # Horizontal web tying the boss into the tray side wall (the
            # relocated boss no longer reaches x = +-20.6 by itself).
            sx = 1.0 if x > 0 else -1.0
            web_x0, web_x1 = abs(x), 21.3
            web = box((web_x1 - web_x0, 5.8, 2.0 * WEB_HALF_Z), (sx * (web_x0 + web_x1) / 2.0, P.tray_rear_y - 4.7, z))
            core = core.union(web)
            if z == COVER_BOSS_Z_HIGH:
                # Vertical web tying the upper boss into the tray roof.
                vweb = box((2.0 * WEB_HALF_Z, 5.8, 31.5 - z), (x, P.tray_rear_y - 4.7, (z + 31.5) / 2.0))
                core = core.union(vweb)
            core = core.cut(cyl_y(P.screw_pilot_m2 / 2.0, 6.5, (x, P.tray_rear_y - 4.0, z)))

    # Four radial M2 pilot holes in the circular base for the cosmetic shell's
    # radial screws.  Angles avoid the magnet centreline and the three pads.
    for angle in (45, 135, 225, 315):
        # v3: pilot shortened 6.5 -> 4.5 and shifted outward so the OUTER end
        # stays at rho 30.55 (mouth fully open) while the inner end moves
        # 24.05 -> 26.05, leaving a closed bottom above the sphere underside.
        d = np.array(radial_direction(angle), dtype=float)
        c0 = np.array(radial_point(P.base_radius - 3.2, angle, P.shell_screw_z), dtype=float)
        center = tuple(c0 + d * 1.0)
        core = core.cut(cylinder_along_vector(P.screw_pilot_m2 / 2.0, 4.5, radial_direction(angle), center))

    # Internal ToF pocket cantilevers forward from the tray front wall.  It is
    # part of the functional core, so the cosmetic shell carries no sensor load.
    core = core.union(make_tof_retention_cradle())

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


COVER_BOSS_X = 17.2
COVER_BOSS_Z_LOW = 8.5
COVER_BOSS_Z_HIGH = 27.3
WEB_HALF_Z = 1.6


def make_rear_cover():
    thickness = P.rear_cover_thickness
    width = P.tray_width - 2.0 * P.wall - 0.6
    z0 = P.tray_bottom_z + 1.8
    z1 = P.tray_top_z - P.wall - 0.3
    center_y = P.tray_rear_y - thickness / 2.0
    center_z = (z0 + z1) / 2.0
    cover = box((width, thickness, z1 - z0), (0, center_y, center_z))
    cover = cover.edges("|Y").fillet(2.0)
    for x in (-COVER_BOSS_X, COVER_BOSS_X):
        for z in (COVER_BOSS_Z_LOW, COVER_BOSS_Z_HIGH):
            cover = cover.cut(cyl_y(P.screw_clearance_m2 / 2.0, thickness + 1.0, (x, center_y, z)))

    # Centre top-edge notch for the Ø1.13 mm U.FL coax.  The 4.4 x 2.4 mm
    # notch is far from the four screw bosses and keeps the rear cover closed
    # apart from the small wire pass needed for the mast antenna feed.
    notch_depth = P.rear_cover_antenna_notch_depth_mm
    cover = cover.cut(
        box(
            (P.rear_cover_antenna_notch_width_mm, thickness + 0.6, notch_depth),
            (0.0, center_y, z1 - notch_depth / 2.0),
        )
    )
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
    rear_y = min(surface_y + depth - 0.65, surface_y + 4.5, P.camera_pod_front_y - 0.6)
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
        contour = union_all([dome, transition, flare, neck])
        fillet_radius = P.cosmetic_transition_fillet_radius_mm
        if fillet_radius > 0.0:
            circular_edges = []
            for edge in contour.val().Edges():
                if edge.geomType() != "CIRCLE":
                    continue
                bb = edge.BoundingBox()
                edge_radius = max(abs(bb.xmin), abs(bb.xmax), abs(bb.ymin), abs(bb.ymax))
                for z_target, radius_target in (
                    (P.cosmetic_neck_top_z, P.cosmetic_neck_outer_radius),
                    (P.cosmetic_flare_top_z, transition_radius),
                ):
                    if (
                        abs(bb.zmin - z_target) < 1e-4
                        and abs(bb.zmax - z_target) < 1e-4
                        and abs(edge_radius - radius_target) < 0.25
                    ):
                        circular_edges.append(edge)
                        break
            if len(circular_edges) != 2:
                raise RuntimeError(f"cosmetic contour fillet edge selection found {len(circular_edges)} edges")
            contour = cq.Workplane(obj=contour.val().fillet(fillet_radius, circular_edges))
        return contour

    # Offset the complete outer contour as one CAD shell.  Unlike subtracting
    # a horizontally inset copy, this preserves the nominal wall normal to the
    # shallow flared collar, so the dome cannot separate from the neck in print.
    # The lowest neck face is removed so the core can enter.
    base_outer_contour = outer_contour()
    shell = base_outer_contour.faces("<Z").shell(-wall)
    reinforcement_thickness = P.cosmetic_lower_reinforcement_thickness_mm
    if reinforcement_thickness > 0.0:
        reinforced = base_outer_contour.faces("<Z").shell(-(wall + reinforcement_thickness))
        reinforcement_bottom_z = P.cosmetic_neck_bottom_z - 1.0
        reinforcement_top_z = P.cosmetic_lower_reinforcement_top_z
        reinforcement_region = box(
            (
                2.5 * P.cosmetic_outer_radius,
                2.5 * P.cosmetic_outer_radius,
                reinforcement_top_z - reinforcement_bottom_z,
            ),
            (0.0, 0.0, (reinforcement_top_z + reinforcement_bottom_z) / 2.0),
        )
        shell = shell.union(reinforced.intersect(reinforcement_region, clean=False), clean=False)

    # Keep the decorative lower rim clear of the rolling sphere.  The rim thus
    # follows the Ø150 mm curvature instead of becoming a second friction ring.
    shell = cut_for_sphere(shell, 1.20)

    # Compact circular camera boss.  The old 33 mm trim bezel is gone; this
    # 18.0 mm boss provides clearance around the fixed camera support core
    # behind the curved dome.  Its visible aperture is coaxial
    # with the purchased 3.0 mm lens rim and leaves a uniform 0.32 mm radial
    # clearance.  The front plate is flat normal to the camera axis, so the
    # aperture depth is uniform instead of becoming a crescent on the sphere.
    shell_camera_radius = P.camera_lens_radius_mm + P.camera_shell_lens_clearance_mm
    boss_height = P.camera_boss_rear_y - P.camera_boss_front_y
    boss_center_y = (P.camera_boss_front_y + P.camera_boss_rear_y) / 2.0
    boss = cyl_y(
        P.camera_boss_outer_radius_mm,
        boss_height,
        (P.camera_center_x, boss_center_y, P.camera_center_z),
    )
    cavity_front_y = P.camera_boss_front_y + P.camera_boss_front_plate_mm
    cavity_rear_y = P.camera_boss_rear_y + 0.6
    boss = boss.cut(
        cyl_y(
            P.camera_boss_inner_radius_mm,
            cavity_rear_y - cavity_front_y,
            (P.camera_center_x, (cavity_front_y + cavity_rear_y) / 2.0, P.camera_center_z),
        )
    )
    aperture_cutter = cyl_y(
        shell_camera_radius,
        20.0,
        (P.camera_center_x, -41.0, P.camera_center_z),
    )
    boss = boss.cut(aperture_cutter)
    shell = shell.cut(
        cyl_y(
            P.camera_boss_inner_radius_mm,
            20.0,
            (P.camera_center_x, -41.0, P.camera_center_z),
        )
    )
    shell = shell.union(boss)


    # Single clean microphone port in the cosmetic dome.  Cutting normal to
    # the spherical skin keeps the visible opening circular rather than making
    # a vertical bore intersect the curved shell as a ragged ellipse.  The
    # Ø3.0 mm port is smaller than the Ø3.6 mm acoustic bore, so the chimney
    # rim is not exposed as a light-coloured patch through the opening.
    port = microphone_shell_port_geometry()
    port_normal = np.array(port["normal"], dtype=float)
    port_center = np.array(port["center"], dtype=float)
    cutter_height = 5.0
    cutter_center = port_center - port_normal * (cutter_height / 2.0 - 1.0)
    shell = shell.cut(
        cylinder_along_vector(
            port["radius_mm"],
            cutter_height,
            port_normal,
            tuple(float(v) for v in cutter_center),
        )
    )

    # Internal VL53L5CX eye.  A localized contour-following reinforcement is
    # hidden inside the shell around the deep rounded-rectangle bore.  It is
    # cut from the same offset shell as the lower reinforcement, so no external
    # plateau or visible reinforcement ring is added.  The aperture cutter runs
    # after the reinforcement, keeping the purchased-sensor optical opening exact.
    eye = tof_eye_geometry()
    if P.tof_eye_reinforcement_thickness_mm > 0.0:
        eye_frame, eye_normal, eye_width_axis, eye_height_axis = tof_eye_tangent_frame()
        eye_reinforced = base_outer_contour.faces("<Z").shell(-(wall + P.tof_eye_reinforcement_thickness_mm))
        camera_width_margin = P.tof_eye_reinforcement_margin_width_camera_mm
        outer_width_margin = P.tof_eye_reinforcement_margin_width_outer_mm
        upper_margin = P.tof_eye_reinforcement_margin_upper_mm
        lower_margin = P.tof_eye_reinforcement_margin_lower_mm
        eye_patch_width = P.tof_eye_width_mm + camera_width_margin + outer_width_margin
        eye_patch_height = P.tof_eye_height_mm + upper_margin + lower_margin
        eye_patch_center = (
            np.asarray(eye_frame["center"], dtype=float)
            + np.asarray(eye_width_axis, dtype=float) * ((camera_width_margin - outer_width_margin) / 2.0)
            + np.asarray(eye_height_axis, dtype=float) * ((upper_margin - lower_margin) / 2.0)
            - np.asarray(eye_normal, dtype=float) * 2.0
        )
        eye_footprint = rounded_rect_prism(
            eye_patch_width,
            eye_patch_height,
            min(P.tof_eye_corner_radius_mm + min(camera_width_margin, outer_width_margin, upper_margin, lower_margin), eye_patch_height / 2.0),
            8.0,
            eye_patch_center,
            eye_width_axis,
            eye_normal,
        )
        shell = shell.union(eye_reinforced.intersect(eye_footprint, clean=False), clean=False)
    shell = shell.cut(tof_rect_eye_cutter(), clean=False)

    # v6 wire-antenna mast socket.  The former two decorative rod sockets are
    # removed.  This stepped vertical bore accepts the separate mast plug and
    # continues as a Ø2.2 mm coax channel into the hollow shell interior.
    antenna = antenna_socket_geometry()
    ax, ay = antenna["x"], antenna["y"]
    roof_z = antenna["roof_z"]
    socket_bottom_z = roof_z - 1.0
    socket_center_z = socket_bottom_z + P.antenna_socket_height_mm / 2.0
    shell = shell.union(
        cyl_z(
            P.antenna_socket_diameter_mm / 2.0,
            P.antenna_socket_height_mm,
            (ax, ay, socket_center_z),
        ),
        clean=False,
    )
    plug_cutter_height = P.antenna_plug_depth_mm + 0.4
    shell = shell.cut(
        cyl_z(
            2.95 / 2.0,
            plug_cutter_height,
            (
                ax,
                ay,
                antenna["socket_top_z"] + 0.2 - plug_cutter_height / 2.0,
            ),
        ),
        clean=False,
    )
    shell = shell.cut(
        cyl_z(
            P.antenna_shell_coax_channel_diameter_mm / 2.0,
            14.0,
            (ax, ay, roof_z + 2.0),
        ),
        clean=False,
    )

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
            ),
            clean=False,
        )
    return shell



def make_antenna_mast():
    """Separate thin vertical mast for the U.FL-fed 31 mm wire monopole."""
    antenna = antenna_socket_geometry()
    bottom_z = antenna["bore_bottom_z"]
    top_z = antenna["mast_top_z"]
    height = top_z - bottom_z
    center_z = (top_z + bottom_z) / 2.0
    x, y = antenna["x"], antenna["y"]
    socket_top_z = antenna["socket_top_z"]
    tube_height = top_z - socket_top_z
    tube = cyl_z(
        P.antenna_mast_outer_diameter_mm / 2.0,
        tube_height,
        (x, y, socket_top_z + tube_height / 2.0),
    )
    plug = cyl_z(
        2.85 / 2.0,
        P.antenna_plug_depth_mm,
        (x, y, bottom_z + P.antenna_plug_depth_mm / 2.0),
    )
    mast = tube.union(plug)
    mast = mast.cut(
        cyl_z(
            P.antenna_mast_bore_diameter_mm / 2.0,
            height + 0.4,
            (x, y, center_z),
        )
    )
    return mast


def split_cosmetic_shell(shell):
    ysplit = P.cosmetic_split_y
    front_cutter = box((120.0, 90.0, 100.0), (0, ysplit - 45.0, 20.0))
    rear_cutter = box((120.0, 90.0, 100.0), (0, ysplit + 45.0, 20.0))
    front = shell.intersect(front_cutter, clean=False)
    rear = shell.intersect(rear_cutter, clean=False)
    return front, rear


def quadratic_bezier_points(a, c, b, count=5):
    a = np.asarray(a, dtype=float)
    c = np.asarray(c, dtype=float)
    b = np.asarray(b, dtype=float)
    return [
        tuple((1.0 - t) ** 2 * a + 2.0 * (1.0 - t) * t * c + t * t * b)
        for t in np.linspace(0.0, 1.0, count)
    ]


def tof_harness_points():
    """Dressed internal 4-wire harness centerline.

    The first point is just outside the carrier pocket's open +sensor-vertical
    end.  The bundle bends inboard behind the pocket, drops through the narrow
    corridor behind the camera pod while still in front of the tray, passes
    around the tray's +X lower/front corner, then enters the existing +X side
    slot below the solid tray roof.
    """
    carrier_exit = tof_local_point(0.0, 8.8, 0.0)
    return [
        carrier_exit,
        (-2.5, -35.0, 20.0),
        (-2.5, -32.8, 23.0),
        (-2.0, -30.0, 24.0),
        (0.0, -27.0, 23.0),
        (0.0, -27.0, 11.0),
        (4.0, -26.0, 10.5),
        (12.0, -24.0, 10.5),
        (18.0, -24.0, 11.2),
        (22.8, -24.0, 13.5),
        (25.2, -22.0, 18.0),
        (25.4, -18.0, 24.0),
        (25.2, -12.0, 28.5),
        (22.7, -12.0, 28.5),
        (20.5, -12.0, 28.5),
        (14.0, -12.2, 25.0),
        (8.0, -11.6, 22.6),
        (4.0, -11.2, 21.6),
    ]

def antenna_coax_points():
    antenna = antenna_socket_geometry()
    return [
        (6.0, 9.8, 18.5),
        (4.5, 10.8, 25.0),
        (0.0, 10.9, 29.3),
        (0.0, 13.4, 29.6),
        (2.0, 15.0, 34.0),
        (6.0, 15.0, 36.0),
        (8.5, 14.5, 41.0),
        (antenna["x"], antenna["y"], 44.5),
        (antenna["x"], antenna["y"], antenna["mast_top_z"] - 0.2),
    ]


def make_reference_meshes(core_info):
    refs = []
    camera_face_y = core_info["camera_face_y"]
    cam = trimesh.creation.box((8.0, P.camera_module_depth, 8.0))
    cam.apply_translation((P.camera_center_x, camera_face_y + P.camera_module_depth / 2.0, P.camera_center_z))
    lens = trimesh.creation.cylinder(radius=P.camera_lens_radius_mm, height=2.0, sections=32)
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

    # Pololu #3417 VL53L5CX carrier envelope.  The local frame is width in X,
    # long board axis in the tilted sensor-vertical direction, and thickness
    # along the forward/down optical axis.
    tof_x, tof_v, tof_n = tof_sensor_frame()
    tof = mesh_oriented_box(
        (
            P.tof_carrier_width_mm,
            P.tof_carrier_height_mm,
            P.tof_carrier_envelope_thickness_mm,
        ),
        P.tof_center,
        tof_x,
        tof_v,
        tof_n,
    )
    refs.append(("reference_vl53l5cx_pololu3417", tof))

    # Four-wire I2C harness envelope (3V3/GND/SDA/SCL).  The 1.6 mm diameter
    # conservative envelope represents the dressed flat 4 x 2 mm bundle after
    # bending, while the shell/core slots retain the specified 4 x 2 mm pass.
    refs.append(("reference_vl53l5cx_i2c_harness", mesh_path_tube(tof_harness_points(), 0.8)))

    ballast = ballast_spec()
    if ballast["mass_g"] > 0.0:
        ballast_mesh = trimesh.creation.cylinder(
            radius=ballast["radius_mm"],
            height=ballast["height_mm"],
            sections=48,
        )
        ballast_mesh.apply_translation(ballast["center"])
        refs.append(("reference_head_ballast", ballast_mesh))

    # U.FL/IPEX-1 pigtail: Ø1.13 mm coax plus a small bending envelope.  The
    # final 31 mm inside the mast is the stripped quarter-wave monopole.
    refs.append(
        (
            "reference_ufl_113mm_wire_antenna",
            mesh_path_tube(antenna_coax_points(), P.antenna_reference_envelope_radius_mm),
        )
    )

    # PTFE contact dots on the printed lands, shown as purchased sacrificial
    # pads.  The adhesive dots conform to the spherical-contour printed land:
    # their top face exactly follows that land and their bottom face is one
    # nominal pad thickness below it.  This is a contact model with zero solid
    # volume overlap, unlike a flat cylinder intersecting the curved land.
    pad_meshes = []
    for x, y in core_info["pad_positions"]:
        pad_radius = P.ptfe_pad_diameter / 2.0 - 0.2
        pad = trimesh.creation.cylinder(
            radius=pad_radius,
            height=P.ptfe_pad_thickness,
            sections=48,
        )
        vertices = pad.vertices.copy()
        for index, vertex in enumerate(vertices):
            world_x = x + float(vertex[0])
            world_y = y + float(vertex[1])
            land_z = sphere_surface_z(world_x, world_y) + P.pad_land_clearance
            vertices[index] = (
                world_x,
                world_y,
                land_z if vertex[2] > 0.0 else land_z - P.ptfe_pad_thickness,
            )
        pad = trimesh.Trimesh(vertices=vertices, faces=pad.faces.copy(), process=False)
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
            threshold = 50.0 if intentional_contact else 1e-9
            rows.append(
                {
                    "printed_part": printed_name,
                    "reference_part": ref_name,
                    "intersection_volume_mm3": None if volume is None else round(volume, 6),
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
        "camera": "#303030",
        "tof": "#101010",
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
3. **交換式BB-8風コスメティックシェル（本番=概念A「劇中ドーム」）**: 半球ドーム、短円筒/逆円錐の下部遷移、小型カメラポート、塗装/デカールで表現する周方向パネルライン、2本のアンテナソケットを持つ。front/rearの2分割で、機能コアを分解せず外装を変えやすくした。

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
| 旧LCD/メインアイ位置 | 開口・ベゼル・挿入部なし。外装シェルを連続面で閉じる |
| XIAO Sense envelope | {P.xiao_sense_size[0]:.1f}×{P.xiao_sense_size[1]:.1f}×{P.xiao_sense_size[2]:.1f}（カメラはFPCを展開） |
| DTP502035 LiPo envelope | {P.battery_size[0]:.1f}×{P.battery_size[1]:.1f}×{P.battery_size[2]:.1f} |
| JST-PH breakout envelope | {P.head_battery_breakout_size[0]:.1f}×{P.head_battery_breakout_size[1]:.1f}×{P.head_battery_breakout_size[2]:.1f}、中心{P.head_battery_breakout_center}、プラグ/線曲げは+Xへ10mm |
| XIAOマイク音孔中心 | x={microphone_port_center()[0]:.2f}、y={microphone_port_center()[1]:.2f}、z={microphone_port_center()[2]:.2f} |
| マイク音抜き穴 | 外装ドーム中央1×Ø1.8+周囲6×Ø1.4。コアはØ3.6の一体音響チムニー |
| コア基部 | 下部外径{(2*P.base_radius):.1f}、上部テーパ端外径{(2*P.base_taper_top_radius):.1f} |
| コア/外装ドームの公称クリアランス | {P.core_cosmetic_clearance:.2f} |
| コスメティックシェル | ドーム半径{P.cosmetic_outer_radius:.1f}、壁厚{P.cosmetic_wall:.2f}、ネック外径{(2*P.cosmetic_neck_outer_radius):.1f} |

磁石ギャップは、マスト側メモの「マスト磁石上面から球外面まで」に、頭部側磁石中心位置での球外面〜磁石面距離を加えた概算。オフセット磁石は球面に対して平面なので、内側縁での擦過を避ける0.35mmクリアランスを優先している。実測で弱すぎる場合は `magnet_edge_clearance` を0.25まで下げるか、磁石ポケットを局部球面に傾ける改版が必要。

## 重量 budget（v6.1の検証値はPLA密度1.24 g/cm³のSTL体積ベース。スライサー出力はサポート/ブリムを含む）

| 部品 | 概算重量(g) |
|---|---:|
"""
    for name, mass in mass_rows:
        content += f"| {name} | {mass:.1f} |\n"
    for name, mass in FIXED_HEAD_COMPONENT_MASS_G.items():
        content += f"| {name} | {mass:.1f} |\n"
    total_mass = sum(m for _, m in mass_rows) + sum(FIXED_HEAD_COMPONENT_MASS_G.values())
    content += f"| **合計（φ15コア構成）** | **{total_mass:.1f}** |\n"
    content += """
丸型LCD 13.0g、コア側ポケット、旧表示面の大型挿入部をすべて削除した。旧LCDがあった前面左上の外装は連続した平滑シェルで、大型の構造アイは印刷形状へ入れない。表の印刷部品重量は現行STL体積の概算で、検証ゲートはPLA密度1.24g/cm³の保守モデルを使う。実印刷後に実測へ置き換える。

φ20×5磁石×2はφ15×3より約15.8g重いため、従来の50〜60g目標ではφ15×3を本線とする。LCD削除後の推定46.16gはこの従来目標を下回る。軽量化自体は有利だが、磁気保持と走行安定性への影響は未検証なので、保持試験で必要と判明した場合だけ磁石・パッド・外装またはバラスト条件を再評価する。

## マイク音孔・頭部電池コネクタ

- スピーカーは電装設計どおり本体側へ置く。頭部コアと外装にはLF-K2828B112A用の大きな音抜き穴を残さない。
- XIAO Sense拡張ボードのMSM261D3526H1CPMはtop-portマイク。Seeed Eagleボード上のMIC1位置(x=1.905,y=20.955、ボード中心から-6.35mm)を、このCADでは拡張ボード長手をhead Y、マイク側を後方+Yへ向ける向きでx=3.70, y=5.85へ配置する。
- マイク上面へ厚さ0.4mmのfoam ringを置き、Ø3.6内径/Ø5.2外径の印刷音響チムニーで外装ドーム裏まで導く。ドーム側はドーム法線方向へ開けた単一のØ3.0音孔とし、チムニー内径より小さくして内壁だけが見えるクリーンな開口にする。
- JST-PH breakoutは中心(3,-3,26)、コネクタ嵌合方向+X。基板envelope13.5×10.5×8mmと+X側10mmのプラグ/線曲げenvelopeを干渉検証へ入れた。実装は薄いfoam tapeで固定し、分岐線は熱収縮チューブとKaptonでストレインリリーフする。
- トレイ天面高さはスピーカー廃止後の電装高さへ合わせてz=32.2へ下げた。コネクタ上面z=30との間に0.8mmの公称隙間がある。

## バラスト室

- 有効径30.0、深さ16.5、中央M3保持ボスを差し引いた有効容積は検証JSON参照。
- 鋼ワッシャーだけでも100g級まで調整できる容量。50〜60g/100gの試験前に、印刷後のダミー+磁石+フタを実測し、差分をワッシャー/鉛錘で調整する。
- フタは中央M3×16セルフタッピングねじ1本で固定する。

## カメラ開口

- 購入カメラのレンズ縁Ø6.0mmは固定し、外装開口は公称片側0.32mmすき間にする。検証メッシュ実測は0.313〜0.320mm、中心ずれ0.0007mmで、正面平行光線64/64がコア非露出を通過する。レンズ前端は白いボス外面より0.25mm奥に退避している。

## VL53L5CX ToF配置・光学開口

- 購入品はPololu #3417キャリア上のVL53L5CX。キャリアenvelopeは17.8×12.7×3.0mmで固定し、印刷部品側だけを合わせる。センサーモジュール自体は6.4×3.0×1.5mm。
- ST AN5856の光学外形では受光開口はØ0.51mm、発光開口は0.72×0.80mmで、Tx/Rx光学中心は4mm離れている。Pololu公式STEPから推定したキャリア中心基準のオフセットをCADへ入れ、基板中心を光軸として扱わない。
- VL53L5CXのゾーン水平方向（Tx-Rx方向）はPololuキャリアの12.7mm短辺方向、ゾーン垂直方向は17.8mm長辺方向である。CADの+shortをRx→Txとするため、実デバイスのdevice-upは-longである。現行配置は中心(-10,-35,15)、下向き13.0121°、左右0°、ロール-60°。このロールは固定寸法のキャリアを球面内へ収める包装条件で、ゾーン軸は検証と融合ファームへ正確に反映する。組立時はRx→TxがCADの+short、datasheetのdevice-view上方向がCADの-longへ来る向きに固定する。
- 外装の目はカバーなしの角丸四角開口で、中心(x,z)=(-8.70,13.60)、13.0×9.0mm、角R1.8mm。幅方向はRx→Tx方向をシェル接平面へ投影した向きとする。曲面内部で斜光線が当たるため、外面から2.5mmまで届く深い法線方向ボアとする。
- 黒コア一体の光学バッフルはキャリア前方へ置き、センサー側5.6×2.7mmから外側7.4×3.8mmへ広がる角丸テーパ開口を持つ。バッフル後面はセンサーenvelope前面から1.1mm離し、外周20.8×18.0mmの黒いプレートでPCBの視覚的露出を最小化する。Rx/Tx両方の光学中心から45×45°検出視野の光線検証を行い、実STL上で98/98サンプルが遮蔽なし。64ゾーンも遮蔽0で、最下段は球前端から158.0〜378.1mmでテーブル面へ到達する。
- ST datasheetの55.5×61° collector-exclusion zoneは近接カバーガラス開口を寸法決めするための条件である。この設計は意図的にカバーなしなので、その大角度領域は強制ゲートではなくマージン情報として計測する。現行形状では162サンプル中21サンプルが外装ボアへ当たるが、センサー近接の黒バッフル自体は0/162で、実質検出視野45×45°は全開している。exclusion全体を外装開口で完全に空けるには、下面外観を崩すほど大きな開口が必要になるため採用していない。

## 印刷・組立注意

- v6.1の印刷前提はBambu Lab P1S・0.4mmノズル・PLA。機能インナーコアとリアカバーは黒PLA（カメラ開口/ToFアイ越しに見える内部を暗くするため）、コスメティックシェルとアンテナマストは白PLA。スライス条件は `cad/printing/profiles/`、3MF/STL照合結果は `cad/v6_verification/v6_slice_crosscheck.json`。スライサー重量はサポート/ブリムを含むため、組立後の頭部質量へは使わない。
- 磁石はマストへ引かれる方向に抜けるため、ポケット内で必ずエポキシ接着する。ポケット深さには0.3mmの接着剤/位置決め代を入れてある。左右で同じ磁化向きにし、同じX位置のマスト側と頭部側も同じ磁化向きに入れる。接着前にマスト側と吸着向きを合わせて確認する。
- コア底面の3箇所のランドに厚さ0.8mmのPTFEドットを貼る。ランドは球面半径75へ倣っている。0.13mm厚のフッ素樹脂テープ1枚では所定の接触面にならないので使わない。
- コスメティックシェルはfront/rearの2分割。ネック部の4つの径方向M2クリアランス穴をコア底のφ1.6パイロット穴へ合わせ、M2セルフタッピングねじで固定する。フレア開始位置はねじ頭上端から0.75mm上空へ逃がしてある。シームはBB-8のパネルラインとして扱う。周方向ラインと橙/灰パネルは印刷形状へ起こさず、塗装またはデカールで再現する。シェル壁は水平オフセットではなく外形全体の法線方向シェルで作り、浅いフレアでも公称壁厚を確保する。
- XIAO拡張ボードはマイクが後方+Yへ来る向きで固定する。向きを変えると音響チムニーとマイク位置がずれるため、実機組立時は基板シルクとカメラFPCの向きで確認する。
- XIAO SenseカメラはFPCを展開し、カメラモジュールだけを前面ポケットへ入れる。メイン基板/拡張基板はトレイ内に foam tape または薄いベルクロで固定する。
- アンテナは既存購入予定のU.FL/IPEX-1・Ø1.13mm同軸ピグテールと、既存BOMの5分硬化エポキシで組み立てる。追加購入品はない。
  1. U.FLコネクタは頭内に残し、リアカバー装着時に反対側の自由端を上端切り欠きへ乗せる。コスメティックrearを閉じる前に自由端をØ2.2mmチャンネルへ通し、外装組立後にマストØ2.0mm内穴へ通す。
  2. 自由端31mmは外皮と編組シールドを除いた放射部とし、シールド端をソケット上端(z=53.12)へ合わせることを目標にする。
  3. マストØ2.85mmプラグは外装Ø2.95mmソケットへエポキシ接着する。
  4. 頭内では同軸外皮をリアカバー切り欠き内側へエポキシでストレインリリーフ固定し、放射部へは接着剤を付けない。
  5. 検証値はマスト内穴との直径差0.87mm（片側0.435mm）、外装チャンネルとの直径差1.07mm（片側0.535mm）、切り欠き最小余裕0.298mm、プラグ接着面積40.29mm²。接着強度と実線の挿入性は実ピグテール到着後に確認する。
- コスメティックシェルは見た目用であり、磁石・電装の保持はすべてインナーコア側に持たせている。外形を変えるときは `cosmetic_*` パラメータと bezel/antenna/panel 部分だけ変更すればよい。

## 検証結果

`cad/output/head_validation.json` にSTL watertight判定、部品体積、参照部品との交差体積、重量概算を出力した。参照部品は公称/販売者CADの簡略 envelopeであり、実機到着後に実測値へ更新する。特にXIAO Sense重量、拡張ボード実厚、JST-PH breakout半田高さは実測が必要。マイク音響特性そのものはCAD検証対象外で、ここでは音孔と通気路の機械干渉だけを確認している。
"""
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
    antenna_mast = make_antenna_mast()

    shapes = {
        "aida_dummy_head_m20x5": export_shape(dummy20, "aida_dummy_head_m20x5"),
        "aida_dummy_head_m15x3": export_shape(dummy15, "aida_dummy_head_m15x3"),
        "aida_dummy_ballast_lid": export_shape(dummy_lid20, "aida_dummy_ballast_lid"),
        "aida_head_core_m15x3": export_shape(core, "aida_head_core_m15x3"),
        "aida_head_core_rear_cover": export_shape(rear_cover, "aida_head_core_rear_cover"),
        "aida_head_cosmetic_front": export_shape(cosmetic_front, "aida_head_cosmetic_front"),
        "aida_head_cosmetic_rear": export_shape(cosmetic_rear, "aida_head_cosmetic_rear"),
        "aida_head_antenna_mast": export_shape(antenna_mast, "aida_head_antenna_mast"),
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
    prod_assy.add(antenna_mast.val(), name="antenna_mast")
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
    antenna_mast_mesh = exported_meshes["aida_head_antenna_mast"]
    dummy20_mesh = exported_meshes["aida_dummy_head_m20x5"]
    dummy15_mesh = exported_meshes["aida_dummy_head_m15x3"]
    lid_mesh = exported_meshes["aida_dummy_ballast_lid"]

    write_3dm(
        [
            ("functional_inner_core", core_mesh),
            ("rear_cover", cover_mesh),
            ("cosmetic_shell_front", cosmetic_front_mesh),
            ("cosmetic_shell_rear", cosmetic_rear_mesh),
            ("antenna_mast", antenna_mast_mesh),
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
        ("antenna_mast", antenna_mast_mesh),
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
                "intersection_volume_mm3": None if volume is None else round(volume, 6),
                "pass": None if volume is None else volume <= 1e-9,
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
                "intersection_volume_mm3": None if volume is None else round(volume, 6),
                "pass": None if volume is None else volume <= 1e-9,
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
        "intersection_volume_mm3": None if screw_probe_failed else round(screw_intersection, 6),
        "pass": None if screw_probe_failed else screw_intersection <= 1e-9,
    }
    screw_head_clearance = P.cosmetic_neck_top_z - (P.shell_screw_z + P.screw_head_diameter_m2 / 2.0)
    screw_head_insertion_check = {
        "part": "m2_screw_head_insertion",
        "clearance_below_flare_mm": round(screw_head_clearance, 3),
        "required_clearance_mm": P.screw_head_insertion_clearance,
        "pass": screw_head_clearance >= P.screw_head_insertion_clearance,
    }
    pilot_mouth_radius = P.base_radius - 3.2 + 1.0 + 2.25
    pilot_inner_radius = P.base_radius - 3.2 + 1.0 - 2.25
    screw_tip_radius = P.cosmetic_neck_outer_radius - P.shell_screw_length_mm
    shell_neck_radial_thickness = (
        P.cosmetic_neck_outer_radius
        - P.cosmetic_neck_inner_radius
        + P.cosmetic_lower_reinforcement_thickness_mm
    )
    core_shell_radial_gap = (
        P.cosmetic_neck_inner_radius
        - P.cosmetic_lower_reinforcement_thickness_mm
        - pilot_mouth_radius
    )
    shell_screw_stack_check = {
        "part": "m2x6_shell_screw_radial_stack",
        "shell_clearance_diametral_mm": round(P.screw_clearance_m2 - P.shell_screw_shaft_diameter_mm, 3),
        "shell_neck_radial_thickness_mm": round(shell_neck_radial_thickness, 3),
        "lower_reinforcement_thickness_mm": round(P.cosmetic_lower_reinforcement_thickness_mm, 3),
        "core_shell_radial_gap_mm": round(core_shell_radial_gap, 3),
        "pilot_depth_mm": round(pilot_mouth_radius - pilot_inner_radius, 3),
        "screw_engagement_in_pilot_mm": round(pilot_mouth_radius - screw_tip_radius, 3),
        "required_engagement_mm": P.shell_screw_min_engagement_mm,
        "pass": bool(
            P.screw_clearance_m2 - P.shell_screw_shaft_diameter_mm >= 0.15
            and core_shell_radial_gap >= 0.5 - 1e-9
            and pilot_mouth_radius - screw_tip_radius >= P.shell_screw_min_engagement_mm
            and screw_tip_radius >= pilot_inner_radius + 0.25
        ),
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

    production_printed_mass = sum(
        printed_mass[name]
        for name in (
            "aida_head_core_m15x3",
            "aida_head_core_rear_cover",
            "aida_head_cosmetic_front",
            "aida_head_cosmetic_rear",
        )
    )
    fixed_component_mass = sum(FIXED_HEAD_COMPONENT_MASS_G.values())

    validation = {
        "params": asdict(P),
        "magnetic": {
            "production": core_info["magnet"],
            "dummy_m20": dummy20_info["magnet"],
            "dummy_m15": dummy15_info["magnet"],
        },
        "microphone": {
            "port_center": list(microphone_port_center()),
            "duct": microphone_duct_dimensions(),
            "shell_holes": microphone_hole_pattern(),
            "shell_port": microphone_shell_port_geometry(),
        },
        "dummy_ballast": {
            "m20": dummy20_info["ballast_cavity"],
            "m15": dummy15_info["ballast_cavity"],
        },
        "printed_stl": stl_validation,
        "printed_mass_estimate_g": {k: round(v, 2) for k, v in printed_mass.items()},
        "production_printed_mass_estimate_g": round(production_printed_mass, 2),
        "fixed_component_mass_estimate_g": round(fixed_component_mass, 2),
        "total_mass_estimate_g": round(production_printed_mass + fixed_component_mass, 2),
        "component_interference": interference,
        "printed_part_interference": printed_pair_interference,
        "reference_part_interference": reference_pair_interference,
        "m2_screw_clearance": screw_clearance_check,
        "m2_screw_head_insertion": screw_head_insertion_check,
        "m2x6_shell_screw_radial_stack": shell_screw_stack_check,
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
        ("shell", antenna_mast_mesh),
        ("sphere", sphere_mesh),
    ]
    for name, mesh in references:
        if name == "reference_camera_module":
            production_items.append(("camera", mesh))
        elif name == "reference_vl53l5cx_pololu3417":
            production_items.append(("tof", mesh))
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
        ("アンテナマスト", printed_mass["aida_head_antenna_mast"]),
    ]
    if ballast_spec()["mass_g"] > 0.0:
        mass_rows.append(("鉛バラスト slug（reference_head_ballast）", ballast_spec()["mass_g"]))
    write_notes(validation, mass_rows, validation["magnetic"])

    print(json.dumps({
        "outputs": sorted(x.name for x in OUT.iterdir() if x.is_file() and ("head" in x.name or "dummy" in x.name)),
        "renders": [str(x) for x in production_render_paths + dummy_render_paths],
        "watertight": {k: v["watertight"] for k, v in stl_validation.items()},
        "printed_mass_estimate_g": validation["printed_mass_estimate_g"],
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
