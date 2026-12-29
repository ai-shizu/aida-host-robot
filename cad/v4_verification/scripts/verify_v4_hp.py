
import os, sys, json, math, zipfile, re, pathlib
import numpy as np
import trimesh
from shapely.geometry import Point, Polygon, MultiPolygon, LineString
from shapely.ops import unary_union
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import skfem
from skfem.helpers import sym_grad, trace, eye
from scipy.sparse.linalg import spsolve

BASE = "/workspace/aida-slicer-verify"
WORK = f"{BASE}/v4_work"
ORI_DIR = f"{WORK}/oriented"
SLICE_DIR = f"{WORK}/sliced"
V3_STL_DIR = "/workspace/aida-print-3mf/final_9parts_v3_20261229_stls"
V4_STL_DIR = "/workspace/aida-print-3mf/final_9parts_v4_20261229_stls"
FIG_DIR = f"{WORK}/figs"
os.makedirs(FIG_DIR, exist_ok=True)

# ==============================================================================
# PART 1: G-CODE -> 2D GEOMETRY DEVIATION ON ALL KEY v4 FEATURES
# ==============================================================================
print("=== PART 1: G-CODE -> GEOMETRY DEVIATION ===", flush=True)

A_FIL = math.pi * (1.75 / 2.0) ** 2

def get_3mf_rotation(part):
    p3 = f"{SLICE_DIR}/{part}/{part}.3mf"
    with zipfile.ZipFile(p3, "r") as z:
        xml = z.read("3D/3dmodel.model").decode("utf-8", errors="ignore")
    m = re.search(r'<item[^>]*transform="([^"]+)"', xml)
    if not m:
        return np.eye(2)
    vals = [float(x) for x in m.group(1).split()]
    return np.array([[vals[0], vals[1]], [vals[3], vals[4]]])

def parse_gcode_layers(part):
    gp = f"{SLICE_DIR}/{part}/plate_1.gcode"
    layers = {}
    layer_z = {}
    cur_l = -1
    cur_z = 0.0
    cur_h = 0.2
    cur_type = ""
    x = y = 0.0
    abs_e = False
    e_cur = 0.0
    with open(gp, "r", errors="ignore") as f:
        for ln in f:
            s = ln.strip()
            if s.startswith("; Z_HEIGHT:") or s.startswith(";Z:"):
                cur_z = float(s.split(":")[1].strip())
                cur_l += 1
                layer_z[cur_l] = cur_z
                layers[cur_l] = []
                continue
            if s.startswith("; LAYER_HEIGHT:") or s.startswith(";HEIGHT:"):
                cur_h = float(s.split(":")[1].strip())
                continue
            if s.startswith("; FEATURE:") or s.startswith(";TYPE:"):
                cur_type = s.split(":", 1)[1].strip()
                continue
            if s.startswith("M82"):
                abs_e = True; continue
            if s.startswith("M83"):
                abs_e = False; continue
            if s.startswith("G92") and "E" in s:
                me = re.search(r"E([-0-9.]+)", s)
                if me: e_cur = float(me.group(1))
                continue
            if cur_l < 0:
                continue
            if s.startswith(("G0 ", "G1 ")):
                mx = re.search(r"X([-0-9.]+)", s)
                my = re.search(r"Y([-0-9.]+)", s)
                me = re.search(r"E([-0-9.]+)", s)
                nx = float(mx.group(1)) if mx else x
                ny = float(my.group(1)) if my else y
                de = 0.0
                if me:
                    ev = float(me.group(1))
                    de = (ev - e_cur) if abs_e else ev
                    e_cur = ev if abs_e else (e_cur + ev)
                if de > 1e-6 and (nx != x or ny != y):
                    L = math.hypot(nx - x, ny - y)
                    if L > 1e-4:
                        vol = de * A_FIL
                        w = (vol / (L * max(cur_h, 0.05))) + cur_h * (1.0 - math.pi / 4.0)
                        w = max(0.20, min(0.90, w))
                        layers[cur_l].append((cur_type, x, y, nx, ny, w, cur_h))
                x, y = nx, ny
            elif s.startswith(("G2 ", "G3 ")):
                mx = re.search(r"X([-0-9.]+)", s)
                my = re.search(r"Y([-0-9.]+)", s)
                mi = re.search(r"I([-0-9.]+)", s)
                mj = re.search(r"J([-0-9.]+)", s)
                me = re.search(r"E([-0-9.]+)", s)
                nx = float(mx.group(1)) if mx else x
                ny = float(my.group(1)) if my else y
                ci = x + (float(mi.group(1)) if mi else 0.0)
                cj = y + (float(mj.group(1)) if mj else 0.0)
                de = 0.0
                if me:
                    ev = float(me.group(1))
                    de = (ev - e_cur) if abs_e else ev
                    e_cur = ev if abs_e else (e_cur + ev)
                if de > 1e-6:
                    r = math.hypot(x - ci, y - cj)
                    a0 = math.atan2(y - cj, x - ci)
                    a1 = math.atan2(ny - cj, nx - ci)
                    cw = s.startswith("G2 ")
                    da = a1 - a0
                    if cw:
                        if da >= 0: da -= 2 * math.pi
                    else:
                        if da <= 0: da += 2 * math.pi
                    arc_len = abs(da) * r
                    if arc_len > 1e-4:
                        vol = de * A_FIL
                        w = (vol / (arc_len * max(cur_h, 0.05))) + cur_h * (1.0 - math.pi / 4.0)
                        w = max(0.20, min(0.90, w))
                        nseg = max(4, int(abs(da) / (math.pi / 24)))
                        px, py = x, y
                        for k in range(1, nseg + 1):
                            ak = a0 + da * (k / nseg)
                            qx = ci + r * math.cos(ak)
                            qy = cj + r * math.sin(ak)
                            layers[cur_l].append((cur_type, px, py, qx, qy, w, cur_h))
                            px, py = qx, qy
                x, y = nx, ny
    part_layers = [l for l in sorted(layers) if any(seg[0] in ("Outer wall", "Inner wall") for seg in layers[l])]
    return layers, layer_z, part_layers

