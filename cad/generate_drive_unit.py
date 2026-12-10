#!/usr/bin/env python3
"""Parametric CAD generator for AIDA's legacy four-wheel first-rolling unit.

Units are millimetres.  This is not the production drive unit; production
CAD lives in generate_diff_drive_unit.py.  The generated printed parts use
the acrylic shell (150 mm OD, 2.5 mm wall) as a reference envelope.  Edit
the parameter block or instantiate DriveParams with the measured inner
radius before fitting parts to the NUOLUX test sphere.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

import cadquery as cq
import matplotlib.pyplot as plt
import numpy as np
import rhino3dm
import trimesh
from matplotlib import font_manager
from mpl_toolkits.mplot3d.art3d import Poly3DCollection

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
RENDERS = ROOT / "renders"
OUT.mkdir(exist_ok=True)
RENDERS.mkdir(exist_ok=True)
font_path = ROOT.parent / "fonts" / "NotoSansCJKjp-Regular.otf"
if font_path.exists():
    font_manager.fontManager.addfont(str(font_path))
    plt.rcParams["font.family"] = "Noto Sans CJK JP"


@dataclass(frozen=True)
class DriveParams:
    # Production shell: Acry-ya 150 mm OD dome pair, 2.5 mm wall.
    sphere_outer_diameter: float = 150.0
    shell_thickness: float = 2.5
    shell_edge_clearance: float = 0.8

    # Vstone / Nexus Robot 14184 omni wheel.
    wheel_diameter: float = 38.1
    wheel_width: float = 23.4
    contact_elevation_deg: float = -10.0
    radial_adjustment_mm: float = 2.0

    # Akizuki MG12A06E-060310-50 encoder gearmotor.
    motor_body_length: float = 32.0  # maximum tolerance envelope: 9 mm gearbox + up to 23 mm motor/encoder, excluding shaft
    motor_body_width: float = 10.0
    motor_body_height: float = 12.2
    motor_shaft_length: float = 10.0
    motor_shaft_diameter: float = 3.0

    # Keystone 1047 2x18650 holder, with tolerance/wire allowance as an 86 x 42 x 20.5 mm envelope.
    battery_box_length: float = 86.0
    battery_box_width: float = 42.0
    battery_box_height: float = 20.5
    battery_clearance: float = 0.8

    # Body electronics carriers.  The ESP32 and Pololu modules have no
    # mounting holes, so they are held by pin sockets/foam on drilled
    # perfboard carriers; the printed tray only provides M2 standoff bosses.
    esp32_carrier_center_z: float = -36.5
    esp32_carrier_hole_x: float = 30.0
    esp32_carrier_hole_z: float = 8.0
    power_carrier_center_z: float = -38.5
    power_carrier_hole_x: float = 25.0
    power_carrier_hole_z: float = 8.0
    electronics_boss_diameter: float = 5.0
    electronics_boss_height: float = 3.0
    electronics_screw_pilot: float = 1.6

    # VL53L4CD carriers mounted face-down below the motor frame.  Angles are
    # chosen to keep the boards out of the four wheel envelopes while still
    # covering the forward and lateral table-edge directions as the unit yaws.
    tof_radius: float = 42.0
    tof_angles_deg: tuple[float, ...] = (30.0, 150.0, 300.0)
    tof_screw_pilot: float = 1.6

    # Low ballast carrier underneath the battery tray.  The open-top cavity is
    # covered by the battery box after assembly; fill it with steel/lead slugs
    # to tune the pendulum mass without redesigning the tray.
    keel_ballast_bottom_z: float = -63.0
    keel_ballast_top_z: float = -50.5
    keel_ballast_cavity_length: float = 52.0
    keel_ballast_cavity_width: float = 24.0
    keel_ballast_wall: float = 2.0
    keel_ballast_floor: float = 1.5

    # Mast and two-magnet yaw coupling.  The stock flat magnets are too strong
    # at the original face-to-face gap, so the magnets sit further down in the
    # mast cap.  This lengthens the cap downward without moving its top face.
    magnet_spacing: float | None = None  # default: 1.1 x magnet diameter
    magnet_cap_wall: float = 1.5
    magnet_extra_recess: float = 12.0

    # Printed fastener holes.  Frame holes are M3 clearance; pod holes are
    # pilot holes for thread-forming M3 screws so no nut is needed under the motor.
    screw_clearance: float = 3.4
    screw_pilot: float = 2.5

    @property
    def inner_radius(self) -> float:
        return self.sphere_outer_diameter / 2.0 - self.shell_thickness

    @property
    def wheel_radius(self) -> float:
        return self.wheel_diameter / 2.0

    @property
    def beta(self) -> float:
        return math.radians(self.contact_elevation_deg)

    @property
    def wheel_center_radius(self) -> float:
        # Zero-penetration tangency.  The slotted mount moves the pod outward
        # from this position to create the final preload.
        return self.inner_radius - self.wheel_radius

    @property
    def wheel_horizontal_radius(self) -> float:
        return self.wheel_center_radius * math.cos(self.beta)

    @property
    def wheel_center_z(self) -> float:
        return self.wheel_center_radius * math.sin(self.beta)

    @property
    def frame_bottom_z(self) -> float:
        # Local pod stack: frame plate -12.9..-10.4, pod foot -10.4..-8.4,
        # cradle floor -8.4..-6.4 relative to the wheel centre.
        return self.wheel_center_z - 12.9

    @property
    def frame_thickness(self) -> float:
        return 2.5


P = DriveParams()


def box(size, center=(0, 0, 0)):
    obj = cq.Workplane("XY").box(size[0], size[1], size[2])
    return obj.translate(center)


def cyl_z(radius, height, center=(0, 0, 0)):
    return cq.Workplane("XY").cylinder(height, radius).translate(center)


def cyl_x(radius, height, center=(0, 0, 0)):
    return cq.Workplane("YZ").cylinder(height, radius).translate(center)


def cyl_y(radius, height, center=(0, 0, 0)):
    cyl = cq.Workplane("XY").cylinder(height, radius)
    return cyl.rotate((0, 0, 0), (1, 0, 0), 90).translate(center)


def union_all(parts):
    result = parts[0]
    for part in parts[1:]:
        result = result.union(part)
    return result


def rotz(part, degrees):
    return part.rotate((0, 0, 0), (0, 0, 1), degrees)


def transform_pod(part, angle_deg, p: DriveParams):
    rho = p.wheel_horizontal_radius
    phi = math.radians(angle_deg)
    return rotz(part, angle_deg).translate(
        (rho * math.cos(phi), rho * math.sin(phi), p.wheel_center_z)
    )


def beam_xy(start, end, width, z_center, height):
    x1, y1 = start
    x2, y2 = end
    length = math.hypot(x2 - x1, y2 - y1)
    angle = math.degrees(math.atan2(y2 - y1, x2 - x1))
    beam = box((length, width, height), (0, 0, 0))
    beam = rotz(beam, angle)
    return beam.translate(((x1 + x2) / 2.0, (y1 + y2) / 2.0, z_center))


def capsule_plate_xy(length, width, height, center):
    straight = length - width
    cx, cy, cz = center
    middle = box((straight, width, height), center)
    end1 = cyl_z(width / 2.0, height, (cx - straight / 2.0, cy, cz))
    end2 = cyl_z(width / 2.0, height, (cx + straight / 2.0, cy, cz))
    return union_all([middle, end1, end2])


def make_motor_frame(p: DriveParams):
    z0 = p.frame_bottom_z
    z1 = z0 + p.frame_thickness
    zc = (z0 + z1) / 2.0
    rho = p.wheel_horizontal_radius

    hub_height = -z0
    hub = cyl_z(16.0, hub_height, (0, 0, z0 + hub_height / 2.0))

    # Pinwheel arms.  A straight radial arm would pass through the lower half
    # of the 38 mm wheel; these bent horizontal arms go around the wheel
    # envelope and only enter the motor-side tangential area (local y >= 12).
    arms = []
    for angle in (0, 90, 180, 270):
        # Compact rounded mounting pads avoid the shell-piercing corners of a
        # rectangular plate.  Their tangential inner edge stays at y >= 12,
        # just outside the 11.7 mm half-width of the wheel.
        pad1 = capsule_plate_xy(14.0, 8.0, p.frame_thickness, (rho, 16.5, zc))
        pad2 = capsule_plate_xy(14.0, 8.0, p.frame_thickness, (rho, 29.5, zc))
        bridge = box((8.0, 13.0, p.frame_thickness), (rho, 23.0, zc))
        # The two beam segments overlap around the elbow; end-to-end mitered
        # boxes would only touch along an edge and print as separate pieces.
        seg1 = beam_xy((12.0, 0.0), (31.0, 19.3), 7.0, zc, p.frame_thickness)
        seg2 = beam_xy((27.0, 16.7), (rho - 2.0, 21.0), 7.0, zc, p.frame_thickness)
        arm = union_all([pad1, pad2, bridge, seg1, seg2])
        arms.append(rotz(arm, angle))

    # Three diagonal sensor shelves carry the VL53L4CD boards face-down.
    # Their angles and radius sit in the gaps between the four wheel
    # envelopes and outside the keel flange footprint directly below.
    sensor_mounts = []
    for angle in p.tof_angles_deg:
        beam = box((32.0, 5.5, p.frame_thickness), (25.0, 0.0, zc))
        pad = box((18.0, 14.0, p.frame_thickness), (p.tof_radius, 0.0, zc))
        sensor_mounts.append(rotz(union_all([beam, pad]), angle))
    frame = union_all([hub] + arms + sensor_mounts)

    # M2 pilots for the two mounting holes of each VL53L4CD carrier.  The
    # carrier holes are 12.8 mm apart along its long axis and offset 3.85 mm
    # from the board centreline toward one edge.
    for angle in p.tof_angles_deg:
        for radial in (p.tof_radius - 6.4, p.tof_radius + 6.4):
            hole = cyl_z(p.tof_screw_pilot / 2.0, p.frame_thickness + 1.0, (radial, 3.85, zc))
            frame = frame.cut(rotz(hole, angle))

    # Mast socket: 10.2 mm bore, 18 mm deep, plus a horizontal M3 cross-pin.
    frame = frame.cut(cyl_z(5.1, 18.2, (0, 0, -9.0)))
    frame = frame.cut(cyl_x(1.7, 40.0, (0, 0, -8.0)))

    # Four vertical M3 clearance holes fastening the keel flange.
    for x in (-12.0, 12.0):
        for y in (-8.0, 8.0):
            frame = frame.cut(cyl_z(p.screw_clearance / 2.0, abs(z0) + 8.0, (x, y, z0 / 2.0)))

    # Two radial slots per arm.  They give roughly +/-2 mm of tangency/preload
    # adjustment and the paired slots prevent pod rotation.
    for angle in (0, 90, 180, 270):
        for y in (16.5, 29.5):
            slot_len = 2.0 * (p.radial_adjustment_mm + p.screw_clearance / 2.0)
            slot = box((slot_len, p.screw_clearance, p.frame_thickness + 2.0), (rho, y, zc))
            frame = frame.cut(rotz(slot, angle))
    return frame


def make_motor_pod(p: DriveParams):
    # Local coordinates: origin at wheel centre, +x outward in plan, +y along
    # the motor axle towards the motor body, +z upward.
    # The foot and both bolts stay on the motor side of the wheel
    # (local y >= 12), outside the 23.4 mm wheel width.  It stops at y=32;
    # the narrower rear cradle floor carries the motor end.
    foot_main = box((16.0, 16.0, 2.0), (0, 20.0, -9.4))
    foot_rear = box((12.0, 4.0, 2.0), (0, 30.0, -9.4))
    foot = foot_main.union(foot_rear)

    motor_face_y = p.wheel_width / 2.0 + 1.0
    cradle_start = motor_face_y - 0.5
    cradle_end = motor_face_y + p.motor_body_length + 2.3

    # Open-top U cradle.  The cavity is 10.6 mm wide for the 10 mm gearbox.
    # The rear floor/stop are narrower than the side walls: the outside rear
    # corners are the closest printed points to the curved shell.
    main_floor_len = 30.0 - cradle_start
    main_floor_center_y = (cradle_start + 30.0) / 2.0
    floor_main = box((15.4, main_floor_len, 2.0), (0, main_floor_center_y, -7.4))
    floor_rear = box((10.0, 4.0, 2.0), (0, 32.0, -7.4))
    floor_end = box((6.0, cradle_end - 34.0, 2.0), (0, (34.0 + cradle_end) / 2.0, -7.4))
    floor = union_all([floor_main, floor_rear, floor_end])

    wall_z0 = -6.4
    wall_z1 = 5.5
    wall_h = wall_z1 - wall_z0
    side_x = 10.6 / 2.0 + 1.1
    side_end = 32.0
    side_len = side_end - cradle_start
    side_center_y = (cradle_start + side_end) / 2.0
    left = box((2.2, side_len, wall_h), (-side_x, side_center_y, wall_z0 + wall_h / 2.0))
    right = box((2.2, side_len, wall_h), (side_x, side_center_y, wall_z0 + wall_h / 2.0))

    # Low narrow rear stop locates the motor while leaving the encoder
    # connector and cable exit open above it.
    rear_h = 5.4
    rear = box((6.0, 2.0, rear_h), (0, cradle_end - 1.0, wall_z0 + rear_h / 2.0))

    pod = union_all([foot, floor, left, right, rear])

    # Pilot holes for thread-forming M3 screws.  They stop below the cradle
    # floor surface: the motor well has no space for through-bolts or nuts.
    # The matching frame holes are elongated radially, so these round holes
    # do not need to be slots.
    for y in (16.5, 29.5):
        pod = pod.cut(cyl_z(p.screw_pilot / 2.0, 3.6, (0, y, -8.7)))

    # Zip-tie/velcro slots in both cradle walls.  The open-top cradle alone
    # cannot resist the upward reaction transmitted through the wheel and
    # shaft; a strap through each pair clamps the gearbox down to the floor.
    for y in (19.0, 28.0):
        for x in (-side_x, side_x):
            pod = pod.cut(box((2.8, 5.0, 2.5), (x, y, -1.0)))

    # Relieved vertical tie channels in the inner wall faces.  The cavity has
    # only 0.3 mm side clearance around the nominal 10 mm gearbox, so a plain
    # side slot would not let even a thin zip tie pass beside the motor.
    groove_bottom = -2.25
    groove_top = wall_z1
    groove_z = (groove_bottom + groove_top) / 2.0
    groove_h = groove_top - groove_bottom
    inner_x = 10.6 / 2.0
    for y in (19.0, 28.0):
        for sign in (-1, 1):
            x = sign * (inner_x + 0.5)
            pod = pod.cut(box((1.0, 5.0, groove_h), (x, y, groove_z)))
    return pod


def make_keel_battery_tray(p: DriveParams):
    # One-piece low-CG keel/battery cage.  It is intended for the purchased
    # 90 x 42 x 18.8 mm 2S box rather than loose cells; zip ties or velcro
    # straps retain the box from above.
    frame_top = p.frame_bottom_z
    flange_bottom = frame_top - 3.0

    parts = []

    # Top mounting flange bolted to the motor frame hub.
    flange = box((38.0, 48.0, 3.0), (0, 0, frame_top - 1.5))
    parts.append(flange)

    # Longitudinal side rails and walls.  Inner faces leave 2 mm total
    # lateral clearance around the battery box; the retaining strap takes up
    # the remaining play.
    # Walls overlap the bottom rails and top flange by 0.5 mm so the union
    # is one printable solid rather than separate touching boxes.
    wall_bottom = -50.5
    wall_top = flange_bottom + 0.5
    wall_h = wall_top - wall_bottom
    wall_z = wall_bottom + wall_h / 2.0
    for y in (-23.5, 23.5):
        parts.append(box((70.0, 3.0, wall_h), (0, y, wall_z)))
        parts.append(box((70.0, 3.0, 2.0), (0, y, -51.0)))

    # Battery support rails under the box and a central cross-tie.
    for y in (-15.0, 15.0):
        parts.append(box((91.0, 6.0, 2.0), (0, y, -51.0)))
    # The centre tie overlaps the side walls by 0.5 mm so the whole cage is
    # one printed solid.  It still leaves approximately 0.5 mm bottom-corner
    # clearance around the 42 mm wide battery box.
    parts.append(box((30.0, 45.0, 2.0), (0, 0, -51.0)))

    # Central ballast tub hanging below the tray.  Its lower corners stay just
    # inside the curved shell; the battery box closes the open cavity top.
    ballast_bottom = p.keel_ballast_bottom_z
    ballast_top = p.keel_ballast_top_z
    ballast_height = ballast_top - ballast_bottom
    ballast_outer_length = p.keel_ballast_cavity_length + 2.0 * p.keel_ballast_wall
    ballast_outer_width = p.keel_ballast_cavity_width + 2.0 * p.keel_ballast_wall
    parts.append(
        box(
            (ballast_outer_length, ballast_outer_width, ballast_height),
            (0, 0, ballast_bottom + ballast_height / 2.0),
        )
    )

    # Fixed locating stop at -X.  The +X end stays open so the rigid 90 mm
    # battery box can be inserted horizontally before the tray is bolted under
    # the frame; a fixed flange above the bay makes vertical insertion impossible.
    # The stop is deliberately narrow in y so its lower corners remain inside
    # the shell.
    bay_half = (p.battery_box_length + p.battery_clearance) / 2.0
    end_thick = 2.5
    end_h = 16.5
    end_z0 = -51.0
    x = -(bay_half + end_thick / 2.0)
    parts.append(box((end_thick, 28.0, end_h), (x, 0, end_z0 + end_h / 2.0)))

    # External carrier bosses on both long keel walls.  The carriers are
    # drilled perfboard/FR4 panels holding the no-mounting-hole dev boards by
    # their pin sockets.  The bosses overlap the wall by 0.5 mm so the union
    # is a single printable solid.
    boss_r = p.electronics_boss_diameter / 2.0
    boss_h = p.electronics_boss_height
    boss_center_y = 24.5 + boss_h / 2.0
    carrier_specs = [
        (1.0, p.esp32_carrier_center_z, p.esp32_carrier_hole_x, p.esp32_carrier_hole_z),
        (-1.0, p.power_carrier_center_z, p.power_carrier_hole_x, p.power_carrier_hole_z),
    ]
    for side, center_z, hole_x, hole_z in carrier_specs:
        for x_pos in (-hole_x, hole_x):
            for z_pos in (center_z - hole_z, center_z + hole_z):
                parts.append(cyl_y(boss_r, boss_h, (x_pos, side * boss_center_y, z_pos)))

    # Shallow locator rim for the ICM-42688 module on the underside of the
    # flange.  The module itself is fixed with thin foam tape; the rim keeps
    # its axes square to the tray while leaving clearance above the battery.
    rim_h = 0.8
    rim_z = flange_bottom - rim_h / 2.0
    parts.append(box((15.2, 1.0, rim_h), (0, -5.8, rim_z)))
    parts.append(box((15.2, 1.0, rim_h), (0, 5.8, rim_z)))
    parts.append(box((1.0, 10.6, rim_h), (-7.1, 0, rim_z)))
    parts.append(box((1.0, 10.6, rim_h), (7.1, 0, rim_z)))

    tray = union_all(parts)

    # M2 pilot holes in the carrier bosses.  They stop just inside the battery
    # bay wall so short self-tapping screws do not protrude into the box bay.
    pilot_len = 7.0
    for side, center_z, hole_x, hole_z in carrier_specs:
        for x_pos in (-hole_x, hole_x):
            for z_pos in (center_z - hole_z, center_z + hole_z):
                tray = tray.cut(cyl_y(p.electronics_screw_pilot / 2.0, pilot_len, (x_pos, side * 26.0, z_pos)))

    cavity_bottom = ballast_bottom + p.keel_ballast_floor
    cavity_top = -49.0  # cut through the tray cross-tie so the full cavity mouth is open
    cavity_height = cavity_top - cavity_bottom
    tray = tray.cut(
        box(
            (p.keel_ballast_cavity_length, p.keel_ballast_cavity_width, cavity_height),
            (0, 0, cavity_bottom + cavity_height / 2.0),
        )
    )

    # Vertical M3 clearance holes matching the motor-frame hub.
    for x in (-12.0, 12.0):
        for y in (-8.0, 8.0):
            tray = tray.cut(cyl_z(p.screw_clearance / 2.0, 5.0, (x, y, frame_top - 1.5)))

    # Strap slots in both side walls.  A 10-15 mm velcro/zip tie can be
    # threaded through each pair and over the battery box.
    for x in (-24.0, 24.0):
        for y in (-23.5, 23.5):
            tray = tray.cut(box((5.0, 5.0, 4.0), (x, y, -44.0)))
    return tray


def mast_dimensions(p: DriveParams, magnet_diameter: float, magnet_thickness: float, spacing: float | None = None):
    if spacing is None:
        spacing = p.magnet_spacing if p.magnet_spacing is not None else magnet_diameter * 1.1
    wall = p.magnet_cap_wall
    half_len = spacing / 2.0 + magnet_diameter / 2.0 + wall
    half_width = magnet_diameter / 2.0 + wall
    cap_length = 2.0 * half_len
    cap_width = 2.0 * half_width

    # The cap is a flat-topped capsule.  Its highest safe z is set by the
    # curved inner shell at the extreme x ends of the capsule.
    z_at_cap_edge = math.sqrt(max(0.0, p.inner_radius**2 - half_len**2))
    cap_top = z_at_cap_edge - p.shell_edge_clearance
    pocket_depth = magnet_thickness + 0.3 + p.magnet_extra_recess
    floor_thickness = 1.5
    cap_height = pocket_depth + floor_thickness
    cap_bottom = cap_top - cap_height
    magnet_x = spacing / 2.0
    shell_z_at_magnet = math.sqrt(max(0.0, p.inner_radius**2 - magnet_x**2))
    magnet_recess = pocket_depth - magnet_thickness
    magnet_top = cap_top - magnet_recess
    return {
        "spacing": spacing,
        "half_len": half_len,
        "half_width": half_width,
        "cap_length": cap_length,
        "cap_width": cap_width,
        "cap_top": cap_top,
        "cap_bottom": cap_bottom,
        "cap_height": cap_height,
        "pocket_depth": pocket_depth,
        "centre_internal_gap": p.inner_radius - cap_top,
        "centre_total_magnetic_gap": p.inner_radius - cap_top + p.shell_thickness,
        "magnet_recess": magnet_recess,
        "magnet_internal_gap": shell_z_at_magnet - magnet_top,
        "magnet_total_magnetic_gap": shell_z_at_magnet - magnet_top + p.shell_thickness,
    }


def make_mast(p: DriveParams, magnet_diameter: float, magnet_thickness: float, spacing: float | None = None):
    d = mast_dimensions(p, magnet_diameter, magnet_thickness, spacing)

    # 9.8 mm spigot in a 10.2 mm socket (0.4 mm diametral clearance).
    pin = cyl_z(4.9, 16.0, (0, 0, -8.0))

    column_top = d["cap_bottom"]
    column_height = column_top
    cone_solid = cq.Solid.makeCone(5.0, 3.8, column_height)
    column = cq.Workplane(obj=cone_solid).translate((0, 0, 0))

    cap = cq.Workplane("XY").slot2D(d["cap_length"], d["cap_width"], 0).extrude(d["cap_height"])
    cap = cap.translate((0, 0, d["cap_bottom"]))
    mast = union_all([pin, column, cap])

    # M3 cross-pin hole through the mast spigot.
    mast = mast.cut(cyl_x(1.7, 12.0, (0, 0, -8.0)))

    # Two off-centre magnet pockets, open upward.  Their centreline is x;
    # rotate the printed mast in the socket if the head coupling needs another
    # yaw phasing during assembly.
    pocket_r = (magnet_diameter + 0.4) / 2.0
    for x in (-d["spacing"] / 2.0, d["spacing"] / 2.0):
        cutter_height = d["pocket_depth"] + 0.6
        cutter_z = d["cap_top"] - d["pocket_depth"] / 2.0 + 0.3
        mast = mast.cut(cyl_z(pocket_r, cutter_height, (x, 0, cutter_z)))
    return mast, d


def export_shape(part, stem: str, outdir=OUT):
    shape = part.val() if isinstance(part, cq.Workplane) else part
    shape.exportStl(str(outdir / f"{stem}.stl"), tolerance=0.08, angularTolerance=0.15)
    shape.exportStep(str(outdir / f"{stem}.step"))
    return shape


def cq_to_trimesh(shape, tolerance=0.25):
    verts, tris = shape.tessellate(tolerance)
    return trimesh.Trimesh(
        vertices=np.array([[v.x, v.y, v.z] for v in verts], dtype=float),
        faces=np.array(tris, dtype=np.int64),
        process=False,
    )


def z_to_vec_transform(vec):
    vec = np.array(vec, dtype=float)
    vec /= np.linalg.norm(vec)
    z = np.array([0.0, 0.0, 1.0])
    axis = np.cross(z, vec)
    n = np.linalg.norm(axis)
    if n < 1e-9:
        return np.eye(4)
    angle = math.acos(max(-1.0, min(1.0, float(np.dot(z, vec)))))
    return trimesh.transformations.rotation_matrix(angle, axis)


def electronics_layout(p: DriveParams):
    """Reference layout for purchased body electronics in CAD coordinates."""
    wall_outer_y = 25.0
    carrier_plane_y = wall_outer_y + p.electronics_boss_height
    carrier_thickness = 1.6
    esp32_carrier_y = carrier_plane_y + carrier_thickness / 2.0
    power_carrier_y = -esp32_carrier_y
    esp32_board_y = carrier_plane_y + carrier_thickness + 4.0
    power_module_y = -(carrier_plane_y + carrier_thickness + 2.5)
    flange_bottom = p.frame_bottom_z - 3.0
    imu_z = flange_bottom - 0.1 - 2.6 / 2.0
    tof_z = p.frame_bottom_z - 2.3 / 2.0

    entries = [
        {
            "name": "esp32_carrier",
            "kind": "carrier",
            "size": [68.0, carrier_thickness, 26.0],
            "center": [0.0, esp32_carrier_y, p.esp32_carrier_center_z],
            "rotation_z_deg": 0.0,
        },
        {
            "name": "esp32_s3_devkitc",
            "kind": "controller",
            "size": [62.9, 8.0, 25.4],
            "center": [0.0, esp32_board_y, p.esp32_carrier_center_z],
            "rotation_z_deg": 0.0,
        },
        {
            "name": "power_carrier",
            "kind": "carrier",
            "size": [58.0, carrier_thickness, 24.0],
            "center": [0.0, power_carrier_y, p.power_carrier_center_z],
            "rotation_z_deg": 0.0,
        },
    ]
    for idx, x in enumerate((-18.0, 18.0), start=1):
        entries.append(
            {
                "name": f"drv8833_{idx}",
                "kind": "motor_driver",
                "size": [12.7, 5.0, 20.3],
                "center": [x, power_module_y, p.power_carrier_center_z],
                "rotation_z_deg": 0.0,
            }
        )
    entries.extend(
        [
            {
                "name": "buck_regulator_5v",
                "kind": "regulator",
                "size": [15.2, 5.0, 20.3],
                "center": [0.0, power_module_y, p.power_carrier_center_z],
                "rotation_z_deg": 0.0,
            },
            {
                "name": "icm42688_imu",
                "kind": "imu",
                "size": [12.8, 10.2, 2.6],
                "center": [0.0, 0.0, imu_z],
                "rotation_z_deg": 0.0,
            },
        ]
    )
    for angle in p.tof_angles_deg:
        phi = math.radians(angle)
        entries.append(
            {
                "name": f"vl53l4cd_{int(angle)}",
                "kind": "tof",
                "size": [17.8, 12.7, 2.3],
                "center": [p.tof_radius * math.cos(phi), p.tof_radius * math.sin(phi), tof_z],
                "rotation_z_deg": angle,
            }
        )
    return entries


def layout_box_mesh(entry):
    mesh = trimesh.creation.box(entry["size"])
    angle = math.radians(entry.get("rotation_z_deg", 0.0))
    if abs(angle) > 1e-9:
        mesh.apply_transform(trimesh.transformations.rotation_matrix(angle, [0, 0, 1]))
    mesh.apply_translation(entry["center"])
    return mesh


def make_reference_meshes(p: DriveParams):
    """Approximate purchased parts for visualisation and clearance validation."""
    meshes = []
    rho = p.wheel_horizontal_radius
    zc = p.wheel_center_z
    for angle in (0, 90, 180, 270):
        phi = math.radians(angle)
        c = np.array([rho * math.cos(phi), rho * math.sin(phi), zc])
        rotz_m = trimesh.transformations.rotation_matrix(math.radians(angle), [0, 0, 1])

        # Omni wheel: simple reference cylinder whose axle is tangential (+local y).
        wheel = trimesh.creation.cylinder(radius=p.wheel_radius, height=p.wheel_width, sections=64)
        wheel.apply_transform(z_to_vec_transform([0, 1, 0]))
        wheel.apply_transform(rotz_m)
        wheel.apply_translation(c)
        meshes.append((f"reference_wheel_{angle}", wheel))

        # Motor body and output shaft.  The motor starts just outboard of the
        # wheel side face and extends along +local y.
        motor_face = p.wheel_width / 2.0 + 1.0
        body_len = p.motor_body_length
        body_center_local = np.array([0, motor_face + body_len / 2.0, 0])
        body = trimesh.creation.box((p.motor_body_width, body_len, p.motor_body_height))
        body.apply_translation(body_center_local)
        shaft = trimesh.creation.cylinder(radius=p.motor_shaft_diameter / 2.0, height=p.motor_shaft_length, sections=24)
        shaft.apply_transform(z_to_vec_transform([0, 1, 0]))
        shaft.apply_translation((0, motor_face - p.motor_shaft_length / 2.0, 0))
        motor_assy = trimesh.util.concatenate([body, shaft])
        motor_assy.apply_transform(rotz_m)
        motor_assy.apply_translation(c)
        meshes.append((f"reference_motor_{angle}", motor_assy))

    # Battery box reference volume, bottom at -50 mm.
    bat_z = -50.0 + p.battery_box_height / 2.0
    battery = trimesh.creation.box((p.battery_box_length, p.battery_box_width, p.battery_box_height))
    battery.apply_translation((0, 0, bat_z))
    meshes.append(("reference_battery_box", battery))

    # Body electronics reference volumes.  Carriers and module heights are
    # conservative rectangular envelopes, not visual/cosmetic models.
    for entry in electronics_layout(p):
        meshes.append((f"reference_{entry['name']}", layout_box_mesh(entry)))

    # Transparent inner/outer shell as a thin spherical shell mesh.
    sphere = trimesh.creation.icosphere(subdivisions=3, radius=p.sphere_outer_diameter / 2.0)
    meshes.append(("reference_shell_outer", sphere))
    return meshes


def mesh_max_radius(mesh):
    v = np.asarray(mesh.vertices)
    return float(np.max(np.linalg.norm(v, axis=1)))


def validate_meshes(named_meshes, p: DriveParams):
    rows = []
    for name, mesh in named_meshes:
        max_radius = mesh_max_radius(mesh)
        rows.append(
            {
                "name": name,
                "max_radius_mm": round(max_radius, 2),
                "shell_clearance_mm": round(p.inner_radius - max_radius, 2),
                "min_z_mm": round(float(np.min(mesh.vertices[:, 2])), 2),
                "max_z_mm": round(float(np.max(mesh.vertices[:, 2])), 2),
                "inside_inner_shell": max_radius <= p.inner_radius + 0.01,
            }
        )
    return rows


def intersection_volume_mm3(mesh_a, mesh_b):
    try:
        intersection = mesh_a.intersection(mesh_b, engine="manifold")
        if intersection is None or intersection.bounds is None:
            return 0.0
        return max(0.0, float(intersection.volume))
    except Exception:
        return None


def validate_interferences(mesh_items, reference):
    checks = []
    for printed_name, printed_mesh in mesh_items:
        printed_mesh = printed_mesh.copy()
        printed_mesh.process()
        for reference_name, reference_mesh in reference:
            if reference_name == "reference_shell_outer":
                continue
            volume = intersection_volume_mm3(printed_mesh, reference_mesh)
            checks.append(
                {
                    "printed_part": printed_name,
                    "reference_part": reference_name,
                    "intersection_volume_mm3": None if volume is None else round(volume, 3),
                    "pass": None if volume is None else volume < 0.5,
                }
            )
    return checks


def validate_reference_interferences(reference):
    purchased = [(name, mesh) for name, mesh in reference if name != "reference_shell_outer"]
    checks = []
    for index, (name_a, mesh_a) in enumerate(purchased):
        mesh_a = mesh_a.copy()
        mesh_a.process()
        for name_b, mesh_b in purchased[index + 1:]:
            pair = {name_a.replace("reference_", "").rsplit("_", 1)[0], name_b.replace("reference_", "").rsplit("_", 1)[0]}
            if pair == {"wheel", "motor"} and name_a.rsplit("_", 1)[-1] == name_b.rsplit("_", 1)[-1]:
                continue
            volume = intersection_volume_mm3(mesh_a, mesh_b)
            checks.append(
                {
                    "reference_a": name_a,
                    "reference_b": name_b,
                    "intersection_volume_mm3": None if volume is None else round(volume, 3),
                    "pass": None if volume is None else volume < 0.5,
                }
            )
    return checks


def write_3dm(mesh_items, path):
    doc = rhino3dm.File3dm()
    layer_indices = {}
    for idx, (layer_name, _mesh) in enumerate(mesh_items):
        layer = rhino3dm.Layer()
        layer.Name = layer_name
        doc.Layers.Add(layer)
        layer_indices[layer_name] = idx
    for layer_name, mesh in mesh_items:
        rm = rhino3dm.Mesh()
        for v in mesh.vertices:
            rm.Vertices.Add(float(v[0]), float(v[1]), float(v[2]))
        for f in mesh.faces:
            if len(f) == 3:
                rm.Faces.AddFace(int(f[0]), int(f[1]), int(f[2]))
            else:
                rm.Faces.AddFace(int(f[0]), int(f[1]), int(f[2]), int(f[3]))
        rm.Normals.ComputeNormals()
        rm.Compact()
        attrs = rhino3dm.ObjectAttributes()
        attrs.LayerIndex = layer_indices[layer_name]
        attrs.Name = layer_name
        doc.Objects.AddMesh(rm, attrs)
    ok = doc.Write(str(path))
    if not ok:
        raise RuntimeError(f"failed to write {path}")


def plot_mesh(ax, mesh, color, alpha=1.0, edge=False):
    v = np.asarray(mesh.vertices)
    f = np.asarray(mesh.faces)
    polys = v[f]
    coll = Poly3DCollection(polys, facecolor=color, edgecolor="none", alpha=alpha, linewidths=0)
    ax.add_collection3d(coll)


def setup_ax(ax, title):
    ax.set_proj_type("ortho")
    ax.set_xlim(-78, 78)
    ax.set_ylim(-78, 78)
    ax.set_zlim(-78, 78)
    ax.set_box_aspect((1, 1, 1))
    ax.set_axis_off()
    ax.set_title(title, fontsize=13, pad=8)


def render_views(render_items, output_prefix):
    colors = {
        "frame": "#f2a93b",
        "pod": "#f6c453",
        "keel": "#5dbb63",
        "mast": "#4f8fdd",
        "wheel": "#222222",
        "motor": "#8f8f8f",
        "battery": "#7a4fc9",
        "electronics": "#2fbf9a",
        "speaker": "#e45756",
        "audio_amp": "#9c6ade",
        "carrier": "#234b70",
        "sensor": "#ff6f61",
        "shell": "#9fd8ff",
    }
    views = [
        ("iso", 28, -55, "組立等角図"),
        ("side", 4, -90, "側面図"),
        ("top", 88, -90, "上面図"),
    ]
    paths = []
    for suffix, elev, azim, title in views:
        fig = plt.figure(figsize=(9, 9), dpi=160)
        ax = fig.add_subplot(111, projection="3d")
        setup_ax(ax, title)
        for kind, mesh in render_items:
            if kind == "shell":
                plot_mesh(ax, mesh, colors[kind], alpha=0.10)
            elif kind.startswith("wheel"):
                plot_mesh(ax, mesh, colors["wheel"], alpha=0.95)
            elif kind.startswith("motor"):
                plot_mesh(ax, mesh, colors["motor"], alpha=0.9)
            elif kind.startswith("battery"):
                plot_mesh(ax, mesh, colors["battery"], alpha=0.65)
            elif kind in colors:
                plot_mesh(ax, mesh, colors[kind], alpha=1.0)
        ax.view_init(elev=elev, azim=azim)
        path = RENDERS / f"{output_prefix}_{suffix}.png"
        fig.savefig(path, bbox_inches="tight", pad_inches=0.05, transparent=False)
        plt.close(fig)
        paths.append(path)
    return paths


def write_notes(p: DriveParams, validation, mast20, mast15):
    wheel_contact_z = p.inner_radius * math.sin(p.beta)
    shell_clearance = {row["name"]: row["shell_clearance_mm"] for row in validation["printed_part_max_radius"]}
    reference_clearance = {row["name"]: row["shell_clearance_mm"] for row in validation["reference_part_max_radius"]}
    pod_clearance = min(shell_clearance[f"pod_{angle}"] for angle in (0, 90, 180, 270))
    interference = validation["printed_reference_interference"]
    reference_interference = validation.get("reference_reference_interference", [])
    interference_failures = sum(1 for row in interference if row["pass"] is not True)
    reference_interference_failures = sum(1 for row in reference_interference if row["pass"] is not True)
    content = f"""# AIDA 内部駆動ユニット CADメモ（2026-12-05）

