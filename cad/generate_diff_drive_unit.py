#!/usr/bin/env python3
"""Parametric CAD for AIDA's production Sphero-style two-wheel drive unit.

The cross-omni generator remains the 2026-12-14 first-test design.  This
generator is the production differential-drive redesign.  It keeps the mast,
keel-bolt interface, ToF positions, side-carrier electronics concept and
head interface from the merged PRs, while repackaging the lower chassis so
two direct-drive N20 motors fit under the raised battery box.

Units are millimetres.  Coordinates are sphere-centred, +X forward, +Y left,
+Z upward.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

import cadquery as cq
import matplotlib.pyplot as plt
import numpy as np
import trimesh
from generate_drive_unit import (
    DriveParams,
    box,
    cq_to_trimesh,
    cyl_x,
    cyl_y,
    cyl_z,
    electronics_layout,
    export_shape,
    intersection_volume_mm3,
    layout_box_mesh,
    mast_dimensions,
    plot_mesh,
    render_views,
    union_all,
    validate_interferences,
    validate_meshes,
    write_3dm,
    z_to_vec_transform,
)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
RENDERS = ROOT / "renders"
OUT.mkdir(exist_ok=True)
RENDERS.mkdir(exist_ok=True)


@dataclass(frozen=True)
class DiffDriveParams(DriveParams):
    """Parameters for the production two-wheel differential drive."""

    # Pololu Wheel 32 x 7 mm pair (item 1087), silicone tire on 3 mm D shaft.
    wheel_diameter: float = 32.0
    wheel_width: float = 7.0
    contact_half_track: float = 25.0  # 50 mm contact-track width, near the 55 mm simulation value
    wheel_x_offset: float = 6.5  # stagger motor bodies so their rear ends do not overlap
    motor_face_gap: float = 0.8
    motor_rear_stop_gap: float = 0.5
    motor_rear_stop_thickness: float = 1.8
    motor_length_tolerance: float = 1.0
    wheel_arch_end_clearance: float = 0.5

    # Raise the stock battery box just enough to pass over the low motors.
    # The ESP32 carrier keeps its PR #24 rectangular hole pattern.  The power
    # carrier instead uses four existing PCB32-73 lattice holes so the screw
    # heads remain clear of the module pin headers, bottom-side parts, and
    # the 1.5 mm expanded wheel arches.
    battery_bottom_z: float = -45.0
    electronics_boss_height: float = 4.5
    power_carrier_boss_height: float = 6.5
    power_carrier_lower_boss_diameter: float = 4.0
    power_carrier_mounting_holes: tuple[tuple[float, float], ...] = (
        (-25.40, -6.35),
        (-10.16, 8.89),
        (10.16, 8.89),
        (25.40, -6.35),
    )
    power_carrier_screw_clearance: float = 2.5
    power_carrier_screw_head_diameter: float = 4.0
    power_carrier_screw_head_height: float = 1.1
    power_carrier_pin_header_standoff: float = 2.54
    power_carrier_insulation_radius: float = 2.5
    power_carrier_layout: str = "production_d24v22f6"
    power_carrier_width: float = 58.0
    power_carrier_x_center: float = 0.0
    fixed_frame_bottom_z: float = -20.50
    frame_fastener_hole_x: float = 13.0
    frame_fastener_hole_y: float = 12.0

    # HS-5065MG mast yaw servo, mounted vertically with its output shaft on
    # the mast axis.  Horizontal dimensions are from Hitec's 1:1 drawing:
    # the output shaft is 19.2/7.8 mm from the two mounting-hole columns and
    # the columns are 6.0 mm apart across the servo width.  Vertical
    # dimensions are bottom-to-ear 17.0 mm, ear thickness 2.0 mm, and
    # bottom-to-servo-output-top 26.0 mm; the horn adds 4.3 mm.
    servo_body_bottom_z: float = -15.2
    servo_body_length: float = 23.6
    servo_body_width: float = 11.6
    servo_hole_negative_x: float = -19.2
    servo_hole_positive_x: float = 7.8
    servo_hole_half_width: float = 3.0
    servo_hole_diameter: float = 2.0
    servo_ear_lift: float = 17.0
    servo_output_lift: float = 26.0
    servo_horn_height: float = 4.3

    # Rotating mast support.  Two 6800ZZ bearings (10x19x5) are pressed into
    # the fixed tower; the printed mast shaft is 9.9 mm for a slip fit.
    mast_shaft_diameter: float = 9.9
    mast_shaft_top_z: float = 52.0
    mast_crosspin_z: float = 47.5
    mast_cap_interface_bottom_z: float = 45.0
    mast_bearing_outer_diameter: float = 19.0
    mast_bearing_width: float = 5.0
    mast_lower_bearing_bottom_z: float = 28.0
    mast_upper_bearing_bottom_z: float = 38.0
    mast_tower_bottom_z: float = 26.0
    mast_tower_top_z: float = 44.0
    mast_coupler_bottom_z: float = 10.6
    mast_coupler_top_z: float = 17.5
    mast_coupler_transition_top_z: float = 20.0
    mast_coupler_radius: float = 11.5
    mast_coupler_horn_pocket_radius: float = 9.3
    mast_coupler_horn_pocket_depth: float = 4.8
    mast_coupler_flat_half_width: float = 10.8
    mast_coupler_pin_z: float = 18.5
    mast_shaft_bottom_z: float = 16.5

    ubec_size_xyz: tuple[float, float, float] = (43.0, 7.0, 17.0)

    # Body audio hardware positions fixed by the electrical design.  The
    # speaker is a vertical front-facing y/z panel; x is its depth.  Both it
    # and the directly soldered MAX98357A breakout bottom out on the upper
    # deck, so the retentions below are part of the printed frame instead of
    # separate adhesive-only mounts.
    speaker_size_xyz: tuple[float, float, float] = (11.2, 28.0, 28.0)
    speaker_center: tuple[float, float, float] = (25.0, 0.0, -2.75)
    speaker_bracket_clearance: float = 0.30
    speaker_bracket_wall: float = 2.0
    audio_amp_size_xyz: tuple[float, float, float] = (20.4, 4.0, 21.0)
    audio_amp_center: tuple[float, float, float] = (0.0, -20.0, -6.25)
    audio_amp_bracket_clearance: float = 0.35
    audio_amp_bracket_wall: float = 2.0

    @property
    def frame_bottom_z(self) -> float:
        return self.fixed_frame_bottom_z

    @property
    def motor_cross_x(self) -> float:
        # The cylindrical motor/encoder section is Ø12.2 mm in every radial
        # direction.  Put the narrower 10 mm gearbox dimension fore/aft so the
        # staggered motors keep lateral clearance; rotation cannot reduce the
        # vertical diameter of the cylindrical rear section.
        return self.motor_body_width

    @property
    def motor_cross_z(self) -> float:
        return self.motor_body_height

    def shell_z_at_xy(self, x: float, y: float) -> float:
        return -math.sqrt(max(0.0, self.inner_radius**2 - x * x - y * y))

    def wheel_center(self, side: int) -> np.ndarray:
        x = side * self.wheel_x_offset
        y = side * self.contact_half_track
        return np.array([x, y, self.shell_z_at_xy(x, y) + self.wheel_radius], dtype=float)

    def motor_body_span_y(self, side: int) -> tuple[float, float]:
        inner_face = side * (self.contact_half_track - self.wheel_width / 2.0)
        face = inner_face - side * self.motor_face_gap
        rear = face - side * self.motor_body_length
        return face, rear

    @property
    def wheel_arch_length(self) -> float:
        shortest_motor_travel = self.motor_rear_stop_gap + 2.0 * self.motor_length_tolerance
        end_clearance = shortest_motor_travel + self.wheel_arch_end_clearance
        return self.wheel_width + 2.0 * end_clearance


P = DiffDriveParams()
POWER_CARRIER_LAYOUT_DUAL_D30 = "dual_d30_rotated_validation"


def power_carrier_x_edges(p: DiffDriveParams):
    half_width = p.power_carrier_width / 2.0
    return p.power_carrier_x_center - half_width, p.power_carrier_x_center + half_width


def diff_electronics_layout(p: DiffDriveParams):
    entries = electronics_layout(p)
    entries = [
        entry
        for entry in entries
        if entry["name"] not in {"power_carrier", "drv8833_1", "drv8833_2", "buck_regulator_5v"}
    ]
    for entry in entries:
        if entry["name"] == "icm42688_imu":
            entry["center"] = [0.0, 21.5, -14.7]

    # PR #45 freezes the power carrier as a 58 x 24 mm PCB32-73 section.
    # The final lattice layout mounts one DRV8833, one D30V30F5, and one
    # D24V22F6 on 2.54 mm pin-header spacing.  The y coordinates include that
    # physical standoff; do not collapse them onto the carrier surface.
    entries.extend(
        [
            {
                "name": "power_carrier",
                "kind": "carrier",
                "size": [p.power_carrier_width, 1.2, 24.0],
                "center": [p.power_carrier_x_center, -32.1, p.power_carrier_center_z],
                "rotation_z_deg": 0.0,
            },
            {
                "name": "drv8833",
                "kind": "motor_driver",
                "size": [12.7, 5.0, 20.32],
                "center": [0.0, -37.7, p.power_carrier_center_z],
                "rotation_z_deg": 0.0,
            },
            {
                "name": "d30v30f5_logic",
                "kind": "regulator",
                "size": [17.78, 9.0, 20.32],
                "center": [-17.78, -39.7, p.power_carrier_center_z],
                "rotation_z_deg": 0.0,
            },
            (
                {
                    "name": "d30v30f5_servo",
                    "kind": "regulator",
                    "size": [20.32, 9.0, 17.78],
                    "center": [19.05, -39.7, p.power_carrier_center_z + 1.27],
                    "rotation_z_deg": 0.0,
                    "carrier_plane_rotation_deg": 90.0,
                }
                if p.power_carrier_layout == POWER_CARRIER_LAYOUT_DUAL_D30
                else {
                    "name": "d24v22f6_servo",
                    "kind": "regulator",
                    "size": [17.78, 8.0, 17.78],
                    "center": [17.78, -39.2, p.power_carrier_center_z + 1.27],
                    "rotation_z_deg": 0.0,
                }
            ),
        ]
    )
    return entries


def transform_side_cq(part, side: int, p: DiffDriveParams):
    # Local +Y is outward.  A 180 degree Z rotation mirrors the part for the
    # left side without introducing a non-printable handedness change.
    oriented = part if side > 0 else part.rotate((0, 0, 0), (0, 0, 1), 180.0)
    center = p.wheel_center(side)
    return oriented.translate(tuple(float(x) for x in center))


def transform_side_mesh(mesh: trimesh.Trimesh, side: int, p: DiffDriveParams) -> trimesh.Trimesh:
    if side < 0:
        mesh.apply_transform(trimesh.transformations.rotation_matrix(math.pi, [0, 0, 1]))
    mesh.apply_translation(p.wheel_center(side))
    return mesh


def servo_body_span_x(p: DiffDriveParams):
    half_len = p.servo_body_length / 2.0
    negative_end = p.servo_hole_negative_x + 1.7
    positive_end = p.servo_hole_positive_x - 1.7
    center = (negative_end + positive_end) / 2.0
    if abs((positive_end - negative_end) - p.servo_body_length) > 0.01:
        raise ValueError("HS-5065MG body length does not match the mounting-hole dimensions")
    return center - half_len, center + half_len


def servo_vertical_dimensions(p: DiffDriveParams):
    ear_under = p.servo_body_bottom_z + p.servo_ear_lift
    output_top = p.servo_body_bottom_z + p.servo_output_lift
    return {
        "ear_under": ear_under,
        "ear_top": ear_under + 2.0,
        "output_top": output_top,
        "horn_bottom": output_top,
        "horn_top": output_top + p.servo_horn_height,
    }


def make_audio_retainers(p: DiffDriveParams, deck_top: float):
    """Open-frame speaker and soldered-amplifier retainers on the upper deck.

    Neither audio part has usable mounting holes in the electrical design.
    The printed geometry therefore provides edge support and zip-tie/Velcro
    slots while foam tape supplies the final vibration damping.  Central
    openings keep the speaker rear vent and the amplifier solder side clear.
    """
    parts = []

    sx, sy, sz = p.speaker_size_xyz
    scx, scy, scz = p.speaker_center
    clearance = p.speaker_bracket_clearance
    wall = p.speaker_bracket_wall
    speaker_x0 = scx - sx / 2.0
    speaker_x1 = scx + sx / 2.0
    speaker_z1 = scz + sz / 2.0

    # Extend the deck only under the speaker footprint.  The speaker front
    # overhangs the original rectangular deck by 6.6 mm; this shelf makes the
    # full bottom edge coplanar without enlarging the whole frame.
    shelf_x0 = min(speaker_x0 - 0.8, 22.0)
    shelf_x1 = speaker_x1 + 0.8
    shelf_half_y = sy / 2.0 + wall + 1.0
    parts.append(
        box(
            (shelf_x1 - shelf_x0, 2.0 * shelf_half_y, 2.5),
            ((shelf_x0 + shelf_x1) / 2.0, 0.0, deck_top - 1.25),
        )
    )

    # Rear rectangular frame.  The large central cutout leaves the speaker's
    # rear vent and terminal area open while the rim takes the foam gasket.
    rear_front_x = speaker_x0 - clearance
    rear_center_x = rear_front_x - wall / 2.0
    frame_height = speaker_z1 + 1.2 - deck_top
    frame_center_z = deck_top + frame_height / 2.0
    rear = box(
        (wall, sy + 2.0 * (clearance + wall), frame_height),
        (rear_center_x, scy, frame_center_z),
    )
    rear = rear.cut(
        box(
            (wall + 0.4, sy - 8.0, sz - 9.0),
            (rear_center_x, scy, scz),
        )
    )
    parts.append(rear)

    # Side cheeks clamp the square speaker outline.  A central window reduces
    # mass and avoids covering any side terminal detail; the remaining rails
    # still give two zip-tie/Velcro anchor points.
    cheek_x0 = rear_front_x
    cheek_x1 = speaker_x1 + 0.6
    cheek_len = cheek_x1 - cheek_x0
    cheek_center_x = (cheek_x0 + cheek_x1) / 2.0
    cheek_center_z = frame_center_z
    for ysign in (-1, 1):
        inner_y = scy + ysign * (sy / 2.0 + clearance)
        center_y = inner_y + ysign * wall / 2.0
        cheek = box((cheek_len, wall, frame_height), (cheek_center_x, center_y, cheek_center_z))
        strap_zs = (-9.0, 2.0)
        window_center_z = sum(strap_zs) / 2.0
        cheek = cheek.cut(
            box(
                (cheek_len - 5.0, wall + 0.4, 5.0),
                (cheek_center_x + 1.0, center_y, window_center_z),
            )
        )
        for z in strap_zs:
            cheek = cheek.cut(box((5.5, wall + 0.5, 2.2), (23.2, center_y, z)))
        parts.append(cheek)

    # MAX98357A breakout channel.  The board is vertical in the x/z plane,
    # has no mounting holes, and is soldered directly.  Slender side towers
    # outside the conservative envelope hold a strap without touching the
    # solder/wire allowance.
    ax, ay, az = p.audio_amp_size_xyz
    acx, acy, acz = p.audio_amp_center
    amp_clearance = p.audio_amp_bracket_clearance
    amp_wall = p.audio_amp_bracket_wall
    amp_z1 = acz + az / 2.0
    amp_frame_height = amp_z1 + 1.0 - deck_top
    amp_frame_center_z = deck_top + amp_frame_height / 2.0
    tower_width_y = ay + 2.0 * amp_clearance + 1.6
    for xsign in (-1, 1):
        inner_x = acx + xsign * (ax / 2.0 + amp_clearance)
        center_x = inner_x + xsign * amp_wall / 2.0
        tower = box(
            (amp_wall, tower_width_y, amp_frame_height),
            (center_x, acy, amp_frame_center_z),
        )
        # Lightening window and two strap slots through the x thickness.
        strap_zs = (-9.0, -1.0)
        window_center_z = sum(strap_zs) / 2.0
        tower = tower.cut(
            box(
                (amp_wall + 0.4, tower_width_y - 2.2, 3.0),
                (center_x, acy, window_center_z),
            )
        )
        for z in strap_zs:
            tower = tower.cut(box((amp_wall + 0.5, 4.2, 2.2), (center_x, acy, z)))
        parts.append(tower)

    # Low front and rear tie rails make the amplifier towers one
    # print-connected channel without closing the board's solder-side center.
    rail_width = ax + 2.0 * (amp_clearance + amp_wall)
    for ysign in (-1, 1):
        rail_y = acy + ysign * (ay / 2.0 + amp_clearance + 0.8)
        parts.append(
            box(
                (rail_width, 1.6, 3.0),
                (acx, rail_y, deck_top + 1.5),
            )
        )
    return parts


def make_diff_upper_frame(p: DiffDriveParams):
    """Deck, vertical HS-5065MG mount, audio retainers, and mast tower."""
    z0 = p.frame_bottom_z
    deck = box((44.0, 54.0, 2.5), (0, 0, -18.0))
    deck_top = -18.0 + 1.25
    parts = [deck]
    parts.extend(make_audio_retainers(p, deck_top))

    tof_thickness = 3.5
    zc = z0 + tof_thickness / 2.0
    for angle in p.tof_angles_deg:
        beam = box((32.0, 5.5, tof_thickness), (25.0, 0.0, zc))
        pad = box((18.0, 14.0, tof_thickness), (p.tof_radius, 0.0, zc))
        parts.append(union_all([beam, pad]).rotate((0, 0, 0), (0, 0, 1), angle))

    # One-piece ear support plate.  The servo body drops through its central
    # rectangular opening; only the protruding mounting ears rest on the end
    # strips.  Hitec leaves just 1.7 mm from each body end to the hole centre,
    # so the opening is kept tight (0.2 mm per side) and M2 machine screws with
    # nuts are used instead of threading the thin printed end strips.
    vertical = servo_vertical_dimensions(p)
    ear_under = vertical["ear_under"]
    plate_thickness = 2.0
    plate_top = ear_under
    plate_bottom = plate_top - plate_thickness
    plate_outer_x0 = -22.0
    plate_outer_x1 = 11.2
    plate_outer_width_y = 16.6
    plate_x_len = plate_outer_x1 - plate_outer_x0
    plate_center_x = (plate_outer_x0 + plate_outer_x1) / 2.0
    plate = box((plate_x_len, plate_outer_width_y, plate_thickness), (plate_center_x, 0.0, plate_bottom + plate_thickness / 2.0))

    body_x0, body_x1 = servo_body_span_x(p)
    opening_clearance = 0.2
    opening_len = (body_x1 - body_x0) + 2.0 * opening_clearance
    opening_width = p.servo_body_width + 2.0 * opening_clearance
    opening_center_x = (body_x0 + body_x1) / 2.0
    plate = plate.cut(box((opening_len, opening_width, plate_thickness + 0.4), (opening_center_x, 0.0, plate_bottom + plate_thickness / 2.0)))
    parts.append(plate)

    # Vertical cage posts under the plate.  They sit in four narrow corner
    # columns so the central strip under every M2 mounting hole stays open
    # for screw heads and nuts.  Side rails connect the end posts without
    # entering the servo body envelope.
    post_bottom = deck_top
    post_height = plate_bottom + 0.4 - post_bottom
    post_z = post_bottom + post_height / 2.0
    for x in (-20.0, 8.8):
        for y in (-7.1, 7.1):
            parts.append(box((3.5, 2.2, post_height), (x, y, post_z)))
    for y in (-7.5, 7.5):
        parts.append(box((31.5, 1.6, post_height), (-5.55, y, post_z)))

    # Fixed central bearing tower and the two cheeks that tie it to the deck.
    tower_height = p.mast_tower_top_z - p.mast_tower_bottom_z
    tower = cyl_z(13.0, tower_height, (0.0, 0.0, p.mast_tower_bottom_z + tower_height / 2.0))
    parts.append(tower)
    # Four slender truss posts carry the tower with much less high mass than
    # solid cheeks.  Their inner corners overlap the round tower by more than
    # 2 mm, while the deck bolt holes remain clear.
    post_size = 4.5
    tower_post_height = p.mast_tower_top_z - deck_top
    tower_post_z = deck_top + tower_post_height / 2.0
    for x in (-7.0, 7.0):
        for y in (-13.5, 13.5):
            parts.append(box((post_size, post_size, tower_post_height), (x, y, tower_post_z)))
    for y in (-13.5, 13.5):
        parts.append(box((19.0, post_size, 3.0), (0.0, y, -10.0)))
    frame = union_all(parts)

    # Bearing seats.  The lower 6800ZZ enters from below and seats on the
    # shoulder at z=33; the upper enters from above and seats at z=38.  The
    # 10.3 mm central bore gives the 9.9 mm printed mast shaft running clearance.
    bearing_outer_r = p.mast_bearing_outer_diameter / 2.0 - 0.05
    lower_open_bottom = p.mast_tower_bottom_z - 0.1
    lower_open_top = p.mast_lower_bearing_bottom_z + p.mast_bearing_width
    frame = frame.cut(
        cyl_z(
            bearing_outer_r,
            lower_open_top - lower_open_bottom,
            (0.0, 0.0, (lower_open_bottom + lower_open_top) / 2.0),
        )
    )
    upper_open_bottom = p.mast_upper_bearing_bottom_z
    upper_open_top = p.mast_tower_top_z + 0.1
    frame = frame.cut(
        cyl_z(
            bearing_outer_r,
            upper_open_top - upper_open_bottom,
            (0.0, 0.0, (upper_open_bottom + upper_open_top) / 2.0),
        )
    )
    frame = frame.cut(cyl_z(5.15, p.mast_tower_top_z - deck_top + 2.0, (0.0, 0.0, (deck_top + p.mast_tower_top_z) / 2.0)))

    # M2 clearance holes through the printed ear-support strips.  Nuts sit
    # beneath the strips; screw threads do not depend on the thin printed edge.
    screw_clearance_r = (p.servo_hole_diameter + 0.2) / 2.0
    for x in (p.servo_hole_negative_x, p.servo_hole_positive_x):
        for y in (-p.servo_hole_half_width, p.servo_hole_half_width):
            frame = frame.cut(cyl_z(screw_clearance_r, plate_thickness + 0.4, (x, y, plate_bottom + plate_thickness / 2.0)))

    for angle in p.tof_angles_deg:
        for radial in (p.tof_radius - 6.4, p.tof_radius + 6.4):
            hole = cyl_z(p.tof_screw_pilot / 2.0, tof_thickness + 1.0, (radial, 3.85, zc))
            frame = frame.cut(hole.rotate((0, 0, 0), (0, 0, 1), angle))

    # Four vertical M3 clearance holes fastening the lower chassis flange.
    # They moved outward in Y to clear the servo cage and cable path.
    for x in (-p.frame_fastener_hole_x, p.frame_fastener_hole_x):
        for y in (-p.frame_fastener_hole_y, p.frame_fastener_hole_y):
            frame = frame.cut(cyl_z(p.screw_clearance / 2.0, abs(z0) + 8.0, (x, y, z0 / 2.0)))
    return frame


def frame_fastener_dimensions(p: DiffDriveParams):
    hole_r = p.screw_clearance / 2.0
    countersink_depth = 1.9
    countersink_r = hole_r + countersink_depth
    screw_head_r = 3.0
    return {
        "hole_r": hole_r,
        "countersink_depth": countersink_depth,
        "countersink_r": countersink_r,
        "screw_head_r": screw_head_r,
        "screw_head_h": 1.5,
        "screw_shaft_r": 1.5,
        "screw_shaft_h": 8.5,
        "seating_offset": countersink_r - screw_head_r,
    }


def power_carrier_hole_positions(p: DiffDriveParams):
    return [(x, p.power_carrier_center_z + z_rel) for x, z_rel in p.power_carrier_mounting_holes]


def power_carrier_hole_rows(p: DiffDriveParams):
    labels = ("left_lower", "left_upper", "right_upper", "right_lower")
    return list(zip(labels, power_carrier_hole_positions(p), strict=True))


def power_carrier_boss_radius(p: DiffDriveParams, position_label: str):
    if position_label in ("left_lower", "right_lower"):
        return p.power_carrier_lower_boss_diameter / 2.0
    return p.electronics_boss_diameter / 2.0


def power_carrier_terminal_holes(p: DiffDriveParams | None = None):
    is_dual_d30 = p is not None and p.power_carrier_layout == POWER_CARRIER_LAYOUT_DUAL_D30
    edge_name = "D30V30F5 logic edge" if is_dual_d30 else "D30V30F5 edge"
    pg_name = "D30V30F5 logic PG" if is_dual_d30 else "D30V30F5 PG"
    holes = []
    for x in (-25.40, -22.86, -20.32, -17.78, -15.24):
        holes.append((edge_name, x, 8.89))
    holes.append((pg_name, -15.24, 6.35))
    for x in (-5.08, 5.08):
        for index in range(8):
            holes.append(("DRV8833", x, round(-8.89 + index * 2.54, 2)))
    if is_dual_d30:
        for z in (-1.27, 1.27, 3.81, 6.35, 8.89):
            holes.append(("D30V30F5 servo edge", 27.94, z))
        holes.append(("D30V30F5 servo PG", 25.40, -1.27))
    else:
        for x in (10.16, 12.70, 15.24, 17.78, 20.32):
            holes.append(("D24V22F6 edge", x, -6.35))
    return holes


def power_carrier_empty_lands(p: DiffDriveParams | None = None):
    if p is not None and p.power_carrier_layout == POWER_CARRIER_LAYOUT_DUAL_D30:
        return []
    return [
        {
            "name": "D24V22F6 second GND empty land",
            "carrier_relative_xz_mm": [10.16, 4.318],
            "module_local_xy_mm": [1.27, 11.938],
            "nearest_lattice_row_z_mm": 3.81,
            "off_grid_error_mm": 0.508,
            "requirement": "no pin insertion, no solder, no jumper, and no added carrier hole; leave the manufacturer land empty",
        }
    ]


def power_wire_allowances(p: DiffDriveParams):
    entries = {entry["name"]: entry for entry in diff_electronics_layout(p)}
    d30 = entries["d30v30f5_logic"]
    d30_wire_center_z = d30["center"][2] + d30["size"][2] / 2.0 + 10.0 / 2.0
    allowances = [
        {
            "name": "d30v30f5_posz_wire_10mm",
            "size": [17.78, 9.0, 10.0],
            "center": [d30["center"][0], d30["center"][1], d30_wire_center_z],
            "constraint": (
                "D30V30F5 logic wiring exits only toward +z; the box is the full module-width 10 mm bend allowance."
                if p.power_carrier_layout == POWER_CARRIER_LAYOUT_DUAL_D30
                else "D30V30F5 wiring exits only toward +z; the box is the full module-width 10 mm bend allowance."
            ),
        }
    ]
    if p.power_carrier_layout == POWER_CARRIER_LAYOUT_DUAL_D30:
        servo = entries["d30v30f5_servo"]
        carrier = entries["power_carrier"]
        carrier_outer_y = carrier["center"][1] - carrier["size"][1] / 2.0
        module_bottom_y = carrier_outer_y - p.power_carrier_pin_header_standoff
        solder_plane_y = module_bottom_y - 1.6
        outward_limit_y = solder_plane_y - 2.0
        wire_center_x = servo["center"][0] + servo["size"][0] / 2.0 + 10.0 / 2.0
        wire_y_span = carrier_outer_y - outward_limit_y
        wire_center_y = (carrier_outer_y + outward_limit_y) / 2.0
        terminal_z_min = -1.27
        terminal_z_max = 8.89
        terminal_z_margin = 2.0
        wire_z_min = terminal_z_min - terminal_z_margin
        wire_z_max = terminal_z_max + terminal_z_margin
        wire_z_span = wire_z_max - wire_z_min
        wire_center_z = p.power_carrier_center_z + (wire_z_min + wire_z_max) / 2.0
        module_outer_x = servo["center"][0] + servo["size"][0] / 2.0
        wire_min_x = module_outer_x
        wire_max_x = module_outer_x + 10.0
        worst_z_global = wire_center_z - wire_z_span / 2.0
        worst_radius = math.sqrt(wire_max_x**2 + outward_limit_y**2 + worst_z_global**2)
        nominal_shell_clearance = p.inner_radius - worst_radius
        routing_limits = {
            "x_range_carrier_relative_mm": [round(wire_min_x, 3), round(wire_max_x, 3)],
            "z_range_carrier_relative_mm": [round(wire_z_min, 3), round(wire_z_max, 3)],
            "y_range_global_mm": [round(outward_limit_y, 3), round(carrier_outer_y, 3)],
            "terminal_z_margin_mm": terminal_z_margin,
            "outward_protrusion_from_solder_plane_mm": 2.0,
            "first_flattening_zone_x_mm": [round(module_outer_x, 2), 30.5],
            "turn_or_second_fix_before_x_mm": round(wire_max_x, 2),
            "forbidden_volume": "inside the carrier footprint, do not route the bundle into the wheel-side gap inward of the carrier",
            "nominal_worst_corner_global_mm": [round(wire_max_x, 3), round(outward_limit_y, 3), round(worst_z_global, 3)],
            "nominal_shell_clearance_mm": round(nominal_shell_clearance, 3),
            "clearance_loss_sensitivity_mm_per_mm": {
                "x_outward": round(wire_max_x / worst_radius, 3),
                "y_outward": round(abs(outward_limit_y) / worst_radius, 3),
                "z_downward": round(abs(worst_z_global) / worst_radius, 3),
            },
            "unmeasured_radial_error_budget_mm": {
                "zero_contact": round(nominal_shell_clearance, 3),
                "retain_1mm_clearance": round(nominal_shell_clearance - 1.0, 3),
            },
        }
        allowances.append(
            {
                "name": "d30v30f5_servo_posx_wire_10mm",
                "size": [10.0, wire_y_span, wire_z_span],
                "center": [wire_center_x, wire_center_y, wire_center_z],
                "constraint": "Legacy five-wire spatial screen, not the implementation harness: rotated D30V30F5 servo wiring exits only toward +x as a flat bundle; the envelope covers the full union of the inward carrier gap and outward protrusion to 2 mm past the module solder plane, with z spread limited to 2 mm beyond the outermost terminals.",
                "routing_limits": routing_limits,
            }
        )
    else:
        f6 = entries["d24v22f6_servo"]
        f6_lower_edge_z = f6["center"][2] - f6["size"][2] / 2.0
        f6_inner_y = f6["center"][1] + f6["size"][1] / 2.0
        f6_wire_y_span = 3.0
        allowances.append(
            {
                "name": "d24v22f6_negz_wire_10mm",
                "size": [11.5, f6_wire_y_span, 10.0],
                "center": [15.25, f6_inner_y - f6_wire_y_span / 2.0, f6_lower_edge_z - 5.0],
                "constraint": "D24V22F6 wiring exits only toward -z within the used-terminal width plus solder margin; outward protrusion past the module solder plane is limited to 2 mm and inward routing may use the carrier gap.",
            }
        )
    return allowances




def tube_mesh_along_polyline(points, radius: float, sections: int = 24):
    pts = [np.array(point, dtype=float) for point in points]
    tangents = []
    for index in range(len(pts)):
        if index == 0:
            tangent = pts[1] - pts[0]
        elif index == len(pts) - 1:
            tangent = pts[-1] - pts[-2]
        else:
            tangent = pts[index + 1] - pts[index - 1]
        tangents.append(tangent / np.linalg.norm(tangent))

    def perpendicular_axis(tangent):
        candidates = [np.array([0.0, 0.0, 1.0]), np.array([0.0, 1.0, 0.0]), np.array([1.0, 0.0, 0.0])]
        reference = min(candidates, key=lambda candidate: abs(float(np.dot(tangent, candidate))))
        axis = np.cross(tangent, reference)
        return axis / np.linalg.norm(axis)

    frames = []
    axis_u = perpendicular_axis(tangents[0])
    for index, tangent in enumerate(tangents):
        if index:
            rotation_axis = np.cross(tangents[index - 1], tangent)
            rotation_norm = np.linalg.norm(rotation_axis)
            if rotation_norm > 1e-9:
                rotation_axis = rotation_axis / rotation_norm
                angle = math.atan2(rotation_norm, float(np.dot(tangents[index - 1], tangent)))
                axis_u = (
                    axis_u * math.cos(angle)
                    + np.cross(rotation_axis, axis_u) * math.sin(angle)
                    + rotation_axis * float(np.dot(rotation_axis, axis_u)) * (1.0 - math.cos(angle))
                )
            axis_u = axis_u - tangent * float(np.dot(axis_u, tangent))
            if np.linalg.norm(axis_u) < 1e-8:
                axis_u = perpendicular_axis(tangent)
            else:
                axis_u = axis_u / np.linalg.norm(axis_u)
        axis_v = np.cross(tangent, axis_u)
        axis_v = axis_v / np.linalg.norm(axis_v)
        frames.append((axis_u, axis_v))

    vertices = []
    for point, (axis_u, axis_v) in zip(pts, frames, strict=True):
        for section in range(sections):
            angle = 2.0 * math.pi * section / sections
            vertices.append(point + radius * (math.cos(angle) * axis_u + math.sin(angle) * axis_v))
    faces = []
    for index in range(len(pts) - 1):
        for section in range(sections):
            a = index * sections + section
            b = index * sections + (section + 1) % sections
            c = (index + 1) * sections + (section + 1) % sections
            d = (index + 1) * sections + section
            faces.extend(([a, b, c], [a, c, d]))
    start_center = len(vertices)
    vertices.append(pts[0])
    end_center = len(vertices)
    vertices.append(pts[-1])
    last_ring = (len(pts) - 1) * sections
    for section in range(sections):
        faces.append([start_center, (section + 1) % sections, section])
        faces.append([end_center, last_ring + section, last_ring + (section + 1) % sections])
    mesh = trimesh.Trimesh(np.array(vertices), np.array(faces), process=True)
    if not mesh.is_watertight or not mesh.is_volume:
        raise ValueError("wire route sweep is not a closed volume")
    return mesh


def trim_polyline_to_length(points, length: float):
    trimmed = [tuple(points[0])]
    remaining = length
    for index in range(len(points) - 1):
        start = np.array(points[index], dtype=float)
        end = np.array(points[index + 1], dtype=float)
        segment = end - start
        segment_length = float(np.linalg.norm(segment))
        if segment_length <= remaining:
            trimmed.append(tuple(end))
            remaining -= segment_length
            continue
        trimmed.append(tuple(start + segment * (remaining / segment_length)))
        break
    return trimmed


def rectangular_ribbon_mesh_along_xy_path(points, half_y: float, half_z: float):
    pts = [np.array(point, dtype=float) for point in points]
    tangents = []
    for index in range(len(pts)):
        if index == 0:
            tangent = pts[1] - pts[0]
        elif index == len(pts) - 1:
            tangent = pts[-1] - pts[-2]
        else:
            tangent = pts[index + 1] - pts[index - 1]
        tangent = tangent / np.linalg.norm(tangent)
        tangents.append(tangent)
    vertices = []
    for point, tangent in zip(pts, tangents, strict=True):
        normal = np.array([-tangent[1], tangent[0], 0.0])
        normal = normal / np.linalg.norm(normal)
        z_axis = np.array([0.0, 0.0, 1.0])
        for side, vertical in ((-1.0, -1.0), (1.0, -1.0), (1.0, 1.0), (-1.0, 1.0)):
            vertices.append(point + normal * half_y * side + z_axis * half_z * vertical)
    faces = []
    ring = 4
    for index in range(len(pts) - 1):
        for corner in range(ring):
            a = index * ring + corner
            b = index * ring + (corner + 1) % ring
            c = (index + 1) * ring + (corner + 1) % ring
            d = (index + 1) * ring + corner
            faces.extend(([a, b, c], [a, c, d]))
    start_center = len(vertices)
    vertices.append(pts[0])
    end_center = len(vertices)
    vertices.append(pts[-1])
    last_ring = (len(pts) - 1) * ring
    for corner in range(ring):
        faces.append([start_center, corner, (corner + 1) % ring])
        faces.append([end_center, last_ring + (corner + 1) % ring, last_ring + corner])
    mesh = trimesh.Trimesh(np.array(vertices), np.array(faces), process=True)
    trimesh.repair.fix_normals(mesh)
    if not mesh.is_watertight or not mesh.is_volume:
        raise ValueError("Kapton laminate sweep is not a closed volume")
    return mesh


def arc_xy_inward_points(start, radius: float, terminal_z: float, steps: int = 18):
    x0, y0, _ = start
    center_y = y0 + radius
    return [
        (
            x0 + radius * math.cos(-math.pi / 2.0 + (math.pi / 2.0) * index / steps),
            center_y + radius * math.sin(-math.pi / 2.0 + (math.pi / 2.0) * index / steps),
            terminal_z,
        )
        for index in range(1, steps + 1)
    ]


def arc_yz_up_points(start, radius: float, steps: int = 24):
    x, y0, z0 = start
    center_z = z0 + radius
    return [
        (
            x,
            y0 + radius * math.cos(-math.pi / 2.0 + (math.pi / 2.0) * index / steps),
            center_z + radius * math.sin(-math.pi / 2.0 + (math.pi / 2.0) * index / steps),
        )
        for index in range(1, steps + 1)
    ]


def arc_xz_inward_points(start, radius: float, steps: int = 24):
    x0, y, z0 = start
    center_x = x0 - radius
    return [
        (
            center_x + radius * math.cos((math.pi / 2.0) * index / steps),
            y,
            z0 + radius * math.sin((math.pi / 2.0) * index / steps),
        )
        for index in range(1, steps + 1)
    ]


def append_path_point(points, point):
    if not points or np.linalg.norm(np.array(point) - np.array(points[-1])) > 1e-6:
        points.append(point)


def polyline_length_mm(points):
    return sum(float(np.linalg.norm(np.array(points[index + 1]) - np.array(points[index]))) for index in range(len(points) - 1))


def sampled_polyline_points(points, step_mm: float = 0.25):
    samples = []
    for index in range(len(points) - 1):
        a = np.array(points[index], dtype=float)
        b = np.array(points[index + 1], dtype=float)
        length = float(np.linalg.norm(b - a))
        count = max(1, int(math.ceil(length / step_mm)))
        for step in range(count):
            samples.append(a + (b - a) * step / count)
    samples.append(np.array(points[-1], dtype=float))
    return np.array(samples)


def wire_pair_spacing_rows(paths):
    rows = []
    samples = {wire["name"]: sampled_polyline_points(wire["points"]) for wire in paths}
    for index, wire_a in enumerate(paths):
        for wire_b in paths[index + 1 :]:
            diff = samples[wire_a["name"]][:, None, :] - samples[wire_b["name"]][None, :, :]
            center_distance = float(np.sqrt(np.min(np.sum(diff * diff, axis=2))))
            outer_diameter = wire_a["wire_outer_diameter_mm"]
            rows.append(
                {
                    "wire_a": wire_a["name"],
                    "wire_b": wire_b["name"],
                    "min_center_distance_mm": round(center_distance, 3),
                    "min_surface_clearance_mm": round(center_distance - outer_diameter, 3),
                    "pass": center_distance >= outer_diameter,
                }
            )
    return rows


def power_wire_harness_paths(p: DiffDriveParams):
    if p.power_carrier_layout != POWER_CARRIER_LAYOUT_DUAL_D30:
        return []
    entries = {entry["name"]: entry for entry in diff_electronics_layout(p)}
    carrier = entries["power_carrier"]
    carrier_outer_y = carrier["center"][1] - carrier["size"][1] / 2.0
    solder_plane_y = carrier_outer_y - p.power_carrier_pin_header_standoff - 1.6
    wire_od = 1.6
    wire_radius = wire_od / 2.0
    wire_center_y = solder_plane_y - wire_radius
    bend_radius = 5.0 * wire_od
    module_outer_x = 29.21
    bend_start_x = 38.0
    input_end_y = -4.0
    servo_vertical_lift = 1.0
    servo_gnd_turn_y = -26.7
    specs = [
        {
            "key": "vin",
            "terminal_carrier_z": 1.27,
            "branch": "input",
            "net": "VBAT2S+",
            "destination": "2S positive service point after the fuse and XT30",
        },
        {
            "key": "gnd_input",
            "terminal_carrier_z": 3.81,
            "branch": "input",
            "net": "2S_GND/common GND",
            "destination": "2S negative/common GND service point",
        },
        {
            "key": "gnd_servo",
            "terminal_carrier_z": 6.35,
            "branch": "servo",
            "net": "servo GND/common GND",
            "destination": "servo negative/common GND power-injection service point",
            "service_x": 26.0,
        },
        {
            "key": "out_servo",
            "terminal_carrier_z": 8.89,
            "branch": "servo",
            "net": "servo 5V OUT",
            "destination": "HS-5065MG red-wire-only power-injection service point",
            "service_x": 30.0,
            "splice_center_x": 30.0,
        },
    ]
    paths = []
    for spec in specs:
        terminal_global_z = p.power_carrier_center_z + spec["terminal_carrier_z"]
        start = (module_outer_x, wire_center_y, terminal_global_z)
        bend_start = (bend_start_x, wire_center_y, terminal_global_z)
        arc = arc_xy_inward_points(bend_start, bend_radius, terminal_global_z)
        bend_end = arc[-1]
        points = [start, bend_start] + arc
        waypoints = [start, bend_start, bend_end]
        if spec["branch"] == "input":
            end = (bend_end[0], input_end_y, terminal_global_z)
            append_path_point(points, end)
            waypoints.append(end)
        else:
            turn_y = servo_gnd_turn_y if spec["key"] == "gnd_servo" else bend_end[1]
            up_start = (bend_end[0], turn_y, terminal_global_z)
            append_path_point(points, up_start)
            waypoints.append(up_start)
            up_arc = arc_yz_up_points(up_start, bend_radius)
            points.extend(up_arc)
            up_end = up_arc[-1]
            waypoints.append(up_end)
            lift_end = (up_end[0], up_end[1], up_end[2] + servo_vertical_lift)
            append_path_point(points, lift_end)
            waypoints.append(lift_end)
            inward_arc = arc_xz_inward_points(lift_end, bend_radius)
            points.extend(inward_arc)
            inward_end = inward_arc[-1]
            waypoints.append(inward_end)
            end = (spec["service_x"], inward_end[1], inward_end[2])
            append_path_point(points, end)
            waypoints.append(end)
        name = f"d30v30f5_servo_route_awg24_{spec['key']}"
        paths.append(
            {
                "name": name,
                "key": spec["key"],
                "terminal_carrier_z_mm": spec["terminal_carrier_z"],
                "net": spec["net"],
                "destination": spec["destination"],
                "branch": spec["branch"],
                "splice_center_x_mm": spec.get("splice_center_x", spec.get("service_x")),
                "wire_outer_diameter_mm": wire_od,
                "bend_radius_mm": bend_radius,
                "centerline_length_mm": round(polyline_length_mm(points), 2),
                "points": points,
                "key_waypoints_global_mm": [[round(value, 3) for value in point] for point in waypoints],
            }
        )
    return paths


def power_wire_harness_plan(p: DiffDriveParams):
    paths = power_wire_harness_paths(p)
    if not paths:
        return None
    first = paths[0]
    gnd_servo = next(wire for wire in paths if wire["net"] == "servo GND/common GND")
    out_servo = next(wire for wire in paths if wire["net"] == "servo 5V OUT")
    servo_loop_length_mm = gnd_servo["centerline_length_mm"] + out_servo["centerline_length_mm"]
    servo_loop_resistance_ohm = 0.084 * servo_loop_length_mm / 1000.0
    spacing_rows = wire_pair_spacing_rows(paths)
    return {
        "id": "awg24_four_wire_kapton_service_routes",
        "validation_only": True,
        "wire_count": len(paths),
        "wire_type": "AWG24 silicone wire, conservative 1.6 mm outer diameter",
        "wire_outer_diameter_mm": first["wire_outer_diameter_mm"],
        "minimum_centerline_bend_radius_mm": first["bend_radius_mm"],
        "bend_radius_to_od_ratio": 5.0,
        "terminal_assignments": [
            "carrier z=-1.27 EN: no external wire; enabled by the on-board 100 kΩ pull-up to VIN",
            "carrier z=+1.27 VIN: fused XT30 2S positive",
            "carrier z=+3.81 GND: 2S negative/common GND",
            "carrier z=+6.35 GND: servo negative/common GND",
            "carrier z=+8.89 OUT: HS-5065MG red wire only",
            "PG: no external wire",
        ],
        "superseded_space_model": "the earlier five-wire model was only a spatial worst-case assumption; EN is not part of the implementation harness",
        "pg_terminal": "no external PG wire; populate and solder the PG pin for mechanical retention, but leave its carrier pad otherwise unconnected",
        "ribbon_order": "four external wires in terminal z order, VIN/GND/GND/OUT; no twisting",
        "wire_centerline_y_mm": round(first["points"][0][1], 3),
        "route_scope": "complete validation-only mechanical centerlines and connection envelopes from the D30 terminals to explicitly defined battery-input and servo-power-injection service points; exact fuse/body selection, servo-lead routing, and solder shapes remain validation items",
        "common_path": [
            "straight +x from x=+29.21 to x=+38.00 centerline",
            "90 degree inward bend in the x-y plane at 8 mm centerline radius, ending at x=+46.00, y=-29.64 centerline",
        ],
        "input_branch": "VIN and input GND continue straight +y at x=+46.00 to the y=-4.00 battery-input service point",
        "servo_branch": "OUT turns upward immediately at y=-29.64; servo GND continues to y=-26.70. Each turns upward with R8 in y-z, rises another 1.0 mm, turns inward with R8 in x-z, then runs -x to staggered x=+26.00/+30.00 wire endpoints and splice centers",
        "servo_power_loop": {
            "out_plus_gnd_centerline_length_mm": round(servo_loop_length_mm, 2),
            "awg24_resistance_ohm_per_m_per_conductor": 0.084,
            "regulator_harness_round_trip_resistance_ohm": round(servo_loop_resistance_ohm, 4),
            "regulator_harness_voltage_drop_at_0p96a_mv": round(1000.0 * servo_loop_resistance_ohm * 0.96, 1),
            "regulator_harness_voltage_drop_at_2a_mv": round(1000.0 * servo_loop_resistance_ohm * 2.0, 1),
            "attached_lead_planning_assumption": "HS-5065MG cable is cut to fit with 50 mm one-way red/GND leads; its 28 AWG resistance is estimated at 0.214 ohm/m per conductor and its exact routing length remains a measured validation item",
            "attached_lead_round_trip_resistance_ohm": 0.0214,
            "estimated_total_round_trip_resistance_ohm": round(servo_loop_resistance_ohm + 0.0214, 4),
            "estimated_total_voltage_drop_at_0p96a_mv": round(1000.0 * (servo_loop_resistance_ohm + 0.0214) * 0.96, 1),
            "estimated_total_voltage_drop_at_2a_mv": round(1000.0 * (servo_loop_resistance_ohm + 0.0214) * 2.0, 1),
            "uncut_160mm_servo_cable_note": "if the full 160 mm attached cable is left in circuit, its red/GND round trip alone is about 0.0685 ohm before temperature correction",
            "hot_temperature_note": "copper resistance near 60 °C is approximately 20% higher than the 20 °C estimate",
            "hs5065mg_operating_range_v": [3.5, 6.8],
            "hs5065mg_performance_measurement_points_v": [4.8, 6.0],
            "status": "4.8 V is a performance/design target, not the operating lower limit; loaded servo voltage, starting voltage, torque, and heat remain measured validation items",
        },
        "wire_spacing": {
            "min_surface_clearance_mm": min(row["min_surface_clearance_mm"] for row in spacing_rows),
            "rows": spacing_rows,
        },
        "connection_envelopes": {
            "input_service_volume": {
                "purpose": "reserved space for the fused XT30 input connection and input splices",
                "size_mm": [8.0, 35.0, 11.0],
                "center_global_mm": [48.0, 0.5, -32.5],
                "xt30u_mated_pair_dimensions_mm": [20.1, 10.2, 5.6],
                "status": "the volume is collision-free in nominal CAD; exact fuse holder/body selection remains a component validation item",
            },
            "servo_power_injection_splices": {
                "method": "staggered soldered power-injection joints with conservative 3 mm diameter x 15 mm heat-shrink envelopes",
                "centers_global_mm": {
                    "gnd_servo": [26.0, -18.7, -15.15],
                    "out_servo": [30.0, -21.64, -12.61],
                },
            },
        },
        "anchor": {
            "method": "two 12 mm wide Kapton strips laminated on the +/-y faces of the flat ribbon and pressed for their leading 5 mm onto the D30 outer-face edge band and over the terminal solder tails; full-area PCB adhesion is not claimed, and this is a laminate anchor, not a circumferential wrap",
            "rejected_full_width_wrap": "a full-width 15 mm tape wrapped twice around x-running wires is not reproducible in the former x=1.3 mm projection: a hoop around x-running wires needs tape width along x, and even the four-wire y-z bundle perimeter is about 21.64 mm per turn before overlap",
            "tape_width_mm": 12.0,
            "tape_width_direction": "z, covering the four-wire ribbon span of 9.22 mm with 1.39 mm nominal margin on each side",
            "strip_count": 2,
            "strip_length_mm": 20.0,
            "length_basis_mm": {
                "board_anchor": 5.0,
                "straight_wire_run_before_bend": 8.79,
                "bend_coverage_before_branch": 6.21,
            },
            "bend_end_length_difference_mm": 0.89,
            "validation_end_extension_mm": 1.0,
            "tape_thickness_max_mm": 0.07,
            "laminate_added_thickness_mm": 0.14,
            "conservative_envelope_half_y_mm": 1.0,
            "conservative_envelope_half_z_mm": 6.1,
            "anchor_x_mm": [24.21, 29.21],
            "board_contact_note": "the leading span crosses the x=27.94 mm terminal row, so flat contact is interrupted by pads, pins, and solder tails; adhesion exists only where the tape can contact solder mask, pad gaps, and irregular surfaces",
            "coverage_z_carrier_relative_mm": [-0.92, 11.08],
            "path_end": "the nominal trailing end stops inside the first R8 bend, 6.36 mm of arc length before the branch point; because the inner/outer tape surfaces differ in bent length by 0.89 mm, validation extends the centerline end by 1.0 mm, leaving 5.36 mm before the branch point; it is bonded only into the laminate/ribbon, not back to the PCB, so it does not constrain the input/servo split",
            "strength_status": "undetermined until tape adhesion, wire insulation, and vibration retention are measured",
        },
        "wires": [{key: value for key, value in wire.items() if key != "points"} for wire in paths],
    }


def make_power_wire_harness_meshes(p: DiffDriveParams):
    paths = power_wire_harness_paths(p)
    meshes = []
    for wire in paths:
        meshes.append((f"reference_{wire['name']}", tube_mesh_along_polyline(wire["points"], wire["wire_outer_diameter_mm"] / 2.0)))
    if paths:
        wire_center_y = paths[0]["points"][0][1]
        laminate_center_z = p.power_carrier_center_z + 5.08
        laminate_start = (24.21, wire_center_y, laminate_center_z)
        laminate_bend_start = (38.0, wire_center_y, laminate_center_z)
        laminate_points = [laminate_start, (29.21, wire_center_y, laminate_center_z), laminate_bend_start]
        laminate_points.extend(arc_xy_inward_points(laminate_bend_start, 8.0, laminate_center_z))
        laminate_points = trim_polyline_to_length(laminate_points, 21.0)
        laminate = rectangular_ribbon_mesh_along_xy_path(laminate_points, 1.0, 6.1)
        meshes.append(("reference_d30v30f5_servo_kapton_laminate", laminate))
        input_volume_spec = power_wire_harness_plan(p)["connection_envelopes"]["input_service_volume"]
        input_volume = trimesh.creation.box(input_volume_spec["size_mm"])
        input_volume.apply_translation(input_volume_spec["center_global_mm"])
        meshes.append(("reference_d30v30f5_input_power_service_volume", input_volume))
        for wire in paths:
            if wire["branch"] != "servo":
                continue
            end = wire["points"][-1]
            splice_center_x = wire.get("splice_center_x_mm", end[0])
            splice = tube_mesh_along_polyline(
                [(splice_center_x - 7.5, end[1], end[2]), (splice_center_x + 7.5, end[1], end[2])],
                1.5,
                sections=16,
            )
            meshes.append((f"reference_{wire['name']}_power_injection_splice", splice))
    return meshes


def power_wire_harness_intentional_contact(name_a: str, name_b: str):
    anchor = "reference_d30v30f5_servo_kapton_laminate"
    wire_prefix = "reference_d30v30f5_servo_route_awg24_"
    if {name_a, name_b} in ({anchor, "reference_d30v30f5_servo"}, {anchor, "reference_power_carrier"}):
        return "Kapton laminate intentionally bonds to the module edge as the strain-relief contact surface"
    if anchor in (name_a, name_b) and (name_a.startswith(wire_prefix) or name_b.startswith(wire_prefix)):
        return "Kapton laminate intentionally sandwiches the wire ribbon"
    splice_pairs = {
        "reference_d30v30f5_servo_route_awg24_gnd_servo_power_injection_splice": "reference_d30v30f5_servo_route_awg24_gnd_servo",
        "reference_d30v30f5_servo_route_awg24_out_servo_power_injection_splice": "reference_d30v30f5_servo_route_awg24_out_servo",
    }
    for splice, wire in splice_pairs.items():
        if {name_a, name_b} == {splice, wire}:
            return "power-injection splice intentionally surrounds the connecting wire"
    input_volume = "reference_d30v30f5_input_power_service_volume"
    input_wires = {"reference_d30v30f5_servo_route_awg24_vin", "reference_d30v30f5_servo_route_awg24_gnd_input"}
    if input_volume in (name_a, name_b) and (name_a in input_wires or name_b in input_wires):
        return "input service volume intentionally contains the input wire ends"
    return None


def power_carrier_header_rects(p: DiffDriveParams | None = None):
    is_dual_d30 = p is not None and p.power_carrier_layout == POWER_CARRIER_LAYOUT_DUAL_D30
    rects = [
        ("D30V30F5 logic header" if is_dual_d30 else "D30V30F5 header", -26.67, -13.97, 7.62, 10.16),
        ("DRV8833 left header", -6.35, -3.81, -10.16, 10.16),
        ("DRV8833 right header", 3.81, 6.35, -10.16, 10.16),
    ]
    if is_dual_d30:
        rects.extend(
            [
                ("D30V30F5 servo header", 26.67, 29.21, -2.54, 10.16),
                ("D30V30F5 servo PG header", 24.13, 26.67, -2.54, 0.0),
            ]
        )
    else:
        rects.append(("D24V22F6 header", 8.89, 21.59, -7.62, -5.08))
    return rects


def circle_rect_gap(x, z, radius, rect):
    _, x0, x1, z0, z1 = rect
    dx = max(x0 - x, 0.0, x - x1)
    dz = max(z0 - z, 0.0, z - z1)
    return math.hypot(dx, dz) - radius


def power_carrier_mounting_checks(p: DiffDriveParams):
    labels = ("left_lower", "left_upper", "right_upper", "right_lower")
    screw_head_r = p.power_carrier_screw_head_diameter / 2.0
    screw_hole_r = p.power_carrier_screw_clearance / 2.0
    terminal_pad_r = 0.9
    insulation_r = p.power_carrier_insulation_radius
    terminals = power_carrier_terminal_holes(p)
    header_rects = power_carrier_header_rects(p)
    carrier_x0, carrier_x1 = power_carrier_x_edges(p)
    rows = []
    for label, (x, z_rel) in zip(labels, p.power_carrier_mounting_holes, strict=True):
        z = p.power_carrier_center_z + z_rel
        boss_r = power_carrier_boss_radius(p, label)
        tire_rows = []
        for side in (-1, 1):
            wheel = p.wheel_center(side)
            xz_distance = math.hypot(x - wheel[0], z - wheel[2])
            tire_rows.append(
                {
                    "side": side,
                    "tire_surface_clearance_mm": round(xz_distance - p.wheel_radius - boss_r, 2),
                    "expanded_arch_root_margin_mm": round(xz_distance - (p.wheel_radius + 1.5) - boss_r, 2),
                }
            )
        nearest_terminal = min(math.hypot(x - tx, z_rel - tz) for _, tx, tz in terminals)
        header_clearance = min(circle_rect_gap(x, z_rel, screw_head_r, rect) for rect in header_rects)
        center_to_edge = min(x - carrier_x0, carrier_x1 - x, 12.0 - abs(z_rel))
        rows.append(
            {
                "position": label,
                "carrier_relative_xz_mm": [x, z_rel],
                "global_xz_mm": [x, round(z, 2)],
                "boss_diameter_mm": round(boss_r * 2.0, 2),
                "nearest_terminal_center_distance_mm": round(nearest_terminal, 2),
                "terminal_pad_edge_clearance_mm": round(nearest_terminal - screw_head_r - terminal_pad_r, 2),
                "header_plastic_clearance_mm": round(header_clearance, 2),
                "insulation_circle_clearance_mm": round(nearest_terminal - insulation_r, 2),
                "carrier_center_to_edge_mm": round(center_to_edge, 2),
                "carrier_edge_ligament_mm": round(center_to_edge - screw_hole_r, 2),
                "wheel": tire_rows,
            }
        )

    empty_land_rows = []
    for land in power_carrier_empty_lands(p):
        lx, lz = land["carrier_relative_xz_mm"]
        screw_label, screw_x, screw_z_rel = min(
            ((label, x, z_rel) for label, (x, z_rel) in zip(labels, p.power_carrier_mounting_holes, strict=True)),
            key=lambda row: math.hypot(lx - row[1], lz - row[2]),
        )
        plane_center_distance = math.hypot(lx - screw_x, lz - screw_z_rel)
        empty_land_rows.append(
            {
                **land,
                "nearest_screw_position": screw_label,
                "horizontal_center_distance_mm": round(plane_center_distance, 3),
                "nominal_vertical_air_gap_mm": round(p.power_carrier_pin_header_standoff - p.power_carrier_screw_head_height, 2),
                "no_horizontal_overlap_if_land_outer_radius_below_mm": round(plane_center_distance - screw_head_r, 3),
                "edge_distance_formula": "sqrt(max(0, horizontal_center_distance - screw_head_radius - land_outer_radius)^2 + nominal_vertical_air_gap^2)",
                "land_outer_radius_status": "not dimensioned in the official dimension diagram and not separable as copper geometry in the official STEP; measure before assembly",
            }
        )

    header_rect_clearance_rows = []
    for rect in header_rects:
        header_rect_clearance_rows.append(
            {
                "header": rect[0],
                "minimum_screw_head_edge_clearance_mm": round(
                    min(circle_rect_gap(x, z_rel, screw_head_r, rect) for x, z_rel in p.power_carrier_mounting_holes),
                    3,
                ),
            }
        )

    terminal_hole_radius = 0.5
    cutting_inner_error = 0.5
    terminal_edge_rows = []
    for name, terminal_x, terminal_z in terminals:
        center_to_edge = min(terminal_x - carrier_x0, carrier_x1 - terminal_x, 12.0 - abs(terminal_z))
        terminal_edge_rows.append(
            {
                "terminal": name,
                "carrier_relative_xz_mm": [terminal_x, terminal_z],
                "center_to_edge_mm": round(center_to_edge, 3),
                "fr4_ligament_nominal_mm": round(center_to_edge - terminal_hole_radius, 3),
                "fr4_ligament_after_cut_error_mm": round(center_to_edge - terminal_hole_radius - cutting_inner_error, 3),
                "copper_edge_clearance_nominal_mm": round(center_to_edge - terminal_pad_r, 3),
                "copper_edge_clearance_after_cut_error_mm": round(center_to_edge - terminal_pad_r - cutting_inner_error, 3),
            }
        )
    min_terminal_fr4 = min(row["fr4_ligament_nominal_mm"] for row in terminal_edge_rows)
    min_terminal_fr4_worst = min(row["fr4_ligament_after_cut_error_mm"] for row in terminal_edge_rows)
    min_terminal_copper = min(row["copper_edge_clearance_nominal_mm"] for row in terminal_edge_rows)
    min_terminal_copper_worst = min(row["copper_edge_clearance_after_cut_error_mm"] for row in terminal_edge_rows)

    if p.power_carrier_layout == POWER_CARRIER_LAYOUT_DUAL_D30:
        assembly_sequence = [
            "Cut the PCB32-73 validation carrier to the asymmetric x=-29.00/+30.50 mm outline and open the four lattice holes before soldering.",
            "Loose-fit the pin headers and modules as an alignment jig, solder only the carrier underside, and trim pins to 2 mm or less.",
            "Install the motors and press both wheels before carrier mounting; a wheel cannot pass the fixed carrier during press fitting.",
            "Remove the modules, mount the empty carrier outside the installed wheels with four M2x8 low-head screws while the screw heads are fully accessible.",
            "Reinsert the modules onto the fixed pins and solder the exposed module outer faces before installing the upper frame, battery, or closing shell; no carrier-backside soldering is needed after mounting.",
            "Rotate the right D30V30F5 90 degrees with its terminal column toward +x, keep the module z offset at +1.27 mm, and flatten the +x wiring within the stated envelope.",
            "Complete this soldering before closing the acrylic shell; hot tool access relies on the open hemisphere, not on in-shell service access.",
        ]
        bottom_side_evidence = {
            "method": "exact projected-triangle clearance against manufacturer STEP triangles below each module underside; edge clearance is center distance minus the 2.0 mm screw-head radius; horizontal values are screening evidence, not the insulation acceptance rule",
            "d30v30f5_logic": "minimum horizontal edge clearance 0.697 mm at left_lower and 4.943 mm at left_upper",
            "d30v30f5_servo_rotated": "minimum horizontal edge clearance 2.438 mm at right_upper and 3.475 mm at right_lower",
            "minimum_horizontal_edge_clearance_mm": 0.697,
            "required_horizontal_edge_clearance_mm": 0.5,
        }
        solder_scope_after = [
            "5 D30V30F5 logic edge pads plus the optional PG pad if that pin is populated",
            "16 DRV8833 pads",
            "5 rotated D30V30F5 servo edge pads plus the optional PG pad if that pin is populated",
        ]
        soldering_method_modules = "D30V30F5 in both orientations and DRV8833"
        target_pad_count = 28
        minimum_component_margins = {"d30v30f5": 0.74, "drv8833": 0.58}
        unverified_physical_conditions = [
            "両D30V30F5裏面のはんだ盛り・実装個体差・部品高さと、実測G-Pが0.500mm以上かは組立前に実測する。",
            "右側D30V30F5のPG端子を実装するか、配線扁平化とstrain reliefが図面包絡へ収まるかは初号機で確認する。",
            "ピンヘッダのピン長・樹脂厚公差・ねじ頭高さ・印刷ボス位置は初号機で実測する。",
            "車輪を1回転させた下側ボスとの実測最小隙間が1.5mm以上であることを組立後に確認する。",
            "実部品での挿入/ストリップトルク・振動・落下・半田付け試験は未実施である。",
            "下側φ4mmボスはM2標準ボス外径5mmを下回るため、印刷クーポンまたは初号機で割れ・白化・層間剥離と20N引抜耐力を確認する。",
            "PETG60%以上だけでなく3層以上の壁でボス環状部が密に印刷されることをスライスプレビューで確認する。",
        ]
    else:
        assembly_sequence = [
            "Cut the PCB32-73 carrier and open the four lattice holes before soldering.",
            "Loose-fit the pin headers and modules as an alignment jig, solder only the carrier underside, and trim pins to 2 mm or less.",
            "Install the motors and press both wheels before carrier mounting; a wheel cannot pass the fixed carrier during press fitting.",
            "Remove the modules, mount the empty carrier outside the installed wheels with four M2x8 low-head screws while the screw heads are fully accessible.",
            "Reinsert the modules onto the fixed pins and solder the exposed module outer faces before installing the upper frame, battery, or closing shell; no carrier-backside soldering is needed after mounting.",
            "Leave the D24V22F6 second GND empty: remove that pin from a continuous header; no pin, solder, jumper, or added carrier hole.",
            "Complete this soldering before closing the acrylic shell; hot tool access relies on the open hemisphere, not on in-shell service access.",
        ]
        bottom_side_evidence = {
            "method": "exact projected-triangle clearance against manufacturer STEP triangles below each module underside; edge clearance is center distance minus the 2.0 mm screw-head radius",
            "d30v30f5": "minimum horizontal edge clearance 0.697 mm at left_lower and 4.943 mm at left_upper",
            "d24v22f6": "minimum horizontal edge clearance 3.474 mm at right_lower and 5.406 mm at right_upper",
            "minimum_horizontal_edge_clearance_mm": 0.697,
            "required_horizontal_edge_clearance_mm": 0.5,
        }
        solder_scope_after = [
            "5 D30V30F5 edge pads plus the optional PG pad if that pin is populated",
            "16 DRV8833 pads",
            "5 D24V22F6 edge pads",
        ]
        soldering_method_modules = "D30V30F5, DRV8833, and D24V22F6"
        target_pad_count = 27
        minimum_component_margins = {"d30v30f5": 0.74, "drv8833": 0.58, "d24v22f6": 0.48}
        unverified_physical_conditions = [
            "D24V22F6裏面は公式STEP上で右2ねじ直下の突起なしだが、実物のはんだ盛り・実装個体差・部品高さを組立前に目視実測する。",
            "D24V22F6第2GNDの空きランド外径は公式寸法図に無く、外縁間の厳密な3D距離は組立前に実測する。",
            "ピンヘッダのピン長・樹脂厚公差・ねじ頭高さ・印刷ボス位置は初号機で実測する。",
            "車輪を1回転させた下側ボスとの実測最小隙間が1.5mm以上であることを組立後に確認する。",
            "実部品での挿入/ストリップトルク・振動・落下・半田付け試験は未実施である。",
            "下側φ4mmボスはM2標準ボス外径5mmを下回るため、印刷クーポンまたは初号機で割れ・白化・層間剥離と20N引抜耐力を確認する。",
            "PETG60%以上だけでなく3層以上の壁でボス環状部が密に印刷されることをスライスプレビューで確認する。",
        ]

    hull_area = 0.0
    points = list(p.power_carrier_mounting_holes)
    for index, (x0, z0) in enumerate(points):
        x1, z1 = points[(index + 1) % len(points)]
        hull_area += x0 * z1 - x1 * z0
    screw_length = 8.0
    screw_engagement = screw_length - 1.2
    pilot_depth_from_carrier_inner = 9.5
    checks = {
        "scheme": "carrier_only_four_point_non_clamping",
        "power_carrier_layout": p.power_carrier_layout,
        "validation_only": p.power_carrier_layout == POWER_CARRIER_LAYOUT_DUAL_D30,
        "carrier_outline_x_mm": [round(carrier_x0, 3), round(carrier_x1, 3)],
        "carrier_width_mm": round(carrier_x1 - carrier_x0, 3),
        "carrier_height_mm": 24.0,
        "wheel_contact_spacing_mm": round(2.0 * p.contact_half_track, 3),
        "mounting_holes_carrier_relative_xz_mm": [list(row) for row in p.power_carrier_mounting_holes],
        "mounting_hole_diameter_mm": p.power_carrier_screw_clearance,
        "mounting_hole_tolerance_mm": "+0.10/-0.00",
        "screw": "SUNCO ultra-thin NS low-head stainless M2x8, existing purchase",
        "screw_head_diameter_mm": p.power_carrier_screw_head_diameter,
        "screw_head_height_mm": p.power_carrier_screw_head_height,
        "hex_socket_across_flats_mm": 1.3,
        "pin_header_standoff_mm": p.power_carrier_pin_header_standoff,
        "screw_head_to_module_bottom_gap_mm": round(p.power_carrier_pin_header_standoff - p.power_carrier_screw_head_height, 2),
        "screw_radial_clearance_mm": round((p.power_carrier_screw_clearance - 2.0) / 2.0, 2),
        "power_carrier_boss_height_mm": p.power_carrier_boss_height,
        "pilot_hole_diameter_mm": p.electronics_screw_pilot,
        "screw_engagement_mm": round(screw_engagement, 2),
        "screw_end_clearance_mm": round(pilot_depth_from_carrier_inner - screw_engagement, 2),
        "lower_boss_diameter_mm": p.power_carrier_lower_boss_diameter,
        "lower_boss_pilot_wall_mm": round((p.power_carrier_lower_boss_diameter - p.electronics_screw_pilot) / 2.0, 2),
        "insulation_radius_mm": insulation_r,
        "assumed_terminal_copper_pad_radius_mm": terminal_pad_r,
        "max_conductive_radius_for_0p5mm_gap_mm": round(min(row["nearest_terminal_center_distance_mm"] for row in rows) - insulation_r, 2),
        "empty_lands": empty_land_rows,
        "support_hull_area_mm2": round(abs(hull_area) / 2.0, 1),
        "header_rect_clearances": header_rect_clearance_rows,
        "terminal_edge_ligaments": terminal_edge_rows,
        "terminal_edge_method": "hole radius 0.5 mm, assumed copper radius 0.9 mm, and 0.5 mm inward cutting error; these are edge-margin screening values, not a strength proof",
        "terminal_edge_screening_thresholds_mm": {"fr4_ligament_after_cut_error": 1.0, "copper_edge_clearance_after_cut_error": 0.5},
        "min_terminal_hole_fr4_ligament_mm": round(min_terminal_fr4, 3),
        "min_terminal_hole_fr4_ligament_after_cut_error_mm": round(min_terminal_fr4_worst, 3),
        "min_terminal_copper_edge_clearance_mm": round(min_terminal_copper, 3),
        "min_terminal_copper_edge_clearance_after_cut_error_mm": round(min_terminal_copper_worst, 3),
        "rows": rows,
        "assembly_sequence": assembly_sequence,
        "bottom_side_evidence": bottom_side_evidence,
        "soldering_access": "carrier underside pin/wire joints are completed before mounting; after mounting only the 27 exposed module outer-face header pads remain, and no carrier-backside soldering is needed",
        "soldering_scope": {
            "before_carrier_mounting": [
                "all pin-header solder joints on the PCB32-73 carrier underside",
                "any power or jumper wire landing that requires carrier-backside access",
                "trimming carrier-backside pin protrusion to 2 mm or less",
            ],
            "after_carrier_mounting": solder_scope_after,
            "not_remaining_after_mounting": "no carrier-underside pad, wire, or trimming operation",
        },
        "soldering_iron_access": {
            "tip_cylinder": "3 mm diameter x 15 mm length, normal to the module solder plane",
            "method": f"triangle-face projection/intersection check against official STEP meshes for {soldering_method_modules}, plus watertight intersection checks against the lower-chassis mesh; the end face may be offset within 0.5 mm while covering the target pad, and the intended pin/fillet contact zone is excluded",
            "target_pad_count": target_pad_count,
            "minimum_adjacent_square_pin_clearance_mm": 0.087,
            "minimum_component_triangle_radial_margin_mm": minimum_component_margins,
            "assembly_condition": "perform with the working-side shell hemisphere absent; motors and wheels may remain installed because they stay inboard of the outward tip cylinders",
        },
        "unverified_physical_conditions": unverified_physical_conditions,
    }
    checks["min_tire_surface_clearance_mm"] = min(wheel["tire_surface_clearance_mm"] for row in rows for wheel in row["wheel"])
    checks["min_expanded_arch_root_margin_mm"] = min(wheel["expanded_arch_root_margin_mm"] for row in rows for wheel in row["wheel"])
    checks["min_terminal_center_distance_mm"] = min(row["nearest_terminal_center_distance_mm"] for row in rows)
    checks["min_terminal_pad_edge_clearance_mm"] = min(row["terminal_pad_edge_clearance_mm"] for row in rows)
    checks["min_header_plastic_clearance_mm"] = min(row["header_plastic_clearance_mm"] for row in rows)
    checks["min_carrier_center_to_edge_mm"] = min(row["carrier_center_to_edge_mm"] for row in rows)
    checks["min_carrier_edge_ligament_mm"] = min(row["carrier_edge_ligament_mm"] for row in rows)
    tire_error_budget = checks["min_tire_surface_clearance_mm"] - 1.5
    carrier_inner_y = -(24.5 + p.power_carrier_boss_height + 0.5)
    negative_face_y, _ = p.motor_body_span_y(-1)
    shaft_end_y = negative_face_y - p.motor_shaft_length
    wheel_outer_y = p.wheel_center(-1)[1] - p.wheel_width / 2.0
    least_outward_tip_start_y = carrier_inner_y - 1.2 - p.power_carrier_pin_header_standoff - 1.0
    checks["wheel_installation_order"] = {
        "requirement": "press both wheels before mounting the power carrier",
        "wheel_outer_face_y_mm": round(float(wheel_outer_y), 2),
        "motor_shaft_end_y_mm": round(shaft_end_y, 2),
        "carrier_inner_face_y_mm": round(carrier_inner_y, 2),
        "wheel_to_carrier_inner_gap_mm": round(float(wheel_outer_y) - carrier_inner_y, 2),
        "shaft_to_carrier_inner_gap_mm": round(shaft_end_y - carrier_inner_y, 2),
        "soldering_plane_separation_mm": round(shaft_end_y - least_outward_tip_start_y, 2),
        "pass": carrier_inner_y < wheel_outer_y and carrier_inner_y < shaft_end_y and shaft_end_y > least_outward_tip_start_y,
    }
    checks["tire_tolerance"] = {
        "required_clearance_mm": 1.5,
        "nominal_minimum_clearance_mm": checks["min_tire_surface_clearance_mm"],
        "available_error_budget_mm": round(tire_error_budget, 2),
        "included_effects": [
            "boss center x/z error toward the wheel",
            "boss radius print error",
            "assembled wheel radial runout",
        ],
        "example_measurement_budget_mm": {
            "boss_center_error_toward_wheel": 0.15,
            "boss_radius_print_error": 0.10,
            "wheel_radial_runout": 0.25,
            "total": 0.50,
        },
        "acceptance": "after assembly, rotate each wheel once and measure at least 1.5 mm to the lower boss; the dimensional budget is only pre-measurement guidance",
    }
    checks["pass"] = {
        "tire_surface_at_least_1p5mm": checks["min_tire_surface_clearance_mm"] >= 1.5,
        "bosses_outside_expanded_arch": checks["min_expanded_arch_root_margin_mm"] > 0.0,
        "terminal_pads_clear_screw_heads": checks["min_terminal_pad_edge_clearance_mm"] >= 1.5,
        "pin_header_plastic_clear": checks["min_header_plastic_clearance_mm"] >= 1.5,
        "screw_end_not_bottoming": checks["screw_end_clearance_mm"] >= 2.0,
        "insulation_circle_excludes_implemented_terminals": min(row["insulation_circle_clearance_mm"] for row in rows) > 0.0,
        "terminal_hole_edge_margin_after_cut_error": min_terminal_fr4_worst >= 1.0 and min_terminal_copper_worst >= 0.5,
        "wheel_installation_order_geometry": checks["wheel_installation_order"]["pass"],
    }
    return checks


def power_boss_mesh_checks(lower_chassis_mesh, p: DiffDriveParams):
    vertices = np.asarray(lower_chassis_mesh.vertices)
    expected_boss_face_y = -(24.5 + p.power_carrier_boss_height + 0.5)
    expected_pilot_bottom_y = -(27.0 - 10.0 / 2.0)
    rows = []
    for label, (x, z) in power_carrier_hole_rows(p):
        selected = (np.abs(vertices[:, 0] - x) < 1.0) & (np.abs(vertices[:, 2] - z) < 1.0) & (vertices[:, 1] < 0.0)
        ys = vertices[selected, 1]
        row = {
            "position": label,
            "global_xz_mm": [x, round(z, 2)],
            "nearby_vertex_count": int(len(ys)),
        }
        if len(ys):
            row.update(
                {
                    "boss_face_y_mm": round(float(np.min(ys)), 2),
                    "pilot_bottom_y_mm": round(float(np.max(ys)), 2),
                    "pass": len(ys) > 100
                    and abs(float(np.min(ys)) - expected_boss_face_y) < 0.15
                    and abs(float(np.max(ys)) - expected_pilot_bottom_y) < 0.15,
                }
            )
        else:
            row["pass"] = False
        rows.append(row)
    return rows


def write_power_carrier_mounting_drawing(p: DiffDriveParams, output_path: Path | None = None):
    checks = power_carrier_mounting_checks(p)
    carrier_x0, carrier_x1 = power_carrier_x_edges(p)
    carrier_width = carrier_x1 - carrier_x0
    is_dual_d30 = p.power_carrier_layout == POWER_CARRIER_LAYOUT_DUAL_D30
    scale = 8.0
    left = 35.0
    top = 42.0

    def sx(x):
        return left + (x - carrier_x0) * scale

    def sz(z):
        return top + (12.0 - z) * scale

    def rect_svg(label, x_center, z_center, width, height, color):
        x0 = sx(x_center - width / 2.0)
        y0 = sz(z_center + height / 2.0)
        return [
            f'<rect x="{x0:.1f}" y="{y0:.1f}" width="{width * scale:.1f}" height="{height * scale:.1f}" fill="{color}" fill-opacity="0.10" stroke="{color}" stroke-width="1.4"/>',
            f'<text x="{x0 + 3:.1f}" y="{y0 + 13:.1f}" font-size="10" fill="{color}">{label}</text>',
        ]

    canvas_height = 840 if is_dual_d30 else 540
    title = (
        "AIDA 電源キャリア PCB32-73 59.5×24 非対称検証図（dual D30・製作図ではない）"
        if is_dual_d30
        else "AIDA 電源キャリア PCB32-73 58×24 製作図（非共締め4点固定）"
    )
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="900" height="{canvas_height}" viewBox="0 0 900 {canvas_height}">',
        f'<rect width="900" height="{canvas_height}" fill="white"/>',
        f'<text x="35" y="24" font-size="17" font-weight="bold">{title}</text>',
        f'<rect x="{sx(carrier_x0):.1f}" y="{sz(12):.1f}" width="{carrier_width * scale:.1f}" height="{24 * scale:.1f}" fill="#fafafa" stroke="#111" stroke-width="2"/>',
        f'<line x1="{sx(carrier_x0):.1f}" x2="{sx(carrier_x1):.1f}" y1="{sz(0):.1f}" y2="{sz(0):.1f}" stroke="#999" stroke-dasharray="3 3"/>',
        f'<line x1="{sx(0):.1f}" x2="{sx(0):.1f}" y1="{sz(-12):.1f}" y2="{sz(12):.1f}" stroke="#999" stroke-dasharray="3 3"/>',
    ]
    dim_y = 246.0
    dim_x0 = sx(carrier_x0)
    dim_x1 = sx(carrier_x1)
    if is_dual_d30:
        svg.extend(
            [
                f'<line x1="{dim_x0:.1f}" x2="{dim_x1:.1f}" y1="{dim_y:.1f}" y2="{dim_y:.1f}" stroke="#333" stroke-width="0.8"/>',
                f'<polygon points="{dim_x0 + 5:.1f},{dim_y - 3:.1f} {dim_x0 + 5:.1f},{dim_y + 3:.1f} {dim_x0:.1f},{dim_y:.1f}" fill="#333"/>',
                f'<polygon points="{dim_x1 - 5:.1f},{dim_y - 3:.1f} {dim_x1 - 5:.1f},{dim_y + 3:.1f} {dim_x1:.1f},{dim_y:.1f}" fill="#333"/>',
                f'<text x="{(dim_x0 + dim_x1) / 2.0 - 72:.1f}" y="{dim_y - 3:.1f}" font-size="9" fill="#333">{carrier_width:.2f}mm（x {carrier_x0:+.2f}/{carrier_x1:+.2f}）</text>',
                f'<line x1="22.0" x2="22.0" y1="{sz(12):.1f}" y2="{sz(-12):.1f}" stroke="#333" stroke-width="0.8"/>',
                f'<polygon points="19.0,{sz(12) + 5:.1f} 25.0,{sz(12) + 5:.1f} 22.0,{sz(12):.1f}" fill="#333"/>',
                f'<polygon points="19.0,{sz(-12) - 5:.1f} 25.0,{sz(-12) - 5:.1f} 22.0,{sz(-12):.1f}" fill="#333"/>',
                '<text x="4" y="140" font-size="9" fill="#333">24.00mm</text>',
            ]
        )
    for ix in range(-12, 13):
        x = ix * 2.54
        if x < carrier_x0 + 0.5 or x > carrier_x1 - 0.5:
            continue
        for iz in range(-5, 5):
            z = iz * 2.54 + 1.27
            if abs(z) <= 11.5:
                svg.append(f'<circle cx="{sx(x):.1f}" cy="{sz(z):.1f}" r="3.2" fill="#d7d7d7"/>')
    module_rects = [
        ("D30V30F5 logic" if is_dual_d30 else "D30V30F5", -17.78, 0.0, 17.78, 20.32, "#b33791"),
        ("DRV8833", 0.0, 0.0, 12.70, 20.32, "#2277aa"),
    ]
    if is_dual_d30:
        module_rects.append(("D30V30F5 servo 90°", 19.05, 1.27, 20.32, 17.78, "#b33791"))
    else:
        module_rects.append(("D24V22F6", 17.78, 1.27, 17.78, 17.78, "#227722"))
    for args in module_rects:
        svg.extend(rect_svg(*args))
    for name, x, z in power_carrier_terminal_holes(p):
        color = "#d62728" if name.startswith("D30") else "#1f77b4" if name.startswith("DRV") else "#2ca02c"
        svg.append(f'<circle cx="{sx(x):.1f}" cy="{sz(z):.1f}" r="2.4" fill="{color}"/>')
    for land in checks["empty_lands"]:
        x, z = land["carrier_relative_xz_mm"]
        svg.append(f'<circle cx="{sx(x):.1f}" cy="{sz(z):.1f}" r="{0.508 * scale:.1f}" fill="none" stroke="#9467bd" stroke-width="1.5"/>')
        svg.append(f'<line x1="{sx(x)-4:.1f}" x2="{sx(x)+4:.1f}" y1="{sz(z)-4:.1f}" y2="{sz(z)+4:.1f}" stroke="#9467bd" stroke-width="1"/>')
    for row in checks["rows"]:
        x, z = row["carrier_relative_xz_mm"]
        svg.append(f'<circle cx="{sx(x):.1f}" cy="{sz(z):.1f}" r="{checks["insulation_radius_mm"] * scale:.1f}" fill="none" stroke="#ff7f0e" stroke-dasharray="4 3" stroke-width="1.2"/>')
        svg.append(f'<circle cx="{sx(x):.1f}" cy="{sz(z):.1f}" r="{2.0 * scale:.1f}" fill="none" stroke="#ff7f0e" stroke-width="1.5"/>')
        svg.append(f'<circle cx="{sx(x):.1f}" cy="{sz(z):.1f}" r="{p.power_carrier_screw_clearance / 2.0 * scale:.1f}" fill="white" stroke="#d62728" stroke-width="2"/>')
    if is_dual_d30:
        x0 = sx(27.94)
        x1 = sx(31.2)
        y = sz(3.81)
        svg.append(f'<line x1="{x0:.1f}" x2="{x1:.1f}" y1="{y:.1f}" y2="{y:.1f}" stroke="#b33791" stroke-width="2"/>')
        svg.append(f'<polygon points="{x1 - 5:.1f},{y - 4:.1f} {x1 - 5:.1f},{y + 4:.1f} {x1:.1f},{y:.1f}" fill="#b33791"/>')
        svg.append(f'<text x="{x0 - 8:.1f}" y="{y - 7:.1f}" font-size="9" fill="#b33791">servo +x扁平</text>')
    else:
        for x, z0, z1, label, color in (
            (-17.78, 8.9, 11.8, "5V +z", "#b33791"),
            (15.24, -6.4, -11.8, "6V -z", "#227722"),
        ):
            y0 = sz(z0)
            y1 = sz(z1)
            direction = -1 if z1 > z0 else 1
            svg.append(f'<line x1="{sx(x):.1f}" x2="{sx(x):.1f}" y1="{y0:.1f}" y2="{y1:.1f}" stroke="{color}" stroke-width="2"/>')
            svg.append(f'<polygon points="{sx(x)-4:.1f},{y1 + 5 * direction:.1f} {sx(x)+4:.1f},{y1 + 5 * direction:.1f} {sx(x):.1f},{y1:.1f}" fill="{color}"/>')
            svg.append(f'<text x="{sx(x)+6:.1f}" y="{(y0 + y1) / 2.0:.1f}" font-size="9" fill="{color}">{label}</text>')
    svg.extend(
        [
            (
                '<text x="35" y="258" font-size="11" fill="#555">灰: 格子 / 色点: 実装端子 / 橙: ねじ頭と水平確認円 / 赤円: M2穴（+x右、+z上）</text>'
                if is_dual_d30
                else '<text x="35" y="258" font-size="11" fill="#555">灰: 格子 / 色点: 実装端子 / 橙: ねじ頭と絶縁円 / 赤円: M2穴 / 紫: 空きGND（+x右、+z上）</text>'
            ),
            (
                '<text x="535" y="48" font-size="13" font-weight="bold">M2穴座標（x=0格子基準, mm）</text>'
                if is_dual_d30
                else '<text x="535" y="48" font-size="13" font-weight="bold">M2穴座標（キャリア中心基準, mm）</text>'
            ),
        ]
    )
    for index, row in enumerate(checks["rows"]):
        x, z = row["carrier_relative_xz_mm"]
        position_jp = {"left_lower": "左下", "left_upper": "左上", "right_upper": "右上", "right_lower": "右下"}[row["position"]]
        svg.append(f'<text x="535" y="{70 + index * 20}" font-size="12">{position_jp}: x={x:+.2f}, z={z:+.2f}</text>')
    svg.extend(
        [
            f'<text x="535" y="160" font-size="12">最小値: タイヤ隙間 {checks["min_tire_surface_clearance_mm"]:.2f}mm</text>',
            f'<text x="535" y="180" font-size="12">ヘッダ樹脂隙間 {checks["min_header_plastic_clearance_mm"]:.2f}mm</text>',
            f'<text x="535" y="200" font-size="12">実装端子中心距離 {checks["min_terminal_center_distance_mm"]:.2f}mm</text>',
            f'<text x="535" y="220" font-size="12">穴端リガメント {checks["min_carrier_edge_ligament_mm"]:.2f}mm</text>',
            f'<text x="535" y="238" font-size="11">端子穴FR4 {checks["min_terminal_hole_fr4_ligament_mm"]:.2f}/最悪{checks["min_terminal_hole_fr4_ligament_after_cut_error_mm"]:.2f}mm</text>',
            f'<text x="535" y="256" font-size="11" fill="#555">M2通し穴: φ{p.power_carrier_screw_clearance:.1f} +0.10/-0、既存格子穴に同心。六角1.3。</text>',
            f'<text x="535" y="274" font-size="11" fill="#555">橙円r{checks["insulation_radius_mm"]:.1f}mmは水平スクリーニング。絶縁判定は実測G-P≧0.500mm。</text>',
            f'<text x="535" y="292" font-size="11" fill="#555">端子銅箔端部余白 {checks["min_terminal_copper_edge_clearance_mm"]:.2f}/最悪{checks["min_terminal_copper_edge_clearance_after_cut_error_mm"]:.2f}mm。</text>',
            (
                '<text x="535" y="310" font-size="11" fill="#555">右D30は90°回転、zオフセット+1.27mm、端子列を+xへ向ける。</text>'
                if is_dual_d30
                else '<text x="535" y="310" font-size="11" fill="#555">F6第2GND(x=10.16,z=+4.318)はピン・はんだ禁止、空き。</text>'
            ),
            (
                '<text x="535" y="328" font-size="11" fill="#555">検証専用。採用・購入・印刷・現行製作図への反映は保留。</text>'
                if is_dual_d30
                else '<text x="535" y="328" font-size="11" fill="#555">D30/F6端子列は図のx位置へ固定し、左右反転禁止。</text>'
            ),
            (
                '<text x="535" y="145" font-size="10" fill="#555">切出し: x=-29.00/+30.50mmの非対称59.5mm。穴座標はx=0基準。</text>'
                if is_dual_d30
                else '<text x="535" y="145" font-size="10" fill="#555">切出し: 幅中央、長手中心+1.27mmずらし。</text>'
            ),
            '<text x="45" y="292" font-size="13" font-weight="bold">断面概念図（y方向、横位置は示意）</text>',
        ]
    )
    y_module = 310.0
    y_bottom = y_module + 25.0
    header_h = 2.54 * 12.0
    screw_h = 1.1 * 12.0
    carrier_h = 1.2 * 12.0
    y_header_bottom = y_bottom + header_h
    y_carrier_bottom = y_header_bottom + carrier_h
    svg.extend(
        [
            f'<rect x="90" y="{y_module}" width="310" height="25" fill="#b33791" fill-opacity="0.18" stroke="#b33791"/>',
            f'<rect x="90" y="{y_bottom}" width="310" height="{header_h}" fill="#dddddd" fill-opacity="0.35" stroke="#888" stroke-dasharray="3 3"/>',
            f'<rect x="118" y="{y_header_bottom - screw_h}" width="78" height="{screw_h}" fill="#ff7f0e" fill-opacity="0.55" stroke="#cc6600"/>',
            f'<rect x="90" y="{y_header_bottom}" width="310" height="{carrier_h}" fill="#228844" fill-opacity="0.30" stroke="#226622"/>',
            f'<rect x="90" y="{y_carrier_bottom}" width="310" height="45" fill="#6666aa" fill-opacity="0.20" stroke="#555588"/>',
            f'<rect x="145" y="{y_header_bottom}" width="18" height="{45 + carrier_h}" fill="#ff7f0e" fill-opacity="0.45"/>',
            f'<text x="410" y="{y_module + 17}" font-size="11">モジュール基板</text>',
            f'<text x="410" y="{y_bottom + 11}" font-size="11">下面までの空気隙間 1.44mm</text>',
            f'<text x="410" y="{y_header_bottom - 4}" font-size="11">ヘッダ樹脂 2.54mm / ねじ頭 1.10mm</text>',
            f'<text x="410" y="{y_header_bottom + 12}" font-size="11">キャリア 1.20mm</text>',
            f'<text x="410" y="{y_carrier_bottom + 27}" font-size="11">印刷ボス: ねじ込み6.8mm、ねじ先余裕2.7mm</text>',
            (
                '<text x="45" y="472" font-size="10" fill="#555">半田範囲: 固定前=キャリア裏面の全半田・配線・切り詰め / 固定後=モジュール外面28パッドのみ。</text>'
                if is_dual_d30
                else '<text x="45" y="472" font-size="10" fill="#555">半田範囲: 固定前=キャリア裏面の全半田・配線・切り詰め / 固定後=モジュール外面27パッドのみ。</text>'
            ),
            '<text x="45" y="488" font-size="10" fill="#555">組立: ボスへM2ハンドタップでねじ山を切り、車輪圧入後に空キャリア固定。外面半田は上部フレーム・電池・半球なし。</text>',
            (
                '<text x="45" y="504" font-size="10" fill="#555">配線: 左D30は+z、右D30は+x。右D30は扁平リボンで外側2mm以内、車輪側隙間へ入れない。</text>'
                if is_dual_d30
                else '<text x="45" y="504" font-size="10" fill="#555">配線: D30は+z、F6は-z。F6の10mm余裕はx=9.5〜21mm、外側2mm以内またはキャリア側へ寄せた扁平束。</text>'
            ),
            f'<text x="45" y="520" font-size="10" fill="#555">公差: タイヤ公称{checks["min_tire_surface_clearance_mm"]:.2f}mm、1.5mmへの誤差余裕{checks["tire_tolerance"]["available_error_budget_mm"]:.2f}mm。位置ずれ+径誤差+車輪振れの合計で管理。</text>',
            '<text x="45" y="536" font-size="10" fill="#555">保証: 車輪1回転で実測隙間≧1.5mm。ボスは3層以上の壁で密にし、割れ・白化・ねじ山崩壊があれば不採用。</text>',
            *(
                [
                    '<text x="45" y="556" font-size="10" fill="#555">右配線: AWG24×4（OD1.6）、EN/PG外部線なし。扁平リボン、中心線y=-37.64、最小曲げR8。</text>',
                    '<text x="45" y="572" font-size="10" fill="#555">固定: 幅12mm Kapton2枚を±y面へラミネート、先端5mmをD30右端外面へ。経路: +x→R8内側→x46で入力/伺服分岐。</text>',
                    '<text x="45" y="588" font-size="10" fill="#555">接続端: 入力x46/y-4、伺服x26/y-18.7とx30/y-21.6。球殻・シーム・タイヤ・傾き・線径・接着強度と接続部品は実測/別設計。</text>',
                ]
                if is_dual_d30
                else []
            ),
            "</svg>",
        ]
    )
    if is_dual_d30:
        extra = [
            '<line x1="35" x2="885" y1="602" y2="602" stroke="#dddddd"/>',
            '<text x="45" y="618" font-size="12" font-weight="bold">Kapton固定と折返し経路の再現寸法</text>',
        ]

        def cz(z):
            return 720.0 - (z - 5.08) * 8.0

        wire_zs = [1.27, 3.81, 6.35, 8.89]
        tape_top = cz(11.08)
        tape_bottom = cz(-0.92)
        wire_circles = "".join(
            f'<circle cx="150" cy="{cz(z):.1f}" r="6.4" fill="#2277aa" fill-opacity="0.45" stroke="#2277aa"/>'
            for z in wire_zs
        )
        extra.extend(
            [
                '<text x="48" y="636" font-size="9" fill="#555">Kaptonラミネート断面（y-z、z幅12mm）</text>',
                f'<rect x="111" y="{tape_top:.1f}" width="12" height="{tape_bottom - tape_top:.1f}" fill="#ff7f0e" fill-opacity="0.45" stroke="#cc6600"/>',
                f'<rect x="177" y="{tape_top:.1f}" width="12" height="{tape_bottom - tape_top:.1f}" fill="#ff7f0e" fill-opacity="0.45" stroke="#cc6600"/>',
                wire_circles,
                '<text x="48" y="650" font-size="8" fill="#b33791">D30外面側</text>',
                '<text x="190" y="650" font-size="8" fill="#555">外側</text>',
                f'<text x="205" y="{cz(8.89):.1f}" font-size="8" fill="#2277aa">4線 z幅9.22</text>',
                f'<text x="205" y="{cz(5.08):.1f}" font-size="8" fill="#cc6600">Kapton z幅12</text>',
                '<text x="45" y="770" font-size="8" fill="#555">±y面2枚で挟む。追加厚は公称0.14mm、検証包絡y厚2.0mm。</text>',
                '<text x="45" y="790" font-size="8" fill="#555">長さ20mm = 基板外面5mm + 直線8.79mm + bend内6.21mm。検証は曲げ内外差0.89mmを吸収するため終端+1mm。</text>',
            ]
        )

        def rx(x):
            return 360.0 + (x - 16.0) * 6.0

        def ry(y):
            return 635.0 + (18.0 - y) * 3.0

        harness = {wire["key"]: wire for wire in power_wire_harness_paths(p)}

        def projected_polyline(wire):
            return " ".join(f"{rx(point[0]):.1f},{ry(point[1]):.1f}" for point in wire["points"])

        input_projection = projected_polyline(harness["vin"])
        servo_gnd_projection = projected_polyline(harness["gnd_servo"])
        servo_out_projection = projected_polyline(harness["out_servo"])
        input_end = harness["vin"]["points"][-1]
        servo_gnd_end = harness["gnd_servo"]["points"][-1]
        servo_out_end = harness["out_servo"]["points"][-1]
        laminate_center_z = p.power_carrier_center_z + 5.08
        laminate_start = (24.21, harness["vin"]["points"][0][1], laminate_center_z)
        laminate_bend_start = (38.0, harness["vin"]["points"][0][1], laminate_center_z)
        laminate_points = [laminate_start, (29.21, harness["vin"]["points"][0][1], laminate_center_z), laminate_bend_start]
        laminate_points.extend(arc_xy_inward_points(laminate_bend_start, 8.0, laminate_center_z))
        laminate_points = trim_polyline_to_length(laminate_points, 21.0)
        laminate_projection = " ".join(f"{rx(point[0]):.1f},{ry(point[1]):.1f}" for point in laminate_points)
        extra.extend(
            [
                '<text x="345" y="622" font-size="9" fill="#555">x-y平面経路（4本はz方向に並び、共通部は1本に重なる）</text>',
                f'<line x1="345" x2="625" y1="{ry(-21.0):.1f}" y2="{ry(-21.0):.1f}" stroke="#6666aa" stroke-dasharray="4 3"/>',
                f'<text x="500" y="{ry(-21.0) - 4:.1f}" font-size="8" fill="#6666aa">電池側面 y=-21</text>',
                f'<rect x="{rx(44.0):.1f}" y="{ry(18.0):.1f}" width="{(52.0 - 44.0) * 6.0:.1f}" height="{(18.0 - (-17.0)) * 3.0:.1f}" fill="#ffaa33" fill-opacity="0.08" stroke="#cc8800" stroke-dasharray="4 3"/>',
                f'<text x="{rx(43.5):.1f}" y="{ry(15.5):.1f}" font-size="8" fill="#cc8800">入力接続予約 8x35x11</text>',
                f'<polyline points="{laminate_projection}" fill="none" stroke="#ff7f0e" stroke-width="5" stroke-opacity="0.35"/>',
                f'<polyline points="{input_projection}" fill="none" stroke="#0088aa" stroke-width="2.5"/>',
                f'<polyline points="{servo_gnd_projection}" fill="none" stroke="#22aa55" stroke-width="2"/>',
                f'<polyline points="{servo_out_projection}" fill="none" stroke="#cc4488" stroke-width="2"/>',
                f'<circle cx="{rx(29.21):.1f}" cy="{ry(-37.64):.1f}" r="3" fill="#0088aa"/>',
                f'<circle cx="{rx(input_end[0]):.1f}" cy="{ry(input_end[1]):.1f}" r="3" fill="#0088aa"/>',
                f'<circle cx="{rx(servo_gnd_end[0]):.1f}" cy="{ry(servo_gnd_end[1]):.1f}" r="3" fill="#22aa55"/>',
                f'<circle cx="{rx(servo_out_end[0]):.1f}" cy="{ry(servo_out_end[1]):.1f}" r="3" fill="#cc4488"/>',
                f'<text x="{rx(28.7):.1f}" y="{ry(-36.7):.1f}" font-size="8" fill="#0088aa">D30端 x29.21</text>',
                f'<text x="{rx(41.0):.1f}" y="{ry(-32.2):.1f}" font-size="8" fill="#0088aa">共通R8</text>',
                f'<text x="{rx(41.8):.1f}" y="{ry(-6.2):.1f}" font-size="8" fill="#0088aa">入力 x46/y-4</text>',
                f'<text x="345" y="{ry(-17.0):.1f}" font-size="8" fill="#22aa55">伺服GND z-15.15</text>',
                f'<text x="345" y="{ry(-20.1):.1f}" font-size="8" fill="#cc4488">OUT赤 z-12.61</text>',
                '<text x="345" y="825" font-size="8" fill="#555">橙: Kapton保守包絡（実長+1mm）、青: 入力2本、緑/赤: 伺服GND/OUT。上昇部はy-z、内側部はx-zのR8。</text>',
            ]
        )
        extra.extend(
            [
                '<text x="665" y="626" font-size="9" font-weight="bold">固定手順</text>',
                '<text x="665" y="644" font-size="8" fill="#555">1. 4本（VIN/GND/GND/OUT）を端子z順に扁平化</text>',
                '<text x="665" y="660" font-size="8" fill="#555">2. 12x20mmのKapton2枚を線束±y面へ貼合</text>',
                '<text x="665" y="676" font-size="8" fill="#555">3. 先端5mmを端子列ごとx24.21〜29.21のD30外面へ押さえる</text>',
                '<text x="665" y="692" font-size="8" fill="#555">4. x38.0で共通R8折返し、x46で分岐</text>',
                '<text x="665" y="708" font-size="8" fill="#555">5. 入力2本はx46/y-4、伺服2本は上昇後x26/x30へ</text>',
                '<text x="665" y="724" font-size="8" fill="#555">長さ20mm=5+8.79+6.21、分岐点前で終端</text>',
                '<text x="665" y="740" font-size="8" fill="#555">全面密着は前提にせず接着強度・実線径は実測判定</text>',
                '<text x="665" y="756" font-size="8" fill="#555">未検証: fuse/XT30実形・付属線経路・実半田</text>',
            ]
        )
        svg[-1:-1] = extra

    path = output_path or OUT / "power_carrier_mounting_drawing.svg"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(svg), encoding="utf-8")
    return path


def make_diff_lower_chassis(p: DiffDriveParams):
    """Battery/ballast keel with integrated open-top N20 motor channels.

    The part is one structural lower chassis.  Its side plates preserve the
    PR #24 carrier boss locations, while wheel arches and a raised battery bay
    make room for the differential drive geometry.  Ballast is split into a
    shallow central lower slab plus deeper fore/aft pockets that clear the
    staggered motor bodies.
    """
    frame_top = p.frame_bottom_z
    flange_bottom = frame_top - 3.0
    parts = []

    # PR #24 keel flange and bolt pattern.
    parts.append(box((38.0, 48.0, 3.0), (0, 0, frame_top - 1.5)))

    # Raised battery-cage side plates.  The inner faces keep the same 44 mm
    # nominal bay width as the original tray.  Wheel arches are cut later.
    wall_bottom = -59.0
    wall_top = flange_bottom + 0.5
    wall_h = wall_top - wall_bottom
    wall_z = wall_bottom + wall_h / 2.0
    for y in (-23.5, 23.5):
        parts.append(box((66.0, 3.0, wall_h), (0, y, wall_z)))

    # Battery locating stop at -X; the +X end remains open for horizontal
    # insertion before the lower chassis is bolted to the upper frame.
    bay_half = (p.battery_box_length + p.battery_clearance) / 2.0
    end_thick = 2.5
    end_h = 15.5
    end_z0 = p.battery_bottom_z - 1.0
    parts.append(box((end_thick, 28.0, end_h), (-(bay_half + end_thick / 2.0), 0, end_z0 + end_h / 2.0)))

    # Two narrow bottom ledges support the raised battery box at its edges
    # without covering the motor channels below the centre of the bay.
    for y in (-20.25, 20.25):
        for x in (-30.0, 30.0):
            parts.append(box((28.0, 5.0, 1.6), (x, y, p.battery_bottom_z - 0.8)))

    # Connect the battery end stop back to the fore ballast tub below the
    # raised battery box.  The bridge overlaps the stop bottom by 0.5 mm;
    # without that overlap the stop is a separate solid.
    parts.append(box((17.0, 8.0, 3.5), (-37.0, 0.0, -47.25)))

    # Deep fore/aft ballast tubs.  Their inner x ends start outside the
    # staggered motor envelopes.  A solid circular lower plate joins them;
    # the plate itself is low structural ballast, while the metal weight goes
    # into the two open-top cavities cut below.
    for xsign in (-1, 1):
        parts.append(box((17.0, 31.0, 16.2), (xsign * 22.5, 0, -63.0 + 16.2 / 2.0)))
    parts.append(
        cq.Workplane("XY")
        .cylinder(4.8, 34.5)
        .translate((0, 0, -63.0 + 4.8 / 2.0))
    )

    # Integrated open-top motor cradles.  The cylindrical rear section keeps
    # its 12.2 mm vertical envelope.  Floor clearance is 0.3 mm and remaining
    # wall clearance is 1.0 mm; validation checks the motor envelopes directly.
    for side in (-1, 1):
        center = p.wheel_center(side)
        face_y, rear_y = p.motor_body_span_y(side)
        wheel_end_y = face_y + side * 0.8
        rear_floor_end_y = rear_y - side * (p.motor_rear_stop_gap + p.motor_rear_stop_thickness + 0.2)
        y_min = min(wheel_end_y, rear_floor_end_y)
        y_max = max(wheel_end_y, rear_floor_end_y)
        y_len = y_max - y_min
        y_mid = (y_min + y_max) / 2.0
        x_center = side * p.wheel_x_offset
        body_bottom = center[2] - p.motor_cross_z / 2.0
        floor_top = body_bottom - 0.3
        floor = box((17.0, y_len, 2.0), (x_center, y_mid, floor_top - 1.0))
        parts.append(floor)

        wall_inner = p.motor_cross_x / 2.0 + 1.0
        wall_thick = 2.0
        wall_height = 8.8
        wall_center_z = floor_top + wall_height / 2.0
        # Keep only the x-outer wall.  The two centre-side walls would
        # collide with the opposite staggered motor; the open centre side is
        # closed by the retention strap after the battery is removed.
        for xsign in (side,):
            x = x_center + xsign * (wall_inner + wall_thick / 2.0)
            parts.append(box((wall_thick, y_len, wall_height), (x, y_mid, wall_center_z)))

        # Low rear stop catches over-insertion but leaves the encoder cable exit open.
        # Keep 0.5 mm nominal clearance at the maximum-tolerance 32 mm motor so
        # ordinary FDM dimensional error cannot make the stop overlap the motor.
        rear_h = 5.0
        rear_y_center = rear_y - side * (p.motor_rear_stop_gap + p.motor_rear_stop_thickness / 2.0)
        parts.append(
            box(
                (8.0, p.motor_rear_stop_thickness, rear_h),
                (x_center, rear_y_center, floor_top + rear_h / 2.0),
            )
        )

        # Side ears tie the cradle into the deep ballast tub/lower slab.
        for xsign in (side,):
            parts.append(box((5.0, 10.0, 3.0), (x_center + xsign * 9.5, y_mid, floor_top - 1.0)))

    chassis = union_all(parts)

    # Open-top fore/aft ballast cavities.  They are loaded before the battery
    # box; the battery then closes the top, matching the PR #27 assembly
    # sequence.  The cuts extend slightly above the tub top so the openings
    # are real rather than sealed by a thin skin.
    for xsign in (-1, 1):
        chassis = chassis.cut(box((13.0, 27.0, 15.0), (xsign * 22.5, 0, -54.0)))

    # Wheel arches in both carrier side plates.  They are cylindrical because
    # the tire envelope is cylindrical; the 1.5 mm radial allowance covers
    # print tolerance and tire-runout without weakening the whole side plate.
    # Their axial length also covers the extra rearward travel of a minimum-
    # length 30 mm motor before that motor reaches its rear stop.
    for side in (-1, 1):
        center = p.wheel_center(side)
        chassis = chassis.cut(cyl_y(p.wheel_radius + 1.5, p.wheel_arch_length, tuple(center)))

    # ESP32 carrier bosses keep the rectangular PR #24 pattern.  Power
    # carrier bosses use lattice-aligned holes chosen around the populated
    # modules; see power_carrier_mounting_checks for the assembly constraints.
    boss_r = p.electronics_boss_diameter / 2.0
    boss_h = p.electronics_boss_height
    esp32_holes = [
        (x_pos, p.esp32_carrier_center_z + z_sign * p.esp32_carrier_hole_z)
        for x_pos in (-p.esp32_carrier_hole_x, p.esp32_carrier_hole_x)
        for z_sign in (-1.0, 1.0)
    ]
    power_holes = power_carrier_hole_rows(p)
    carrier_specs = [(1.0, [(None, hole) for hole in esp32_holes]), (-1.0, power_holes)]
    boss_parts = []
    for side, hole_rows in carrier_specs:
        side_boss_h = p.power_carrier_boss_height if side < 0 else boss_h
        # The boss is anchored 0.5 mm into the wall, so its printed length
        # is longer than the exposed standoff height used by the layout model.
        side_boss_total_h = side_boss_h + 0.5
        side_boss_center_y = 24.5 + side_boss_total_h / 2.0
        for label, (x_pos, z_pos) in hole_rows:
            radius = power_carrier_boss_radius(p, label) if label is not None else boss_r
            boss_parts.append(cyl_y(radius, side_boss_total_h, (x_pos, side * side_boss_center_y, z_pos)))
    chassis = union_all([chassis] + boss_parts)

    # M2 pilots in the carrier bosses.
    for side, hole_rows in carrier_specs:
        for _, (x_pos, z_pos) in hole_rows:
            chassis = chassis.cut(cyl_y(p.electronics_screw_pilot / 2.0, 10.0, (x_pos, side * 27.0, z_pos)))

    # Flange M3 clearance holes matching the upper frame hub.  Countersink
    # them from the battery side so low-profile screw heads do not enter the
    # raised battery envelope.
    fastener = frame_fastener_dimensions(p)
    countersink_depth = fastener["countersink_depth"]
    countersink_r = fastener["countersink_r"]
    hole_r = fastener["hole_r"]
    for x in (-p.frame_fastener_hole_x, p.frame_fastener_hole_x):
        for y in (-p.frame_fastener_hole_y, p.frame_fastener_hole_y):
            chassis = chassis.cut(cyl_z(hole_r, 5.0, (x, y, frame_top - 1.5)))
            cone = cq.Workplane(obj=cq.Solid.makeCone(countersink_r, hole_r, countersink_depth)).translate((x, y, flange_bottom))
            chassis = chassis.cut(cone)

    # Battery strap slots in both side plates.
    for x in (-24.0, 24.0):
        for y in (-23.5, 23.5):
            chassis = chassis.cut(box((5.0, 5.0, 4.0), (x, y, -39.5)))
    return chassis


def make_rotating_mast_cap(p: DiffDriveParams, magnet_diameter: float = 15.0, magnet_thickness: float = 3.0):
    """Removable upper mast cap with the two-magnet head interface.

    The cap is separate so the slender servo-shaft part can be inserted upward
    through the two 6800ZZ bearings.  It slides over the protruding shaft and
    is locked by one M3 cross-pin at z=47.5.
    """
    d = mast_dimensions(p, magnet_diameter, magnet_thickness)
    interface_z = p.mast_cap_interface_bottom_z
    collar_top = 48.0

    collar_height = collar_top - interface_z
    collar = cyl_z(7.0, collar_height, (0.0, 0.0, interface_z + collar_height / 2.0))

    taper_height = d["cap_bottom"] - collar_top
    taper_solid = cq.Solid.makeCone(7.0, 6.5, taper_height)
    taper = cq.Workplane(obj=taper_solid).translate((0.0, 0.0, collar_top))

    cap = cq.Workplane("XY").slot2D(d["cap_length"], d["cap_width"], 0).extrude(d["cap_height"])
    cap = cap.translate((0.0, 0.0, d["cap_bottom"]))
    mast = union_all([collar, taper, cap])

    # 10.2 mm socket for the 9.9 mm shaft, plus the M3 cross-pin.
    socket_depth = p.mast_shaft_top_z - interface_z + 0.5
    mast = mast.cut(cyl_z(5.1, socket_depth, (0.0, 0.0, interface_z + socket_depth / 2.0 - 0.05)))
    mast = mast.cut(cyl_x(1.7, 16.0, (0.0, 0.0, p.mast_crosspin_z)))

    pocket_r = (magnet_diameter + 0.4) / 2.0
    for x in (-d["spacing"] / 2.0, d["spacing"] / 2.0):
        cutter_height = d["pocket_depth"] + 0.6
        cutter_z = d["cap_top"] - d["pocket_depth"] / 2.0 + 0.3
        mast = mast.cut(cyl_z(pocket_r, cutter_height, (x, 0.0, cutter_z)))
    return mast, d


def make_mast_servo_coupler(p: DiffDriveParams):
    """Detachable servo-horn coupler installed in the open workspace.

    The coupler is separate from the slim bearing shaft so neither part has
    to pass through the servo mounting plate or a bearing during assembly.
    Opposite flats reduce the insertion width enough to pass between the
    tower posts; the unflattened circular envelope still clears those posts
    when the mast rotates.
    """
    coupler_height = p.mast_coupler_top_z - p.mast_coupler_bottom_z
    boss = cyl_z(
        p.mast_coupler_radius,
        coupler_height,
        (0.0, 0.0, p.mast_coupler_bottom_z + coupler_height / 2.0),
    )

    shaft_r = p.mast_shaft_diameter / 2.0
    transition_height = p.mast_coupler_transition_top_z - p.mast_coupler_top_z
    transition_solid = cq.Solid.makeCone(p.mast_coupler_radius, shaft_r, transition_height)
    transition = cq.Workplane(obj=transition_solid).translate((0.0, 0.0, p.mast_coupler_top_z))
    coupler = union_all([boss, transition])

    # Opposite flats leave at least 1.5 mm of resin around the horn pocket
    # while reducing the insertion width across Y to 21.6 mm.
    flat_half_width = p.mast_coupler_flat_half_width
    flat_cut_width = p.mast_coupler_radius - flat_half_width + 0.2
    for ysign in (-1, 1):
        coupler = coupler.cut(
            box(
                (
                    p.mast_coupler_radius * 2.0 + 2.0,
                    flat_cut_width,
                    p.mast_coupler_transition_top_z - p.mast_coupler_bottom_z + 1.0,
                ),
                (
                    0.0,
                    ysign * (flat_half_width + flat_cut_width / 2.0),
                    (p.mast_coupler_bottom_z + p.mast_coupler_transition_top_z) / 2.0,
                ),
            )
        )

    # Blind socket for the separate 9.9 mm shaft.  Its floor is the nominal
    # shaft bottom so bottoming out also aligns the transverse pin holes.
    socket_bottom = p.mast_shaft_bottom_z
    socket_top = p.mast_coupler_transition_top_z + 0.1
    coupler = coupler.cut(
        cyl_z(
            (p.mast_shaft_diameter + 0.2) / 2.0,
            socket_top - socket_bottom,
            (0.0, 0.0, (socket_bottom + socket_top) / 2.0),
        )
    )

    # Horn pocket and central epoxy vent / alignment witness.
    coupler = coupler.cut(
        cyl_z(
            p.mast_coupler_horn_pocket_radius,
            p.mast_coupler_horn_pocket_depth,
            (
                0.0,
                0.0,
                p.mast_coupler_bottom_z + p.mast_coupler_horn_pocket_depth / 2.0 - 0.05,
            ),
        )
    )
    coupler = coupler.cut(cyl_z(1.0, 6.0, (0.0, 0.0, p.mast_coupler_bottom_z + 3.0)))

    # M3 cross-pin joining the separate shaft inside the tapered root.
    coupler = coupler.cut(cyl_x(1.6, p.mast_coupler_radius * 2.0 + 2.0, (0.0, 0.0, p.mast_coupler_pin_z)))
    return coupler


def make_mast_shaft(p: DiffDriveParams):
    """Plain bearing-supported mast shaft, inserted downward from the top."""
    shaft_r = p.mast_shaft_diameter / 2.0
    shaft_bottom = p.mast_shaft_bottom_z
    shaft_height = p.mast_shaft_top_z - shaft_bottom
    shaft = cyl_z(shaft_r, shaft_height, (0.0, 0.0, shaft_bottom + shaft_height / 2.0))
    shaft = shaft.cut(cyl_x(1.6, 16.0, (0.0, 0.0, p.mast_coupler_pin_z)))
    shaft = shaft.cut(cyl_x(1.7, 16.0, (0.0, 0.0, p.mast_crosspin_z)))
    return shaft


def make_diff_reference_meshes(p: DiffDriveParams):
    meshes = []
    for side, label in ((-1, "left"), (1, "right")):
        center = p.wheel_center(side)

        wheel = trimesh.creation.cylinder(radius=p.wheel_radius, height=p.wheel_width, sections=64)
        wheel.apply_transform(z_to_vec_transform([0, 1, 0]))
        wheel.apply_translation(center)
        meshes.append((f"reference_wheel_{label}", wheel))

        face_y, rear_y = p.motor_body_span_y(side)
        body_center_y = (face_y + rear_y) / 2.0
        body = trimesh.creation.box((p.motor_cross_x, p.motor_body_length, p.motor_cross_z))
        body.apply_translation((center[0], body_center_y, center[2]))

        shaft = trimesh.creation.cylinder(
            radius=p.motor_shaft_diameter / 2.0,
            height=p.motor_shaft_length,
            sections=24,
        )
        shaft.apply_transform(z_to_vec_transform([0, 1, 0]))
        shaft_center_y = face_y + side * p.motor_shaft_length / 2.0
        shaft.apply_translation((center[0], shaft_center_y, center[2]))
        motor = trimesh.util.concatenate([body, shaft])
        meshes.append((f"reference_motor_{label}", motor))

    bat_z = p.battery_bottom_z + p.battery_box_height / 2.0
    battery = trimesh.creation.box((p.battery_box_length, p.battery_box_width, p.battery_box_height))
    battery.apply_translation((0, 0, bat_z))
    meshes.append(("reference_battery_box", battery))

    # HS-5065MG conservative envelope split at the mounting-ear plane.  The
    # body box uses Hitec's 23.6 x 11.6 mm plan size and the 17.0 mm
    # bottom-to-ear dimension.  The round horn is the maximum swept cylinder;
    # the printed coupler pocket keeps nominal clearance around this envelope.
    body_x0, body_x1 = servo_body_span_x(p)
    body_center_x = (body_x0 + body_x1) / 2.0
    vertical = servo_vertical_dimensions(p)
    body_height = vertical["ear_under"] - p.servo_body_bottom_z
    servo_body = trimesh.creation.box((p.servo_body_length, p.servo_body_width, body_height))
    servo_body.apply_translation((body_center_x, 0.0, p.servo_body_bottom_z + body_height / 2.0))
    meshes.append(("reference_yaw_servo_body", servo_body))

    output_height = vertical["output_top"] - vertical["ear_under"]
    output_boss = trimesh.creation.cylinder(radius=4.6, height=output_height, sections=48)
    output_boss.apply_translation((0.0, 0.0, vertical["ear_under"] + output_height / 2.0))
    meshes.append(("reference_yaw_servo_output", output_boss))

    horn_height = vertical["horn_top"] - vertical["horn_bottom"]
    horn = trimesh.creation.cylinder(radius=9.0, height=horn_height, sections=64)
    horn.apply_translation((0.0, 0.0, vertical["horn_bottom"] + horn_height / 2.0))
    meshes.append(("reference_yaw_servo_horn", horn))

    for label, bottom_z in (
        ("lower", p.mast_lower_bearing_bottom_z),
        ("upper", p.mast_upper_bearing_bottom_z),
    ):
        bearing = trimesh.creation.annulus(
            r_min=5.0,
            r_max=p.mast_bearing_outer_diameter / 2.0,
            height=p.mast_bearing_width,
            sections=64,
        )
        bearing.apply_translation((0.0, 0.0, bottom_z + p.mast_bearing_width / 2.0))
        meshes.append((f"reference_mast_bearing_{label}", bearing))

    speaker = trimesh.creation.box(p.speaker_size_xyz)
    speaker.apply_translation(p.speaker_center)
    meshes.append(("reference_body_speaker_lf_k2828b112a", speaker))

    audio_amp = trimesh.creation.box(p.audio_amp_size_xyz)
    audio_amp.apply_translation(p.audio_amp_center)
    meshes.append(("reference_audio_amp_dev14809", audio_amp))

    electronics_entries = diff_electronics_layout(p)
    for entry in electronics_entries:
        meshes.append((f"reference_{entry['name']}", layout_box_mesh(entry)))

    # The carrier-only power mounting screw heads sit on the outer face of
    # the 1.2 mm carrier.  Model the heads so shell/module/wheel interference
    # validation covers the hardware rather than only the drilled positions.
    power_carrier_entry = next(entry for entry in electronics_entries if entry["name"] == "power_carrier")
    carrier_outer_y = power_carrier_entry["center"][1] - power_carrier_entry["size"][1] / 2.0
    head_center_y = carrier_outer_y - p.power_carrier_screw_head_height / 2.0
    for label, (x, z) in power_carrier_hole_rows(p):
        head = trimesh.creation.cylinder(
            radius=p.power_carrier_screw_head_diameter / 2.0,
            height=p.power_carrier_screw_head_height,
            sections=32,
        )
        head.apply_transform(z_to_vec_transform([0, 1, 0]))
        head.apply_translation((x, head_center_y, z))
        meshes.append((f"reference_power_carrier_m2x8_head_{label}", head))

    for allowance in power_wire_allowances(p):
        if p.power_carrier_layout == POWER_CARRIER_LAYOUT_DUAL_D30 and allowance["name"] == "d30v30f5_servo_posx_wire_10mm":
            continue
        wire = trimesh.creation.box(allowance["size"])
        wire.apply_translation(allowance["center"])
        meshes.append((f"reference_{allowance['name']}", wire))
    meshes.extend(make_power_wire_harness_meshes(p))

    # Model the four production frame fasteners as purchased hardware.  The
    # flat-head screw uses the ISO-ish 90 degree head cone and the nut is a
    # hexagonal prism with a clearance bore, so validation catches collisions
    # that a clearance-hole-only check cannot see.
    flange_bottom = p.frame_bottom_z - 3.0
    nut_bottom_z = -16.75
    for x in (-p.frame_fastener_hole_x, p.frame_fastener_hole_x):
        for y in (-p.frame_fastener_hole_y, p.frame_fastener_hole_y):
            fastener = frame_fastener_dimensions(p)
            # Same-angle cones do not wedge when the printed countersink has
            # radial clearance.  Validate the furthest-tightened position so
            # the screw tip reaches as far upward as it can after assembly.
            screw_base_z = flange_bottom + fastener["seating_offset"]
            screw_head = cq.Workplane(
                obj=cq.Solid.makeCone(fastener["screw_head_r"], fastener["screw_shaft_r"], fastener["screw_head_h"])
            ).translate((x, y, screw_base_z))
            screw_shaft = cyl_z(
                fastener["screw_shaft_r"],
                fastener["screw_shaft_h"],
                (x, y, screw_base_z + fastener["screw_head_h"] + fastener["screw_shaft_h"] / 2.0),
            )
            screw = screw_head.union(screw_shaft).val()
            screw_mesh = cq_to_trimesh(screw)
            screw_mesh.process()
            meshes.append((f"reference_frame_m3x10_screw_{x:+.0f}_{y:+.0f}", screw_mesh))

            nut = (
                cq.Workplane("XY")
                .polygon(6, 6.35)
                .extrude(1.8)
                .rotate((0, 0, 0), (0, 0, 1), 30.0)
                .translate((x, y, nut_bottom_z))
            )
            nut = nut.cut(cyl_z(1.55, 2.2, (x, y, nut_bottom_z + 0.9)))
            nut_mesh = cq_to_trimesh(nut.val())
            nut_mesh.process()
            meshes.append((f"reference_frame_m3_nut_{x:+.0f}_{y:+.0f}", nut_mesh))

    sphere = trimesh.creation.icosphere(subdivisions=3, radius=p.sphere_outer_diameter / 2.0)
    meshes.append(("reference_shell_outer", sphere))
    return meshes


def validate_reference_interferences(reference):
    purchased = [(name, mesh) for name, mesh in reference if name != "reference_shell_outer"]
    checks = []
    for index, (name_a, mesh_a) in enumerate(purchased):
        mesh_a = mesh_a.copy()
        mesh_a.process()
        for name_b, mesh_b in purchased[index + 1 :]:
            type_a = name_a.replace("reference_", "").rsplit("_", 1)[0]
            type_b = name_b.replace("reference_", "").rsplit("_", 1)[0]
            side_a = name_a.rsplit("_", 1)[-1]
            side_b = name_b.rsplit("_", 1)[-1]
            if {type_a, type_b} == {"wheel", "motor"} and side_a == side_b:
                continue
            try:
                intersection = mesh_a.intersection(mesh_b, engine="manifold")
                volume = 0.0 if intersection is None or intersection.bounds is None else max(0.0, float(intersection.volume))
            except Exception:
                volume = None
            row = {
                "reference_a": name_a,
                "reference_b": name_b,
                "intersection_volume_mm3": None if volume is None else round(volume, 3),
                "pass": None if volume is None else volume < 0.5,
            }
            intentional = power_wire_harness_intentional_contact(name_a, name_b)
            if intentional is not None:
                row["intentional"] = intentional
                row["pass"] = volume is not None
            checks.append(row)
    return checks


def validate_printed_interferences(mesh_items):
    checks = []
    for index, (name_a, mesh_a) in enumerate(mesh_items):
        mesh_a = mesh_a.copy()
        mesh_a.merge_vertices()
        for name_b, mesh_b in mesh_items[index + 1 :]:
            mesh_b = mesh_b.copy()
            mesh_b.merge_vertices()
            try:
                intersection = mesh_a.intersection(mesh_b, engine="manifold")
                volume = 0.0 if intersection is None or intersection.bounds is None else max(0.0, float(intersection.volume))
            except Exception:
                volume = None
            checks.append(
                {
                    "printed_a": name_a,
                    "printed_b": name_b,
                    "intersection_volume_mm3": None if volume is None else round(volume, 3),
                    "pass": None if volume is None else volume < 0.5,
                }
            )
    return checks


def shell_sound_vent_pattern(p: DiffDriveParams):
    """Optional distributed shell vent pattern for the body speaker.

    The shell holes are vents for the whole internal acoustic cavity, not a
    tracking aperture for the forward-facing speaker.  Three seven-hole
    clusters are referenced from the hemisphere seam and drill normal to the
    outer acrylic surface.
    """
    radius = p.sphere_outer_diameter / 2.0
    hole_diameter = 2.0
    cluster_specs = [
        (0.0, 10.0),
        (120.0, -10.0),
        (240.0, 10.0),
    ]
    holes = []
    for cluster_index, (azimuth_deg, z) in enumerate(cluster_specs, start=1):
        az = math.radians(azimuth_deg)
        xy = math.sqrt(max(0.0, radius * radius - z * z))
        center = np.array([xy * math.cos(az), xy * math.sin(az), z])
        normal = center / np.linalg.norm(center)
        tangent_a = np.array([-math.sin(az), math.cos(az), 0.0])
        tangent_b = np.cross(normal, tangent_a)
        tangent_b = tangent_b / np.linalg.norm(tangent_b)
        offsets = [(0.0, 0.0)]
        offsets.extend((6.0 * math.cos(math.radians(a)), 6.0 * math.sin(math.radians(a))) for a in range(0, 360, 60))
        for hole_index, (ua, ub) in enumerate(offsets, start=1):
            point = center + ua * tangent_a + ub * tangent_b
            point = point / np.linalg.norm(point) * radius
            holes.append(
                {
                    "cluster": cluster_index,
                    "hole": hole_index,
                    "diameter_mm": hole_diameter,
                    "center_xyz_mm": [round(float(v), 3) for v in point],
                    "surface_normal_xyz": [round(float(v), 5) for v in point / radius],
                    "drill_direction": "normal_to_outer_shell_surface",
                }
            )
    pair_distances = []
    for i, a in enumerate(holes):
        pa = np.array(a["center_xyz_mm"])
        for b in holes[i + 1 :]:
            if a["cluster"] != b["cluster"]:
                continue
            pb = np.array(b["center_xyz_mm"])
            pair_distances.append(float(np.linalg.norm(pa - pb)))
    return {
        "status": "optional_after_undrilled_shell_acoustic_test",
        "hole_count": len(holes),
        "hole_diameter_mm": hole_diameter,
        "cluster_count": len(cluster_specs),
        "total_open_area_mm2": round(len(holes) * math.pi * (hole_diameter / 2.0) ** 2, 2),
        "min_same_cluster_center_distance_mm": round(min(pair_distances), 2),
        "min_same_cluster_ligament_mm": round(min(pair_distances) - hole_diameter, 2),
        "holes": holes,
    }


def motor_tolerance_clearances(p: DiffDriveParams):
    rows = []
    for side in (-1, 1):
        face_y, rear_y = p.motor_body_span_y(side)
        wheel_inner_face_y = side * (p.contact_half_track - p.wheel_width / 2.0)
        stop_center_y = rear_y - side * (p.motor_rear_stop_gap + p.motor_rear_stop_thickness / 2.0)
        stop_face_y = stop_center_y + side * p.motor_rear_stop_thickness / 2.0
        shortest_motor_travel = p.motor_rear_stop_gap + 2.0 * p.motor_length_tolerance
        arch_end_clearance = (p.wheel_arch_length - p.wheel_width) / 2.0
        rows.append(
            {
                "side": side,
                "wheel_axial_gap_mm": round(side * (wheel_inner_face_y - face_y), 3),
                "rear_stop_gap_mm": round(side * (rear_y - stop_face_y), 3),
                "shortest_motor_travel_mm": round(shortest_motor_travel, 3),
                "wheel_arch_end_clearance_mm": round(arch_end_clearance, 3),
                "wheel_arch_overinsertion_margin_mm": round(arch_end_clearance - shortest_motor_travel, 3),
                "motor_face_y": round(face_y, 3),
                "motor_rear_y": round(rear_y, 3),
                "rear_stop_face_y": round(stop_face_y, 3),
            }
        )
    return rows


def motor_overinsertion_checks(p: DiffDriveParams, lower_chassis_mesh):
    rows = []
    travel = p.motor_rear_stop_gap + 2.0 * p.motor_length_tolerance
    chassis = lower_chassis_mesh.copy()
    chassis.process()
    for side, label in ((-1, "left"), (1, "right")):
        for fraction in (0.5, 0.8, 1.0):
            shift = travel * fraction
            wheel = trimesh.creation.cylinder(radius=p.wheel_radius, height=p.wheel_width, sections=64)
            wheel.apply_transform(z_to_vec_transform([0, 1, 0]))
            wheel.apply_translation(p.wheel_center(side) + np.array([0.0, -side * shift, 0.0]))
            volume = intersection_volume_mm3(chassis, wheel)
            rows.append(
                {
                    "side": label,
                    "shift_mm": round(shift, 3),
                    "intersection_volume_mm3": None if volume is None else round(volume, 3),
                    "pass": None if volume is None else volume < 0.5,
                }
            )
    return rows


def mast_assembly_clearances(p: DiffDriveParams):
    tower_post_inner_x = 7.0 - 4.5 / 2.0
    tower_post_inner_y = 13.5 - 4.5 / 2.0
    service_gap = 2.0 * tower_post_inner_y
    insertion_width = 2.0 * p.mast_coupler_flat_half_width
    rotation_clearance = math.hypot(tower_post_inner_x, tower_post_inner_y) - p.mast_coupler_radius
    nut_edge_y = p.servo_hole_half_width + 2.3
    cage_post_inner_y = 7.1 - 2.2 / 2.0
    return {
        "coupler_service_gap_mm": round(service_gap, 2),
        "coupler_flat_insertion_width_mm": round(insertion_width, 2),
        "coupler_insertion_clearance_mm": round(service_gap - insertion_width, 2),
        "coupler_rotation_post_clearance_mm": round(rotation_clearance, 2),
        "servo_m2_nut_access_clearance_mm": round(cage_post_inner_y - nut_edge_y, 2),
    }


def validate_diff_printed_reference_interferences(mesh_items, reference):
    checks = validate_interferences(mesh_items, reference)
    for row in checks:
        if row["printed_part"] == "frame" and row["reference_part"].startswith("reference_mast_bearing"):
            row["intentional"] = "6800ZZ outer-race press fit, 0.05 mm radial interference"
            volume = row["intersection_volume_mm3"]
            row["pass"] = volume is not None and 5.0 < volume < 25.0
    return checks


def render_audio_bracket_detail(frame_mesh, speaker_mesh, amp_mesh):
    fig = plt.figure(figsize=(8, 7), dpi=160)
    ax = fig.add_subplot(111, projection="3d")
    ax.set_proj_type("ortho")
    ax.set_xlim(-16, 34)
    ax.set_ylim(-28, 20)
    ax.set_zlim(-20, 15)
    ax.set_box_aspect((1, 1, 1))
    ax.set_axis_off()
    ax.set_title("本体音声ブラケット詳細", fontsize=13, pad=8)
    plot_mesh(ax, frame_mesh, "#f2a93b", alpha=0.38)
    plot_mesh(ax, speaker_mesh, "#e45756", alpha=0.90)
    plot_mesh(ax, amp_mesh, "#9c6ade", alpha=0.90)
    ax.view_init(elev=24, azim=-58)
    path = RENDERS / "aida_diff_audio_bracket_detail.png"
    fig.savefig(path, bbox_inches="tight", pad_inches=0.05, transparent=False)
    plt.close(fig)
    return path


def write_diff_notes(p: DiffDriveParams, validation, mast15):
    shell_clearance = {row["name"]: row["shell_clearance_mm"] for row in validation["printed_part_max_radius"]}
    reference_shell_clearance = {row["name"]: row["shell_clearance_mm"] for row in validation["reference_part_max_radius"]}
    interference = validation["printed_reference_interference"]
    printed_interference = validation.get("printed_printed_interference", [])
    reference_interference = validation.get("reference_reference_interference", [])
    interference_failures = sum(1 for row in interference if row["pass"] is not True)
    intentional_interferences = sum(1 for row in interference if row.get("intentional"))
    volumes = {stem: row["volume_mm3"] / 1000.0 for stem, row in validation["printed_stl"].items()}
    printed_interference_failures = sum(1 for row in printed_interference if row["pass"] is not True)
    reference_interference_failures = sum(1 for row in reference_interference if row["pass"] is not True)
    right = p.wheel_center(1)
    vertical = servo_vertical_dimensions(p)
    assembly_clearances = mast_assembly_clearances(p)
    motor_clearances = motor_tolerance_clearances(p)
    servo_x0, servo_x1 = servo_body_span_x(p)
    power_mounting = validation["power_carrier_mounting"]
    power_position_labels = {"left_lower": "左下", "left_upper": "左上", "right_upper": "右上", "right_lower": "右下"}
    power_mounting_rows = "\n".join(
        f"| {power_position_labels[row['position']]} | {row['carrier_relative_xz_mm'][0]:+.2f} | {row['carrier_relative_xz_mm'][1]:+.2f} |"
        for row in power_mounting["rows"]
    )
    power_unverified = "\n".join(f"- {item}" for item in power_mounting["unverified_physical_conditions"])
    power_pass_text = "合格" if all(power_mounting["pass"].values()) else "不合格"
    content = f"""# AIDA 2輪差速ドライブユニット機構設計図メモ（2026-12-20改訂）