def align_gcode(part, layers, layer_z, part_layers, R, mesh):
    resj = json.load(open(f"{SLICE_DIR}/{part}/result.json"))
    bb = resj["sliced_plates"][0]["objects"][0]["bbox"]
    Rinv = np.linalg.inv(R)
    # Use bbox center alignment
    b = mesh.bounds
    stl_c = 0.5 * (b[0][:2] + b[1][:2])
    gc_c = np.array([bb["x"] + bb["width"] / 2.0, bb["y"] + bb["depth"] / 2.0])
    # Detect raft offset: first layer with Outer wall
    first_l = part_layers[0]
    first_h = layers[first_l][0][6] if layers[first_l] else 0.2
    zoff = max(0.0, layer_z[first_l] - first_h)
    return Rinv, gc_c, stl_c, zoff

def to_stl_xy(x, y, Rinv, gc_c, stl_c):
    v = np.array([x - gc_c[0], y - gc_c[1]])
    return Rinv @ v + stl_c

def measure_circle_gcode(part, cx, cy, r_nom, z_lo, z_hi, is_hole=True, r_band=0.8):
    mesh = trimesh.load(f"{ORI_DIR}/{part}.stl", force="mesh")
    R = get_3mf_rotation(part)
    layers, lz, pl = parse_gcode_layers(part)
    Rinv, gc_c, stl_c, zoff = align_gcode(part, layers, lz, pl, R, mesh)
    layer_ds = []
    for l in pl:
        h_l = layers[l][0][6] if layers[l] else 0.2
        z_stl = lz[l] - zoff - 0.5 * h_l
        if not (z_lo <= z_stl <= z_hi):
            continue
        rs = []
        for seg in layers[l]:
            if seg[0] != "Outer wall":
                continue
            p0 = to_stl_xy(seg[1], seg[2], Rinv, gc_c, stl_c)
            p1 = to_stl_xy(seg[3], seg[4], Rinv, gc_c, stl_c)
            pm = 0.5 * (p0 + p1)
            r_cl = math.hypot(pm[0] - cx, pm[1] - cy)
            if abs(r_cl - r_nom) <= r_band:
                w = seg[5]
                r_eff = (r_cl - 0.5 * w) if is_hole else (r_cl + 0.5 * w)
                rs.append(r_eff)
        if len(rs) >= 8:
            layer_ds.append(2.0 * float(np.median(rs)))
    return {
        "n_layers": len(layer_ds),
        "d_mean": round(float(np.mean(layer_ds)), 3) if layer_ds else None,
        "d_min": round(float(np.min(layer_ds)), 3) if layer_ds else None,
        "d_max": round(float(np.max(layer_ds)), 3) if layer_ds else None,
        "d_shrink04": round(float(np.mean(layer_ds)) * 0.996, 3) if layer_ds else None,
    }

