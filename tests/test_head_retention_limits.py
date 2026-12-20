from __future__ import annotations

import json

import numpy as np
import pytest

from scripts.analyze_magnetic_head_coupling import mass_margin_table, pair_force
from scripts.optimize_two_wheel_configuration import BASELINE_DESIGN
from scripts.screen_head_retention_limits import (
    BASELINE_MECHANISM,
    MECHANISM_NAMES,
    SCREEN_ENVIRONMENTS,
    RetentionTrialSpec,
    acquisition_order,
    parameters_for_retention_trial,
    summarize_designs,
)
from scripts.validate_head_retention_limits import parse_mechanism, summarize_trials


def retention_spec(**overrides) -> RetentionTrialSpec:
    values = {
        "design_id": 0,
        "round_index": 0,
        "mechanism": tuple(BASELINE_MECHANISM),
        "control_design": tuple(BASELINE_DESIGN),
        "environment": SCREEN_ENVIRONMENTS[0],
        "direction": "forward",
        "seed": 1,
        "surface": "beads",
        "use_gpu": False,
        "startup_time_s": 10.0,
        "operation_duration_s": 8.5,
        "drive_before_stop_s": 3.5,
        "braking_mode": "fixed_time",
    }
    values.update(overrides)
    return RetentionTrialSpec(**values)


def test_retention_parameters_override_only_head_and_magnet_values() -> None:
    mechanism = (0.041, 1.7, 1.3)
    params = parameters_for_retention_trial(retention_spec(mechanism=mechanism))
    assert params.head_mass_kg == pytest.approx(0.041)
    assert params.magnet_force_scale == pytest.approx(1.7)
    assert params.magnet_lateral_force_scale == pytest.approx(1.3)
    assert params.differential_contact_half_track_m == pytest.approx(0.025)
    assert params.drive_layout == "differential2"


def metric_row(design_id: int, environment_key: str, retained: bool) -> dict:
    environment = next(row for row in SCREEN_ENVIRONMENTS if row.key == environment_key)
    return {
        "design_id": design_id,
        "round_index": 0,
        "mechanism": {name: value for name, value in zip(MECHANISM_NAMES, BASELINE_MECHANISM, strict=True)},
        "environment": environment.__dict__,
        "direction": "forward",
        "seed": 1,
        "surface": "beads",
        "braking_mode": "fixed_time",
        "metrics": {
            "finite": True,
            "head_retained": retained,
            "startup_retained": retained,
            "time_after_operation_at_first_detach_s": None if retained else 1.0,
            "operation_max_head_lateral_mm": 5.0 if retained else 30.0,
        },
        "wall_time_s": 1.0,
        "error": None,
    }


def test_screen_summary_separates_practical_cases_from_hard_narrow_stress() -> None:
    rows = [
        metric_row(0, "nominal_contact", True),
        metric_row(0, "high_rolling_resistance", True),
        metric_row(0, "hard_narrow_contact", False),
    ]
    summary = summarize_designs(rows)[0]
    assert summary["all_practical_retained"] is True
    assert summary["all_retained"] is False
    assert summary["practical_retention_rate"] == pytest.approx(1.0)
    assert summary["retention_rate"] == pytest.approx(2.0 / 3.0)


def test_validation_summary_aggregates_noise_seeds() -> None:
    rows = [
        metric_row(0, "nominal_contact", True),
        metric_row(0, "nominal_contact", False),
    ]
    rows[1]["seed"] = 21
    summaries = summarize_trials(rows)
    assert len(summaries) == 1
    assert summaries[0]["trial_count"] == 2
    assert summaries[0]["retention_rate"] == pytest.approx(0.5)
    assert summaries[0]["min_time_after_operation_at_detach_s"] == pytest.approx(1.0)


def test_parse_mechanism_requires_mass_normal_and_lateral_scale() -> None:
    assert parse_mechanism("0.058,1.0,1.2") == pytest.approx(np.asarray([0.058, 1.0, 1.2]))
    with pytest.raises(ValueError, match="comma-separated"):
        parse_mechanism("0.058,1.0")


def test_acquisition_order_prefers_uncertain_low_penalty_candidates() -> None:
    order = acquisition_order(
        np.asarray([0.0, 0.5, 0.5, 1.0]),
        np.asarray([0.0, 0.0, 100.0, 0.0]),
    )
    assert order[0] == 1


def test_static_margin_is_json_null_at_zero_offset() -> None:
    curves = {
        "b15x3": {
            "polarity": {
                "same": {
                    "x_along_magnet_row": [
                        {"offset_m": 0.0, "force_x_n": 0.0, "attractive_normal_force_n": 1.0}
                    ]
                }
            }
        }
    }
    rows = mass_margin_table(curves)
    assert rows[0]["static_force_margin"] is None
    json.dumps(rows, allow_nan=False)


def test_magpylib_b15_centered_pair_matches_documented_nominal_force() -> None:
    pytest.importorskip("magpylib")
    force = pair_force(
        diameter_m=0.015,
        thickness_m=0.003,
        spacing_m=0.0165,
        gap_m=0.01801,
        displacement_xy_m=(0.0, 0.0),
        opposite_polarity=False,
        meshing=(8, 2, 2),
    )
    assert force["attractive_normal_force_n"] == pytest.approx(1.01, rel=0.02)
