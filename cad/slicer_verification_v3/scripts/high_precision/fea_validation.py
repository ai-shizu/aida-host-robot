import os, json, math
import numpy as np
import trimesh
from skfem import MeshHex, ElementHex1, ElementVector, Basis, BilinearForm, asm, solve, condense
from skfem.helpers import sym_grad, trace, ddot
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ORI_DIR = "/workspace/aida-slicer-verify/oriented"
OUT_DIR = "/workspace/aida-slicer-verify/hp_val"
FIG_DIR = os.path.join(OUT_DIR, "figs")
os.makedirs(FIG_DIR, exist_ok=True)

# Material properties: FDM Generic PLA (Bambu P1S 0.4 mm)
E_BULK = 3500.0       # MPa (3.5 GPa)
NU = 0.35
SIGMA_Y_XY = 50.0     # MPa (in-plane tensile/flexural yield)
SIGMA_Y_Z = 25.0      # MPa (0.50x Z-interlayer tensile knockdown)
TAU_Y_Z = 18.0        # MPa (conservative Z-interlayer shear strength)

EFF_STRUCT = 0.65     # 4 walls (1.68mm) + 25-30% gyroid -> E_eff = 2275 MPa
EFF_SHELL = 0.90      # 2 walls (0.85mm solid) -> E_eff = 3150 MPa

def stl_to_skfem_hex(stl_path, pitch=1.0):
    """Voxelize STL volume and build connected skfem.MeshHex (exact 8-node brick elements)."""
    m = trimesh.load(stl_path)
    vox = m.voxelized(pitch=pitch).fill()
    mat = vox.matrix  # bool (nx, ny, nz)
    origin = vox.transform[:3, 3]  # center of voxel (0,0,0)
    # Build node grid for occupied voxels
    occ = np.argwhere(mat)  # (Ne, 3) -> (ix, iy, iz)
    nx, ny, nz = mat.shape
    # Node corners: (ix + dx, iy + dy, iz + dz) in (nx+1, ny+1, nz+1)
    # skfem MeshHex vertex ordering:
    # 0:(0,0,0), 1:(1,0,0), 2:(0,1,0), 3:(0,0,1), 4:(1,1,0), 5:(1,0,1), 6:(0,1,1), 7:(1,1,1)
    # Wait: verify skfem MeshHex standard ordering!
    # Let's construct a 1-element MeshHex and check its reference ordering dynamically!
    offsets = np.array([
        [0, 0, 0], [1, 0, 0], [0, 1, 0], [0, 0, 1],
        [1, 1, 0], [1, 0, 1], [0, 1, 1], [1, 1, 1],
    ], dtype=int)
    # Actually check MeshHex.init_tensor([0,1],[0,1],[0,1]).t to be 100% certain of node order!
    ref = MeshHex.init_tensor(np.array([0.0, 1.0]), np.array([0.0, 1.0]), np.array([0.0, 1.0]))
    ref_p = ref.p.T  # (8, 3)
    ref_t = ref.t[:, 0]  # (8,)
    offsets = np.round(ref_p[ref_t]).astype(int)

    # Map unique corner indices
    corners = occ[:, None, :] + offsets[None, :, :]  # (Ne, 8, 3)
    flat_c = corners[:, :, 0] * ((ny + 1) * (nz + 1)) + corners[:, :, 1] * (nz + 1) + corners[:, :, 2]
    uniq, inv = np.unique(flat_c, return_inverse=True)
    elems = inv.reshape(-1, 8)  # (Ne, 8)

    # Recover 3D coordinates of unique nodes
    ix = uniq // ((ny + 1) * (nz + 1))
    rem = uniq % ((ny + 1) * (nz + 1))
    iy = rem // (nz + 1)
    iz = rem % (nz + 1)
    pts = np.column_stack([
        origin[0] + (ix - 0.5) * pitch,
        origin[1] + (iy - 0.5) * pitch,
        origin[2] + (iz - 0.5) * pitch,
    ])
    mesh_hex = MeshHex(pts.T, elems.T)
    return mesh_hex, m

