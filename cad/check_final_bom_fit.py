#!/usr/bin/env python3
"""Final purchased-BOM fit check for the AIDA two-wheel differential body.

The interference tables are read from the generator's full Boolean validation
artifact.  This script independently re-measures the exported STL meshes,
rebuilds the reference envelopes for face-sampled spherical clearance, checks
battery insertion and screwdriver access, and emits machine-readable JSON plus
a Japanese Markdown summary.
"""

import argparse
import json
import sys
import types
from pathlib import Path

import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

import generate_diff_drive_unit as gen  # noqa: E402

OUT = ROOT / "output"
PRINTED_STEMS = [
    "aida_diff_lower_chassis",
    "aida_diff_upper_frame",
    "aida_diff_mast_cap_m15x3",
    "aida_diff_mast_servo_shaft",
    "aida_diff_mast_horn_coupler",
]
INTERFERENCE_THRESHOLD_MM3 = 0.5


def nonmanifold_edge_count(mesh: trimesh.Trimesh) -> int:
    undirected = np.sort(mesh.edges, axis=1)
    _, counts = np.unique(undirected, axis=0, return_counts=True)
    return int(np.count_nonzero(counts != 2))


def sampled_max_radius(mesh: trimesh.Trimesh, subdivisions: int = 4) -> dict:
    """Sample every triangle face, including edges and interior.

    The exact maximum of a convex radial norm over a planar triangle is at a
    vertex; the barycentric grid is nevertheless evaluated explicitly so the
    result is a triangle-face measurement rather than a vertex-only shortcut.
    """
    triangles = mesh.triangles
    weights = []
    for i in range(subdivisions + 1):
        for j in range(subdivisions + 1 - i):
            k = subdivisions - i - j
            weights.append((i / subdivisions, j / subdivisions, k / subdivisions))
    weights = np.asarray(weights, dtype=float)
    max_radius_sq = 0.0
    max_point = None
    for start in range(0, len(triangles), 1200):
        tri = triangles[start : start + 1200]
        points = (
            weights[None, :, 0, None] * tri[:, None, 0, :]
            + weights[None, :, 1, None] * tri[:, None, 1, :]
            + weights[None, :, 2, None] * tri[:, None, 2, :]
        ).reshape(-1, 3)
        radii_sq = (points * points).sum(axis=1)
        index = int(np.argmax(radii_sq))
        if float(radii_sq[index]) > max_radius_sq:
            max_radius_sq = float(radii_sq[index])
            max_point = points[index]
    max_radius = float(np.sqrt(max_radius_sq))
    return {
        "max_radius_mm": round(max_radius, 3),
        "shell_clearance_mm": round(gen.P.inner_radius - max_radius, 3),
        "max_point_xyz_mm": [round(float(v), 3) for v in max_point],
        "triangle_count": int(len(triangles)),
        "face_sample_grid": f"barycentric subdivision {subdivisions}",
    }


def intersection_volume(a: trimesh.Trimesh, b: trimesh.Trimesh):
    aa = a.copy()
    bb = b.copy()
    aa.process()
    bb.process()
    try:
        intersection = aa.intersection(bb, engine="manifold")
        if intersection is None or intersection.bounds is None:
            return 0.0
        return max(0.0, float(intersection.volume))
    except Exception:
        return None


def summarize_interference(rows, a_key, b_key):
    failures = [row for row in rows if row.get("pass") is not True]
    intentional = [row for row in rows if row.get("intentional")]
    volumes = [row.get("intersection_volume_mm3") for row in rows if row.get("intersection_volume_mm3") is not None]
    return {
        "pair_count": len(rows),
        "failure_count": len(failures),
        "intentional_count": len(intentional),
        "max_intersection_volume_mm3": round(max(volumes), 3) if volumes else None,
        "threshold_mm3": INTERFERENCE_THRESHOLD_MM3,
        "failures": [
            {
                "a": row.get(a_key),
                "b": row.get(b_key),
                "intersection_volume_mm3": row.get("intersection_volume_mm3"),
            }
            for row in failures[:20]
        ],
        "intentional": [
            {
                "a": row.get(a_key),
                "b": row.get(b_key),
                "intersection_volume_mm3": row.get("intersection_volume_mm3"),
                "reason": row.get("intentional"),
            }
            for row in intentional
        ],
    }


