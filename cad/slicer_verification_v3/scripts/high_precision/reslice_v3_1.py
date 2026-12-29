import os, sys, json, shutil, subprocess, zipfile, re
import numpy as np
import trimesh

BASE = "/workspace/aida-slicer-verify"
WT_CFG_DIR = "/workspace/aida-slicer-verify-wt/cad/slicer_verification_v3/configs"
WT_BLK_DIR = "/workspace/aida-slicer-verify-wt/cad/slicer_verification_v3/blockers"
SLICED_DIR = "/workspace/aida-print-3mf/sliced_v3_20261229"
OUT_DIR = f"{BASE}/hp_val/reslice_v3_1"
BAMBU_BIN = f"{BASE}/bambu/squashfs-root/bin/bambu-studio"
os.makedirs(OUT_DIR, exist_ok=True)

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

# Settings updates justified by high-precision validation:
# 1. precise_outer_wall = "1" on all 9 parts
# 2. upper_frame: xy_hole_compensation = "0.08" (fixes 6800ZZ bore SF 1.59 -> 15.69)
# 3. rear_cover & lower_chassis: xy_hole_compensation = "0.04"
# 4. outer_wall_speed: normalize ['200', '350'] -> ['200', '200'] on 0.12/0.16 mm non-shell parts
OVERRIDES = {
    "aida_diff_upper_frame": {"xy_hole_compensation": "0.08", "precise_outer_wall": "1"},
    "aida_diff_lower_chassis": {"xy_hole_compensation": "0.04", "precise_outer_wall": "1"},
    "aida_head_core_rear_cover": {"xy_hole_compensation": "0.04", "precise_outer_wall": "1", "outer_wall_speed": ["200", "200"]},
    "aida_head_core_m15x3": {"precise_outer_wall": "1", "outer_wall_speed": ["200", "200"]},
    "aida_diff_mast_cap_m15x3": {"precise_outer_wall": "1", "outer_wall_speed": ["200", "200"]},
    "aida_diff_mast_servo_shaft": {"precise_outer_wall": "1", "outer_wall_speed": ["200", "200"]},
    "aida_diff_mast_horn_coupler": {"precise_outer_wall": "1", "outer_wall_speed": ["200", "200"]},
    "aida_head_cosmetic_front": {"precise_outer_wall": "1"},
    "aida_head_cosmetic_rear": {"precise_outer_wall": "1"},
}

summary = {}
total_sec = 0
total_g = 0.0

