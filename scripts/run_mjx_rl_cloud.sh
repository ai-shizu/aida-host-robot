#!/usr/bin/env bash
set -euo pipefail

SMOKE=0
for arg in "$@"; do
  case "$arg" in
    --smoke) SMOKE=1 ;;
    *) echo "unknown argument: $arg" >&2; exit 2 ;;
  esac
done

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PYTHON_BIN="${PYTHON_BIN:-python3}"
DEFAULT_VENV_DIR="$ROOT/.venv-rl-cloud"
if [[ "$SMOKE" == "1" && -x "$ROOT/.venv/bin/python" ]]; then
  DEFAULT_VENV_DIR="$ROOT/.venv"
fi
VENV_DIR="${VENV_DIR:-$DEFAULT_VENV_DIR}"
OUT_DIR="${OUT_DIR:-$ROOT/results/mjx_rl/cloud}"
TOTAL_STEPS="${TOTAL_STEPS:-5000000}"
NUM_ENVS="${NUM_ENVS:-512}"
NUM_STEPS="${NUM_STEPS:-128}"
HIDDEN_DIM="${HIDDEN_DIM:-64}"
SEED="${SEED:-0}"

if [[ "$SMOKE" == "1" ]]; then
  TOTAL_STEPS="${TOTAL_STEPS_SMOKE:-128}"
  NUM_ENVS="${NUM_ENVS_SMOKE:-4}"
  NUM_STEPS="${NUM_STEPS_SMOKE:-8}"
  OUT_DIR="${OUT_DIR_SMOKE:-$ROOT/results/mjx_rl/cloud_smoke}"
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
TRAIN_ARGS=(--output "$OUT_DIR/train" --total-steps "$TOTAL_STEPS" --num-envs "$NUM_ENVS" --num-steps "$NUM_STEPS" --hidden-dim "$HIDDEN_DIM" --seed "$SEED")
EVAL_ARGS=(--checkpoint "$OUT_DIR/train/checkpoint.pkl" --output "$OUT_DIR/eval" --seed "$SEED")
if [[ "$SMOKE" == "1" ]]; then
  TRAIN_ARGS+=(--smoke)
  EVAL_ARGS+=(--smoke)
fi

"$PY" -m simulation.rl.train "${TRAIN_ARGS[@]}" | tee "$OUT_DIR/train.log"
"$PY" -m simulation.rl.evaluate "${EVAL_ARGS[@]}" | tee "$OUT_DIR/evaluate.log"
"$PY" -m simulation.rl.export_cpp --checkpoint "$OUT_DIR/train/checkpoint.pkl" --output "$ROOT/simulation/rl/export" | tee "$OUT_DIR/export.log"
cp "$ROOT/simulation/rl/export/aida_policy_weights.npz" "$OUT_DIR/aida_policy_weights.npz"
cp "$ROOT/simulation/rl/export/aida_policy.hpp" "$OUT_DIR/aida_policy.hpp"

OUT_DIR="$OUT_DIR" SMOKE="$SMOKE" "$PY" - <<'PYSUMMARY'
import json
import os
from pathlib import Path
out = Path(os.environ["OUT_DIR"])
smoke = os.environ["SMOKE"] == "1"
train = json.loads((out / "train/training_summary.json").read_text())
eval_report = json.loads((out / "eval/evaluation.json").read_text())
agg = eval_report["aggregate"]
summary = f"""# AIDA MJX RL cloud run summary

- smoke: {smoke}
- total env steps requested: {train['metadata']['total_env_steps']}
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: {agg['detachment_count']} / {agg['scenario_count']}
- mean stop position error: {agg['mean_stop_position_error_m']:.6f} m
- mean absolute heading error: {agg['mean_abs_heading_error_deg']:.3f} deg
- mean absolute head yaw error: {agg['mean_abs_head_yaw_error_deg']:.3f} deg
- max head lateral offset: {agg['max_head_lateral_mm']:.3f} mm
- mean cruise speed: {agg['mean_cruise_speed_m_s']:.6f} m/s
- cruise steps in 0.15-0.20 m/s band: {100.0 * agg['cruise_in_band_fraction']:.1f}%
- emergency stops: {agg['emergency_stop_count']} scenarios, {agg['emergency_stop_detached_count']} detached
- emergency-stop mean entry speed: {agg['emergency_stop_mean_entry_speed_m_s']:.6f} m/s
- emergency-stop mean braking distance: {agg['emergency_stop_mean_braking_distance_m']:.6f} m
- emergency-stop max head slip: {agg['emergency_stop_max_head_slip_mm']:.3f} mm
- emergency-stop max head lift: {agg['emergency_stop_max_head_lift_mm']:.3f} mm
- emergency-stop min detachment margin: {agg['emergency_stop_min_detachment_margin']:.3f}
- emergency-stop min gap margin: {agg['emergency_stop_min_gap_detachment_margin']:.3f}
- wall seconds, evaluation: {agg['wall_seconds']:.3f}
- training timing: {json.dumps(train['timing'])}
"""
(out / "summary.md").write_text(summary)
print(summary)
PYSUMMARY

echo "AIDA_MJX_RL_CLOUD_OK output=$OUT_DIR"
exit 0
