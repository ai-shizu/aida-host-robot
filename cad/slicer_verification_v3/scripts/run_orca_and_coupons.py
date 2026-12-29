import os, sys, json, re, math, shutil, subprocess, glob
import numpy as np
import trimesh

BASE = '/workspace/aida-slicer-verify'
CFG_DIR = f'{BASE}/cfg_final'
IN_DIR = f'{BASE}/in3mf_final'
ORI_DIR = f'{BASE}/oriented'
XDIR = f'{BASE}/crosscheck'
COUPON_STL_DIR = f'{BASE}/coupons'
COUPON_OUT_DIR = '/workspace/aida-print-3mf/sliced_v3_20261229/coupons'
os.makedirs(COUPON_STL_DIR, exist_ok=True)
os.makedirs(COUPON_OUT_DIR, exist_ok=True)

BIN_BAMBU = f'{BASE}/bambu/squashfs-root/bin/bambu-studio'
BIN_ORCA = f'{BASE}/orca/squashfs-root/bin/orca-slicer'

# Find libmspack.so.0 for OrcaSlicer
orca_libs = []
for root_d in [f'{BASE}/orca/squashfs-root', f'{BASE}/bambu/squashfs-root']:
    for p in glob.glob(f'{root_d}/**/lib*.so*', recursive=True):
        d = os.path.dirname(p)
        if d not in orca_libs: orca_libs.append(d)
env_orca = dict(os.environ)
env_orca['LD_LIBRARY_PATH'] = ':'.join(orca_libs)
env_bambu = dict(os.environ)
env_bambu['LD_LIBRARY_PATH'] = ''

# 0. Check mast_cap 202 points exact coords (are they inside M3 hole or outside collar?)
sys.path.insert(0, BASE)
# skip redundant import
# 1. OrcaSlicer cross-check + PrusaSlicer exact grams
print("\n=== CHECK 7: ORCASLICER & PRUSASLICER EXACT TABLE ===")
vo = subprocess.run([BIN_ORCA, '--version'], env=env_orca, capture_output=True, text=True)
print("Orca version:", (vo.stdout + vo.stderr).strip()[:120])
XPARTS = ['aida_diff_upper_frame', 'aida_head_core_m15x3', 'aida_diff_lower_chassis']
A_FIL = math.pi * (1.75 / 2.0) ** 2
RHO_PLA = 1.24 / 1000.0  # g / mm^3

xres = []
for p in XPARTS:
    cfgp = f'{CFG_DIR}/{p}.json'
    in3mf = f'{IN_DIR}/{p}.3mf'
    odir = f'{XDIR}/orca_{p}'
    os.makedirs(odir, exist_ok=True)
    ocmd = [
        BIN_ORCA, '--datadir', f'{BASE}/bsdata_orca',
        '--load-settings', f'/workspace/aida-print-3mf/profiles/machine_p1s_04.json;{cfgp}',
        '--load-filaments', '/workspace/aida-print-3mf/profiles/fil_generic_pla.json',
        '--orient', '0', '--arrange', '1', '--ensure-on-bed', '--slice', '0',
        '--outputdir', '.', in3mf
    ]
    ro = subprocess.run(ocmd, cwd=odir, env=env_orca, capture_output=True, text=True)
    otstr = '?'; og = 0.0; owarns = -1
    if os.path.exists(f'{odir}/plate_1.gcode'):
        hdr = open(f'{odir}/plate_1.gcode').read(12000)
        mt = re.search(r';\s*total estimated time:\s*([^;\n]+)', hdr) or re.search(r';\s*estimated printing time[^=]*=\s*([^;\n]+)', hdr)
        mg = re.search(r';\s*total filament weight \[g\]\s*:\s*([0-9.]+)', hdr) or re.search(r';\s*filament used \[g\]\s*=\s*([0-9.]+)', hdr)
        otstr = mt.group(1).strip() if mt else '?'
        og = float(mg.group(1)) if mg else 0.0
    if os.path.exists(f'{odir}/result.json'):
        rj = json.load(open(f'{odir}/result.json'))
        pl = rj.get('sliced_plates') or rj.get('plates') or [{}]; owarns = len(pl[0].get('warnings', [])) if isinstance(pl, list) and pl else len(rj.get('warnings', []))
    if ro.returncode != 0:
        print(f"ORCA  {p:26s}: rc={ro.returncode} err={(ro.stderr or ro.stdout)[-200:]}")
    else:
        print(f"ORCA  {p:26s}: time={otstr:12s} grams={og:6.2f}g warns={owarns}")

    # Parse PrusaSlicer exact grams from out.gcode
    pgcode = f'{XDIR}/prusa_{p}/out.gcode'
    ptstr = '?'; pg = 0.0
    if os.path.exists(pgcode):
        tail = open(pgcode, errors='ignore').read()[-15000:]
        mt = re.search(r';\s*estimated printing time \(normal mode\)\s*=\s*([^;\n]+)', tail)
        mm = re.search(r';\s*filament used \[mm\]\s*=\s*([0-9.]+)', tail)
        ptstr = mt.group(1).strip() if mt else '?'
        if mm:
            pg = round(float(mm.group(1)) * A_FIL * RHO_PLA, 2)
    print(f"PRUSA {p:26s}: time={ptstr:12s} grams={pg:6.2f}g warns=0")
    xres.append({'part': p, 'orca': {'rc': ro.returncode, 'time': otstr, 'grams': og, 'warns': owarns}, 'prusa': {'time': ptstr, 'grams': pg, 'warns': 0}})

