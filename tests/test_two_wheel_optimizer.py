from __future__ import annotations

import json

import numpy as np
import pytest

from scripts.optimize_two_wheel_configuration import (
    BASELINE_DESIGN,
    DESIGN_BOUNDS,
    DESIGN_NAMES,
    denormalize_design,
    design_payload,
    normalized_design,
    score_case,
    selected_configurations,
)


def test_design_normalization_round_trip() -> None:
    unit = np.linspace(0.1, 0.9, len(DESIGN_NAMES))
    design = denormalize_design(unit)
    assert np.all(design >= DESIGN_BOUNDS[:, 0])
    assert np.all(design <= DESIGN_BOUNDS[:, 1])
    assert normalized_design(design) == pytest.approx(unit)
    assert set(design_payload(design)) == set(DESIGN_NAMES)


def test_baseline_design_is_inside_bounds() -> None:
    assert np.all(BASELINE_DESIGN >= DESIGN_BOUNDS[:, 0])
    assert np.all(BASELINE_DESIGN <= DESIGN_BOUNDS[:, 1])


def test_score_case_success_requires_retention_direction_and_stop() -> None:
    metrics = {
        "finite": True,
        "startup_retained": True,
        "head_retained": True,
        "stop_performance_evaluable": True,
        "displacement_at_stop_command_mm": 31.0,
        "final_speed_while_attached_m_s": 0.004,
        "path_after_stop_while_attached_mm": 40.0,
        "operation_max_tilt_deg": 8.0,
        "operation_max_head_lateral_mm": 4.0,
    }
    forward = score_case(metrics, "forward_stop", 30.0)
    reverse = score_case(metrics, "reverse_stop", 30.0)
    assert forward["success"] is True
    assert forward["target_error_mm"] == pytest.approx(1.0)
    assert reverse["success"] is False

    detached = dict(metrics, head_retained=False)
    assert score_case(detached, "forward_stop", 30.0)["success"] is False
    fast = dict(metrics, final_speed_while_attached_m_s=0.02)
    assert score_case(fast, "forward_stop", 30.0)["success"] is False


def test_selected_configurations_honors_candidate_design_id(tmp_path) -> None:
    baseline = design_payload(BASELINE_DESIGN)
    alternative = dict(baseline, contact_half_track_m=0.029)
    payload = {
        "design_summaries": [
            {"design_id": 0, "design": baseline},
            {"design_id": 7, "design": alternative},
        ]
    }
    path = tmp_path / "candidates.json"
    path.write_text(json.dumps(payload))
    selected = selected_configurations(path, candidate_design_id=7)
    assert selected[0][1] == baseline
    assert selected[1][1] == alternative
