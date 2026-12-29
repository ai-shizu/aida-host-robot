
import os, sys, math, json, shutil, hashlib, dataclasses, pathlib
import numpy as np
import trimesh
import cadquery as cq

sys.path.insert(0, "/workspace/aida-cad-opt/cad")
sys.path.insert(0, "/tmp/v3-fixes/src")
import generate_diff_drive_unit as g
import gen_v3 as h

V3_STL_DIR = pathlib.Path("/workspace/aida-print-3mf/final_9parts_v3_20261229_stls")
V4_STL_DIR = pathlib.Path("/workspace/aida-print-3mf/final_9parts_v4_20261229_stls")
V4_STL_DIR.mkdir(parents=True, exist_ok=True)
WORK_DIR = pathlib.Path("/workspace/aida-slicer-verify/v4_work")
WORK_DIR.mkdir(parents=True, exist_ok=True)

def teardrop_x(r: float, length: float, center, up_sign: float = 1.0):
    """45-deg self-supporting teardrop cutter along X axis.
    up_sign=+1 -> apex at +Z (for upright print); up_sign=-1 -> apex at -Z (for 180-deg X-flipped print).
    """
    cx, cy, cz = center
    c = g.cyl_x(r, length, center)
    s = r / math.sqrt(2.0)
    apex = r * math.sqrt(2.0)
    pts = [(0.0, 0.0), (-s, up_sign * s), (0.0, up_sign * apex), (s, up_sign * s)]
    prism = (
        cq.Workplane("YZ")
        .polyline(pts)
        .close()
        .extrude(length / 2.0, both=True)
        .translate((cx, cy, cz))
    )
    return c.union(prism)

def teardrop_y(r: float, length: float, center, up_sign: float = 1.0):
    """45-deg self-supporting teardrop cutter along Y axis."""
    cx, cy, cz = center
    c = h.cyl_y(r, length, center)
    s = r / math.sqrt(2.0)
    apex = r * math.sqrt(2.0)
    pts = [(0.0, 0.0), (-s, up_sign * s), (0.0, up_sign * apex), (s, up_sign * s)]
    prism = (
        cq.Workplane("XZ")
        .polyline(pts)
        .close()
        .extrude(length / 2.0, both=True)
        .translate((cx, cy, cz))
    )
    return c.union(prism)

# ==============================================================================
# 1. upper_frame v4: 6800ZZ bore Ø18.900 -> Ø19.060 (r = 9.45 -> 9.53 mm)
# ==============================================================================
print("=== Building v4: aida_diff_upper_frame ===", flush=True)
P0 = g.DiffDriveParams()
# In generate_diff_drive_unit.py: bearing_outer_r = p.mast_bearing_outer_diameter / 2.0 - 0.05
# Setting mast_bearing_outer_diameter = 19.16 yields bearing_outer_r = 19.16/2 - 0.05 = 9.53 mm (Ø19.060 mm)
# We also verify entry chamfer and tower outer wall.
P_uf = dataclasses.replace(P0, mast_bearing_outer_diameter=19.16)
uf_wp = g.make_diff_upper_frame(P_uf)
cq.exporters.export(uf_wp, str(V4_STL_DIR / "aida_diff_upper_frame.stl"), tolerance=0.01, angularTolerance=0.1)

