import os, json, zipfile, glob

BBL_DIR = "/workspace/aida-slicer-verify/bambu/squashfs-root/resources/profiles/BBL"
SLICED_DIR = "/workspace/aida-print-3mf/sliced_v3_20261229"
OUT_JSON = "/workspace/aida-slicer-verify/hp_val/profile_diff.json"

def build_index(subdir):
    idx = {}
    for p in glob.glob(os.path.join(BBL_DIR, subdir, "*.json")):
        try:
            d = json.load(open(p, encoding="utf-8"))
            name = d.get("name")
            if name:
                idx[name] = d
            idx[os.path.splitext(os.path.basename(p))[0]] = d
        except Exception:
            pass
    return idx

def resolve_profile(idx, name, seen=None):
    if seen is None:
        seen = set()
    if name in seen or name not in idx:
        return {}
    seen.add(name)
    d = idx[name]
    base = {}
    parent = d.get("inherits")
    if parent:
        base = resolve_profile(idx, parent, seen)
    merged = dict(base)
    for k, v in d.items():
        if k not in ("inherits", "type", "instantiation", "from", "setting_id", "compatible_printers", "compatible_printers_condition"):
            merged[k] = v
    return merged

mach_idx = build_index("machine")
fil_idx = build_index("filament")
proc_idx = build_index("process")

p1s_mach = resolve_profile(mach_idx, "Bambu Lab P1S 0.4 nozzle")
gen_pla = resolve_profile(fil_idx, "Generic PLA")
bbl_pla = resolve_profile(fil_idx, "Bambu PLA Basic @BBL P1S 0.4 nozzle")
if not bbl_pla:
    bbl_pla = resolve_profile(fil_idx, "Bambu PLA Basic @BBL X1C")

proc_map = {
    "0.12": resolve_profile(proc_idx, "0.12mm Fine @BBL P1P") or resolve_profile(proc_idx, "0.12mm High Quality @BBL P1P"),
    "0.16": resolve_profile(proc_idx, "0.16mm Optimal @BBL P1P") or resolve_profile(proc_idx, "0.16mm High Quality @BBL P1P"),
    "0.20": resolve_profile(proc_idx, "0.20mm Standard @BBL P1P") or resolve_profile(proc_idx, "0.20mm Standard @BBL X1C"),
}

# Print available process names for verification
print("Resolved official baselines:")
print("  Machine:", p1s_mach.get("name"), "keys:", len(p1s_mach))
print("  Generic PLA:", gen_pla.get("name"), "keys:", len(gen_pla))
print("  Bambu PLA Basic:", bbl_pla.get("name"), "keys:", len(bbl_pla))
for lh, pr in proc_map.items():
    print(f"  Process {lh}:", pr.get("name"), "keys:", len(pr))

KEY_SETTINGS = [
    # Layer / Wall / Infill
    "layer_height", "initial_layer_print_height", "wall_loops", "wall_generator",
    "wall_sequence", "sparse_infill_density", "sparse_infill_pattern",
    "top_shell_layers", "bottom_shell_layers", "detect_thin_wall",
    "line_width", "outer_wall_line_width", "inner_wall_line_width", "initial_layer_line_width",
    # Compensation / Quality
    "elefant_foot_compensation", "xy_hole_compensation", "xy_contour_compensation",
    "seam_position", "precise_outer_wall", "enable_arc_fitting",
    # Support / Adhesion
    "enable_support", "support_type", "support_on_build_plate_only",
    "support_threshold_angle", "support_top_z_distance", "support_bottom_z_distance",
    "support_object_xy_distance", "support_interface_top_layers", "support_interface_spacing",
    "brim_type", "brim_width", "brim_object_gap", "raft_layers", "raft_contact_distance",
    # Speed / Accel
    "outer_wall_speed", "inner_wall_speed", "sparse_infill_speed", "initial_layer_speed",
    "default_acceleration", "outer_wall_acceleration", "bridge_speed",
    # Filament / Thermal / Cooling
    "nozzle_temperature", "nozzle_temperature_initial_layer",
    "textured_plate_temp", "textured_plate_temp_initial_layer",
    "filament_flow_ratio", "filament_max_volumetric_speed",
    "fan_min_speed", "fan_max_speed", "slow_down_layer_time", "slow_down_min_speed",
    "close_fan_the_first_x_layers", "overhang_fan_speed",
    # Retraction / Machine
    "retraction_length", "retraction_speed", "z_hop", "nozzle_diameter",
]

def norm(v):
    if isinstance(v, list) and len(v) == 1:
        return str(v[0])
    return str(v)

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

results = {"baselines": {}, "parts": {}}
for lh, pr in proc_map.items():
    results["baselines"][lh] = pr.get("name")

for part in PARTS:
    path = os.path.join(SLICED_DIR, f"{part}.3mf")
    with zipfile.ZipFile(path) as zf:
        cfg = json.loads(zf.read("Metadata/project_settings.config").decode("utf-8"))
    lh = str(cfg.get("layer_height", "0.20"))
    lh_key = "0.12" if lh.startswith("0.12") else ("0.16" if lh.startswith("0.16") else "0.20")
    official = {}
    official.update(p1s_mach)
    official.update(gen_pla)
    official.update(proc_map[lh_key])

    diffs = {}
    for k in KEY_SETTINGS:
        ours = cfg.get(k)
        off = official.get(k)
        if ours is None and off is None:
            continue
        if norm(ours) != norm(off):
            diffs[k] = {"ours": ours, "official_generic_pla": off, "official_bambu_pla": bbl_pla.get(k) if k in bbl_pla else None}
    results["parts"][part] = {
        "layer_height": lh,
        "baseline_process": proc_map[lh_key].get("name"),
        "printer_settings_id": cfg.get("printer_settings_id"),
        "filament_settings_id": cfg.get("filament_settings_id"),
        "diff_count": len(diffs),
        "diffs": diffs,
    }
    print(f"\n[{part}] (lh={lh}, base={proc_map[lh_key].get('name')}) -> {len(diffs)} diffs:")
    for k, dv in diffs.items():
        b_extra = f" (BambuPLA={dv['official_bambu_pla']})" if dv['official_bambu_pla'] is not None and norm(dv['official_bambu_pla']) != norm(dv['official_generic_pla']) else ""
        print(f"  {k}: ours={dv['ours']} vs official={dv['official_generic_pla']}{b_extra}")

json.dump(results, open(OUT_JSON, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
print("\nSaved:", OUT_JSON)
