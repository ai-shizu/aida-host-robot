#!/usr/bin/env python3
"""Independent battery-side ILF-18/XT30U installation verification.

Verification artifact only: no design adoption, purchase, machining, printing,
or servo-route exploration.  Units are mm in the sphere-centred AIDA frame.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import trimesh
from generate_diff_drive_unit import (
    POWER_CARRIER_LAYOUT_DUAL_D30,
    DiffDriveParams,
    make_diff_reference_meshes,
    power_wire_harness_plan,
)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "battery_xt30_installation"
OUT.mkdir(parents=True, exist_ok=True)

NONZERO_MESH_NOISE_LIMIT_MM3 = 1e-3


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
        "reference_frame",
    )
    for name, mesh in make_diff_reference_meshes(p):
        harness_wire = "route_awg24" in name and "power_injection_splice" not in name
        if name.startswith(keep_prefixes) and not harness_wire and "kapton" not in name and "input_power_service" not in name:
            item = mesh.copy()
            item.process()
            obstacles[name] = item

    # PR #58 is the authoritative electrical layout for the Waveshare N16R8;
    # substitute it for the older adjacent envelope inherited by the CAD.
    esp32 = trimesh.creation.box((63.4, 8.0, 25.4))
    esp32.apply_translation((0.0, 37.64, -36.5))
    obstacles["reference_esp32_s3_devkitc"] = esp32
    return obstacles


def collision_rows(candidate_name, mesh, obstacles):
    rows = []
    for obstacle_name, obstacle in obstacles.items():
        volume = collision_volume(mesh, obstacle)
        if volume is None:
            status = "unknown_boolean_failure"
            passes = None
        elif volume == 0.0:
            status = "no_boolean_intersection_in_nominal_mesh"
            passes = True
        elif volume < NONZERO_MESH_NOISE_LIMIT_MM3:
            status = "nonzero_intersection_below_mesh_noise_limit"
            passes = False
        else:
            status = "nonzero_intersection"
            passes = False
        rows.append(
            {
                "candidate": candidate_name,
                "obstacle": obstacle_name,
                "intersection_volume_mm3": None if volume is None else round(volume, 6),
                "status": status,
                "pass": passes,
            }
        )
    return rows


def input_volume_analysis():
    xt30 = {"length": 20.1, "width": 10.2, "thickness": 5.6}
    volume = {"x": 8.0, "y": 35.0, "z": 11.0}
    collinear_remaining_y = volume["y"] - xt30["length"]
    # The only zero-clearance XT30 orientation that fits the 8 mm x dimension
    # puts its 5.6 mm thickness across x and therefore its 10.2 mm width across z.
    xt30_z_occupancy = xt30["width"]
    stacked_remaining_z = volume["z"] - xt30_z_occupancy
    side_by_side_remaining_x = volume["x"] - xt30["thickness"]
    return {
        "reserved_volume_mm": volume,
        "xt30u_mated_pair_envelope_mm": xt30,
        "xt30u_envelope_note": "20.1 mm mated length is the PR #73 design value; individual public housings are M 13.7 x 5.6 x 10.2 and F 12.4 x 5.6 x 10.2",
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
                "note": "ignores splice length, wire bend radius, strain relief, tolerance, and retention",
            },
            "stacked_above_xt30_inside_same_volume": {
                "max_fuse_thickness_mm": round(stacked_remaining_z, 2),
                "max_other_cross_dimension_mm": volume["x"],
                "max_fuse_length_mm": volume["y"],
                "note": "uses the only XT30 orientation that fits x=8 mm; ignores wire exits and retention",
            },
            "side_by_side_in_x_inside_same_volume": {
                "max_fuse_thickness_mm": round(side_by_side_remaining_x, 2),
                "note": "the XT30 thickness already occupies 5.6 of the 8 mm x width; this is not a useful implementation allowance by itself",
            },
        },
        "verification_result": "not implementable as specified: the public XT30 envelope can be oriented in the empty volume, but the decisive ILF-18 body envelope and termination/bend/retention allowances are unpublished or absent",
    }


def main():
    dual = DiffDriveParams(power_carrier_layout=POWER_CARRIER_LAYOUT_DUAL_D30)
    current = DiffDriveParams()
    harness = power_wire_harness_plan(dual)
    obstacles = load_obstacles(dual)

    probes = {
        "reserved_input_volume_pr73": {
            "mesh": box_mesh((8.0, 35.0, 11.0), (48.0, 0.5, -32.5)),
            "size_mm": [8.0, 35.0, 11.0],
            "center_mm": [48.0, 0.5, -32.5],
            "meaning": "PR #73 reserved empty input-service volume",
        },
        "vertical_extension_probe_not_a_design": {
            "mesh": box_mesh((8.0, 35.0, 17.0), (48.0, 0.5, -29.5)),
            "size_mm": [8.0, 35.0, 17.0],
            "center_mm": [48.0, 0.5, -29.5],
            "meaning": "collision probe only; use would be a design change and does not provide retention",
        },
    }

    rows = []
    for probe_name, probe in probes.items():
        rows.extend(collision_rows(probe_name, probe["mesh"], obstacles))

    failures = [row for row in rows if row["pass"] is False]
    unknown = [row for row in rows if row["pass"] is None]
    probe_results = {}
    for probe_name, probe in probes.items():
        probe_rows = [row for row in rows if row["candidate"] == probe_name]
        probe_results[probe_name] = {
            "size_mm": probe["size_mm"],
            "center_mm": probe["center_mm"],
            "meaning": probe["meaning"],
            "nonzero_intersection_count": sum(1 for row in probe_rows if row["status"] == "nonzero_intersection"),
            "nonzero_below_mesh_noise_limit_count": sum(1 for row in probe_rows if row["status"] == "nonzero_intersection_below_mesh_noise_limit"),
            "unknown_boolean_count": sum(1 for row in probe_rows if row["status"] == "unknown_boolean_failure"),
            "shell_clearance_mm": round(shell_clearance(probe["mesh"]), 3),
            "claim_limit": "a zero boolean intersection is only absence of overlap in the tessellated nominal model, not proof of physical clearance or installability",
        }

    result = {
        "units": "mm",
        "verification_only": True,
        "overall_status": "battery-side installation is not accepted as implementable in the unchanged PR #73 input volume",
        "base_validation_branch": "PR #73 at e7b6e4e, compared against PR #68 and PR #58 requirements",
        "mesh_boolean_classification": {
            "nonzero_mesh_noise_limit_mm3": NONZERO_MESH_NOISE_LIMIT_MM3,
            "rule": "volumes below the limit are reported as nonzero mesh-scale intersections, never as collision-free; zero boolean volume is reported only as no detected overlap in the nominal mesh",
        },
        "input_connection": input_volume_analysis(),
        "spatial_probes": probe_results,
        "layout_cross_checks": {
            "dual_harness_reference": {
                "id": harness["id"],
                "wire_count": harness["wire_count"],
                "input_service_volume_status": harness["connection_envelopes"]["input_service_volume"]["status"],
            },
            "pr68_current_has_modeled_power_harness": power_wire_harness_plan(current) is not None,
        },
        "servo_scope_boundary": {
            "status": "servo power/signal routing beyond the splices is outside this ticket and is checked by the separate servo-routing owner",
            "correction_to_initial_pr_revision": "the initial revision of this verification incorrectly presented a speculative servo route as collision-free; that claim is withdrawn",
            "cross_check_discrepancies_noticed": [
                "the other owner reported OUT/upper-frame overlap up to 0.00025 mm3; that is nonzero even though below this script's former 0.001 mm3 pass threshold",
                "the other owner reported only about 0.1 mm nominal clearance to the M3 frame screw, so absence of a boolean overlap would not mean installable clearance",
                "the other owner reported about 0.004 mm3 +x signal/carrier-end overlap versus 0.003 mm3 here; both are the same mesh-scale order and neither proves physical contact or clearance without tolerance analysis",
                "the other owner's final report gives the reference 3 mm diameter x 20 mm 220 ohm envelope only 0.700 mm centerline distance from the +y M3 screw, about 0.8 mm radial interference",
            ],
        },
        "power_distribution_gaps": {
            "common_to_pr68_and_pr73": [
                "Keystone 1047 solder-lug orientation, exact pack +/- exit points, series-link routing, and lug strain relief are not fixed in CAD",
                "the AWG18 XT30 robot-side bus feed and branch to DRV8833/logic regulator are not modeled; the PR #73 AWG24 wires cannot be accepted as the main XT30-to-power-carrier feed required by PR #58",
                "no positive retention or vibration validation exists for the ILF fuse, XT30 pair, splices, or excess/shortened harness wire",
                "XT30U-M/F gender assignment to pack and robot sides is not fixed in the design documents",
                "ILF-18 is 300 mm overall, but cut lengths, splice locations, and heat-shrink/strain-relief geometry are not defined",
                "combined motor, servo, logic, and audio start/stall current has not been compared with the 5 A fuse time-current behavior",
            ],
            "pr73_dual_d30_specific": [
                "the input service volume is only an empty-space reservation; public dimensions are insufficient to accept the ILF-18 plus XT30U installation inside it",
                "the modeled AWG24 input pair ends in the service volume, but the battery-side mating half of the connection is absent",
            ],
            "pr68_current_5v_6v_specific": [
                "no battery input service volume is modeled at all",
                "no end-to-end fused XT30 battery-input implementation is modeled at all",
            ],
        },
        "measured_acceptance_conditions": [
            "measure the ILF-18 body maximum length and x/z cross-section including caps and strain relief; inside the unchanged PR #73 volume it must satisfy either body length <=14.9 mm with cross-section <=8x11 mm, stacked thickness <=0.8 mm, or side-by-side thickness <=2.4 mm before adding splice, bend, tolerance, and retention allowances",
            "measure actual AWG18 insulation outer diameter, minimum bend radius, strip length, solder overlap, and heat-shrink length for both ILF leads and XT30 cups",
            "measure Keystone 1047 solder-lug positions after choosing holder orientation, then verify series-link and pack-exit wire paths against the printed tray",
            "measure combined motor, servo, logic, and audio start/stall current and compare it with the 5 A fuse time-current curve",
            "measure closed-shell vibration retention and contact resistance for the fuse, XT30 pair, splices, and wire bundle",
        ],
        "collision_rows": rows,
        "collision_or_meshscale_failure_count": len(failures),
        "unknown_collision_count": len(unknown),
    }

    output = OUT / "battery_xt30_installation_check.json"
    output.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(
        json.dumps(
            {
                "overall_status": result["overall_status"],
                "collision_or_meshscale_failures": len(failures),
                "unknown_collisions": len(unknown),
                "spatial_probes": probe_results,
                "output": str(output),
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 1 if failures or unknown else 0


if __name__ == "__main__":
    sys.exit(main())