コード: `cad/generate_diff_drive_unit.py`（CadQuery）。単位はmm。座標は球心原点、+X前、+Z上。本番構成はSphero型2輪差速台車、マスト首振りサーボ、2列6800ZZ軸受、φ15×3磁石2個の頭部インターフェース。12/14用の購入済み4輪クロスオムニCAD `generate_drive_unit.py` は別物として残す。

## 基準購入部品と検証モデル

| 部品 | 設計に使う寸法 |
|---|---|
| 球殻 | アクリ屋 外径150・厚さ2.5、内径145、内半径72.5 |
| 駆動輪 | Pololu Wheel 32×7mm pair、シリコンタイヤ、3mm D軸プレスフィット |
| モーター | 秋月 MG12A06E-060310-50、ギアボックス9+モーター/エンコーダ22±1（公差上限32.0）、後部は円筒Ø12.2、D軸φ3×10 |
| 首振りサーボ | Hitec HS-5065MG。公式図の23.6×11.6mm本体、取付穴は出力軸から19.2/7.8mm、幅方向穴距離6.0mm、底面〜耳下面17.0mm、耳厚2.0mm、底面〜出力上面26.0mm、ホーン高さ4.3mm |
| マスト軸受 | 6800ZZ、外径19・内径10・幅5、2個 |
| 磁気結合 | φ15×3磁石2個、中心間隔16.5、追加沈み代12.0（PR #27の値） |
| 電源レギュレータ | Pololu D30V30F5（5V）とD24V22F6（6V）。PR #45の58×24mm電源キャリア上、2.54mmヘッダ実装包絡で検証 |
| 本体スピーカー | LF-K2828B112A、28×28×11.2、8Ω2W。中心({p.speaker_center[0]:.0f},0,{p.speaker_center[2]:.2f})、+X前方の垂直y/z面。フレームM3ナットとの実体干渉を避けるため+x側へ2mm移動した電装統合位置 |
| 音声アンプ | SparkFun DEV-14809 MAX98357A。配線直はんだ包絡20.4×4×21、中心(0,-20,-6.25)、垂直x/z面 |

