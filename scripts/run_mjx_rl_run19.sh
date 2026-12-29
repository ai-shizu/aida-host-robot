#!/usr/bin/env bash
# Run #19: three independently seeded residual-GRU policies, 240M steps total.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
export VENV_DIR="${VENV_DIR:-$ROOT/.venv-rl-cloud}"
read -r -d '' BOOTSTRAP <<'PY' || true
import importlib.util, sys
sys.path.insert(0, sys.argv.pop(1))
spec = importlib.util.spec_from_file_location("run19", sys.argv.pop(1))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
if len(sys.argv) > 1 and sys.argv[1] == "promote":
    raise SystemExit(module.promote(sys.argv[2:]))
raise SystemExit(module.main())
PY
# Run the standard-library orchestrator without importing the JAX package.
exec "${PYTHON_BIN:-python3}" -c "$BOOTSTRAP" "$ROOT" "$ROOT/simulation/rl/run19.py" "$@"