# ==============================================================================
# 2. mast_cap v4: 45-deg underside taper + open-bottom 45-deg M3 wrench/nut pockets + 45-deg M3 teardrop
# ==============================================================================
print("=== Building v4: aida_diff_mast_cap_m15x3 ===", flush=True)
def make_mast_cap_v4(p: g.DiffDriveParams, magnet_diameter=15.0, magnet_thickness=3.0):
    d = g.mast_dimensions(p, magnet_diameter, magnet_thickness)
    interface_z = p.mast_cap_interface_bottom_z  # 45.0
    cap_bottom = d["cap_bottom"]                 # 52.818
    dz = cap_bottom - interface_z                # 7.818

    # 45-deg loft from z=interface_z to z=cap_bottom
    # At cap_bottom: slot2D(cap_length=34.5, cap_width=18.0) -> half_x=17.25, half_y=9.0
    # At interface_z: half_x = 17.25 - dz = 9.432 (length=18.864), half_y = 7.0 (width=14.0) -> exact 45-deg X slope, 14.3-deg Y slope!
    base_len = d["cap_length"] - 2.0 * dz
    base_w = 14.0
    taper = (
        cq.Workplane("XY")
        .workplane(offset=interface_z)
        .slot2D(base_len, base_w, 0)
        .workplane(offset=dz)
        .slot2D(d["cap_length"], d["cap_width"], 0)
        .loft(ruled=True)
    )
    cap = (
        cq.Workplane("XY")
        .slot2D(d["cap_length"], d["cap_width"], 0)
        .extrude(d["cap_height"])
        .translate((0.0, 0.0, cap_bottom))
    )
    mast = taper.union(cap)

    # Central 10.2 mm socket for the 9.9 mm shaft
    socket_depth = p.mast_shaft_top_z - interface_z + 0.5
    mast = mast.cut(g.cyl_z(5.1, socket_depth, (0.0, 0.0, interface_z + socket_depth / 2.0 - 0.05)))

    # M3 cross-pin hole (Ø3.4, r=1.7) with 45-deg teardrop pointing +Z
    mast = mast.cut(teardrop_x(1.7, 26.0, (0.0, 0.0, p.mast_crosspin_z), up_sign=+1.0))

    # Open-bottom M3x16 screw-head / nut access pockets at |x| >= 6.5 mm (leaving 13.0 mm boss for M3x16 screw + 2.4mm nut!)
    # Radius 3.6 mm (width 7.2 mm in Y) with 45-deg teardrop roof -> apex at z = 47.5 + 3.6*sqrt(2) = 52.591 < 52.818 (cap_bottom)!
    # Open below z=47.5 down to interface_z - 1.0 so there is ZERO unsupported overhang!
    cb_r = 3.6
    cb_s = cb_r / math.sqrt(2.0)
    cb_apex = cb_r * math.sqrt(2.0)
    for xsign in (-1.0, 1.0):
        x_in = 6.5
        x_out = 20.0
        len_x = x_out - x_in
        cx = xsign * (x_in + len_x / 2.0)
        # U-shaped profile with 45-deg roof in YZ plane, relative to z = mast_crosspin_z
        z_bot_rel = (interface_z - 1.0) - p.mast_crosspin_z
        pts = [
            (-cb_r, z_bot_rel),
            (-cb_r, 0.0),
            (-cb_s, cb_s),
            (0.0, cb_apex),
            (cb_s, cb_s),
            (cb_r, 0.0),
            (cb_r, z_bot_rel),
        ]
        pocket_u = (
            cq.Workplane("YZ")
            .polyline(pts)
            .close()
            .extrude(len_x / 2.0, both=True)
            .translate((cx, 0.0, p.mast_crosspin_z))
        )
        # Also union the cylinder part of radius cb_r for smooth circular sides
        pocket_c = g.cyl_x(cb_r, len_x, (cx, 0.0, p.mast_crosspin_z))
        mast = mast.cut(pocket_u.union(pocket_c))

    # Magnet pockets (Ø15.4, r=7.7)
    pocket_r = (magnet_diameter + 0.4) / 2.0
    for x in (-d["spacing"] / 2.0, d["spacing"] / 2.0):
        cutter_height = d["pocket_depth"] + 0.6
        cutter_z = d["cap_top"] - d["pocket_depth"] / 2.0 + 0.3
        mast = mast.cut(g.cyl_z(pocket_r, cutter_height, (x, 0.0, cutter_z)))
    return mast, d

mc_wp, mc_info = make_mast_cap_v4(P0)
cq.exporters.export(mc_wp, str(V4_STL_DIR / "aida_diff_mast_cap_m15x3.stl"), tolerance=0.01, angularTolerance=0.1)

# ==============================================================================
# 3 & 4. mast_horn_coupler & mast_servo_shaft v4 (bold_opt + 45-deg teardrop pin holes)
#   CRITICAL: mast_horn_coupler is printed 180-deg X-inverted -> teardrop apex points -Z in CAD!
#   mast_servo_shaft is printed upright -> teardrop apexes point +Z in CAD!
# ==============================================================================
print("=== Building v4: mast_horn_coupler & mast_servo_shaft ===", flush=True)
PIN_Z = 19.75
SHAFT_BOTTOM = 16.70
COLLAR_TOP = 22.60
COLLAR_R = 7.2
P_mast = dataclasses.replace(P0, mast_coupler_pin_z=PIN_Z, mast_shaft_bottom_z=SHAFT_BOTTOM)