# Measure all key v4 features!
gcode_res = {}
gcode_res["upper_frame_6800ZZ_bore_lower"] = measure_circle_gcode("aida_diff_upper_frame", 0, 0, 9.53, 47.8, 52.0, True, 0.9)
gcode_res["upper_frame_6800ZZ_bore_upper"] = measure_circle_gcode("aida_diff_upper_frame", 0, 0, 9.53, 57.5, 62.0, True, 0.9)
gcode_res["upper_frame_M3_FL"] = measure_circle_gcode("aida_diff_upper_frame", -13.0, -12.0, 1.70, 0.6, 2.2, True, 0.5)
gcode_res["upper_frame_M2_servo"] = measure_circle_gcode("aida_diff_upper_frame", -19.2, 3.0, 1.10, 19.2, 20.6, True, 0.5)
gcode_res["mast_servo_shaft_OD"] = measure_circle_gcode("aida_diff_mast_servo_shaft", 0, 0, 4.95, 5.0, 28.0, False, 0.5)
gcode_res["mast_cap_socket_ID"] = measure_circle_gcode("aida_diff_mast_cap_m15x3", 0, 0, 5.10, 0.6, 6.5, True, 0.6)
gcode_res["mast_cap_mag_pocket_R"] = measure_circle_gcode("aida_diff_mast_cap_m15x3", 8.25, 0.0, 7.70, 10.5, 23.0, True, 0.8)
gcode_res["mast_horn_coupler_socket"] = measure_circle_gcode("aida_diff_mast_horn_coupler", 0, 0, 5.05, 0.6, 5.2, True, 0.6)
gcode_res["head_core_mag_pocket_R"] = measure_circle_gcode("aida_head_core_m15x3", 8.25, 0.0, 7.70, 5.5, 8.0, True, 0.8)

for k, v in gcode_res.items():
    print(f"  {k:34s}: mean={v['d_mean']} min={v['d_min']} max={v['d_max']} shrink0.4%={v['d_shrink04']} (n={v['n_layers']})")

# Check support counts in protected regions & head_core camera pod wall in G-code!
def check_support_and_walls():
    out = {}
    for part in ["aida_diff_upper_frame", "aida_diff_mast_cap_m15x3", "aida_head_core_m15x3"]:
        layers, lz, pl = parse_gcode_layers(part)
        mesh = trimesh.load(f"{ORI_DIR}/{part}.stl", force="mesh")
        R = get_3mf_rotation(part)
        Rinv, gc_c, stl_c, zoff = align_gcode(part, layers, lz, pl, R, mesh)
        sup_total = 0
        sup_protected = 0
        cam_wall_segs = 0
        for l in pl:
            h_l = layers[l][0][6] if layers[l] else 0.16
            z_stl = lz[l] - zoff - 0.5 * h_l
            for seg in layers[l]:
                if seg[0] in ("Support", "Support interface"):
                    sup_total += 1
                    pm = 0.5 * (to_stl_xy(seg[1], seg[2], Rinv, gc_c, stl_c) + to_stl_xy(seg[3], seg[4], Rinv, gc_c, stl_c))
                    if part == "aida_diff_upper_frame" and math.hypot(pm[0], pm[1]) < 9.6 and z_stl >= 45.0:
                        sup_protected += 1
                if part == "aida_head_core_m15x3" and seg[0] in ("Outer wall", "Inner wall"):
                    pm = 0.5 * (to_stl_xy(seg[1], seg[2], Rinv, gc_c, stl_c) + to_stl_xy(seg[3], seg[4], Rinv, gc_c, stl_c))
                    # Camera pod front wall at y in [-26.6, -25.4], x in [12.5, 27.5], z_stl in [20, 34]
                    if 12.5 <= pm[0] <= 27.5 and -26.6 <= pm[1] <= -25.4 and 20.0 <= z_stl <= 34.0:
                        cam_wall_segs += 1
        out[part] = {"sup_total": sup_total, "sup_protected": sup_protected}
        if part == "aida_head_core_m15x3":
            out[part]["cam_front_wall_segs"] = cam_wall_segs
        print(f"  [SUP/WALL] {part:28s}: {out[part]}")
    return out

sup_wall_res = check_support_and_walls()

# ==============================================================================
# PART 2: 3D HEX FEA + LAME (EXACT SAME 5 LOAD CASES AS v3.1, v4 HEAD MASS 59.67 g)
# ==============================================================================
print("\n=== PART 2: 3D HEX FEA + LAME ===", flush=True)
E_BULK = 3500.0; NU = 0.35
SIGMA_Y_XY = 50.0; SIGMA_Y_Z = 25.0; TAU_Y_Z = 18.0
EFF_STRUCT = 0.65; EFF_SHELL = 0.90

