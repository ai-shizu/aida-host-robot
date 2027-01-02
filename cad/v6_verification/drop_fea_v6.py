#!/usr/bin/env python3
"""Hollow tetrahedral drop screening for the current v6 head STEP geometry.

The legacy check voxelized STL files with trimesh's filled voxelization.  That
closed internal cavities and applied the impact force only to the highest few
millimetres of nodes, so it was neither a hollow-part model nor a consistent
inertial drop model.  This script instead meshes the B-rep STEP geometry with
gmsh, distributes d'Alembert inertial force in proportion to tetrahedron
volume, and checks mesh convergence over the per-part edge-length series.  The
independent mesh/solve jobs run in separate processes to use available CPU
cores without weakening any acceptance criterion.

It is still a linear elastic comparative screen, not a nonlinear impact/contact
certification.  The sensitivity rows are therefore reported explicitly rather
than hidden.
"""

from __future__ import annotations

import json
import math
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from pathlib import Path

import gmsh
import numpy as np
import pyamg
import skfem
import trimesh
from scipy import sparse
from scipy.linalg import qr
from scipy.sparse.linalg import cg, splu
from skfem.helpers import sym_grad, trace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "cad"))
import generate_head_parts as head_cad  # noqa: E402

OUT_DIR = ROOT / "cad" / "output"
INERTIA_PATH = ROOT / "cad" / "v6_verification" / "head_inertia_v6.json"
OUTPUT_PATH = ROOT / "cad" / "v6_verification" / "drop_fea_v6.json"

E_BULK = 3500.0
NU = 0.35
SIGMA_Y_XY = 50.0
SIGMA_Y_Z = 25.0
TAU_Y_Z = 18.0
EFF_STRUCT = 0.65
EFF_SHELL = 0.90
DROP_HEIGHT_M = 0.75
WOOD_STOP_M = 0.0020
CONCRETE_STOP_M = 0.0010
CONTACT_PATCH_HEIGHT_MM = 4.0
SENSITIVITY_PATCH_HEIGHTS_MM = (1.0, 2.0, 4.0)
DESIGN_SCREW_TRANSFER_FRACTION = 0.75
SCREW_TRANSFER_SENSITIVITY_FRACTIONS = (0.0, 0.60, DESIGN_SCREW_TRANSFER_FRACTION)

UTILIZATION_CONVERGENCE_KEYS = ("xy_utilization", "z_normal_utilization", "z_shear_utilization")


def material_utilization_keys(row, material_fraction: float = 0.5):
    """Failure-mode utilizations large enough that mesh error is acceptance-relevant.

    Tiny non-controlling components can show large relative mesh-realization noise
    without affecting any failure margin, but any mode within half of the
    controlling utilization is retained so near-coupled normal/shear modes cannot
    hide behind each other.
    """
    values = {key: float(row[key]) for key in UTILIZATION_CONVERGENCE_KEYS}
    controlling = max(values.values())
    return [key for key, value in values.items() if value >= material_fraction * controlling]


def utilization_converged(coarse_row, fine_row):
    keys = material_utilization_keys(fine_row)
    return all(
        abs(float(fine_row[key]) - float(coarse_row[key])) / max(abs(float(fine_row[key])), 1e-9) < 0.05
        for key in keys
    )


PART_SPECS = {
    "aida_head_core_m15x3": {
        "step": OUT_DIR / "aida_head_core_m15x3.step",
        "rotate_x_deg": 0.0,
        "print_rotate_x_deg": 0.0,
        "e_factor": EFF_STRUCT,
        "force_fraction": 0.7150687838823934,
        "mesh_pairs": ((0.60, 1.20), (0.45, 1.00), (0.34, 0.90)),
        # Most core volume is far from the narrow VL53L5CX retention rails.
        # A graded box field resolves that slender load path at the same three
        # local edge lengths as the convergence series without paying for a
        # uniformly fine tetrahedral mesh over the whole hollow core.
        "local_mesh_boxes": [
            {"xmin": -18.5, "xmax": -1.5, "ymin": -40.0, "ymax": -30.0, "zmin": 6.0, "zmax": 24.0, "thickness": 5.0},
        ],
        "load_model": "inertia of the core-supported head mass (all except the two cosmetic shells) distributed through the structural core volume",
    },
    "aida_head_cosmetic_front": {
        "step": OUT_DIR / "aida_head_cosmetic_front.step",
        "rotate_x_deg": 0.0,
        "print_rotate_x_deg": -90.0,
        "e_factor": EFF_SHELL,
        "force_fraction": 0.1499978069295918,
        "mesh_pairs": ((0.40, 1.00), (0.30, 0.70), (0.22, 0.50), (0.16, 0.40)),
        # CAD-frame box around the ToF/camera optical front.  The sharp edged
        # ToF lower rim is the stress-convergence hotspot; refining the whole
        # shell uniformly is the wrong scaling tradeoff because most elements
        # would be generated in smooth regions whose stress is already stable.
        "local_mesh_boxes": [
            {"xmin": -21.0, "xmax": 3.0, "ymin": -48.0, "ymax": -38.0, "zmin": 0.0, "zmax": 24.0, "thickness": 5.0},
            {"xmin": -35.0, "xmax": 35.0, "ymin": -35.0, "ymax": 0.0, "zmin": -7.0, "zmax": 12.0, "thickness": 5.0},
        ],
        "screw_angles_deg": (225.0, 315.0),
        "screw_transfer_design_fraction": DESIGN_SCREW_TRANSFER_FRACTION,
        "screw_transfer_sensitivity_fractions": SCREW_TRANSFER_SENSITIVITY_FRACTIONS,
        "load_model": "front shell self inertia plus a conservative screw-transferred share of the core-supported mass; seam/core contact compliance remains unmodeled",
    },
    "aida_head_cosmetic_rear": {
        "step": OUT_DIR / "aida_head_cosmetic_rear.step",
        "rotate_x_deg": 0.0,
        "print_rotate_x_deg": 90.0,
        "e_factor": EFF_SHELL,
        "force_fraction": 0.135,
        "mesh_pairs": ((0.40, 1.00), (0.30, 0.70), (0.22, 0.50), (0.16, 0.40)),
        "local_mesh_boxes": [
            {"xmin": -35.0, "xmax": 35.0, "ymin": 0.0, "ymax": 35.0, "zmin": -7.0, "zmax": 12.0, "thickness": 5.0}
        ],
        "screw_angles_deg": (45.0, 135.0),
        "screw_transfer_design_fraction": DESIGN_SCREW_TRANSFER_FRACTION,
        "screw_transfer_sensitivity_fractions": SCREW_TRANSFER_SENSITIVITY_FRACTIONS,
        "load_model": "rear shell self inertia plus a conservative screw-transferred share of the core-supported mass; seam/core contact compliance remains unmodeled",
    },
}


