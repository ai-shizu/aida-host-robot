import os, json, math, zipfile, re
import numpy as np
import trimesh
from shapely.geometry import Point, Polygon, MultiPolygon
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ORI_DIR = "/workspace/aida-slicer-verify/oriented"
SLICED_DIR = "/workspace/aida-print-3mf/sliced_v3_20261229"
OUT_DIR = "/workspace/aida-slicer-verify/hp_val"
FIG_DIR = os.path.join(OUT_DIR, "figs")

# ------------------------------------------------------------------------------
# 1. Exact check of upper_frame tower minimum radial wall at z=48..62 mm & head_core magnet pockets
# ------------------------------------------------------------------------------
uf = trimesh.load(os.path.join(ORI_DIR, "aida_diff_upper_frame.stl"))
sec = uf.section(plane_origin=[0, 0, 54.0], plane_normal=[0, 0, 1])
v2 = sec.vertices[:, :2]
rs = np.hypot(v2[:, 0], v2[:, 1])
outer_rs = rs[rs > 10.5]
r_min_out = float(np.percentile(outer_rs, 5))
r_med_out = float(np.median(outer_rs))
r_max_out = float(np.percentile(outer_rs, 95))
print(f"Upper frame tower outer radius at z=54mm: p05={r_min_out:.2f} (D={2*r_min_out:.2f}), med={r_med_out:.2f} (D={2*r_med_out:.2f}), p95={r_max_out:.2f} (D={2*r_max_out:.2f})")
# Recompute LC5 with true governing minimum cylindrical tower OD = 2*r_min_out (solid 4-wall E=3150 MPa if wall<=3.5mm)
a_r = 9.500
b_r = r_min_out
t_min = b_r - a_r
k_lame = (b_r**2 + a_r**2) / (b_r**2 - a_r**2)
E_tower = 3500.0 * (0.90 if t_min <= 3.5 else 0.65)
NU = 0.35
SIGMA_Y_XY = 50.0

def lame_pf(delta_d):
    if delta_d <= 0:
        return {"delta_d_mm": round(delta_d, 3), "p_MPa": 0.0, "hoop_MPa": 0.0, "vm_MPa": 0.0, "SF": 999.0, "flag": False}
    p = (delta_d / 2.0) * E_tower / (a_r * (k_lame + NU))
    hoop = p * k_lame
    vm = math.sqrt(hoop**2 + p**2 + hoop * p)
    sf = SIGMA_Y_XY / vm
    return {"delta_d_mm": round(delta_d, 3), "p_MPa": round(p, 2), "hoop_MPa": round(hoop, 2), "vm_MPa": round(vm, 2), "SF": round(sf, 2), "flag": sf < 2.0}

lc5_exact = {
    "governing_tower_OD_mm": round(2 * b_r, 2),
    "governing_wall_mm": round(t_min, 2),
    "E_tower_MPa": round(E_tower, 1),
    "k_lame": round(k_lame, 3),
    "as_sliced_no_shrink_18p898": lame_pf(19.000 - 18.898),
    "as_sliced_0p4pct_shrink_18p822": lame_pf(19.000 - 18.822),
    "as_sliced_0p5pct_shrink_18p803": lame_pf(19.000 - 18.803),
    "holecomp_0p08_0p4pct_18p982": lame_pf(19.000 - 18.982),
    "holecomp_0p10_0p4pct_19p022": lame_pf(19.000 - 19.022),
}
print("LC5 exact governing wall:", json.dumps(lc5_exact, indent=2))
# Update fea_results.json with exact governing LC5
fea = json.load(open(os.path.join(OUT_DIR, "fea_results.json")))
fea["LC5_bearing_pressfit_upper_frame_exact"] = lc5_exact
json.dump(fea, open(os.path.join(OUT_DIR, "fea_results.json"), "w"), indent=2, ensure_ascii=False)