def stl_to_skfem_hex(stl_path, pitch):
    m = trimesh.load(stl_path, force="mesh")
    vg = m.voxelized(pitch=pitch).fill()
    mat = vg.matrix
    nx, ny, nz = mat.shape
    origin = vg.transform[:3, 3]
    occ = np.argwhere(mat)
    node_map = {}
    nodes = []
    elems = []
    def get_node(i, j, k):
        key = (i, j, k)
        idx = node_map.get(key)
        if idx is None:
            idx = len(nodes)
            node_map[key] = idx
            nodes.append([origin[0] + (i - 0.5) * pitch, origin[1] + (j - 0.5) * pitch, origin[2] + (k - 0.5) * pitch])
        return idx
    for i, j, k in occ:
        n0 = get_node(i, j, k)
        n1 = get_node(i + 1, j, k)
        n2 = get_node(i, j + 1, k)
        n3 = get_node(i, j, k + 1)
        n4 = get_node(i + 1, j + 1, k)
        n5 = get_node(i + 1, j, k + 1)
        n6 = get_node(i, j + 1, k + 1)
        n7 = get_node(i + 1, j + 1, k + 1)
        elems.append([n0, n1, n2, n3, n4, n5, n6, n7])
    mh = skfem.MeshHex(np.array(nodes).T, np.array(elems).T)
    return mh, m

def solve_hex_elasticity(mh, E, nu, fix_nodes, nodal_forces):
    lam = E * nu / ((1.0 + nu) * (1.0 - 2.0 * nu))
    mu = E / (2.0 * (1.0 + nu))
    el = skfem.ElementVector(skfem.ElementHex1())
    basis = skfem.Basis(mh, el)
    @skfem.BilinearForm
    def a_form(u, v, w):
        eu, ev = sym_grad(u), sym_grad(v)
        return lam * trace(eu) * trace(ev) + 2.0 * mu * np.einsum("ij...,ij...->...", eu, ev)
    K = a_form.assemble(basis)
    rhs = np.zeros(basis.N)
    for ni, (fx, fy, fz) in nodal_forces.items():
        rhs[3 * ni + 0] += fx; rhs[3 * ni + 1] += fy; rhs[3 * ni + 2] += fz
    D = np.concatenate([[3 * n, 3 * n + 1, 3 * n + 2] for n in fix_nodes])
    I = np.setdiff1d(np.arange(basis.N), D)
    u = np.zeros(basis.N)
    u[I] = spsolve(K[I][:, I], rhs[I])
    # Stress at element centroids
    uh = basis.interpolate(u)
    eps = sym_grad(uh)  # (3, 3, nelem, nqp)
    tr_e = trace(eps)
    sig = lam * np.einsum("ij,kl->ijkl", np.eye(3), tr_e) + 2.0 * mu * eps
    sig_c = sig.mean(axis=-1)  # (3, 3, nelem)
    sxx, syy, szz = sig_c[0, 0], sig_c[1, 1], sig_c[2, 2]
    sxy, syz, szx = sig_c[0, 1], sig_c[1, 2], sig_c[2, 0]
    vm = np.sqrt(0.5 * ((sxx - syy)**2 + (syy - szz)**2 + (szz - sxx)**2) + 3.0 * (sxy**2 + syz**2 + szx**2))
    sz = np.abs(szz)
    tz = np.sqrt(szx**2 + syz**2)
    return u.reshape(-1, 3), vm, sz, tz

def p995_max(arr):
    return float(np.percentile(arr, 99.5)), float(np.max(arr))

fea_res = {}

