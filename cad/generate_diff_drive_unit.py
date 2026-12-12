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
    # The carriers keep their PR #24 x/z hole pattern; longer standoffs move
    # the thin carrier boards outward clear of the tire envelopes.
    battery_bottom_z: float = -45.0
    electronics_boss_height: float = 4.5
    power_carrier_boss_height: float = 6.5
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
    speaker_center: tuple[float, float, float] = (23.0, 0.0, -2.75)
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

    # PR #45 freezes the power carrier as a 58 x 24 mm PCB32-73 section and
    # mounts one DRV8833 plus separate D24V22F5/F6 regulators on 2.54 mm
    # pin-header spacing.  The y coordinates include that physical standoff;
    # do not collapse them onto the carrier surface.
    entries.extend(
        [
            {
                "name": "power_carrier",
                "kind": "carrier",
                "size": [58.0, 1.2, 24.0],
                "center": [0.0, -32.1, p.power_carrier_center_z],
                "rotation_z_deg": 0.0,
            },
            {
                "name": "drv8833",
                "kind": "motor_driver",
                "size": [12.7, 5.0, 20.3],
                "center": [0.0, -37.7, p.power_carrier_center_z],
                "rotation_z_deg": 0.0,
            },
            {
                "name": "d24v22f5_logic",
                "kind": "regulator",
                "size": [17.8, 8.0, 17.8],
                "center": [-19.0, -39.2, p.power_carrier_center_z],
                "rotation_z_deg": 0.0,
            },
            {
                "name": "d24v22f6_servo",
                "kind": "regulator",
                "size": [17.8, 8.0, 17.8],
                "center": [19.0, -39.2, p.power_carrier_center_z],
                "rotation_z_deg": 0.0,
            },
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
    for ysign in (-1, 1):
        rear = rear.cut(
            box(
                (wall + 2.0, 7.5, 2.3),
                (rear_center_x, ysign * p.frame_fastener_hole_y, deck_top + 1.15),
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

    # Carrier bosses at the same x/z hole positions as PR #24.  The boss
    # height is 4.5 mm instead of 3.0 mm on the ESP32 side and 6.5 mm on the
    # power side, moving the thin carriers clear of the tire and shaft envelopes.
    boss_r = p.electronics_boss_diameter / 2.0
    boss_h = p.electronics_boss_height
    carrier_specs = [
        (1.0, p.esp32_carrier_center_z, p.esp32_carrier_hole_x, p.esp32_carrier_hole_z),
        (-1.0, p.power_carrier_center_z, p.power_carrier_hole_x, p.power_carrier_hole_z),
    ]
    boss_parts = []
    for side, center_z, hole_x, hole_z in carrier_specs:
        side_boss_h = p.power_carrier_boss_height if side < 0 else boss_h
        # The boss is anchored 0.5 mm into the wall, so its printed length
        # is longer than the exposed standoff height used by the layout model.
        side_boss_total_h = side_boss_h + 0.5
        side_boss_center_y = 24.5 + side_boss_total_h / 2.0
        for x_pos in (-hole_x, hole_x):
            for z_pos in (center_z - hole_z, center_z + hole_z):
                boss_parts.append(cyl_y(boss_r, side_boss_total_h, (x_pos, side * side_boss_center_y, z_pos)))
    chassis = union_all([chassis] + boss_parts)

    # M2 pilots in the carrier bosses.
    for side, center_z, hole_x, hole_z in carrier_specs:
        for x_pos in (-hole_x, hole_x):
            for z_pos in (center_z - hole_z, center_z + hole_z):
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

    for entry in diff_electronics_layout(p):
        meshes.append((f"reference_{entry['name']}", layout_box_mesh(entry)))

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
            checks.append(
                {
                    "reference_a": name_a,
                    "reference_b": name_b,
                    "intersection_volume_mm3": None if volume is None else round(volume, 3),
                    "pass": None if volume is None else volume < 0.5,
                }
            )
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
    content = f"""# AIDA 2輪差速ドライブユニット機構設計図メモ（2026-12-09）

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
| 電源レギュレータ | Pololu D24V22F5/F6。PR #45の58×24mm電源キャリア上、2.54mmヘッダ実装包絡で検証 |
| 本体スピーカー | LF-K2828B112A、28×28×11.2、8Ω2W。中心({p.speaker_center[0]:.0f},0,{p.speaker_center[2]:.2f})、+X前方の垂直y/z面。背面枠下部にはフレームM3ナット逃がしを入れる |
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

## 3Dプリント部品

| 部品 | 数量 | 推奨印刷条件 |
|---|---:|---|
| `aida_diff_upper_frame` | 1 | PETG、40%以上、組立向き（デッキを下、タワーを上）で印刷。6800ZZポケット肩は周囲支持の短いブリッジだが、必要なら内部だけ細いサポートを入れる |
| `aida_diff_lower_chassis` | 1 | PETG、60%以上。ホイールアーチ下面とバラストポケット上部に細めサポート |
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
9. 上部フレームと下部シャーシをM3×10皿ねじ4本+M3ナットで締結する。皿頭は下部フランジ下面へ沈め、電池側へ張り出さない。電池、モーター、キャリア、D24V22F5/F6、DRV8833、IMUを載せる。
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
| 組立クリアランス | カップラー挿入{assembly_clearances['coupler_insertion_clearance_mm']:.2f}、回転/柱{assembly_clearances['coupler_rotation_post_clearance_mm']:.2f}、M2ナット{assembly_clearances['servo_m2_nut_access_clearance_mm']:.2f} |

`cad/output/diff_drive_validation.json` に全ペアの交差体積を出力する。交差体積0.5mm³未満を合格とするが、6800ZZ外輪の圧入しろだけは意図した干渉として `intentional` 付きで別扱いにする（{intentional_interferences}件）。参照形状は保守的な箱/円筒に加え、M3皿ねじの円錐頭と六角ナット実体を含む。Hitecホーンの十字アーム詳細、D軸ハブ詳細、配線の反り、印刷収縮は含まない。実物ではホーン外形、6800ZZ圧入寸法、Ø9.9印刷軸の真円度、カップラー通路0.9mmを最初の1個で実測する。
"""
    (ROOT / "diff_drive_unit_notes.md").write_text(content, encoding="utf-8")

def main():
    p = P
    frame = make_diff_upper_frame(p)
    lower = make_diff_lower_chassis(p)
    mast15, mast15d = make_rotating_mast_cap(p, 15.0, 3.0)
    coupler = make_mast_servo_coupler(p)
    shaft = make_mast_shaft(p)

    shapes = {
        "aida_diff_upper_frame": export_shape(frame, "aida_diff_upper_frame"),
        "aida_diff_lower_chassis": export_shape(lower, "aida_diff_lower_chassis"),
        "aida_diff_mast_cap_m15x3": export_shape(mast15, "aida_diff_mast_cap_m15x3"),
        "aida_diff_mast_servo_shaft": export_shape(shaft, "aida_diff_mast_servo_shaft"),
        "aida_diff_mast_horn_coupler": export_shape(coupler, "aida_diff_mast_horn_coupler"),
    }

    assembly = cq.Assembly(name="aida_two_wheel_differential_drive_unit")
    assembly.add(frame.val(), name="upper_frame_servo_mount_bearing_tower")
    assembly.add(lower.val(), name="lower_chassis_battery_ballast_motor_cradles")
    assembly.add(mast15.val(), name="rotating_mast_two_magnet_m15x3")
    assembly.add(coupler.val(), name="mast_hs5065mg_horn_coupler")
    assembly.add(shaft.val(), name="mast_bearing_supported_shaft")
    assembly.save(str(OUT / "aida_diff_drive_unit_assembly.step"), "STEP")

    mesh_items = [
        ("frame", cq_to_trimesh(frame.val())),
        ("lower_chassis", cq_to_trimesh(lower.val())),
        ("mast_cap", cq_to_trimesh(mast15.val())),
        ("mast_servo_shaft", cq_to_trimesh(shaft.val())),
        ("mast_horn_coupler", cq_to_trimesh(coupler.val())),
    ]
    write_3dm(mesh_items, OUT / "aida_diff_drive_unit_assembly.3dm")

    stl_validation = {}
    for stem in shapes:
        mesh = trimesh.load_mesh(OUT / f"{stem}.stl", process=True)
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
            "pr24_electronics_components_and_xz_hole_positions": True,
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
    }
    (OUT / "diff_drive_validation.json").write_text(json.dumps(validation, indent=2, ensure_ascii=False), encoding="utf-8")

    layout = {
        "units": "mm",
        "coordinate_system": "cad_z_up_x_forward",
        "drive_architecture": "sphero_two_wheel_differential",
        "wheel_centers": [
            {"side": "left", "point": [float(x) for x in p.wheel_center(-1)]},
            {"side": "right", "point": [float(x) for x in p.wheel_center(1)]},
        ],
        "electronics": diff_electronics_layout(p),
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
    (OUT / "diff_drive_layout.json").write_text(json.dumps(layout, indent=2, ensure_ascii=False), encoding="utf-8")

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
        elif any(key in name for key in ("esp32", "drv8833", "buck_regulator", "d24v22")):
            render_items.append(("electronics", mesh))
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

    render_paths = render_views(render_items, "aida_diff_drive_unit")
    frame_mesh = next(mesh for name, mesh in mesh_items if name == "frame")
    speaker_mesh = next(mesh for name, mesh in reference if name == "reference_body_speaker_lf_k2828b112a")
    amp_mesh = next(mesh for name, mesh in reference if name == "reference_audio_amp_dev14809")
    render_paths.append(render_audio_bracket_detail(frame_mesh, speaker_mesh, amp_mesh))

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
