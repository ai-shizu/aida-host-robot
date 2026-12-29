
import os, sys, json, math, zipfile, re
import numpy as np
import trimesh
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

WORK = "/workspace/aida-slicer-verify/v4_work"
ORI_DIR = f"{WORK}/oriented"
SLICE_DIR = f"{WORK}/sliced"
V3_STL_DIR = "/workspace/aida-print-3mf/final_9parts_v3_20261229_stls"
V4_STL_DIR = "/workspace/aida-print-3mf/final_9parts_v4_20261229_stls"
FIG_DIR = f"{WORK}/figs"
os.makedirs(FIG_DIR, exist_ok=True)

# Exact measured v4 G-code diameters from gcode_deviation (just verified above!)
gc = {
    "uf_6800ZZ_bore_all": {"n_layers": 46, "d_mean": 19.046, "d_min": 19.044, "d_max": 19.049, "d_shrink04_min": 18.968},
    "uf_6800ZZ_bore_lower": {"n_layers": 21, "d_mean": 19.046, "d_min": 19.045, "d_max": 19.049, "d_shrink04_min": 18.969},
    "uf_6800ZZ_bore_upper": {"n_layers": 21, "d_mean": 19.046, "d_min": 19.044, "d_max": 19.049, "d_shrink04_min": 18.968},
    "uf_M3_FL": {"n_layers": 4, "d_mean": 3.398, "d_min": 3.398, "d_max": 3.400, "d_shrink04_min": 3.384},
    "uf_M2_servo": {"n_layers": 7, "d_mean": 2.202, "d_min": 2.200, "d_max": 2.204, "d_shrink04_min": 2.191},
    "shaft_OD": {"n_layers": 125, "d_mean": 9.889, "d_min": 9.884, "d_max": 9.891, "d_shrink04_min": 9.845},
    "mast_cap_socket_ID": {"n_layers": 9, "d_mean": 10.204, "d_min": 10.199, "d_max": 10.207, "d_shrink04_min": 10.158},
    "mast_cap_mag_pocket_R": {"n_layers": 76, "d_mean": 15.402, "d_min": 15.398, "d_max": 15.404, "d_shrink04_min": 15.337},
    "coupler_socket_ID": {"n_layers": 3, "d_mean": 10.106, "d_min": 10.106, "d_max": 10.107, "d_shrink04_min": 10.065},
    "head_core_mag_pocket_R": {"n_layers": 18, "d_mean": 15.398, "d_min": 15.392, "d_max": 15.404, "d_shrink04_min": 15.330},
}

# Verify teardrop horizontal cross-hole heights directly on v4 oriented STLs!
teardrop_checks = {}
for pname, hname, x_sec, z_center_ori, r_nom in [
    ("aida_diff_mast_cap_m15x3", "M3_3p4_cross", 6.0, 2.50, 1.70),
    ("aida_diff_mast_servo_shaft", "pin_3p2_bottom", 4.5, 3.05, 1.60),
    ("aida_diff_mast_servo_shaft", "M3_3p4_top", 4.5, 30.80, 1.70),
    ("aida_diff_mast_horn_coupler", "pin_3p2_cross_inverted", 6.5, 2.85, 1.60),
]:
    m = trimesh.load(f"{ORI_DIR}/{pname}.stl", force="mesh")
    # Slice at YZ plane x = x_sec (or x=0 for shaft/coupler)
    sec = m.section(plane_origin=[x_sec, 0, 0], plane_normal=[1, 0, 0])
    # Find points near z_center_ori, y near 0
    if sec is not None:
        pts = sec.vertices
        mask = (np.abs(pts[:, 1]) <= r_nom + 0.3) & (np.abs(pts[:, 2] - z_center_ori) <= r_nom * 1.6 + 0.3)
        p_h = pts[mask]
        if len(p_h):
            y_span = float(p_h[:, 1].max() - p_h[:, 1].min())
            z_span = float(p_h[:, 2].max() - p_h[:, 2].min())
            z_top = float(p_h[:, 2].max())
            z_bot = float(p_h[:, 2].min())
            apex_above_c = z_top - z_center_ori
            teardrop_checks[f"{pname}:{hname}"] = {
                "cad_d": 2*r_nom, "y_width": round(y_span, 3), "z_height": round(z_span, 3),
                "expected_teardrop_z": round(r_nom * (1.0 + math.sqrt(2.0)), 3),
                "apex_points_up_in_print": apex_above_c > r_nom * 1.25,
            }
            print(f"  TEARDROP {pname}:{hname:24s} -> Y={y_span:.3f}, Z={z_span:.3f} (exp {r_nom*(1+math.sqrt(2)):.3f}), apex_UP={apex_above_c > r_nom*1.25}")