def solve_hex_elasticity(mesh_hex, E_mpa, nu, fixed_nodes, nodal_forces):
    """Solve 3D linear static elasticity with skfem Hex1 elements (units: mm, N, MPa)."""
    e = ElementVector(ElementHex1())
    basis = Basis(mesh_hex, e)
    lam = E_mpa * nu / ((1.0 + nu) * (1.0 - 2.0 * nu))
    mu = E_mpa / (2.0 * (1.0 + nu))

    @BilinearForm
    def a(u, v, w):
        eu = sym_grad(u)
        ev = sym_grad(v)
        return lam * trace(eu) * trace(ev) + 2.0 * mu * ddot(eu, ev)

    K = asm(a, basis)
    f = np.zeros(basis.N, dtype=float)
    ndofs = basis.nodal_dofs  # (3, n_nodes)
    for ni, (fx, fy, fz) in nodal_forces.items():
        f[ndofs[0, ni]] += fx
        f[ndofs[1, ni]] += fy
        f[ndofs[2, ni]] += fz

    D = np.concatenate([ndofs[0, fixed_nodes], ndofs[1, fixed_nodes], ndofs[2, fixed_nodes]])
    u = solve(*condense(K, f, D=D))
    u_nodes = np.vstack([u[ndofs[0]], u[ndofs[1]], u[ndofs[2]]]).T

    # Evaluate strain & stress at element centroids (exact for uniform cube hex of side pitch!)
    P = mesh_hex.p.T
    H = mesh_hex.t.T  # (Ne, 8)
    # Identify corner positions relative to element min corner (x0,y0,z0)
    Pe = P[H]  # (Ne, 8, 3)
    Ue = u_nodes[H]  # (Ne, 8, 3)
    pmin = Pe.min(axis=1, keepdims=True)
    pmax = Pe.max(axis=1, keepdims=True)
    h_vec = np.maximum(pmax - pmin, 1e-6)  # (Ne, 1, 3)
    # Normalized coords xi, eta, zeta in {-1, +1} at each of the 8 corners
    xi = 2.0 * (Pe - pmin) / h_vec - 1.0  # (Ne, 8, 3)
    # At centroid (0,0,0), dN_i/dx = xi_i / (4 * hx)
    dN_dx = xi[:, :, 0] / (4.0 * h_vec[:, 0, 0:1])  # (Ne, 8)
    dN_dy = xi[:, :, 1] / (4.0 * h_vec[:, 0, 1:2])
    dN_dz = xi[:, :, 2] / (4.0 * h_vec[:, 0, 2:3])

    dux_dx = np.sum(dN_dx * Ue[:, :, 0], axis=1)
    duy_dy = np.sum(dN_dy * Ue[:, :, 1], axis=1)
    duz_dz = np.sum(dN_dz * Ue[:, :, 2], axis=1)
    dux_dy = np.sum(dN_dy * Ue[:, :, 0], axis=1)
    duy_dx = np.sum(dN_dx * Ue[:, :, 1], axis=1)
    duy_dz = np.sum(dN_dz * Ue[:, :, 1], axis=1)
    duz_dy = np.sum(dN_dy * Ue[:, :, 2], axis=1)
    duz_dx = np.sum(dN_dx * Ue[:, :, 2], axis=1)
    dux_dz = np.sum(dN_dz * Ue[:, :, 0], axis=1)

    tr_e = dux_dx + duy_dy + duz_dz
    sxx = lam * tr_e + 2.0 * mu * dux_dx
    syy = lam * tr_e + 2.0 * mu * duy_dy
    szz = lam * tr_e + 2.0 * mu * duz_dz
    txy = mu * (dux_dy + duy_dx)
    tyz = mu * (duy_dz + duz_dy)
    tzx = mu * (duz_dx + dux_dz)

    vm = np.sqrt(0.5 * ((sxx - syy)**2 + (syy - szz)**2 + (szz - sxx)**2) + 3.0 * (txy**2 + tyz**2 + tzx**2))
    sz = np.maximum(szz, 0.0)
    tz = np.sqrt(tyz**2 + tzx**2)
    return u_nodes, vm, sz, tz

