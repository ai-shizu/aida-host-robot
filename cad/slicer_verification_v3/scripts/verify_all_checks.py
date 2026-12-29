import os, sys, json, re, math, zipfile
import numpy as np
import trimesh

BASE = '/workspace/aida-slicer-verify'
RUN = f'{BASE}/run_final'
ORI = f'{BASE}/oriented'

PARTS = [
    'aida_head_cosmetic_front',
    'aida_head_cosmetic_rear',
    'aida_head_core_m15x3',
    'aida_head_core_rear_cover',
    'aida_diff_lower_chassis',
    'aida_diff_upper_frame',
    'aida_diff_mast_cap_m15x3',
    'aida_diff_mast_servo_shaft',
    'aida_diff_mast_horn_coupler',
]

A_FIL = math.pi * (1.75 / 2.0) ** 2

def get_3mf_inv_transform(part):
    """Get 4x4 matrix mapping STL oriented coords -> G-code bed coords, and its inverse."""
    m = trimesh.load(f'{ORI}/{part}.stl')
    b = m.bounds
    stl_ctr = 0.5 * (b[0] + b[1])
    with zipfile.ZipFile(f'{RUN}/{part}/{part}.3mf') as zf:
        txt = zf.read('3D/3dmodel.model').decode('utf-8', 'ignore')
        # Find <item ... transform="...">
        ms = re.findall(r'<item[^>]*transform="([^"]+)"', txt)
        if ms:
            v = [float(x) for x in ms[0].split()]
            # 3MF transform is 4x3 row-major:
            # x' = v0*x + v3*y + v6*z + v9
            # y' = v1*x + v4*y + v7*z + v10
            # z' = v2*x + v5*y + v8*z + v11
            M = np.array([
                [v[0], v[3], v[6], v[9]],
                [v[1], v[4], v[7], v[10]],
                [v[2], v[5], v[8], v[11]],
                [0, 0, 0, 1.0]
            ])
        else:
            M = np.eye(4)
    # Also check component transform inside <components>
    with zipfile.ZipFile(f'{RUN}/{part}/{part}.3mf') as zf:
        txt = zf.read('3D/3dmodel.model').decode('utf-8', 'ignore')
        # Wait: in 3MF, object vertices are centered at stl_ctr, component transform adds +stl_ctr?
        # Let's check actual vertices of object_1.model vs stl_ctr!
        comp = re.findall(r'<component[^>]*transform="([^"]+)"', txt)
        Mc = np.eye(4)
        if comp:
            v = [float(x) for x in comp[0].split()]
            Mc = np.array([
                [v[0], v[3], v[6], v[9]],
                [v[1], v[4], v[7], v[10]],
                [v[2], v[5], v[8], v[11]],
                [0, 0, 0, 1.0]
            ])
    # Wait: in mk3mf.py, mesh vertices were shifted by -stl_ctr, then component transform was +stl_ctr (or 0), then item transform M places it on bed.
    # Let's verify using object_1.model vertex mean:
    # Simpler & 100% immune to 3MF conventions: M's rotation R (2x2) is exact!
    R = M[:2, :2]
    return R, M, m