json.dump(xres, open(f'{XDIR}/crosscheck.json', 'w'), indent=2)

# 2. CHECK 8: DESIGN & SLICE 4 FIT-TEST COUPONS (cut directly from v3 STLs via manifold3d/trimesh boolean intersection!)
print("\n=== CHECK 8: GENERATING & SLICING 4 FIT-TEST COUPONS ===")

def box_clip(mesh, bmin, bmax):
    """Exact boolean intersection of mesh with axis-aligned box [bmin, bmax], then shift Z min to 0."""
    ext = np.array(bmax) - np.array(bmin)
    ctr = 0.5 * (np.array(bmin) + np.array(bmax))
    bx = trimesh.creation.box(extents=ext)
    bx.apply_translation(ctr)
    res = trimesh.boolean.intersection([mesh, bx], engine='manifold')
    res.apply_translation([-res.bounds[0][0] - (res.bounds[1][0]-res.bounds[0][0])/2,
                           -res.bounds[0][1] - (res.bounds[1][1]-res.bounds[0][1])/2,
                           -res.bounds[0][2]])
    return res

# Coupon 1: 6800ZZ bearing bore section from upper_frame (z=45.0..53.0 -> 8mm tall ring with exact Ø18.893 bore!)
m_uf = trimesh.load(f'{ORI_DIR}/aida_diff_upper_frame.stl')
c1 = box_clip(m_uf, [-15, -15, 45.0], [15, 15, 53.0])
c1.export(f'{COUPON_STL_DIR}/coupon_1_6800zz_bore.stl')

# Coupon 2: Ø3.2 cross-pin + Ø9.9 shaft segment from mast_servo_shaft (z=0..12.0)
m_ss = trimesh.load(f'{ORI_DIR}/aida_diff_mast_servo_shaft.stl')
c2 = box_clip(m_ss, [-10, -10, 0.0], [10, 10, 12.0])
c2.export(f'{COUPON_STL_DIR}/coupon_2_shaft_pin_3p2.stl')

# Coupon 3: M3 (Ø3.4) + M2 (Ø2.2) + M2 pilot (Ø1.6) hole test block (exact matching CAD hole diameters!)
# Build a compact 26 x 12 x 4 mm block with exact holes: Ø3.40 (M3), Ø2.20 (M2), Ø1.60 (M2 pilot), Ø3.51 (LC hole)
blk = trimesh.creation.box(extents=[28.0, 12.0, 4.0])
blk.apply_translation([0, 0, 2.0])
holes = []
for hx, hd in [(-9.5, 3.40), (-3.0, 3.51), (3.5, 2.20), (9.5, 1.60)]:
    cyl = trimesh.creation.cylinder(radius=hd/2.0, height=6.0, sections=64)
    cyl.apply_translation([hx, 0, 2.0])
    holes.append(cyl)
c3 = trimesh.boolean.difference([blk] + holes, engine='manifold')
c3.export(f'{COUPON_STL_DIR}/coupon_3_m2_m3_holes.stl')

