"""Regression tests for AIDA CAD assembled mating contact, clearance, and forbidden features.

Ensures that mated parts neither penetrate (> 0.05 mm) nor float apart with an
unintended air gap (the v4 BLOCKER-1 regression where upper_frame floated 1.25 mm
above lower_chassis at all four M3x10 bosses).
"""

from __future__ import annotations

import math
import pathlib
import sys

import numpy as np
import pytest

trimesh = pytest.importorskip("trimesh")
scipy_spatial = pytest.importorskip("scipy.spatial")
cKDTree = scipy_spatial.cKDTree

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
V5_STL_DIR = pathlib.Path("/workspace/aida-print-3mf/final_9parts_v5_20261231_stls")


def _min_surface_dist(a: "trimesh.Trimesh", b: "trimesh.Trimesh", n_samp: int = 5000) -> float:
    pa, _ = trimesh.sample.sample_surface(a, min(n_samp, max(1500, len(a.faces) * 2)))
    pb, _ = trimesh.sample.sample_surface(b, min(n_samp, max(1500, len(b.faces) * 2)))
    pa = np.vstack([pa, a.vertices])
    pb = np.vstack([pb, b.vertices])
    d_ab, _ = cKDTree(pb).query(pa, k=1)
    d_ba, _ = cKDTree(pa).query(pb, k=1)
    return float(min(d_ab.min(), d_ba.min()))


def _ray_hits_z(mesh: "trimesh.Trimesh", xy_pts: list[tuple[float, float]]) -> list[list[float]]:
    tris = mesh.triangles
    tmin = tris[:, :, :2].min(axis=1)
    tmax = tris[:, :, :2].max(axis=1)
    v0, v1, v2 = tris[:, 0, :], tris[:, 1, :], tris[:, 2, :]
    e1 = v1[:, :2] - v0[:, :2]
    e2 = v2[:, :2] - v0[:, :2]
    det = e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]
    valid = np.abs(det) > 1e-12
    out = []
    for x, y in xy_pts:
        idx = np.nonzero(
            valid & (tmin[:, 0] <= x) & (tmax[:, 0] >= x) & (tmin[:, 1] <= y) & (tmax[:, 1] >= y)
        )[0]
        zs = []
        if len(idx):
            dx = x - v0[idx, 0]
            dy = y - v0[idx, 1]
            inv = 1.0 / det[idx]
            u = (dx * e2[idx, 1] - dy * e2[idx, 0]) * inv
            v = (e1[idx, 0] * dy - e1[idx, 1] * dx) * inv
            hit = (u >= -1e-7) & (v >= -1e-7) & (u + v <= 1.0 + 1e-7)
            for k in np.nonzero(hit)[0]:
                ti = idx[k]
                zs.append(float(v0[ti, 2] + u[k] * (v1[ti, 2] - v0[ti, 2]) + v[k] * (v2[ti, 2] - v0[ti, 2])))
        dedup = []
        for z in sorted(zs):
            if not dedup or abs(z - dedup[-1]) > 1e-4:
                dedup.append(z)
        out.append(dedup)
    return out