def p995_max(arr):
    return float(np.percentile(arr, 99.5)), float(np.max(arr))

results = {}

# ==============================================================================
# LOAD CASE 1: Servo Stall Torque (HS-5065MG, 6V, 2.2 kg·cm = 0.2157 N·m = 215.7 N·mm)
# ==============================================================================
T_SERVO = 215.7  # N·mm
print("=== LC1: Servo Stall Torque (215.7 N·mm) ===", flush=True)

for part_name, pitch, z_fix_h, z_load_h in [
    ("aida_diff_mast_servo_shaft", 0.75, 4.5, 4.5),
    ("aida_diff_mast_horn_coupler", 0.85, 4.0, 3.5),
    ("aida_diff_mast_cap_m15x3", 1.1, 4.5, 6.0),
]:
    stl_p = os.path.join(ORI_DIR, f"{part_name}.stl")
    mh, m = stl_to_skfem_hex(stl_p, pitch=pitch)
    P = mh.p.T
    zmin, zmax = P[:, 2].min(), P[:, 2].max()
    fix_idx = np.where(P[:, 2] <= zmin + z_fix_h)[0]
    load_idx = np.where(P[:, 2] >= zmax - z_load_h)[0]
    rv = np.hypot(P[load_idx, 0], P[load_idx, 1])
    valid_l = load_idx[rv > 1.0]
    rv = rv[rv > 1.0]
    denom = np.sum(rv**2)
    forces = {}
    for ni, r in zip(valid_l, rv):
        ft = T_SERVO * r / denom
        ang = math.atan2(P[ni, 1], P[ni, 0])
        forces[int(ni)] = (-ft * math.sin(ang), ft * math.cos(ang), 0.0)
    u_n, vm, sz, tz = solve_hex_elasticity(mh, E_BULK * EFF_STRUCT, NU, fix_idx, forces)
    vm99, vm_max = p995_max(vm)
    sz99, sz_max = p995_max(sz)
    tz99, tz_max = p995_max(tz)
    sf_xy = SIGMA_Y_XY / max(vm99, 1e-6)
    sf_z = min(SIGMA_Y_Z / max(sz99, 1e-6), TAU_Y_Z / max(tz99, 1e-6))
    sf = min(sf_xy, sf_z)
    umax = float(np.max(np.linalg.norm(u_n, axis=1)))
    results[f"LC1_servo_{part_name}"] = {
        "method": f"3D Hex FEA (pitch={pitch} mm, {mh.p.shape[1]} nodes, {mh.t.shape[1]} hexes)",
        "load": "HS-5065MG stall torque 0.2157 N·m (2.2 kg·cm @ 6V)",
        "E_eff_MPa": round(E_BULK * EFF_STRUCT, 1),
        "vm_p995_MPa": round(vm99, 2), "vm_max_MPa": round(vm_max, 2),
        "sz_p995_MPa": round(sz99, 2), "tz_p995_MPa": round(tz99, 2),
        "u_max_mm": round(umax, 4),
        "SF_xy": round(sf_xy, 2), "SF_z_interlayer": round(sf_z, 2), "SF_min": round(sf, 2),
        "flag_SF_lt_2": sf < 2.0,
    }
    print(f"  {part_name}: {mh.t.shape[1]} hexes, vM99.5={vm99:.2f} MPa, tz99.5={tz99:.2f} MPa, u={umax:.4f} mm, SF_xy={sf_xy:.2f}, SF_z={sf_z:.2f}, SF={sf:.2f}")

# Analytical pin bearing check on Ø3.2 cross-pin
F_pin_side = (T_SERVO / 4.95) / 2.0  # 21.8 N per side
sigma_bear_pin = F_pin_side / (3.2 * 3.35)  # 2.03 MPa
results["LC1_pin_bearing_check"] = {
    "F_pin_per_side_N": round(F_pin_side, 2),
    "bearing_stress_MPa": round(sigma_bear_pin, 2),
    "SF_bearing": round(SIGMA_Y_XY / sigma_bear_pin, 2),
}