def parse_gcode(path):
    x = y = z = 0.0; f_mm_s = 100.0; feat = None; layer = -1; absmode = True
    layer_h = 0.2; layer_z = {}; layer_t = {}
    segs = []; seams = []; prev_travel = True
    for line in open(path, errors='ignore'):
        if line.startswith('; FEATURE: ') or line.startswith('; TYPE: '):
            feat = line.split(':', 1)[1].strip(); continue
        if line.startswith('; CHANGE_LAYER'):
            layer += 1; layer_t[layer] = 0.0; continue
        if line.startswith('; Z_HEIGHT:'):
            nz = float(line.split(':')[1])
            if layer > 0 and (layer-1) in layer_z:
                dh = nz - layer_z[layer-1]
                if 0.04 <= dh <= 0.4: layer_h = dh
            elif layer == 0:
                layer_h = nz if 0.05 <= nz <= 0.4 else 0.2
            z = nz; layer_z[layer] = z; continue
        if not line.startswith('G'): continue
        cmd = line.split(';')[0].strip()
        if cmd.startswith('G90'): absmode = True; continue
        if cmd.startswith('G91'): absmode = False; continue
        if cmd.startswith('G92'): continue
        if not (cmd.startswith('G1 ') or cmd.startswith('G0 ') or cmd.startswith('G2 ') or cmd.startswith('G3 ')): continue
        nx, ny = x, y; e = None; I = J = None
        for tok in cmd.split()[1:]:
            k = tok[0]
            try: v = float(tok[1:])
            except: continue
            if k == 'X': nx = v if absmode else x + v
            elif k == 'Y': ny = v if absmode else y + v
            elif k == 'E': e = v
            elif k == 'F': f_mm_s = max(1.0, v / 60.0)
            elif k == 'I': I = v
            elif k == 'J': J = v
        dist = math.hypot(nx - x, ny - y)
        if layer >= 0 and dist > 0: layer_t[layer] = layer_t.get(layer, 0.0) + dist / f_mm_s
        if e is not None and e > 0 and dist > 1e-6 and layer >= 0:
            if prev_travel and feat == 'Outer wall':
                seams.append((layer, z, x, y))
            prev_travel = False
            if cmd[1] in '23' and I is not None and J is not None:
                cx, cy = x + I, y + J
                a0 = math.atan2(y - cy, x - cx); a1 = math.atan2(ny - cy, nx - cx)
                if cmd[1] == '2':
                    while a1 >= a0: a1 -= 2*math.pi
                else:
                    while a1 <= a0: a1 += 2*math.pi
                R = math.hypot(I, J); arc_len = abs(a1 - a0) * R
                w = (e * A_FIL) / max(1e-6, arc_len * layer_h)
                n = max(2, int(arc_len / 0.5))
                px, py = x, y
                for k in range(1, n+1):
                    a = a0 + (a1 - a0) * k / n
                    qx, qy = cx + R*math.cos(a), cy + R*math.sin(a)
                    segs.append((layer, z, feat, px, py, qx, qy, w, arc_len/n))
                    px, py = qx, qy
            else:
                w = (e * A_FIL) / max(1e-6, dist * layer_h)
                segs.append((layer, z, feat, x, y, nx, ny, w, dist))
        else:
            if dist > 0.2: prev_travel = True
        x, y = nx, ny
    return segs, layer_t, layer_z, seams

def map_to_stl(part, segs):
    """Map G-code (x, y, z) to oriented STL (x, y, z) using exact 2D rotation from 3MF + bbox center alignment + raft z shift."""
    R, M, m = get_3mf_inv_transform(part)
    R_inv = np.linalg.inv(R)
    ow = [s for s in segs if s[2] == 'Outer wall']
    # Rotate Outer wall points back by R_inv to align with STL axes
    pts = np.array([[0.5*(s[3]+s[5]), 0.5*(s[4]+s[6])] for s in ow])
    pts_rot = pts @ R_inv.T
    b = m.bounds
    # Align bbox centers in rotated frame
    gc_ctr = 0.5 * (pts_rot.min(axis=0) + pts_rot.max(axis=0))
    stl_ctr = 0.5 * (b[0][:2] + b[1][:2])
    shift = stl_ctr - gc_ctr
    # Raft Z shift: min Outer wall Z - layer_height/2 or check first Outer wall Z
    min_ow_z = min(s[1] for s in ow)
    z_shift = max(0.0, min_ow_z - 0.25)  # 0 for non-raft, ~0.56 for 2-layer raft
    ang_deg = math.degrees(math.atan2(R[1,0], R[0,0]))
    return R_inv, shift, z_shift, ang_deg, m