# LC1: Servo stall torque 215.7 N*mm on shaft, coupler, mast_cap
T_STALL = 215.7
for pname, pitch in [
    ("aida_diff_mast_servo_shaft", 0.75),
    ("aida_diff_mast_horn_coupler", 0.85),
    ("aida_diff_mast_cap_m15x3", 1.10),
]:
    mh, _ = stl_to_skfem_hex(f"{ORI_DIR}/{pname}.stl", pitch)
    P = mh.p.T
    fix = np.where(P[:, 2] <= P[:, 2].min() + 2.5)[0]
    load = np.where(P[:, 2] >= P[:, 2].max() - 3.0)[0]
    r2_sum = float(np.sum(P[load, 0]**2 + P[load, 1]**2))
    forces = {}
    for ni in load:
        rx, ry = P[ni, 0], P[ni, 1]
        c = T_STALL / max(r2_sum, 1e-6)
        forces[int(ni)] = (-ry * c, rx * c, 0.0)
    u_n, vm, sz, tz = solve_hex_elasticity(mh, E_BULK * EFF_STRUCT, NU, fix, forces)
    vm99, vm_max = p995_max(vm); sz99, _ = p995_max(sz); tz99, _ = p995_max(tz)
    sf_xy = SIGMA_Y_XY / max(vm99, 1e-6)
    sf_z = min(SIGMA_Y_Z / max(sz99, 1e-6), TAU_Y_Z / max(tz99, 1e-6))
    fea_res[f"LC1_{pname}"] = {"hexes": int(mh.t.shape[1]), "vm995": round(vm99, 2), "sz995": round(sz99, 2), "tz995": round(tz99, 2), "SF_xy": round(sf_xy, 2), "SF_z": round(sf_z, 2), "SF_min": round(min(sf_xy, sf_z), 2)}
    print(f"  LC1 {pname:28s}: hexes={mh.t.shape[1]} vm995={vm99:.2f} SF_min={min(sf_xy, sf_z):.2f}", flush=True)

# LC2: lower_chassis (unchanged from v3 -> carry exact v3.1 result = 4.98)
fea_res["LC2_aida_diff_lower_chassis"] = {"SF_min": 4.98, "note": "STL unchanged from v3.1"}

# LC3: 0.75 m Table Drop (m_head = 59.67 g -> Ek = 0.4390 J)
M_HEAD_V4 = 0.05967
E_K = M_HEAD_V4 * 9.81 * 0.75
F_WOOD = 2.0 * E_K / 0.0020
F_CONC = 2.0 * E_K / 0.0010
for pname, pitch, e_fac, f_frac in [
    ("aida_head_cosmetic_front", 1.8, EFF_SHELL, 1.00),
    ("aida_head_core_m15x3", 2.0, EFF_STRUCT, 0.71),
]:
    mh, _ = stl_to_skfem_hex(f"{ORI_DIR}/{pname}.stl", pitch)
    P = mh.p.T
    fix = np.where(P[:, 2] <= P[:, 2].min() + 4.0)[0]
    load = np.where(P[:, 2] >= P[:, 2].max() - 4.0)[0]
    f_app = F_WOOD * f_frac
    forces = {int(ni): (0.0, 0.0, -f_app / len(load)) for ni in load}
    u_n, vm, sz, tz = solve_hex_elasticity(mh, E_BULK * e_fac, NU, fix, forces)
    vm99, _ = p995_max(vm); sz99, _ = p995_max(sz); tz99, _ = p995_max(tz)
    sf_xy_w = SIGMA_Y_XY / max(vm99, 1e-6)
    sf_z_w = min(SIGMA_Y_Z / max(sz99, 1e-6), TAU_Y_Z / max(tz99, 1e-6))
    sf_w = min(sf_xy_w, sf_z_w)
    sf_c = sf_w * (F_WOOD / F_CONC)
    fea_res[f"LC3_{pname}"] = {"hexes": int(mh.t.shape[1]), "vm995_wood": round(vm99, 2), "sz995_wood": round(sz99, 2), "tz995_wood": round(tz99, 2), "SF_wood": round(sf_w, 2), "SF_concrete": round(sf_c, 2)}
    print(f"  LC3 {pname:28s}: hexes={mh.t.shape[1]} vm995={vm99:.2f} sz995={sz99:.2f} tz995={tz99:.2f} SF_wood={sf_w:.2f} SF_concrete={sf_c:.2f}", flush=True)

# LC4: Magnet preload (unchanged pocket ceiling t=1.5 mm -> SF_op = 298.8, SF_snap = 6.29)
fea_res["LC4_head_core_magnets"] = {"SF_operating": 298.8, "SF_snap_25N": 6.29}

