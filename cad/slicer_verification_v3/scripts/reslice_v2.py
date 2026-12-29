import os, sys, json, re, math, shutil, subprocess, zipfile
import numpy as np
import trimesh

BASE = '/workspace/aida-slicer-verify'
BLK_DIR = f'{BASE}/blk_final'
IN_DIR = f'{BASE}/in3mf_final'
OUT_DIR = f'{BASE}/run_final'
CFG_DIR = f'{BASE}/cfg_final'
ORI_DIR = f'{BASE}/oriented'
EXPORT_DIR = '/workspace/aida-print-3mf/sliced_v3_20261229'

PY = '/workspace/aida-venvs/cadopt/bin/python'
BIN = '/workspace/aida-slicer-verify/bambu/squashfs-root/bin/bambu-studio'
env_py = dict(os.environ); env_py['LD_LIBRARY_PATH'] = '/workspace/ros-hw/env/lib'
env_bs = dict(os.environ); env_bs['LD_LIBRARY_PATH'] = ''

# 1. Update configs
CFG_UPDATES = {
    'aida_diff_mast_cap_m15x3': {
        'enable_support': '1',
        'support_type': 'tree(auto)',
        'support_on_build_plate_only': '1',
        'raft_layers': '2',
        'brim_type': 'no_brim',
        'brim_width': '0',
    },
    'aida_head_core_m15x3': {
        'wall_generator': 'arachne',
    },
    'aida_diff_upper_frame': {
        'wall_generator': 'arachne',
    },
    'aida_diff_lower_chassis': {
        'wall_generator': 'arachne',
    },
    'aida_head_cosmetic_front': {
        'seam_position': 'back',
    },
    'aida_head_cosmetic_rear': {
        'seam_position': 'back',
    },
}

# Tighten head_core magnet pocket wall blockers (r0=2.5 -> 3.0? keep r<3.0 center supported, block r 3.0..9.5, z 0.0..9.5)
blk_core = json.load(open(f'{BLK_DIR}/aida_head_core_m15x3.json'))
for b in blk_core:
    if b['label'] in ('blk_mag_L', 'blk_mag_R'):
        b['r0'] = 2.8
        b['r1'] = 9.5
        b['z0'] = 0.0
        b['z1'] = 9.5
json.dump(blk_core, open(f'{BLK_DIR}/aida_head_core_m15x3.json', 'w'), indent=2)

# Re-slice updated parts
for part, upd in CFG_UPDATES.items():
    cfgp = f'{CFG_DIR}/{part}.json'
    d = json.load(open(cfgp))
    d.update(upd)
    json.dump(d, open(cfgp, 'w'), indent=2)

    # Also update project_settings.config (which mk3mf embeds)
    ps_dst = f'{CFG_DIR}/{part}_project_settings.config'
    if os.path.exists(ps_dst):
        ps = json.load(open(ps_dst))
        ps.update(upd)
        json.dump(ps, open(ps_dst, 'w'), indent=2)

    blkp = f'{BLK_DIR}/{part}.json'
    in3mf = f'{IN_DIR}/{part}.3mf'
    r1 = subprocess.run([PY, f'{BASE}/mk3mf.py', part, in3mf, blkp, ps_dst], env=env_py, capture_output=True, text=True)
    assert r1.returncode == 0, f"mk3mf failed {part}: {r1.stderr}"

    pout = f'{OUT_DIR}/{part}'
    cmd = [
        BIN, '--datadir', f'{BASE}/bsdata_bambu',
        '--load-settings', f'/workspace/aida-print-3mf/profiles/machine_p1s_04.json;{cfgp}',
        '--load-filaments', '/workspace/aida-print-3mf/profiles/fil_generic_pla.json',
        '--orient', '0', '--arrange', '1', '--ensure-on-bed', '--slice', '0',
        '--outputdir', '.', '--export-3mf', f'{part}.3mf', in3mf
    ]
    r2 = subprocess.run(cmd, cwd=pout, env=env_bs, capture_output=True, text=True)
    open(f'{pout}/log.txt', 'w').write(r2.stdout + '\n' + r2.stderr)
    assert r2.returncode == 0, f"bambu failed {part}: {r2.stderr[-400:]}"
    shutil.copy2(f'{pout}/{part}.3mf', f'{EXPORT_DIR}/{part}.3mf')
    resj = json.load(open(f'{pout}/result.json'))
    warns = resj['sliced_plates'][0].get('warnings', [])
    print(f"RE-SLICED {part:28s}: warns={len(warns)} {warns}")

# Parse time & grams for all 9 parts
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

def parse_time_s(s):
    tot = 0
    for val, unit in re.findall(r'(\d+)([dhms])', s):
        tot += int(val) * {'d':86400,'h':3600,'m':60,'s':1}[unit]
    return tot

print("\n=== UPDATED TIME & GRAMS TABLE ===")
tot_s = 0; tot_g = 0.0; rows = []
for p in PARTS:
    hdr = open(f'{OUT_DIR}/{p}/plate_1.gcode').read(8000)
    mt = re.search(r';\s*total estimated time:\s*([^;\n]+)', hdr) or re.search(r';\s*estimated printing time[^=]*=\s*([^;\n]+)', hdr)
    mg = re.search(r';\s*total filament weight \[g\]\s*:\s*([0-9.]+)', hdr)
    tstr = mt.group(1).strip() if mt else '?'
    ts = parse_time_s(tstr) if mt else 0
    g = float(mg.group(1)) if mg else 0.0
    resj = json.load(open(f'{OUT_DIR}/{p}/result.json'))
    warns = len(resj['sliced_plates'][0].get('warnings', []))
    tot_s += ts; tot_g += g
    rows.append({'part': p, 'time_str': tstr, 'time_s': ts, 'grams': g, 'warnings': warns})
    print(f"  {p:30s} | {tstr:12s} ({ts:5d}s) | {g:6.2f} g | warns={warns}")
print(f"  {'TOTAL':30s} | {tot_s//3600}h {(tot_s%3600)//60}m {tot_s%60}s ({tot_s:5d}s) | {tot_g:6.2f} g")
json.dump(rows, open(f'{OUT_DIR}/time_grams.json', 'w'), indent=2)