# Also measure head_core magnet pockets from G-code Outer wall segments directly around (-8.25,0) and (+8.25,0) at z=5.5..8.0
from gcode_deviation import parse_gcode_layers, get_3mf_rotation, align_gcode_to_stl
hc_mesh = trimesh.load(os.path.join(ORI_DIR, "aida_head_core_m15x3.stl"))
R_hc = get_3mf_rotation("aida_head_core_m15x3")
layers_hc, lz_hc, pl_hc = parse_gcode_layers("aida_head_core_m15x3")
Rinv_hc, txy_hc, zoff_hc = align_gcode_to_stl(layers_hc, lz_hc, pl_hc, R_hc, hc_mesh)

hc_pockets = {}
for pname, cx, cy in [("mag_pocket_L", -8.25, 0.0), ("mag_pocket_R", 8.25, 0.0)]:
    ds = []
    for l_idx in pl_hc:
        z_stl = lz_hc[l_idx] - zoff_hc - 0.08
        if 5.2 <= z_stl <= 8.1:
            rs_l = []
            for x0, y0, x1, y1, w, feat in layers_hc[l_idx]:
                if feat != "Outer wall": continue
                p = Rinv_hc @ np.array([0.5*(x0+x1), 0.5*(y0+y1)]) + txy_hc
                rr = math.hypot(p[0] - cx, p[1] - cy)
                if 7.2 <= rr <= 8.4:
                    rs_l.append(rr - w * 0.5)
            if len(rs_l) >= 12:
                ds.append(2.0 * float(np.median(rs_l)))
    if ds:
        hc_pockets[pname] = {
            "cad_d": 15.40, "mate_d": 15.00, "n_layers": len(ds),
            "eff_d_mean": round(float(np.mean(ds)), 3),
            "eff_d_min": round(float(np.min(ds)), 3),
            "eff_d_max": round(float(np.max(ds)), 3),
            "dev_vs_cad": round(float(np.mean(ds) - 15.40), 3),
            "clearance_vs_mate": round(float(np.mean(ds) - 15.00), 3),
        }
print("Head core magnet pockets (exact):", json.dumps(hc_pockets))

# Update gcode_deviation.json with head_core magnet pockets
gdev = json.load(open(os.path.join(OUT_DIR, "gcode_deviation.json")))
gdev["aida_head_core_m15x3"]["features"].update(hc_pockets)
json.dump(gdev, open(os.path.join(OUT_DIR, "gcode_deviation.json"), "w"), indent=2, ensure_ascii=False)

# ------------------------------------------------------------------------------
# 2. PLA Shrinkage, Warp & 20,000-Sample Monte Carlo Tolerance Stack-up
# ------------------------------------------------------------------------------
rng = np.random.default_rng(20261229)
N = 20000

# PLA thermal shrinkage model (XY: mean 0.40%, std 0.06%, clipped [0.25%, 0.55%]; Z: mean 0.20%, std 0.05%)
shrink_xy = np.clip(rng.normal(0.0040, 0.0006, N), 0.0025, 0.0055)
shrink_z  = np.clip(rng.normal(0.0020, 0.0005, N), 0.0010, 0.0035)
# Bambu P1S XY repeatability / extrusion width variation (1-sigma = 0.025 mm on diameter -> 0.0125 mm/wall)
p1s_dia_err = lambda scale=0.025: rng.normal(0.0, scale, N)
p1s_z_err   = lambda scale=0.030: rng.normal(0.0, scale, N)