サーボとタイヤは購入品の細部までは公開CADがないため、検証形状は外形を覆う保守的な箱/円筒である。サーボの取付穴・高さだけはHitec 1:1図の数値を使う。実物到着後にホーン外形とケーブル出位置だけ実測確認する。

## 2輪差速の主要寸法

| 項目 | 値 |
|---|---:|
| 球内半径 | {p.inner_radius:.2f} |
| 接触トレッド幅 | {2.0 * p.contact_half_track:.2f} |
| ホイール中心（右） | x={right[0]:.2f}、y={right[1]:.2f}、z={right[2]:.2f} |
| モーター本体長 / ホイール径×幅 | {p.motor_body_length:.1f} / {p.wheel_diameter:.1f}×{p.wheel_width:.1f} |
| MG12公差上限時の軸方向隙間 | 車輪内側〜モーター前端{motor_clearances[0]['wheel_axial_gap_mm']:.2f}、モーター後端〜リアストップ{motor_clearances[0]['rear_stop_gap_mm']:.2f}（左右とも） |
| 最短モーター押込み時の車輪逃げ | ストップまで{motor_clearances[0]['shortest_motor_travel_mm']:.2f}、アーチ端クリアランス{motor_clearances[0]['wheel_arch_end_clearance_mm']:.2f}、余裕{motor_clearances[0]['wheel_arch_overinsertion_margin_mm']:.2f} |
| モーター stagger | x=±{p.wheel_x_offset:.1f}（後端同士の重なり回避） |
| 電池ボックス底面 | z={p.battery_bottom_z:.1f} |
| キャリアボス高さ | ESP32側{p.electronics_boss_height:.1f}、電源側{p.power_carrier_boss_height:.1f} |
| 上/下フレームM3穴 | x=±13、y=±12（サーボ耳プレートと中央タワー柱の両方を避ける） |