コード: `cad/generate_drive_unit.py`（CadQuery）。単位はすべてmm。座標は球心を原点、+Zを上とする。

これは12/14初回転がし用4輪クロスオムニの非本番CADです。本番駆動ユニットは `cad/generate_diff_drive_unit.py` で、4輪は実機の2輪が成立しない場合のfallbackです。

## 既定の基準部品

- 球殻: アクリ屋 外径150・厚さ2.5（内径145、内半径72.5）
- ホイール: Vstone/Nexus 14184、径38.1・幅23.4
- モーター: 秋月 MG12A06E-060310-50、本体長22±1（設計23.0）、断面10×12.2、D軸φ3×10
- 電池: 2S 18650ボックス 90×42×18.8
- 制御: ESP32-S3-DevKitC-1、DRV8833×2、Pololu 5V昇降圧レギュレータ、ICM-42688、VL53L4CD×3
- マスト磁石: φ20×5またはφ15×3を2個、オフセット配置

NUOLUX 15cm球で初回実測する場合は、到着後に実測内径から `sphere_outer_diameter` / `shell_thickness`（または内半径72.5を直接変えた派生パラメータ）を変更して再生成する。ホイール取付スロットは±2mm調整できるが、内径が大きく違う場合は再生成優先。

## 主要寸法・クリアランス