def eval_stackup(hole_comp_uf=0.0, hole_comp_gen=0.0, contour_comp=0.0):
    """Run N=20,000 Monte Carlo across all 4 assembly chains for given compensation values (mm, radial)."""
    out = {}

    # CHAIN 1: Bearing - Tower - Mast
    # 1a. 6800ZZ bearing OD (19.000 +0/-0.009 mm, ISO P0) vs upper_frame bore (as-sliced 18.898 mm)
    d_6800_od = rng.uniform(18.991, 19.000, N)
    d_uf_bore = (18.898 + 2.0 * hole_comp_uf) * (1.0 - shrink_xy) + p1s_dia_err(0.025)
    c_bearing_bore = d_uf_bore - d_6800_od  # < 0 = interference, > 0 = clearance
    # Target for PLA bearing press/transition fit: -0.04 <= c <= +0.04 mm (ideal); hard crack risk c < -0.10 mm; loose c > +0.08 mm
    # 1b. 6800ZZ ID (10.000 +0/-0.008 mm) vs mast_servo_shaft OD (as-sliced 9.886 mm)
    d_6800_id = rng.uniform(9.992, 10.000, N)
    d_shaft_od = (9.886 + 2.0 * contour_comp) * (1.0 - shrink_xy) + p1s_dia_err(0.025)
    c_shaft_bearing = d_6800_id - d_shaft_od  # > 0 = slip fit (desired: 0.05..0.25 mm)
    # 1c. mast_cap shaft bore (as-sliced 10.203 mm) vs mast_servo_shaft OD (9.886 mm)
    d_cap_bore = (10.203 + 2.0 * hole_comp_gen) * (1.0 - shrink_xy) + p1s_dia_err(0.025)
    c_cap_shaft = d_cap_bore - d_shaft_od
    # 1d. horn_coupler shaft bore (as-sliced 10.106 mm) vs mast_servo_shaft OD (9.886 mm)
    d_hc_bore = (10.106 + 2.0 * hole_comp_gen) * (1.0 - shrink_xy) + p1s_dia_err(0.025)
    c_hc_shaft = d_hc_bore - d_shaft_od

    out["chain1_bearing_tower_mast"] = {
        "6800ZZ_bore_clearance": {
            "mean_mm": round(float(np.mean(c_bearing_bore)), 4),
            "p05_mm": round(float(np.percentile(c_bearing_bore, 5)), 4),
            "p95_mm": round(float(np.percentile(c_bearing_bore, 95)), 4),
            "P_interference_lt_0": round(float(np.mean(c_bearing_bore < 0.0)), 4),
            "P_heavy_interference_lt_m0p10": round(float(np.mean(c_bearing_bore < -0.10)), 4),
            "P_loose_gt_0p08": round(float(np.mean(c_bearing_bore > 0.08)), 4),
        },
        "shaft_in_6800ZZ_ID": {
            "mean_mm": round(float(np.mean(c_shaft_bearing)), 4),
            "p05_mm": round(float(np.percentile(c_shaft_bearing, 5)), 4),
            "p95_mm": round(float(np.percentile(c_shaft_bearing, 95)), 4),
            "P_interference_lt_0": round(float(np.mean(c_shaft_bearing < 0.0)), 4),
            "P_loose_gt_0p25": round(float(np.mean(c_shaft_bearing > 0.25)), 4),
        },
        "mast_cap_on_shaft": {
            "mean_mm": round(float(np.mean(c_cap_shaft)), 4),
            "P_interference_lt_0": round(float(np.mean(c_cap_shaft < 0.0)), 4),
            "P_loose_gt_0p40": round(float(np.mean(c_cap_shaft > 0.40)), 4),
        },
        "horn_coupler_on_shaft": {
            "mean_mm": round(float(np.mean(c_hc_shaft)), 4),
            "P_interference_lt_0": round(float(np.mean(c_hc_shaft < 0.0)), 4),
            "P_loose_gt_0p35": round(float(np.mean(c_hc_shaft > 0.35)), 4),
        },
    }

    # CHAIN 2: Head Core - Cosmetic Shell - Rear Cover
    # 2a. Rear cover M2 holes (eff 2.203 mm) vs M2 screw (OD 1.96..2.00 mm)
    d_m2 = rng.uniform(1.96, 2.00, N)
    d_rc_m2 = (2.203 + 2.0 * hole_comp_gen) * (1.0 - shrink_xy) + p1s_dia_err(0.025)
    c_rc_m2 = d_rc_m2 - d_m2
    # 2b. Head core magnet pocket (eff ~15.40 mm) vs Ø15x3 magnet (15.00 ± 0.05 mm)
    d_mag = rng.normal(15.00, 0.025, N)
    d_hc_mag = (hc_pockets.get("mag_pocket_L", {}).get("eff_d_mean", 15.38) + 2.0 * hole_comp_gen) * (1.0 - shrink_xy) + p1s_dia_err(0.025)
    c_hc_mag = d_hc_mag - d_mag
    # 2c. Mast cap magnet pocket (eff 15.402 mm) vs Ø15x3 magnet
    d_mc_mag = (15.402 + 2.0 * hole_comp_gen) * (1.0 - shrink_xy) + p1s_dia_err(0.025)
    c_mc_mag = d_mc_mag - d_mag
    # 2d. Cosmetic front/rear shell mating seam radial alignment (nominal 0.20 mm clearance to head_core, diameter ~78 mm)
    # Differential shrinkage between 2-wall shell and 3-wall head_core (~0.10% diff on 78 mm = 0.078 mm) + seam lip dev (-0.030 mm)
    c_shell_core = 0.20 + rng.normal(0.0, 0.045, N) - 78.0 * rng.normal(0.0005, 0.0004, N)
    # 2e. Rear cover outer contour fit to head_core rear opening (0.20 mm nominal clearance per side, ~38 mm span)
    c_rc_fit = 0.20 + 0.020 - 38.0 * rng.normal(0.0, 0.0004, N) + p1s_dia_err(0.030)

    out["chain2_head_core_shell_rear_cover"] = {
        "rear_cover_M2_clearance": {
            "mean_mm": round(float(np.mean(c_rc_m2)), 4),
            "P_interference_lt_0": round(float(np.mean(c_rc_m2 < 0.0)), 4),
        },
        "head_core_magnet_pocket": {
            "mean_mm": round(float(np.mean(c_hc_mag)), 4),
            "p05_mm": round(float(np.percentile(c_hc_mag, 5)), 4),
            "P_interference_lt_0": round(float(np.mean(c_hc_mag < 0.0)), 4),
            "P_loose_gt_0p50": round(float(np.mean(c_hc_mag > 0.50)), 4),
        },
        "mast_cap_magnet_pocket": {
            "mean_mm": round(float(np.mean(c_mc_mag)), 4),
            "p05_mm": round(float(np.percentile(c_mc_mag, 5)), 4),
            "P_interference_lt_0": round(float(np.mean(c_mc_mag < 0.0)), 4),
        },
        "shell_to_head_core_radial_gap": {
            "mean_mm": round(float(np.mean(c_shell_core)), 4),
            "p05_mm": round(float(np.percentile(c_shell_core, 5)), 4),
            "P_interference_lt_0": round(float(np.mean(c_shell_core < 0.0)), 4),
        },
        "rear_cover_contour_clearance": {
            "mean_mm": round(float(np.mean(c_rc_fit)), 4),
            "P_interference_lt_0": round(float(np.mean(c_rc_fit < 0.0)), 4),
        },
    }

    # CHAIN 3: Lower Chassis - Upper Frame M3 Bolt Pattern (±13, ±12 -> 35.38 mm diagonal)
    # Two separate prints -> independent shrinkage s1, s2!
    s_lc = np.clip(rng.normal(0.0040, 0.0006, N), 0.0025, 0.0055)
    s_uf = np.clip(rng.normal(0.0040, 0.0006, N), 0.0025, 0.0055)
    diag_nom = math.hypot(26.0, 24.0)  # 35.384 mm
    pos_err = np.abs(diag_nom * (s_lc - s_uf)) + np.abs(rng.normal(0.0, 0.030, N))
    d_m3 = rng.uniform(2.94, 3.00, N)
    d_hole_uf = (3.398 + 2.0 * hole_comp_uf) * (1.0 - s_uf) + p1s_dia_err(0.025)
    d_hole_lc = (3.399 + 2.0 * hole_comp_gen) * (1.0 - s_lc) + p1s_dia_err(0.025)
    # Available positional allowance (floating fastener formula: min_clear_uf + min_clear_lc)/2
    bolt_margin = 0.5 * ((d_hole_uf - d_m3) + (d_hole_lc - d_m3)) - pos_err
    out["chain3_chassis_frame_bolt_pattern"] = {
        "bolt_pattern_margin": {
            "mean_mm": round(float(np.mean(bolt_margin)), 4),
            "p05_mm": round(float(np.percentile(bolt_margin, 5)), 4),
            "P_interference_lt_0": round(float(np.mean(bolt_margin < 0.0)), 4),
        }
    }

    # CHAIN 4: Magnet Face-to-Face Gap to Acrylic Sphere (Nominal = 18.014 mm)
    # Stack: sphere outer R (75.0 ± 0.3 mm) + PTFE pad thickness (0.80 ± 0.05 mm) + head_core bottom Z-shrink/raft (0.348 ± 0.08 mm)
    #        - [mast_cap magnet face height 57.32 mm * (1 - shrink_z) + bearing Z play (±0.08) + epoxy bondline (0.15 ± 0.05 × 2)]
    sphere_wall_err = rng.normal(0.0, 0.18, N)          # acrylic blow-molded sphere radius tolerance
    ptfe_err = rng.normal(0.0, 0.04, N)                 # PTFE dot thickness variation
    mast_z_shrink = -57.32 * shrink_z + p1s_z_err(0.05) # mast shrinks down -> gap INCREASES by +0.115 mm!
    hc_z_err = p1s_z_err(0.06)                          # head_core raft contact Z error
    epoxy_err = rng.normal(0.15, 0.05, N) * 2.0         # two epoxy bondlines push magnets ~0.15mm each toward face? Or recess deeper: ±0.10mm
    gap = 18.014 + sphere_wall_err + ptfe_err - mast_z_shrink + hc_z_err + rng.normal(0.0, 0.08, N)
    # Magnetic attraction Fz scales ~ (18.014 / gap)^3.1 around 18 mm gap (dipole/near-field fit from magnet_sweep)
    fz_n35 = 1.041 * (18.014 / gap) ** 3.1
    out["chain4_magnet_gap_to_sphere"] = {
        "gap_mm": {
            "mean_mm": round(float(np.mean(gap)), 3),
            "std_mm": round(float(np.std(gap)), 3),
            "p05_mm": round(float(np.percentile(gap, 5)), 3),
            "p95_mm": round(float(np.percentile(gap, 95)), 3),
        },
        "Fz_N35_N": {
            "mean_N": round(float(np.mean(fz_n35)), 3),
            "p05_N": round(float(np.percentile(fz_n35, 5)), 3),
            "p95_N": round(float(np.percentile(fz_n35, 95)), 3),
            "P_Fz_lt_0p95N": round(float(np.mean(fz_n35 < 0.95)), 4),
        },
    }
    return out, c_bearing_bore, gap, bolt_margin