def mesh_step(step_path: Path, hmin: float, hmax: float, rotate_x_deg: float, local_mesh_boxes: list[dict] | None = None):
    gmsh.initialize()
    try:
        gmsh.option.setNumber("General.Terminal", 0)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMin", hmin)
        gmsh.option.setNumber("Mesh.CharacteristicLengthMax", hmax)
        # HXT is measurably faster and slightly better quality than the
        # serial Delaunay tetrahedralizer on these thin hollow CAD parts.
        # Its multithreaded mode is not bit-reproducible, however: repeated
        # 0.22 mm rear-shell meshes differed in node/tetrahedron counts and
        # moved marginal convergence results.  One HXT thread reproduced
        # identical counts in the measured repeat test while costing less than
        # the linear solver.  Reproducibility is part of the acceptance
        # evidence, so meshing deliberately stays single-threaded per job.
        gmsh.option.setNumber("Mesh.Algorithm3D", 10)
        gmsh.option.setNumber("Mesh.MaxNumThreads2D", 1)
        gmsh.option.setNumber("Mesh.MaxNumThreads3D", 1)
        gmsh.model.add("part")
        gmsh.merge(str(step_path))
        if local_mesh_boxes:
            fields = []
            for box in local_mesh_boxes:
                field = gmsh.model.mesh.field.add("Box")
                gmsh.model.mesh.field.setNumber(field, "VIn", hmin)
                gmsh.model.mesh.field.setNumber(field, "VOut", hmax)
                gmsh.model.mesh.field.setNumber(field, "XMin", float(box["xmin"]))
                gmsh.model.mesh.field.setNumber(field, "XMax", float(box["xmax"]))
                gmsh.model.mesh.field.setNumber(field, "YMin", float(box["ymin"]))
                gmsh.model.mesh.field.setNumber(field, "YMax", float(box["ymax"]))
                gmsh.model.mesh.field.setNumber(field, "ZMin", float(box["zmin"]))
                gmsh.model.mesh.field.setNumber(field, "ZMax", float(box["zmax"]))
                gmsh.model.mesh.field.setNumber(field, "Thickness", float(box.get("thickness", 4.0)))
                fields.append(field)
            if len(fields) == 1:
                background = fields[0]
            else:
                background = gmsh.model.mesh.field.add("Min")
                gmsh.model.mesh.field.setNumbers(background, "FieldsList", fields)
            gmsh.model.mesh.field.setAsBackgroundMesh(background)
        started = time.time()
        gmsh.model.mesh.generate(3)
        # Relocate3D is a measured cheap quality improvement over the raw HXT
        # mesh.  Netgen improves the quality histogram further but costs much
        # more time and changes mesh topology without a verified stress benefit.
        gmsh.model.mesh.optimize("Relocate3D")
        mesh_seconds = time.time() - started
        gmsh_node_tags, node_xyz, _parametric = gmsh.model.mesh.getNodes()
        types, _element_tags, node_tags = gmsh.model.mesh.getElements(3)
        if 4 not in types:
            raise RuntimeError(f"{step_path}: gmsh produced no tetrahedral elements")
        tet_index = list(types).index(4)
        gmsh_node_tags = np.asarray(gmsh_node_tags, dtype=np.int64)
        order = np.argsort(gmsh_node_tags)
        sorted_tags = gmsh_node_tags[order]
        nodes = np.asarray(node_xyz, dtype=float).reshape(-1, 3)[order]
        tet_tags = np.asarray(node_tags[tet_index], dtype=np.int64).reshape(-1, 4)
        tets = np.searchsorted(sorted_tags, tet_tags)
        if np.any(sorted_tags[tets] != tet_tags):
            raise RuntimeError(f"{step_path}: tetrahedron references a node missing from gmsh getNodes")
    finally:
        gmsh.finalize()
    if rotate_x_deg:
        transform = trimesh.transformations.rotation_matrix(math.radians(rotate_x_deg), [1.0, 0.0, 0.0])
        nodes = trimesh.transformations.transform_points(nodes, transform)
    # Translate so the lowest contact point is z=0.  This does not change
    # stresses but makes contact-patch selection independent of CAD datum.
    z_shift = -float(nodes[:, 2].min())
    nodes[:, 2] += z_shift
    mesh = skfem.MeshTet(nodes.T, tets.T)
    points = mesh.p.T
    tetra = mesh.t.T
    v0 = points[tetra[:, 0]]
    v1 = points[tetra[:, 1]]
    v2 = points[tetra[:, 2]]
    v3 = points[tetra[:, 3]]
    signed_volumes = np.einsum("ij,ij->i", np.cross(v1 - v0, v2 - v0), v3 - v0) / 6.0
    if float(signed_volumes.min()) <= 0.0:
        raise RuntimeError(f"{step_path}: gmsh produced an inverted or degenerate tetrahedron (min signed volume {signed_volumes.min()})")
    frame = {"rotate_x_deg": float(rotate_x_deg), "translation_mm": [0.0, 0.0, z_shift]}
    return mesh, mesh_seconds, frame


def mesh_points_to_cad(points, frame):
    """Invert the rigid rotation/translation applied only for contact-patch meshing."""
    out = np.asarray(points, dtype=float).copy()
    out[:, 2] -= float(frame["translation_mm"][2])
    angle = math.radians(float(frame["rotate_x_deg"]))
    if abs(angle) > 0.0:
        inverse = trimesh.transformations.rotation_matrix(-angle, [1.0, 0.0, 0.0])
        out = trimesh.transformations.transform_points(out, inverse)
    return out


def tetra_volumes(mesh):
    points = mesh.p.T
    tets = mesh.t.T
    v0 = points[tets[:, 0]]
    v1 = points[tets[:, 1]]
    v2 = points[tets[:, 2]]
    v3 = points[tets[:, 3]]
    volumes = np.abs(np.einsum("ij,ij->i", np.cross(v1 - v0, v2 - v0), v3 - v0)) / 6.0
    return volumes


def mesh_volume_centroid(mesh):
    volumes = tetra_volumes(mesh)
    centroids = mesh.p[:, mesh.t].mean(axis=1).T
    return np.average(centroids, axis=0, weights=volumes)


def volume_distributed_force(mesh, total_force_n: float):
    """Vertical downward body force distributed exactly by element volume."""
    points = mesh.p.T
    tets = mesh.t.T
    volumes = tetra_volumes(mesh)
    total_volume = float(volumes.sum())
    rhs = np.zeros(3 * len(points))
    nodal_z = -total_force_n * volumes / (4.0 * total_volume)
    for local in range(4):
        np.add.at(rhs, 3 * tets[:, local] + 2, nodal_z)
    return rhs, total_volume


def assemble_stiffness_fast(mesh, elastic_modulus: float, chunk_elements: int = 50000):
    """Vectorized constant-strain tetrahedral elasticity stiffness assembly.

    scikit-fem's general bilinear-form assembly is convenient but Python-level
    quadrature dispatch dominates these jobs.  Linear TetP1 elements have a
    constant strain matrix, so the exact same local matrix can be formed
    directly.  The one-element validation in validate_fast_assembly compares
    this matrix against scikit-fem's independent quadrature assembly.

    The triplet arrays are preallocated once instead of building and adding one
    sparse matrix per chunk.  On the production 0.3/0.7 mm front-shell mesh
    this measured 9.07 s versus 10.66 s for chunked sparse addition, and it
    avoids the much larger peak-memory amplification at the finest mesh.
    """
    points = mesh.p.T
    tets = mesh.t.T
    lam = elastic_modulus * NU / ((1.0 + NU) * (1.0 - 2.0 * NU))
    mu = elastic_modulus / (2.0 * (1.0 + NU))
    material = np.zeros((6, 6), dtype=float)
    material[:3, :3] = lam
    material[0, 0] = material[1, 1] = material[2, 2] = lam + 2.0 * mu
    material[3, 3] = material[4, 4] = material[5, 5] = mu

    local_rows, local_cols = np.meshgrid(np.arange(12), np.arange(12), indexing="ij")
    local_rows = local_rows.ravel()
    local_cols = local_cols.ravel()
    degrees_of_freedom = 3 * len(points)
    triplet_count = len(tets) * 144
    data = np.empty(triplet_count, dtype=np.float64)
    rows = np.empty(triplet_count, dtype=np.int32)
    cols = np.empty(triplet_count, dtype=np.int32)
    position = 0
    dof_offsets = np.arange(3, dtype=np.int64)[None, None, :]
    for start in range(0, len(tets), chunk_elements):
        tet = tets[start : start + chunk_elements]
        x = points[tet]  # (ne, node, xyz)
        transform = np.empty((len(tet), 4, 4), dtype=float)
        transform[:, 0, :] = x[:, :, 0]
        transform[:, 1, :] = x[:, :, 1]
        transform[:, 2, :] = x[:, :, 2]
        transform[:, 3, :] = 1.0
        inverse = np.linalg.inv(transform)
        gradients = inverse[:, :, :3]  # rows are barycentric node coefficients
        volumes = np.abs(
            np.einsum(
                "ij,ij->i",
                np.cross(x[:, 1] - x[:, 0], x[:, 2] - x[:, 0]),
                x[:, 3] - x[:, 0],
            )
        ) / 6.0

        strain = np.zeros((len(tet), 6, 12), dtype=float)
        for node in range(4):
            dx = gradients[:, node, 0]
            dy = gradients[:, node, 1]
            dz = gradients[:, node, 2]
            col = 3 * node
            strain[:, 0, col] = dx
            strain[:, 1, col + 1] = dy
            strain[:, 2, col + 2] = dz
            strain[:, 3, col] = dy
            strain[:, 3, col + 1] = dx
            strain[:, 4, col + 1] = dz
            strain[:, 4, col + 2] = dy
            strain[:, 5, col] = dz
            strain[:, 5, col + 2] = dx
        material_strain = np.einsum("jk,ekl->ejl", material, strain, optimize=True)
        element_matrices = np.einsum("eji,ejl->eil", strain, material_strain, optimize=True)
        element_matrices *= volumes[:, None, None]

        element_dofs = (tet[:, :, None] * 3 + dof_offsets).reshape(len(tet), 12)
        count = len(tet) * 144
        end = position + count
        rows[position:end] = element_dofs[:, local_rows].ravel()
        cols[position:end] = element_dofs[:, local_cols].ravel()
        data[position:end] = element_matrices.reshape(len(tet), -1).ravel()
        position = end
    matrix = sparse.coo_matrix((data, (rows, cols)), shape=(degrees_of_freedom, degrees_of_freedom), copy=False).tocsr()
    matrix.sum_duplicates()
    return matrix