# Build coupler from scratch (same as make_mast_servo_coupler + bold_opt collar, but with -Z teardrop pin hole)
coupler_height = P_mast.mast_coupler_top_z - P_mast.mast_coupler_bottom_z
boss = g.cyl_z(P_mast.mast_coupler_radius, coupler_height, (0.0, 0.0, P_mast.mast_coupler_bottom_z + coupler_height / 2.0))
shaft_r = P_mast.mast_shaft_diameter / 2.0
transition_height = P_mast.mast_coupler_transition_top_z - P_mast.mast_coupler_top_z
transition = cq.Workplane(obj=cq.Solid.makeCone(P_mast.mast_coupler_radius, shaft_r, transition_height)).translate((0.0, 0.0, P_mast.mast_coupler_top_z))
z_at = 17.5 + (11.5 - COLLAR_R) / (11.5 - 4.95) * (20.85 - 17.5)
collar_start = z_at - 0.3
collar = cq.Workplane("XY").circle(COLLAR_R).extrude(COLLAR_TOP - collar_start).translate((0, 0, collar_start))
coupler = boss.union(transition).union(collar)

# Opposite flats
flat_half_width = P_mast.mast_coupler_flat_half_width
flat_cut_width = P_mast.mast_coupler_radius - flat_half_width + 0.2
for ysign in (-1, 1):
    coupler = coupler.cut(
        g.box(
            (P_mast.mast_coupler_radius * 2.0 + 2.0, flat_cut_width, COLLAR_TOP - P_mast.mast_coupler_bottom_z + 1.0),
            (0.0, ysign * (flat_half_width + flat_cut_width / 2.0), (P_mast.mast_coupler_bottom_z + COLLAR_TOP) / 2.0),
        )
    )
# Shaft socket
sock_r = (P_mast.mast_shaft_diameter + 0.2) / 2.0
coupler = coupler.cut(cq.Workplane("XY").circle(sock_r).extrude(COLLAR_TOP - SHAFT_BOTTOM + 1.0).translate((0, 0, SHAFT_BOTTOM)))
# Horn pocket
coupler = coupler.cut(
    g.cyl_z(
        P_mast.mast_coupler_horn_pocket_radius,
        P_mast.mast_coupler_horn_pocket_depth,
        (0.0, 0.0, P_mast.mast_coupler_bottom_z + P_mast.mast_coupler_horn_pocket_depth / 2.0 - 0.05),
    )
)
# Ø3.2 cross-pin hole with 45-deg teardrop pointing -Z (so when 180-deg X-inverted for printing, apex points +Z!)
coupler = coupler.cut(teardrop_x(1.6, P_mast.mast_coupler_radius * 2.0 + 4.0, (0.0, 0.0, PIN_Z), up_sign=-1.0))
# Lead-in chamfer on coupler top
coupler = coupler.faces(">Z").edges().chamfer(0.35)
cq.exporters.export(coupler, str(V4_STL_DIR / "aida_diff_mast_horn_coupler.stl"), tolerance=0.01, angularTolerance=0.1)

# Build shaft with +Z 45-deg teardrops on BOTH horizontal pin holes
shaft_height = P_mast.mast_shaft_top_z - SHAFT_BOTTOM
shaft = g.cyl_z(shaft_r, shaft_height, (0.0, 0.0, SHAFT_BOTTOM + shaft_height / 2.0))
shaft = shaft.cut(teardrop_x(1.6, 16.0, (0.0, 0.0, PIN_Z), up_sign=+1.0))
shaft = shaft.cut(teardrop_x(1.7, 16.0, (0.0, 0.0, P_mast.mast_crosspin_z), up_sign=+1.0))
shaft = shaft.faces("<Z").edges().chamfer(0.35)
cq.exporters.export(shaft, str(V4_STL_DIR / "aida_diff_mast_servo_shaft.stl"), tolerance=0.01, angularTolerance=0.1)