mc_cur, c_bore_cur, gap_cur, bolt_cur = eval_stackup(hole_comp_uf=0.0, hole_comp_gen=0.0, contour_comp=0.0)
mc_opt, c_bore_opt, gap_opt, bolt_opt = eval_stackup(hole_comp_uf=0.08, hole_comp_gen=0.05, contour_comp=0.0)

mc_all = {
    "N_samples": N,
    "shrinkage_model": {"xy_mean_pct": 0.40, "xy_std_pct": 0.06, "z_mean_pct": 0.20, "z_std_pct": 0.05},
    "current_v3_no_comp": mc_cur,
    "recommended_comp_uf0p08_gen0p05": mc_opt,
}
json.dump(mc_all, open(os.path.join(OUT_DIR, "monte_carlo_stackup.json"), "w"), indent=2, ensure_ascii=False)

print("\n=== MONTE CARLO (N=20,000) CURRENT v3 (xy_hole_comp=0) ===")
print("  6800ZZ bore clearance:", mc_cur["chain1_bearing_tower_mast"]["6800ZZ_bore_clearance"])
print("  Shaft in 6800ZZ ID:", mc_cur["chain1_bearing_tower_mast"]["shaft_in_6800ZZ_ID"])
print("  Head core magnet pocket:", mc_cur["chain2_head_core_shell_rear_cover"]["head_core_magnet_pocket"])
print("  Shell-to-core radial gap:", mc_cur["chain2_head_core_shell_rear_cover"]["shell_to_head_core_radial_gap"])
print("  Chassis-Frame M3 bolt margin:", mc_cur["chain3_chassis_frame_bolt_pattern"]["bolt_pattern_margin"])
print("  Magnet gap & Fz:", mc_cur["chain4_magnet_gap_to_sphere"])

