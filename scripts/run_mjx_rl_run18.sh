#!/usr/bin/env bash
# Run #18: fine-tune the Run #16 actor on the v3 CAD head with Run #16 rewards.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
export WARM_START_RUN16=1
export TOTAL_STEPS="${TOTAL_STEPS:-80000000}"
export HIDDEN_DIM="${HIDDEN_DIM:-256}"
export SEED="${SEED:-0}"
export REPORT_OUT="${REPORT_OUT:-docs/rl-cloud-report-2026-12-29-run18-v3-warmstart.md}"
export LEARNING_RATE="${LEARNING_RATE:-5e-5}"
export ENTROPY_COEF="${ENTROPY_COEF:-0.001}"
exec bash "$ROOT/scripts/run_mjx_rl_cloud.sh" "$@"
