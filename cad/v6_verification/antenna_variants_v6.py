#!/usr/bin/env python3
"""Compare antenna mast finish/implementation variants without changing the v6 design.

A is the current white PLA tube, B is the same tube in silver PLA, and C is a
short printed plug with an exposed 1 mm brass rod.  C keeps the same overall
mast tip height: 4.5 mm of the 35.5 mm brass rod is glued inside the plug and
31 mm is exposed, matching the electrical length of the present wire monopole.
"""

import json
import math
import sys
from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "cad"))
sys.path.insert(0, str(ROOT / "cad" / "v6_verification"))

import generate_head_parts as head_cad  # noqa: E402
import render_v6_views as rv  # noqa: E402

DOCS_V6 = ROOT / "docs" / "assets" / "v6"
OUT_JSON = ROOT / "cad" / "v6_verification" / "antenna_variants_v6.json"
OUT_MD = ROOT / "docs" / "antenna_variants_2026-12-31.md"

PLA_DENSITY_G_MM3 = 1.24e-3
BRASS_DENSITY_G_MM3 = 8.50e-3
GRAVITY = 9.81
DROP_HEIGHT_M = 0.75
STOP_M = {"wood": 0.0020, "concrete": 0.0010}
BRASS_YIELD_RANGE_MPA = (100.0, 200.0)
PLA_YIELD_MPA = 50.0


def annulus_mass_center(outer_r, inner_r, length, z0, density):
    volume = math.pi * (outer_r * outer_r - inner_r * inner_r) * length
    return {
        "mass_g": volume * density,
        "center_mm": [10.0, 14.0, z0 + length / 2.0],
        "volume_mm3": volume,
    }


def rod_mass_center(diameter_mm, length_mm, z0, density):
    r = diameter_mm / 2.0
    volume = math.pi * r * r * length_mm
    return {
        "mass_g": volume * density,
        "center_mm": [10.0, 14.0, z0 + length_mm / 2.0],
        "volume_mm3": volume,
    }


def combine_masses(parts):
    mass = sum(p["mass_g"] for p in parts)
    center = np.zeros(3)
    for p in parts:
        center += p["mass_g"] * np.array(p["center_mm"])
    return mass, (center / mass).tolist()


def replace_mast_in_conservative_case(replacement_parts):
    data = json.loads((ROOT / "cad" / "v6_verification" / "head_inertia_v6.json").read_text())
    components = data["conservative"]["components"]
    total_mass = 0.0
    moment = np.zeros(3)
    mast = None
    for c in components:
        m = float(c["mass_g"])
        if c["name"] == "aida_head_antenna_mast":
            mast = c
            continue
        total_mass += m
        moment += m * np.array(c["center_mm"])
    if mast is None:
        raise RuntimeError("baseline antenna mast component not found")
    for p in replacement_parts:
        total_mass += p["mass_g"]
        moment += p["mass_g"] * np.array(p["center_mm"])
    return {
        "mass_g": total_mass,
        "com_mm": (moment / total_mass).tolist(),
        "mast_component_mass_g": sum(p["mass_g"] for p in replacement_parts),
        "mast_component_com_mm": combine_masses(replacement_parts)[1],
        "baseline_mast_mass_g": float(mast["mass_g"]),
        "mass_pass": total_mass <= 68.5,
        "com_pass": (moment / total_mass).tolist()[2] <= 14.2,
    }


def cylinder_mesh(radius, height, z0, sections=96):
    mesh = trimesh.creation.cylinder(radius=radius, height=height, sections=sections)
    mesh.apply_translation((10.0, 14.0, z0 + height / 2.0))
    return mesh