def rotate_stress_to_print_frame(stress, print_rotate_x_deg: float):
    """Rotate CAD-frame element stress tensors into the verified print frame."""
    stress = np.asarray(stress, dtype=float)
    if not print_rotate_x_deg:
        return stress
    rotation = trimesh.transformations.rotation_matrix(math.radians(print_rotate_x_deg), [1.0, 0.0, 0.0])[:3, :3]
    return np.einsum("ia,eab,jb->eij", rotation, stress, rotation, optimize=True)


def element_stress_state(mesh, displacement, elastic_modulus: float, print_rotate_x_deg: float = 0.0):
    """Exact constant-strain element stresses for vector TetP1 displacement."""
    lam = elastic_modulus * NU / ((1.0 + NU) * (1.0 - 2.0 * NU))
    mu = elastic_modulus / (2.0 * (1.0 + NU))
    x = mesh.p.T[mesh.t.T]
    transform = np.empty((len(x), 4, 4), dtype=float)
    transform[:, 0, :] = x[:, :, 0]
    transform[:, 1, :] = x[:, :, 1]
    transform[:, 2, :] = x[:, :, 2]
    transform[:, 3, :] = 1.0
    inverse = np.linalg.inv(transform)
    gradients = inverse[:, :, :3]
    displacement = np.asarray(displacement, dtype=float).reshape(-1, 3)
    element_displacement = displacement[mesh.t.T]
    displacement_gradient = np.einsum("eni,enj->eij", element_displacement, gradients, optimize=True)
    strain_tensor = 0.5 * (displacement_gradient + np.transpose(displacement_gradient, (0, 2, 1)))
    trace_strain = np.trace(strain_tensor, axis1=1, axis2=2)
    stress = lam * trace_strain[:, None, None] * np.eye(3)[None, :, :] + 2.0 * mu * strain_tensor
    stress = rotate_stress_to_print_frame(stress, print_rotate_x_deg)
    sxx, syy, szz = stress[:, 0, 0], stress[:, 1, 1], stress[:, 2, 2]
    sxy, syz, szx = stress[:, 0, 1], stress[:, 1, 2], stress[:, 2, 0]
    vm = np.sqrt(0.5 * ((sxx - syy) ** 2 + (syy - szz) ** 2 + (szz - sxx) ** 2) + 3.0 * (sxy**2 + syz**2 + szx**2))
    return {
        "stress": stress,
        "vm": vm,
        "sz": np.abs(szz),
        "tz": np.sqrt(szx**2 + syz**2),
        "sxx": sxx,
        "syy": syy,
        "szz": szz,
        "sxy": sxy,
        "syz": syz,
        "szx": szx,
    }


def validate_fast_stress():
    """Compare exact element stress recovery with scikit-fem sym_grad quadrature."""
    points = np.array([[0.0, 1.0, 0.2, 0.1], [0.0, 0.1, 1.0, 0.2], [0.0, 0.1, 0.2, 1.0]])
    tets = np.array([[0], [1], [2], [3]])
    mesh = skfem.MeshTet(points, tets)
    basis, _matrix, lam, mu = assemble_elasticity_reference(mesh, E_BULK)
    displacement = np.array([
        0.10, -0.20, 0.30,
        -0.15, 0.05, 0.25,
        0.20, 0.12, -0.08,
        -0.05, 0.18, 0.11,
    ])
    uh = basis.interpolate(displacement)
    eps = sym_grad(uh)
    tr_eps = trace(eps)
    reference = (lam * np.einsum("ij,kl->ijkl", np.eye(3), tr_eps) + 2.0 * mu * eps).mean(axis=-1)
    fast = element_stress_state(mesh, displacement, E_BULK)["stress"][0]
    reference_matrix = reference[:, :, 0]
    rotation_probe = np.zeros((1, 3, 3))
    rotation_probe[0] = np.diag((1.0, 2.0, 3.0))
    rotated_probe = rotate_stress_to_print_frame(rotation_probe, 90.0)[0]
    rotation_expected = np.diag((1.0, 3.0, 2.0))
    rotation_error = float(np.max(np.abs(rotated_probe - rotation_expected)))
    exact_error = float(np.max(np.abs(reference_matrix - fast)))
    return {
        "pass": bool(exact_error < 1e-8 and rotation_error < 1e-10),
        "max_abs_difference": exact_error,
        "print_frame_rotation_max_abs_difference": rotation_error,
    }


def validate_fast_assembly():
    """Compare vectorized exact TetP1 assembly with scikit-fem quadrature."""
    points = np.array([[0.0, 1.0, 0.0, 0.0], [0.0, 0.0, 1.0, 0.0], [0.0, 0.0, 0.0, 1.0]])
    tets = np.array([[0], [1], [2], [3]])
    mesh = skfem.MeshTet(points, tets)
    basis, reference, _lam, _mu = assemble_elasticity_reference(mesh, E_BULK)
    fast = assemble_stiffness_fast(mesh, E_BULK, chunk_elements=1)
    difference = reference - fast
    max_abs = float(np.max(np.abs(difference.data))) if difference.nnz else 0.0

    constrained = np.arange(min(6, fast.shape[0]), dtype=int)
    original = fast.copy()
    constrained_fast, original_rows = apply_dirichlet_constraints(fast, constrained)
    reference_constrained = original.toarray()
    reference_constrained[constrained, :] = 0.0
    reference_constrained[:, constrained] = 0.0
    reference_constrained[constrained, constrained] = 1.0
    constraint_error = float(np.max(np.abs(constrained_fast.toarray() - reference_constrained)))
    row_error = float(np.max(np.abs(original_rows.toarray() - original[constrained, :].toarray())))
    return {
        "pass": bool(max_abs < 1e-8 and constraint_error < 1e-12 and row_error < 1e-12),
        "max_abs_difference": max_abs,
        "constraint_max_abs_difference": constraint_error,
        "constraint_row_max_abs_difference": row_error,
        "basis_dofs": int(basis.N),
    }


def assemble_elasticity_reference(mesh, elastic_modulus: float):
    lam = elastic_modulus * NU / ((1.0 + NU) * (1.0 - 2.0 * NU))
    mu = elastic_modulus / (2.0 * (1.0 + NU))
    element = skfem.ElementVector(skfem.ElementTetP1())
    basis = skfem.Basis(mesh, element)

    @skfem.BilinearForm
    def stiffness_form(u, v, _w):
        eps_u, eps_v = sym_grad(u), sym_grad(v)
        return lam * trace(eps_u) * trace(eps_v) + 2.0 * mu * np.einsum("ij...,ij...->...", eps_u, eps_v)

    matrix = stiffness_form.assemble(basis)
    return basis, matrix, lam, mu


def assemble_elasticity(mesh, elastic_modulus: float):
    lam = elastic_modulus * NU / ((1.0 + NU) * (1.0 - 2.0 * NU))
    mu = elastic_modulus / (2.0 * (1.0 + NU))
    element = skfem.ElementVector(skfem.ElementTetP1())
    basis = skfem.Basis(mesh, element)
    matrix = assemble_stiffness_fast(mesh, elastic_modulus)
    return basis, matrix, lam, mu