差速化で中央へ入るモーター後端を避けるため左右輪をx方向へ±{p.wheel_x_offset:.1f}mmずらす。剛体円筒モデルのタイヤ端は球面へ僅かに入るが、シリコンタイヤの変形で吸収する前提。実機で接触痕と転がり抵抗を測り、`contact_half_track`・`wheel_width`・タイヤ硬度を見直す。

## 首振りサーボとマスト軸受

| 項目 | 値 |
|---|---:|
| サーボ本体x範囲 | {servo_x0:.2f}〜{servo_x1:.2f}（出力軸はx=y=0） |
| サーボ本体底面 | z={p.servo_body_bottom_z:.2f}（デッキ上面との隙間約{p.servo_body_bottom_z - (-16.75):.2f}） |
| 取付耳下面 / 上面 | z={vertical['ear_under']:.2f} / {vertical['ear_top']:.2f} |
| 出力上面 / ホーン上面 | z={vertical['output_top']:.2f} / {vertical['horn_top']:.2f} |
| サーボ開口 | 本体+0.2mm/辺。耳だけを印刷プレート端部へ載せる |
| サーボ固定 | M2×10機械ねじ+M2ナット4組。薄い印刷端部へタップはしない |
| ケーブル出口 | +X側。4柱支持の開いた中央帯から出す |
| 軸受タワー | z={p.mast_tower_bottom_z:.1f}〜{p.mast_tower_top_z:.1f}、外半径13 |
| 下軸受 / 上軸受 | z={p.mast_lower_bearing_bottom_z:.1f}〜{p.mast_lower_bearing_bottom_z + p.mast_bearing_width:.1f} / z={p.mast_upper_bearing_bottom_z:.1f}〜{p.mast_upper_bearing_bottom_z + p.mast_bearing_width:.1f} |
| 軸受ポケット | Ø{p.mast_bearing_outer_diameter - 0.1:.1f}（半径0.05mmの圧入しろ）。下軸受は下から、上軸受は上から外輪だけを均等に圧入 |
| 回転軸 | 単独印刷のPETG Ø{p.mast_shaft_diameter:.1f}シャフト。内径10mm軸受へ上から滑り込ませ、実測で0.05〜0.15mm半径隙間になるよう軽く研ぐ |
| 回転/固定隙間 | カップル遷移部上面z={p.mast_coupler_transition_top_z:.1f}とタワー下面z={p.mast_tower_bottom_z:.1f}で約{p.mast_tower_bottom_z - p.mast_coupler_transition_top_z:.1f}。キャップ下面z=45.0とタワー上面z={p.mast_tower_top_z:.1f}で約{45.0 - p.mast_tower_top_z:.1f} |
| キャップ固定 | 出力シャフト上端z={p.mast_shaft_top_z:.1f}へØ10.2ソケットで挿し、z={p.mast_crosspin_z:.1f}へM3横ピン |
| φ15磁石マスト | 間隔{mast15['spacing']:.1f}、キャップ{mast15['cap_length']:.1f}×{mast15['cap_width']:.1f}、磁石位置での総隙間{mast15['magnet_total_magnetic_gap']:.2f} |

