#!/usr/bin/env bash
# Run #20: conservative, critic-fitted, Run #16-anchored fine-tune on the v4 CAD head (59.67 g).
set -euo pipefail

SMOKE=0
REPORT_OUT="${REPORT_OUT:-docs/rl-cloud-report-2026-12-30-run20.md}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --smoke) SMOKE=1 ;;
    --report-out) REPORT_OUT="${2:?--report-out needs a path}"; shift ;;
    --report-out=*) REPORT_OUT="${1#--report-out=}" ;;
    *) echo "unknown argument: $1" >&2; exit 2 ;;
  esac
  shift
done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON_BIN="${PYTHON_BIN:-python3}"
DEFAULT_VENV_DIR="$ROOT/.venv-rl-cloud"
if [[ "$SMOKE" == "1" && -x "$ROOT/.venv/bin/python" ]]; then
  DEFAULT_VENV_DIR="$ROOT/.venv"
fi
VENV_DIR="${VENV_DIR:-$DEFAULT_VENV_DIR}"
OUT_DIR="${OUT_DIR:-$ROOT/results/mjx_rl/run20}"
TOTAL_STEPS="${TOTAL_STEPS:-50000000}"
NUM_ENVS="${NUM_ENVS:-256}"
NUM_STEPS="${NUM_STEPS:-128}"
HIDDEN_DIM="${HIDDEN_DIM:-64}"
SEED="${SEED:-0}"

if [[ "$SMOKE" == "1" ]]; then
  TOTAL_STEPS="${TOTAL_STEPS_SMOKE:-128}"
  REPORT_OUT="${REPORT_OUT_SMOKE:-}"
  NUM_ENVS="${NUM_ENVS_SMOKE:-4}"
  NUM_STEPS="${NUM_STEPS_SMOKE:-8}"
  OUT_DIR="${OUT_DIR_SMOKE:-$ROOT/results/mjx_rl/run20_smoke}"
fi

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
  if command -v uv >/dev/null 2>&1; then
    uv venv --seed --python 3.13 "$VENV_DIR" >/dev/null
  elif "$PYTHON_BIN" -m venv "$VENV_DIR" >/dev/null 2>&1; then
    :
  elif [[ "$(id -u)" == "0" ]] && command -v apt-get >/dev/null 2>&1; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -y -qq python3-venv python3-pip >/dev/null
    "$PYTHON_BIN" -m venv "$VENV_DIR"
  else
    echo "python venv support is missing; install python3-venv or uv" >&2
    exit 1
  fi
fi
if ! "$VENV_DIR/bin/python" - <<'PYVER' >/dev/null 2>&1
import sys
raise SystemExit(0 if sys.version_info >= (3, 12) else 1)
PYVER
then
  echo "Python >= 3.12 is required for the pinned JAX/NumPy stack; install uv or set PYTHON_BIN/VENV_DIR" >&2
  exit 1
fi
PY="$VENV_DIR/bin/python"
if ! "$PY" -m pip --version >/dev/null 2>&1; then
  "$PY" -m ensurepip --upgrade >/dev/null 2>&1 || true
fi
NEED_INSTALL=1
if [[ "$SMOKE" == "1" ]] && "$PY" - <<'PYCHK' >/dev/null 2>&1
import jax, mujoco, optax, matplotlib
from mujoco import mjx
PYCHK
then
  NEED_INSTALL=0
fi
if [[ "$NEED_INSTALL" == "1" ]]; then
  if command -v uv >/dev/null 2>&1; then
    uv pip install --python "$PY" -r simulation/rl/requirements-rl.txt
  else
    "$PY" -m pip install --no-input -r simulation/rl/requirements-rl.txt
  fi
fi

if [[ "$SMOKE" == "1" ]]; then
  export JAX_PLATFORMS="${JAX_PLATFORMS:-cpu}"
else
  "$PY" - <<'PYGPU'
import jax
print("jax_devices", jax.devices())
if not any(device.platform == "gpu" for device in jax.devices()):
    raise SystemExit("CUDA GPU is required for full cloud training; use --smoke for CPU verification")
PYGPU
fi