# ==============================================================================
# 5. head_core v4:
#   - camera_pod_radius: 6.5 -> 7.5 mm (corner wall 0.065 -> 1.065 mm)
#   - camera_pod_front_y: -26.0 -> -26.5 mm, camera_pod_depth: 12.0 -> 12.5 mm,
#     camera_face_y = camera_pod_front_y + 1.0 (= -25.5, exact same pocket pos, front wall 0.50 -> 1.00 mm!)
#   - microphone_duct_outer_radius: 2.6 -> 3.3 mm (wall 0.80 -> 1.50 mm, area 11.1 -> 24.0 mm2, +117%,
#     keeps 0.30 mm clearance to head_battery_breakout and >= 0.63 mm to cosmetic_rear!)
#   - Ø8.0 camera lens aperture -> 45-deg teardrop (+Z)
# ==============================================================================
print("=== Building v4: aida_head_core_m15x3 ===", flush=True)
h.P = dataclasses.replace(
    h.P,
    camera_pod_radius=7.5,
    camera_pod_front_y=-26.5,
    camera_pod_depth=12.5,
    microphone_duct_outer_radius=3.3,
)
# Build head_core using gen_v3 logic with front wall = 1.0 mm and teardrop camera aperture
def make_core_front_v4(magnet_diameter=15.0, magnet_thickness=3.0):
    P = h.P
    lower_base = h.cyl_z(P.base_radius, P.base_taper_start_z - P.base_bottom_z, (0, 0, (P.base_bottom_z + P.base_taper_start_z) / 2.0))
    upper_base = h.cone_z(P.base_radius, P.base_taper_top_radius, P.base_top_z - P.base_taper_start_z, P.base_taper_start_z)
    base = lower_base.union(upper_base)

    tray_h = P.tray_top_z - P.tray_bottom_z
    tray_center_y = (P.tray_front_y + P.tray_rear_y) / 2.0
    tray_center_z = (P.tray_bottom_z + P.tray_top_z) / 2.0
    tray = h.box((P.tray_width, P.tray_depth, tray_h), (0, tray_center_y, tray_center_z)).edges("|Y").fillet(2.5)

    camera_center_y = P.camera_pod_front_y + P.camera_pod_depth / 2.0
    camera_pod = h.cyl_y(P.camera_pod_radius, P.camera_pod_depth, (P.camera_center_x, camera_center_y, P.camera_center_z))

    bridge = h.box((30.0, 17.0, 8.0), (-1.0, -14.0, 8.0))
    camera_bridge = h.box((14.0, 12.0, 12.0), (15.0, -15.0, 24.0))
    core = h.union_all([base, tray, camera_pod, bridge, camera_bridge])

    core = h.cut_for_sphere(core, P.general_shell_clearance)
    mast = h.mast_dimensions(h.DRIVE, magnet_diameter, magnet_thickness)
    core, magnet_info = h.add_magnet_boss_and_pockets(core, magnet_diameter, magnet_thickness, mast["spacing"], use_boss=True)
    core, pad_positions = h.add_contact_pads(core)

    inner_w = P.tray_width - 2.0 * P.wall
    inner_front = P.tray_front_y + P.wall
    cavity_rear = P.tray_rear_y + 30.0
    cavity_depth = cavity_rear - inner_front
    cavity_y = (inner_front + cavity_rear) / 2.0
    cavity_bottom = P.tray_bottom_z + 1.4
    cavity_top = P.tray_top_z - P.wall
    cavity_h = cavity_top - cavity_bottom
    core = core.cut(h.box((inner_w, cavity_depth, cavity_h), (0, cavity_y, cavity_bottom + cavity_h / 2.0)))

    # v4: 1.0 mm front wall (camera_face_y = -25.5, exact same pocket position as v3!)
    camera_face_y = P.camera_pod_front_y + 1.0
    cam_pocket_depth = P.camera_module_depth + 0.8
    cam_pocket_center_y = camera_face_y + cam_pocket_depth / 2.0
    core = core.cut(h.box((P.camera_module_size + 0.7, cam_pocket_depth, P.camera_module_size + 0.7), (P.camera_center_x, cam_pocket_center_y, P.camera_center_z)))
    # v4: Ø8.0 camera lens aperture as 45-deg teardrop (+Z)
    core = core.cut(teardrop_y(4.0, 7.0, (P.camera_center_x, P.camera_pod_front_y + 1.5, P.camera_center_z), up_sign=+1.0))
    # FPC exit relief
    core = core.cut(h.box((5.5, cam_pocket_depth + 2.0, 8.0), (P.camera_center_x, cam_pocket_center_y + 0.8, P.camera_center_z - 6.0)))

    # v4: thicker microphone duct (outer_r = 3.3 mm, wall = 1.50 mm)
    mic = h.microphone_duct_dimensions()
    mic_center_z = (mic["bottom_z"] + mic["top_z"]) / 2.0
    mic_h = mic["height"]
    duct = h.cyl_z(P.microphone_duct_outer_radius, mic_h, (mic["center_x"], mic["center_y"], mic_center_z))
    duct = duct.cut(h.cyl_z(P.microphone_duct_inner_radius, mic_h + 0.4, (mic["center_x"], mic["center_y"], mic_center_z)))
    core = core.union(duct)
    core = core.cut(h.cyl_z(P.microphone_duct_inner_radius, mic_h + 0.8, (mic["center_x"], mic["center_y"], mic_center_z)))

    # Rear cover screw bosses (same as v3)
    for x in (-h.COVER_BOSS_X, h.COVER_BOSS_X):
        for z in (h.COVER_BOSS_Z_LOW, h.COVER_BOSS_Z_HIGH):
            boss = h.cyl_y(3.1, 5.8, (x, P.tray_rear_y - 4.7, z))
            core = core.union(boss)
            sx = 1.0 if x > 0 else -1.0
            web_x0, web_x1 = abs(x), 21.3
            web = h.box((web_x1 - web_x0, 5.8, 2.0 * h.WEB_HALF_Z), (sx * (web_x0 + web_x1) / 2.0, P.tray_rear_y - 4.7, z))
            core = core.union(web)
            if z == h.COVER_BOSS_Z_HIGH:
                vweb = h.box((2.0 * h.WEB_HALF_Z, 5.8, 31.5 - z), (x, P.tray_rear_y - 4.7, (z + 31.5) / 2.0))
                core = core.union(vweb)
            core = core.cut(h.cyl_y(P.screw_pilot_m2 / 2.0, 6.5, (x, P.tray_rear_y - 4.0, z)))

    # Four radial M2 pilot holes (same as v3)
    for angle in (45, 135, 225, 315):
        d_vec = np.array(h.radial_direction(angle), dtype=float)
        c0 = np.array(h.radial_point(P.base_radius - 3.2, angle, P.shell_screw_z), dtype=float)
        center = tuple(c0 + d_vec * 1.0)
        core = core.cut(h.cylinder_along_vector(P.screw_pilot_m2 / 2.0, 4.5, h.radial_direction(angle), center))

    # Reserve hollow dome volume (same as gen_v3)
    cosmetic_inner_radius = P.cosmetic_outer_radius - P.cosmetic_wall - P.core_cosmetic_clearance
    core = core.intersect(h.sphere(cosmetic_inner_radius, (0, 0, P.cosmetic_sphere_center_z)))
    return core

