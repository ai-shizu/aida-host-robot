#!/usr/bin/env python3
"""Slice the v6.1 head print parts with Bambu Studio and cross-check 3MF/STL.

The script prepares print-oriented copies of the current cad/output STLs,
exports one Bambu Studio 3MF per part, slices them for a Bambu Lab P1S with a
0.4 mm nozzle and PLA, then verifies that each 3MF object reconstructs the
same geometry as its oriented source STL.  Generated print artifacts are kept
outside the repository by default; the machine-readable cross-check summary is
written under cad/v6_verification.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET

import numpy as np
import trimesh
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[2]
OUT_DIR = ROOT / "cad" / "output"
PROFILE_DIR = ROOT / "cad" / "printing" / "profiles"
DEFAULT_WORK = Path("/tmp/aida_v6_1_print")
SUMMARY_PATH = ROOT / "cad" / "v6_verification" / "v6_slice_crosscheck.json"
MACHINE_PROFILE = "Bambu Lab P1S 0.4 nozzle.json"

PARTS = {
    "aida_head_core_m15x3": {
        "process": "process_aida_head_core_m15x3.json",
        "filament": "filament_aida_black_pla_p1s.json",
        "filament_name": "AIDA Black PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#151515",
        "rotate_x_deg": 0.0,
    },
    "aida_head_core_rear_cover": {
        "process": "process_aida_head_core_rear_cover.json",
        "filament": "filament_aida_black_pla_p1s.json",
        "filament_name": "AIDA Black PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#151515",
        "rotate_x_deg": 90.0,
    },
    "aida_head_cosmetic_front": {
        "process": "process_aida_head_cosmetic_front.json",
        "filament": "filament_aida_shell_white_pla_p1s.json",
        "filament_name": "AIDA Shell White PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#E8E5DC",
        "rotate_x_deg": -90.0,
    },
    "aida_head_cosmetic_rear": {
        "process": "process_aida_head_cosmetic_rear.json",
        "filament": "filament_aida_shell_white_pla_p1s.json",
        "filament_name": "AIDA Shell White PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#E8E5DC",
        "rotate_x_deg": 90.0,
    },
    "aida_head_antenna_mast": {
        "process": "process_aida_head_antenna_mast.json",
        "filament": "filament_aida_shell_white_pla_p1s.json",
        "filament_name": "AIDA Shell White PLA @BBL P1S 0.4 nozzle",
        "filament_colour": "#E8E5DC",
        "rotate_x_deg": 0.0,
    },
}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def oriented_mesh(part: str, rotate_x_deg: float) -> trimesh.Trimesh:
    mesh = trimesh.load(OUT_DIR / f"{part}.stl", force="mesh")
    oriented = mesh.copy()
    if rotate_x_deg:
        oriented.apply_transform(trimesh.transformations.rotation_matrix(math.radians(rotate_x_deg), [1.0, 0.0, 0.0]))
    oriented.apply_translation([0.0, 0.0, -oriented.bounds[0][2]])
    return oriented


def run(cmd: list[str], cwd: Path, env: dict[str, str], log_path: Path) -> subprocess.CompletedProcess:
    with log_path.open("w") as log:
        result = subprocess.run(cmd, cwd=cwd, env=env, stdout=log, stderr=subprocess.STDOUT, text=True)
    return result


def xml_local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_object_mesh(zip_file: zipfile.ZipFile, object_path: str) -> trimesh.Trimesh:
    root = ET.fromstring(zip_file.read(object_path))
    vertices = []
    faces = []
    for element in root.iter():
        name = xml_local_name(element.tag)
        if name == "vertex":
            vertices.append([float(element.attrib["x"]), float(element.attrib["y"]), float(element.attrib["z"])])
        elif name == "triangle":
            faces.append([int(element.attrib["v1"]), int(element.attrib["v2"]), int(element.attrib["v3"])])
    return trimesh.Trimesh(vertices=np.asarray(vertices), faces=np.asarray(faces), process=False)


def parse_model_settings(zip_file: zipfile.ZipFile) -> dict:
    root = ET.fromstring(zip_file.read("Metadata/model_settings.config"))
    result = {}
    for part in root.iter():
        if xml_local_name(part.tag) != "part" or part.attrib.get("subtype") != "normal_part":
            continue
        row = {"matrix": None, "name": part.attrib.get("id"), "face_count": None}
        for child in part:
            key = child.attrib.get("key")
            if key == "matrix":
                row["matrix"] = np.asarray([float(x) for x in child.attrib["value"].split()], dtype=float).reshape(4, 4)
            elif key == "name":
                row["name"] = child.attrib["value"]
            elif key == "source_file":
                row["source_file"] = child.attrib["value"]
        mesh_stat = next((c for c in part if xml_local_name(c.tag) == "mesh_stat"), None)
        if mesh_stat is not None:
            row["face_count"] = int(mesh_stat.attrib["face_count"])
        result[row["source_file" if "source_file" in row else "name"]] = row
    return result


def first_component_path(zip_file: zipfile.ZipFile) -> str:
    root = ET.fromstring(zip_file.read("3D/3dmodel.model"))
    for element in root.iter():
        if xml_local_name(element.tag) == "component":
            for key, value in element.attrib.items():
                if xml_local_name(key) == "path":
                    return value.lstrip("/")
    raise ValueError("3MF has no component object path")


def parse_gcode_header(path: Path) -> dict:
    text = path.read_text(errors="ignore")[:12000]
    time_match = re.search(r";\s*total estimated time:\s*([^;\n]+)", text)
    length_match = re.search(r";\s*total filament length \[mm\]\s*:\s*([0-9.]+)", text)
    weight_match = re.search(r";\s*total filament weight \[g\]\s*:\s*([0-9.]+)", text)
    return {
        "total_estimated_time": time_match.group(1).strip() if time_match else None,
        "filament_length_mm": float(length_match.group(1)) if length_match else None,
        "filament_weight_g": float(weight_match.group(1)) if weight_match else None,
    }


def crosscheck_part(part: str, spec: dict, oriented_path: Path, mf_path: Path, gcode_path: Path, result_path: Path) -> dict:
    source = trimesh.load(oriented_path, force="mesh")
    with zipfile.ZipFile(mf_path) as zf:
        object_path = first_component_path(zf)
        object_mesh = parse_object_mesh(zf, object_path)
        settings = parse_model_settings(zf)
        project = json.loads(zf.read("Metadata/project_settings.config"))
    source_name = f"{part}.stl"
    if source_name not in settings:
        raise ValueError(f"{mf_path}: model settings do not contain {source_name}")
    matrix = settings[source_name]["matrix"]
    reconstructed = object_mesh.copy()
    reconstructed.apply_transform(matrix)

    tree = cKDTree(source.vertices)
    forward_distance = float(tree.query(reconstructed.vertices)[0].max())
    reverse_tree = cKDTree(reconstructed.vertices)
    reverse_distance = float(reverse_tree.query(source.vertices)[0].max())
    max_vertex_error = max(forward_distance, reverse_distance)
    bounds_error = float(np.abs(reconstructed.bounds - source.bounds).max())
    volume_rel_error = abs(float(reconstructed.volume) - float(source.volume)) / max(float(source.volume), 1e-9)

    geometry_pass = (
        len(object_mesh.faces) == len(source.faces)
        and max_vertex_error <= 0.005
        and bounds_error <= 0.005
        and volume_rel_error <= 0.001
    )
    project_checks = {
        "printer_model": project.get("printer_model"),
        "printer_settings_id": project.get("printer_settings_id"),
        "nozzle_diameter": project.get("nozzle_diameter"),
        "filament_type": project.get("filament_type"),
        "filament_settings_id": project.get("filament_settings_id"),
        "filament_colour": project.get("filament_colour"),
    }
    settings_pass = (
        project.get("printer_model") == "Bambu Lab P1S"
        and project.get("printer_settings_id") == "Bambu Lab P1S 0.4 nozzle"
        and project.get("nozzle_diameter") == ["0.4"]
        and project.get("filament_type") == ["PLA"]
        and project.get("filament_settings_id") == [spec["filament_name"]]
        and project.get("filament_colour") == [spec["filament_colour"]]
    )
    result_json = json.loads(result_path.read_text())
    plates = result_json.get("sliced_plates", [])
    warnings = [plate.get("warning_message", "") for plate in plates]
    slice_pass = result_json.get("return_code") == 0 and all(not warning for warning in warnings) and gcode_path.exists()
    gcode = parse_gcode_header(gcode_path) if gcode_path.exists() else {}
    return {
        "part": part,
        "source_stl_sha256": sha256(oriented_path),
        "3mf_sha256": sha256(mf_path),
        "gcode_sha256": sha256(gcode_path) if gcode_path.exists() else None,
        "source_faces": int(len(source.faces)),
        "3mf_faces": int(len(object_mesh.faces)),
        "max_vertex_error_mm": max_vertex_error,
        "bounds_max_error_mm": bounds_error,
        "volume_relative_error": volume_rel_error,
        "geometry_pass": bool(geometry_pass),
        "project_settings": project_checks,
        "settings_pass": bool(settings_pass),
        "slice_return_code": result_json.get("return_code"),
        "warnings": warnings,
        "slice_pass": bool(slice_pass),
        "gcode": gcode,
        "pass": bool(geometry_pass and settings_pass and slice_pass),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bambu-studio", type=Path, required=True, help="Path to the extracted bambu-studio binary")
    parser.add_argument("--machine-profile", type=Path, required=True, help="Path to Bambu Lab P1S 0.4 nozzle machine JSON")
    parser.add_argument("--workdir", type=Path, default=DEFAULT_WORK)
    parser.add_argument("--summary", type=Path, default=SUMMARY_PATH)
    parser.add_argument("--keep-workdir", action="store_true")
    args = parser.parse_args()

    workdir = args.workdir
    if workdir.exists():
        shutil.rmtree(workdir)
    oriented_dir = workdir / "oriented"
    mf_dir = workdir / "3mf"
    slice_dir = workdir / "sliced"
    log_dir = workdir / "logs"
    for directory in (oriented_dir, mf_dir, slice_dir, log_dir):
        directory.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    env["LD_LIBRARY_PATH"] = str(args.bambu_studio.parent)
    rows = []
    commands_ok = True
    for part, spec in PARTS.items():
        oriented = oriented_mesh(part, spec["rotate_x_deg"])
        oriented_path = oriented_dir / f"{part}.stl"
        oriented.export(oriented_path)
        mf_path = mf_dir / f"{part}.3mf"
        process_path = PROFILE_DIR / spec["process"]
        filament_path = PROFILE_DIR / spec["filament"]
        common = [
            str(args.bambu_studio),
            "--datadir", str(workdir / "bsdata"),
            "--load-settings", f"{args.machine_profile};{process_path}",
            "--load-filaments", str(filament_path),
            "--orient", "0",
            "--arrange", "1",
            "--ensure-on-bed",
        ]
        export_cmd = [*common, "--export-3mf", mf_path.name, str(oriented_path)]
        export_result = run(export_cmd, mf_dir, env, log_dir / f"{part}_export3mf.log")
        if export_result.returncode != 0:
            commands_ok = False
        part_slice_dir = slice_dir / part
        part_slice_dir.mkdir(parents=True, exist_ok=True)
        slice_cmd = [*common, "--slice", "0", "--outputdir", str(part_slice_dir), str(mf_path)]
        slice_result = run(slice_cmd, mf_dir, env, log_dir / f"{part}_slice.log")
        if slice_result.returncode != 0:
            commands_ok = False
        rows.append(
            crosscheck_part(
                part,
                spec,
                oriented_path,
                mf_path,
                part_slice_dir / "plate_1.gcode",
                part_slice_dir / "result.json",
            )
        )

    bundle = workdir / "AIDA_v6_1_head_5parts_print_20270101.zip"
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as zf:
        for part in PARTS:
            zf.write(mf_dir / f"{part}.3mf", f"3mf/{part}.3mf")
            gcode = slice_dir / part / "plate_1.gcode"
            if gcode.exists():
                zf.write(gcode, f"gcode/{part}.gcode")
        manifest = {"parts": list(PARTS), "machine": "Bambu Lab P1S", "nozzle_mm": 0.4, "filament": "PLA"}
        zf.writestr("manifest.json", json.dumps(manifest, indent=2) + "\n")

    summary = {
        "schema": "v6_slice_crosscheck/v1",
        "generated_by": "cad/v6_verification/slice_v6_head.py",
        "slicer": {
            "executable": str(args.bambu_studio),
            "version": "BambuStudio-02.09.02.65",
            "machine_profile": str(args.machine_profile),
        },
        "requirements": {
            "machine": "Bambu Lab P1S",
            "nozzle_mm": 0.4,
            "material": "PLA",
            "black_core_filament": "AIDA Black PLA @BBL P1S 0.4 nozzle (#151515)",
            "geometry_tolerance": "face count exact; bidirectional vertex error <=0.005 mm; bounds <=0.005 mm; volume relative error <=0.1%",
        },
        "bundle": {"path": str(bundle), "sha256": sha256(bundle), "bytes": bundle.stat().st_size},
        "commands_ok": commands_ok,
        "parts": rows,
    }
    summary["all_pass"] = bool(commands_ok and all(row["pass"] for row in rows))
    args.summary.write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps({"summary": str(args.summary), "bundle": str(bundle), "all_pass": summary["all_pass"], "parts": [{ "part": r["part"], "pass": r["pass"], "time": r["gcode"].get("total_estimated_time"), "weight_g": r["gcode"].get("filament_weight_g"), "warnings": r["warnings"] } for r in rows]}, indent=2))
    if not args.keep_workdir:
        print(f"workdir retained for artifact inspection: {workdir}")
    return 0 if summary["all_pass"] else 2


if __name__ == "__main__":
    sys.exit(main())