def lateral_self_inertia_bending(kind, diameter_mm, length_mm, density_g_mm3, inner_diameter_mm=0.0):
    """Worst-case lateral cantilever stress under uniform impact deceleration.

    This intentionally simple comparison uses only the mast/rod's own mass as a
    distributed lateral load.  It ignores contact loads, print-layer strength,
    adhesive stress concentration, and orientation probabilities.
    """
    r = diameter_mm / 2000.0  # m
    ri = inner_diameter_mm / 2000.0
    length_m = length_mm / 1000.0
    density_kg_m3 = density_g_mm3 * 1.0e6
    area = math.pi * (r * r - ri * ri)
    inertia = math.pi * (r**4 - ri**4) / 4.0
    result = {}
    for surface, stop_m in STOP_M.items():
        accel = 2.0 * GRAVITY * DROP_HEIGHT_M / stop_m
        distributed_n_m = density_kg_m3 * area * accel
        moment_n_m = distributed_n_m * length_m * length_m / 2.0
        stress_mpa = moment_n_m * r / inertia / 1.0e6
        result[surface] = {
            "impact_deceleration_m_s2": accel,
            "max_bending_stress_mpa": stress_mpa,
            "bending_moment_n_mm": moment_n_m * 1000.0,
        }
    return result


def variant_geometry():
    antenna = head_cad.antenna_socket_geometry()
    bore_bottom = antenna["bore_bottom_z"]
    socket_top = antenna["socket_top_z"]
    mast_top = antenna["mast_top_z"]
    plug_len = head_cad.P.antenna_plug_depth_mm
    exposed_len = mast_top - socket_top
    rod_len = mast_top - bore_bottom
    printed_plug = annulus_mass_center(2.85 / 2.0, 1.2 / 2.0, plug_len, bore_bottom, PLA_DENSITY_G_MM3)
    brass_1 = rod_mass_center(1.0, rod_len, bore_bottom, BRASS_DENSITY_G_MM3)
    brass_15 = rod_mass_center(1.5, rod_len, bore_bottom, BRASS_DENSITY_G_MM3)
    return {
        "antenna": antenna,
        "exposed_len_mm": exposed_len,
        "rod_len_mm": rod_len,
        "printed_plug": printed_plug,
        "brass_1": brass_1,
        "brass_15": brass_15,
    }


def make_render_meshes():
    meshes = rv.load_meshes()
    geom = variant_geometry()
    antenna = geom["antenna"]
    plug = cylinder_mesh(2.85 / 2.0, head_cad.P.antenna_plug_depth_mm, antenna["bore_bottom_z"])
    rod = cylinder_mesh(0.5, geom["rod_len_mm"], antenna["bore_bottom_z"])
    return meshes, {"plug": plug, "rod": rod}, geom


def render_variants():
    DOCS_V6.mkdir(parents=True, exist_ok=True)
    meshes, c_parts, _geom = make_render_meshes()
    exterior = ["core", "cover", "shell_front", "shell_rear", "mast"]
    variants = {
        "A": {"meshes": meshes, "kinds": exterior, "colors": {"mast": "#d8d8d2"}},
        "B": {"meshes": meshes, "kinds": exterior, "colors": {"mast": "#bec5ca"}},
        "C": {"meshes": dict(meshes, mast=trimesh.util.concatenate([c_parts["plug"], c_parts["rod"]])),
              "kinds": exterior, "colors": {"mast": "#b58a35"}},
    }
    for key, spec in variants.items():
        rv.render(spec["meshes"], DOCS_V6 / f"antenna_{key}_iso.png", 24, -58,
                  (-42, 42), (-48, 28), (-6, 91), spec["kinds"], spec["colors"])
        rv.render(spec["meshes"], DOCS_V6 / f"antenna_{key}_closeup.png", 18, -64,
                  (-2, 24), (2, 28), (40, 90), spec["kinds"], spec["colors"])