for part in PARTS:
    src_3mf = os.path.join(SLICED_DIR, f"{part}.3mf")
    pdir = os.path.join(OUT_DIR, part)
    os.makedirs(pdir, exist_ok=True)
    in_3mf = os.path.join(pdir, f"{part}_in.3mf")
    out_3mf = os.path.join(pdir, f"{part}.3mf")

    # Patch Metadata/project_settings.config inside existing 3MF (preserves all blockers & transforms!)
    with zipfile.ZipFile(src_3mf, "r") as zin, zipfile.ZipFile(in_3mf, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            # Strip old gcode so Bambu Studio re-slices cleanly
            if item.filename.startswith("Metadata/plate_1.gcode"):
                continue
            data = zin.read(item.filename)
            if item.filename == "Metadata/project_settings.config":
                cfg = json.loads(data.decode("utf-8"))
                for k, v in OVERRIDES.get(part, {}).items():
                    cfg[k] = v
                data = json.dumps(cfg, indent=4).encode("utf-8")
                # Also save updated config JSON to worktree
                wt_cfg_path = os.path.join(WT_CFG_DIR, f"{part}.json")
                if os.path.exists(wt_cfg_path):
                    wcfg = json.load(open(wt_cfg_path, encoding="utf-8"))
                    for k, v in OVERRIDES.get(part, {}).items():
                        wcfg[k] = v
                    json.dump(wcfg, open(wt_cfg_path, "w", encoding="utf-8"), indent=2)
            zout.writestr(item, data)

    cmd = [
        "xvfb-run", "-a", BAMBU_BIN,
        "--slice", "0",
        "--export-3mf", out_3mf,
        in_3mf,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    ok = os.path.exists(out_3mf) and proc.returncode == 0
    warns = [ln for ln in (proc.stdout + "\n" + proc.stderr).splitlines() if "warning" in ln.lower() and "gtk" not in ln.lower() and "wx" not in ln.lower() and "lib" not in ln.lower() and "mesa" not in ln.lower()]
    # Extract print time and filament grams from plate_1.gcode
    t_str = ""; g_val = 0.0; sec_val = 0
    if ok:
        with zipfile.ZipFile(out_3mf) as zf:
            gc = zf.read("Metadata/plate_1.gcode").decode("utf-8", "ignore")
        m_t = re.search(r";s*total estimated time:s*(.+)", gc)
        m_g = re.search(r";s*total filament weight [g]s*:s*([0-9.]+)", gc)
        if m_t:
            t_str = m_t.group(1).strip()
            mh = re.search(r"(\d+)h", t_str); mm = re.search(r"(\d+)m", t_str); ms = re.search(r"(\d+)s", t_str)
            sec_val = (int(mh.group(1))*3600 if mh else 0) + (int(mm.group(1))*60 if mm else 0) + (int(ms.group(1)) if ms else 0)
        if m_g:
            g_val = float(m_g.group(1))
        # Copy updated 3MF into /workspace/aida-print-3mf/sliced_v3_20261229/
        shutil.copy2(out_3mf, src_3mf)
    total_sec += sec_val
    total_g += g_val
    summary[part] = {"ok": ok, "rc": proc.returncode, "time": t_str, "sec": sec_val, "grams": round(g_val, 2), "overrides": OVERRIDES.get(part, {}), "slicer_warnings": len(warns)}
    print(f"  {part}: ok={ok}, time={t_str}, g={g_val:.2f}, warns={len(warns)}", flush=True)

hh = total_sec // 3600; mm = (total_sec % 3600) // 60; ss = total_sec % 60
summary["_total"] = {"time": f"{hh}h {mm}m {ss}s", "sec": total_sec, "grams": round(total_g, 2)}
print(f"TOTAL: {hh}h {mm}m {ss}s, {total_g:.2f} g")
json.dump(summary, open(f"{BASE}/hp_val/reslice_v3_1_summary.json", "w"), indent=2)
# Also update worktree time_grams.json
tg = {p: {"time": summary[p]["time"], "grams": summary[p]["grams"]} for p in PARTS}
tg["_total"] = summary["_total"]
json.dump(tg, open(os.path.join(WT_CFG_DIR, "time_grams.json"), "w"), indent=2)

# Verify new upper_frame 6800ZZ bore effective diameter in G-code!
sys.path.insert(0, f"{BASE}/hp_val")
from gcode_deviation import parse_gcode_layers, get_3mf_rotation, align_gcode_to_stl, stl_section_poly, deposited_solid_poly, fit_circle_effective_diam
uf_mesh = trimesh.load(f"{BASE}/oriented/aida_diff_upper_frame.stl")
R = get_3mf_rotation("aida_diff_upper_frame")
layers, lz, pl = parse_gcode_layers("aida_diff_upper_frame")
Rinv, txy, zoff = align_gcode_to_stl(layers, lz, pl, R, uf_mesh)
ds = []
for l_idx in pl:
    z_stl = lz[l_idx] - zoff - 0.10
    if 46.0 <= z_stl <= 61.5:  # exclude top chamfer
        stl_p = stl_section_poly(uf_mesh, z_stl)
        dep_p = deposited_solid_poly(layers[l_idx], Rinv, txy, stl_p)
        m = fit_circle_effective_diam(dep_p, 0.0, 0.0, 9.50, r_search=0.9, is_inner_hole=True)
        if m:
            ds.append(m["d_mean"])
print(f"VERIFIED NEW upper_frame 6800ZZ bore (z=46..61.5mm): mean={np.mean(ds):.3f} mm, min={np.min(ds):.3f} mm, max={np.max(ds):.3f} mm (after 0.4% shrink: {np.mean(ds)*0.996:.3f} mm)")
