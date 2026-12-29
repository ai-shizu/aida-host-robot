import os, sys, json, re, math, zipfile
import numpy as np
import trimesh
from shapely.geometry import LineString, Polygon, MultiPolygon, Point
from shapely.ops import unary_union
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import TwoSlopeNorm

SLICED_DIR = "/workspace/aida-print-3mf/sliced_v3_20261229"
ORI_DIR = "/workspace/aida-slicer-verify/oriented"
OUT_DIR = "/workspace/aida-slicer-verify/hp_val"
FIG_DIR = os.path.join(OUT_DIR, "figs")
os.makedirs(FIG_DIR, exist_ok=True)

PARTS = [
    "aida_diff_upper_frame",
    "aida_diff_lower_chassis",
    "aida_diff_mast_cap_m15x3",
    "aida_diff_mast_servo_shaft",
    "aida_diff_mast_horn_coupler",
    "aida_head_core_m15x3",
    "aida_head_core_rear_cover",
    "aida_head_cosmetic_front",
    "aida_head_cosmetic_rear",
]

A_FIL = math.pi * (1.75 / 2.0) ** 2
PART_FEATS = {
    "Outer wall", "Inner wall", "Overhang wall", "Thin wall",
    "Sparse infill", "Internal solid infill", "Top surface", "Bottom surface",
    "Bridge", "Gap infill",
}
WALL_FEATS = {"Outer wall", "Inner wall", "Overhang wall", "Thin wall", "Bridge", "Top surface", "Bottom surface", "Internal solid infill"}

def stadium_width(de, seg_len, h):
    """Exact BambuStudio/Slic3r capsule (stadium) cross-section extrusion width:
       A = (W - h)*h + pi*(h/2)^2  =>  W = A/h + h*(1 - pi/4)
    """
    A = (de * A_FIL) / seg_len
    w_rect = A / h
    if w_rect >= h * (math.pi / 4.0):
        w = w_rect + h * (1.0 - math.pi / 4.0)
    else:
        w = 2.0 * math.sqrt(max(A / math.pi, 1e-6))
    return max(0.08, min(1.4, w))

def get_3mf_rotation(part):
    path = os.path.join(SLICED_DIR, f"{part}.3mf")
    with zipfile.ZipFile(path) as zf:
        txt = zf.read("3D/3dmodel.model").decode("utf-8", "ignore")
    ms = re.findall(r'<item[^>]*transform="([^"]+)"', txt)
    if ms:
        v = [float(x) for x in ms[0].split()]
        R = np.array([[v[0], v[3]], [v[1], v[4]]], dtype=float)
    else:
        R = np.eye(2)
    return R

def parse_gcode_layers(part):
    path = os.path.join(SLICED_DIR, f"{part}.3mf")
    with zipfile.ZipFile(path) as zf:
        lines = zf.read("Metadata/plate_1.gcode").decode("utf-8", "ignore").splitlines()
    x = y = z = 0.0
    feat = None
    layer = -1
    absmode = True
    rel_e = True
    cur_e = 0.0
    layer_h = 0.2
    layer_z = {}
    layers = {}

    for line in lines:
        if line.startswith("; FEATURE:") or line.startswith("; TYPE:"):
            feat = line.split(":", 1)[1].strip()
            continue
        if line.startswith("; CHANGE_LAYER"):
            layer += 1
            layers[layer] = []
            continue
        if line.startswith("; Z_HEIGHT:"):
            nz = float(line.split(":")[1])
            if layer > 0 and (layer - 1) in layer_z:
                dh = nz - layer_z[layer - 1]
                if 0.04 <= dh <= 0.4:
                    layer_h = dh
            elif layer == 0:
                layer_h = nz if 0.05 <= nz <= 0.4 else 0.2
            z = nz
            layer_z[layer] = z
            continue
        if line.startswith("; LAYER_HEIGHT:"):
            try:
                lh = float(line.split(":")[1])
                if 0.04 <= lh <= 0.4:
                    layer_h = lh
            except Exception:
                pass
            continue
        if not line.startswith("G") and not line.startswith("M"):
            continue
        cmd = line.split(";")[0].strip()
        if cmd.startswith("M83"): rel_e = True; continue
        if cmd.startswith("M82"): rel_e = False; continue
        if cmd.startswith("G90"): absmode = True; continue
        if cmd.startswith("G91"): absmode = False; continue
        if cmd.startswith("G92"):
            for tok in cmd.split()[1:]:
                if tok.startswith("E"):
                    try: cur_e = float(tok[1:])
                    except: pass
            continue
        if not (cmd.startswith("G1 ") or cmd.startswith("G0 ") or cmd.startswith("G2 ") or cmd.startswith("G3 ")):
            continue
        nx, ny = x, y
        e_val = None; I = J = None
        for tok in cmd.split()[1:]:
            if len(tok) < 2: continue
            k = tok[0]
            try: v = float(tok[1:])
            except: continue
            if k == "X": nx = v if absmode else x + v
            elif k == "Y": ny = v if absmode else y + v
            elif k == "Z": z = v if absmode else z + v
            elif k == "E": e_val = v
            elif k == "I": I = v
            elif k == "J": J = v

        de = 0.0
        if e_val is not None:
            if rel_e: de = e_val
            else: de = e_val - cur_e; cur_e = e_val

        if de > 1e-6 and layer >= 0 and feat in PART_FEATS:
            if (cmd.startswith("G2 ") or cmd.startswith("G3 ")) and I is not None and J is not None:
                cx, cy = x + I, y + J
                r = math.hypot(I, J)
                a0 = math.atan2(y - cy, x - cx)
                a1 = math.atan2(ny - cy, nx - cx)
                cw = cmd.startswith("G2 ")
                da = a1 - a0
                if cw:
                    if da >= 0: da -= 2 * math.pi
                else:
                    if da <= 0: da += 2 * math.pi
                arc_len = abs(da) * r
                if arc_len > 1e-4:
                    w = stadium_width(de, arc_len, layer_h)
                    n_steps = max(2, int(math.ceil(arc_len / 0.20)))
                    px, py = x, y
                    for s in range(1, n_steps + 1):
                        ang = a0 + da * (s / n_steps)
                        qx = cx + r * math.cos(ang)
                        qy = cy + r * math.sin(ang)
                        layers[layer].append((px, py, qx, qy, w, feat))
                        px, py = qx, qy
            else:
                seg_len = math.hypot(nx - x, ny - y)
                if seg_len > 1e-4:
                    w = stadium_width(de, seg_len, layer_h)
                    layers[layer].append((x, y, nx, ny, w, feat))
        x, y = nx, ny

    part_layers = [l for l, segs in sorted(layers.items()) if any(s[5] == "Outer wall" for s in segs)]
    return layers, layer_z, part_layers