# ==============================================================================
# LOAD CASE 2: Motor Stall Torque on Lower Chassis Mounts (MG12A06E-060310-50)
# Stall = 0.0785 N·m (78.5 N·mm); 2x dynamic shock = 0.157 N·m (157 N·mm)
# ==============================================================================
print("=== LC2: Motor Torque on Lower Chassis ===", flush=True)
T_MOT = 78.5
T_MOT_SHOCK = 157.0
F_mot_sh = T_MOT_SHOCK / 10.0  # 15.7 N couple on 10mm flat
Z_wall = (18.0 * 2.5**2) / 6.0  # 18.75 mm^3
sig_mot_stall = (T_MOT / 10.0) * 6.0 / Z_wall
sig_mot_shock = F_mot_sh * 6.0 / Z_wall
sf_mot_stall = SIGMA_Y_Z / sig_mot_stall
sf_mot_shock = SIGMA_Y_Z / sig_mot_shock

mh_lc, _ = stl_to_skfem_hex(os.path.join(ORI_DIR, "aida_diff_lower_chassis.stl"), pitch=2.2)
P = mh_lc.p.T
fix_idx = np.where(P[:, 2] >= P[:, 2].max() - 3.0)[0]
load_idx = np.where((P[:, 2] <= P[:, 2].min() + 18.0) & (np.abs(P[:, 1]) >= 10.0))[0]
forces = {}
for ni in load_idx:
    sgn = 1.0 if P[ni, 0] >= 0 else -1.0
    forces[int(ni)] = (0.0, 0.0, sgn * (2.0 * F_mot_sh) / len(load_idx))  # both motors 2x shock
u_n, vm, sz, tz = solve_hex_elasticity(mh_lc, E_BULK * EFF_STRUCT, NU, fix_idx, forces)
vm99, vm_max = p995_max(vm)
sz99, _ = p995_max(sz)
tz99, _ = p995_max(tz)
sf_fea_lc = min(SIGMA_Y_XY / max(vm99, 1e-6), SIGMA_Y_Z / max(sz99, 1e-6), TAU_Y_Z / max(tz99, 1e-6))
results["LC2_motor_lower_chassis"] = {
    "method": f"3D Hex FEA (pitch=2.2 mm, {mh_lc.p.shape[1]} nodes, {mh_lc.t.shape[1]} hexes) + cradle cantilever",
    "load": "MG12A06E-060310-50 stall 0.0785 N·m/motor (2x shock 0.157 N·m/motor × 2)",
    "fea_vm_p995_MPa": round(vm99, 2), "fea_sz_p995_MPa": round(sz99, 2), "fea_tz_p995_MPa": round(tz99, 2),
    "cradle_bending_stall_MPa": round(sig_mot_stall, 2), "cradle_bending_2xshock_MPa": round(sig_mot_shock, 2),
    "SF_stall_z": round(sf_mot_stall, 2), "SF_2xshock_z": round(sf_mot_shock, 2),
    "SF_fea_2xshock": round(sf_fea_lc, 2),
    "SF_min": round(min(sf_mot_shock, sf_fea_lc), 2),
    "flag_SF_lt_2": min(sf_mot_shock, sf_fea_lc) < 2.0,
}
print(f"  lower_chassis: {mh_lc.t.shape[1]} hexes, FEA vM99.5={vm99:.2f} MPa, cradle 2x-shock={sig_mot_shock:.2f} MPa, SF_min={min(sf_mot_shock, sf_fea_lc):.2f}")

# ==============================================================================
# LOAD CASE 3: 0.75 m Table Drop (Head Core & Cosmetic Shells)
# m_head = 58.77 g, H = 0.75 m -> E_k = 0.4324 J
# Wood/table (delta = 2.0 mm): F_peak = 432.4 N; Concrete (delta = 1.0 mm): F_peak = 864.8 N
# ==============================================================================
print("=== LC3: 0.75 m Table Drop ===", flush=True)
M_HEAD = 0.05877
E_K = M_HEAD * 9.81 * 0.75  # 0.4324 J
F_WOOD = 2.0 * E_K / 0.0020  # 432.4 N
F_CONC = 2.0 * E_K / 0.0010  # 864.8 N