| 項目 | 値 |
|---|---:|
| 球内半径 | {p.inner_radius:.2f} |
| ホイール接触位置 | 赤道から{abs(p.contact_elevation_deg):.1f}°下、高さz={wheel_contact_z:.2f} |
| ホイール中心 | 半径{p.wheel_center_radius:.2f}、水平半径{p.wheel_horizontal_radius:.2f}、z={p.wheel_center_z:.2f} |
| ホイール押し当て調整 | 放射方向±{p.radial_adjustment_mm:.1f}（スロット、実質は接触法線方向近似） |
| モータークレードル内寸 | 幅10.6、モーター有効長{(p.motor_body_length + 0.3):.1f}、奥側は低いストッパーと上部開放 |
| 電池ボックス収納内寸 | 長さ{(p.battery_box_length + p.battery_clearance):.1f}、幅44.0、-X端固定ストッパー/+X端開放 |
| 電池ボックス上面 / ホイール下端 | z={(-50 + p.battery_box_height):.2f} / z={(p.wheel_center_z - p.wheel_radius):.2f}（隙間{(p.wheel_center_z - p.wheel_radius) - (-50 + p.battery_box_height):.2f}） |
| ESP32キャリア取付 | +Y側壁、M2ボス4点、中心z={p.esp32_carrier_center_z:.1f}、穴拾い±{p.esp32_carrier_hole_x:.1f}/±{p.esp32_carrier_hole_z:.1f} |
| 電源・ドライバキャリア取付 | -Y側壁、M2ボス4点、中心z={p.power_carrier_center_z:.1f}、穴拾い±{p.power_carrier_hole_x:.1f}/±{p.power_carrier_hole_z:.1f} |
| ToF取付 | フレーム下面、半径{p.tof_radius:.1f}、角度{','.join(str(int(a)) for a in p.tof_angles_deg)}°、M2穴間12.8 |
| ESP32参照形状の球内クリアランス | {reference_clearance['reference_esp32_s3_devkitc']:.2f} |
| マストスピゴット / ソケット | φ9.8 / φ10.2（径隙0.4）、M3クロスピン |
| φ20磁石マスト | 間隔{mast20['spacing']:.1f}、キャップ{mast20['cap_length']:.1f}×{mast20['cap_width']:.1f}、磁石位置での総隙間{mast20['magnet_total_magnetic_gap']:.2f} |
| φ15磁石マスト | 間隔{mast15['spacing']:.1f}、キャップ{mast15['cap_length']:.1f}×{mast15['cap_width']:.1f}、磁石位置での総隙間{mast15['magnet_total_magnetic_gap']:.2f} |
| 磁石の追加沈み代 | {p.magnet_extra_recess:.1f}（φ15の総隙間を約18mmとし、垂直吸着力を1.0N級へ抑える） |
| キールバラストキャビティ | 内寸{p.keel_ballast_cavity_length:.1f}×{p.keel_ballast_cavity_width:.1f}×深さ{p.keel_ballast_top_z - p.keel_ballast_bottom_z - p.keel_ballast_floor:.1f}、底厚{p.keel_ballast_floor:.1f}、下端z={p.keel_ballast_bottom_z:.1f}。満充填容量は鋼約108g/鉛約156g |
| 印刷部品の球内クリアランス | フレーム{shell_clearance['frame']:.2f}、ポッド{pod_clearance:.2f}、キール{shell_clearance['keel']:.2f}、マスト{shell_clearance['mast']:.2f} |
| 印刷部品と購入部品の交差 | {len(interference)}項目中{interference_failures}件が閾値超過 |
| 購入部品同士の交差 | {len(reference_interference)}項目中{reference_interference_failures}件が閾値超過 |

