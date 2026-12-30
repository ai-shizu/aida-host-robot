"""Run #19 multi-seed orchestration, selection, and firmware promotion gate."""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MASSES = (46.16, 56.17, 58.77, 60.00, 64.00)


def finite(x):
    try:
        return math.isfinite(float(x))
    except (TypeError, ValueError):
        return False


def valid_suite(suite):
    if not suite or suite.get("smoke"):
        return False
    cases = suite.get("cases", [])
    if len(cases) != len(MASSES):
        return False
    for case, mass in zip(cases, MASSES):
        if abs(float(case.get("head_mass_g", -100)) - mass) > 0.005:
            return False
        for key in ("detachment_count", "scenario_count", "emergency_stop_detached_count",
                    "mean_stop_position_error_m", "mean_abs_heading_error_deg"):
            if not finite(case.get(key)):
                return False
    return True


def passes_targets(suite):
    if not valid_suite(suite):
        return False
    for c in suite["cases"]:
        if c["scenario_count"] != 14 or c["detachment_count"] != 0:
            return False
        if c["emergency_stop_detached_count"] != 0 or c.get("emergency_stop_count", 0) != 2:
            return False
    v3 = suite["cases"][2]
    return v3["mean_stop_position_error_m"] <= 0.15 and v3["mean_abs_heading_error_deg"] <= 30.0


def metrics(suite):
    cases = suite["cases"]
    return {
        "detach": sum(float(c["detachment_count"]) + float(c["emergency_stop_detached_count"]) for c in cases),
        "stop": sum(float(c["mean_stop_position_error_m"]) for c in cases) / len(cases),
        "heading": sum(float(c["mean_abs_heading_error_deg"]) for c in cases) / len(cases),
    }


def beats(candidate, baseline):
    """No more detachments overall, no worse mean stop or heading error, and strict improvement."""
    if not baseline or not baseline.get("cases") or baseline.get("smoke"):
        return False
    by_mass = {round(float(c["head_mass_g"]), 2): c for c in baseline["cases"]}
    common = []
    cand = []
    for c in candidate["cases"]:
        b = by_mass.get(round(float(c["head_mass_g"]), 2))
        if b is not None:
            common.append(b)
            cand.append(c)
    if not common:
        return False
    try:
        b, c = metrics({"cases": common}), metrics({"cases": cand})
    except (KeyError, TypeError, ValueError):
        return False
    if not all(finite(v) for v in list(b.values()) + list(c.values())):
        return False
    no_worse = all(c[k] <= b[k] for k in c)
    strict = any(c[k] < b[k] for k in c)
    return bool(no_worse and strict)


def selection_key(suite):
    cases = suite.get("cases", [])
    try:
        m = metrics(suite)
        if not cases or not all(finite(v) for v in m.values()):
            raise ValueError("invalid evaluation")
    except (KeyError, TypeError, ValueError):
        return (1, float("inf"), float("inf"))
    score = m["stop"] / 0.15 + m["heading"] / 30.0
    return (0 if passes_targets(suite) else 1, m["detach"], score)


def promotion_decision(candidate, run16, run18):
    result = {
        "targets_met": passes_targets(candidate),
        "beats_run16": bool(valid_suite(candidate) and beats(candidate, run16)),
        "beats_run18": bool(valid_suite(candidate) and valid_suite_any_full(run18) and beats(candidate, run18)),
    }
    result["eligible"] = all(result.values())
    return result


def valid_suite_any_full(suite):
    # Require Run #18 to cover every requested evaluation mass.
    if not suite or suite.get("smoke"):
        return False
    masses = {round(float(c.get("head_mass_g", -100)), 2) for c in suite.get("cases", [])}
    return all(round(m, 2) in masses for m in MASSES)


def gpu_memory():
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits"],
            text=True, timeout=10,
        )
        used, total = out.strip().splitlines()[0].split(",")
        return float(used), float(total)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def can_run_parallel(used, total, seeds):
    # Include a 25% growth margin and leave 1 GiB free.
    return used > 0 and used * seeds * 1.25 + 1024 <= total


def read_json(path):
    return json.loads(Path(path).read_text())