def align_gcode_to_stl(layers, layer_z, part_layers, R, mesh):
    R_inv = R.T
    z0_bed = layer_z[part_layers[0]]
    lh_nom = (layer_z[part_layers[1]] - z0_bed) if len(part_layers) > 1 else 0.2
    z_offset = (z0_bed - 0.20) if z0_bed > 0.35 else 0.0

    mid_idx = part_layers[len(part_layers) // 2]
    z_mid_stl = layer_z[mid_idx] - z_offset - 0.5 * lh_nom
    pts = []
    for x0, y0, x1, y1, w, feat in layers[mid_idx]:
        if feat == "Outer wall":
            pts.append([x0, y0]); pts.append([x1, y1])
    pts = np.array(pts) @ R_inv.T
    gc_ctr = 0.5 * (pts.min(axis=0) + pts.max(axis=0))

    sec = mesh.section(plane_origin=[0, 0, z_mid_stl], plane_normal=[0, 0, 1])
    if sec is not None:
        v2 = sec.vertices[:, :2]
        stl_ctr = 0.5 * (v2.min(axis=0) + v2.max(axis=0))
    else:
        b = mesh.bounds
        stl_ctr = 0.5 * (b[0, :2] + b[1, :2])
    t_xy = stl_ctr - gc_ctr
    return R_inv, t_xy, z_offset

def stl_section_poly(mesh, z):
    sec = mesh.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
    if sec is None:
        return None
    p2d, T = sec.to_2D()
    polys = []
    for poly in p2d.polygons_full:
        ext = np.column_stack([poly.exterior.coords.xy[0], poly.exterior.coords.xy[1], np.zeros(len(poly.exterior.coords)), np.ones(len(poly.exterior.coords))])
        ext_w = (T @ ext.T).T[:, :2]
        holes_w = []
        for interior in poly.interiors:
            hi = np.column_stack([interior.coords.xy[0], interior.coords.xy[1], np.zeros(len(interior.coords)), np.ones(len(interior.coords))])
            holes_w.append((T @ hi.T).T[:, :2])
        p = Polygon(ext_w, holes_w)
        if not p.is_valid:
            p = p.buffer(0)
        if not p.is_empty and p.area > 1e-4:
            polys.append(p)
    if not polys:
        return None
    return unary_union(polys)

def deposited_solid_poly(segs, R_inv, t_xy, stl_poly):
    """Build 2D deposited outer+hole solid polygon from Outer/Inner/Solid walls,
       filling internal sparse-infill voids (interior rings whose representative point is INSIDE stl_poly).
    """
    bufs = []
    for x0, y0, x1, y1, w, feat in segs:
        if feat not in WALL_FEATS:
            continue
        p0 = R_inv @ np.array([x0, y0]) + t_xy
        p1 = R_inv @ np.array([x1, y1]) + t_xy
        if math.hypot(p1[0] - p0[0], p1[1] - p0[1]) < 1e-5:
            continue
        bufs.append(LineString([p0, p1]).buffer(w * 0.5, cap_style=1, join_style=1, quad_segs=5))
    if not bufs:
        return None
    u = unary_union(bufs)
    if stl_poly is None:
        return u
    # Remove internal infill voids: keep only interior rings that represent real geometric holes (outside stl_poly)
    geoms = u.geoms if isinstance(u, MultiPolygon) else [u]
    cleaned = []
    for g in geoms:
        real_holes = []
        for ring in g.interiors:
            hp = Polygon(ring)
            # If >50% of this void overlaps solid STL, it's an internal sparse-infill cavity -> fill it!
            inter_area = hp.intersection(stl_poly).area
            if hp.area > 1e-5 and (inter_area / hp.area) < 0.5:
                real_holes.append(ring)
        cleaned.append(Polygon(g.exterior, real_holes))
    res = unary_union(cleaned)
    return res

def sample_boundary_points(poly, step=0.35):
    pts = []; is_hole = []
    geoms = poly.geoms if isinstance(poly, MultiPolygon) else [poly]
    for g in geoms:
        rings = [(g.exterior, False)] + [(r, True) for r in g.interiors]
        for ring, hole_flag in rings:
            L = ring.length
            n = max(10, int(math.ceil(L / step)))
            for i in range(n):
                p = ring.interpolate(L * i / n)
                pts.append((p.x, p.y))
                is_hole.append(hole_flag)
    return np.array(pts) if pts else np.zeros((0, 2)), np.array(is_hole, dtype=bool)

def signed_deviation_at_points(pts, dep_poly):
    if len(pts) == 0 or dep_poly is None or dep_poly.is_empty:
        return np.array([])
    dep_bnd = dep_poly.boundary
    devs = np.empty(len(pts), dtype=float)
    for i, (px, py) in enumerate(pts):
        pt = Point(px, py)
        d = dep_bnd.distance(pt)
        devs[i] = d if dep_poly.contains(pt) else -d
    return devs

def fit_circle_effective_diam(dep_poly, cx, cy, r_nom, r_search=1.0, is_inner_hole=True):
    """Measure effective diameter of a circular hole or outer cylinder from the single best matching ring."""
    if dep_poly is None or dep_poly.is_empty:
        return None
    geoms = dep_poly.geoms if isinstance(dep_poly, MultiPolygon) else [dep_poly]
    best_rs = None
    best_err = 1e9
    for g in geoms:
        rings = g.interiors if is_inner_hole else [g.exterior]
        for ring in rings:
            coords = np.array(ring.coords)
            dx = coords[:, 0] - cx
            dy = coords[:, 1] - cy
            rr = np.hypot(dx, dy)
            mask = np.abs(rr - r_nom) <= r_search
            if mask.sum() >= 6:
                angs = np.arctan2(dy[mask], dx[mask])
                if np.ptp(angs) > 1.5:
                    med_err = abs(np.median(rr[mask]) - r_nom)
                    if med_err < best_err:
                        best_err = med_err
                        best_rs = rr[mask]
    if best_rs is None or len(best_rs) < 6:
        return None
    lo, hi = np.percentile(best_rs, [5, 95])
    rs_clean = best_rs[(best_rs >= lo) & (best_rs <= hi)]
    if len(rs_clean) < 4:
        rs_clean = best_rs
    return {
        "d_mean": float(2.0 * np.mean(rs_clean)),
        "d_min": float(2.0 * np.min(rs_clean)),
        "d_max": float(2.0 * np.max(rs_clean)),
        "n_pts": int(len(best_rs)),
    }

FEATURES = {
    "aida_diff_upper_frame": [
        ("6800ZZ_bore", "z_circle", dict(cx=0.0, cy=0.0, r_nom=9.50, z_min=45.2, z_max=63.0, is_hole=True, cad_d=19.00, mate_d=19.00)),
        ("M3_hole_FL", "z_circle", dict(cx=-13.0, cy=-12.0, r_nom=1.70, z_min=0.05, z_max=2.1, is_hole=True, cad_d=3.40, mate_d=3.00)),
        ("M3_hole_FR", "z_circle", dict(cx=13.0, cy=-12.0, r_nom=1.70, z_min=0.05, z_max=2.1, is_hole=True, cad_d=3.40, mate_d=3.00)),
        ("M3_hole_RL", "z_circle", dict(cx=-13.0, cy=12.0, r_nom=1.70, z_min=0.05, z_max=2.1, is_hole=True, cad_d=3.40, mate_d=3.00)),
        ("M3_hole_RR", "z_circle", dict(cx=13.0, cy=12.0, r_nom=1.70, z_min=0.05, z_max=2.1, is_hole=True, cad_d=3.40, mate_d=3.00)),
        ("M2_servo_L1", "z_circle", dict(cx=-19.2, cy=-3.0, r_nom=1.10, z_min=19.2, z_max=20.6, is_hole=True, cad_d=2.20, mate_d=2.00)),
        ("M2_servo_L2", "z_circle", dict(cx=-19.2, cy=3.0, r_nom=1.10, z_min=19.2, z_max=20.6, is_hole=True, cad_d=2.20, mate_d=2.00)),
        ("M2_servo_R1", "z_circle", dict(cx=7.8, cy=-3.0, r_nom=1.10, z_min=19.2, z_max=20.6, is_hole=True, cad_d=2.20, mate_d=2.00)),
        ("M2_servo_R2", "z_circle", dict(cx=7.8, cy=3.0, r_nom=1.10, z_min=19.2, z_max=20.6, is_hole=True, cad_d=2.20, mate_d=2.00)),
    ],
    "aida_diff_mast_servo_shaft": [
        ("shaft_OD", "z_circle", dict(cx=0.0, cy=0.0, r_nom=4.95, z_min=0.1, z_max=34.0, is_hole=False, cad_d=9.90, mate_d=10.00)),
    ],
    "aida_diff_mast_horn_coupler": [
        ("shaft_bore", "z_circle", dict(cx=0.0, cy=0.0, r_nom=5.05, z_min=0.1, z_max=5.5, is_hole=True, cad_d=10.10, mate_d=9.90)),
        ("horn_pocket", "z_circle", dict(cx=0.0, cy=0.0, r_nom=9.30, z_min=6.5, z_max=10.0, is_hole=True, cad_d=18.60, mate_d=18.00)),
    ],
    "aida_diff_mast_cap_m15x3": [
        ("shaft_bore", "z_circle", dict(cx=0.0, cy=0.0, r_nom=5.05, z_min=0.2, z_max=7.5, is_hole=True, cad_d=10.10, mate_d=9.90)),
        ("mag_pocket_L", "z_circle", dict(cx=-8.25, cy=0.0, r_nom=7.70, z_min=9.5, z_max=16.5, is_hole=True, cad_d=15.40, mate_d=15.00)),
        ("mag_pocket_R", "z_circle", dict(cx=8.25, cy=0.0, r_nom=7.70, z_min=9.5, z_max=16.5, is_hole=True, cad_d=15.40, mate_d=15.00)),
    ],
    "aida_head_core_m15x3": [
        ("mag_pocket_L", "z_circle", dict(cx=-8.25, cy=0.0, r_nom=7.70, z_min=5.2, z_max=8.2, is_hole=True, cad_d=15.40, mate_d=15.00)),
        ("mag_pocket_R", "z_circle", dict(cx=8.25, cy=0.0, r_nom=7.70, z_min=5.2, z_max=8.2, is_hole=True, cad_d=15.40, mate_d=15.00)),
        ("mic_duct", "z_circle", dict(cx=3.70, cy=5.85, r_nom=1.80, z_min=26.0, z_max=53.0, is_hole=True, cad_d=3.60, mate_d=3.60)),
    ],
    "aida_diff_lower_chassis": [
        ("M3_hole_FL", "z_circle", dict(cx=-13.0, cy=-12.0, r_nom=1.70, z_min=40.5, z_max=42.2, is_hole=True, cad_d=3.40, mate_d=3.00)),
        ("M3_hole_FR", "z_circle", dict(cx=13.0, cy=-12.0, r_nom=1.70, z_min=40.5, z_max=42.2, is_hole=True, cad_d=3.40, mate_d=3.00)),
        ("M3_hole_RL", "z_circle", dict(cx=-13.0, cy=12.0, r_nom=1.70, z_min=40.5, z_max=42.2, is_hole=True, cad_d=3.40, mate_d=3.00)),
        ("M3_hole_RR", "z_circle", dict(cx=13.0, cy=12.0, r_nom=1.70, z_min=40.5, z_max=42.2, is_hole=True, cad_d=3.40, mate_d=3.00)),
        ("pilot_1p6", "z_circle", dict(cx=55.50, cy=18.00, r_nom=0.80, z_min=38.3, z_max=42.0, is_hole=True, cad_d=1.60, mate_d=1.60)),
        ("hole_3p51_A", "z_circle", dict(cx=29.80, cy=-14.50, r_nom=1.755, z_min=39.8, z_max=42.0, is_hole=True, cad_d=3.51, mate_d=3.00)),
        ("hole_3p51_B", "z_circle", dict(cx=53.00, cy=-14.50, r_nom=1.755, z_min=39.8, z_max=42.0, is_hole=True, cad_d=3.51, mate_d=3.00)),
    ],
    "aida_head_core_rear_cover": [],
    "aida_head_cosmetic_front": [],
    "aida_head_cosmetic_rear": [],
}

all_results = {}
heatmap_snapshots = {}

for part in PARTS:
    print(f"=== {part} ===", flush=True)
    mesh = trimesh.load(os.path.join(ORI_DIR, f"{part}.stl"))
    R = get_3mf_rotation(part)
    layers, layer_z, part_layers = parse_gcode_layers(part)
    R_inv, t_xy, z_offset = align_gcode_to_stl(layers, layer_z, part_layers, R, mesh)

    n_pl = len(part_layers)
    keep = set(part_layers[:3]) | {part_layers[-1]}
    for fname, fkind, fp in FEATURES.get(part, []):
        fls = [l for l in part_layers if fp["z_min"] <= (layer_z[l] - z_offset - 0.08) <= fp["z_max"]]
        if fls:
            idxs = np.linspace(0, len(fls) - 1, min(7, len(fls)), dtype=int)
            for ii in idxs:
                keep.add(fls[ii])
    for l in part_layers[::max(1, n_pl // 24)]:
        keep.add(l)
    sample_layers = sorted(keep)

    per_layer_stats = []
    feat_meas = {fname: [] for fname, _, _ in FEATURES.get(part, [])}
    all_devs = []
    ef_stats = {}

    for l_idx in sample_layers:
        rel_l = part_layers.index(l_idx)
        lh = (layer_z[l_idx] - layer_z[l_idx - 1]) if (l_idx - 1) in layer_z else layer_z[l_idx]
        if not (0.04 <= lh <= 0.4): lh = 0.16
        z_stl = layer_z[l_idx] - z_offset - 0.5 * lh
        z_stl = max(mesh.bounds[0, 2] + 0.02, min(mesh.bounds[1, 2] - 0.02, z_stl))

        stl_p = stl_section_poly(mesh, z_stl)
        if stl_p is None:
            continue
        dep_p = deposited_solid_poly(layers[l_idx], R_inv, t_xy, stl_p)
        if dep_p is None:
            continue

        pts, is_hole = sample_boundary_points(stl_p, step=0.40)
        devs = signed_deviation_at_points(pts, dep_p)
        if len(devs) == 0:
            continue

        valid = np.abs(devs) < 1.5
        d_use = devs[valid] if valid.sum() > 5 else devs
        all_devs.extend(d_use.tolist())

        st = {
            "layer": rel_l,
            "z_stl": round(float(z_stl), 3),
            "mean": round(float(np.mean(d_use)), 4),
            "std": round(float(np.std(d_use)), 4),
            "min": round(float(np.min(d_use)), 4),
            "max": round(float(np.max(d_use)), 4),
            "p05": round(float(np.percentile(d_use, 5)), 4),
            "p95": round(float(np.percentile(d_use, 95)), 4),
            "hole_mean": round(float(np.mean(devs[is_hole & valid])), 4) if (is_hole & valid).sum() > 3 else None,
            "ext_mean": round(float(np.mean(devs[(~is_hole) & valid])), 4) if ((~is_hole) & valid).sum() > 3 else None,
        }
        per_layer_stats.append(st)
        if rel_l in (0, 1, 2):
            ef_stats[f"L{rel_l}"] = st

        for fname, fkind, fp in FEATURES.get(part, []):
            if fkind == "z_circle" and fp["z_min"] <= z_stl <= fp["z_max"]:
                m_res = fit_circle_effective_diam(dep_p, fp["cx"], fp["cy"], fp["r_nom"], r_search=0.9, is_inner_hole=fp["is_hole"])
                if m_res is not None:
                    m_res["layer"] = rel_l
                    m_res["z_stl"] = round(float(z_stl), 3)
                    feat_meas[fname].append(m_res)

        snap_z_targets = {
            "aida_diff_upper_frame": 54.0,
            "aida_head_core_m15x3": 6.8,
            "aida_diff_mast_cap_m15x3": 13.0,
            "aida_diff_mast_horn_coupler": 3.0,
            "aida_head_cosmetic_front": 25.0,
            "aida_diff_lower_chassis": 41.2,
        }
        if part in snap_z_targets:
            zt = snap_z_targets[part]
            if part not in heatmap_snapshots or abs(z_stl - zt) < abs(heatmap_snapshots[part]["z_stl"] - zt):
                heatmap_snapshots[part] = {"z_stl": float(z_stl), "pts": pts, "devs": devs, "layer": rel_l}

    # Extra features
    extra_feats = {}
    if part == "aida_head_core_rear_cover":
        z_mid = 0.5 * (mesh.bounds[0, 2] + mesh.bounds[1, 2])
        stl_p = stl_section_poly(mesh, z_mid)
        mid_l = part_layers[len(part_layers) // 2]
        dep_p = deposited_solid_poly(layers[mid_l], R_inv, t_xy, stl_p)
        holes = []
        if stl_p is not None and dep_p is not None:
            geoms = stl_p.geoms if isinstance(stl_p, MultiPolygon) else [stl_p]
            for g in geoms:
                for ring in g.interiors:
                    c = np.array(ring.coords)
                    cx, cy = c[:, 0].mean(), c[:, 1].mean()
                    r_cad = np.hypot(c[:, 0] - cx, c[:, 1] - cy).mean()
                    m_res = fit_circle_effective_diam(dep_p, cx, cy, r_cad, r_search=0.6, is_inner_hole=True)
                    if m_res:
                        holes.append({"cx": round(float(cx), 2), "cy": round(float(cy), 2), "cad_d": round(float(2 * r_cad), 3), "eff_d": round(m_res["d_mean"], 3), "dev": round(m_res["d_mean"] - 2 * r_cad, 3)})
        extra_feats["rear_cover_M2_holes"] = holes
        if stl_p is not None and dep_p is not None:
            sb = stl_p.bounds; db = dep_p.bounds
            extra_feats["rear_cover_outer_bbox"] = {
                "cad_w": round(sb[2] - sb[0], 3), "eff_w": round(db[2] - db[0], 3), "dw": round((db[2] - db[0]) - (sb[2] - sb[0]), 3),
                "cad_h": round(sb[3] - sb[1], 3), "eff_h": round(db[3] - db[1], 3), "dh": round((db[3] - db[1]) - (sb[3] - sb[1]), 3),
            }

    if part in ("aida_head_cosmetic_front", "aida_head_cosmetic_rear"):
        lip_devs = [st["mean"] for st in per_layer_stats if st["z_stl"] <= 6.0]
        mid_devs = [st["mean"] for st in per_layer_stats if 15.0 <= st["z_stl"] <= 35.0]
        extra_feats["shell_mating_seam_lip"] = {
            "lip_z0_6_mean_dev_mm": round(float(np.mean(lip_devs)), 4) if lip_devs else None,
            "dome_z15_35_mean_dev_mm": round(float(np.mean(mid_devs)), 4) if mid_devs else None,
        }

    if part == "aida_head_core_m15x3":
        ptfe_layers = [st for st in per_layer_stats if st["z_stl"] <= 4.5]
        extra_feats["ptfe_pad_seats_z0_4p5"] = {
            "n_layers": len(ptfe_layers),
            "mean_dev_mm": round(float(np.mean([s["mean"] for s in ptfe_layers])), 4) if ptfe_layers else None,
            "p05_mm": round(float(np.mean([s["p05"] for s in ptfe_layers])), 4) if ptfe_layers else None,
            "p95_mm": round(float(np.mean([s["p95"] for s in ptfe_layers])), 4) if ptfe_layers else None,
        }

    if part in ("aida_diff_mast_servo_shaft", "aida_diff_mast_horn_coupler", "aida_diff_mast_cap_m15x3"):
        hz_targets = {
            "aida_diff_mast_servo_shaft": [("pin_3p2_bottom", 3.20, 0.8, 5.5, 4.2), ("M3_3p4_top", 3.40, 29.0, 35.0, 4.2)],
            "aida_diff_mast_horn_coupler": [("pin_3p2_cross", 3.20, 0.8, 5.2, 7.0)],
            "aida_diff_mast_cap_m15x3": [("M3_3p4_cross", 3.40, 0.5, 5.0, 6.5)],
        }
        hz_out = {}
        for hname, cad_d, z0, z1, x_probe in hz_targets[part]:
            open_zs = []; y_gaps = []
            for l_idx in part_layers:
                lh = (layer_z[l_idx] - layer_z[l_idx - 1]) if (l_idx - 1) in layer_z else 0.16
                if not (0.04 <= lh <= 0.4): lh = 0.16
                z_stl = layer_z[l_idx] - z_offset - 0.5 * lh
                if z0 <= z_stl <= z1:
                    stl_p = stl_section_poly(mesh, z_stl)
                    dep_p = deposited_solid_poly(layers[l_idx], R_inv, t_xy, stl_p)
                    if dep_p is None: continue
                    ys_free = [yy for yy in np.linspace(-2.5, 2.5, 101) if not dep_p.contains(Point(x_probe, yy))]
                    if len(ys_free) >= 3:
                        gap_y = max(ys_free) - min(ys_free)
                        if 0.4 <= gap_y <= 4.5:
                            open_zs.append(z_stl)
                            y_gaps.append(gap_y)
            if open_zs:
                z_span = (max(open_zs) - min(open_zs)) + 0.16
                y_max = max(y_gaps)
                hz_out[hname] = {
                    "cad_d": cad_d,
                    "eff_width_Y": round(float(y_max), 3),
                    "eff_height_Z": round(float(z_span), 3),
                    "dev_Y": round(float(y_max - cad_d), 3),
                    "dev_Z": round(float(z_span - cad_d), 3),
                }
        extra_feats["horizontal_cross_holes"] = hz_out

    feat_summary = {}
    for fname, fkind, fp in FEATURES.get(part, []):
        ms = feat_meas[fname]
        if not ms:
            feat_summary[fname] = {"cad_d": fp["cad_d"], "mate_d": fp.get("mate_d"), "n_layers": 0}
            continue
        ds = [m["d_mean"] for m in ms]
        d_l0 = [m["d_mean"] for m in ms if m["layer"] == 0]
        d_norm = [m["d_mean"] for m in ms if m["layer"] >= 2] or ds
        feat_summary[fname] = {
            "cad_d": fp["cad_d"],
            "mate_d": fp.get("mate_d"),
            "n_layers": len(ms),
            "eff_d_normal_mean": round(float(np.mean(d_norm)), 3),
            "eff_d_normal_min": round(float(np.min(d_norm)), 3),
            "eff_d_normal_max": round(float(np.max(d_norm)), 3),
            "eff_d_L0": round(float(np.mean(d_l0)), 3) if d_l0 else None,
            "dev_vs_cad": round(float(np.mean(d_norm) - fp["cad_d"]), 3),
            "clearance_vs_mate": round(float((np.mean(d_norm) - fp["mate_d"]) if fp["is_hole"] else (fp["mate_d"] - np.mean(d_norm))), 3),
        }

    all_devs = np.array(all_devs)
    part_summary = {
        "n_part_layers": n_pl,
        "z_offset_raft": round(float(z_offset), 3),
        "overall_mean_dev_mm": round(float(np.mean(all_devs)), 4) if len(all_devs) else None,
        "overall_std_dev_mm": round(float(np.std(all_devs)), 4) if len(all_devs) else None,
        "overall_p05_mm": round(float(np.percentile(all_devs, 5)), 4) if len(all_devs) else None,
        "overall_p95_mm": round(float(np.percentile(all_devs, 95)), 4) if len(all_devs) else None,
        "overall_min_mm": round(float(np.min(all_devs)), 4) if len(all_devs) else None,
        "overall_max_mm": round(float(np.max(all_devs)), 4) if len(all_devs) else None,
        "elephant_foot_layers": ef_stats,
        "features": feat_summary,
        "extra_features": extra_feats,
        "per_layer": per_layer_stats,
    }
    all_results[part] = part_summary
    print(f"  mean={part_summary['overall_mean_dev_mm']:+.4f} mm, p05={part_summary['overall_p05_mm']:+.4f}, p95={part_summary['overall_p95_mm']:+.4f}")
    for fn, fs in feat_summary.items():
        if fs.get("n_layers", 0) > 0:
            print(f"    {fn}: CAD={fs['cad_d']:.2f} -> eff={fs['eff_d_normal_mean']:.3f} (min={fs['eff_d_normal_min']:.3f}, max={fs['eff_d_normal_max']:.3f}, dev={fs['dev_vs_cad']:+.3f}, clear={fs['clearance_vs_mate']:+.3f}, L0={fs['eff_d_L0']})")
    if extra_feats:
        print(f"    extra: {json.dumps(extra_feats, ensure_ascii=False)[:260]}")

json.dump(all_results, open(os.path.join(OUT_DIR, "gcode_deviation.json"), "w", encoding="utf-8"), indent=2, ensure_ascii=False)

# --- FIGURE 1: 9-part Deviation Overview ---
fig, ax = plt.subplots(figsize=(10, 4.8), dpi=130)
names = [p.replace("aida_diff_", "").replace("aida_head_", "") for p in PARTS]
means = [all_results[p]["overall_mean_dev_mm"] for p in PARTS]
p05s = [all_results[p]["overall_p05_mm"] for p in PARTS]
p95s = [all_results[p]["overall_p95_mm"] for p in PARTS]
y_pos = np.arange(len(PARTS))
ax.axvline(0, color="#333", lw=1, ls="--")
ax.axvspan(-0.05, 0.05, color="#e8f5e9", alpha=0.7, label="±0.05 mm target band")
for i in range(len(PARTS)):
    ax.plot([p05s[i], p95s[i]], [y_pos[i], y_pos[i]], color="#1976d2", lw=4, alpha=0.75)
    ax.scatter([means[i]], [y_pos[i]], color="#d32f2f", s=45, zorder=5)
ax.set_yticks(y_pos); ax.set_yticklabels(names, fontsize=9)
ax.set_xlabel("Signed Boundary Deviation: Deposited G-code (Stadium Width) vs STL (mm)  [+ over / hole shrink, - under]")
ax.set_title("AIDA v3 — G-code-to-STL 2D Polygon Boundary Deviation (p05–p95 & Mean)")
ax.grid(axis="x", alpha=0.3)
ax.legend(loc="lower right", fontsize=8)
plt.tight_layout()
fig.savefig(os.path.join(FIG_DIR, "fig1_gcode_deviation_overview.png"), dpi=130)
plt.close(fig)

# --- FIGURE 2: 6 Critical Feature 2D Deviation Heatmaps ---
snap_order = [
    ("aida_diff_upper_frame", "Upper Frame (6800ZZ Bore, z=54mm)"),
    ("aida_head_core_m15x3", "Head Core (Magnet Pockets, z=6.8mm)"),
    ("aida_diff_mast_cap_m15x3", "Mast Cap (Magnet Pockets, z=13mm)"),
    ("aida_diff_mast_horn_coupler", "Horn Coupler (Shaft Bore, z=3mm)"),
    ("aida_head_cosmetic_front", "Cosmetic Front (Mating Seam, z=25mm)"),
    ("aida_diff_lower_chassis", "Lower Chassis (M3/Mounts, z=41.2mm)"),
]
fig, axes = plt.subplots(2, 3, figsize=(12, 7.5), dpi=130)
norm = TwoSlopeNorm(vmin=-0.15, vcenter=0.0, vmax=0.15)
for ax, (p, title) in zip(axes.flat, snap_order):
    if p not in heatmap_snapshots:
        ax.set_visible(False); continue
    sn = heatmap_snapshots[p]
    pts = sn["pts"]; devs = np.clip(sn["devs"], -0.15, 0.15)
    sc = ax.scatter(pts[:, 0], pts[:, 1], c=devs, cmap="RdBu_r", norm=norm, s=5, linewidths=0)
    ax.set_aspect("equal")
    ax.set_title(f"{title}\n(L{sn['layer']}, z={sn['z_stl']:.2f} mm)", fontsize=9)
    ax.tick_params(labelsize=7)
    ax.grid(alpha=0.2)
cbar = fig.colorbar(sc, ax=axes.ravel().tolist(), shrink=0.82, pad=0.02)
cbar.set_label("Signed Boundary Deviation (mm)  [+red = over/shrink, -blue = under/enlarge]", fontsize=8.5)
fig.suptitle("AIDA v3 — Cross-Sectional G-code vs CAD Deviation Heatmaps (Critical Features)", fontsize=11, y=0.98)
fig.savefig(os.path.join(FIG_DIR, "fig2_critical_features_heatmaps.png"), dpi=130, bbox_inches="tight")
plt.close(fig)

# --- FIGURE 3: Elephant Foot L0/L1/L2 vs Normal Layers ---
fig, ax = plt.subplots(figsize=(10, 4.5), dpi=130)
l0_m = [all_results[p]["elephant_foot_layers"].get("L0", {}).get("mean", 0) for p in PARTS]
l1_m = [all_results[p]["elephant_foot_layers"].get("L1", {}).get("mean", 0) for p in PARTS]
l2_m = [all_results[p]["elephant_foot_layers"].get("L2", {}).get("mean", 0) for p in PARTS]
nm_m = [all_results[p]["overall_mean_dev_mm"] for p in PARTS]
x = np.arange(len(PARTS)); w = 0.2
ax.bar(x - 1.5*w, l0_m, w, label="L0 (1st part layer)")
ax.bar(x - 0.5*w, l1_m, w, label="L1")
ax.bar(x + 0.5*w, l2_m, w, label="L2")
ax.bar(x + 1.5*w, nm_m, w, label="Overall mean")
ax.axhline(0, color="#333", lw=0.8)
ax.set_xticks(x); ax.set_xticklabels(names, rotation=25, ha="right", fontsize=8)
ax.set_ylabel("Mean Signed Boundary Deviation (mm)")
ax.set_title("Elephant-Foot Check: L0 / L1 / L2 vs Overall Mean (elefant_foot_compensation = 0.15 mm)")
ax.legend(fontsize=8)
ax.grid(axis="y", alpha=0.3)
plt.tight_layout()
fig.savefig(os.path.join(FIG_DIR, "fig3_elephant_foot_profile.png"), dpi=130)
plt.close(fig)
print("Done.")