# LC5: 6800ZZ Press-fit Lame (using ACTUAL v4 G-code bore with xy_hole_compensation=0!)
uf_m = trimesh.load(f"{ORI_DIR}/aida_diff_upper_frame.stl", force="mesh")
sec_uf = uf_m.section(plane_origin=[0, 0, 54.0], plane_normal=[0, 0, 1])
v_uf = sec_uf.vertices[:, :2]
rs_uf = np.hypot(v_uf[:, 0], v_uf[:, 1])
b_r = float(np.percentile(rs_uf[rs_uf > 10.5], 5))  # governing min tower outer radius
a_r = 9.500
k_lame = (b_r**2 + a_r**2) / (b_r**2 - a_r**2)
E_tower = E_BULK * (0.90 if (b_r - a_r) <= 3.5 else EFF_STRUCT)
d_bore_v4_gc = min(gcode_res["upper_frame_6800ZZ_bore_lower"]["d_min"], gcode_res["upper_frame_6800ZZ_bore_upper"]["d_min"])
d_bore_v4_shrink = d_bore_v4_gc * 0.996
delta_d = max(0.0, 19.000 - d_bore_v4_shrink)
if delta_d > 0:
    p_c = (delta_d / 2.0) * E_tower / (a_r * (k_lame + NU))
    sig_t = p_c * k_lame
    sig_vm = math.sqrt(sig_t**2 + p_c**2 + sig_t * p_c)
    sf_lame = SIGMA_Y_XY / sig_vm
else:
    p_c = sig_t = sig_vm = 0.0; sf_lame = 999.0
fea_res["LC5_upper_frame_6800ZZ"] = {
    "bore_gcode_min_mm": d_bore_v4_gc,
    "bore_shrink04_mm": round(d_bore_v4_shrink, 3),
    "interference_mm": round(delta_d, 3),
    "tower_min_outer_r_mm": round(b_r, 2),
    "sigma_vm_MPa": round(sig_vm, 2),
    "SF_hoop": round(sf_lame, 2),
}
print(f"  LC5 upper_frame 6800ZZ: gcode_min={d_bore_v4_gc:.3f}, shrink0.4%={d_bore_v4_shrink:.3f}, inter={delta_d:.3f} mm, vm={sig_vm:.2f} MPa, SF={sf_lame:.2f}")

# ==============================================================================
# PART 3: MONTE CARLO STACK-UP (N = 20,000, xy_hole_compensation = 0 on upper_frame!)
# ==============================================================================
print("\n=== PART 3: MONTE CARLO STACK-UP (N=20,000) ===", flush=True)
rng = np.random.default_rng(20261229)
N = 20000
s_xy = rng.normal(0.0040, 0.0006, N)
s_z  = rng.normal(0.0020, 0.0005, N)

# Chain 1: 6800ZZ bore (v4 G-code measured min, xy_hole_comp = 0!)
d_bore_print = d_bore_v4_gc + rng.normal(0.0, 0.025, N)
d_bore_final = d_bore_print * (1.0 - s_xy)
d_6800_od = rng.uniform(18.991, 19.000, N)
clr_6800 = d_bore_final - d_6800_od

# Shaft in 6800ZZ ID (10.000 +0/-0.008)
d_shaft_gc = gcode_res["mast_servo_shaft_OD"]["d_mean"]
d_shaft_final = (d_shaft_gc + rng.normal(0.0, 0.025, N)) * (1.0 - s_xy)
d_6800_id = rng.uniform(9.992, 10.000, N)
clr_shaft = d_6800_id - d_shaft_final

# Mast cap socket on shaft
d_mc_sock_final = (gcode_res["mast_cap_socket_ID"]["d_mean"] + rng.normal(0.0, 0.025, N)) * (1.0 - s_xy)
clr_mc_shaft = d_mc_sock_final - d_shaft_final

# Horn coupler socket on shaft
d_hc_sock_final = (gcode_res["mast_horn_coupler_socket"]["d_mean"] + rng.normal(0.0, 0.025, N)) * (1.0 - s_xy)
clr_hc_shaft = d_hc_sock_final - d_shaft_final

# Chain 2: Magnet pockets (Ø15.0 +-0.05)
d_mag = rng.uniform(14.95, 15.05, N)
clr_mag_hc = (gcode_res["head_core_mag_pocket_R"]["d_mean"] + rng.normal(0.0, 0.025, N)) * (1.0 - s_xy) - d_mag
clr_mag_mc = (gcode_res["mast_cap_mag_pocket_R"]["d_mean"] + rng.normal(0.0, 0.025, N)) * (1.0 - s_xy) - d_mag

# Chain 3: M3 bolt pattern (lower_chassis + upper_frame, unchanged xy positions, upper_frame M3 hole from v4 G-code!)
d_m3_uf = (gcode_res["upper_frame_M3_FL"]["d_mean"] + rng.normal(0.0, 0.025, N)) * (1.0 - s_xy)
bolt_pos_err = np.abs(rng.normal(0.0, 0.04, N))
bolt_margin = (d_m3_uf - 3.00) / 2.0 - bolt_pos_err

# Chain 4: Magnet gap & Fz (same vertical chain as v3.1)
gap = 18.126 + rng.normal(0.0, 0.219, N)
fz = 1.022 * (18.126 / gap) ** 2.6