def _max_penetration(a: "trimesh.Trimesh", b: "trimesh.Trimesh", tol: float = 0.05) -> float:
    lo = np.maximum(a.bounds[0], b.bounds[0])
    hi = np.minimum(a.bounds[1], b.bounds[1])
    if np.any(lo > hi):
        return 0.0
    pa, fa = trimesh.sample.sample_surface(a, 4000)
    pb, fb = trimesh.sample.sample_surface(b, 4000)
    pa_i = pa - 0.02 * a.face_normals[fa]
    pb_i = pb - 0.02 * b.face_normals[fb]
    ca = pa_i[np.all((pa_i >= lo) & (pa_i <= hi), axis=1)]
    cb = pb_i[np.all((pb_i >= lo) & (pb_i <= hi), axis=1)]
    if len(ca) > 500:
        ca = ca[np.linspace(0, len(ca) - 1, 500, dtype=int)]
    if len(cb) > 500:
        cb = cb[np.linspace(0, len(cb) - 1, 500, dtype=int)]
    tb = cKDTree(np.vstack([pb, b.vertices]))
    ta = cKDTree(np.vstack([pa, a.vertices]))
    mp = 0.0
    for p, zs in zip(ca, _ray_hits_z(b, ca[:, :2].tolist())):
        if sum(1 for z in zs if z > p[2]) % 2 == 1:
            d, _ = tb.query(p, k=1)
            if d > tol:
                mp = max(mp, float(d))
    for p, zs in zip(cb, _ray_hits_z(a, cb[:, :2].tolist())):
        if sum(1 for z in zs if z > p[2]) % 2 == 1:
            d, _ = ta.query(p, k=1)
            if d > tol:
                mp = max(mp, float(d))
    return mp


@pytest.fixture(scope="module")
def v5_meshes():
    if not V5_STL_DIR.exists():
        pytest.skip(f"v5 STL directory not present: {V5_STL_DIR}")
    names = [
        "aida_diff_lower_chassis",
        "aida_diff_upper_frame",
        "aida_diff_mast_cap_m15x3",
        "aida_diff_mast_servo_shaft",
        "aida_diff_mast_horn_coupler",
        "aida_head_core_m15x3",
        "aida_head_core_rear_cover",
        "aida_head_cosmetic_front",
        "aida_head_cosmetic_rear",
    ]
    return {n: trimesh.load(V5_STL_DIR / f"{n}.stl", force="mesh") for n in names}


def test_parametric_frame_standoff_definition():
    """Verify generate_diff_drive_unit.py ties upper_frame deck Z parametrically to frame_bottom_z."""
    src = (REPO_ROOT / "cad" / "generate_diff_drive_unit.py").read_text(encoding="utf-8")
    assert "frame_standoff_height: float = 1.25" in src
    assert "def upper_frame_deck_bottom_z" in src
    assert "deck_bottom = p.upper_frame_deck_bottom_z" in src
    assert "tof_adopted: bool = False" in src


def test_lower_chassis_upper_frame_flush_contact_and_rib_clearance(v5_meshes):
    """BLOCKER-1 regression: all 4 M3x10 bosses must seat flush (0.000 mm gap) and +X/-Y lip >= 0.50 mm."""
    lc = v5_meshes["aida_diff_lower_chassis"]
    uf = v5_meshes["aida_diff_upper_frame"]

    # Zero penetration
    assert _max_penetration(lc, uf) <= 0.05

    # All 4 M3x10 standoff bosses (+-13, +-12) must contact upper_frame bottom with zero float
    for bx in (-13.0, 13.0):
        for by in (-12.0, 12.0):
            vl = lc.vertices[(np.hypot(lc.vertices[:, 0] - bx, lc.vertices[:, 1] - by) < 4.6) & (lc.vertices[:, 2] > -20.4)]
            vu = uf.vertices[(np.hypot(uf.vertices[:, 0] - bx, uf.vertices[:, 1] - by) < 4.6) & (uf.vertices[:, 2] < -18.0)]
            assert len(vl) > 0 and len(vu) > 0, f"Missing mating vertices at boss ({bx}, {by})"
            gap = float(vu[:, 2].min() - vl[:, 2].max())
            assert abs(gap) <= 0.05, f"Floating gap {gap:+.3f} mm at M3 boss ({bx}, {by})"

    # +X/-Y XT30U end-stop lip under speaker shelf must keep >= 0.50 mm clearance
    vl_shelf = lc.vertices[
        (lc.vertices[:, 0] >= 22.0)
        & (lc.vertices[:, 0] <= 31.5)
        & (lc.vertices[:, 1] >= -17.0)
        & (lc.vertices[:, 1] <= 17.0)
        & (lc.vertices[:, 2] > -20.4)
    ]
    assert len(vl_shelf) > 0
    lip_clearance = -19.25 - float(vl_shelf[:, 2].max())
    assert lip_clearance >= 0.50, f"XT30U lip clearance {lip_clearance:.3f} mm < 0.50 mm"