固定マストを回転マストへ変える核心は、一体マストをやめて **単独シャフト**、**ホーンカップラー**、**磁石キャップ** の3部品に分けたこと。細いシャフトは上から2個の軸受へ通し、カップラーはサーボ開口を通さずタワー下の開放部へ横から入れる。カップラー両側のフラットで挿入幅を21.6mmへ落とし、タワー柱間の22.5mm通路（片側約0.45mm）を通す。装着後の最大半径11.5mmは柱内角までの約12.2mmより小さく、回転中も当たらない。一体型だと太いカップラーが軸受・サーボプレートを通れず組立不可能である。

## 本体音声ブラケットと音抜き構造

| 項目 | 値 |
|---|---:|
| スピーカー中心 | x={p.speaker_center[0]:.2f}、y={p.speaker_center[1]:.2f}、z={p.speaker_center[2]:.2f} |
| スピーカー包絡 | x深さ{p.speaker_size_xyz[0]:.1f}、y幅{p.speaker_size_xyz[1]:.1f}、z高さ{p.speaker_size_xyz[2]:.1f} |
| スピーカー底面 / デッキ上面 | z=-16.75 / z=-16.75 |
| スピーカー側面隙間 | 0.30 |
| MAX98357A中心 | x=0.00、y=-20.00、z=-6.25 |
| MAX98357A包絡 | x幅20.4、y厚さ4.0、z高さ21.0 |
| MAX98357A側面隙間 | 0.35 |