for part_name, pitch, e_fac, f_frac in [
    ("aida_head_cosmetic_front", 1.8, EFF_SHELL, 1.00),
    ("aida_head_core_m15x3", 2.0, EFF_STRUCT, 0.71),
]:
    stl_p = os.path.join(ORI_DIR, f"{part_name}.stl")
    mh, _ = stl_to_skfem_hex(stl_p, pitch=pitch)
    P = mh.p.T
    fix_idx = np.where(P[:, 2] <= P[:, 2].min() + 4.0)[0]
    load_idx = np.where(P[:, 2] >= P[:, 2].max() - 4.0)[0]
    f_apply = F_WOOD * f_frac
    forces = {int(ni): (0.0, 0.0, -f_apply / len(load_idx)) for ni in load_idx}
    u_n, vm, sz, tz = solve_hex_elasticity(mh, E_BULK * e_fac, NU, fix_idx, forces)
    vm99, vm_max = p995_max(vm)
    sz99, _ = p995_max(sz)
    tz99, _ = p995_max(tz)
    sf_xy_w = SIGMA_Y_XY / max(vm99, 1e-6)
    sf_z_w = min(SIGMA_Y_Z / max(sz99, 1e-6), TAU_Y_Z / max(tz99, 1e-6))
    sf_w = min(sf_xy_w, sf_z_w)
    sf_c = sf_w * (F_WOOD / F_CONC)
    umax = float(np.max(np.linalg.norm(u_n, axis=1)))
    results[f"LC3_drop075m_{part_name}"] = {
        "method": f"3D Hex FEA (pitch={pitch} mm, {mh.p.shape[1]} nodes, {mh.t.shape[1]} hexes)",
        "load": f"0.75m drop (m=58.77g, Ek=0.432J): wood F={f_apply:.1f}N (delta=2mm), concrete F={2*f_apply:.1f}N (delta=1mm)",
        "vm_p995_wood_MPa": round(vm99, 2), "sz_p995_wood_MPa": round(sz99, 2), "tz_p995_wood_MPa": round(tz99, 2),
        "u_max_wood_mm": round(umax, 3),
        "SF_wood_xy": round(sf_xy_w, 2), "SF_wood_z": round(sf_z_w, 2), "SF_wood_min": round(sf_w, 2),
        "SF_concrete_min": round(sf_c, 2),
        "flag_SF_lt_2": sf_w < 2.0,
    }
    print(f"  {part_name}: {mh.t.shape[1]} hexes, vM99.5(wood)={vm99:.2f} MPa, sz99.5={sz99:.2f} MPa, u={umax:.3f} mm, SF(wood)={sf_w:.2f}, SF(concrete)={sf_c:.2f}")

# ==============================================================================
# LOAD CASE 4: Magnet Attraction Preload on Head Core Pockets
# ==============================================================================
print("=== LC4: Magnet Preload on Head Core Pockets ===", flush=True)
t_ceil = 1.5
F_mag_op = 0.526   # N/pocket (1.051 N total, N40+1mm spacer; N35=1.041 N)
F_mag_snap = 25.0  # N/pocket direct contact snap during assembly
sig_mag_op = 0.75 * F_mag_op / (math.pi * t_ceil**2)
sig_mag_snap = 0.75 * F_mag_snap / (math.pi * t_ceil**2)
sf_mag_op = SIGMA_Y_Z / sig_mag_op
sf_mag_snap = SIGMA_Y_Z / sig_mag_snap
results["LC4_magnet_head_core"] = {
    "method": "Analytical clamped-plate ceiling + pocket wall Z-tension",
    "load_operating": "1.051 N total (0.526 N/pocket, N40+1mm / N35 1.041 N)",
    "load_snap_handling": "25.0 N/pocket direct contact snap",
    "stress_operating_MPa": round(sig_mag_op, 4),
    "stress_snap_MPa": round(sig_mag_snap, 2),
    "SF_operating": round(sf_mag_op, 1),
    "SF_snap_handling": round(sf_mag_snap, 2),
    "SF_min": round(sf_mag_op, 1),
    "flag_SF_lt_2": sf_mag_op < 2.0,
}
print(f"  head_core pockets: op={sig_mag_op:.4f} MPa (SF={sf_mag_op:.1f}), snap 25N={sig_mag_snap:.2f} MPa (SF={sf_mag_snap:.2f})")

