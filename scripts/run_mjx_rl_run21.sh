#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${OUT_DIR:-$ROOT_DIR/results/mjx_rl/run21}"
SMOKE="${SMOKE:-0}"
SEED="${SEED:-0}"
RUN_SCRATCH="${RUN_SCRATCH:-1}"
TOTAL_STEPS="${TOTAL_STEPS:-20000000}"
WARM_BUDGET_HOURS="${WARM_BUDGET_HOURS:-2.0}"
SCRATCH_BUDGET_HOURS="${SCRATCH_BUDGET_HOURS:-1.7}"
EVAL_INTERVAL="${EVAL_INTERVAL:-100}"
REPORT_OUT="${REPORT_OUT:-}"

if [[ -n "${PY:-}" ]]; then
  PY="$PY"
elif [[ -x /workspace/aida-mjx-rl/.venv/bin/python ]]; then
  PY=/workspace/aida-mjx-rl/.venv/bin/python
elif [[ -x "$ROOT_DIR/.venv/bin/python" ]]; then
  PY="$ROOT_DIR/.venv/bin/python"
else
  PY="$(command -v python3)"
fi

mkdir -p "$OUT_DIR/warm_seed${SEED}"
cd "$ROOT_DIR"

echo "=== AIDA MJX RL Run #21 ==="
echo "ROOT_DIR=$ROOT_DIR OUT_DIR=$OUT_DIR SMOKE=$SMOKE SEED=$SEED RUN_SCRATCH=$RUN_SCRATCH PY=$PY"
"$PY" -c "import jax; print('JAX:', jax.__version__, 'devices:', jax.devices())"

SMOKE_FLAGS=()
if [[ "$SMOKE" == "1" ]]; then
  SMOKE_FLAGS=(--smoke)
fi

echo "--- Phase 1: Warm-start seed $SEED (budget ${WARM_BUDGET_HOURS}h) ---"
"$PY" -m simulation.rl.run21 "${SMOKE_FLAGS[@]}" \
  --output "$OUT_DIR/warm_seed${SEED}" \
  --seed "$SEED" \
  --total-steps "$TOTAL_STEPS" \
  --eval-interval "$EVAL_INTERVAL" \
  --time-budget-hours "$WARM_BUDGET_HOURS" | tee "$OUT_DIR/warm_seed${SEED}/train.log"

BASELINE_JSON="$OUT_DIR/warm_seed${SEED}/run16_baseline/eval_head_mass/head_mass_suite.json"

if [[ "$RUN_SCRATCH" == "1" ]]; then
  SCRATCH_SEED=$((SEED + 1))
  mkdir -p "$OUT_DIR/scratch_seed${SCRATCH_SEED}"
  echo "--- Phase 2: From-scratch seed $SCRATCH_SEED (budget ${SCRATCH_BUDGET_HOURS}h) ---"
  "$PY" -m simulation.rl.run21 "${SMOKE_FLAGS[@]}" \
    --from-scratch \
    --output "$OUT_DIR/scratch_seed${SCRATCH_SEED}" \
    --seed "$SCRATCH_SEED" \
    --total-steps "$TOTAL_STEPS" \
    --eval-interval "$EVAL_INTERVAL" \
    --time-budget-hours "$SCRATCH_BUDGET_HOURS" \
    --baseline-suite "$BASELINE_JSON" | tee "$OUT_DIR/scratch_seed${SCRATCH_SEED}/train.log"
fi

# Pick best overall candidate across warm-start and from-scratch runs and export .hpp/.npz
OUT_DIR="$OUT_DIR" SMOKE="$SMOKE" REPORT_OUT="$REPORT_OUT" SEED="$SEED" RUN_SCRATCH="$RUN_SCRATCH" "$PY" - <<'PYSELECT'
import json, os, shutil, subprocess, sys
from pathlib import Path
from simulation.rl.run21 import gate_report_run21, suite_score_run21

out = Path(os.environ["OUT_DIR"])
smoke = os.environ["SMOKE"] == "1"
seed = int(os.environ["SEED"])
run_scratch = os.environ["RUN_SCRATCH"] == "1"

runs = [("warm", out / f"warm_seed{seed}")]
if run_scratch:
    runs.append(("scratch", out / f"scratch_seed{seed + 1}"))

baseline = json.loads((out / f"warm_seed{seed}" / "run16_baseline" / "eval_head_mass" / "head_mass_suite.json").read_text())
scored = []
for label, rdir in runs:
    sel = json.loads((rdir / "selection.json").read_text())
    suite = json.loads((rdir / "eval_head_mass" / "head_mass_suite.json").read_text())
    gate = gate_report_run21(suite, baseline)
    score = suite_score_run21(suite, gate["pass"])
    scored.append({"label": label, "dir": str(rdir), "selected": sel["selected"], "gate": gate, "score": list(score), "selection": sel})

best = min(scored, key=lambda x: tuple(x["score"]))
best_dir = Path(best["dir"])
shutil.copy2(best_dir / "checkpoint.pkl", out / "checkpoint.pkl")

export_dir = out / "export"
subprocess.run(
    [sys.executable, "-m", "simulation.rl.export_cpp", "--checkpoint", str(out / "checkpoint.pkl"), "--output", str(export_dir), "--hidden-dim", "64"],
    check=True,
)
shutil.copy2(export_dir / "aida_policy.hpp", out / "aida_policy_run21_candidate.hpp")
shutil.copy2(export_dir / "aida_policy_weights.npz", out / "aida_policy_run21_candidate_weights.npz")

overall = {
    "smoke": smoke,
    "best_run": best["label"],
    "best_selected": best["selected"],
    "gate_passed": best["gate"]["pass"],
    "best_score": best["score"],
    "runs": [
        {"label": x["label"], "selected": x["selected"], "gate_pass": x["gate"]["pass"], "score": x["score"]}
        for x in scored
    ],
    "best_gate": best["gate"],
}
(out / "overall_selection.json").write_text(json.dumps(overall, indent=2, allow_nan=True))

lines = [
    "# AIDA MJX RL Run #21 summary",
    "",
    f"- smoke: {smoke}",
    f"- best run: {best['label']} ({best['selected']})",
    f"- gate passed: {best['gate']['pass']}",
    f"- candidate header: aida_policy_run21_candidate.hpp (firmware/body/rl_policy/aida_policy.hpp NOT overwritten)",
    "",
    "| Run | Selected | Gate pass | Score (gate, det, -succ, worst_stop, stop, hdg) |",
    "| --- | --- | --- | --- |",
]
for x in scored:
    lines.append(f"| {x['label']} | {x['selected']} | {x['gate']['pass']} | {x['score']} |")
summary = "\n".join(lines) + "\n"
(out / "summary.md").write_text(summary)
report_out = os.environ.get("REPORT_OUT", "")
if report_out and not smoke:
    Path(report_out).parent.mkdir(parents=True, exist_ok=True)
    Path(report_out).write_text(summary)
print(summary)
PYSELECT

echo "AIDA_MJX_RL_RUN21_OK output=$OUT_DIR"
exit 0