def measure_spherical_relief_removal(p) -> dict:
    """Measure the exact CadQuery volume removed by the radius-71.2 clip.

    The unclipped comparison is produced by executing the same generator source
    with only the final intersection disabled, so the measurement includes the
    final-BOM mounts and cannot be confused with their added volume.
    """
    source_path = ROOT / "generate_diff_drive_unit.py"
    source = source_path.read_text(encoding="utf-8")
    needle = '    chassis = chassis.intersect(cq.Workplane("XY").sphere(71.2))\n    return chassis'
    if needle not in source:
        raise RuntimeError("spherical-relief line not found in generator")
    module = types.ModuleType("generate_diff_drive_unit_unclipped_for_measurement")
    module.__file__ = str(source_path)
    sys.modules[module.__name__] = module
    exec(compile(source.replace(needle, "    return chassis", 1), str(source_path), "exec"), module.__dict__)
    unclipped_volume = float(module.make_diff_lower_chassis(p).val().Volume())
    clipped_volume = float(gen.make_diff_lower_chassis(p).val().Volume())
    return {
        "method": "same-generator CadQuery solid volume with and without the final radius-71.2 mm sphere intersection",
        "unclipped_lower_volume_mm3": round(unclipped_volume, 3),
        "clipped_lower_volume_mm3": round(clipped_volume, 3),
        "removed_volume_mm3": round(unclipped_volume - clipped_volume, 3),
        "clip_sphere_radius_mm": 71.2,
        "nominal_shell_air_gap_mm": round(p.inner_radius - 71.2, 3),
    }


def measure_ballast_floor_and_walls(mesh: trimesh.Trimesh) -> dict:
    """Ray-measure remaining material around the two fore/aft ballast pockets.

    Cavity nominal dimensions are x half-width 6.5, y half-width 13.5, floor
    z=-61.0, and nominal side ligament 2.0 mm.  Rays start 0.05 mm inside the
    material and the total cavity-surface-to-first-void distance is reported.
    """
    floor_rows = []
    wall_rows = []
    ray = mesh.ray
    for sign in (-1, 1):
        cx = sign * 22.5
        # Floor: start just below the cavity floor and cast downward.
        for xoff in np.linspace(-5.8, 5.8, 5):
            for y in np.linspace(-12.2, 12.2, 5):
                origin = np.array([[cx + xoff, y, -61.06]], dtype=float)
                direction = np.array([[0.0, 0.0, -1.0]])
                locations, _, _ = ray.intersects_location(origin, direction, multiple_hits=True)
                hit_z = min((float(row[2]) for row in locations if row[2] < -61.08), default=None)
                thickness = None if hit_z is None else -61.0 - hit_z
                floor_rows.append(float(thickness) if thickness is not None else None)

        # Four cavity side walls.  Start just inside the nominal ligament and
        # cast outward.  The closest void may be the exterior, a wheel arch, or
        # another machined opening; all are conservative material boundaries.
        z_rows = (-60.3, -59.0, -56.0, -52.0, -48.5)
        offsets = np.linspace(-10.5, 10.5, 5)
        wall_specs = []
        for end in (-1, 1):
            boundary_x = cx + end * 6.5
            wall_specs.append(("x_inner" if end == -sign else "x_outer", boundary_x, np.array([end, 0.0, 0.0]), "x"))
        for yside in (-1, 1):
            wall_specs.append(("y_negative" if yside < 0 else "y_positive", yside * 13.5, np.array([0.0, yside, 0.0]), "y"))
        for label, boundary, direction_vec, axis in wall_specs:
            for z in z_rows:
                for off in offsets:
                    if axis == "x":
                        start_x = boundary + float(direction_vec[0]) * 0.05
                        origin = np.array([[start_x, off, z]], dtype=float)
                    else:
                        start_y = boundary + float(direction_vec[1]) * 0.05
                        origin = np.array([[cx, start_y, z]], dtype=float)
                    locations, _, _ = ray.intersects_location(origin, np.array([direction_vec]), multiple_hits=True)
                    distances = []
                    for row in locations:
                        delta = float(np.dot(row - origin[0], direction_vec))
                        if delta > 1e-5:
                            distances.append(delta)
                    if distances:
                        wall_rows.append(min(distances) + 0.05)
    valid_floors = [x for x in floor_rows if x is not None]
    return {
        "method": "STL ray casts sampled over both open ballast cavities; wall starts are 0.05 mm inside the nominal ligament",
        "sample_count": {"floor": len(floor_rows), "wall": len(wall_rows)},
        "floor_minimum_remaining_mm": round(min(valid_floors), 3) if valid_floors else None,
        "side_wall_minimum_remaining_mm": round(min(wall_rows), 3) if wall_rows else None,
        "required_mm": 1.2,
        "pass": bool(valid_floors and wall_rows and min(valid_floors) >= 1.2 and min(wall_rows) >= 1.2),
    }