# ==============================================================================
# LOAD CASE 5: 6800ZZ Bearing Press-Fit Hoop Stress in Upper Frame
# ==============================================================================
print("=== LC5: 6800ZZ Press-Fit Hoop Stress (Upper Frame) ===", flush=True)
uf_mesh = trimesh.load(os.path.join(ORI_DIR, "aida_diff_upper_frame.stl"))
sec_uf = uf_mesh.section(plane_origin=[0, 0, 54.0], plane_normal=[0, 0, 1])
v_uf = sec_uf.vertices[:, :2]
r_outer = float(np.percentile(np.hypot(v_uf[:, 0], v_uf[:, 1]), 95))
D_o = 2.0 * r_outer
D_i = 19.000
a_r = D_i / 2.0
b_r = D_o / 2.0
t_tower = b_r - a_r
k_lame = (b_r**2 + a_r**2) / (b_r**2 - a_r**2)
E_tower = E_BULK * (0.90 if t_tower <= 3.5 else EFF_STRUCT)

def lame_press_fit(delta_d_mm):
    if delta_d_mm <= 0:
        return {"delta_d_mm": round(delta_d_mm, 3), "p_contact_MPa": 0.0, "sigma_hoop_MPa": 0.0, "sigma_vm_MPa": 0.0, "SF_hoop": 999.0, "flag_SF_lt_2": False}
    p = (delta_d_mm / 2.0) * E_tower / (a_r * (k_lame + NU))
    sig_theta = p * k_lame
    sig_vm = math.sqrt(sig_theta**2 + p**2 + sig_theta * p)
    sf = SIGMA_Y_XY / sig_vm
    return {
        "delta_d_mm": round(delta_d_mm, 3),
        "p_contact_MPa": round(p, 2),
        "sigma_hoop_MPa": round(sig_theta, 2),
        "sigma_vm_MPa": round(sig_vm, 2),
        "SF_hoop": round(sf, 2),
        "flag_SF_lt_2": sf < 2.0,
    }

pf_A = lame_press_fit(19.000 - 18.898)  # As-sliced G-code min bore (no shrink)
pf_B = lame_press_fit(19.000 - 18.822)  # As-sliced + 0.40% PLA shrink
pf_C = lame_press_fit(19.000 - 18.982)  # hole_comp = +0.08 mm (+0.16 dia) + 0.40% shrink
pf_D = lame_press_fit(19.000 - 19.022)  # hole_comp = +0.10 mm (+0.20 dia) + 0.40% shrink

results["LC5_bearing_pressfit_upper_frame"] = {
    "method": "Lamé thick-walled cylinder (rigid steel 6800ZZ OD=19.000 mm in PLA tower)",
    "tower_OD_mm": round(D_o, 2),
    "tower_wall_mm": round(t_tower, 2),
    "E_tower_MPa": round(E_tower, 1),
    "k_lame": round(k_lame, 3),
    "scenario_A_as_sliced_no_shrink": pf_A,
    "scenario_B_as_sliced_0p4pct_shrink": pf_B,
    "scenario_C_holecomp_0p08_0p4pct_shrink": pf_C,
    "scenario_D_holecomp_0p10_0p4pct_shrink": pf_D,
    "SF_min_current_v3": pf_B["SF_hoop"],
    "flag_SF_lt_2": pf_B["flag_SF_lt_2"],
}
print(f"  upper_frame tower OD={D_o:.2f} mm (wall={t_tower:.2f} mm, E={E_tower:.0f} MPa, k_Lame={k_lame:.2f}):")
print(f"    As-sliced (d=18.898, 0% shrink): hoop={pf_A['sigma_hoop_MPa']} MPa, vM={pf_A['sigma_vm_MPa']} MPa, SF={pf_A['SF_hoop']}")
print(f"    As-sliced + 0.4% shrink (d=18.822): hoop={pf_B['sigma_hoop_MPa']} MPa, vM={pf_B['sigma_vm_MPa']} MPa, SF={pf_B['SF_hoop']}  <-- FLAG!")
print(f"    With hole_comp=+0.08 + 0.4% shrink (d=18.982): hoop={pf_C['sigma_hoop_MPa']} MPa, SF={pf_C['SF_hoop']}")
print(f"    With hole_comp=+0.10 + 0.4% shrink (d=19.022): hoop={pf_D['sigma_hoop_MPa']} MPa, SF={pf_D['SF_hoop']}")

