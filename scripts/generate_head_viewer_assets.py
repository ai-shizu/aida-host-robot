#!/usr/bin/env python3
"""Export low-poly STL assets for the browser production-head viewer."""

from pathlib import Path

import gmsh
import numpy as np
import trimesh

ROOT = Path(__file__).resolve().parents[1]
CAD_OUTPUT = ROOT / "cad" / "output"
VIEWER_ASSETS = ROOT / "viewer" / "assets"

PARTS = {
    "aida_head_cosmetic_front": "aida_head_cosmetic_front_lowpoly.stl",
    "aida_head_cosmetic_rear": "aida_head_cosmetic_rear_lowpoly.stl",
    "aida_head_core_m15x3": "aida_head_core_m15x3_lowpoly.stl",
    "aida_head_core_rear_cover": "aida_head_core_rear_cover_lowpoly.stl",
}


def gmsh_surface_mesh(step_path: Path, min_size: float = 0.5, max_size: float = 3.0, curvature: int = 8) -> trimesh.Trimesh:
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.model.add("part")
        gmsh.model.occ.importShapes(str(step_path))
        gmsh.model.occ.synchronize()
        gmsh.option.setNumber("Mesh.MeshSizeMin", min_size)
        gmsh.option.setNumber("Mesh.MeshSizeMax", max_size)
        gmsh.option.setNumber("Mesh.MeshSizeFromCurvature", curvature)
        gmsh.model.mesh.generate(2)

        tags, coords, _ = gmsh.model.mesh.getNodes()
        vertices = np.asarray(coords, dtype=float).reshape(-1, 3)
        index = {int(tag): i for i, tag in enumerate(tags)}
        types, _, node_tags = gmsh.model.mesh.getElements(2)
        triangles = []
        for element_type, nodes in zip(types, node_tags, strict=False):
            if element_type != 2:
                continue
            tri = np.asarray(nodes, dtype=np.uint64).reshape(-1, 3)
            triangles.append(np.vectorize(index.get)(tri))
        if not triangles:
            raise RuntimeError(f"gmsh produced no surface triangles for {step_path}")
        return trimesh.Trimesh(vertices=vertices, faces=np.vstack(triangles), process=False)
    finally:
        gmsh.finalize()


def main() -> None:
    VIEWER_ASSETS.mkdir(parents=True, exist_ok=True)
    retired_asset = VIEWER_ASSETS / "aida_head_fixed_eye_insert_lowpoly.stl"
    if retired_asset.exists():
        retired_asset.unlink()
    results = []
    for stem, output_name in PARTS.items():
        step_path = CAD_OUTPUT / f"{stem}.step"
        if not step_path.exists():
            raise FileNotFoundError(step_path)
        mesh = gmsh_surface_mesh(step_path)
        if not mesh.is_watertight:
            raise RuntimeError(f"viewer mesh is not watertight: {stem}")
        output_path = VIEWER_ASSETS / output_name
        mesh.export(output_path)
        results.append((output_name, len(mesh.vertices), len(mesh.faces), output_path.stat().st_size))
    for name, vertices, faces, size in results:
        print(f"{name}: vertices={vertices} faces={faces} bytes={size}")


if __name__ == "__main__":
    main()