def main():
    geom = variant_geometry()
    # Recompute the unchanged A/B case by retaining the original mast exactly.
    inertia = json.loads((ROOT / "cad" / "v6_verification" / "head_inertia_v6.json").read_text())
    baseline_mass = inertia["conservative"]["mass_g"]
    baseline_com = inertia["conservative"]["com_mm"]
    current_mast_mass = next(c for c in inertia["conservative"]["components"] if c["name"] == "aida_head_antenna_mast")["mass_g"]

    c_parts = [geom["printed_plug"], geom["brass_1"]]
    c_case = replace_mast_in_conservative_case(c_parts)
    c15_parts = [geom["printed_plug"], geom["brass_15"]]
    c15_case = replace_mast_in_conservative_case(c15_parts)

    tube_bending = lateral_self_inertia_bending("tube", 3.8, geom["exposed_len_mm"], PLA_DENSITY_G_MM3, inner_diameter_mm=2.0)
    brass1_bending = lateral_self_inertia_bending("brass", 1.0, geom["exposed_len_mm"], BRASS_DENSITY_G_MM3)
    brass15_bending = lateral_self_inertia_bending("brass", 1.5, geom["exposed_len_mm"], BRASS_DENSITY_G_MM3)

    def tube_entry(key, label, color):
        return {
            "key": key,
            "label": label,
            "color": color,
            "mast_component_mass_g": current_mast_mass,
            "conservative_mass_g": baseline_mass,
            "conservative_com_mm": baseline_com,
            "mass_pass": baseline_mass <= 68.5,
            "com_pass": baseline_com[2] <= 14.2,
            "bending_model": "printed tube self-inertia, worst-case lateral cantilever",
            "bending": tube_bending,
            "yield_reference_mpa": PLA_YIELD_MPA,
            "yield_margin_wood": PLA_YIELD_MPA / tube_bending["wood"]["max_bending_stress_mpa"],
            "yield_margin_concrete": PLA_YIELD_MPA / tube_bending["concrete"]["max_bending_stress_mpa"],
            "permanent_bend_assessment": "low in this simplified self-inertia model; brittle layer/root failure remains a separate print-quality risk",
        }

    def brass_entry(case, diameter, bending):
        entry = {
            "key": "C" if diameter == 1.0 else "C-ref-1.5",
            "label": f"exposed brass rod Ø{diameter:g} mm",
            "color": "brass",
            "mast_component_mass_g": case["mast_component_mass_g"],
            "conservative_mass_g": case["mass_g"],
            "conservative_com_mm": case["com_mm"],
            "mass_pass": case["mass_pass"],
            "com_pass": case["com_pass"],
            "bending_model": "solid brass rod self-inertia, worst-case lateral cantilever",
            "bending": bending,
            "yield_reference_mpa": list(BRASS_YIELD_RANGE_MPA),
            "yield_margin_wood": [BRASS_YIELD_RANGE_MPA[0] / bending["wood"]["max_bending_stress_mpa"], BRASS_YIELD_RANGE_MPA[1] / bending["wood"]["max_bending_stress_mpa"]],
            "yield_margin_concrete": [BRASS_YIELD_RANGE_MPA[0] / bending["concrete"]["max_bending_stress_mpa"], BRASS_YIELD_RANGE_MPA[1] / bending["concrete"]["max_bending_stress_mpa"]],
            "permanent_bend_assessment": "likely on wood and concrete for Ø1.0 mm" if diameter == 1.0 else "borderline on wood and likely on concrete, depending strongly on brass alloy temper",
        }
        if diameter != 1.0:
            entry["render_refs"] = "`antenna_C_iso.png`, `antenna_C_closeup.png` (Ø1.0 mm render; Ø1.5 mm is a numerical reference)"
        return entry

    rows = [
        tube_entry("A", "current white PLA tube", "white"),
        tube_entry("B", "silver PLA tube", "silver"),
        brass_entry(c_case, 1.0, brass1_bending),
        brass_entry(c15_case, 1.5, brass15_bending),
    ]
    payload = {
        "schema": "aida_v6_antenna_variants/v1",
        "assumptions": {
            "drop_height_m": DROP_HEIGHT_M,
            "stop_distance_m": STOP_M,
            "pla_density_g_mm3": PLA_DENSITY_G_MM3,
            "brass_density_g_mm3": BRASS_DENSITY_G_MM3,
            "brass_yield_range_mpa": list(BRASS_YIELD_RANGE_MPA),
            "brass_rod_total_length_mm": geom["rod_len_mm"],
            "brass_rod_embedded_length_mm": head_cad.P.antenna_plug_depth_mm,
            "brass_rod_exposed_length_mm": geom["exposed_len_mm"],
            "overall_tip_height_unchanged": True,
            "mass_case": "conservative model; unchanged parts use exact STL density 1.24 g/cm3",
        },
        "variants": rows,
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2) + "\n")

    lines = [
        "# AIDA v6.1 antenna mast variants",
        "",
        "Comparison only; the committed CAD design is unchanged. The C brass rod keeps the same overall tip height: 4.5 mm embedded in the shortened printed plug and 31.0 mm exposed.",
        "",
        "| variant | render | conservative mass (g) | conservative CoG z (mm) | mass/CoG | simple bending result | assessment |",
        "|---|---|---:|---:|---|---|---|",
    ]
    for row in rows:
        b = row["bending"]
        if isinstance(row["yield_margin_wood"], list):
            bend = f"Ø rod stress {b['wood']['max_bending_stress_mpa']:.1f}/{b['concrete']['max_bending_stress_mpa']:.1f} MPa (wood/concrete); brass yield 100–200 MPa assumed"
        else:
            bend = f"tube stress {b['wood']['max_bending_stress_mpa']:.1f}/{b['concrete']['max_bending_stress_mpa']:.1f} MPa (wood/concrete); PLA yield reference 50 MPa"
        passfail = "PASS" if row["mass_pass"] and row["com_pass"] else "FAIL"
        render_refs = row.get(
            "render_refs",
            "`antenna_{}_iso.png`, `antenna_{}_closeup.png`".format(row["key"], row["key"]),
        )
        lines.append(
            f"| {row['key']}: {row['label']} | {render_refs} | {row['conservative_mass_g']:.3f} | {row['conservative_com_mm'][2]:.3f} | {passfail} | {bend} | {row['permanent_bend_assessment']} |"
        )
    lines += [
        "",
        "The bending estimate is a worst-case lateral cantilever self-inertia calculation at the same 0.75 m drop energy/stopping distances used by the v6 drop screening. It is comparative only: it excludes shell contact, adhesive stress concentration, layer orientation, impact angle probability, and alloy-specific temper.",
        "",
        "RF notes are limited to facts relevant to the comparison: PLA is not an RF shield, so the present plastic tube does not shield the enclosed wire; a continuous metal tube around the wire would shield/detune it; the exposed brass rod in C is itself the radiator. Detailed resonance/impedance depends on the radio, ground geometry, dielectric loading, and installation length, so no RF performance number is claimed here. In the C model the brass rod is continuous into a glued 4.5 mm internal plug; the visible plug segment is hidden inside the existing socket in the render.",
        "",
        "The separate small hole visible in the dome closeup is the microphone acoustic port, not a misaligned antenna hole. The mast tube, mast bore, plug, socket bore, and coax channel share the antenna centreline in the exported STLs.",
        "",
        "Conclusion: A and B are mechanically identical; B is cosmetic-only. C/Ø1.0 mm is not recommended for drop robustness despite slightly lower mass. A Ø1.5 mm brass reference is mechanically better but still worse than the printed tube in this simple screen.",
    ]
    OUT_MD.write_text("\n".join(lines) + "\n")
    render_variants()
    print(json.dumps({"wrote": [str(OUT_JSON), str(OUT_MD)], "variants": [{k: r[k] for k in ("key", "conservative_mass_g")} for r in rows]}, indent=2))


if __name__ == "__main__":
    main()