def solve_linear(mesh, elastic_modulus: float, rhs, constrained_dofs):
    """Solve one fixed-support linear elasticity case.

    Body structural screening has physical fixed supports, so it uses ordinary
    DOF constraints rather than the self-equilibrated free-body system used for
    drop screening.
    """
    basis, matrix, lam, mu = assemble_elasticity(mesh, elastic_modulus)
    rhs = np.asarray(rhs, dtype=float)
    constrained = np.asarray(constrained_dofs, dtype=int)
    free = np.setdiff1d(np.arange(basis.N), constrained)
    displacement = np.zeros(basis.N)
    started = time.time()
    factor = splu(matrix[free][:, free].tocsc())
    factor_seconds = time.time() - started
    started = time.time()
    displacement[free] = factor.solve(rhs[free])
    solve_seconds = time.time() - started

    state = element_stress_state(mesh, displacement, elastic_modulus)
    vm = state["vm"]
    sz = state["sz"]
    tz = state["tz"]
    element_volumes = tetra_volumes(mesh)

    reaction = matrix @ displacement - rhs
    reaction3 = reaction.reshape(-1, 3)
    constrained_nodes = sorted(set(int(index // 3) for index in constrained))
    reaction_sum = reaction3[constrained_nodes].sum(axis=0) if constrained_nodes else np.zeros(3)
    free_residual = float(np.linalg.norm(reaction[free], ord=np.inf)) if len(free) else 0.0
    return {
        "u": displacement.reshape(-1, 3),
        "vm": vm,
        "sz": sz,
        "tz": tz,
        "element_volumes": element_volumes,
        "factor_seconds": factor_seconds,
        "solve_seconds": solve_seconds,
        "applied_force_sum_n": rhs.reshape(-1, 3).sum(axis=0),
        "fixed_reaction_sum_n": reaction_sum,
        "free_residual_inf_n": free_residual,
        "degrees_of_freedom": int(basis.N),
    }


def rigid_mode_basis(points):
    """Six independent rigid-body displacement modes in node-major DOF order."""
    points = np.asarray(points, dtype=float)
    center = points.mean(axis=0)
    relative = points - center
    basis = np.zeros((3 * len(points), 6), dtype=float)
    basis[0::3, 0] = 1.0
    basis[1::3, 1] = 1.0
    basis[2::3, 2] = 1.0
    basis[1::3, 3] = -relative[:, 2]
    basis[2::3, 3] = relative[:, 1]
    basis[0::3, 4] = relative[:, 2]
    basis[2::3, 4] = -relative[:, 0]
    basis[0::3, 5] = -relative[:, 1]
    basis[1::3, 5] = relative[:, 0]
    norms = np.linalg.norm(basis, axis=0)
    if np.any(norms <= 0.0):
        raise RuntimeError("degenerate rigid mode basis")
    return basis / norms[None, :]


def apply_dirichlet_constraints(matrix, constrained_dofs):
    """Constrain a CSR stiffness matrix in place and retain the original rows.

    Only six rigid-mode DOFs are constrained.  Copying the complete sparse
    matrix merely to delete those rows/columns was a large avoidable peak-memory
    cost on the finest shell mesh.  The displaced fixed DOFs are exactly zero,
    so zeroing their rows/columns in the already-assembled CSR matrix leaves all
    free-row matrix-vector products unchanged.  The six original rows are kept
    separately for exact reaction recovery.
    """
    constrained = np.asarray(constrained_dofs, dtype=int)
    constrained_matrix = matrix.tocsr(copy=False)
    original_rows = constrained_matrix[constrained, :].copy()
    constrained_matrix.data[np.isin(constrained_matrix.indices, constrained)] = 0.0
    for dof in constrained:
        start, end = constrained_matrix.indptr[dof], constrained_matrix.indptr[dof + 1]
        constrained_matrix.data[start:end] = 0.0
        row_indices = constrained_matrix.indices[start:end]
        diagonal_position = int(np.searchsorted(row_indices, dof)) + start
        if diagonal_position >= end or constrained_matrix.indices[diagonal_position] != dof:
            raise RuntimeError(f"stiffness matrix diagonal entry is missing at constrained DOF {dof}")
        constrained_matrix.data[diagonal_position] = 1.0
    return constrained_matrix, original_rows


def prepare_linear(mesh, elastic_modulus: float, constrained_dofs=None):
    """Assemble the elasticity matrix and build a reusable AMG preconditioner.

    Dense mean-rigid-mode saddle rows were physically attractive but destroyed
    sparse-direct fill-in.  Instead, six independent point DOFs remove only the
    rigid nullspace.  QR-pivoted normalized rigid modes keep that selection
    well conditioned.  Because the balanced impact load is self-equilibrated,
    their reactions are numerically zero (verified on every solve), so they do
    not become load-bearing artificial supports.  The positive-definite system
    is solved by smoothed-aggregation AMG with the rigid modes as near-nullspace
    candidates.  Eight energy-minimization iterations were the measured time
    optimum against 2/12/16 on the production coarse core mesh.  The same
    preconditioner is reused for all patch load cases on
    the mesh.
    """
    started = time.time()
    basis, matrix, lam, mu = assemble_elasticity(mesh, elastic_modulus)
    assembly_seconds = time.time() - started
    if constrained_dofs is None:
        constrained, constraint_nodes = rigid_constraint_dofs(mesh.p.T)
        constraint_nodes = list(constraint_nodes)
    else:
        constrained = np.asarray(constrained_dofs, dtype=int)
        constraint_nodes = sorted(set(int(index // 3) for index in constrained))
    constrained_matrix, original_rows = apply_dirichlet_constraints(matrix, constrained)
    rigid_basis = rigid_mode_basis(mesh.p.T)
    rigid_selection_condition = float(np.linalg.cond(rigid_basis[constrained, :])) if len(constrained) == 6 else None
    bsr_matrix = constrained_matrix.tobsr(blocksize=(3, 3))
    # The constrained CSR and its BSR copy have identical numerical action on
    # every admissible displacement because the constrained displacement entries
    # are exactly zero.  Keep only the BSR operator for both the solve and the
    # equilibrium audit; retaining both sparse formats measurably multiplied
    # peak memory on the fine shell meshes.
    del matrix, constrained_matrix
    started = time.time()
    multigrid = pyamg.smoothed_aggregation_solver(
        bsr_matrix,
        B=rigid_basis,
        smooth=("energy", {"maxiter": 8}),
        # Forward pre-smoothing followed by the adjoint backward post-sweep keeps
        # the multigrid cycle symmetric for CG.  Against the symmetric/symmetric
        # default it measured the same 99.5-percentile stresses to 1e-7 MPa while
        # reducing setup+solve time on the production medium front mesh from
        # 41.58 s to 39.55 s; block-Jacobi was slower (51.42 s).
        presmoother=("block_gauss_seidel", {"sweep": "forward"}),
        postsmoother=("block_gauss_seidel", {"sweep": "backward"}),
        max_levels=20,
    )
    setup_seconds = time.time() - started
    return {
        "basis": basis,
        "matrix": bsr_matrix,
        "original_rows": original_rows,
        "constrained_matrix": bsr_matrix,
        "lam": lam,
        "mu": mu,
        "multigrid": multigrid,
        "preconditioner": multigrid.aspreconditioner(),
        "constrained_dofs": np.asarray(constrained, dtype=int),
        "constraint_nodes": constraint_nodes,
        "rigid_selection_condition": rigid_selection_condition,
        "assembly_seconds": assembly_seconds,
        "setup_seconds": setup_seconds,
    }


def solve_prepared(mesh, prepared, rhs, initial_displacement=None, print_rotate_x_deg: float = 0.0, solver_rtol: float = 1e-6):
    basis = prepared["basis"]
    matrix = prepared["matrix"]
    lam = prepared["lam"]
    mu = prepared["mu"]
    constrained = prepared["constrained_dofs"]
    fixed_mask = np.zeros(basis.N, dtype=bool)
    fixed_mask[constrained] = True
    constrained_rhs = np.asarray(rhs, dtype=float).copy()
    constrained_rhs[fixed_mask] = 0.0
    iterations = [0]

    def count_iteration(_xk):
        iterations[0] += 1

    started = time.time()
    displacement, cg_info = cg(
        prepared["constrained_matrix"],
        constrained_rhs,
        M=prepared["preconditioner"],
        x0=initial_displacement,
        rtol=solver_rtol,
        atol=0.0,
        maxiter=500,
        callback=count_iteration,
    )
    solve_seconds = time.time() - started
    constrained_residual = prepared["constrained_matrix"] @ displacement - constrained_rhs
    denominator = max(float(np.linalg.norm(constrained_rhs)), 1e-30)
    solver_relative_residual = float(np.linalg.norm(constrained_residual) / denominator)
    if cg_info != 0 or solver_relative_residual > 3.0 * solver_rtol:
        raise RuntimeError(
            f"AMG preconditioned CG did not meet the solver tolerance: info={cg_info}, "
            f"relative_residual={solver_relative_residual}, iterations={iterations[0]}"
        )

    started = time.time()
    state = element_stress_state(mesh, displacement, 2.0 * mu * (1.0 + NU), print_rotate_x_deg=print_rotate_x_deg)
    stress_seconds = time.time() - started
    szz = state["szz"]
    szx = state["szx"]
    syz = state["syz"]
    vm = state["vm"]
    sz = state["sz"]
    tz = state["tz"]
    element_centroids = mesh.p[:, mesh.t].mean(axis=1).T
    element_volumes = tetra_volumes(mesh)
    hotspot_order = np.argsort(vm)[-12:][::-1]
    hotspots = [
        {
            "element": int(index),
            "centroid_mm": [round(float(v), 4) for v in element_centroids[index]],
            "volume_mm3": round(float(element_volumes[index]), 6),
            "vm_MPa": round(float(vm[index]), 5),
            "szz_print_MPa": round(float(szz[index]), 5),
            "szx_print_MPa": round(float(szx[index]), 5),
            "syz_print_MPa": round(float(syz[index]), 5),
        }
        for index in hotspot_order
    ]

    equilibrium_residual = matrix @ displacement - rhs
    equilibrium_residual[constrained] = prepared["original_rows"] @ displacement - rhs[constrained]
    residual3 = np.asarray(equilibrium_residual).reshape(-1, 3)
    constrained_nodes = prepared["constraint_nodes"]
    reaction_sum = residual3[constrained_nodes].sum(axis=0) if constrained_nodes else np.zeros(3)
    constraint_reaction_max = float(np.max(np.abs(equilibrium_residual[constrained]))) if len(constrained) else 0.0
    free_residual = float(np.linalg.norm(equilibrium_residual[~fixed_mask], ord=np.inf)) if np.any(~fixed_mask) else 0.0
    return {
        "u": displacement.reshape(-1, 3),
        "displacement_vector": displacement,
        "vm": vm,
        "sz": sz,
        "tz": tz,
        "element_volumes": element_volumes,
        "solve_seconds": solve_seconds,
        "stress_seconds": stress_seconds,
        "assembly_seconds": prepared["assembly_seconds"],
        "setup_seconds": prepared["setup_seconds"],
        "solver_iterations": int(iterations[0]),
        "solver_rtol": solver_rtol,
        "solver_relative_residual": solver_relative_residual,
        "rigid_selection_condition": prepared["rigid_selection_condition"],
        "applied_force_sum_n": rhs.reshape(-1, 3).sum(axis=0),
        "fixed_reaction_sum_n": reaction_sum,
        "constraint_reaction_max_n": constraint_reaction_max,
        "free_residual_inf_n": free_residual,
        "degrees_of_freedom": int(basis.N),
        "stress_hotspots": hotspots,
    }


def weighted_percentile(values, weights, quantile: float):
    values = np.asarray(values, dtype=float)
    weights = np.asarray(weights, dtype=float)
    order = np.argsort(values)
    sorted_values = values[order]
    cumulative = np.cumsum(weights[order])
    cutoff = (quantile / 100.0) * cumulative[-1]
    return float(sorted_values[np.searchsorted(cumulative, cutoff, side="left")])


def percentile995(values, weights=None):
    if weights is None:
        return float(np.percentile(values, 99.5))
    return weighted_percentile(values, weights, 99.5)


def boundary_faces(mesh):
    """Return the boundary triangular faces of a tetrahedral mesh."""
    tets = mesh.t.T
    corners = ((0, 1, 2), (0, 1, 3), (0, 2, 3), (1, 2, 3))
    all_faces = np.concatenate([tets[:, corner] for corner in corners], axis=0)
    unique, counts = np.unique(np.sort(all_faces, axis=1), axis=0, return_counts=True)
    return unique[counts == 1]


def boundary_faces_oriented(mesh):
    """Return outward-oriented boundary triangular faces of a tetrahedral mesh.

    Sorting face vertices (as needed for uniqueness) destroys orientation, so
    orientation is recovered from the tetrahedron on the interior side: the
    outward normal is the geometric face normal pointing away from the
    tetrahedron's opposite vertex.  The extraction is vectorized because the
    production drop meshes contain hundreds of thousands of tetrahedra.
    """
    tets = mesh.t.T
    points = mesh.p.T
    corners = np.asarray(((0, 1, 2, 3), (0, 1, 3, 2), (0, 2, 3, 1), (1, 2, 3, 0)), dtype=np.int64)
    oriented_faces = np.concatenate([tets[:, corner[:3]] for corner in corners], axis=0)
    opposite_nodes = np.concatenate([tets[:, corner[3]] for corner in corners], axis=0)
    # Lexicographic row-wise np.unique dominates boundary extraction on fine
    # meshes.  Node indices fit comfortably in 21 bits for the production mesh
    # sizes, so count sorted triangular faces with exact integer keys instead;
    # this is identical keying, not an approximate spatial hash.
    sorted_faces = np.sort(oriented_faces, axis=1).astype(np.uint64)
    max_node = int(sorted_faces.max()) if len(sorted_faces) else 0
    bits = max(1, int(max_node).bit_length())
    if 3 * bits > 63:
        raise RuntimeError("mesh has too many nodes for exact 63-bit boundary face keys")
    keys = (sorted_faces[:, 0] << (2 * bits)) | (sorted_faces[:, 1] << bits) | sorted_faces[:, 2]
    unique, first_indices, counts = np.unique(keys, return_index=True, return_counts=True)
    boundary_indices = first_indices[counts == 1]
    faces = oriented_faces[boundary_indices]
    opposite = opposite_nodes[boundary_indices]
    p0 = points[faces[:, 0]]
    p1 = points[faces[:, 1]]
    p2 = points[faces[:, 2]]
    centroids = (p0 + p1 + p2) / 3.0
    normals = np.cross(p1 - p0, p2 - p0)
    flip = np.sum(normals * (points[opposite] - centroids), axis=1) > 0.0
    normals[flip] *= -1.0
    return faces, normals


def oriented_source_stl(part: str, rotate_x_deg: float) -> trimesh.Trimesh:
    mesh = trimesh.load(OUT_DIR / f"{part}.stl", force="mesh")
    if rotate_x_deg:
        mesh.apply_transform(trimesh.transformations.rotation_matrix(math.radians(rotate_x_deg), [1.0, 0.0, 0.0]))
    mesh.apply_translation([0.0, 0.0, -mesh.bounds[0][2]])
    return mesh


def project_smooth_contact_weights(base_weights, constraint_matrix, constraint_target):
    """Project smooth contact weights under three equality constraints.

    SLSQP treated this as a dense thousand-variable nonlinear problem and was
    the dominant cost after meshing.  The quadratic program is strictly convex
    with only force/x-moment/y-moment constraints, so solve its small active-set
    KKT system directly.  Every returned result is checked against the KKT
    residual, nonnegativity, and exact equilibrium before use.
    """
    base_weights = np.asarray(base_weights, dtype=float)
    constraint_matrix = np.asarray(constraint_matrix, dtype=float)
    constraint_target = np.asarray(constraint_target, dtype=float)
    scale = base_weights + 1e-12 * max(1.0, base_weights.max())
    active = np.zeros(len(base_weights), dtype=bool)
    tolerance = 1e-11 * max(1.0, float(np.max(np.abs(base_weights))))

    for _iteration in range(1000):
        free_ids = np.flatnonzero(~active)
        free_matrix = constraint_matrix[:, free_ids]
        free_base = base_weights[free_ids]
        free_scale = scale[free_ids]
        kkt_matrix = (free_matrix * free_scale[None, :]) @ free_matrix.T
        target = constraint_target - free_matrix @ free_base
        try:
            multipliers = np.linalg.solve(kkt_matrix, target)
        except np.linalg.LinAlgError:
            multipliers = np.linalg.lstsq(kkt_matrix, target, rcond=None)[0]
        free_weights = free_base + free_scale * (free_matrix.T @ multipliers)
        negative = free_weights < -tolerance
        if np.any(negative):
            active[free_ids[negative]] = True
            continue

        weights = np.zeros_like(base_weights)
        weights[free_ids] = free_weights
        boundary_multipliers = (weights - base_weights) / scale + constraint_matrix.T @ multipliers
        releasing = active & (boundary_multipliers < -tolerance / max(1.0, float(base_weights.max())))
        if not np.any(releasing):
            equilibrium_error = constraint_matrix @ weights - constraint_target
            active_multiplier_min = float(np.min(boundary_multipliers[active])) if np.any(active) else 0.0
            if (
                np.max(np.abs(equilibrium_error)) <= 1e-9
                and float(weights.min()) >= -tolerance
                and active_multiplier_min >= -tolerance / max(1.0, float(base_weights.max()))
            ):
                return weights, equilibrium_error
            raise RuntimeError(
                "active-set contact projection failed KKT validation: "
                f"equilibrium={equilibrium_error}, min_weight={weights.min()}, min_boundary_multiplier={active_multiplier_min}"
            )
        active_ids = np.flatnonzero(active)
        active[active_ids[np.argmin(boundary_multipliers[active_ids])]] = False
    raise RuntimeError("active-set contact projection did not converge in 1000 iterations")


def add_balanced_contact_pressure(mesh, rhs, total_force_n: float, patch_height_mm: float, center_xy):
    """Add upward contact pressure statically balanced against body inertia.

    A fixed-node patch creates a mesh-dependent artificial singularity.  This
    instead distributes contact force over bottom boundary triangles.  A bounded
    quadratic projection keeps the nonnegative pressure smooth while making the
    resultant exactly collinear with the volume centroid in x/y, so vertical-force
    and in-plane-moment equilibrium is satisfied without using the rigid-body
    constraints as load-bearing contact.
    """
    points = mesh.p.T
    faces, normals = boundary_faces_oriented(mesh)
    p0 = points[faces[:, 0]]
    p1 = points[faces[:, 1]]
    p2 = points[faces[:, 2]]
    centroids = (p0 + p1 + p2) / 3.0
    areas = np.linalg.norm(normals, axis=1) / 2.0
    normal_z = normals[:, 2] / np.maximum(np.linalg.norm(normals, axis=1), 1e-30)
    selected = (centroids[:, 2] <= patch_height_mm) & (areas > 0.0) & (normal_z < -0.2)
    faces = faces[selected]
    centroids = centroids[selected]
    areas = areas[selected]
    if len(faces) < 3:
        raise RuntimeError(f"contact patch has only {len(faces)} boundary triangles")

    # A quadratic vertical falloff removes the artificial pressure jump at the
    # top edge of the patch; a hard cutoff is a load-introduction singularity
    # rather than impact physics.  Near the rim of an asymmetric shell the
    # simple linearly modulated pressure used previously had to become negative
    # to reach the part centroid.  Clipping those negative values silently
    # violated moment equilibrium and dumped the error into the rigid-mode
    # constraints.  Solve the small bounded quadratic projection instead: keep
    # the pressure as close as possible to the smooth area-weighted distribution
    # while satisfying vertical force and both in-plane moment equations exactly
    # with nonnegative contact pressure.
    falloff = np.clip(1.0 - centroids[:, 2] / patch_height_mm, 0.0, 1.0) ** 2
    base_weights = areas * falloff
    keep = base_weights > 1e-12 * max(1.0, base_weights.max())
    faces = faces[keep]
    centroids = centroids[keep]
    areas = areas[keep]
    base_weights = base_weights[keep]

    constraint_matrix = np.vstack((np.ones(len(base_weights)), centroids[:, 0], centroids[:, 1]))
    constraint_target = np.array([1.0, float(center_xy[0]), float(center_xy[1])])
    normalized_weights, equilibrium_error = project_smooth_contact_weights(base_weights, constraint_matrix, constraint_target)
    weights = normalized_weights * total_force_n
    for face, weight in zip(faces, weights):
        rhs[3 * face + 2] += weight / 3.0
    contact_centroid = (centroids * weights[:, None]).sum(axis=0) / weights.sum()
    pressure_tolerance_n = max(1e-9 * total_force_n, 1e-12)
    return {
        "contact_triangles": int(len(faces)),
        "contact_area_mm2": float(areas.sum()),
        "contact_pressure_positive": bool(weights.min() > 0.0),
        "contact_pressure_nonnegative": bool(weights.min() >= -pressure_tolerance_n),
        "contact_pressure_min_n": float(weights.min()),
        "contact_pressure_tolerance_n": float(pressure_tolerance_n),
        "contact_pressure_min_max_ratio": float(weights.min() / weights.max()),
        "contact_centroid_error_xy_mm": contact_centroid[:2] - np.asarray(center_xy, dtype=float),
    }


def rigid_constraint_dofs(points):
    """Select six well-conditioned independent DOFs that remove only rigid motion."""
    basis = rigid_mode_basis(points)
    _q, _r, pivots = qr(basis.T, pivoting=True)
    selected = np.sort(pivots[:6]).astype(int)
    nodes = sorted(set((selected // 3).tolist()))
    return selected, nodes

def add_screw_transfer_load(mesh, rhs, transfer_force_n: float, screw_angles_deg, mesh_frame):
    """Distribute screw-transferred vertical impact load over fixed-size neck patches.

    The radial M2 screws introduce load into the shell through small but finite
    neck/hole bearing regions.  Concentrating the force at one or two nodes
    would create a load-introduction singularity, so each screw load is spread
    over a fixed millimetre-scale cylindrical patch around its hole.  The patch
    size is a modeling input; it does not shrink with mesh refinement.
    """
    if transfer_force_n <= 0.0:
        return {"screw_nodes": 0, "screw_center_mm": None}
    points = mesh.p.T
    points_cad = mesh_points_to_cad(points, mesh_frame) if mesh_frame is not None else points
    angles = np.degrees(np.arctan2(points_cad[:, 1], points_cad[:, 0])) % 360.0
    radii = np.hypot(points_cad[:, 0], points_cad[:, 1])
    selections = []
    centers_mesh = []
    for screw_angle in screw_angles_deg:
        angular_error = np.abs((angles - float(screw_angle) + 180.0) % 360.0 - 180.0)
        selected = np.flatnonzero(
            (np.abs(points_cad[:, 2] - head_cad.P.shell_screw_z) < 1.5)
            & (angular_error < 6.0)
            & (radii > 29.0)
        )
        if len(selected) < 4:
            raise RuntimeError(f"screw transfer patch at {screw_angle} deg has only {len(selected)} nodes")
        selections.append(selected)
        centers_mesh.append(points[selected].mean(axis=0))
    per_screw_force = transfer_force_n / len(selections)
    for selected in selections:
        rhs[3 * selected + 2] -= per_screw_force / len(selected)
    return {
        "screw_nodes": int(sum(len(selected) for selected in selections)),
        "screw_center_mm": np.mean(np.asarray(centers_mesh), axis=0),
    }


def solve_case(
    part: str,
    spec: dict,
    mass_g: float,
    patch_height_mm: float,
    mesh_pair: tuple[float, float],
    mesh=None,
    prepared=None,
    constrained=None,
    mesh_seconds: float = 0.0,
    mesh_frame=None,
    initial_displacement=None,
    screw_transfer_fraction=None,
    solver_rtol: float = 1e-6,
):
    if mesh is None:
        mesh, mesh_seconds, mesh_frame = mesh_step(spec["step"], mesh_pair[0], mesh_pair[1], spec["rotate_x_deg"], spec.get("local_mesh_boxes"))
    kinetic_energy_j = mass_g / 1000.0 * 9.81 * DROP_HEIGHT_M
    peak_force_n = 2.0 * kinetic_energy_j / WOOD_STOP_M
    self_force_n = peak_force_n * spec["force_fraction"]
    transfer_fraction = screw_transfer_fraction
    if transfer_fraction is None:
        transfer_fraction = spec.get("screw_transfer_design_fraction", 0.0)
    transferable_fraction = spec.get("screw_transferable_force_fraction", 0.0)
    transfer_force_n = peak_force_n * transferable_fraction * transfer_fraction
    rhs, volume_mm3 = volume_distributed_force(mesh, self_force_n)
    volume_centroid = mesh_volume_centroid(mesh)
    screw = add_screw_transfer_load(mesh, rhs, transfer_force_n, spec.get("screw_angles_deg", ()), mesh_frame)
    force_wood_n = self_force_n + transfer_force_n
    if transfer_force_n > 0.0:
        contact_center_xy = (
            self_force_n * volume_centroid[:2] + transfer_force_n * screw["screw_center_mm"][:2]
        ) / force_wood_n
    else:
        contact_center_xy = volume_centroid[:2]
    contact = add_balanced_contact_pressure(mesh, rhs, force_wood_n, patch_height_mm, contact_center_xy)
    constraint_nodes = []
    if prepared is None:
        prepared = prepare_linear(mesh, E_BULK * spec["e_factor"])
    result = solve_prepared(mesh, prepared, rhs, initial_displacement=initial_displacement, print_rotate_x_deg=spec.get("print_rotate_x_deg", 0.0), solver_rtol=solver_rtol)
    if mesh_frame is not None:
        for hotspot in result["stress_hotspots"]:
            hotspot["centroid_mm"] = [round(float(v), 4) for v in mesh_points_to_cad(np.asarray([hotspot["centroid_mm"]], dtype=float), mesh_frame)[0]]
    vm995 = percentile995(result["vm"], result["element_volumes"])
    sz995 = percentile995(result["sz"], result["element_volumes"])
    tz995 = percentile995(result["tz"], result["element_volumes"])
    xy_utilization = vm995 / SIGMA_Y_XY
    z_normal_utilization = sz995 / SIGMA_Y_Z
    z_shear_utilization = tz995 / TAU_Y_Z
    z_interlayer_utilization = max(z_normal_utilization, z_shear_utilization)
    sf_wood = min(
        SIGMA_Y_XY / max(vm995, 1e-9),
        SIGMA_Y_Z / max(sz995, 1e-9),
        TAU_Y_Z / max(tz995, 1e-9),
    )
    # force_concrete/force_wood is exactly two for equal mass/height because
    # both are peak-energy forces proportional to 1/stopping distance.
    sf_concrete = sf_wood / 2.0
    return {
        "part": part,
        "mesh_hmin_mm": mesh_pair[0],
        "mesh_hmax_mm": mesh_pair[1],
        "nodes": int(len(mesh.p.T)),
        "tetrahedra": int(len(mesh.t.T)),
        "degrees_of_freedom": result["degrees_of_freedom"],
        "solid_mesh_volume_mm3": round(volume_mm3, 5),
        "mesh_seconds": round(mesh_seconds, 5),
        "assembly_seconds": round(result["assembly_seconds"], 5),
        "setup_seconds": round(result["setup_seconds"], 5),
        "solve_seconds": round(result["solve_seconds"], 5),
        "stress_seconds": round(result["stress_seconds"], 5),
        "solver_iterations": result["solver_iterations"],
        "solver_rtol": result["solver_rtol"],
        "solver_relative_residual": result["solver_relative_residual"],
        "rigid_selection_condition": round(result["rigid_selection_condition"], 5) if result["rigid_selection_condition"] is not None else None,
        "solver": "smoothed-aggregation AMG preconditioned CG; preconditioner reused for repeated contact-patch load cases on the same mesh",
        "patch_height_mm": patch_height_mm,
        "contact_triangles": contact["contact_triangles"],
        "contact_area_mm2": round(contact["contact_area_mm2"], 5),
        "contact_pressure_nonnegative": contact["contact_pressure_nonnegative"],
        "contact_pressure_min_n": contact["contact_pressure_min_n"],
        "contact_pressure_min_max_ratio": round(contact["contact_pressure_min_max_ratio"], 6),
        "contact_centroid_error_xy_mm": [round(float(v), 10) for v in contact["contact_centroid_error_xy_mm"]],
        "constraint_nodes": 6,
        "force_wood_n": round(float(force_wood_n), 5),
        "self_force_wood_n": round(float(self_force_n), 5),
        "screw_transfer_force_wood_n": round(float(transfer_force_n), 5),
        "screw_transfer_fraction": round(float(transfer_fraction), 5),
        "screw_transfer_nodes": int(screw["screw_nodes"]),
        "vm995_MPa": round(float(vm995), 5),
        "sz995_MPa": round(float(sz995), 5),
        "tz995_MPa": round(float(tz995), 5),
        "xy_utilization": round(float(xy_utilization), 7),
        "z_normal_utilization": round(float(z_normal_utilization), 7),
        "z_shear_utilization": round(float(z_shear_utilization), 7),
        "z_interlayer_utilization": round(float(z_interlayer_utilization), 7),
        "max_displacement_mm": round(float(np.linalg.norm(result["u"], axis=1).max()), 5),
        "SF_wood": round(float(sf_wood), 5),
        "SF_concrete": round(float(sf_concrete), 5),
        "force_balance_error_n": round(float(np.linalg.norm(result["applied_force_sum_n"], ord=np.inf)), 8),
        "constraint_reaction_max_n": result["constraint_reaction_max_n"],
        "free_residual_inf_n": result["free_residual_inf_n"],
        "stress_hotspots": result["stress_hotspots"],
        "_displacement_vector": result["displacement_vector"].copy(),
        "pass_SF_concrete_gt_1": bool(
            sf_concrete > 1.0
            and result["constraint_reaction_max_n"] < max(1e-8 * force_wood_n, 1e-9)
            and result["free_residual_inf_n"] < max(1e-7 * force_wood_n, 1e-8)
            and contact["contact_pressure_nonnegative"]
        ),
    }


def solve_mesh_family(part: str, spec: dict, mass_g: float, mesh_pair: tuple[float, float], mesh_index: int):
    """Mesh/precondition once and solve all load cases belonging to that mesh."""
    mesh, mesh_seconds, mesh_frame = mesh_step(spec["step"], mesh_pair[0], mesh_pair[1], spec["rotate_x_deg"], spec.get("local_mesh_boxes"))
    prepared = prepare_linear(mesh, E_BULK * spec["e_factor"])
    if mesh_index == 0:
        transfer_cases = list(spec.get("screw_transfer_sensitivity_fractions", (0.0,)))
        cases = [(patch, transfer) for patch in SENSITIVITY_PATCH_HEIGHTS_MM for transfer in transfer_cases]
    else:
        cases = [(CONTACT_PATCH_HEIGHT_MM, spec.get("screw_transfer_design_fraction", 0.0))]
    results = {}
    initial_displacement = None
    for patch, transfer in cases:
        row = solve_case(
            part,
            spec,
            mass_g,
            patch,
            mesh_pair,
            mesh=mesh,
            prepared=prepared,
            mesh_seconds=mesh_seconds,
            mesh_frame=mesh_frame,
            initial_displacement=initial_displacement,
            screw_transfer_fraction=transfer,
        )
        initial_displacement = row.pop("_displacement_vector")
        results[(patch, transfer)] = row
        # A warm start cannot weaken the independent CG convergence check; it
        # only reduces iterations because the load cases are close.
    return results

def solve_mesh_family_job(job):
    part, spec, mass_g, mesh_pair, mesh_index = job
    return job, solve_mesh_family(part, spec, mass_g, mesh_pair, mesh_index)


def main() -> int:
    inertia = json.loads(INERTIA_PATH.read_text())
    conservative_mass_g = float(inertia["conservative"]["mass_g"])
    component_mass = {row["name"]: float(row["mass_g"]) for row in inertia["conservative"]["components"]}
    # Impact-energy sharing follows the physically supported mass fractions of
    # the current assembly rather than stale hard-coded constants.  The core
    # carries everything except the two nonstructural cosmetic shells; each
    # shell row uses only its own mass fraction.
    PART_SPECS["aida_head_core_m15x3"]["force_fraction"] = (
        conservative_mass_g
        - component_mass["aida_head_cosmetic_front"]
        - component_mass["aida_head_cosmetic_rear"]
    ) / conservative_mass_g
    internal_force_fraction = PART_SPECS["aida_head_core_m15x3"]["force_fraction"]
    for shell_part in ("aida_head_cosmetic_front", "aida_head_cosmetic_rear"):
        PART_SPECS[shell_part]["force_fraction"] = component_mass[shell_part] / conservative_mass_g
        PART_SPECS[shell_part]["screw_transferable_force_fraction"] = internal_force_fraction
    rows = []
    convergence = {}
    sensitivity = {}
    total_started = time.time()

    jobs = []
    for part, spec in PART_SPECS.items():
        for index, mesh_pair in enumerate(spec["mesh_pairs"]):
            jobs.append((part, spec, conservative_mass_g, mesh_pair, index))

    mesh_families = {}
    # Both cosmetic shells can need a final 0.12 mm local refinement because
    # constant-strain tetrahedra converge slowly in the thin bending-dominated
    # neck/flare.  Run that expensive level adaptively: only when the normal
    # finest pair fails the same 5% gate, never as a speculative memory peak.
    # The scheduler submits a candidate as soon as that shell's fine result
    # exists; by then the smaller jobs have normally already released solver memory.
    extra_mesh_pairs = {
        "aida_head_cosmetic_front": (0.12, 0.28),
        "aida_head_cosmetic_rear": (0.12, 0.28),
    }
    extra_submitted = set()
    extra_not_needed = set()

    def design_row(part, index):
        spec = PART_SPECS[part]
        design_transfer = spec.get("screw_transfer_design_fraction", 0.0)
        return mesh_families[(part, index)][(CONTACT_PATCH_HEIGHT_MM, design_transfer)]

    def converged(coarse_row, fine_row):
        return utilization_converged(coarse_row, fine_row)

    with ProcessPoolExecutor(max_workers=len(jobs) + len(extra_mesh_pairs)) as pool:
        futures = {pool.submit(solve_mesh_family_job, job): job for job in jobs}
        pending = set(futures)
        while pending:
            done, pending = wait(pending, return_when=FIRST_COMPLETED)
            for future in done:
                job, family_rows = future.result()
                mesh_families[(job[0], job[4])] = family_rows

            for part, extra_pair in extra_mesh_pairs.items():
                if part in extra_submitted or part in extra_not_needed:
                    continue
                base_count = len(PART_SPECS[part]["mesh_pairs"])
                if (part, base_count - 2) not in mesh_families or (part, base_count - 1) not in mesh_families:
                    continue
                if converged(design_row(part, base_count - 2), design_row(part, base_count - 1)):
                    extra_not_needed.add(part)
                    continue
                extra_submitted.add(part)
                extra_job = (part, PART_SPECS[part], conservative_mass_g, extra_pair, base_count)
                future = pool.submit(solve_mesh_family_job, extra_job)
                futures[future] = extra_job
                pending.add(future)

    for part, extra_pair in extra_mesh_pairs.items():
        if part in extra_submitted:
            PART_SPECS[part]["mesh_pairs"] = tuple(PART_SPECS[part]["mesh_pairs"]) + (extra_pair,)

    solved = {}
    for part, spec in PART_SPECS.items():
        design_transfer = spec.get("screw_transfer_design_fraction", 0.0)
        for index, _mesh_pair in enumerate(spec["mesh_pairs"]):
            solved[(part, ("convergence", index))] = mesh_families[(part, index)][(CONTACT_PATCH_HEIGHT_MM, design_transfer)]
        for patch in SENSITIVITY_PATCH_HEIGHTS_MM:
            for transfer in spec.get("screw_transfer_sensitivity_fractions", (0.0,)):
                solved[(part, ("sensitivity", patch, transfer))] = mesh_families[(part, 0)][(patch, transfer)]

    for part, spec in PART_SPECS.items():
        coarse = solved[(part, ("convergence", len(spec["mesh_pairs"]) - 2))]
        fine = solved[(part, ("convergence", len(spec["mesh_pairs"]) - 1))]
        rows.extend(solved[(part, ("convergence", index))] for index in range(len(spec["mesh_pairs"])))
        for key in UTILIZATION_CONVERGENCE_KEYS:
            coarse_value = coarse[key]
            fine_value = fine[key]
            rel = abs(fine_value - coarse_value) / max(abs(fine_value), 1e-9)
            convergence.setdefault(part, {})[key + "_relative_change"] = round(float(rel), 6)
        material_keys = material_utilization_keys(fine)
        convergence[part]["material_utilization_keys"] = list(material_keys)
        convergence[part]["mesh_converged_lt_5_percent"] = all(
            convergence[part][key + "_relative_change"] < 0.05 for key in material_keys
        )
        sensitivity_rows = []
        for patch in SENSITIVITY_PATCH_HEIGHTS_MM:
            for transfer in spec.get("screw_transfer_sensitivity_fractions", (0.0,)):
                row = solved[(part, ("sensitivity", patch, transfer))]
                sensitivity_rows.append(
                    {
                        "patch_height_mm": patch,
                        "screw_transfer_fraction": row["screw_transfer_fraction"],
                        "vm995_MPa": row["vm995_MPa"],
                        "SF_concrete": row["SF_concrete"],
                        "max_displacement_mm": row["max_displacement_mm"],
                        "contact_triangles": row["contact_triangles"],
                        "screw_transfer_nodes": row["screw_transfer_nodes"],
                    }
                )
        sensitivity[part] = sensitivity_rows
        print(
            json.dumps(
                {
                    "part": part,
                    "fine": {k: fine[k] for k in ("nodes", "tetrahedra", "vm995_MPa", "SF_concrete", "pass_SF_concrete_gt_1")},
                    "mesh_convergence": convergence[part],
                },
                indent=2,
            ),
            flush=True,
        )

    assembly_validation = validate_fast_assembly()
    stress_validation = validate_fast_stress()
    all_pass = all(row["pass_SF_concrete_gt_1"] for row in rows if row["mesh_hmin_mm"] == min(pair[0] for pair in PART_SPECS[row["part"]]["mesh_pairs"]))
    all_pass = all_pass and all(item["mesh_converged_lt_5_percent"] for item in convergence.values()) and assembly_validation["pass"] and stress_validation["pass"]
    result = {
        "schema": "drop_fea_v6/v4",
        "generated_by": "cad/v6_verification/drop_fea_v6.py",
        "method": {
            "mesh": "gmsh tetrahedral mesh of hollow B-rep STEP geometry; no voxel filling",
            "solver": "vector TetP1 linear elasticity assembled by a validated exact vectorized constant-strain kernel; rigid modes removed by six independent point DOFs whose reactions are verified numerically zero; smoothed-aggregation AMG preconditioned CG; independent mesh/solve jobs parallelized across processes",
            "load": "downward physical-CAD d'Alembert inertial body force distributed in exact proportion to tetrahedron volume; stresses are rotated into each part's verified print frame before applying anisotropic PLA allowables, plus conservative screw-transferred core-supported impact force distributed over fixed-size neck patches on the cosmetic shells",
            "contact_patch": f"nonnegative smooth quadratic-projected pressure with quadratic edge falloff over outward/downward physical-bottom boundary triangles in the lowest {CONTACT_PATCH_HEIGHT_MM} mm of the untransformed CAD vertical frame; resultant force is exactly collinear with the part volume centroid in x/y",
            "drop_height_m": DROP_HEIGHT_M,
            "wood_stop_m": WOOD_STOP_M,
            "concrete_stop_m": CONCRETE_STOP_M,
            "force_model": "triangular peak force 2*mass*g*height/stopping_distance scaled by the physically supported mass fraction of each part",
            "material": {
                "E_bulk_MPa": E_BULK,
                "nu": NU,
                "sigma_y_xy_MPa": SIGMA_Y_XY,
                "sigma_y_z_MPa": SIGMA_Y_Z,
                "tau_y_z_MPa": TAU_Y_Z,
            },
            "effective_modulus_factors": {"structural_core": EFF_STRUCT, "cosmetic_shell": EFF_SHELL},
            "stress_percentile": 99.5,
            "pass_criterion": "fine-mesh SF_concrete > 1.0, final-refinement material failure-mode utilization change <5%, nonnegative contact pressure (zero boundary pressure allowed), converged CG residual, rigid-mode point reaction <1e-8 of impact force, and free residual <1e-7 of impact force",
            "limitations": [
                "Linear elasticity is comparative screening, not nonlinear dynamic impact/contact certification. Rigid-mode point constraints are admissible here only because the balanced load makes their measured reactions numerically zero; they are not a general fixed-support impact model.",
                "The cosmetic shell screw-transfer model is a conservative linear screening approximation: screw bearing is lumped into fixed-size neck patches, while nonlinear seam, boss, and core contact compliance is still not represented.",
                "The 1/2/4 mm patch sensitivity rows are reported because contact-patch size is a modeling input, not a measured impact result.",
            ],
        },
        "inputs": {
            "head_inertia_json": str(INERTIA_PATH),
            "mass_case": "conservative",
            "mass_g": conservative_mass_g,
            "parts": {part: {k: str(v) if isinstance(v, Path) else v for k, v in spec.items() if k in ("step", "rotate_x_deg", "print_rotate_x_deg", "force_fraction", "mesh_pairs", "load_model")} for part, spec in PART_SPECS.items()},
            "adaptive_refinement": {
                "candidates": extra_mesh_pairs,
                "submitted": sorted(extra_submitted),
                "not_needed": sorted(extra_not_needed),
            },
        },
        "assembly_validation": assembly_validation,
        "stress_validation": stress_validation,
        "rows": rows,
        "mesh_convergence": convergence,
        "contact_patch_sensitivity": sensitivity,
        "runtime_seconds": round(time.time() - total_started, 5),
        "pass_summary": {
            "fine_mesh_cases_pass": all(row["pass_SF_concrete_gt_1"] for row in rows if row["mesh_hmin_mm"] == min(pair[0] for pair in PART_SPECS[row["part"]]["mesh_pairs"])),
            "mesh_convergence_pass": all(item["mesh_converged_lt_5_percent"] for item in convergence.values()),
            "assembly_validation_pass": bool(assembly_validation["pass"]),
            "stress_validation_pass": bool(stress_validation["pass"]),
            "all_cases_pass": bool(all_pass),
        },
    }
    OUTPUT_PATH.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"output": str(OUTPUT_PATH), "pass_summary": result["pass_summary"], "runtime_seconds": result["runtime_seconds"]}, indent=2))
    return 0 if result["pass_summary"]["all_cases_pass"] else 2


if __name__ == "__main__":
    sys.exit(main())