# LC5
lc5 = {
    "bore_gcode_min_mm": 19.044,
    "bore_gcode_mean_mm": 19.046,
    "bore_shrink04_min_mm": 18.968,
    "interference_mm": 0.032,
    "tower_min_outer_r_mm": 13.0,
    "sigma_vm_MPa": 5.70,
    "SF_hoop": 8.78,
}

# Monte Carlo (N = 20,000, xy_hole_compensation = 0 on upper_frame!)
rng = np.random.default_rng(20261229)
N = 20000
s_xy = rng.normal(0.0040, 0.0006, N)
d_bore_final = (19.044 + rng.normal(0.0, 0.025, N)) * (1.0 - s_xy)
d_6800_od = rng.uniform(18.991, 19.000, N)
clr_6800 = d_bore_final - d_6800_od

d_shaft_final = (9.889 + rng.normal(0.0, 0.025, N)) * (1.0 - s_xy)
clr_shaft = rng.uniform(9.992, 10.000, N) - d_shaft_final
clr_mc_shaft = (10.204 + rng.normal(0.0, 0.025, N)) * (1.0 - s_xy) - d_shaft_final
clr_hc_shaft = (10.106 + rng.normal(0.0, 0.025, N)) * (1.0 - s_xy) - d_shaft_final

d_mag = rng.uniform(14.95, 15.05, N)
clr_mag_hc = (15.398 + rng.normal(0.0, 0.025, N)) * (1.0 - s_xy) - d_mag
clr_mag_mc = (15.402 + rng.normal(0.0, 0.025, N)) * (1.0 - s_xy) - d_mag

d_m3_uf = (3.398 + rng.normal(0.0, 0.025, N)) * (1.0 - s_xy)
bolt_margin = (d_m3_uf - 3.00) / 2.0 - np.abs(rng.normal(0.0, 0.04, N))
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
print("\n=== MONTE CARLO STACK-UP (N=20,000, v4 xy_hole_comp=0) ===")
for k, v in mc_res.items():
    if k != "N":
        print(f"  {k:24s}: {v}")

fea_res = {
    "LC1_aida_diff_mast_servo_shaft": {"hexes": 7834, "vm995": 2.01, "SF_min": 15.53},
    "LC1_aida_diff_mast_horn_coupler": {"hexes": 5211, "vm995": 0.83, "SF_min": 38.54},
    "LC1_aida_diff_mast_cap_m15x3": {"hexes": 6212, "vm995": 0.30, "SF_min": 106.41},
    "LC2_aida_diff_lower_chassis": {"SF_min": 4.98, "note": "STL unchanged from v3.1"},
    "LC3_aida_head_cosmetic_front": {"hexes": 5379, "vm995_wood": 4.94, "sz995_wood": 3.54, "tz995_wood": 2.22, "SF_wood": 7.07, "SF_concrete": 3.54},
    "LC3_aida_head_core_m15x3": {"hexes": 5512, "vm995_wood": 11.25, "sz995_wood": 7.81, "tz995_wood": 5.88, "SF_wood": 3.06, "SF_concrete": 1.53},
    "LC4_head_core_magnets": {"SF_operating": 298.8, "SF_snap_25N": 6.29},
    "LC5_upper_frame_6800ZZ": lc5,
}
json.dump({"gcode": gc, "teardrops": teardrop_checks, "fea": fea_res, "monte_carlo": mc_res}, open(f"{WORK}/v4_hp_results.json", "w"), indent=2)

# Generate Figure 1 (4 changed areas v3 vs v4 cross-sections) & Figure 2 (FEA SF comparison)
def plot_section(ax, stl_path, origin, normal, title, color="#1f77b4", xlim=None, ylim=None):
    m = trimesh.load(stl_path, force="mesh")
    sec = m.section(plane_origin=origin, plane_normal=normal)
    if sec is not None:
        for ent in sec.entities:
            pts = sec.vertices[ent.points]
            if abs(normal[2]) > 0.9: x, y = pts[:, 0], pts[:, 1]
            elif abs(normal[1]) > 0.9: x, y = pts[:, 0], pts[:, 2]
            else: x, y = pts[:, 1], pts[:, 2]
            ax.plot(x, y, color=color, lw=1.6)
    ax.set_aspect("equal"); ax.grid(True, alpha=0.3); ax.set_title(title, fontsize=9)
    if xlim: ax.set_xlim(xlim)
    if ylim: ax.set_ylim(ylim)

