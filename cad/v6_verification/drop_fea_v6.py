import sys, json, numpy as np, trimesh, skfem
from skfem.helpers import sym_grad, trace
from scipy.sparse.linalg import spsolve
REPO = "/workspace/aida-v4-audit"
src = open(REPO + "/cad/v4_verification/scripts/verify_v4_hp.py").read()
# reuse the exact v4 helper definitions
a = src.index("def stl_to_skfem_hex"); b = src.index("fea_res = {}")
ns = dict(np=np, trimesh=trimesh, skfem=skfem, sym_grad=sym_grad, trace=trace, spsolve=spsolve)
exec(src[a:b], ns)
stl_to_skfem_hex = ns["stl_to_skfem_hex"]; solve = ns["solve_hex_elasticity"]; p995 = ns["p995_max"]
E_BULK=3500.0; NU=0.35; SIGMA_Y_XY=50.0; SIGMA_Y_Z=25.0; TAU_Y_Z=18.0; EFF_STRUCT=0.65; EFF_SHELL=0.90

def orient(part, m):
    m = m.copy()
    if part == "aida_head_cosmetic_front":
        # print orientation used by v4 FEA: rotate assembly frame so the front face points up
        m.apply_transform(trimesh.transformations.rotation_matrix(-np.pi/2, [1,0,0]))
    m.apply_translation([0,0,-m.bounds[0][2]])
    return m

def lc3(path, part, mass_g):
    pitch, e_fac, f_frac = (1.8, EFF_SHELL, 1.00) if "cosmetic" in part else (2.0, EFF_STRUCT, 0.71)
    E_K = mass_g/1000*9.81*0.75
    F_WOOD = 2*E_K/0.0020; F_CONC = 2*E_K/0.0010
    mh,_ = stl_to_skfem_hex(path, pitch)
    P = mh.p.T
    fix = np.where(P[:,2] <= P[:,2].min()+4.0)[0]
    load = np.where(P[:,2] >= P[:,2].max()-4.0)[0]
    f_app = F_WOOD*f_frac
    forces = {int(n):(0.0,0.0,-f_app/len(load)) for n in load}
    u, vm, sz, tz = solve(mh, E_BULK*e_fac, NU, fix, forces)
    vm99=p995(vm)[0]; sz99=p995(sz)[0]; tz99=p995(tz)[0]
    sf_w = min(SIGMA_Y_XY/max(vm99,1e-6), SIGMA_Y_Z/max(sz99,1e-6), TAU_Y_Z/max(tz99,1e-6))
    return dict(part=part, mass_g=mass_g, hexes=int(mh.t.shape[1]), F_wood_N=round(f_app,1), vm995=round(vm99,2), sz995=round(sz99,2), tz995=round(tz99,2), SF_wood=round(sf_w,3), SF_concrete=round(sf_w*F_WOOD/F_CONC,3), z_extent=round(float(P[:,2].max()-P[:,2].min()),2))

out = []
# 1) reproduce v4 reference
for part in ["aida_head_core_m15x3","aida_head_cosmetic_front"]:
    r = lc3(f"/workspace/aida-slicer-verify/v4_work/oriented/{part}.stl", part, 59.67); r["case"]="v4_oriented_ref"; out.append(r); print(r, flush=True)
# 2) v5 assembly meshes oriented the same way (sanity)
for part in ["aida_head_core_m15x3","aida_head_cosmetic_front"]:
    m = trimesh.load(f"/workspace/aida-print-3mf/final_9parts_v5_20261231_stls/{part}.stl", force="mesh")
    o = orient(part, m); p=f"/workspace/aida-v6-drop/v5_{part}_oriented.stl"; o.export(p)
    ref = trimesh.load(f"/workspace/aida-slicer-verify/v4_work/oriented/{part}.stl", force="mesh")
    print("  v5 oriented bounds", o.bounds.round(2).tolist(), "ref", ref.bounds.round(2).tolist(), flush=True)
    r = lc3(p, part, 59.67); r["case"]="v5_assembly_oriented"; out.append(r); print(r, flush=True)
# 3) v6
for mass in [59.67, 67.354, 68.354]:
  for part in ["aida_head_core_m15x3","aida_head_cosmetic_front"]:
    m = trimesh.load(f"{REPO}/cad/output/{part}.stl", force="mesh")
    o = orient(part, m); p=f"/workspace/aida-v6-drop/v6_{part}_oriented.stl"; o.export(p)
    r = lc3(p, part, mass); r["case"]="v6"; out.append(r); print(r, flush=True)
payload = json.dumps(out, indent=1)
for output_path in ["/workspace/aida-v6-drop/drop_fea_v6.json", f"{REPO}/cad/v6_verification/drop_fea_v6.json"]:
    with open(output_path, "w") as f:
        f.write(payload)