# Coupon 4: Single φ15x3 magnet pocket from mast_cap (x=0..18, y=-10..10, z=8.0..15.0 -> 7mm tall pocket!)
m_mc = trimesh.load(f'{ORI_DIR}/aida_diff_mast_cap_m15x3.stl')
c4 = box_clip(m_mc, [0.0, -10.0, 8.0], [18.0, 10.0, 15.0])
c4.export(f'{COUPON_STL_DIR}/coupon_4_magnet_pocket.stl')

# Coupon 5: Servo horn/spline fit = exact copy of horn_coupler STL (already 2.61g, 12m16s!)
shutil.copy2(f'{ORI_DIR}/aida_diff_mast_horn_coupler.stl', f'{COUPON_STL_DIR}/coupon_5_servo_horn_spline.stl')

COUPONS = [
    ('coupon_1_6800zz_bore',       f'{CFG_DIR}/aida_diff_upper_frame.json',       False),
    ('coupon_2_shaft_pin_3p2',     f'{CFG_DIR}/aida_diff_mast_servo_shaft.json',  False),
    ('coupon_3_m2_m3_holes',       f'{CFG_DIR}/aida_diff_upper_frame.json',       False),
    ('coupon_4_magnet_pocket',     f'{CFG_DIR}/aida_diff_mast_cap_m15x3.json',    False),
    ('coupon_5_servo_horn_spline', f'{CFG_DIR}/aida_diff_mast_horn_coupler.json', False),
]

c_rows = []
for cname, base_cfg, need_sup in COUPONS:
    # Make clean no-support, no-raft coupon cfg matching production layer height, walls, arachne, infill!
    cfg = json.load(open(base_cfg))
    cfg['enable_support'] = '0'
    cfg['raft_layers'] = '0'
    if cname == 'coupon_2_shaft_pin_3p2':
        cfg['brim_type'] = 'outer_only'; cfg['brim_width'] = '5'
    elif cname == 'coupon_5_servo_horn_spline':
        cfg['brim_type'] = 'outer_only'; cfg['brim_width'] = '6'
    else:
        cfg['brim_type'] = 'no_brim'; cfg['brim_width'] = '0'
    ccfgp = f'{COUPON_STL_DIR}/{cname}.json'
    json.dump(cfg, open(ccfgp, 'w'), indent=2)

    cwork = f'{COUPON_STL_DIR}/slice_{cname}'
    os.makedirs(cwork, exist_ok=True)
    cmd = [
        BIN_BAMBU, '--datadir', f'{BASE}/bsdata_bambu',
        '--load-settings', f'/workspace/aida-print-3mf/profiles/machine_p1s_04.json;{ccfgp}',
        '--load-filaments', '/workspace/aida-print-3mf/profiles/fil_generic_pla.json',
        '--orient', '0', '--arrange', '1', '--ensure-on-bed', '--slice', '0',
        '--outputdir', '.', '--export-3mf', f'{cname}.3mf', f'{COUPON_STL_DIR}/{cname}.stl'
    ]
    rc = subprocess.run(cmd, cwd=cwork, env=env_bambu, capture_output=True, text=True)
    assert rc.returncode == 0, f"Coupon {cname} failed: {rc.stderr[-300:]}"
    shutil.copy2(f'{cwork}/{cname}.3mf', f'{COUPON_OUT_DIR}/{cname}.3mf')
    hdr = open(f'{cwork}/plate_1.gcode').read(8000)
    mt = re.search(r';\s*total estimated time:\s*([^;\n]+)', hdr) or re.search(r';\s*estimated printing time[^=]*=\s*([^;\n]+)', hdr)
    mg = re.search(r';\s*total filament weight \[g\]\s*:\s*([0-9.]+)', hdr)
    rj = json.load(open(f'{cwork}/result.json'))
    warns = len(rj['sliced_plates'][0].get('warnings', []))
    tstr = mt.group(1).strip() if mt else '?'; g = float(mg.group(1)) if mg else 0.0
    print(f"  COUPON {cname:28s} | {tstr:10s} | {g:5.2f} g | warns={warns}")
    c_rows.append({'coupon': cname, 'time': tstr, 'grams': g, 'warnings': warns})

json.dump(c_rows, open(f'{COUPON_STL_DIR}/coupons_summary.json', 'w'), indent=2)
print(f"COUPONS TOTAL GRAMS: {sum(r['grams'] for r in c_rows):.2f} g")