json.dump(results, open(os.path.join(OUT_DIR, "fea_results.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)

# --- FIGURE 4: FEA Safety Factor Summary Chart ---
labels = [
    "LC1: Servo Stall\n(mast_servo_shaft)",
    "LC1: Servo Stall\n(mast_horn_coupler)",
    "LC1: Servo Stall\n(mast_cap)",
    "LC2: Motor 2×Shock\n(lower_chassis)",
    "LC3: 0.75m Drop Wood\n(cosmetic_front)",
    "LC3: 0.75m Drop Wood\n(head_core)",
    "LC4: Magnet Preload\n(head_core op)",
    "LC5: 6800ZZ Press-Fit\n(CURRENT v3 + 0.4% shrink)",
    "LC5: 6800ZZ Press-Fit\n(WITH hole_comp=+0.08)",
]
sfs = [
    results["LC1_servo_aida_diff_mast_servo_shaft"]["SF_min"],
    results["LC1_servo_aida_diff_mast_horn_coupler"]["SF_min"],
    results["LC1_servo_aida_diff_mast_cap_m15x3"]["SF_min"],
    results["LC2_motor_lower_chassis"]["SF_min"],
    results["LC3_drop075m_aida_head_cosmetic_front"]["SF_wood_min"],
    results["LC3_drop075m_aida_head_core_m15x3"]["SF_wood_min"],
    results["LC4_magnet_head_core"]["SF_operating"],
    pf_B["SF_hoop"],
    pf_C["SF_hoop"],
]
sfs_plot = [min(v, 25.0) for v in sfs]
colors = ["#d32f2f" if v < 2.0 else ("#f57c00" if v < 3.0 else "#2e7d32") for v in sfs]

fig, ax = plt.subplots(figsize=(10, 5.2), dpi=130)
y = np.arange(len(labels))
ax.barh(y, sfs_plot, color=colors, alpha=0.85, height=0.62)
ax.axvline(2.0, color="#d32f2f", ls="--", lw=1.5, label="Safety Factor Threshold (SF = 2.0)")
ax.axvline(1.0, color="#000", ls=":", lw=1.2, label="Yield / Failure (SF = 1.0)")
for i, (v, vp) in enumerate(zip(sfs, sfs_plot)):
    txt = f"{v:.2f}" if v < 25.0 else f"{v:.1f} (>25)"
    ax.text(vp + 0.3, i, txt, va="center", fontsize=8.5, fontweight="bold" if v < 2.0 else "normal")
ax.set_yticks(y); ax.set_yticklabels(labels, fontsize=8.5)
ax.set_xlim(0, 29)
ax.set_xlabel("Safety Factor (SF = min(SF_xy, SF_z_interlayer), display capped at 25)")
ax.set_title("AIDA v3 — 3D Hex FEA & Lamé Safety Factors (PLA E=3.5 GPa, Z-knockdown=0.5×)")
ax.legend(loc="lower right", fontsize=8)
ax.grid(axis="x", alpha=0.3)
plt.tight_layout()
fig.savefig(os.path.join(FIG_DIR, "fig4_fea_safety_factors.png"), dpi=130)
plt.close(fig)
print("Saved FEA results and fig4.")