ポッドの負のクリアランスは、この直線接線配置が本番150mm球へそのまま収まらないことを示します。非本番CADなのでこのPRでは再設計せず、NUOLUX初回試作での実測確認用出力として残します。

総隙間は「オフセット磁石中心位置でのマスト磁石上面から球外面まで」の幾何距離（内部エアギャップ+磁石の0.3mm沈み代+球殻厚さ）。頭部側の磁石保持板厚・接着剤厚はここに含まれない。2個磁石はX方向中心線上に配置し、間隔は `magnet_spacing` で変更できる。φ20のほうが保持力は強いが、オフセット配置では球面逃げのために磁石面を下げる必要があり、磁石ギャップはφ15より大きい。12/21の保持試験では両方を測る前提。

2個磁石は左右で同じ磁化向きにする。同じX位置のマスト側・頭部側も同じ磁化向きに入れると、対向面はN-Sとなる。左右逆極性は小変位の横方向復元力を増やすが、φ15・総隙間約16〜18mmでは15mmずれで垂直方向が斥力側へ反転するため、保持用の既定にはしない。接着前に左右ペアの吸着向きを実物で確認する。

## 印刷・組立注意

- `aida_motor_pod` は4個印刷する。他は各1個。マストは比較用にφ20/φ15の2種類を出力してある。
- 印刷向きはモデル座標のまま（+Z上）。フレームとポッドはほぼ無支援で印刷できる。キールは上部フランジ下面だけ細めのサポートを入れる。マストは背が高いのでブリームを使い、キャップ下面にサポートを入れる。
- 推奨材料はPETG。ホイールポッドとキールは100%に近い高密度、マストは40%以上を目安にする。
- モーターはエンコーダコネクタと配線が球殻側へ出ない向きに入れ、ケーブルは奥で内側へ曲げる。各ポッドの2組の側壁スロットと内側縦溝へ細い結束バンドまたはベルクロを通し、ギアボックスを床面へ押さえて保持する（車輪反力で浮かないようにする）。縦溝は片側1.0mm深さなので、厚さ1mm級までの結束バンドを使う。
- ホイールポッドは球殻へ軽く当たるまで外側へ送り、M3タッピングねじ（またはなければM3小ねじを下穴に軽くねじ込む）で固定する。モーター下面にナットを入れる余白はないため、ポッド側はφ2.5の下穴で床面手前に止めてある。初回は0.5〜1.0mm相当のプリロードを目安にする。
- キールのバラストキャビティには電池ボックスを入れる前に鋼または鉛の錘を入れる。目標は内部ユニット（ホイール除く）約400g級で、錘は遊ばないよう薄いゴム片またはエポキシで固定する。電池ボックスがキャビティ上面を塞ぐ。
- キールの電池ボックスは、キールをフレームへ取り付ける前に+X端の開口から横滑りさせて入れ、-X端ストッパーへ押し付ける。上部フランジがあるため上からは入らない。底板へ貼ったベルクロと、側壁スロットへ通したベルクロまたは結束バンドの両方で前後・上下が動かないよう固定する。
- +Y側壁のM2ボスにはESP32-S3用キャリア、-Y側壁のM2ボスにはDRV8833×2と5Vレギュレータ用キャリアを付ける。ESP32もPololuモジュールも基板自体に取付穴がないため、1.6mm程度のユニバーサル基板/FR4キャリアへピンソケットまたは薄いフォームテープで固定し、キャリアだけをM2タッピングねじで止める。ESP32側は実装厚を8mm以内に抑えないと球内クリアランスを食う。
- ICM-42688はフランジ下面中央のリムへ薄いフォームテープで固定し、x/y/z軸をキールへ合わせる。配線は上部フランジの隙間からESP32キャリアへ回す。
- VL53L4CDはフレーム下面の3箇所の棚へM2小ねじで止め、センサー面を真下へ向ける。配線はフレームアームに沿わせ、ホイール可動域へ垂れ下がらないように結束バンドで止める。
- `aida_keel_battery_tray` は一体印刷を前提にしている。分割印刷に変える場合はCAD側で側壁と底板を分ける。