def xform_xy(x, y, R_inv, shift):
    v = R_inv @ np.array([x, y]) + shift
    return float(v[0]), float(v[1])

def check_circle(segs, R_inv, shift, z_shift, cx, cy, r_lo, r_hi, z0, z1, is_hole=True, w_nom=0.42):
    rs = []
    for s in segs:
        if s[2] != 'Outer wall': continue
        zs = s[1] - z_shift
        if not (z0 <= zs <= z1): continue
        mx, my = xform_xy(0.5*(s[3]+s[5]), 0.5*(s[4]+s[6]), R_inv, shift)
        r = math.hypot(mx - cx, my - cy)
        if r_lo <= r <= r_hi: rs.append(r)
    if not rs: return None
    rm = float(np.median(rs))
    eff = 2*(rm - w_nom/2) if is_hole else 2*(rm + w_nom/2)
    return f"n={len(rs):4d} r_cl={rm:.3f} => eff_D={eff:.3f}"

print("\n================ CHECK 1: RESIDUAL SUPPORTS (POST-FIX, EXACT STL COORDS) ================")
# Head core
segs_c, _, _, _ = parse_gcode(f'{RUN}/aida_head_core_m15x3/plate_1.gcode')
R_c, sh_c, zs_c, ang_c, m_c = map_to_stl('aida_head_core_m15x3', segs_c)
print(f"head_core: arrange_rot={ang_c:.1f} deg, raft_z_shift={zs_c:.2f} mm")
sup_c = []
for s in segs_c:
    if s[2] in ('Support', 'Support interface'):
        mx, my = xform_xy(0.5*(s[3]+s[5]), 0.5*(s[4]+s[6]), R_c, sh_c)
        sup_c.append((mx, my, s[1] - zs_c, s[2]))
P_c = np.array([[p[0], p[1], p[2]] for p in sup_c]) if sup_c else np.zeros((0,3))
F_c = np.array([p[3] for p in sup_c])
for lbl, cx in [('MagL (-8.25,0)', -8.25), ('MagR (+8.25,0)', 8.25)]:
    r = np.hypot(P_c[:,0]-cx, P_c[:,1])
    m_all = (r < 7.8) & (P_c[:,2] >= 3.0) & (P_c[:,2] <= 8.5)
    m_ctr = (r < 3.5) & (P_c[:,2] >= 3.0) & (P_c[:,2] <= 8.5)
    m_wall = (r >= 5.5) & (r < 7.8) & (P_c[:,2] >= 3.0) & (P_c[:,2] <= 8.5)
    print(f"  Core {lbl}: center(r<3.5)={m_ctr.sum()} (iface={(m_ctr&(F_c=='Support interface')).sum()}) | wall(r 5.5..7.8)={m_wall.sum()} (iface={(m_wall&(F_c=='Support interface')).sum()})")
m_mic = (np.hypot(P_c[:,0]-3.70, P_c[:,1]-5.85) < 1.85) & (P_c[:,2] >= 25.0) & (P_c[:,2] <= 54.0)
print(f"  Core Mic duct (r<1.85 z[25,54]): n={m_mic.sum()} (iface={(m_mic&(F_c=='Support interface')).sum()})")

