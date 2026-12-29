
import os, sys, json, pathlib
import numpy as np
import trimesh

sys.path.insert(0, "/workspace/aida-cad-opt/cad")
sys.path.insert(0, "/tmp/v3-fixes/src")
import generate_diff_drive_unit as g
import gen_v3 as h

V4_STL_DIR = pathlib.Path("/workspace/aida-print-3mf/final_9parts_v4_20261229_stls")
V3_STL_DIR = pathlib.Path("/workspace/aida-print-3mf/final_9parts_v3_20261229_stls")
WORK_DIR = pathlib.Path("/workspace/aida-slicer-verify/v4_work")
ORI_DIR = WORK_DIR / "oriented"
ORI_DIR.mkdir(parents=True, exist_ok=True)

ALL_PARTS = sorted([p.name for p in V4_STL_DIR.glob("*.stl")])
v4m = {fn[:-4]: trimesh.load(V4_STL_DIR / fn, force="mesh") for fn in ALL_PARTS}

def inter_vol(a, b):
    if not (a.bounds[0] <= b.bounds[1]).all() or not (b.bounds[0] <= a.bounds[1]).all():
        return 0.0
    try:
        r = trimesh.boolean.intersection([a, b], engine="manifold")
        return float(r.volume) if (r is not None and not r.is_empty) else 0.0
    except Exception:
        return -1.0

print("=== 1. HEAD REFERENCE HARDWARE INTERFERENCE ===")
core_info = {"camera_face_y": -25.5, "pad_positions": []}
head_refs = h.make_reference_meshes(core_info)
head_ref_res = []
for rname, rmesh in head_refs:
    if "sphere" in rname or rmesh is None or rmesh.is_empty or rmesh.bounds is None:
        continue
    v = inter_vol(v4m["aida_head_core_m15x3"], rmesh)
    ok = (0.0 <= v < 0.5)
    head_ref_res.append({"ref": rname, "vol_mm3": round(v, 4), "pass": ok})
    print(f"  head_core vs {rname:32s}: {v:.4f} mm3 {'PASS' if ok else 'FAIL'}")

mic = h.microphone_duct_dimensions()
mic_probe = trimesh.creation.cylinder(radius=h.P.microphone_duct_inner_radius - 0.05, height=mic["height"] + 0.2)
mic_probe.apply_translation((mic["center_x"], mic["center_y"], (mic["bottom_z"] + mic["top_z"]) / 2.0))
v_mic = inter_vol(v4m["aida_head_core_m15x3"], mic_probe)
print(f"  mic_bore blocked: {v_mic:.4f} mm3 {'PASS' if v_mic < 0.05 else 'FAIL'}")

print("\n=== 2. BODY REFERENCE HARDWARE INTERFERENCE ===")
body_ref_res = []
ref_dir = pathlib.Path("/tmp/v3-fixes/refs")
for rf in sorted(ref_dir.glob("reference_*.stl")):
    rname = rf.stem
    if "shell" in rname:
        continue
    rmesh = trimesh.load(rf, force="mesh")
    for bname in ["aida_diff_upper_frame", "aida_diff_mast_cap_m15x3", "aida_diff_mast_servo_shaft", "aida_diff_mast_horn_coupler"]:
        v = inter_vol(v4m[bname], rmesh)
        if v > 0.01 or v < 0:
            print(f"  {bname:30s} vs {rname:32s}: {v:.4f} mm3")
        body_ref_res.append({"part": bname, "ref": rname, "vol_mm3": round(v, 4)})
n_body_bad = sum(1 for x in body_ref_res if x["vol_mm3"] >= 0.5 or x["vol_mm3"] < 0)
print(f"  Body ref pairs checked: {len(body_ref_res)}, issues (>=0.5 mm3): {n_body_bad}")

print("\n=== 3. KEY GEOMETRIC CLEARANCES & WALLS ===")
mc = v4m["aida_diff_mast_cap_m15x3"]
uf = v4m["aida_diff_upper_frame"]
hc = v4m["aida_head_core_m15x3"]
r_mc_max = float(np.linalg.norm(mc.vertices, axis=1).max())
gap_mc_uf = float(mc.bounds[0, 2] - uf.bounds[1, 2])
sec_mc = mc.section(plane_origin=[0,0,45.05], plane_normal=[0,0,1])
bed_area_mc = abs(sec_mc.to_2D()[0].area) if sec_mc is not None else 0.0
# Check M3x16 screw + nut access in mast_cap at z=47.5
m3_screw = trimesh.creation.cylinder(radius=1.55, height=16.0)
m3_screw.apply_transform(trimesh.transformations.rotation_matrix(np.radians(90), [0,1,0]))
m3_screw.apply_translation((0, 0, 47.5))
v_m3_mc = inter_vol(mc, m3_screw)
v_m3_sh = inter_vol(v4m["aida_diff_mast_servo_shaft"], m3_screw)
# Check M3 nut (r=3.2mm across corners, h=2.4mm) seated at x=+6.5..+8.9 and head (r=2.8mm, h=2.0mm) at x=-8.5..-6.5
m3_nut = trimesh.creation.cylinder(radius=3.2, height=2.4, sections=6)
m3_nut.apply_transform(trimesh.transformations.rotation_matrix(np.radians(90), [0,1,0]))
m3_nut.apply_translation((6.5 + 1.2 + 0.05, 0, 47.5))
v_nut = inter_vol(mc, m3_nut)
m3_head = trimesh.creation.cylinder(radius=2.8, height=2.2)
m3_head.apply_transform(trimesh.transformations.rotation_matrix(np.radians(90), [0,1,0]))
m3_head.apply_translation((-6.5 - 1.1 - 0.05, 0, 47.5))
v_head = inter_vol(mc, m3_head)
# Check Ø3.0x18 pin through coupler + shaft at z=19.75
pin = trimesh.creation.cylinder(radius=1.52, height=18.0)
pin.apply_transform(trimesh.transformations.rotation_matrix(np.radians(90), [0,1,0]))
pin.apply_translation((0, 0, 19.75))
v_pin_c = inter_vol(v4m["aida_diff_mast_horn_coupler"], pin)
v_pin_s = inter_vol(v4m["aida_diff_mast_servo_shaft"], pin)