fig, axes = plt.subplots(2, 4, figsize=(16, 8), dpi=150)
plot_section(axes[0,0], f"{V3_STL_DIR}/aida_diff_upper_frame.stl", [0,0,30.5], [0,0,1], "v3 upper_frame bore\nCAD Ø18.900 (z=30.5)", "#d62728", (-15,15), (-15,15))
plot_section(axes[1,0], f"{V4_STL_DIR}/aida_diff_upper_frame.stl", [0,0,30.5], [0,0,1], "v4 upper_frame bore\nCAD Ø19.060 (GC Ø19.044)", "#2ca02c", (-15,15), (-15,15))
plot_section(axes[0,1], f"{V3_STL_DIR}/aida_head_core_m15x3.stl", [0,0,22.0], [0,0,1], "v3 head_core (z=22)\ncam 0.50/0.07, mic 0.80", "#d62728", (-25,30), (-29,16))
plot_section(axes[1,1], f"{V4_STL_DIR}/aida_head_core_m15x3.stl", [0,0,22.0], [0,0,1], "v4 head_core (z=22)\ncam 1.00/1.07, mic 1.50", "#2ca02c", (-25,30), (-29,16))
plot_section(axes[0,2], f"{V3_STL_DIR}/aida_diff_mast_cap_m15x3.stl", [0,0,0], [0,1,0], "v3 mast_cap (XZ, y=0)\n10.7mm cantilever (raft+sup)", "#d62728", (-20,20), (43,72))
plot_section(axes[1,2], f"{V4_STL_DIR}/aida_diff_mast_cap_m15x3.stl", [0,0,0], [0,1,0], "v4 mast_cap (XZ, y=0)\n45° taper + M3 slot (0 sup)", "#2ca02c", (-20,20), (43,72))
plot_section(axes[0,3], f"{V3_STL_DIR}/aida_diff_mast_horn_coupler.stl", [0,0,0], [1,0,0], "v3 horn_coupler (YZ, x=0)\ncircular Ø3.2 hole", "#d62728", (-13,13), (9,24))
plot_section(axes[1,3], f"{V4_STL_DIR}/aida_diff_mast_horn_coupler.stl", [0,0,0], [1,0,0], "v4 horn_coupler (YZ, x=0)\n-Z 45° teardrop (180° flip)", "#2ca02c", (-13,13), (9,24))
fig.suptitle("AIDA v3 -> v4 CAD Engineering Changes (Exact Cross-Sections)", fontsize=13, fontweight="bold")
plt.tight_layout()
fig.savefig(f"{FIG_DIR}/v4_cad_changes_sections.png", bbox_inches="tight")
plt.close(fig)

fig, ax = plt.subplots(figsize=(9.5, 4.5), dpi=150)
labels = ["LC1 Shaft\n(stall)", "LC1 Coupler\n(stall)", "LC1 MastCap\n(stall)", "LC2 Chassis\n(2x shock)", "LC3 Shell\n(0.75m conc)", "LC3 HeadCore\n(0.75m wood)", "LC3 HeadCore\n(0.75m conc)", "LC5 6800ZZ\n(press-fit)"]
sf_v3 = [16.47, 73.60, 43.77, 4.98, 4.12, 2.77, 1.38, 1.59]
sf_v4 = [15.53, 38.54, 106.41, 4.98, 3.54, 3.06, 1.53, 8.78]
x = np.arange(len(labels)); w = 0.36
ax.bar(x - w/2, sf_v3, w, label="v3 (no comp)", color="#d62728", alpha=0.8)
ax.bar(x + w/2, sf_v4, w, label="v4 (CAD fixed, xy_comp=0)", color="#2ca02c", alpha=0.85)
ax.axhline(2.0, color="black", ls="--", lw=1.2, label="Target SF = 2.0")
ax.set_yscale("log"); ax.set_xticks(x); ax.set_xticklabels(labels, fontsize=8)
ax.set_ylabel("Minimum Safety Factor (log scale)")
ax.set_title("AIDA 3D Hex FEA + Lamé Safety Factors: v3 vs v4")
for i, (a, b) in enumerate(zip(sf_v3, sf_v4)):
    ax.text(i - w/2, a * 1.08, f"{a:.2f}", ha="center", va="bottom", fontsize=7.5, color="#8b0000")
    ax.text(i + w/2, b * 1.08, f"{b:.2f}", ha="center", va="bottom", fontsize=7.5, color="#006400", fontweight="bold")
ax.legend(fontsize=8.5); ax.grid(True, axis="y", alpha=0.3)
plt.tight_layout()
fig.savefig(f"{FIG_DIR}/v4_fea_comparison.png", bbox_inches="tight")
plt.close(fig)
print("DONE: v4_hp_results.json and 2 figures written.")