print("\n=== MONTE CARLO (N=20,000) RECOMMENDED (UF hole_comp=+0.08, others +0.05) ===")
print("  6800ZZ bore clearance:", mc_opt["chain1_bearing_tower_mast"]["6800ZZ_bore_clearance"])
print("  Chassis-Frame M3 bolt margin:", mc_opt["chain3_chassis_frame_bolt_pattern"]["bolt_pattern_margin"])

# --- FIGURE 5: Monte Carlo Tolerance Stack-up Distributions ---
fig, axes = plt.subplots(1, 3, figsize=(12.5, 4.0), dpi=130)

ax = axes[0]
ax.hist(c_bore_cur, bins=60, alpha=0.65, color="#d32f2f", label="Current v3 (comp=0)")
ax.hist(c_bore_opt, bins=60, alpha=0.70, color="#2e7d32", label="Recommended (comp=+0.08)")
ax.axvline(0, color="#000", ls="--", lw=1)
ax.axvline(-0.10, color="#b71c1c", ls=":", lw=1.2, label="Crack risk (-0.10 mm)")
ax.set_xlabel("6800ZZ Bore Clearance (mm)")
ax.set_ylabel("Samples (N=20,000)")
ax.set_title("Chain 1: 6800ZZ Bearing Bore Fit")
ax.legend(fontsize=7.5); ax.grid(alpha=0.25)

