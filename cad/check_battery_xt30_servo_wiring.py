#!/usr/bin/env python3
"""Independent battery-input and servo-lead installation verification.

This is a verification artifact only.  It does not select a design, purchase
parts, or change the production power-carrier layout.  Dimensions are mm in
the sphere-centred AIDA frame (+X forward, +Y left, +Z up).
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import numpy as np
import trimesh
from generate_diff_drive_unit import (
    POWER_CARRIER_LAYOUT_DUAL_D30,
    DiffDriveParams,
    make_diff_reference_meshes,
    power_wire_harness_plan,
    tube_mesh_along_polyline,
)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "battery_xt30_servo_wiring"
OUT.mkdir(parents=True, exist_ok=True)


def rounded_polyline(points, radius: float, steps_per_corner: int = 10):
    """Return a polyline with circular fillets at interior waypoints."""
    pts = [np.array(p, dtype=float) for p in points]
    if len(pts) < 3:
        return [tuple(p) for p in pts]
    out = [tuple(pts[0])]
    for index in range(1, len(pts) - 1):
        prev_p = pts[index - 1]
        cur = pts[index]
        next_p = pts[index + 1]
        vin = cur - prev_p
        vout = next_p - cur
        lin = np.linalg.norm(vin)
        lout = np.linalg.norm(vout)
        if lin < 1e-9 or lout < 1e-9:
            continue
        uin = vin / lin
        uout = vout / lout
        dot = float(np.clip(np.dot(uin, uout), -1.0, 1.0))
        angle = math.acos(dot)
        if angle < 1e-5 or abs(angle - math.pi) < 1e-5:
            out.append(tuple(cur))
            continue
        trim = radius * math.tan(angle / 2.0)
        if trim > min(lin, lout):
            raise ValueError("bend radius does not fit between adjacent waypoints")
        a = cur - uin * trim
        b = cur + uout * trim
        # Circular arc tangent to both segments.  Its centre lies along the
        # bisector of the directions pointing away from the corner.
        bisector = (uout - uin) / np.linalg.norm(uout - uin)
        center = cur + bisector * (radius / math.cos(angle / 2.0))
        start_vec = a - center
        end_vec = b - center
        axis = np.cross(start_vec, end_vec)
        axis_norm = np.linalg.norm(axis)
        if axis_norm < 1e-9:
            out.extend([tuple(a), tuple(b)])
            continue
        axis /= axis_norm
        arc_angle = math.pi - angle
        for step in range(steps_per_corner + 1):
            theta = arc_angle * step / steps_per_corner
            rotated = (
                start_vec * math.cos(theta)
                + np.cross(axis, start_vec) * math.sin(theta)
                + axis * float(np.dot(axis, start_vec)) * (1.0 - math.cos(theta))
            )
            out.append(tuple(center + rotated))
    out.append(tuple(pts[-1]))
    # Drop duplicated consecutive samples.
    deduped = []
    for point in out:
        if not deduped or np.linalg.norm(np.array(point) - np.array(deduped[-1])) > 1e-7:
            deduped.append(point)
    return deduped


def polyline_length(points):
    return float(sum(np.linalg.norm(np.array(points[i + 1]) - np.array(points[i])) for i in range(len(points) - 1)))


def box_mesh(size, center):
    mesh = trimesh.creation.box(size)
    mesh.apply_translation(center)
    return mesh


def collision_volume(mesh_a, mesh_b):
    try:
        intersection = mesh_a.intersection(mesh_b, engine="manifold")
        if intersection is None or intersection.bounds is None:
            return 0.0
        return max(0.0, float(intersection.volume))
    except Exception:
        return None


def shell_clearance(mesh, inner_radius=72.5):
    vertices = np.asarray(mesh.vertices)
    radii = np.linalg.norm(vertices, axis=1)
    return float(inner_radius - radii.max())


def load_obstacles(p):
    obstacles = {}
    for filename, key in (
        ("aida_diff_lower_chassis.stl", "lower_chassis"),
        ("aida_diff_upper_frame.stl", "upper_frame"),
    ):
        mesh = trimesh.load(ROOT / "output" / filename, force="mesh")
        mesh.process()
        obstacles[key] = mesh
    keep_prefixes = (
        "reference_battery_box",
        "reference_yaw_servo",
        "reference_body_speaker",
        "reference_audio_amp",
        "reference_power_carrier",
        "reference_esp32",
        "reference_drv8833",
        "reference_d30v30f5",
        "reference_d24v22f6",
        "reference_wheel",
        "reference_motor",
    )
    for name, mesh in make_diff_reference_meshes(p):
        harness_wire = "route_awg24" in name and "power_injection_splice" not in name
        if name.startswith(keep_prefixes) and not harness_wire and "kapton" not in name and "input_power_service" not in name:
            item = mesh.copy()
            item.process()
            obstacles[name] = item
    # PR #58 is the authoritative electrical layout for the Waveshare N16R8.
    # The inherited CAD box still uses the older adjacent 62.9 mm envelope, so
    # replace it with the direct-soldered 63.4 mm envelope and its 2.54 mm
    # header gap before testing signal access.
    esp32 = trimesh.creation.box((63.4, 8.0, 25.4))
    esp32.apply_translation((0.0, 37.64, -36.5))
    obstacles["reference_esp32_s3_devkitc"] = esp32
    return obstacles


def collision_rows(candidate_name, mesh, obstacles, intentional=()):
    rows = []
    intentional = set(intentional)
    for obstacle_name, obstacle in obstacles.items():
        volume = collision_volume(mesh, obstacle)
        relation = "intentional" if obstacle_name in intentional else "collision"
        rows.append(
            {
                "candidate": candidate_name,
                "obstacle": obstacle_name,
                "intersection_volume_mm3": None if volume is None else round(volume, 3),
                "relation": relation,
                "pass": relation == "intentional" or (volume is not None and volume < 0.001),
            }
        )
    return rows


def make_servo_routes():
    """Build one conditional end-to-end servo harness candidate.

    The start point uses the public HS-5065MG frame facts that the cable exits
    the +X body end.  Hitec does not publish the cable-exit insert position or
    insulation OD, so the model marks both as measured preconditions instead of
    treating them as verified dimensions.
    """
    wire_od = 1.2
    bend_radius = 6.0
    servo_exit = (6.1, 0.0, -12.2)  # x body end; z centre of the rear lower exit region in the official solid model
    routes = {}

    specs = {
        "servo_gnd_power_lead": {
            "end": (26.0, -18.7, -15.15),
            "waypoints": [
                servo_exit,
                (13.0, 0.0, -12.2),
                (13.0, -18.7, -12.2),
                (26.0, -18.7, -15.15),
            ],
            "intentional": {"reference_d30v30f5_servo_route_awg24_gnd_servo_power_injection_splice"},
        },
        "servo_out_power_lead": {
            "end": (30.0, -21.64, -12.61),
            "waypoints": [
                servo_exit,
                (13.0, 0.0, -12.2),
                (13.0, -21.64, -12.2),
                (30.0, -21.64, -12.61),
            ],
            "intentional": {"reference_d30v30f5_servo_route_awg24_out_servo_power_injection_splice"},
        },
        "servo_gpio12_signal_lead_upper_j1_conditional": {
            # GPIO12 is J1 pin 18.  With J1 oriented upward, pin 18 is about
            # 16.51 mm from board centre; sign depends on the as-built USB-end
            # direction, so both signs are checked separately below.
            "end": (-16.51, 32.3, -25.07),
            "waypoints": [
                servo_exit,
                (13.0, 0.0, -12.2),
                (13.0, 28.8, -12.2),
                (-16.51, 32.3, -25.07),
            ],
            "intentional": {"reference_esp32_carrier"},
        },
    }
    positive = dict(specs["servo_gpio12_signal_lead_upper_j1_conditional"])
    positive["end"] = (16.51, 32.3, -25.07)
    positive["waypoints"] = [
        servo_exit,
        (13.0, 0.0, -12.2),
        (13.0, 28.8, -12.2),
        (16.51, 32.3, -25.07),
    ]
    specs["servo_gpio12_signal_lead_upper_j1_positive_x_conditional"] = positive
    for name, spec in specs.items():
        path = rounded_polyline(spec["waypoints"], bend_radius)
        mesh = tube_mesh_along_polyline(path, wire_od / 2.0, sections=16)
        routes[name] = {
            "mesh": mesh,
            "points": path,
            "length_mm": round(polyline_length(path), 2),
            "wire_outer_diameter_mm": wire_od,
            "minimum_centerline_bend_radius_mm": bend_radius,
            "intentional": spec["intentional"],
        }

    # The required 220 ohm series resistor is modeled as a conservative inline
    # heat-shrink envelope in the open x=+13 mm channel above the deck.
    resistor_centerline = [(13.0, 8.0, -12.2), (13.0, 28.0, -12.2)]
    resistor = tube_mesh_along_polyline(resistor_centerline, 1.5, sections=16)
    routes["servo_gpio12_220r_inline_envelope"] = {
        "mesh": resistor,
        "points": resistor_centerline,
        "length_mm": round(polyline_length(resistor_centerline), 2),
        "wire_outer_diameter_mm": 3.0,
        "minimum_centerline_bend_radius_mm": 0.0,
        "intentional": set(),
    }
    return routes


def input_volume_analysis():
    xt30 = {"length": 20.1, "width": 10.2, "thickness": 5.6}
    volume = {"x": 8.0, "y": 35.0, "z": 11.0}
    collinear_remaining_y = volume["y"] - xt30["length"]
    stacked_remaining_z = volume["z"] - xt30["thickness"]
    return {
        "reserved_volume_mm": volume,
        "xt30u_mated_pair_public_envelope_mm": xt30,
        "ilf18_public_facts": {
            "total_length_mm": 300.0,
            "wire": "AWG18 / 0.75 sq",
            "fuse_included_a": 5.0,
            "max_current_a": 7.5,
            "body_dimensions": "not published by Marintec or Monotaro",
        },
        "ideal_zero_clearance_packaging_limits": {
            "collinear_with_xt30_along_35mm_y_axis": {
                "max_fuse_body_length_mm": round(collinear_remaining_y, 2),
                "max_fuse_cross_section_mm": [volume["x"], volume["z"]],
                "note": "ignores splice length, wire bend radius, strain relief, and retention",
            },
            "stacked_above_xt30_inside_same_volume": {
                "max_fuse_thickness_mm": round(stacked_remaining_z, 2),
                "max_other_cross_dimension_mm": volume["x"],
                "max_fuse_length_mm": volume["y"],
                "note": "possible only for an unusually thin fuse body; ignores wire exits and retention",
            },
        },
        "verification_result": "not proven: the public XT30 envelope fits, but the decisive ILF-18 body envelope and termination/bend allowances are unpublished; no positive retention is defined",
    }


def main():
    dual = DiffDriveParams(power_carrier_layout=POWER_CARRIER_LAYOUT_DUAL_D30)
    current = DiffDriveParams()
    obstacles = load_obstacles(dual)
    rows = []

    # Re-check the PR #73 reserved input volume itself and the vertically
    # extended empty space that ends at the ToF/deck lower envelope.
    reserved = box_mesh((8.0, 35.0, 11.0), (48.0, 0.5, -32.5))
    rows.extend(collision_rows("reserved_input_volume_pr73", reserved, obstacles))
    extended = box_mesh((8.0, 35.0, 17.0), (48.0, 0.5, -29.5))  # z -38..-21, stops before ToF beams at z -20.5
    rows.extend(collision_rows("vertical_extension_probe_not_a_design", extended, obstacles))

    routes = make_servo_routes()
    route_rows = []
    for name, route in routes.items():
        route_rows.extend(collision_rows(name, route["mesh"], obstacles, intentional=route["intentional"]))

    rows.extend(route_rows)
    failures = [row for row in rows if row["relation"] == "collision" and row["pass"] is not True]
    unknown = [row for row in rows if row["pass"] is None]

    harness = power_wire_harness_plan(dual)
    result = {
        "units": "mm",
        "verification_only": True,
        "overall_status": "battery-side installation is not accepted as implementable; servo-side routing has only a conditional geometric candidate, not an accepted implementation",
        "base_validation_branch": "PR #73 at e7b6e4e, compared against PR #68 and PR #58 requirements",
        "input_connection": input_volume_analysis(),
        "spatial_probes": {
            "reserved_input_volume_pr73": {
                "collision_failure_count": sum(1 for row in rows if row["candidate"] == "reserved_input_volume_pr73" and row["relation"] == "collision" and row["pass"] is not True),
                "shell_clearance_mm": round(shell_clearance(reserved), 3),
            },
            "vertical_extension_probe_not_a_design": {
                "collision_failure_count": sum(1 for row in rows if row["candidate"] == "vertical_extension_probe_not_a_design" and row["relation"] == "collision" and row["pass"] is not True),
                "shell_clearance_mm": round(shell_clearance(extended), 3),
                "meaning": "there is collision-free vertical space above the reserved volume up to the ToF/deck zone; using it would still be a design change and does not solve retention",
            },
        },
        "servo_conditional_route": {
            "status": "one collision-free routing candidate exists only under the stated preconditions; it is not an implemented or strain-relieved design",
            "preconditions": [
                "HS-5065MG cable actually exits within the modeled lower rear region of the +X body end",
                "each AWG28 lead outer diameter is at most 1.2 mm and tolerates 6 mm centerline bends",
                "the ESP32 board is oriented so J1/GPIO12 is on the upper header edge",
                "the 220 ohm series resistor is placed in the modeled inline envelope or an equivalently validated location",
                "servo power splices and the signal/resistor run receive positive strain relief before shell closure",
            ],
            "routes": {
                name: {
                    "length_mm": route["length_mm"],
                    "wire_outer_diameter_mm": route["wire_outer_diameter_mm"],
                    "minimum_centerline_bend_radius_mm": route["minimum_centerline_bend_radius_mm"],
                    "collision_failure_count": sum(1 for row in route_rows if row["candidate"] == name and row["relation"] == "collision" and row["pass"] is not True),
                    "intentional_contact_volume_mm3": {
                        row["obstacle"]: row["intersection_volume_mm3"]
                        for row in route_rows
                        if row["candidate"] == name and row["relation"] == "intentional" and row["intersection_volume_mm3"]
                    },
                    "shell_clearance_mm": round(shell_clearance(route["mesh"]), 3),
                }
                for name, route in routes.items()
            },
            "gpio12_position_note": "GPIO12 is J1 pin 18 in the ESP32-S3-DevKitC-1 header order. The x sign depends on the USB-end orientation; the modeled magnitude is 16.51 mm and both signs remain inside the same carrier-edge access zone.",
            "separation_note": "power leads use the negative-y speaker-side channel and the signal uses the positive-y channel after the short factory pigtail exit region",
        },
        "dual_harness_reference": {
            "id": harness["id"],
            "wire_count": harness["wire_count"],
            "input_service_volume_status": harness["connection_envelopes"]["input_service_volume"]["status"],
        },
        "layout_cross_checks": {
            "pr68_current_power_wire_harness_plan": power_wire_harness_plan(current),
            "pr68_current_has_modeled_power_harness": power_wire_harness_plan(current) is not None,
            "esp32_envelope_mismatch": {
                "inherited_cad_reference_mm": {"size": [62.9, 8.0, 25.4], "center": [0.0, 35.1, -36.5]},
                "pr58_authoritative_reference_mm": {"size": [63.4, 8.0, 25.4], "center": [0.0, 37.64, -36.5]},
                "impact": "the inherited CAD does not model the 2.54 mm direct-solder header gap; this check substitutes the PR #58 envelope, so GPIO access is conditional until the CAD sources are reconciled",
            },
        },
        "power_distribution_gaps": {
            "common_to_pr68_and_pr73": [
                "Keystone 1047 solder-lug orientation, exact pack +/- exit points, series-link routing, and lug strain relief are not fixed in CAD",
                "the AWG18 XT30 robot-side bus feed and branch to DRV8833/logic regulator are not modeled; the PR #73 AWG24 wires cannot be accepted as the main XT30-to-power-carrier feed required by PR #58",
                "no positive retention or vibration validation exists for the ILF fuse, XT30 pair, splices, or excess/shortened harness wire",
                "XT30U-M/F gender assignment to pack and robot sides is not fixed in the design documents",
                "ILF-18 is 300 mm overall, but cut lengths, splice locations, and heat-shrink/strain-relief geometry are not defined",
                "GPIO12 physical orientation is not fixed, and no controlled wire access path into the 2.54 mm ESP32 header gap is defined",
                "the 220 ohm servo-signal series resistor has no controlled placement or strain relief",
            ],
            "pr73_dual_d30_specific": [
                "the input service volume is only an empty-space reservation; public dimensions are insufficient to accept the ILF-18 plus XT30U installation inside it",
                "the modeled AWG24 input pair ends in the service volume, but the battery-side mating half of the connection is absent",
            ],
            "pr68_current_5v_6v_specific": [
                "no servo power-injection splice envelopes or end-to-end servo lead routes are modeled at all",
                "no battery input service volume is modeled at all",
            ],
        },
        "collision_rows": rows,
        "collision_failure_count": len(failures),
        "unknown_collision_count": len(unknown),
        "measured_acceptance_conditions": [
            "measure the ILF-18 body maximum length and x/z cross-section including caps and strain relief; inside the unchanged PR #73 volume it must satisfy either body length <=14.9 mm with cross-section <=8x11 mm or thickness <=5.4 mm with other cross dimension <=8 mm, before adding splice, bend, tolerance, and retention allowances",
            "measure actual AWG18 and AWG28 insulation outer diameters and minimum bend radii; the conditional servo route assumes <=1.2 mm AWG28 leads and >=6 mm centerline bend radius",
            "measure Keystone 1047 solder-lug positions after choosing holder orientation, then verify series-link and pack-exit wire paths against the printed tray",
            "measure the actual ESP32 header orientation and confirm GPIO12/J1 is on the upper edge in the assembled carrier",
            "measure combined motor, servo, logic, and audio start/stall current to confirm the 5 A fuse is a protective choice rather than a nuisance-trip point",
        ],
    }

    (OUT / "battery_xt30_servo_wiring_check.json").write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({
        "collision_failures": len(failures),
        "unknown_collisions": len(unknown),
        "reserved_input_volume_shell_clearance_mm": result["spatial_probes"]["reserved_input_volume_pr73"]["shell_clearance_mm"],
        "servo_route_lengths_mm": {name: route["length_mm"] for name, route in routes.items()},
        "output": str(OUT / "battery_xt30_servo_wiring_check.json"),
    }, indent=2, ensure_ascii=False))
    return 1 if failures or unknown else 0


if __name__ == "__main__":
    sys.exit(main())