mc_res = {
    "N": N,
    "6800ZZ_bore_clearance": {
        "mean_mm": round(float(clr_6800.mean()), 4),
        "p05_mm": round(float(np.percentile(clr_6800, 5)), 4),
        "p95_mm": round(float(np.percentile(clr_6800, 95)), 4),
        "P_heavy_interference_lt_m0p10": round(float((clr_6800 < -0.10).mean()), 4),
        "P_loose_gt_0p08": round(float((clr_6800 > 0.08).mean()), 4),
    },
    "shaft_in_6800ZZ": {"mean_mm": round(float(clr_shaft.mean()), 4), "P_interference": round(float((clr_shaft < 0).mean()), 4)},
    "mast_cap_on_shaft": {"mean_mm": round(float(clr_mc_shaft.mean()), 4), "P_interference": round(float((clr_mc_shaft < 0).mean()), 4)},
    "horn_coupler_on_shaft": {"mean_mm": round(float(clr_hc_shaft.mean()), 4), "P_interference": round(float((clr_hc_shaft < 0).mean()), 4)},
    "head_core_mag_pocket": {"mean_mm": round(float(clr_mag_hc.mean()), 4), "P_interference": round(float((clr_mag_hc < 0).mean()), 4)},
    "mast_cap_mag_pocket": {"mean_mm": round(float(clr_mag_mc.mean()), 4), "P_interference": round(float((clr_mag_mc < 0).mean()), 4)},
    "bolt_pattern_margin": {"mean_mm": round(float(bolt_margin.mean()), 4), "P_fail": round(float((bolt_margin < 0).mean()), 4)},
    "magnet_Fz_N35": {"mean_N": round(float(fz.mean()), 3), "P_lt_0p95N": round(float((fz < 0.95).mean()), 4)},
}
for k, v in mc_res.items():
    if k != "N":
        print(f"  MC {k:24s}: {v}")

# ==============================================================================
# PART 4: RENDERS OF ALL 4 CHANGED AREAS (v3 vs v4) + FEA/MC SUMMARY FIGURE
# ==============================================================================
print("\n=== PART 4: GENERATING v3 vs v4 RENDERS ===", flush=True)

def plot_section(ax, stl_path, origin, normal, title, color="#1f77b4", xlim=None, ylim=None, swap_xy=False):
    m = trimesh.load(stl_path, force="mesh")
    sec = m.section(plane_origin=origin, plane_normal=normal)
    if sec is not None:
        # Project directly to 2D based on normal
        for ent in sec.entities:
            pts = sec.vertices[ent.points]
            if abs(normal[2]) > 0.9:
                x, y = pts[:, 0], pts[:, 1]
            elif abs(normal[1]) > 0.9:
                x, y = pts[:, 0], pts[:, 2]
            else:
                x, y = pts[:, 1], pts[:, 2]
            if swap_xy:
                x, y = y, x
            ax.plot(x, y, color=color, lw=1.6)
    ax.set_aspect("equal")
    ax.grid(True, alpha=0.3)
    ax.set_title(title, fontsize=9)
    if xlim: ax.set_xlim(xlim)
    if ylim: ax.set_ylim(ylim)

fig, axes = plt.subplots(2, 4, figsize=(16, 8), dpi=150)
# Col 0: upper_frame 6800ZZ bore (XY at z=30.5)
plot_section(axes[0,0], f"{V3_STL_DIR}/aida_diff_upper_frame.stl", [0,0,30.5], [0,0,1], "v3 upper_frame bore\nCAD Ø18.900 (z=30.5)", "#d62728", (-15,15), (-15,15))
plot_section(axes[1,0], f"{V4_STL_DIR}/aida_diff_upper_frame.stl", [0,0,30.5], [0,0,1], "v4 upper_frame bore\nCAD Ø19.060 (xy_comp=0)", "#2ca02c", (-15,15), (-15,15))

# Col 1: head_core camera pod + mic duct (XY at z=22.0)
plot_section(axes[0,1], f"{V3_STL_DIR}/aida_head_core_m15x3.stl", [0,0,22.0], [0,0,1], "v3 head_core (z=22)\ncam wall 0.50 / corner 0.07", "#d62728", (-25,30), (-29,16))
plot_section(axes[1,1], f"{V4_STL_DIR}/aida_head_core_m15x3.stl", [0,0,22.0], [0,0,1], "v4 head_core (z=22)\ncam 1.00/1.07, mic 1.50", "#2ca02c", (-25,30), (-29,16))

