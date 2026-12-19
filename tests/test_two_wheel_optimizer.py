from __future__ import annotations

import json
import sys
from types import SimpleNamespace

import numpy as np
import pytest

import scripts.optimize_two_wheel_configuration as optimizer
from scripts.optimize_two_wheel_configuration import (
    BASELINE_DESIGN,
    DESIGN_BOUNDS,
    DESIGN_NAMES,
    constrain_design,
    denormalize_design,
    design_payload,
    normalized_design,
    score_case,
    selected_configurations,
    validate,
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


def test_final_position_objective_uses_final_planar_error() -> None:
    metrics = {
        "finite": True,
        "startup_retained": True,
        "head_retained": True,
        "stop_performance_evaluable": True,
        "displacement_at_stop_command_mm": 30.0,
        "final_position_error_from_target_mm": 20.0,
        "final_speed_while_attached_m_s": 0.004,
        "path_after_stop_while_attached_mm": 40.0,
        "operation_max_tilt_deg": 8.0,
        "operation_max_head_lateral_mm": 4.0,
    }
    stop_objective = score_case(metrics, "forward_stop", 30.0)
    final_objective = score_case(metrics, "forward_stop", 30.0, use_final_position_objective=True)
    assert final_objective["final_position_error_mm"] == pytest.approx(20.0)
    assert final_objective["score"] > stop_objective["score"]
    assert stop_objective["success"] is True
    assert final_objective["success"] is False


def test_fixed_current_mechanism_constraint_keeps_baseline_contact_values() -> None:
    design = design_payload(BASELINE_DESIGN)
    changed = np.asarray([design[name] for name in DESIGN_NAMES])
    changed[5] = 0.030
    changed[6] = 0.0005
    changed[7] = 0.02
    constrained = constrain_design(changed, SimpleNamespace(fixed_current_mechanism=True))
    assert constrained[5:8] == pytest.approx(BASELINE_DESIGN[5:8])


def test_selected_configurations_honors_candidate_design_id(tmp_path) -> None:
    baseline = design_payload(BASELINE_DESIGN)
    alternative = dict(
        baseline,
        contact_half_track_m=0.029,
        tire_radial_compression_m=0.0004,
        cap_interface_friction=0.1,
        operation_speed_m_s=0.03,
    )
    same_file_reference = dict(alternative, operation_speed_m_s=0.027)
    payload = {
        "design_summaries": [
            {"design_id": 0, "design": baseline},
            {"design_id": 7, "design": alternative},
            {"design_id": 19, "design": same_file_reference},
        ]
    }
    path = tmp_path / "candidates.json"
    path.write_text(json.dumps(payload))
    selected = selected_configurations(path, candidate_design_id=7)
    assert selected[0][1] == baseline
    assert selected[1][1] == alternative

    with_control = selected_configurations(path, candidate_design_id=7, include_control_only=True)
    assert with_control[2][0] == "control_only"
    assert with_control[2][1]["operation_speed_m_s"] == pytest.approx(0.03)
    assert with_control[2][1]["contact_half_track_m"] == pytest.approx(baseline["contact_half_track_m"])
    assert with_control[2][1]["tire_radial_compression_m"] == pytest.approx(baseline["tire_radial_compression_m"])
    assert with_control[2][1]["cap_interface_friction"] == pytest.approx(baseline["cap_interface_friction"])

    reference = dict(alternative, operation_speed_m_s=0.026)
    reference_path = tmp_path / "reference.json"
    reference_path.write_text(json.dumps({"design_summaries": [{"design_id": 19, "design": reference}]}))
    independent_control = selected_configurations(
        path,
        candidate_design_id=7,
        include_control_only=True,
        control_only_candidates_json=reference_path,
        control_only_design_id=19,
    )
    assert independent_control[2][1]["operation_speed_m_s"] == pytest.approx(0.026)

    same_file_control = selected_configurations(
        path,
        candidate_design_id=7,
        include_control_only=True,
        control_only_design_id=19,
    )
    assert same_file_control[2][1]["operation_speed_m_s"] == pytest.approx(0.027)

    without_baseline = selected_configurations(path, candidate_design_id=7, include_baseline=False)
    assert [label for label, _design in without_baseline] == ["best_train"]


def test_smooth_only_validation_does_not_rerun_bead_trials(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    baseline = design_payload(BASELINE_DESIGN)
    candidates = tmp_path / "candidates.json"
    candidates.write_text(json.dumps({"design_summaries": [{"design_id": 0, "design": baseline}]}))
    args = SimpleNamespace(
        candidates_json=candidates,
        candidate_design_id=None,
        control_only_validation=False,
        control_only_candidates_json=None,
        control_only_design_id=None,
        use_final_position_objective=False,
        validate=False,
        smooth_validation=True,
        smooth_environment="holdout_high_rolling_resistance",
        seed_offset=0,
        jobs=2,
        startup_time_s=10.0,
        operation_duration_s=9.0,
        drive_before_stop_s=4.0,
        target_displacement_mm=30.0,
    )
    calls = []

    def fake_run_trials(specs, jobs):
        calls.append((specs, jobs))
        return [
            {
                "design_id": spec.design_id,
                "success": True,
                "score": 1.0,
                "success_terms": {
                    "target_error_mm": 1.0,
                    "post_stop_path_mm": 10.0,
                    "final_speed_m_s": 0.001,
                },
            }
            for spec in specs
        ]

    monkeypatch.setattr("scripts.optimize_two_wheel_configuration.run_trials_parallel", fake_run_trials)
    payload = validate(args)
    assert len(calls) == 1
    assert {spec.surface for spec in calls[0][0]} == {"smooth"}
    assert "holdout_environments" not in payload
    assert payload["smooth_crosscheck"]["comparison"]["baseline"]["trial_count"] == 2


def test_combined_validation_writes_bead_and_smooth_artifacts_without_duplication(
    tmp_path, monkeypatch: pytest.MonkeyPatch
) -> None:
    baseline = design_payload(BASELINE_DESIGN)
    candidates = tmp_path / "candidates.json"
    candidates.write_text(json.dumps({"design_summaries": [{"design_id": 0, "design": baseline}]}))
    output_dir = tmp_path / "out"

    def fake_run_trials(specs, jobs):
        return [
            {
                "design_id": spec.design_id,
                "success": True,
                "score": 1.0,
                "success_terms": {
                    "target_error_mm": 1.0,
                    "post_stop_path_mm": 10.0,
                    "final_speed_m_s": 0.001,
                },
            }
            for spec in specs
        ]

    monkeypatch.setattr(optimizer, "run_trials_parallel", fake_run_trials)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "optimize_two_wheel_configuration.py",
            "--output-dir",
            str(output_dir),
            "--skip-screen",
            "--validate",
            "--smooth-validation",
            "--candidates-json",
            str(candidates),
        ],
    )
    assert optimizer.main() == 0
    bead_payload = json.loads((output_dir / "two_wheel_holdout_validation.json").read_text())
    smooth_payload = json.loads((output_dir / "two_wheel_smooth_validation.json").read_text())
    assert "smooth_crosscheck" not in bead_payload
    assert "holdout_environments" in bead_payload
    assert "smooth_crosscheck" in smooth_payload