`aida_diff_upper_frame` には2つの一体保持構造を追加した。スピーカー用は前方へ6.6mm出るデッキ延長、リアフレーム、左右サイドチークからなる開放フレームで、中央窓がスピーカー背面ベントと端子配線を塞がない。チークの横スロットへ2本の結束バンドを通し、薄いfoam tapeと併用して振動を押さえる。スピーカー正面の28×28mm放射面はブラケットで覆わない。

MAX98357A用は左右タワーと前後の低いタイレールからなる直はんだ基板ホルダーで、基板側面0.35mmを空ける。タワーの横スロットへ結束バンドを通し、基板はfoam tapeで振動固定する。ピンヘッダは使わず、はんだ面と配線へ触れないよう中央を開放した。

音抜きは機構ブラケット側では完全開放とした。球殻用には、実機で無孔球殻の音量不足が確認された場合に開ける分散ベントパターンを `diff_drive_layout.json` へ図面化した。Ø2.0mm穴を7穴1クラスタ（中央1+半径6mm周囲6）×3クラスタ、半球シーム基準の方位0°/120°/240°、z=+10/-10/+10へ配置し、各穴は外面法線方向へ開ける。合計開口面積は約66mm²で、同一クラスタ内の最小リガメントは約4mmである。

内部フレームは重力で姿勢を保ち、球殻は転がるため、固定穴がスピーカー正面へ追従することはない。ただし音声の低中域は球内キャビティ全体を経由するため、正面へ一直線に合わせなくても分散ベントから漏れさせられる可能性がある。高域の直接音と実際の音量は幾何検証では保証できない。したがって初版は無孔アクリル球殻で音量と音質を実測し、不足ならこのパターンを开孔して比較する。开孔はアクリル割れを避けるため未硬化の新品球へドリルプレス/低回転で行い、内側へ薄い防塵メッシュを貼る。