## 検証結果

`cad/output/validation.json` にSTL watertight判定、印刷部品の球内クリアランス、購入部品参照形状との交差体積を出力した。交差体積0.5mm³未満を合格とする。参照部品は簡略形状であり、最終的には実測値で更新する。ホイール自体は剛体円柱を球面へ押し付ける関係上、単純な最大半径評価では僅かに外側へ出るが、これは接触プリロード側の想定挙動であり、印刷部品がホイールやモーターへ干渉しないことを別途確認している。
"""
    (ROOT / "drive_unit_notes.md").write_text(content, encoding="utf-8")


def main():
    p = P
    frame = make_motor_frame(p)
    pod = make_motor_pod(p)
    keel = make_keel_battery_tray(p)
    mast20, mast20d = make_mast(p, 20.0, 5.0)
    mast15, mast15d = make_mast(p, 15.0, 3.0)

    shapes = {
        "aida_motor_frame": export_shape(frame, "aida_motor_frame"),
        "aida_motor_pod": export_shape(pod, "aida_motor_pod"),
        "aida_keel_battery_tray": export_shape(keel, "aida_keel_battery_tray"),
        "aida_mast_m20x5": export_shape(mast20, "aida_mast_m20x5"),
        "aida_mast_m15x3": export_shape(mast15, "aida_mast_m15x3"),
    }

    # Assembly STEP: printed parts, with four pod copies and the default
    # stronger-magnet mast.  Individual part STEP files remain print masters.
    assembly = cq.Assembly(name="aida_internal_drive_unit")
    assembly.add(frame.val(), name="motor_frame")
    for angle in (0, 90, 180, 270):
        assembly.add(transform_pod(pod, angle, p).val(), name=f"motor_pod_{angle}")
    assembly.add(keel.val(), name="keel_battery_tray")
    assembly.add(mast20.val(), name="mast_two_magnet_m20x5")
    assembly.save(str(OUT / "aida_drive_unit_assembly.step"), "STEP")

    # Tessellated meshes for validation, rendering and Rhino 3DM.
    mesh_items = []
    mesh_items.append(("frame", cq_to_trimesh(frame.val())))
    for angle in (0, 90, 180, 270):
        mesh_items.append((f"pod_{angle}", cq_to_trimesh(transform_pod(pod, angle, p).val())))
    mesh_items.append(("keel", cq_to_trimesh(keel.val())))
    mesh_items.append(("mast", cq_to_trimesh(mast20.val())))

    write_3dm(mesh_items, OUT / "aida_drive_unit_assembly.3dm")

    # Validate every exported printed STL as a watertight mesh.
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

    # Assembly collision/clearance references.  The shell is intentionally
    # outside the inner radius test because it is the shell itself.
    reference = make_reference_meshes(p)
    reference_validation = validate_meshes(reference, p)
    printed_validation = validate_meshes(mesh_items, p)
    interference_validation = validate_interferences(mesh_items, reference)
    reference_interference_validation = validate_reference_interferences(reference)

    validation = {
        "params": asdict(p),
        "derived": {
            "inner_radius": p.inner_radius,
            "wheel_center_radius": p.wheel_center_radius,
            "wheel_horizontal_radius": p.wheel_horizontal_radius,
            "wheel_center_z": p.wheel_center_z,
            "frame_bottom_z": p.frame_bottom_z,
        },
        "mast_m20x5": mast20d,
        "mast_m15x3": mast15d,
        "printed_stl": stl_validation,
        "printed_part_max_radius": printed_validation,
        "reference_part_max_radius": reference_validation,
        "printed_reference_interference": interference_validation,
        "reference_reference_interference": reference_interference_validation,
    }
    (OUT / "validation.json").write_text(json.dumps(validation, indent=2, ensure_ascii=False), encoding="utf-8")
    layout = {
        "units": "mm",
        "coordinate_system": "cad_z_up",
        "electronics": electronics_layout(p),
    }
    (OUT / "drive_layout.json").write_text(json.dumps(layout, indent=2, ensure_ascii=False), encoding="utf-8")

    # Render printed assembly plus simplified purchased parts and translucent shell.
    render_items = []
    for name, mesh in mesh_items:
        kind = "frame" if name == "frame" else "pod" if name.startswith("pod") else "keel" if name == "keel" else "mast"
        render_items.append((kind, mesh))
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
        elif any(key in name for key in ("esp32", "drv8833", "buck_regulator")):
            render_items.append(("electronics", mesh))
    render_paths = render_views(render_items, "aida_drive_unit")

    write_notes(p, validation, mast20d, mast15d)

    print(json.dumps({
        "outputs": sorted(x.name for x in OUT.iterdir() if x.is_file()),
        "renders": [str(x) for x in render_paths],
        "watertight": {k: v["watertight"] for k, v in stl_validation.items()},
    }, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
