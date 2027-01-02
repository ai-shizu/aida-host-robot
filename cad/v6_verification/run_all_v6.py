#!/usr/bin/env python3
"""Run the complete v6 production verification gate.

Independent verifiers are executed concurrently because the hot paths are
CPU-bound single-process jobs and the verification host has many idle cores.
Every child still runs to completion; parallelism changes wall time, not the
acceptance criteria.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, as_completed, wait
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHON = ROOT / ".venv-cad" / "bin" / "python"
VERIFICATION = ROOT / "cad" / "v6_verification"
OUTPUT_PATH = VERIFICATION / "run_all_v6.json"
BAMBU = Path("/home/ubuntu/tools/bambu/squashfs-root/bin/bambu-studio")
MACHINE_PROFILE = Path("/home/ubuntu/tools/bambu/squashfs-root/resources/profiles/BBL/machine/Bambu Lab P1S 0.4 nozzle.json")

JOBS = {
    "verify_v6_head": [str(PYTHON), str(VERIFICATION / "verify_v6_head.py")],
    "compute_head_inertia": [str(PYTHON), str(VERIFICATION / "compute_head_inertia_v6.py")],
    "print_part_quality": [str(PYTHON), str(VERIFICATION / "print_part_quality_v6.py")],
    "verify_diff_drive": [str(PYTHON), str(VERIFICATION / "verify_diff_drive_v6.py")],
    "structural_fea_body": [str(PYTHON), str(VERIFICATION / "structural_fea_body_v6.py")],
    "slice_crosscheck": [
        str(PYTHON),
        str(VERIFICATION / "slice_v6_head.py"),
        "--bambu-studio",
        str(BAMBU),
        "--machine-profile",
        str(MACHINE_PROFILE),
        "--workdir",
        "/tmp/aida_v6_1_print_gate",
    ],
}


def run_job(name: str, command: list[str]):
    started = time.time()
    proc = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    return name, {
        "command": command,
        "returncode": proc.returncode,
        "pass": proc.returncode == 0,
        "runtime_seconds": round(time.time() - started, 5),
        "stdout_tail": proc.stdout[-4000:],
        "stderr_tail": proc.stderr[-4000:],
    }


def main() -> int:
    started = time.time()
    rows = {}
    # Regenerate every production STL/STEP and assembly validation artifact
    # before reading it.  Otherwise the gate can silently certify stale meshes.
    generation_commands = {
        "generate_head_parts": [str(PYTHON), str(ROOT / "cad" / "generate_head_parts.py")],
        "generate_diff_drive_unit": [str(PYTHON), str(ROOT / "cad" / "generate_diff_drive_unit.py")],
    }
    generation_pass = True
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = {pool.submit(run_job, name, command): name for name, command in generation_commands.items()}
        for future in as_completed(futures):
            name, row = future.result()
            rows[name] = row
            generation_pass &= row["pass"]
            print(f"{name}: rc={row['returncode']} runtime={row['runtime_seconds']}s", flush=True)
    if not generation_pass:
        for name in list(JOBS) + ["magnet_margin", "drop_fea_head"]:
            rows[name] = {"pass": False, "returncode": None, "skipped": "production CAD regeneration failed"}
    else:
        # compute_head_inertia cross-checks the freshly written v6_head_checks
        # JSON.  It must not race verify_v6_head and accidentally certify a
        # stale file from an earlier run.  Schedule by dependency rather than
        # wave: magnet/drop may start as soon as inertia exists, while slicing
        # and the independent structural checks are still using other cores.
        first_wave = {name: command for name, command in JOBS.items() if name != "compute_head_inertia"}
        with ThreadPoolExecutor(max_workers=len(JOBS) + 2) as pool:
            futures = {pool.submit(run_job, name, command): name for name, command in first_wave.items()}
            pending = set(futures)
            compute_submitted = False
            dependents_submitted = False
            while pending:
                done, pending = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    name = futures[future]
                    rows[name] = future.result()[1]
                    print(f"{name}: rc={rows[name]['returncode']} runtime={rows[name]['runtime_seconds']}s", flush=True)

                if not compute_submitted and "verify_v6_head" in rows:
                    compute_submitted = True
                    if rows["verify_v6_head"]["pass"]:
                        future = pool.submit(run_job, "compute_head_inertia", JOBS["compute_head_inertia"])
                        futures[future] = "compute_head_inertia"
                        pending.add(future)
                    else:
                        rows["compute_head_inertia"] = {"pass": False, "returncode": None, "skipped": "verify_v6_head failed"}

                if not dependents_submitted and "compute_head_inertia" in rows:
                    dependents_submitted = True
                    if rows["compute_head_inertia"]["pass"]:
                        for name, script in (("magnet_margin", "magnet_margin_v6.py"), ("drop_fea_head", "drop_fea_v6.py")):
                            future = pool.submit(run_job, name, [str(PYTHON), str(VERIFICATION / script)])
                            futures[future] = name
                            pending.add(future)
                    else:
                        for name in ("magnet_margin", "drop_fea_head"):
                            rows[name] = {"pass": False, "returncode": None, "skipped": "compute_head_inertia failed"}

        for name in ("magnet_margin", "drop_fea_head"):
            rows.setdefault(name, {"pass": False, "returncode": None, "skipped": "dependency scheduler did not start the job"})
    result = {
        "schema": "run_all_v6/v1",
        "generated_by": "cad/v6_verification/run_all_v6.py",
        "jobs": rows,
        "pass": all(row["pass"] for row in rows.values()),
        "runtime_seconds": round(time.time() - started, 5),
        "parallelism": {
            "generation_jobs": 2,
            "independent_jobs": len(JOBS) - 1,
            "head_check_dependent_jobs": 1,
            "dependent_jobs": 2,
            "note": "subprocess parallelism uses independent CPU cores; each verifier remains a complete uncached execution",
        },
    }
    ordered = dict(sorted(rows.items()))
    result["jobs"] = ordered
    OUTPUT_PATH.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"output": str(OUTPUT_PATH), "pass": result["pass"], "runtime_seconds": result["runtime_seconds"]}, indent=2))
    return 0 if result["pass"] else 2


if __name__ == "__main__":
    sys.exit(main())