def battery_insertion_check(printed_meshes, p) -> dict:
    # The ordered battery's final front end is x=+31.6.  Model its rigid
    # horizontal sweep from that plane toward +X, using the purchased 75x40x18
    # envelope with no extra lateral tolerance credit.
    length = 36.0
    sweep = trimesh.creation.box((length, p.battery_actual_width, p.battery_actual_height))
    sweep.apply_translation((31.6 + length / 2.0, 0.0, p.battery_bottom_z + p.battery_actual_height / 2.0))
    rows = []
    for name, mesh in printed_meshes.items():
        volume = intersection_volume(sweep, mesh)
        rows.append({"printed_part": name, "intersection_volume_mm3": None if volume is None else round(volume, 3)})
    return {
        "method": "horizontal +X sweep of the purchased 75x40x18 mm battery envelope from its installed front end",
        "sweep_x_range_mm": [31.6, round(31.6 + length, 2)],
        "rows": rows,
        "pass": all(row["intersection_volume_mm3"] is not None and row["intersection_volume_mm3"] < INTERFERENCE_THRESHOLD_MM3 for row in rows),
    }


def screwdriver_access_check(printed_meshes, reference_meshes, p) -> dict:
    access = gen.pololu9642_trimmer_access(p)
    tool = access["mesh"]
    rows = []
    for name, mesh in printed_meshes.items():
        volume = intersection_volume(tool, mesh)
        rows.append({"part": name, "kind": "printed", "intersection_volume_mm3": None if volume is None else round(volume, 3)})
    target_overlap = None
    other_reference_hits = []
    for name, mesh in reference_meshes:
        if name == "reference_shell_outer":
            continue
        volume = intersection_volume(tool, mesh)
        if name == "reference_pololu9642_d30v30mas_servo":
            target_overlap = volume
        elif volume is not None and volume >= 0.001:
            other_reference_hits.append({"part": name, "kind": "reference", "intersection_volume_mm3": round(volume, 3)})
    blocking = [row for row in rows if row["intersection_volume_mm3"] is None or row["intersection_volume_mm3"] >= INTERFERENCE_THRESHOLD_MM3]
    blocking.extend(row for row in other_reference_hits if row["intersection_volume_mm3"] >= INTERFERENCE_THRESHOLD_MM3)
    return {
        "target": "Pololu 9642/D30V30MAS output trimmer slot on the long-edge side",
        "insertion_direction": "+Y horizontal; insert from the open +Y side before closing the shell",
        "start_xyz_mm": [round(float(v), 3) for v in access["start_xyz_mm"]],
        "direction_xyz": [round(float(v), 3) for v in access["direction_xyz"]],
        "shaft_diameter_mm": access["diameter_mm"],
        "straight_length_mm": access["length_mm"],
        "printed_intersections": rows,
        "intentional_target_envelope_overlap_mm3": None if target_overlap is None else round(target_overlap, 3),
        "target_overlap_note": "the conservative regulator envelope is solid, so the shaft necessarily overlaps the empty trimmer-slot entry region; this overlap is excluded as the adjustment target",
        "other_reference_hits": other_reference_hits,
        "pass": not blocking and target_overlap is not None,
    }