mkdir -p "$OUT_DIR"
RUN20_ARGS=(--output "$OUT_DIR" --total-steps "$TOTAL_STEPS" --num-envs "$NUM_ENVS" --num-steps "$NUM_STEPS" --seed "$SEED"
  --actor-lr "${ACTOR_LR:-1e-5}" --critic-lr "${CRITIC_LR:-1e-3}" --clip-coef "${CLIP_COEF:-0.1}"
  --anchor-coef "${ANCHOR_COEF:-2.0}" --init-logstd "${INIT_LOGSTD:--1.2}"
  --time-budget-hours "${TIME_BUDGET_HOURS:-3.6}")
if [[ -n "${EVAL_INTERVAL:-}" ]]; then RUN20_ARGS+=(--eval-interval "$EVAL_INTERVAL"); fi
if [[ -n "${RESUME:-}" ]]; then RUN20_ARGS+=(--resume "$RESUME"); fi
if [[ "$SMOKE" == "1" ]]; then RUN20_ARGS+=(--smoke); fi

"$PY" -m simulation.rl.run20 "${RUN20_ARGS[@]}" | tee "$OUT_DIR/train.log"
# checkpoint.pkl is the selected checkpoint (Run #16 itself if nothing beat it).
SMOKE_FLAG=()
if [[ "$SMOKE" == "1" ]]; then SMOKE_FLAG=(--smoke); fi
"$PY" -m simulation.rl.evaluate --checkpoint "$OUT_DIR/checkpoint.pkl" --output "$OUT_DIR/eval" --seed "$SEED" "${SMOKE_FLAG[@]}" | tee "$OUT_DIR/evaluate.log"
"$PY" -m simulation.rl.evaluate --checkpoint "$OUT_DIR/checkpoint.pkl" --output "$OUT_DIR/eval_head_mass" --seed "$SEED" --head-mass-suite "${SMOKE_FLAG[@]}" | tee "$OUT_DIR/evaluate_head_mass.log"
"$PY" -m simulation.rl.export_cpp --checkpoint "$OUT_DIR/checkpoint.pkl" --output "$OUT_DIR/export" --hidden-dim 64 | tee "$OUT_DIR/export.log"
cp "$OUT_DIR/export/aida_policy_weights.npz" "$OUT_DIR/aida_policy_weights.npz"
cp "$OUT_DIR/export/aida_policy.hpp" "$OUT_DIR/aida_policy.hpp"

OUT_DIR="$OUT_DIR" SMOKE="$SMOKE" REPORT_OUT="$REPORT_OUT" "$PY" - <<'PYSUMMARY'
import json
import os
from pathlib import Path

out = Path(os.environ["OUT_DIR"])
smoke = os.environ["SMOKE"] == "1"
sel = json.loads((out / "selection.json").read_text())
lines = [
    "# AIDA MJX RL Run #20 summary",
    "",
    f"- smoke: {smoke}",
    f"- selected checkpoint: {sel['selected']}",
    f"- selected is Run #16: {sel['selected_is_run16']}",
    f"- gate passed by selected: {sel['selected_gate']['pass']}",
    f"- replace firmware: {sel['replace_firmware']}",
    f"- critic warm-up: {sel['critic_warmup']['updates']} updates, stop reason {sel['critic_warmup']['reason']}",
    f"- actor updates: {sel['actor_updates']}",
    f"- stopped by time budget: {sel['stopped_by_budget']}",
    f"- wall seconds: {sel['wall_seconds']:.1f}",
    "",
    "| Candidate | Detachments (suite + e-stop) | Mean stop error (m) | Mean heading (deg) | Gate pass |",
    "| --- | ---: | ---: | ---: | --- |",
]
for c in sel["candidates"]:
    d, s, h = c["score"]
    lines.append(f"| {c['name']} | {d} | {s:.4f} | {h:.2f} | {c['gate_pass']} |")
lines += ["", "Per-mass results for every candidate are in selection.json.", ""]
if not sel["replace_firmware"]:
    lines.append("No checkpoint passed the firmware gate, so the firmware keeps the Run #16 policy.")
summary = "\n".join(lines) + "\n"
(out / "summary.md").write_text(summary)
report_out = os.environ.get("REPORT_OUT", "")
if report_out and not smoke:
    Path(report_out).parent.mkdir(parents=True, exist_ok=True)
    Path(report_out).write_text(summary)
print(summary)
PYSUMMARY

echo "AIDA_MJX_RL_CLOUD_OK output=$OUT_DIR"
exit 0