# Mast cap (now with support + raft!)
segs_mc, _, _, _ = parse_gcode(f'{RUN}/aida_diff_mast_cap_m15x3/plate_1.gcode')
R_mc, sh_mc, zs_mc, ang_mc, m_mc = map_to_stl('aida_diff_mast_cap_m15x3', segs_mc)
sup_mc = [(xform_xy(0.5*(s[3]+s[5]), 0.5*(s[4]+s[6]), R_mc, sh_mc), s[1]-zs_mc, s[2]) for s in segs_mc if s[2] in ('Support', 'Support interface')]
P_mc = np.array([[p[0][0], p[0][1], p[1]] for p in sup_mc]) if sup_mc else np.zeros((0,3))
F_mc = np.array([p[2] for p in sup_mc])
m_m3 = (np.abs(P_mc[:,0]) < 7.0) & (np.hypot(P_mc[:,1], P_mc[:,2]-2.5) < 1.9) if len(P_mc) else np.array([])
m_wing = (np.abs(P_mc[:,0]) >= 6.8) & (P_mc[:,2] >= 6.5) & (P_mc[:,2] <= 8.5) if len(P_mc) else np.array([])
m_mag = (P_mc[:,2] >= 9.0) if len(P_mc) else np.array([])
print(f"mast_cap (rot={ang_mc:.1f} deg, raft_z={zs_mc:.2f}): total_sup={len(P_mc)}, M3_cross_hole={m_m3.sum() if len(m_m3) else 0}, wing_underside={m_wing.sum() if len(m_wing) else 0}, inside_mag_pockets={m_mag.sum() if len(m_mag) else 0}")

print("\n================ CHECK 2: THIN WALLS WITH ARACHNE ================")
# Core +X rear: x 14.8..25.2, y -26.0..-18.2, z 20.3..31.9 (0.50 mm)
tw_c = [s[7] for s in segs_c if s[2] in ('Outer wall','Inner wall','Gap infill') and 20.0 <= s[1]-zs_c <= 32.0 and 14.5 <= xform_xy(0.5*(s[3]+s[5]),0.5*(s[4]+s[6]),R_c,sh_c)[0] <= 25.5 and -26.5 <= xform_xy(0.5*(s[3]+s[5]),0.5*(s[4]+s[6]),R_c,sh_c)[1] <= -18.0]
print(f"  Core +X rear (~0.50mm): segs={len(tw_c)}, w_min={min(tw_c) if tw_c else 0:.3f}, w_med={np.median(tw_c) if tw_c else 0:.3f}, w_max={max(tw_c) if tw_c else 0:.3f}")

# UF servo mount: x -18.5..-17.5 or 6.1..7.1, y -4..4, z 19.0..21.2 (0.40-0.48 mm)
segs_u, _, _, _ = parse_gcode(f'{RUN}/aida_diff_upper_frame/plate_1.gcode')
R_u, sh_u, zs_u, ang_u, m_u = map_to_stl('aida_diff_upper_frame', segs_u)
print(f"upper_frame: arrange_rot={ang_u:.1f} deg")
tw_u = []
for s in segs_u:
    if s[2] not in ('Outer wall','Inner wall','Gap infill'): continue
    if not (19.0 <= s[1]-zs_u <= 21.2): continue
    mx, my = xform_xy(0.5*(s[3]+s[5]), 0.5*(s[4]+s[6]), R_u, sh_u)
    if ((-18.8 <= mx <= -17.2) or (6.0 <= mx <= 7.4)) and (-4.2 <= my <= 4.2):
        tw_u.append(s[7])
print(f"  UF servo mount (0.40-0.48mm): segs={len(tw_u)}, w_min={min(tw_u) if tw_u else 0:.3f}, w_med={np.median(tw_u) if tw_u else 0:.3f}, w_max={max(tw_u) if tw_u else 0:.3f}")