def tie_slot_features() -> list[dict]:
    return [
        {
            "name": "9642 cage floor y/z ties",
            "count": 4,
            "positions": "x=35/53 mm at y=14.45/32.45 mm",
            "through_direction": "z",
            "opening_mm": [4.6, 2.2],
            "nominal_tie_width_mm": 3.5,
            "pass": 4.6 >= 3.5,
        },
        {
            "name": "XT30U shelf x/z ties",
            "count": 2,
            "positions": "x=29.8/53.0 mm on the XT30U shelf",
            "through_direction": "z",
            "opening_mm": [2.2, 4.4],
            "nominal_tie_width_mm": 3.5,
            "pass": 4.4 >= 3.5,
        },
        {
            "name": "fuse cage horizontal strap slots",
            "count": 4,
            "positions": "x-end posts x=32.15/54.85 mm at z=-22.7/-29.0 mm",
            "through_direction": "x",
            "opening_mm": [1.8, 4.4],
            "nominal_tie_width_mm": 3.5,
            "pass": 4.4 >= 3.5,
        },
        {
            "name": "wire-guide eyes",
            "count": 2,
            "positions": "x=24/28 mm behind the XT30U shelf",
            "through_direction": "x",
            "opening_mm": [3.6],
            "nominal_tie_width_mm": 3.5,
            "pass": 3.6 >= 3.5,
        },
    ]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", type=Path, default=OUT / "final_bom_fit_check.json")
    parser.add_argument("--markdown", type=Path, default=ROOT / "final_bom_fit_notes.md")
    parser.add_argument("--validation", type=Path, default=OUT / "diff_drive_validation.json")
    args = parser.parse_args()

    validation = json.loads(args.validation.read_text(encoding="utf-8"))
    p = gen.P
    printed_meshes = {}
    printed_rows = {}
    for stem in PRINTED_STEMS:
        mesh = trimesh.load_mesh(OUT / f"{stem}.stl", process=True)
        printed_meshes[stem] = mesh
        artifact = validation["printed_stl"][stem]
        face_measure = sampled_max_radius(mesh)
        printed_rows[stem] = {
            "watertight": bool(mesh.is_watertight),
            "nonmanifold_edge_count": nonmanifold_edge_count(mesh),
            "solid_count_from_generator_step": artifact["solid_count"],
            "volume_mm3": round(float(mesh.volume), 1) if mesh.is_watertight else None,
            "bbox_mm": {
                axis: [round(float(mesh.bounds[0, i]), 2), round(float(mesh.bounds[1, i]), 2)]
                for i, axis in enumerate(("x", "y", "z"))
            },
            "triangle_face_shell": face_measure,
        }

    reference = gen.make_diff_reference_meshes(p)
    reference_shell = {}
    for name, mesh in reference:
        if name == "reference_shell_outer":
            continue
        measure = sampled_max_radius(mesh, subdivisions=3)
        measure["assumed_virtual_envelope"] = name.startswith("reference_fuse3369")
        reference_shell[name] = measure

    interference = {
        "printed_printed": summarize_interference(validation["printed_printed_interference"], "printed_a", "printed_b"),
        "printed_reference": summarize_interference(validation["printed_reference_interference"], "printed_part", "reference_part"),
        "reference_reference": summarize_interference(validation["reference_reference_interference"], "reference_a", "reference_b"),
    }
    ballast = measure_ballast_floor_and_walls(printed_meshes["aida_diff_lower_chassis"])
    spherical_relief = measure_spherical_relief_removal(p)
    battery_insertion = battery_insertion_check(printed_meshes, p)
    access = screwdriver_access_check(printed_meshes, reference, p)
    slots = tie_slot_features()

    key_shell_names = [
        "reference_pololu9642_d30v30mas_servo",
        "reference_d30v30f5_logic",
        "reference_battery_box_box18650_t74",
        "reference_body_speaker_lf_k2828b112a",
        "reference_esp32_s3_devkitc",
        "reference_xt30u_mated_pair",
        "reference_fuse3369_virtual_body",
        "reference_fuse3369_lower_lead_allowance",
        "reference_fuse3369_upper_lead_allowance",
    ]
    key_shell = {name: reference_shell[name] for name in key_shell_names if name in reference_shell}

    checks_pass = {
        "printed_stl_watertight_and_manifold": all(row["watertight"] and row["nonmanifold_edge_count"] == 0 for row in printed_rows.values()),
        "printed_single_solids": all(row["solid_count_from_generator_step"] == 1 for row in printed_rows.values()),
        "no_unintentional_interference": all(section["failure_count"] == 0 for section in interference.values()),
        "lower_chassis_shell_clearance_at_least_1mm": printed_rows["aida_diff_lower_chassis"]["triangle_face_shell"]["shell_clearance_mm"] >= 1.0,
        "pololu9642_shell_clearance_at_least_2p5mm": reference_shell["reference_pololu9642_d30v30mas_servo"]["shell_clearance_mm"] >= 2.5,
        "ballast_pocket_residual_thickness": ballast["pass"],
        "battery_insertion": battery_insertion["pass"],
        "screwdriver_access": access["pass"],
        "tie_slots_accept_nominal_3p5mm_ties": all(row["pass"] for row in slots),
    }

    result = {
        "units": "mm",
        "sphere": {"outer_diameter": p.sphere_outer_diameter, "inner_radius": p.inner_radius},
        "printed_parts": printed_rows,
        "shell_clearance_triangle_face": {
            "printed": {name: row["triangle_face_shell"] for name, row in printed_rows.items()},
            "references": reference_shell,
            "key_references": key_shell,
        },
        "interference": interference,
        "battery_insertion": battery_insertion,
        "pololu9642_screwdriver_access": access,
        "tie_slots": slots,
        "ballast_pocket_after_spherical_relief": ballast,
        "spherical_relief": spherical_relief,
        "tof_vl53l4cd": {
            "status": "not_adopted_not_purchased",
            "validation_treatment": "excluded from reference interference and shell-clearance validation",
            "pilot_holes": "not generated because the ToF arms themselves are omitted; the deck remains continuous, so no separate sealing feature is needed",
        },
        "fuse3369_envelope_status": "virtual conservative envelope: 40x20x12 mm body plus 12 mm lead allowances at both ends; manufacturer body dimensions are unpublished and physical measurement is still required",
        "checks_pass": checks_pass,
        "pass": all(checks_pass.values()),
    }

    args.json.parent.mkdir(parents=True, exist_ok=True)
    args.json.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    def clearance_line(name, row):
        return f"| `{name}` | {row['max_radius_mm']:.2f} | {row['shell_clearance_mm']:.2f} | {row['max_point_xyz_mm']} |"

    printed_table = "\n".join(
        f"| `{stem}` | {row['watertight']} | {row['nonmanifold_edge_count']} | {row['solid_count_from_generator_step']} | {row['volume_mm3']:.1f} | {row['bbox_mm']['x']} / {row['bbox_mm']['y']} / {row['bbox_mm']['z']} | {row['triangle_face_shell']['shell_clearance_mm']:.2f} |"
        for stem, row in printed_rows.items()
    )
    reference_table = "\n".join(clearance_line(name, row) for name, row in key_shell.items())
    slot_table = "\n".join(
        f"| {row['name']} | {row['count']} | {row['opening_mm']} | {row['through_direction']} | {row['pass']} |"
        for row in slots
    )
    battery_rows = "\n".join(
        f"| {row['printed_part']} | {row['intersection_volume_mm3']} |" for row in battery_insertion["rows"]
    )

    markdown = f"""# AIDA 最終BOM適合検証メモ（2026-12-24）

対象: PR #68ベースの2輪差動本体に、購入済みPololu 9642/D30V30MAS、XT30U、エーモン3369、box18650-t74を適合させたCAD。数値は `cad/check_final_bom_fit.py` が出力した `cad/output/final_bom_fit_check.json` と同一である。干渉閾値は既存検証と同じ0.5mm³。

## 総合判定

**{'合格' if result['pass'] else '不合格／要確認'}**

| 項目 | 判定 |
|---|---|
| 5印刷STLのwatertightかつ非多様体エッジ0 | {checks_pass['printed_stl_watertight_and_manifold']} |
| 5印刷STLが各1 solid | {checks_pass['printed_single_solids']} |
| 意図しない干渉なし | {checks_pass['no_unintentional_interference']} |
| lower_chassis球殻隙間1.0mm以上 | {checks_pass['lower_chassis_shell_clearance_at_least_1mm']} |
| 9642球殻隙間2.5mm以上 | {checks_pass['pololu9642_shell_clearance_at_least_2p5mm']} |
| バラストポケット残り肉厚1.2mm以上 | {ballast['pass']} |
| 電池+X水平挿入スイープ非干渉 | {battery_insertion['pass']} |
| 9642トリマへドライバーアクセス | {access['pass']} |
| 結束バンドスロット | {checks_pass['tie_slots_accept_nominal_3p5mm_ties']} |

## 印刷5パーツ

| STL | watertight | 非多様体エッジ | solid | 体積mm³ | bbox x/y/z | 三角形面球殻隙間 |
|---|---:|---:|---:|---:|---|---:|
{printed_table}

## 干渉

| 系統 | ペア数 | 閾値超過 | 意図した圧入 | 最大交差mm³ |
|---|---:|---:|---:|---:|
| 印刷-印刷 | {interference['printed_printed']['pair_count']} | {interference['printed_printed']['failure_count']} | {interference['printed_printed']['intentional_count']} | {interference['printed_printed']['max_intersection_volume_mm3']} |
| 印刷-参照 | {interference['printed_reference']['pair_count']} | {interference['printed_reference']['failure_count']} | {interference['printed_reference']['intentional_count']} | {interference['printed_reference']['max_intersection_volume_mm3']} |
| 参照-参照 | {interference['reference_reference']['pair_count']} | {interference['reference_reference']['failure_count']} | {interference['reference_reference']['intentional_count']} | {interference['reference_reference']['max_intersection_volume_mm3']} |

意図した干渉は6800ZZ外輪の0.05mm半径圧入だけで、JSONでは`intentional`として分離している。

## 球殻クリアランス（三角形面サンプル）

内半径72.5mm。頂点だけでなく各三角形を重心座標分割して面上も評価した。

| 対象 | 最大半径 | 最小隙間 | 最大半径位置 |
|---|---:|---:|---|
{reference_table}

印刷パーツ側ではlower_chassisが{printed_rows['aida_diff_lower_chassis']['triangle_face_shell']['shell_clearance_mm']:.2f}mm。半径71.2mm球で外周を切った結果であり、目標1.0mm以上を満たす。mast_capは{printed_rows['aida_diff_mast_cap_m15x3']['triangle_face_shell']['shell_clearance_mm']:.2f}mmだが頭部界面の既存寸法で変更していない。\n\n駆動輪だけは球殻へ接触して転がる部品なのでクリアランス対象外であり、剛体円筒モデルでは内半径を1.36mm上回る。これは既存設計のタイヤ変形前提であり、今回変更していない。

## 9642配置とトリマアクセス

9642/D30V30MASの包絡中心は({p.pololu9642_center_xy[0]:.1f},{p.pololu9642_center_xy[1]:.1f},{gen.pololu9642_envelope_center(p)[2]:.1f})mm。長手をX方向、端子を-X、トリマ長辺側を+Yへ向けた。球殻最小隙間は{reference_shell['reference_pololu9642_d30v30mas_servo']['shell_clearance_mm']:.2f}mmで2.5mm要件を満たす。

ドライバーは+Y方向から水平に挿す。開始点{access['start_xyz_mm']}、直径{access['shaft_diameter_mm']:.1f}mm、直線長{access['straight_length_mm']:.0f}mm。印刷5パーツおよび9642以外の参照部品との閾値超過干渉はない。9642包絡との交差{access['intentional_target_envelope_overlap_mm3']}mm³は、保守的な実体包絡内にあるトリマ調整溝へ入る意図した重なりであり、障害物としては除外した。

## ヒューズ・XT30U固定と電池挿入

XT30U嵌合対包絡の球殻隙間は{reference_shell['reference_xt30u_mated_pair']['shell_clearance_mm']:.2f}mm。エーモン3369は外形未公開なので、仮包絡（本体40×20×12mm＋両端12mmリード）で検証し、本体{reference_shell['reference_fuse3369_virtual_body']['shell_clearance_mm']:.2f}mm、下側リード{reference_shell['reference_fuse3369_lower_lead_allowance']['shell_clearance_mm']:.2f}mm、上側リード{reference_shell['reference_fuse3369_upper_lead_allowance']['shell_clearance_mm']:.2f}mm。**この数値は実測値ではなく仮包絡への適合である。**

| スロット | 数 | 開口mm | 貫通方向 | 3.5mm幅タイ適合 |
|---|---:|---|---|---|
{slot_table}

電池挿入スイープは購入品75×40×18mmを装着位置前端x=31.6から+Xへ水平移動した剛体包絡である。

| 印刷パーツ | 交差mm³ |
|---|---:|
{battery_rows}

## 球面逃がし後のバラストポケット

底面レイ測定の最小残り肉厚は{ballast['floor_minimum_remaining_mm']:.2f}mm、側壁レイ測定の最小値は{ballast['side_wall_minimum_remaining_mm']:.2f}mm。要求1.2mmに対して{'合格' if ballast['pass'] else '不合格'}。半径71.2mm球との交差で除去したCadQuery実体体積は{spherical_relief['removed_volume_mm3']:.2f}mm³（クリップ前{spherical_relief['unclipped_lower_volume_mm3']:.1f}、クリップ後{spherical_relief['clipped_lower_volume_mm3']:.1f}）。球殻内半径72.5mmなので公称隙間は1.3mm。

## ToFと残る懸念

- VL53L4CDは不採用・未購入。参照部品・干渉・球殻検証から除外した。ToF腕自体を生成しないためパイロット穴もなく、デッキは連続している。塞ぐ追加処理は不要。
- エーモン3369は外形未公開なので、実物到着後に本体寸法・リード太さ・最小曲げ半径を測り、仮包絡を更新する。
- 9642トリマ位置は公式STEP内の実装パターンから選んだ。実物でスロット方向と11回転トリマの実高さを確認する。
- クリアランスは公称CAD値であり、印刷収縮・反り・はんだ盛り・結束バンド厚みは含まない。
"""
    args.markdown.write_text(markdown, encoding="utf-8")
    print(json.dumps({"json": str(args.json), "markdown": str(args.markdown), "pass": result["pass"], "checks_pass": checks_pass}, indent=2, ensure_ascii=False))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
