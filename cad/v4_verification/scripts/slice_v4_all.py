
import os, sys, json, re, uuid, shutil, zipfile, subprocess, pathlib
import numpy as np
import trimesh

BASE = "/workspace/aida-slicer-verify"
WORK = f"{BASE}/v4_work"
ORI_DIR = f"{WORK}/oriented"
CFG_DIR = f"{WORK}/configs"
BLK_DIR = f"{WORK}/blockers"
IN_DIR = f"{WORK}/in3mf"
SLICE_DIR = f"{WORK}/sliced"
COUPON_DIR = f"{WORK}/coupons"
OUT_3MF_DIR = "/workspace/aida-print-3mf/sliced_v4_20261229"
OUT_COUPON_DIR = f"{OUT_3MF_DIR}/coupons"
V3_CFG_DIR = "/workspace/aida-slicer-verify/cfg_final"
V3_3MF_DIR = "/workspace/aida-print-3mf/sliced_v3_20261229"
V3_BLK_DIR = "/workspace/aida-slicer-verify-wt/cad/slicer_verification_v3/blockers"
BIN_BAMBU = f"{BASE}/bambu/squashfs-root/bin/bambu-studio"

for d in [CFG_DIR, BLK_DIR, IN_DIR, SLICE_DIR, COUPON_DIR, OUT_3MF_DIR, OUT_COUPON_DIR]:
    os.makedirs(d, exist_ok=True)

PARTS = [
    "aida_head_cosmetic_front",
    "aida_head_cosmetic_rear",
    "aida_head_core_m15x3",
    "aida_head_core_rear_cover",
    "aida_diff_lower_chassis",
    "aida_diff_upper_frame",
    "aida_diff_mast_cap_m15x3",
    "aida_diff_mast_servo_shaft",
    "aida_diff_mast_horn_coupler",
]

env_bambu = dict(os.environ)
env_bambu["LD_LIBRARY_PATH"] = ""

def make_blocker_mesh(d):
    t = d["type"]
    if t == "box":
        lo = np.array(d["lo"]); hi = np.array(d["hi"])
        g = trimesh.creation.box(extents=hi - lo); g.apply_translation((lo + hi) / 2)
    elif t == "cyl_z":
        g = trimesh.creation.cylinder(radius=d["r"], height=d["z1"] - d["z0"], sections=d.get("sec", 64))
        g.apply_translation([d["cx"], d["cy"], (d["z0"] + d["z1"]) / 2])
    elif t == "cyl_x":
        g = trimesh.creation.cylinder(radius=d["r"], height=d["x1"] - d["x0"], sections=d.get("sec", 64))
        g.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [0, 1, 0]))
        g.apply_translation([(d["x0"] + d["x1"]) / 2, d["cy"], d["cz"]])
    elif t == "cyl_y":
        g = trimesh.creation.cylinder(radius=d["r"], height=d["y1"] - d["y0"], sections=d.get("sec", 64))
        g.apply_transform(trimesh.transformations.rotation_matrix(np.pi / 2, [1, 0, 0]))
        g.apply_translation([d["cx"], (d["y0"] + d["y1"]) / 2, d["cz"]])
    elif t == "ring_z":
        g = trimesh.creation.annulus(r_min=d["r0"], r_max=d["r1"], height=d["z1"] - d["z0"], sections=d.get("sec", 96))
        g.apply_translation([d["cx"], d["cy"], (d["z0"] + d["z1"]) / 2])
    else:
        raise ValueError(t)
    assert g.is_watertight, d
    return g