hc_wp = make_core_front_v4()
h.export_shape(hc_wp, "aida_head_core_m15x3", V4_STL_DIR)

# Copy 4 unchanged v3 STLs
UNCHANGED = [
    "aida_diff_lower_chassis.stl",
    "aida_head_core_rear_cover.stl",
    "aida_head_cosmetic_front.stl",
    "aida_head_cosmetic_rear.stl",
]
for fn in UNCHANGED:
    shutil.copy2(V3_STL_DIR / fn, V4_STL_DIR / fn)

# ==============================================================================
# Verification: Watertight/Manifold, Mass/CoM, Interferences, Clearances
# ==============================================================================
print("\n=== MANIFOLD & MASS CHECK (v3 vs v4) ===", flush=True)
ALL_PARTS = sorted([p.name for p in V4_STL_DIR.glob("*.stl")])
manifest_lines = []
stats = {}
for fn in ALL_PARTS:
    p4 = V4_STL_DIR / fn
    p3 = V3_STL_DIR / fn
    sha = hashlib.sha256(p4.read_bytes()).hexdigest()
    manifest_lines.append(f"{sha}  {fn}")
    m4 = trimesh.load(p4, force="mesh")
    m3 = trimesh.load(p3, force="mesh")
    bodies = len(m4.split(only_watertight=False))
    v3_cm3 = m3.volume / 1000.0
    v4_cm3 = m4.volume / 1000.0
    g3 = v3_cm3 * 1.24
    g4 = v4_cm3 * 1.24
    stats[fn[:-4]] = {
        "watertight": bool(m4.is_watertight),
        "winding": bool(m4.is_winding_consistent),
        "bodies": bodies,
        "vol_v3_mm3": round(float(m3.volume), 2),
        "vol_v4_mm3": round(float(m4.volume), 2),
        "mass_v3_g": round(g3, 3),
        "mass_v4_g": round(g4, 3),
        "delta_g": round(g4 - g3, 3),
        "com_v4": [round(float(x), 3) for x in m4.center_mass],
        "bounds_v4": [[round(float(x), 3) for x in row] for row in m4.bounds],
    }
    tag = "MOD" if fn not in UNCHANGED else "SAME"
    print(f"  [{tag:4s}] {fn[:-4]:30s} wt={m4.is_watertight} bodies={bodies} vol={m3.volume:.1f}->{m4.volume:.1f} mm3 ({g3:.2f}->{g4:.2f} g, {g4-g3:+.2f} g)")