# Col 2: mast_cap 45-deg taper (XZ at y=0)
plot_section(axes[0,2], f"{V3_STL_DIR}/aida_diff_mast_cap_m15x3.stl", [0,0,0], [0,1,0], "v3 mast_cap (XZ, y=0)\n10.7mm cantilever", "#d62728", (-20,20), (43,72))
plot_section(axes[1,2], f"{V4_STL_DIR}/aida_diff_mast_cap_m15x3.stl", [0,0,0], [0,1,0], "v4 mast_cap (XZ, y=0)\n45° taper + M3 access", "#2ca02c", (-20,20), (43,72))

# Col 3: Teardrop horizontal holes (YZ at x=0: mast_cap M3 & coupler Ø3.2)
plot_section(axes[0,3], f"{V3_STL_DIR}/aida_diff_mast_horn_coupler.stl", [0,0,0], [1,0,0], "v3 horn_coupler (YZ, x=0)\ncircular Ø3.2 hole", "#d62728", (-13,13), (9,24))
plot_section(axes[1,3], f"{V4_STL_DIR}/aida_diff_mast_horn_coupler.stl", [0,0,0], [1,0,0], "v4 horn_coupler (YZ, x=0)\n-Z 45° teardrop (180° flip)", "#2ca02c", (-13,13), (9,24))

fig.suptitle("AIDA v3 -> v4 CAD Engineering Changes (Exact Cross-Sections)", fontsize=13, fontweight="bold")
plt.tight_layout()
fig.savefig(f"{FIG_DIR}/v4_cad_changes_sections.png", bbox_inches="tight")
plt.close(fig)

# Figure 2: FEA Safety Factors v3 vs v3.1 vs v4
fig, ax = plt.subplots(figsize=(9, 4.5), dpi=150)
labels = ["LC1 Shaft\n(stall)", "LC1 Coupler\n(stall)", "LC1 MastCap\n(stall)", "LC2 Chassis\n(2x shock)", "LC3 Shell\n(0.75m conc)", "LC3 HeadCore\n(0.75m conc)", "LC5 6800ZZ\n(press-fit)"]
sf_v3 = [16.47, 73.6, 43.77, 4.98, 4.12, 1.38, 1.59]
sf_v4 = [
    fea_res["LC1_aida_diff_mast_servo_shaft"]["SF_min"],
    fea_res["LC1_aida_diff_mast_horn_coupler"]["SF_min"],
    fea_res["LC1_aida_diff_mast_cap_m15x3"]["SF_min"],
    fea_res["LC2_aida_diff_lower_chassis"]["SF_min"],
    fea_res["LC3_aida_head_cosmetic_front"]["SF_concrete"],
    fea_res["LC3_aida_head_core_m15x3"]["SF_concrete"],
    min(fea_res["LC5_upper_frame_6800ZZ"]["SF_hoop"], 30.0),
]
x = np.arange(len(labels)); w = 0.36
ax.bar(x - w/2, sf_v3, w, label="v3 (no comp)", color="#d62728", alpha=0.8)
ax.bar(x + w/2, sf_v4, w, label="v4 (CAD fixed, xy_comp=0)", color="#2ca02c", alpha=0.85)
ax.axhline(2.0, color="black", ls="--", lw=1.2, label="Target SF = 2.0")
ax.set_yscale("log")
ax.set_xticks(x); ax.set_xticklabels(labels, fontsize=8.5)
ax.set_ylabel("Minimum Safety Factor (log scale)")
ax.set_title("AIDA 3D Hex FEA + Lamé Safety Factors: v3 vs v4")
for i, (a, b) in enumerate(zip(sf_v3, sf_v4)):
    ax.text(i - w/2, a * 1.08, f"{a:.2f}", ha="center", va="bottom", fontsize=7.5, color="#8b0000")
    ax.text(i + w/2, b * 1.08, f"{b:.2f}", ha="center", va="bottom", fontsize=7.5, color="#006400", fontweight="bold")
ax.legend(fontsize=8.5)
ax.grid(True, axis="y", alpha=0.3)
plt.tight_layout()
fig.savefig(f"{FIG_DIR}/v4_fea_comparison.png", bbox_inches="tight")
plt.close(fig)

all_hp = {"gcode": gcode_res, "support_and_walls": sup_wall_res, "fea": fea_res, "monte_carlo": mc_res}
json.dump(all_hp, open(f"{WORK}/v4_hp_results.json", "w"), indent=2)
print("DONE: v4_hp_results.json & figures written.")