def write_json(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, allow_nan=True))


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--eval-only", action="store_true", help="evaluate existing seed checkpoints")
    args = parser.parse_args(argv)
    smoke = args.smoke
    os.chdir(ROOT)
    out = Path(os.environ.get("OUT_DIR", ROOT / "results/mjx_rl" / ("run19_smoke" if smoke else "run19"))).resolve()
    out.mkdir(parents=True, exist_ok=True)
    seeds = [int(s) for s in os.environ.get("SEEDS", "0,1,2").split(",")]
    if not seeds or len(set(seeds)) != len(seeds):
        raise ValueError("SEEDS must contain distinct integers")
    total_steps = int(os.environ.get("TOTAL_STEPS", "240000000"))
    per_seed = math.ceil(total_steps / len(seeds))
    started = time.time()
    deadline = started + float(os.environ.get("RUN19_TRAIN_HOURS", "11")) * 3600
    venv = Path(os.environ.get("VENV_DIR", ROOT / ".venv-rl-cloud")).absolute()
    py = str(venv / "bin/python")
    base_env = dict(os.environ)
    base_env.update({
        "RUN19": "1",
        "RUN19_TRAIN_ONLY": "1",
        "WARM_START_RUN16": "1",
        "HIDDEN_DIM": "256",
        "TOTAL_STEPS": str(per_seed),
        "VENV_DIR": str(venv),
        "XLA_PYTHON_CLIENT_PREALLOCATE": "false",
        "RUN19_DEADLINE_EPOCH": str(deadline),
    })
    workers = []

    def launch(seed):
        directory = out / f"seed_{seed}"
        directory.mkdir(parents=True, exist_ok=True)
        env = dict(base_env, SEED=str(seed), OUT_DIR=str(directory), OUT_DIR_SMOKE=str(directory),
                   RUN19_DEADLINE_FILE=str(directory / "deadline.txt"))
        log = (directory / "worker.log").open("w")
        cmd = ["bash", str(ROOT / "scripts/run_mjx_rl_cloud.sh")]
        if smoke:
            cmd.append("--smoke")
        proc = subprocess.Popen(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
        worker = (seed, proc, log)
        workers.append(worker)
        print(json.dumps({"event": "seed_started", "seed": seed, "pid": proc.pid}), flush=True)
        return worker

    def finish(worker):
        seed, proc, log = worker
        code = proc.wait()
        log.close()
        print(json.dumps({"event": "seed_finished", "seed": seed, "returncode": code}), flush=True)
        if code:
            tail = (out / f"seed_{seed}" / "worker.log").read_text(errors="replace")[-6000:]
            raise RuntimeError(f"seed {seed} failed with exit code {code}\n{tail}")

    mode = "sequential"
    if args.eval_only:
        # Re-evaluate existing seed checkpoints without retraining.
        mode = os.environ.get("RUN19_EVAL_MODE", "parallel")
        for seed in seeds:
            checkpoint = out / f"seed_{seed}" / "train/checkpoint.pkl"
            if not checkpoint.exists():
                raise FileNotFoundError(f"--eval-only needs {checkpoint}")
            workers.append((seed, None, None))
    else:
        try:
            first = launch(seeds[0])
            if not smoke and len(seeds) > 1 and os.environ.get("RUN19_PARALLEL", "auto") != "0":
                log_path = out / f"seed_{seeds[0]}" / "train.log"
                while first[1].poll() is None:
                    text = log_path.read_text(errors="replace") if log_path.exists() else ""
                    # Measure after the second update, when PPO has compiled.
                    if text.count('"event": "update"') >= 2:
                        memory = gpu_memory()
                        if memory and can_run_parallel(memory[0], memory[1], len(seeds)):
                            mode = "parallel"
                        print(json.dumps({"event": "gpu_memory_check", "memory_mib": memory, "mode": mode}), flush=True)
                        break
                    time.sleep(5)
            if mode == "sequential" and not smoke:
                (out / f"seed_{seeds[0]}" / "deadline.txt").write_text(
                    str(started + (deadline - started) / len(seeds))
                )
            if mode == "parallel":
                rest = [launch(seed) for seed in seeds[1:]]
                errors = []
                for worker in [first] + rest:
                    try:
                        finish(worker)
                    except RuntimeError as exc:
                        errors.append(str(exc))
                if errors:
                    raise RuntimeError("\n".join(errors))
            else:
                finish(first)
                for seed in seeds[1:]:
                    if not smoke and time.time() >= deadline:
                        print(json.dumps({"event": "seed_skipped_deadline", "seed": seed}), flush=True)
                        continue
                    index = seeds.index(seed)
                    remaining = len(seeds) - index
                    directory = out / f"seed_{seed}"
                    directory.mkdir(parents=True, exist_ok=True)
                    now = time.time()
                    (directory / "deadline.txt").write_text(str(now + max(0.0, deadline - now) / remaining))
                    finish(launch(seed))
        finally:
            for _, proc, log in workers:
                if proc.poll() is None:
                    proc.terminate()
                    proc.wait()
                if not log.closed:
                    log.close()

    eval_env = dict(os.environ)
    # Evaluations run concurrently on one GPU, so they must not preallocate its memory.
    eval_env.setdefault("XLA_PYTHON_CLIENT_PREALLOCATE", "false")
    if smoke:
        eval_env["JAX_PLATFORMS"] = "cpu"

    def run(*cmd):
        subprocess.run([py, "-m", *map(str, cmd)], check=True, env=eval_env)

    results = {}
    baseline_dir = out / "run16_baseline"
    run("simulation.rl.warmstart_run16", "--output", baseline_dir / "checkpoint.pkl", "--seed", 0)
    jobs = [
        (out / f"seed_{seed}" / "train/checkpoint.pkl", out / f"seed_{seed}" / "eval_head_mass")
        for seed, _, _ in workers
    ]
    jobs.append((baseline_dir / "checkpoint.pkl", baseline_dir / "eval_head_mass"))

    def evaluate_job(job):
        checkpoint, directory = job
        run("simulation.rl.evaluate", "--checkpoint", checkpoint, "--seed", 0,
            "--head-mass-suite", "--output", directory,
            *(["--smoke"] if smoke else []))
        return read_json(directory / "head_mass_suite.json")

    from concurrent.futures import ThreadPoolExecutor
    workers_count = len(jobs) if (mode == "parallel" or smoke) else 2
    with ThreadPoolExecutor(max_workers=workers_count) as pool:
        evaluated = list(pool.map(evaluate_job, jobs))
    for (seed, _, _), result in zip(workers, evaluated):
        results[seed] = result
    baseline = evaluated[-1]
    best = min(results, key=lambda s: selection_key(results[s]))
    selected = out / f"seed_{best}"

    run("simulation.rl.evaluate", "--checkpoint", selected / "train/checkpoint.pkl", "--seed", 0,
        "--head-mass-suite", "--advanced-dr", "--output", out / "stress_eval",
        *(["--smoke"] if smoke else []))
    stress = read_json(out / "stress_eval/head_mass_suite.json")
    run("simulation.rl.export_cpp", "--checkpoint", selected / "train/checkpoint.pkl",
        "--output", out / "selected_export")

    run18 = None
    run18_path = os.environ.get("RUN18_SUITE")
    if run18_path:
        run18 = read_json(run18_path)
    decision = promotion_decision(results[best], baseline, run18)
    selection = {
        "best_seed": best,
        "mode": mode,
        "wall_seconds": time.time() - started,
        "requested_total_steps": total_steps,
        "decision_at_training_end": decision,
        "selected_checkpoint": str(selected / "train/checkpoint.pkl"),
    }
    write_json(out / "selection.json", selection)

    lines = [
        "# MJX RL Run #19 advanced report", "",
        f"- smoke: {smoke}",
        f"- execution: {mode}",
        f"- selected seed: {best}",
        f"- wall seconds: {selection['wall_seconds']:.1f}",
        "- Firmware was not changed by this training runner.", "",
        "| policy | mass g | detached | e-stop detached | stop error m | heading deg |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    suites = [("Run #16", baseline)] + [(f"Run #19 seed {s}", r) for s, r in results.items()] + [("selected, stress DR", stress)]
    for name, suite in suites:
        for c in suite["cases"]:
            lines.append(
                f"| {name} | {c['head_mass_g']:.2f} | {c['detachment_count']}/{c['scenario_count']} | "
                f"{c['emergency_stop_detached_count']} | {c['mean_stop_position_error_m']:.3f} | "
                f"{c['mean_abs_heading_error_deg']:.1f} |"
            )
    lines += ["", "## Completed training", ""]
    for seed in results:
        summary = read_json(out / f"seed_{seed}" / "train/training_summary.json")
        lines.append(f"- seed {seed}: {summary['metadata']['total_env_steps']} steps; timing {json.dumps(summary['timing'])}")
    report = "\n".join(lines) + "\n"
    (out / "summary.md").write_text(report)
    if not smoke:
        report_out = Path(os.environ.get("REPORT_OUT", "docs/rl-cloud-report-2026-12-29-run19-advanced.md"))
        report_out.parent.mkdir(parents=True, exist_ok=True)
        report_out.write_text(report)
    print(report, flush=True)
    print(f"AIDA_MJX_RL_CLOUD_OK output={out}", flush=True)
    return 0


def promote(argv=None):
    parser = argparse.ArgumentParser(description="Check Run #19 promotion gate; copies firmware only with --apply.")
    parser.add_argument("--out", required=True)
    parser.add_argument("--run18-suite", default=None)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    out = Path(args.out)
    selection = read_json(out / "selection.json")
    best = selection["best_seed"]
    candidate = read_json(out / f"seed_{best}" / "eval_head_mass/head_mass_suite.json")
    run16 = read_json(ROOT / "docs/rl-cloud-report-2026-12-29-run16-pla-fast-reach/head_mass_suite.json")
    fresh16 = read_json(out / "run16_baseline/eval_head_mass/head_mass_suite.json")
    run18 = read_json(args.run18_suite) if args.run18_suite else None
    recorded = promotion_decision(candidate, run16, run18)
    fresh = promotion_decision(candidate, fresh16, run18)
    eligible = recorded["eligible"] and fresh["eligible"]
    result = {"recorded_run16": recorded, "fresh_run16": fresh, "eligible": eligible, "applied": False}
    if eligible and args.apply:
        shutil.copyfile(out / "selected_export/aida_policy.hpp", ROOT / "firmware/body/rl_policy/aida_policy.hpp")
        result["applied"] = True
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "promote":
        raise SystemExit(promote(sys.argv[2:]))
    raise SystemExit(main())