## 電源キャリアの製作図と組立

`cad/output/power_carrier_mounting_drawing.svg` を切断・开孔用の製作図とする。PCB32-73を58×24mmへ切り出す。幅方向は原板中央、長手方向は原板中心から1.27mmずらして図の格子位相を作り、次の4点だけを既存φ1格子穴に同心でφ{power_mounting['mounting_hole_diameter_mm']:.1f}mm +0.10/-0へ広げる。φ2.2mmはM2最大径2.0mmに対し半径隙間0.1mmしかなく採用しない。モジュールは共締めせず、空キャリアだけを既存のSUNCO極薄低頭M2×8で固定する。

| 穴 | x | z |
|---|---:|---:|
{power_mounting_rows}

機械検証値は、タイヤ実包絡との最小隙間{power_mounting['min_tire_surface_clearance_mm']:.2f}mm、1.5mm拡張アーチ外のボス根元余裕{power_mounting['min_expanded_arch_root_margin_mm']:.2f}mm、ピンヘッダ樹脂との最小水平隙間{power_mounting['min_header_plastic_clearance_mm']:.2f}mm、端子中心までの最小距離{power_mounting['min_terminal_center_distance_mm']:.2f}mm、板端中心距離{power_mounting['min_carrier_center_to_edge_mm']:.2f}mm、穴端リガメント{power_mounting['min_carrier_edge_ligament_mm']:.2f}mmである。切断誤差+0.5mm側でも最小リガメントは約1.36mm残る。モジュール板端公差±0.3mmを入れても、公称2.54mmの隣接モジュール隙間は約1.94mm残る。キャリア切断は中心±0.3mmを目標、最大±0.5mmとする。M2穴は手持ちではなくドリルプレスまたは簡易治具で開け、印刷ボスのφ1.6mmパイロットは必要時だけリーマで整える。φ2.5mmの半径隙間0.25mmは位置ずれ吸収代でもあるため、ボス位置が図面から0.1mmを超えてずれる場合は無理にねじ込まず印刷条件を修正する。

下側ねじをz=-6.35mmへ下げたのは、z=-3.81mmではD30V30F5裏面の部品三角形面とねじ頭外縁の公称水平隙間が0.427mmしかなかったためである。z=-6.35mmでは同隙間が0.697mmへ増える。さらにタイヤ側の下側2ボスだけをφ5mmからφ4mmへ細径化し、タイヤ実包絡との公称最小隙間を{power_mounting['min_tire_surface_clearance_mm']:.2f}mmへ確保した。φ1.6mmパイロット周りのボス半径肉厚は{power_mounting['lower_boss_pilot_wall_mm']:.1f}mmである。裏面判定は頂点距離ではなく、メーカーSTEPのz<0三角形面投影と半径2.0mmねじ頭の水平距離で行い、0.5mm以上の外縁隙間を合格条件にした。F6側の最小外縁隙間は3.474mmである。

タイヤ隙間1.5mmに対する製作誤差・車輪振れの合計許容量は{power_mounting['tire_tolerance']['available_error_budget_mm']:.2f}mmである。例として、ボス中心のタイヤ方向位置ずれ0.15mm、ボス半径の印刷誤差0.10mm、車輪半径振れ0.25mmなら合計0.50mmで0.12mm残る。ただし寸法分担は目安であり、保証は組立後に車輪を1回転させた実測最小隙間が1.5mm以上であることで行う。不足する場合は無理に組まず、ボス位置・径・車輪振れを実測して再印刷または修正する。

強度の購入前計算は `cad/check_power_carrier_strength.py`、結果は `cad/output/power_carrier_strength_check.json` とする。キャリア・3モジュール・ヘッダ・配線の質量を上限15gとし、50gの衝撃スクリーニング荷重7.36Nを2本分担すると、下側φ4mmボスの曲げ容量はPETG印刷の保守許容応力10MPaでも9.42N、余裕2.56倍である。1本が全荷重を受ける感度計算でも1.28倍である。M2ねじ山の保守引抜容量は5MPa仮定で143N、摩擦保持に必要な軸力12.3Nに対し十分大きい。これらは密に印刷され、ねじ山が正しく切られた条件の計算値であり、落下強度を実測保証するものではない。

ねじ込み強度は計算だけでは閉じない。M2×8低頭ねじはプラスチック用セルフタップではなくメートル並目の全ねじ機械ねじなので、φ1.6mmパイロットをM2×0.4の標準タップ下穴として使い、最終組立前にPETGへM2ハンドタップでねじ山を切る。タップが無い場合の直接ねじ込みは未検証の初号機実験であり、採用手順にはしない。樹脂ボスの標準外径はM2の2.5倍=5mmだが、下側ボスはタイヤ回避のため4mmである。したがって下側2個は印刷クーポンまたは初号機で、割れ・白化・層間剥離・ねじ山崩壊がないことを確認する。締結トルクはCovestro/Toray系の樹脂ねじ設計どおり挿入トルクMEとストリップトルクMUを実測し、MA>=1.2MEかつMA<=0.5MUの範囲へ置く。電動ドライバは使わない。PETG60%以上に加え、少なくとも3層の壁を指定し、スライスプレビューでφ4mmボスの約1.2mm環状壁が疎インフィルではなく密に充填されることを確認する。

D30V30F5裏面の絶縁は、水平隙間だけでは合格にしない。公差を直線加算した水平外縁余裕は0.137mmで0.5mmを下回る。公式STEPでは最寄り裏面三角形は基板下面から0.55mm突出するため、ねじ頭–導電部の公称上下成分は1.44-0.55=0.89mm、水平誤差込みの公称3D距離は約0.90mmとなる。ただしピンヘッダ樹脂厚・ねじ頭高さ・半田/実装個体差の公差が未確定なので、購入前の絶縁判定は未確定とする。実測する境界は、ねじ頭上端からモジュール下面までの実測スタンドオフGと最寄り導電部の突出高さPとして、水平位置へ依存せず `G-P>=0.500mm` とする。水平余裕0.137mmはM2ねじ外径が2.0mmにある場合のスクリーニング値であり、ねじ径が細いほど遊びが増えるので合格根拠にはしない。公称1.44mmのスタンドオフから0.390mmまでの寸法低下なら、この垂直条件だけで0.5mmの3D距離を満たす。

絶縁確認円は各ねじ中心から半径{power_mounting['insulation_radius_mm']:.1f}mmである。ねじ頭半径2.0mmへ0.5mmの絶縁余裕を足した円であり、この円内へ通電する銅箔・はんだ・部品端子を入れない。最寄りの**実装端子**中心距離は{power_mounting['min_terminal_center_distance_mm']:.2f}mmなので、パッドとはんだを含む導電部半径が{power_mounting['max_conductive_radius_for_0p5mm_gap_mm']:.2f}mm以下なら幾何上0.5mmを確保できる。φ1.02mm穴周辺の導電部を半径{power_mounting['assumed_terminal_copper_pad_radius_mm']:.1f}mmと見積もると、ねじ頭外縁からの最小水平隙間は{power_mounting['min_terminal_pad_edge_clearance_mm']:.2f}mmである。孤立した未使用銅箔がねじへ触れても電気ノードを作らないよう、その周辺格子穴は配線・ジャンパ・半田へ使わない。絶縁ワッシャや追加スペーサは使わない。

D24V22F6の第2GNDは**ピン挿入・はんだ付け禁止、空きのまま**とする。公式STEPではこの穴中心が基板ローカル(x,y)=(1.27,11.938)mmで、キャリア相対では(x,z)=(+10.16,+4.318)mmとなる。これは最寄り格子行z=+3.81mmから0.508mmずれるため、PCB32-73格子へピン実装できない。第2GNDを除く実装端子の最小中心距離は5.08mmである。空きランドと右内ねじ頭の水平中心距離は4.572mm、公称上下隙間は1.44mmだが、ランド外径は公式寸法図に無く公式STEPでも銅箔外縁を分離できないため、厳密な外縁間3D距離は組立前実測とする。ランド外半径rなら距離は `sqrt(max(0,4.572-2.0-r)^2+1.44^2)` mmで見積もり、r<2.572mmなら水平投影でも重ならない。