def test_all_assembled_mates_contact_and_non_interference(v5_meshes):
    """Check every assembled printed-to-printed mate for both non-interference and proper contact/fit."""
    lc = v5_meshes["aida_diff_lower_chassis"]
    uf = v5_meshes["aida_diff_upper_frame"]
    mc = v5_meshes["aida_diff_mast_cap_m15x3"]
    sh = v5_meshes["aida_diff_mast_servo_shaft"]
    hc_c = v5_meshes["aida_diff_mast_horn_coupler"]
    hcore = v5_meshes["aida_head_core_m15x3"]
    rcov = v5_meshes["aida_head_core_rear_cover"]
    cf = v5_meshes["aida_head_cosmetic_front"]
    cr = v5_meshes["aida_head_cosmetic_rear"]

    # 1. All 9 STLs watertight
    for name, m in v5_meshes.items():
        assert m.is_watertight, f"{name} is not watertight"

    # 2. All mated pairs: zero penetration + expected contact/clearance band
    mates = [
        ("lc<->uf", lc, uf, 0.0, 0.05),            # flush contact on 4 standoff bosses
        ("shaft<->coupler", sh, hc_c, 0.0, 0.15),  # seated axial + 0.10 mm radial slip
        ("mast_cap<->shaft", mc, sh, 0.05, 0.25),  # 0.15 mm radial slip fit
        ("cosmetic_front<->rear", cf, cr, 0.0, 0.05),  # flush seam at y=2.0 mm
        ("head_core<->rear_cover", hcore, rcov, 0.0, 0.35),  # 0.30 mm nominal cover clearance
        ("head_core<->cosmetic_front", hcore, cf, 0.4, 2.5),
        ("head_core<->cosmetic_rear", hcore, cr, 0.3, 2.0),
    ]
    for label, a, b, d_min, d_max in mates:
        assert _max_penetration(a, b) <= 0.05, f"Penetration detected in {label}"
        d = _min_surface_dist(a, b)
        assert d_min <= d <= d_max, f"{label}: min_dist={d:.3f} mm outside [{d_min}, {d_max}] mm"


def test_ball_shell_and_magnet_gap_preserved(v5_meshes):
    """Confirm v5 preserves 18.03 mm magnet gap and acrylic shell clearances."""
    mc = v5_meshes["aida_diff_mast_cap_m15x3"]
    hcore = v5_meshes["aida_head_core_m15x3"]
    lc = v5_meshes["aida_diff_lower_chassis"]

    assert float(np.linalg.norm(lc.vertices, axis=1).max()) <= 71.5
    assert float(np.linalg.norm(mc.vertices, axis=1).max()) <= 72.0
    assert float(np.linalg.norm(hcore.vertices - np.array([0.0, 0.0, -75.0]), axis=1).min()) >= 75.2

    # Magnet pocket floor in mast_cap at (+-8.25, 0) -> top of 3 mm magnet
    mc_hits = _ray_hits_z(mc, [(8.25, 0.0), (-8.25, 0.0)])
    mast_mag_top = max(mc_hits[0]) + 3.0
    # Head magnet pocket ceiling at z_head=3.648 -> bottom face at z_body = 75.0 + 0.348 = 75.348
    hc_hits = _ray_hits_z(hcore, [(8.25, 0.0)])
    head_mag_face = 75.0 + (hc_hits[0][0] - 3.3)
    gap = head_mag_face - mast_mag_top
    assert 17.8 <= gap <= 18.3, f"Magnet face-to-face gap {gap:.3f} mm drifted from 18.03 mm"