def build_input_3mf(name, stl_path, out_3mf, blockers, proj_settings_bytes):
    m = trimesh.load(stl_path, force="mesh")
    b = m.bounds; c = (b[0] + b[1]) / 2.0
    def mesh_xml(mesh):
        v = "".join(f'<vertex x="{x-c[0]:.6f}" y="{y-c[1]:.6f}" z="{z-c[2]:.6f}"/>' for x, y, z in mesh.vertices)
        t = "".join(f'<triangle v1="{a}" v2="{b_}" v3="{c_}"/>' for a, b_, c_ in mesh.faces)
        return v, t
    objs = []; parts = []
    allm = [("normal_part", name + ".stl", m)] + [(d.get("subtype", "support_blocker"), d.get("label", "blocker"), make_blocker_mesh(d)) for d in blockers]
    for i, (sub, lab, mesh) in enumerate(allm):
        oid = i + 1
        v, t = mesh_xml(mesh)
        objs.append(f'''<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" requiredextensions="p">
 <metadata name="BambuStudio:3mfVersion">1</metadata>
 <resources>
  <object id="{oid}" p:UUID="00010000-81cb-4c03-9d28-{oid:012d}" type="model">
   <mesh><vertices>{v}</vertices><triangles>{t}</triangles></mesh>
  </object>
 </resources>
 <build/>
</model>''')
        parts.append((oid, sub, lab, len(mesh.faces)))
    root_id = len(allm) + 1
    comps = "".join(f'    <component p:path="/3D/Objects/object_{oid}.model" objectid="{oid}" p:UUID="00010000-b206-40ff-9872-{oid:012d}" transform="1 0 0 0 1 0 0 0 1 {c[0]:.6f} {c[1]:.6f} {c[2]:.6f}"/>\n' for oid, _, _, _ in parts)
    model = f'''<?xml version="1.0" encoding="UTF-8"?>
<model unit="millimeter" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" xmlns:p="http://schemas.microsoft.com/3dmanufacturing/production/2015/06" requiredextensions="p">
 <metadata name="Application">BambuStudio-02.09.02.65</metadata>
 <metadata name="BambuStudio:3mfVersion">1</metadata>
 <resources>
  <object id="{root_id}" p:UUID="00000001-61cb-4c03-9d28-80fed5dfa1dc" type="model">
   <components>
{comps}   </components>
  </object>
 </resources>
 <build p:UUID="2c7c17d8-22b5-4d84-8835-1976022ea369">
  <item objectid="{root_id}" p:UUID="00000002-b1ec-4553-aec9-835e5b724bb4" transform="1 0 0 0 1 0 0 0 1 128 128 0" printable="1"/>
 </build>
</model>'''
    ps = "".join(f'''    <part id="{oid}" subtype="{sub}" uuid="{uuid.uuid4()}">
      <metadata key="name" value="{lab}"/>
      <metadata key="matrix" value="1 0 0 {c[0]:.6f} 0 1 0 {c[1]:.6f} 0 0 1 {c[2]:.6f} 0 0 0 1"/>
      <mesh_stat face_count="{nf}" edges_fixed="0" degenerate_facets="0" facets_removed="0" facets_reversed="0" backwards_edges="0"/>
    </part>
''' for oid, sub, lab, nf in parts)
    ms = f'''<?xml version="1.0" encoding="UTF-8"?>
<config>
  <object id="{root_id}">
    <metadata key="name" value="{name}.stl"/>
    <metadata key="extruder" value="1"/>
    <metadata face_count="{len(m.faces)}"/>
{ps}  </object>
  <plate>
    <metadata key="plater_id" value="1"/>
    <metadata key="plater_name" value=""/>
    <metadata key="locked" value="false"/>
    <model_instance>
      <metadata key="object_id" value="{root_id}"/>
      <metadata key="instance_id" value="0"/>
      <metadata key="identify_id" value="15"/>
    </model_instance>
  </plate>
  <assemble></assemble>
</config>'''
    ct = '''<?xml version="1.0" encoding="UTF-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
 <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
 <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>
 <Default Extension="png" ContentType="image/png"/>
 <Default Extension="gcode" ContentType="text/x.gcode"/>
</Types>'''
    rels = '''<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
 <Relationship Target="/3D/3dmodel.model" Id="rel-1" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>
</Relationships>'''
    mrels = '''<?xml version="1.0" encoding="UTF-8"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
''' + "".join(f' <Relationship Target="/3D/Objects/object_{oid}.model" Id="rel-{oid}" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n' for oid, _, _, _ in parts) + "</Relationships>"
    with zipfile.ZipFile(out_3mf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", ct)
        z.writestr("_rels/.rels", rels)
        z.writestr("3D/3dmodel.model", model)
        z.writestr("3D/_rels/3dmodel.model.rels", mrels)
        z.writestr("Metadata/model_settings.config", ms)
        for idx, xml in enumerate(objs, 1):
            z.writestr(f"3D/Objects/object_{idx}.model", xml)
        z.writestr("Metadata/project_settings.config", proj_settings_bytes)

def parse_time_sec(tstr):
    sec = 0
    for val, unit in re.findall(r"(\d+)\s*([hms])", tstr):
        sec += int(val) * (3600 if unit == "h" else 60 if unit == "m" else 1)
    return sec

print("=== 1. SLICING ALL 9 v4 PARTS IN BAMBU STUDIO CLI ===", flush=True)
summary = {}
total_sec = 0
total_g = 0.0

for part in PARTS:
    cfg = json.load(open(f"{V3_CFG_DIR}/{part}.json"))
    blk = json.load(open(f"{V3_BLK_DIR}/{part}.json"))
    # Extract v3.1 Metadata/project_settings.config from sliced_v3_20261229/{part}.3mf
    with zipfile.ZipFile(f"{V3_3MF_DIR}/{part}.3mf", "r") as z3:
        ps_cfg = json.loads(z3.read("Metadata/project_settings.config").decode("utf-8"))

    # Apply v3.1 official P1S reconciliations to process cfg (scalar strings!)
    cfg["precise_outer_wall"] = "1"
    ps_cfg["precise_outer_wall"] = "1"
    if part in ("aida_diff_lower_chassis", "aida_head_core_rear_cover"):
        cfg["xy_hole_compensation"] = "0.04"
        ps_cfg["xy_hole_compensation"] = "0.04"
    if part not in ("aida_head_cosmetic_front", "aida_head_cosmetic_rear"):
        cfg["outer_wall_speed"] = "200"
        ps_cfg["outer_wall_speed"] = ["200", "200"]

    # v4 CAD-enabled setting updates:
    if part == "aida_diff_upper_frame":
        # Reset xy_hole_compensation to 0 (6800ZZ bore Ø19.060 is now in CAD!)
        cfg["xy_hole_compensation"] = "0"
        ps_cfg["xy_hole_compensation"] = "0"
        for b in blk:
            if b.get("label") == "blk_bore":
                b["r"] = 9.65
    elif part == "aida_diff_mast_cap_m15x3":
        # 45-deg taper eliminates wing cantilever -> ZERO support, ZERO raft, 6 mm brim!
        for d_ in (cfg, ps_cfg):
            d_["enable_support"] = "0"
            d_["raft_layers"] = "0"
            d_["brim_type"] = "outer_only"
            d_["brim_width"] = "6"
        blk = []

    cfg_path = f"{CFG_DIR}/{part}.json"
    blk_path = f"{BLK_DIR}/{part}.json"
    in_3mf = f"{IN_DIR}/{part}.3mf"
    json.dump(cfg, open(cfg_path, "w"), indent=2)
    json.dump(blk, open(blk_path, "w"), indent=2)
    build_input_3mf(part, f"{ORI_DIR}/{part}.stl", in_3mf, blk, json.dumps(ps_cfg, indent=4).encode("utf-8"))

    pdir = f"{SLICE_DIR}/{part}"
    os.makedirs(pdir, exist_ok=True)
    cmd = [
        BIN_BAMBU, "--datadir", f"{BASE}/bsdata_bambu",
        "--load-settings", f"/workspace/aida-print-3mf/profiles/machine_p1s_04.json;{cfg_path}",
        "--load-filaments", "/workspace/aida-print-3mf/profiles/fil_generic_pla.json",
        "--orient", "0", "--arrange", "1", "--ensure-on-bed", "--slice", "0",
        "--outputdir", ".", "--export-3mf", f"{part}.3mf", in_3mf,
    ]
    proc = subprocess.run(cmd, cwd=pdir, env=env_bambu, capture_output=True, text=True, timeout=180)
    assert proc.returncode == 0, f"{part} slice failed: {proc.stderr[-400:]}"
    shutil.copy2(f"{pdir}/{part}.3mf", f"{OUT_3MF_DIR}/{part}.3mf")

    hdr = open(f"{pdir}/plate_1.gcode").read(12000)
    mt = re.search(r";\s*total estimated time:\s*([^;\n]+)", hdr) or re.search(r";\s*estimated printing time[^=]*=\s*([^;\n]+)", hdr)
    mg = re.search(r";\s*total filament weight \[g\]\s*:\s*([0-9.]+)", hdr)
    rj = json.load(open(f"{pdir}/result.json"))
    warns = rj["sliced_plates"][0].get("warnings", [])
    tstr = mt.group(1).strip() if mt else "?"
    gval = float(mg.group(1)) if mg else 0.0
    sval = parse_time_sec(tstr)
    total_sec += sval
    total_g += gval
    summary[part] = {"ok": True, "time": tstr, "sec": sval, "grams": round(gval, 2), "warnings": len(warns), "warning_texts": warns}
    print(f"  {part:30s} | {tstr:12s} | {gval:6.2f} g | warns={len(warns)}", flush=True)

hh = total_sec // 3600; mm = (total_sec % 3600) // 60; ss = total_sec % 60
summary["_total"] = {"time": f"{hh}h {mm}m {ss}s", "sec": total_sec, "grams": round(total_g, 2)}
print(f"TOTAL 9 PARTS: {hh}h {mm}m {ss}s, {total_g:.2f} g", flush=True)
json.dump(summary, open(f"{WORK}/v4_slice_summary.json", "w"), indent=2)

print("\n=== 2. RE-CUTTING & SLICING 5 v4 FIT-TEST COUPONS ===", flush=True)
def box_clip(mesh, bmin, bmax):
    ext = np.array(bmax) - np.array(bmin)
    ctr = 0.5 * (np.array(bmin) + np.array(bmax))
    bx = trimesh.creation.box(extents=ext)
    bx.apply_translation(ctr)
    res = trimesh.boolean.intersection([mesh, bx], engine="manifold")
    res.apply_translation([
        -res.bounds[0][0] - (res.bounds[1][0] - res.bounds[0][0]) / 2,
        -res.bounds[0][1] - (res.bounds[1][1] - res.bounds[0][1]) / 2,
        -res.bounds[0][2],
    ])
    return res

# Coupon 1: 6800ZZ bore section from v4 upper_frame (now Ø19.060 in CAD, xy_hole_compensation=0!)
box_clip(trimesh.load(f"{ORI_DIR}/aida_diff_upper_frame.stl"), [-15, -15, 45.0], [15, 15, 53.0]).export(f"{COUPON_DIR}/coupon_1_6800zz_bore.stl")
# Coupon 2: Ø3.2 teardrop cross-pin + Ø9.9 shaft segment from v4 mast_servo_shaft
box_clip(trimesh.load(f"{ORI_DIR}/aida_diff_mast_servo_shaft.stl"), [-10, -10, 0.0], [10, 10, 12.0]).export(f"{COUPON_DIR}/coupon_2_shaft_pin_3p2.stl")
# Coupon 3: M2/M3 holes block
blk3 = trimesh.creation.box(extents=[28.0, 12.0, 4.0]); blk3.apply_translation([0, 0, 2.0])
holes3 = []
for hx, hd in [(-9.5, 3.40), (-3.0, 3.51), (3.5, 2.20), (9.5, 1.60)]:
    cyl = trimesh.creation.cylinder(radius=hd / 2.0, height=6.0, sections=64); cyl.apply_translation([hx, 0, 2.0]); holes3.append(cyl)
trimesh.boolean.difference([blk3] + holes3, engine="manifold").export(f"{COUPON_DIR}/coupon_3_m2_m3_holes.stl")
# Coupon 4: Single φ15x3 magnet pocket from v4 mast_cap
box_clip(trimesh.load(f"{ORI_DIR}/aida_diff_mast_cap_m15x3.stl"), [0.0, -10.0, 8.0], [18.0, 10.0, 15.0]).export(f"{COUPON_DIR}/coupon_4_magnet_pocket.stl")
# Coupon 5: v4 mast_horn_coupler (with -Z teardrop pin hole!)
shutil.copy2(f"{ORI_DIR}/aida_diff_mast_horn_coupler.stl", f"{COUPON_DIR}/coupon_5_servo_horn_spline.stl")

COUPONS = [
    ("coupon_1_6800zz_bore",       f"{CFG_DIR}/aida_diff_upper_frame.json"),
    ("coupon_2_shaft_pin_3p2",     f"{CFG_DIR}/aida_diff_mast_servo_shaft.json"),
    ("coupon_3_m2_m3_holes",       f"{CFG_DIR}/aida_diff_upper_frame.json"),
    ("coupon_4_magnet_pocket",     f"{CFG_DIR}/aida_diff_mast_cap_m15x3.json"),
    ("coupon_5_servo_horn_spline", f"{CFG_DIR}/aida_diff_mast_horn_coupler.json"),
]
c_rows = []
c_sec = 0; c_g = 0.0
for cname, base_cfg in COUPONS:
    cfg = json.load(open(base_cfg))
    cfg["enable_support"] = "0"
    cfg["raft_layers"] = "0"
    if cname == "coupon_2_shaft_pin_3p2":
        cfg["brim_type"] = "outer_only"; cfg["brim_width"] = "5"
    elif cname == "coupon_5_servo_horn_spline":
        cfg["brim_type"] = "outer_only"; cfg["brim_width"] = "6"
    else:
        cfg["brim_type"] = "no_brim"; cfg["brim_width"] = "0"
    ccfgp = f"{COUPON_DIR}/{cname}.json"
    json.dump(cfg, open(ccfgp, "w"), indent=2)
    cwork = f"{COUPON_DIR}/slice_{cname}"
    os.makedirs(cwork, exist_ok=True)
    cmd = [
        BIN_BAMBU, "--datadir", f"{BASE}/bsdata_bambu",
        "--load-settings", f"/workspace/aida-print-3mf/profiles/machine_p1s_04.json;{ccfgp}",
        "--load-filaments", "/workspace/aida-print-3mf/profiles/fil_generic_pla.json",
        "--orient", "0", "--arrange", "1", "--ensure-on-bed", "--slice", "0",
        "--outputdir", ".", "--export-3mf", f"{cname}.3mf", f"{COUPON_DIR}/{cname}.stl",
    ]
    proc = subprocess.run(cmd, cwd=cwork, env=env_bambu, capture_output=True, text=True, timeout=120)
    assert proc.returncode == 0, f"Coupon {cname} failed: {proc.stderr[-300:]}"
    shutil.copy2(f"{cwork}/{cname}.3mf", f"{OUT_COUPON_DIR}/{cname}.3mf")
    hdr = open(f"{cwork}/plate_1.gcode").read(8000)
    mt = re.search(r";\s*total estimated time:\s*([^;\n]+)", hdr) or re.search(r";\s*estimated printing time[^=]*=\s*([^;\n]+)", hdr)
    mg = re.search(r";\s*total filament weight \[g\]\s*:\s*([0-9.]+)", hdr)
    rj = json.load(open(f"{cwork}/result.json"))
    warns = len(rj["sliced_plates"][0].get("warnings", []))
    tstr = mt.group(1).strip() if mt else "?"
    gval = float(mg.group(1)) if mg else 0.0
    sval = parse_time_sec(tstr)
    c_sec += sval; c_g += gval
    print(f"  COUPON {cname:28s} | {tstr:10s} | {gval:5.2f} g | warns={warns}", flush=True)
    c_rows.append({"coupon": cname, "time": tstr, "sec": sval, "grams": round(gval, 2), "warnings": warns})

json.dump({"coupons": c_rows, "total_sec": c_sec, "total_grams": round(c_g, 2)}, open(f"{COUPON_DIR}/coupons_summary.json", "w"), indent=2)
print(f"COUPONS TOTAL: {c_sec//60}m {c_sec%60}s, {c_g:.2f} g")

# Zip v4 STLs
stl_dir = pathlib.Path("/workspace/aida-print-3mf/final_9parts_v4_20261229_stls")
zip_path = pathlib.Path("/workspace/aida-print-3mf/aida_final_9parts_v4_20261229_stl.zip")
with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
    for f in sorted(stl_dir.iterdir()):
        if f.is_file():
            zf.write(f, arcname=f.name)
print(f"ZIP written: {zip_path} ({zip_path.stat().st_size} bytes)")