組立順は次の通り。

1. PCB32-73を規定の格子位相で切断し、4個のM2穴を先に加工する。切断面をやすり、穴全周の銅箔残渣とバリを除去し、中心線を残して格子位相を確認する。
2. ピンヘッダとD30V30F5/DRV8833/D24V22F6を位置合わせ治具として仮差しし、**キャリア裏面だけ**を半田付けする。D24V22F6の第2GND位置は連続ヘッダならピンを事前に抜き、ピン・はんだ・ジャンパ・キャリア追加穴を作らない。ピン先はキャリア裏面から2mm以内へ切り詰める。
3. 印刷ボスのφ1.6mmパイロットへM2ハンドタップでねじ山を切り、切りくずを完全に除去する。その後、裸の下部シャーシへモーターを入れて両車輪を軸へ圧入する。キャリア固定後に車輪を外側から圧入すると挿入経路がキャリアへ重なるため、この順序を変えない。
4. モジュールを外し、空キャリアを車輪の外側へ通して4本のM2×8低頭ねじで固定する。六角穴対辺1.3mmなので1.3mm六角レンチを使い、電動ドライバは使わない。この時点ではねじ頭と工具へ完全にアクセスできる。ねじ込み代は約{power_mounting['screw_engagement_mm']:.1f}mm、ねじ先余裕は約{power_mounting['screw_end_clearance_mm']:.1f}mmで底付きしない。車輪外面とキャリア内面の公称隙間は{power_mounting['wheel_installation_order']['wheel_to_carrier_inner_gap_mm']:.1f}mm、モーター軸端とキャリア内面の公称隙間は{power_mounting['wheel_installation_order']['shaft_to_carrier_inner_gap_mm']:.1f}mmである。
5. モジュールを固定済みピンへ差し戻し、外向きに露出したモジュール外面のパッドを半田付けする。最終締付・半田後、初回通電前に各ねじと5V/6V/GND/信号の非導通、5V-GNDと6V-GNDの非短絡を測る。キャリア固定後にキャリア裏面へアクセスする必要はない。車輪・モーターは外向きコテ先円筒より内側へ{power_mounting['wheel_installation_order']['soldering_plane_separation_mm']:.2f}mm以上離れるため装着済みでよいが、少なくとも作業側半球は外す。上部フレームと電池はまだ載せない。閉殻後の再半田は工具アクセス条件に含めない。

固定前にモジュールを完全実装するとねじ頭と六角ドライバの両方がヘッダ/基板で遮られるため採用しない。逆に先に空キャリアだけを固定すると裏面半田はできないが、上記の分割半田順では不要である。固定後はねじ頭がモジュールで遮られるため、キャリア取り外しにはモジュールの半田除去が必要な永久実装条件とする。高さ方向はヘッダ樹脂{power_mounting['pin_header_standoff_mm']:.2f}mmの中にねじ頭{power_mounting['screw_head_height_mm']:.2f}mmが入り、モジュール下面まで公称{power_mounting['screw_head_to_module_bottom_gap_mm']:.2f}mmの空気隙間が残る。

半田工具は直径3mm・長さ15mmの円筒コテ先を想定する。公式STEPの三角形面投影で、モジュール外面の全27パッドについて、パッドを覆う範囲でコテ先中心を0.5mm以内へずらした垂直円筒を置けることを確認した。部品三角形面と円筒半径の最小径方向余裕はD30V30F5で0.74mm、DRV8833で0.58mm、D24V22F6で0.48mmである。これは対象ピン・半田接触部を除く簡略検証である。中心ずれ0.5mmでも、0.64mm角ピンの外接半径0.46mmを使うと2.54mmピッチの隣接ピンへ0.087mmの隙間が残る。コテを握る手元は15mmの円筒後端より外の開放空間へ置く。再現スクリプトは `cad/check_power_carrier_assembly.py`、結果は `cad/output/power_carrier_assembly_check.json` とする。

半田範囲は固定前後で分ける。固定前に完了するのはキャリア裏面のピンヘッダ半田、裏面へ回る電源/ジャンパ配線、ピン切り詰めである。固定後に残るのはモジュール外面の27パッドだけで、キャリア裏面の半田・配線・切り詰めは残らない。

D30V30F5の端子出口は+z、D24V22F6は-zである。D30V30F5の5端子列はキャリア相対x=-25.40,-22.86,-20.32,-17.78,-15.24mm、z=+8.89mm、D24V22F6の5端子列はx=+10.16,+12.70,+15.24,+17.78,+20.32mm、z=-6.35mmへ固定し、両方とも左右反転を禁止する。D30の+z側10mm全幅曲げ余裕は球殻クリアランス{reference_shell_clearance['reference_d30v30f5_posz_wire_10mm']:.2f}mmである。F6の-z側10mmは全幅の丸束ではなく、使用端子幅+半田余裕のx=9.5〜21mmへ限定し、はんだ面から外側2mm以内またはキャリア側隙間へ寄せた扁平束とする。この拘束箱の球殻クリアランスは{reference_shell_clearance['reference_d24v22f6_negz_wire_10mm']:.2f}mmである。これらの配線形状とピン切り詰め寸法は購入判断の条件である。

現物で未確認の条件は次の通り。

{power_unverified}

## 3Dプリント部品

| 部品 | 数量 | 推奨印刷条件 |
|---|---:|---|
| `aida_diff_upper_frame` | 1 | PETG、40%以上、組立向き（デッキを下、タワーを上）で印刷。6800ZZポケット肩は周囲支持の短いブリッジだが、必要なら内部だけ細いサポートを入れる |
| `aida_diff_lower_chassis` | 1 | PETG、60%以上、3層以上の壁。電源ボス環状部が疎インフィルにならないことをスライスプレビューで確認。ホイールアーチ下面とバラストポケット上部に細めサポート |
| `aida_diff_mast_servo_shaft` | 1 | PETG、60%以上。Ø9.9軸を立て、太いブリム付きで印刷。真円度は全周実測する |
| `aida_diff_mast_horn_coupler` | 1 | PETG、60%以上。ホーンポケットを上にするため組立向きから180°反転し、太いブリム付きで立てる。フラット面とφ3横穴をリーマで整える |
| `aida_diff_mast_cap_m15x3` | 1 | PETG、40%以上。磁石ポケットを上、キャップソケット側を下にして印刷。ソケット橋渡しが悪ければ内部だけサポート |

推定樹脂量は `diff_drive_validation.json` の体積から、上部フレーム約{volumes['aida_diff_upper_frame']:.1f}cm³、下部シャーシ約{volumes['aida_diff_lower_chassis']:.1f}cm³、シャフト約{volumes['aida_diff_mast_servo_shaft']:.1f}cm³、カップラー約{volumes['aida_diff_mast_horn_coupler']:.1f}cm³、キャップ約{volumes['aida_diff_mast_cap_m15x3']:.1f}cm³。材料1kgで十分足りる。

## 組立手順（機構）

1. 6800ZZをタワーへ入れる。下軸受は下からz=28〜33、上軸受は上からz=38〜43まで、外輪だけを均等に押す。緩ければポケット寸法を実測して再印刷する。
2. HS-5065MG付属ホーンをサーボスプラインへ付け、ホーンねじを先に本締めする。カップラーを接着した後ではねじへ届かない。
3. サーボ本体を上部フレームの開口へ落とし、耳下面をプレートへ当てる。+X側へケーブルを出し、M2×10ねじとM2ナット4組で固定する。ナットはプレート下面の開いた中央帯から入れる。
4. `aida_diff_mast_servo_shaft` をタワー上から2個の軸受へ通し、下端がz≈25へ来る位置で保持する。
5. ホーンポケットへエポキシを薄く塗る。`aida_diff_mast_horn_coupler` のフラットをY側へ向け、タワー柱間のX方向通路から横入れし、ホーン上方で正立させて中心へ合わせる。
6. カップラーをホーンへ被せ、シャフトを下ろしてカップラーソケット底まで入れる。z=18.5のφ3横穴を合わせ、エポキシを付けたφ3×18mmダウェルピンを両端が面一になるまで挿す。遷移部上面z=20.0とタワー下面z=26.0の隙間が約6mmあることを確認して硬化させる。
7. `aida_diff_mast_cap_m15x3` を上からシャフトへ挿し、横穴を合わせてM3×16ねじ+M3ナットで締結する。手でキャップを回し、全周で固定部へ接触音がないことを確認する。
8. φ15×3磁石2個を同じ磁化方向でキャップポケットへエポキシ固定する。頭部コア側磁石と向きを間違えない。
9. 上部フレームを載せる前の裸の下部シャーシへモーターを入れ、両車輪を圧入する。次に前節の分割半田順により電源キャリア固定とD30V30F5/DRV8833/D24V22F6の外面半田まで完了する。その後に上部フレームと下部シャーシをM3×10皿ねじ4本+M3ナットで締結する。皿頭は下部フランジ下面へ沈め、電池側へ張り出さない。最後に電池、ESP32キャリア、IMUを載せる。
10. LF-K2828B112Aを+X正面を開放した保持枠へ入れ、端子配線をリアフレームの開口から逃がす。foam tapeと2本の結束バンドで振動しないよう固定する。MAX98357Aは配線直はんだ後、左右タワー間へ入れてfoam tapeと結束バンドで固定する。I2S線とスピーカー線はモーター配線から離す。
11. サーボを無通電で左右へ軽く振り、マストが滑らかに追従すること、その後サーボ出力±60°でホーン・カップラー・ケーブルが固定部へ当たらないことを確認する。

## 検証結果

| 検証 | 結果 |
|---|---|
| 印刷STL watertight | 5/5合格 |
| 印刷部品solid数 | 上部1、下部1、シャフト1、カップラー1、キャップ1 |
| 印刷部品同士の交差 | {len(printed_interference)}項目中{printed_interference_failures}件が閾値超過 |
| 印刷部品と購入部品の交差 | {len(interference)}項目中{interference_failures}件が閾値超過 |
| 購入部品同士の交差 | {len(reference_interference)}項目中{reference_interference_failures}件が閾値超過 |
| 印刷部品の球内クリアランス | フレーム{shell_clearance['frame']:.2f}、下部シャーシ{shell_clearance['lower_chassis']:.2f}、マスト{shell_clearance['mast_cap']:.2f} |
| 電源キャリア4点固定 | タイヤ隙間{power_mounting['min_tire_surface_clearance_mm']:.2f}、端子中心距離{power_mounting['min_terminal_center_distance_mm']:.2f}、ヘッダ樹脂隙間{power_mounting['min_header_plastic_clearance_mm']:.2f}、全項目{power_pass_text} |
| 組立クリアランス | カップラー挿入{assembly_clearances['coupler_insertion_clearance_mm']:.2f}、回転/柱{assembly_clearances['coupler_rotation_post_clearance_mm']:.2f}、M2ナット{assembly_clearances['servo_m2_nut_access_clearance_mm']:.2f} |

`cad/output/diff_drive_validation.json` に全ペアの交差体積を出力する。交差体積0.5mm³未満を合格とするが、6800ZZ外輪の圧入しろだけは意図した干渉として `intentional` 付きで別扱いにする（{intentional_interferences}件）。参照形状は保守的な箱/円筒に加え、M3皿ねじの円錐頭と六角ナット実体を含む。Hitecホーンの十字アーム詳細、D軸ハブ詳細、配線の反り、印刷収縮は含まない。実物ではホーン外形、6800ZZ圧入寸法、Ø9.9印刷軸の真円度、カップラー通路0.9mmを最初の1個で実測する。
"""
    (ROOT / "diff_drive_unit_notes.md").write_text(content, encoding="utf-8")

def main(p: DiffDriveParams = P, output_dir: Path = OUT, write_notes: bool = True, render_prefix: str = "aida_diff_drive_unit"):
    output_dir.mkdir(parents=True, exist_ok=True)
    frame = make_diff_upper_frame(p)
    lower = make_diff_lower_chassis(p)
    mast15, mast15d = make_rotating_mast_cap(p, 15.0, 3.0)
    coupler = make_mast_servo_coupler(p)
    shaft = make_mast_shaft(p)

    shapes = {
        "aida_diff_upper_frame": export_shape(frame, "aida_diff_upper_frame", output_dir),
        "aida_diff_lower_chassis": export_shape(lower, "aida_diff_lower_chassis", output_dir),
        "aida_diff_mast_cap_m15x3": export_shape(mast15, "aida_diff_mast_cap_m15x3", output_dir),
        "aida_diff_mast_servo_shaft": export_shape(shaft, "aida_diff_mast_servo_shaft", output_dir),
        "aida_diff_mast_horn_coupler": export_shape(coupler, "aida_diff_mast_horn_coupler", output_dir),
    }

    assembly = cq.Assembly(name="aida_two_wheel_differential_drive_unit")
    assembly.add(frame.val(), name="upper_frame_servo_mount_bearing_tower")
    assembly.add(lower.val(), name="lower_chassis_battery_ballast_motor_cradles")
    assembly.add(mast15.val(), name="rotating_mast_two_magnet_m15x3")
    assembly.add(coupler.val(), name="mast_hs5065mg_horn_coupler")
    assembly.add(shaft.val(), name="mast_bearing_supported_shaft")
    assembly.save(str(output_dir / "aida_diff_drive_unit_assembly.step"), "STEP")

    mesh_items = [
        ("frame", cq_to_trimesh(frame.val())),
        ("lower_chassis", cq_to_trimesh(lower.val())),
        ("mast_cap", cq_to_trimesh(mast15.val())),
        ("mast_servo_shaft", cq_to_trimesh(shaft.val())),
        ("mast_horn_coupler", cq_to_trimesh(coupler.val())),
    ]
    write_3dm(mesh_items, output_dir / "aida_diff_drive_unit_assembly.3dm")

    stl_validation = {}
    for stem in shapes:
        mesh = trimesh.load_mesh(output_dir / f"{stem}.stl", process=True)
        stl_validation[stem] = {
            "watertight": bool(mesh.is_watertight),
            "solid_count": len(shapes[stem].Solids()),
            "volume_mm3": round(float(mesh.volume), 1) if mesh.is_watertight else None,
            "bounds_mm": {
                "x": [round(float(mesh.bounds[0, 0]), 2), round(float(mesh.bounds[1, 0]), 2)],
                "y": [round(float(mesh.bounds[0, 1]), 2), round(float(mesh.bounds[1, 1]), 2)],
                "z": [round(float(mesh.bounds[0, 2]), 2), round(float(mesh.bounds[1, 2]), 2)],
            },
        }

    reference = make_diff_reference_meshes(p)
    reference_validation = validate_meshes(reference, p)
    printed_validation = validate_meshes(mesh_items, p)
    interference_validation = validate_diff_printed_reference_interferences(mesh_items, reference)
    reference_interference_validation = validate_reference_interferences(reference)
    printed_interference_validation = validate_printed_interferences(mesh_items)
    overinsertion_validation = motor_overinsertion_checks(p, dict(mesh_items)["lower_chassis"])
    power_boss_validation = power_boss_mesh_checks(dict(mesh_items)["lower_chassis"], p)

    validation = {
        "params": asdict(p),
        "derived": {
            "inner_radius": p.inner_radius,
            "contact_tread_width": 2.0 * p.contact_half_track,
            "wheel_center_left": [float(x) for x in p.wheel_center(-1)],
            "wheel_center_right": [float(x) for x in p.wheel_center(1)],
            "battery_bottom_z": p.battery_bottom_z,
            "frame_bottom_z": p.frame_bottom_z,
            "mast_assembly_clearances": mast_assembly_clearances(p),
            "shell_sound_vent_pattern": shell_sound_vent_pattern(p),
            "motor_tolerance_clearances": motor_tolerance_clearances(p),
        },
        "mast_m15x3": mast15d,
        "interface_preserved": {
            "pr24_esp32_components_and_xz_hole_positions": True,
            "power_carrier_mounting_replaces_pr24_rectangular_pattern": True,
            "pr24_carrier_boss_height_delta_mm": p.electronics_boss_height - 3.0,
            "pr25_head_a": True,
            "pr27_magnet_mast_and_low_ballast": True,
            "drv8833_second_position": "reserved_unpopulated",
        },
        "printed_stl": stl_validation,
        "printed_part_max_radius": printed_validation,
        "reference_part_max_radius": reference_validation,
        "printed_printed_interference": printed_interference_validation,
        "motor_overinsertion_interference": overinsertion_validation,
        "printed_reference_interference": interference_validation,
        "reference_reference_interference": reference_interference_validation,
        "power_carrier_mounting": power_carrier_mounting_checks(p),
        "power_carrier_boss_mesh": power_boss_validation,
    }
    (output_dir / "diff_drive_validation.json").write_text(json.dumps(validation, indent=2, ensure_ascii=False), encoding="utf-8")

    layout = {
        "units": "mm",
        "coordinate_system": "cad_z_up_x_forward",
        "drive_architecture": "sphero_two_wheel_differential",
        "wheel_centers": [
            {"side": "left", "point": [float(x) for x in p.wheel_center(-1)]},
            {"side": "right", "point": [float(x) for x in p.wheel_center(1)]},
        ],
        "electronics": diff_electronics_layout(p),
        "power_carrier_mounting": {
            "drawing": "power_carrier_mounting_drawing.svg",
            "holes_carrier_relative_xz_mm": [list(row) for row in p.power_carrier_mounting_holes],
            "terminal_holes_carrier_relative": [
                {"name": name, "xz_mm": [x, z]} for name, x, z in power_carrier_terminal_holes(p)
            ],
            "wire_allowances": power_wire_allowances(p),
            "wire_harness_plan": power_wire_harness_plan(p),
            "checks": power_carrier_mounting_checks(p),
            "generated_boss_mesh": power_boss_validation,
        },
        "audio": {
            "speaker_lf_k2828b112a": {
                "size_xyz": list(p.speaker_size_xyz),
                "center": list(p.speaker_center),
                "orientation": "vertical_yz_panel_front_plus_x",
                "bracket": "integrated_into_aida_diff_upper_frame",
            },
            "amplifier_dev14809_max98357a": {
                "size_xyz": list(p.audio_amp_size_xyz),
                "center": list(p.audio_amp_center),
                "orientation": "vertical_xz_panel_direct_solder",
                "bracket": "integrated_into_aida_diff_upper_frame",
            },
            "shell_sound_holes": shell_sound_vent_pattern(p),
        },
    }
    (output_dir / "diff_drive_layout.json").write_text(json.dumps(layout, indent=2, ensure_ascii=False), encoding="utf-8")

    render_items = []
    for name, mesh in mesh_items:
        render_items.append((name if name != "lower_chassis" else "keel", mesh))
    for name, mesh in reference:
        if name == "reference_shell_outer":
            render_items.append(("shell", mesh))
        elif name == "reference_battery_box":
            render_items.append(("battery", mesh))
        elif name.startswith("reference_motor"):
            render_items.append(("motor", mesh))
        elif name.startswith("reference_wheel"):
            render_items.append(("wheel", mesh))
        elif "carrier" in name:
            render_items.append(("carrier", mesh))
        elif any(key in name for key in ("vl53l4cd", "icm42688")):
            render_items.append(("sensor", mesh))
        elif name == "reference_body_speaker_lf_k2828b112a":
            render_items.append(("speaker", mesh))
        elif name == "reference_audio_amp_dev14809":
            render_items.append(("audio_amp", mesh))
        elif "wire_10mm" in name:
            continue
        elif any(key in name for key in ("esp32", "drv8833", "buck_regulator", "d24v22", "d30v30", "power_carrier_m2x8")):
            render_items.append(("electronics", mesh))
    write_power_carrier_mounting_drawing(p, output_dir / "power_carrier_mounting_drawing.svg")
    power_mounting_check = power_carrier_mounting_checks(p)
    assert all(power_mounting_check["pass"].values())
    assert all(row["pass"] for row in power_boss_validation)

    vent_check = shell_sound_vent_pattern(p)
    assert vent_check["hole_count"] == 21
    assert vent_check["total_open_area_mm2"] >= 60.0
    assert vent_check["min_same_cluster_ligament_mm"] >= 3.5

    clearance_check = mast_assembly_clearances(p)
    assert clearance_check["coupler_insertion_clearance_mm"] > 0.0
    assert clearance_check["coupler_rotation_post_clearance_mm"] > 0.0
    assert clearance_check["servo_m2_nut_access_clearance_mm"] > 0.0
    motor_clearance_check = motor_tolerance_clearances(p)
    assert all(row["wheel_axial_gap_mm"] > 0.0 for row in motor_clearance_check)
    assert all(row["rear_stop_gap_mm"] > 0.0 for row in motor_clearance_check)
    assert all(row["wheel_arch_overinsertion_margin_mm"] > 0.0 for row in motor_clearance_check)
    assert all(row["pass"] is True for row in overinsertion_validation)

    render_paths = render_views(render_items, render_prefix)
    frame_mesh = next(mesh for name, mesh in mesh_items if name == "frame")
    speaker_mesh = next(mesh for name, mesh in reference if name == "reference_body_speaker_lf_k2828b112a")
    amp_mesh = next(mesh for name, mesh in reference if name == "reference_audio_amp_dev14809")
    render_paths.append(render_audio_bracket_detail(frame_mesh, speaker_mesh, amp_mesh))

    if write_notes:
        write_diff_notes(p, validation, mast15d)
    print(
        json.dumps(
            {
                "outputs": [
                    "aida_diff_drive_unit_assembly.step",
                    "aida_diff_drive_unit_assembly.3dm",
                    "diff_drive_validation.json",
                    "diff_drive_layout.json",
                ],
                "renders": [str(x) for x in render_paths],
                "watertight": {k: v["watertight"] for k, v in stl_validation.items()},
                "printed_reference_interference_failures": sum(
                    1 for row in interference_validation if row["pass"] is not True
                ),
                "reference_reference_interference_failures": sum(
                    1 for row in reference_interference_validation if row["pass"] is not True
                ),
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
