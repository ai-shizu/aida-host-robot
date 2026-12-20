from __future__ import annotations

import json

import numpy as np
import pytest

from scripts.optimize_mechanism_closed_loop import (
    CURRENT_MECHANISM,
    candidate19_original_design,
    fixed_control_for_run,
    fixed_control_values,
    full_design,
    mechanism_score,
    validation_artifact_name,
    validation_designs,
)


def _candidates_json(tmp_path):
    control_mechanism = {
        "operation_acceleration_m_s2": 0.026,
        "operation_speed_m_s": 0.027,
        "operation_torque_nm": 0.007,
        "tilt_damping_x_gain_m_per_rad": 0.05,
        "tilt_damping_y_gain_m_per_rad": 0.18,
        "contact_half_track_m": 0.029,
        "tire_radial_compression_m": 0.0004,
        "cap_interface_friction": 0.19,
    }
    path = tmp_path / "candidates.json"
    path.write_text(json.dumps({"design_summaries": [{"design_id": 19, "design": control_mechanism}]}))
    return path, control_mechanism


def test_full_design_fixes_control_and_width_but_varies_mechanism(tmp_path) -> None:
    path, original = _candidates_json(tmp_path)
    control = fixed_control_values(path)
    design = full_design(np.array([0.0003, 0.12]), control)
    assert design["operation_acceleration_m_s2"] == pytest.approx(original["operation_acceleration_m_s2"])
    assert design["operation_speed_m_s"] == pytest.approx(original["operation_speed_m_s"])
    assert design["contact_half_track_m"] == pytest.approx(0.025)
    assert design["tire_radial_compression_m"] == pytest.approx(0.0003)
    assert design["cap_interface_friction"] == pytest.approx(0.12)


def test_candidate19_original_mechanism_is_not_control_only_baseline(tmp_path) -> None:
    path, original = _candidates_json(tmp_path)
    design = candidate19_original_design(path)
    assert design["tire_radial_compression_m"] == pytest.approx(original["tire_radial_compression_m"])
    assert design["cap_interface_friction"] == pytest.approx(original["cap_interface_friction"])
    assert CURRENT_MECHANISM[1] == pytest.approx(0.5)


def test_mechanism_score_rejects_detached_coincidental_target_position() -> None:
    retained_row = {
        "arrival_commanded": False,
        "metrics": {
            "finite": True,
            "startup_retained": True,
            "head_retained": True,
            "ground_truth_final_target_error_mm": 6.0,
            "final_net_speed_mm_s": 0.5,
            "operation_max_tilt_deg": 10.0,
            "operation_max_head_lateral_mm": 5.0,
            "arrival_stop_command_time_s": None,
        },
    }
    detached_row = {
        "arrival_commanded": True,
        "metrics": {
            **retained_row["metrics"],
            "head_retained": False,
            "ground_truth_final_target_error_mm": 1.0,
            "first_detach_time_s": 12.0,
            "arrival_stop_command_time_s": 18.0,
        },
    }
    retained = mechanism_score(retained_row, 18.5)
    detached = mechanism_score(detached_row, 18.5)
    assert detached["scored_final_target_error_mm"] == pytest.approx(30.0)
    assert detached["score"] > retained["score"]
    assert retained["accurate_positioning"] is False
    assert detached["clean_zero_stop"] is False


def test_mechanism_score_marks_clean_zero_stop() -> None:
    row = {
        "arrival_commanded": True,
        "metrics": {
            "finite": True,
            "startup_retained": True,
            "head_retained": True,
            "ground_truth_final_target_error_mm": 2.0,
            "final_net_speed_mm_s": 0.4,
            "operation_max_tilt_deg": 10.0,
            "operation_max_head_lateral_mm": 5.0,
            "arrival_stop_command_time_s": 15.0,
        },
    }
    scored = mechanism_score(row, 18.5)
    assert scored["clean_zero_stop"] is True
    assert scored["accurate_positioning"] is True

    zeroed = dict(row)
    zeroed["metrics"] = dict(row["metrics"], ground_truth_final_target_error_mm=0.0, final_net_speed_mm_s=0.0)
    zero_scored = mechanism_score(zeroed, 18.5)
    assert zero_scored["final_target_error_mm"] == pytest.approx(0.0)
    assert zero_scored["end_drift_mm_s"] == pytest.approx(0.0)


def test_validation_artifact_name_includes_seed_and_braking_mode() -> None:
    assert validation_artifact_name("smooth", 400, "distance_speed") == "mechanism_closed_loop_holdout_smooth_seed400.json"
    assert (
        validation_artifact_name("beads", 200, "distance_speed_shell_truth")
        == "mechanism_closed_loop_holdout_beads_seed200_shell_truth.json"
    )


def test_skip_screen_control_must_match_saved_screen(tmp_path) -> None:
    path, original = _candidates_json(tmp_path)
    control = fixed_control_values(path)
    screen_payload = {"fixed_control": control}
    assert fixed_control_for_run(None, screen_payload) == control
    assert fixed_control_for_run(path, screen_payload) == control

    changed = dict(original, operation_acceleration_m_s2=0.99)
    changed_path = tmp_path / "changed-candidates.json"
    changed_path.write_text(json.dumps({"design_summaries": [{"design_id": 19, "design": changed}]}))
    with pytest.raises(ValueError, match="do not match"):
        fixed_control_for_run(changed_path, screen_payload)


def test_validation_designs_preserve_source_design_ids(tmp_path) -> None:
    path, _original = _candidates_json(tmp_path)
    control = fixed_control_values(path)

    def design(compression: float, friction: float) -> dict[str, float]:
        return full_design(np.array([compression, friction]), control)

    screen_payload = {
        "design_summaries": [
            {"design_id": 19, "label": "surrogate_best", "design": design(0.00045, 0.168)},
            {"design_id": 0, "label": "current_mechanism", "design": design(0.0, 0.5)},
            {"design_id": 1, "label": "candidate19_mechanism", "design": design(0.000418, 0.192)},
        ]
    }
    selected = validation_designs(screen_payload, control, None)
    assert {label: design_id for label, _design, design_id in selected} == {
        "current_mechanism": 0,
        "candidate19_mechanism": 1,
        "best_train": 19,
    }