(V4_STL_DIR / "MANIFEST_SHA256.txt").write_text("\n".join(manifest_lines) + "\n")

# Compute exact v4 Head Total Mass & CoM relative to sphere top (z=0 in head coords is sphere top!)
# v3 nominal head = 58.77 g, CoM = 12.58 mm above sphere top.
# Let's compute exact delta from v3 head_core -> v4 head_core:
hc3 = trimesh.load(V3_STL_DIR / "aida_head_core_m15x3.stl", force="mesh")
hc4 = trimesh.load(V4_STL_DIR / "aida_head_core_m15x3.stl", force="mesh")
m_hc3 = hc3.volume / 1000.0 * 1.24
m_hc4 = hc4.volume / 1000.0 * 1.24
z_hc3 = float(hc3.center_mass[2])
z_hc4 = float(hc4.center_mass[2])
# Exact update of total head (58.77 g @ 12.58 mm):
m_head_v3 = 58.77
z_head_v3 = 12.58
m_head_v4 = m_head_v3 - m_hc3 + m_hc4
z_head_v4 = (m_head_v3 * z_head_v3 - m_hc3 * z_hc3 + m_hc4 * z_hc4) / m_head_v4
print(f"\n=== HEAD MASS & CoM (solid PLA 1.24 g/cm3 delta) ===")
print(f"  head_core: {m_hc3:.3f} g (z={z_hc3:.3f} mm) -> {m_hc4:.3f} g (z={z_hc4:.3f} mm), delta={m_hc4-m_hc3:+.3f} g")
print(f"  HEAD TOTAL: {m_head_v3:.2f} g (CoM z={z_head_v3:.2f} mm) -> {m_head_v4:.2f} g (CoM z={z_head_v4:.2f} mm), delta={m_head_v4-m_head_v3:+.2f} g, dCoM={z_head_v4-z_head_v3:+.2f} mm")

# ==============================================================================
# Full Assembly Interference & Clearance Check
# ==============================================================================
print("\n=== FULL ASSEMBLY INTERFERENCE & CLEARANCE CHECK ===", flush=True)
def inter_vol(a, b):
    if not (a.bounds[0] <= b.bounds[1]).all() or not (b.bounds[0] <= a.bounds[1]).all():
        return 0.0
    try:
        r = trimesh.boolean.intersection([a, b], engine="manifold")
        return float(r.volume) if (r is not None and not r.is_empty) else 0.0
    except Exception as e:
        return -1.0

v4m = {fn[:-4]: trimesh.load(V4_STL_DIR / fn, force="mesh") for fn in ALL_PARTS}
body_names = ["aida_diff_lower_chassis", "aida_diff_upper_frame", "aida_diff_mast_cap_m15x3", "aida_diff_mast_servo_shaft", "aida_diff_mast_horn_coupler"]
head_names = ["aida_head_core_m15x3", "aida_head_core_rear_cover", "aida_head_cosmetic_front", "aida_head_cosmetic_rear"]

checks = {"printed_pairs": [], "head_refs": [], "body_refs": []}
for group_name, names in [("BODY", body_names), ("HEAD", head_names)]:
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            v = inter_vol(v4m[names[i]], v4m[names[j]])
            checks["printed_pairs"].append({"group": group_name, "a": names[i], "b": names[j], "vol_mm3": round(v, 4), "pass": 0.0 <= v < 0.5})
            if v > 0.01 or v < 0:
                print(f"  [PAIR {group_name}] {names[i]} vs {names[j]}: {v:.4f} mm3")