ax = axes[1]
ax.hist(bolt_cur, bins=60, alpha=0.65, color="#1976d2", label="Current v3")
ax.hist(bolt_opt, bins=60, alpha=0.65, color="#2e7d32", label="With hole_comp")
ax.axvline(0, color="#d32f2f", ls="--", lw=1.2, label="Interference (0 mm)")
ax.set_xlabel("M3 Bolt Pattern Positional Margin (mm)")
ax.set_title("Chain 3: Chassis–Frame M3 Bolt Pattern")
ax.legend(fontsize=7.5); ax.grid(alpha=0.25)

ax = axes[2]
ax.hist(gap_cur, bins=60, alpha=0.75, color="#7b1fa2")
ax.axvline(18.014, color="#000", ls="--", lw=1.2, label="Nominal CAD (18.014 mm)")
ax.set_xlabel("Magnet Face-to-Face Gap (mm)")
ax.set_title("Chain 4: Magnet Gap to Acrylic Sphere")
ax.legend(fontsize=7.5); ax.grid(alpha=0.25)

fig.suptitle("AIDA v3 — 20,000-Sample Monte Carlo Tolerance Stack-up (PLA Shrinkage 0.40±0.06% XY, 0.20±0.05% Z)", fontsize=10.5)
plt.tight_layout()
fig.savefig(os.path.join(FIG_DIR, "fig5_monte_carlo_stackup.png"), dpi=130)
plt.close(fig)
print("Saved Monte Carlo JSON and fig5.")