# Cosmetic shells seam (x ±22..24.5, z 24.4..26.5) & SEAM POSITION CHECK!
for sh in ['aida_head_cosmetic_front', 'aida_head_cosmetic_rear']:
    segs_s, _, _, seams_s = parse_gcode(f'{RUN}/{sh}/plate_1.gcode')
    R_s, sh_s, zs_s, ang_s, m_s = map_to_stl(sh, segs_s)
    tw_s = []
    for s in segs_s:
        if s[2] not in ('Outer wall','Inner wall'): continue
        if not (24.0 <= s[1]-zs_s <= 27.0): continue
        mx, my = xform_xy(0.5*(s[3]+s[5]), 0.5*(s[4]+s[6]), R_s, sh_s)
        if 21.5 <= abs(mx) <= 25.0: tw_s.append(s[7])
    # Seam placement in STL local coords
    s_loc = [xform_xy(p[2], p[3], R_s, sh_s) for p in seams_s]
    sxs = [p[0] for p in s_loc]; sys_ = [p[1] for p in s_loc]
    print(f"  {sh} (rot={ang_s:.1f} deg): seam_thin_wall segs={len(tw_s)} w=[{min(tw_s) if tw_s else 0:.3f}..{max(tw_s) if tw_s else 0:.3f}] | Z-seams(n={len(seams_s)}) X=[{min(sxs):.1f},{max(sxs):.1f}](med={np.median(sxs):.1f}) Y=[{min(sys_):.1f},{max(sys_):.1f}](med={np.median(sys_):.1f})")

print("\n================ CHECK 3: ALL CRITICAL HOLES (EXACT ROTATION-ALIGNED) ================")
print("UF 6800ZZ bore z[46,52]:", check_circle(segs_u, R_u, sh_u, zs_u, 0, 0, 9.0, 10.2, 46.0, 52.0, True, 0.42))
print("UF 6800ZZ bore z[57,62]:", check_circle(segs_u, R_u, sh_u, zs_u, 0, 0, 9.0, 10.2, 57.0, 62.0, True, 0.42))
print("UF M3 (-13,-12) L0:", check_circle(segs_u, R_u, sh_u, zs_u, -13.0, -12.0, 1.3, 2.3, 0.0, 0.35, True, 0.50))
print("UF M3 (-13,-12) z[0.6,2.0]:", check_circle(segs_u, R_u, sh_u, zs_u, -13.0, -12.0, 1.3, 2.3, 0.6, 2.0, True, 0.42))
print("UF M2 (-19.2,3) z[19.2,20.6]:", check_circle(segs_u, R_u, sh_u, zs_u, -19.2, 3.0, 0.8, 1.7, 19.2, 20.6, True, 0.42))
print("UF M2 (7.8,3) z[19.2,20.6]:", check_circle(segs_u, R_u, sh_u, zs_u, 7.8, 3.0, 0.8, 1.7, 19.2, 20.6, True, 0.42))

segs_l, _, _, _ = parse_gcode(f'{RUN}/aida_diff_lower_chassis/plate_1.gcode')
R_l, sh_l, zs_l, ang_l, m_l = map_to_stl('aida_diff_lower_chassis', segs_l)
print(f"lower_chassis (rot={ang_l:.1f} deg):")
print("  LC M3 (-13,-12) z[41,42.2]:", check_circle(segs_l, R_l, sh_l, zs_l, -13.0, -12.0, 1.3, 2.3, 41.0, 42.2, True, 0.42))
print("  LC Ø3.51 (29.8,-14.5) z[39.8,42]:", check_circle(segs_l, R_l, sh_l, zs_l, 29.8, -14.5, 1.3, 2.3, 39.8, 42.0, True, 0.42))
print("  LC Ø1.6 (55.5,18.0) z[38.5,42]:", check_circle(segs_l, R_l, sh_l, zs_l, 55.5, 18.0, 0.5, 1.4, 38.5, 42.0, True, 0.42))

print("Core MagL (-8.25,0) z[5.5,8.0]:", check_circle(segs_c, R_c, sh_c, zs_c, -8.25, 0.0, 7.3, 8.3, 5.5, 8.0, True, 0.42))
print("Core MagR (+8.25,0) z[5.5,8.0]:", check_circle(segs_c, R_c, sh_c, zs_c, 8.25, 0.0, 7.3, 8.3, 5.5, 8.0, True, 0.42))
print("Core Mic duct (3.70,5.85) z[38,52]:", check_circle(segs_c, R_c, sh_c, zs_c, 3.70, 5.85, 1.4, 2.4, 38.0, 52.0, True, 0.42))