print("  Printed pairs checked:", len(checks["printed_pairs"]), "ALL PASS:", all(x["pass"] for x in checks["printed_pairs"]))

# Head reference hardware checks (from gen_v3.make_reference_meshes)
head_refs = h.make_reference_meshes()
for rname, rmesh in head_refs:
    if "sphere" in rname:
        continue
    v = inter_vol(v4m["aida_head_core_m15x3"], rmesh)
    ok = (0.0 <= v < 0.5)
    checks["head_refs"].append({"ref": rname, "vol_mm3": round(v, 4), "pass": ok})
    print(f"  [HEAD_REF] head_core vs {rname:32s}: {v:.4f} mm3 {'PASS' if ok else 'FAIL'}")

# Check microphone acoustic bore unblocked
mic = h.microphone_duct_dimensions()
mic_probe = trimesh.creation.cylinder(radius=h.P.microphone_duct_inner_radius - 0.05, height=mic["height"] + 0.2)
mic_probe.apply_translation((mic["center_x"], mic["center_y"], (mic["bottom_z"] + mic["top_z"]) / 2.0))
v_mic = inter_vol(v4m["aida_head_core_m15x3"], mic_probe)
print(f"  [MIC_BORE] blocked vol: {v_mic:.4f} mm3 {'PASS' if v_mic < 0.05 else 'FAIL'}")

# Body reference hardware checks (from /tmp/v3-fixes/refs/)
ref_dir = pathlib.Path("/tmp/v3-fixes/refs")
if ref_dir.exists():
    for rf in sorted(ref_dir.glob("reference_*.stl")):
        rname = rf.stem
        if "shell" in rname:
            continue
        rmesh = trimesh.load(rf, force="mesh")
        for bname in ["aida_diff_upper_frame", "aida_diff_mast_cap_m15x3", "aida_diff_mast_servo_shaft", "aida_diff_mast_horn_coupler"]:
            v = inter_vol(v4m[bname], rmesh)
            if v > 0.01 or v < 0:
                print(f"  [BODY_REF] {bname:30s} vs {rname:32s}: {v:.4f} mm3")
            checks["body_refs"].append({"part": bname, "ref": rname, "vol_mm3": round(v, 4)})

# Check mast_cap 3D radius vs inner sphere (72.5 mm) and axial gap to upper_frame
r_mc_max = float(np.linalg.norm(v4m["aida_diff_mast_cap_m15x3"].vertices, axis=1).max())
gap_mc_uf = float(v4m["aida_diff_mast_cap_m15x3"].bounds[0, 2] - v4m["aida_diff_upper_frame"].bounds[1, 2])
print(f"  [MAST_CAP] max 3D radius = {r_mc_max:.3f} mm (sphere inner 72.5 -> margin {72.5 - r_mc_max:.3f} mm), axial gap to upper_frame = {gap_mc_uf:.3f} mm")

# Check mast_cap bed contact area (at z=45.05)
sec_mc = v4m["aida_diff_mast_cap_m15x3"].section(plane_origin=[0,0,45.05], plane_normal=[0,0,1])
bed_area_mc = abs(sec_mc.to_2D()[0].area) if sec_mc is not None else 0.0
print(f"  [MAST_CAP] bed contact area at z+0.05 = {bed_area_mc:.1f} mm2 (v3 was 72.2 mm2)")

summary = {
    "stats": stats,
    "head_mass_v3_g": m_head_v3, "head_com_v3_mm": z_head_v3,
    "head_mass_v4_g": round(m_head_v4, 3), "head_com_v4_mm": round(z_head_v4, 3),
    "mast_cap_max_r_mm": round(r_mc_max, 3),
    "mast_cap_uf_gap_mm": round(gap_mc_uf, 3),
    "mast_cap_bed_area_mm2": round(bed_area_mc, 1),
    "mic_bore_blocked_mm3": round(v_mic, 4),
    "checks": checks,
}
(WORK_DIR / "v4_cad_summary.json").write_text(json.dumps(summary, indent=2))
print("\nDONE: v4_cad_summary.json written.")
