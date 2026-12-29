import os, json, re, zipfile
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

SLICED_DIR = "/workspace/aida-print-3mf/sliced_v3_20261229"
WT_CFG_DIR = "/workspace/aida-slicer-verify-wt/cad/slicer_verification_v3/configs"
OUT_DIR = "/workspace/aida-slicer-verify/hp_val"
FIG_DIR = os.path.join(OUT_DIR, "figs")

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

tg = {}
tot_sec = 0; tot_g = 0.0
for p in PARTS:
    with zipfile.ZipFile(os.path.join(SLICED_DIR, f"{p}.3mf")) as zf:
        gc = zf.read("Metadata/plate_1.gcode").decode("utf-8", "ignore")
        cfg = json.loads(zf.read("Metadata/project_settings.config").decode("utf-8"))
    # Bambu Studio comment formats
    m_t = re.search(r";\s*(?:total estimated time|estimated printing time[^:]*):\s*([^\n]+)", gc)
    m_g = re.search(r";\s*total filament weight \[g\]\s*:\s*([0-9.]+)", gc)
    t_str = m_t.group(1).strip() if m_t else ""
    g_val = float(m_g.group(1)) if m_g else 0.0
    mh = re.search(r"(\d+)h", t_str); mm = re.search(r"(\d+)m", t_str); ms = re.search(r"(\d+)s", t_str)
    sec = (int(mh.group(1))*3600 if mh else 0) + (int(mm.group(1))*60 if mm else 0) + (int(ms.group(1)) if ms else 0)
    tot_sec += sec; tot_g += g_val
    tg[p] = {
        "time": t_str, "sec": sec, "grams": round(g_val, 2),
        "xy_hole_compensation": cfg.get("xy_hole_compensation"),
        "precise_outer_wall": cfg.get("precise_outer_wall"),
        "outer_wall_speed": cfg.get("outer_wall_speed"),
    }
    print(f"  {p:30s} | {t_str:12s} | {g_val:6.2f} g | hole_comp={cfg.get('xy_hole_compensation')} | precise_ow={cfg.get('precise_outer_wall')}")

hh = tot_sec // 3600; mm = (tot_sec % 3600) // 60; ss = tot_sec % 60
tg["_total"] = {"time": f"{hh}h {mm}m {ss}s", "sec": tot_sec, "grams": round(tot_g, 2)}
print(f"TOTAL: {hh}h {mm}m {ss}s | {tot_g:.2f} g")
json.dump(tg, open(os.path.join(OUT_DIR, "reslice_v3_1_verified.json"), "w"), indent=2)
json.dump(tg, open(os.path.join(WT_CFG_DIR, "time_grams.json"), "w"), indent=2)

# Update fig4 with exact governing LC5 (SF 1.59 -> 16.6)
fea = json.load(open(os.path.join(OUT_DIR, "fea_results.json")))
lc5e = fea["LC5_bearing_pressfit_upper_frame_exact"]
labels = [
    "LC1: Servo Stall (mast_servo_shaft)",
    "LC1: Servo Stall (mast_horn_coupler)",
    "LC1: Servo Stall (mast_cap)",
    "LC2: Motor 2x Shock (lower_chassis)",
    "LC3: 0.75m Drop Wood (cosmetic_front)",
    "LC3: 0.75m Drop Wood (head_core)",
    "LC3: 0.75m Drop Concrete (head_core)",
    "LC4: Magnet Preload (head_core op)",
    "LC5: 6800ZZ Press-Fit (OLD v3, comp=0)",
    "LC5: 6800ZZ Press-Fit (NEW v3.1, comp=+0.08)",
]
sfs = [
    fea["LC1_servo_aida_diff_mast_servo_shaft"]["SF_min"],
    fea["LC1_servo_aida_diff_mast_horn_coupler"]["SF_min"],
    fea["LC1_servo_aida_diff_mast_cap_m15x3"]["SF_min"],
    fea["LC2_motor_lower_chassis"]["SF_min"],
    fea["LC3_drop075m_aida_head_cosmetic_front"]["SF_wood_min"],
    fea["LC3_drop075m_aida_head_core_m15x3"]["SF_wood_min"],
    fea["LC3_drop075m_aida_head_core_m15x3"]["SF_concrete_min"],
    fea["LC4_magnet_head_core"]["SF_operating"],
    lc5e["as_sliced_0p4pct_shrink_18p822"]["SF"],
    lc5e["holecomp_0p08_0p4pct_18p982"]["SF"],
]
sfs_plot = [min(v, 25.0) for v in sfs]
colors = ["#d32f2f" if v < 2.0 else ("#f57c00" if v < 3.0 else "#2e7d32") for v in sfs]

fig, ax = plt.subplots(figsize=(10.5, 5.4), dpi=130)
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
ax.set_title("AIDA v3 — 3D Hex FEA & Lamé Safety Factors (PLA E=3.5 GPa, Z-knockdown=0.5x)")
ax.legend(loc="lower right", fontsize=8)
ax.grid(axis="x", alpha=0.3)
plt.tight_layout()
fig.savefig(os.path.join(FIG_DIR, "fig4_fea_safety_factors.png"), dpi=130)
plt.close(fig)
print("fig4 regenerated.")