# Check upper_frame bore diameter directly on STL
sec_uf = uf.section(plane_origin=[0,0,30.5], plane_normal=[0,0,1])
v2 = sec_uf.vertices[:, :2]
rs = np.hypot(v2[:,0], v2[:,1])
bore_rs = rs[(rs > 8.5) & (rs < 10.2)]
outer_rs = rs[rs > 10.5]
uf_bore_d = 2.0 * float(np.median(bore_rs))
uf_outer_r = float(np.percentile(outer_rs, 5))

print(f"  upper_frame bore STL dia = {uf_bore_d:.3f} mm (CAD nominal 19.060), min tower wall = {uf_outer_r - uf_bore_d/2:.2f} mm")
print(f"  mast_cap max 3D r = {r_mc_max:.3f} mm (margin {72.5 - r_mc_max:.3f} mm), gap to upper_frame = {gap_mc_uf:.3f} mm, bed area = {bed_area_mc:.1f} mm2")
print(f"  mast_cap M3x16 screw inter={v_m3_mc:.4f}, shaft={v_m3_sh:.4f}, nut={v_nut:.4f}, head={v_head:.4f} mm3")
print(f"  coupler/shaft Ø3 pin inter: coupler={v_pin_c:.4f}, shaft={v_pin_s:.4f} mm3")

print("\n=== 4. ORIENT ALL 9 v4 STLs FOR SLICING ===")
rot = {
    'aida_diff_mast_horn_coupler': ('x', 180),
    'aida_head_core_rear_cover': ('x', 90),
    'aida_head_cosmetic_front': ('x', -90),
    'aida_head_cosmetic_rear': ('x', 90),
}
orient_info = {}
for fn in ALL_PARTS:
    name = fn[:-4]
    m = trimesh.load(V4_STL_DIR / fn, force="mesh")
    if name in rot:
        ax, a = rot[name]
        v = [1,0,0] if ax == 'x' else [0,1,0]
        m.apply_transform(trimesh.transformations.rotation_matrix(np.radians(a), v))
    m.apply_translation([0, 0, -m.bounds[0][2]])
    m.export(ORI_DIR / fn)
    s05 = m.section(plane_origin=[0,0,0.05], plane_normal=[0,0,1])
    a05 = round(abs(s05.to_2D()[0].area), 1) if s05 is not None else 0.0
    orient_info[name] = {"ext": m.extents.round(2).tolist(), "a005": a05}
    print(f"  oriented {name:30s} ext={orient_info[name]['ext']} bed_a005={a05} mm2")

# Also check overhangs (>45 deg downward faces) on mast_cap v4 vs v3!
for label, path in [("v3", V3_STL_DIR / "aida_diff_mast_cap_m15x3.stl"), ("v4", ORI_DIR / "aida_diff_mast_cap_m15x3.stl")]:
    mm = trimesh.load(path, force="mesh")
    if label == "v3":
        mm.apply_translation([0, 0, -mm.bounds[0][2]])
    nz = mm.face_normals[:, 2]
    cz = mm.triangles_center[:, 2]
    # faces with normal z < -cos(45 deg) = -0.7071 and above z=0.2 (excluding bed)
    ov_mask = (nz < -0.7071 - 0.01) & (cz > 0.2)
    ov_area = float(mm.area_faces[ov_mask].sum())
    print(f"  mast_cap {label} >45-deg overhang area (z>0.2): {ov_area:.2f} mm2")

res_out = {
    "head_refs": head_ref_res,
    "mic_bore_blocked_mm3": round(v_mic, 4),
    "body_ref_issues": n_body_bad,
    "uf_bore_stl_d": round(uf_bore_d, 3),
    "uf_tower_wall_mm": round(uf_outer_r - uf_bore_d/2, 2),
    "mast_cap_max_r_mm": round(r_mc_max, 3),
    "mast_cap_uf_gap_mm": round(gap_mc_uf, 3),
    "mast_cap_bed_area_mm2": round(bed_area_mc, 1),
    "m3_checks": {"mc": round(v_m3_mc,4), "sh": round(v_m3_sh,4), "nut": round(v_nut,4), "head": round(v_head,4)},
    "pin_checks": {"coupler": round(v_pin_c,4), "shaft": round(v_pin_s,4)},
    "orient_info": orient_info,
}
(WORK_DIR / "v4_assembly_checks.json").write_text(json.dumps(res_out, indent=2))
print("DONE: v4_assembly_checks.json written.")
