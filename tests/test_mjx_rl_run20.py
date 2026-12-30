import json

import pytest
from pathlib import Path

import numpy as np

from simulation.rl.run20 import (
    beats_run16,
    explained_variance,
    gate_report,
    suite_score,
)
from simulation.rl.warmstart_run16 import SOURCE_COMMIT, load_run16_actor

ROOT = Path(__file__).resolve().parents[1]
BASELINE = json.loads((ROOT / "simulation/rl/baselines/run16_head_mass_suite_v4_cpu_seed0.json").read_text())


def _suite_from(base, **changes):
    suite = json.loads(json.dumps(base["suite"] if "suite" in base else base))
    for case in suite["cases"]:
        for key, fn in changes.items():
            case[key] = fn(case)
    return suite


def test_warm_start_is_exact_run16_width_64():
    params = load_run16_actor(seed=0, hidden_dim=64)
    assert params["w1"].shape == (26, 64)
    assert SOURCE_COMMIT.startswith("44567e7")


def test_run16_baseline_does_not_pass_tighter_gate_but_is_not_worse_than_itself():
    report = gate_report(BASELINE, BASELINE)
    # Since the 2026-12-30 e-stop frame fix the gate uses the 12 non-e-stop
    # scenarios: Run #16 is about 0.170 m / 20 deg there, within 0.18 m / 30 deg.
    assert report["pass"] is True
    assert beats_run16(BASELINE, BASELINE) is False
    worse = [c for c in report["checks"] if c["check"] == "no worse than Run #16" and not c["pass"]]
    assert worse == []


def test_gate_passes_improved_candidate_and_rejects_regression():
    better = _suite_from(BASELINE, non_emergency_mean_stop_position_error_m=lambda c: 0.15, non_emergency_mean_abs_heading_error_deg=lambda c: 18.0)
    assert gate_report(better, BASELINE)["pass"] is True
    assert beats_run16(better, BASELINE) is True
    detached = _suite_from(better, detachment_count=lambda c: 1 if abs(c["head_mass_g"] - 64.0) < 0.01 else c["detachment_count"])
    assert gate_report(detached, BASELINE)["pass"] is False
    heading = _suite_from(better, non_emergency_mean_abs_heading_error_deg=lambda c: 38.0 if abs(c["head_mass_g"] - 46.16) < 0.01 else c["non_emergency_mean_abs_heading_error_deg"])
    assert gate_report(heading, BASELINE)["pass"] is False  # worse than Run #16 at a shared mass


def test_score_orders_detachments_first():
    detached = _suite_from(BASELINE, detachment_count=lambda c: 1, mean_stop_position_error_m=lambda c: 0.01)
    assert suite_score(BASELINE) < suite_score(detached)


def test_explained_variance():
    r = np.array([1.0, 2.0, 3.0, 4.0])
    assert explained_variance(r, r) == 1.0
    assert abs(explained_variance(np.zeros_like(r), r)) < 1e-9


def test_gate_rejects_suites_without_corrected_metric():
    legacy = json.loads(json.dumps(BASELINE["suite"] if "suite" in BASELINE else BASELINE))
    for case in legacy["cases"]:
        case.pop("non_emergency_mean_stop_position_error_m", None)
    with pytest.raises(KeyError):
        gate_report(legacy, BASELINE)
