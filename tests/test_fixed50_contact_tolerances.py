from __future__ import annotations

import argparse

import numpy as np

from scripts.evaluate_fixed50_contact_tolerances import (
    CANDIDATE19_OPERATION_CONTROL,
    FIXED_CONTACT_HALF_TRACK_M,
    build_cases,
    classify_row,
    combine_payloads,
    combined_markdown,
    nominal_case,
    summarize_rows,
    trial_specs_for_cases,
)


def test_tolerance_cases_cover_nominal_oat_and_random_samples() -> None:
    cases = build_cases(16, 20261220)

    assert len(cases) == 34
    assert len({case.case_id for case in cases}) == 34
    assert cases[0].case_id == "nominal_reference"
    assert sum(case.family == "one_at_a_time" for case in cases) == 17
    assert sum(case.family == "monte_carlo" for case in cases) == 16
    random_cases = [case for case in cases if case.family == "monte_carlo"]
    for name in ("wheel_friction", "tire_contact_half_width_m", "contact_time_constant_s", "cap_interface_friction"):
        values = [getattr(case, name) for case in random_cases]
        assert len(set(values)) == len(random_cases)
        assert np.min(values) < np.max(values)


def test_fixed50_design_keeps_control_and_track_fixed() -> None:
    case = nominal_case()
    design = case.design()

    assert design[:5] == CANDIDATE19_OPERATION_CONTROL
    assert design[5] == FIXED_CONTACT_HALF_TRACK_M
    assert design[6] == case.tire_compression_m
    assert design[7] == case.cap_interface_friction


def test_drive_head_classification_uses_stop_command_boundary() -> None:
    row = {
        "configuration": "case",
        "success": False,
        "metrics": {
            "finite": True,
            "startup_retained": True,
            "head_retained": False,
            "detached_before_stop_command": False,
            "stop_performance_evaluable": True,
            "first_detach_time_s": 14.0,
        },
    }

    classified = classify_row(row)

    assert classified["drive_head_retained"] is True
    assert classified["operationally_viable"] is True
    assert classified["full_head_retained"] is False

    row["metrics"]["detached_before_stop_command"] = True
    classified = classify_row(row)
    assert classified["drive_head_retained"] is False
    assert classified["operationally_viable"] is False


def test_summary_and_markdown_report_expose_primary_rates() -> None:
    case = nominal_case()
    rows = [
        classify_row(
            {
                "configuration": case.case_id,
                "success": True,
                "metrics": {
                    "finite": True,
                    "startup_retained": True,
                    "head_retained": True,
                    "detached_before_stop_command": False,
                    "stop_performance_evaluable": True,
                    "first_detach_time_s": None,
                    "final_position_error_from_target_mm": 20.0,
                },
            }
        )
    ]
    summary = summarize_rows(rows, [case])
    assert summary["drive_head_retention_rate"] == 1.0
    payload = {
        "beads": {
            "surface": "beads",
            "backend": "mujoco-cpu",
            "summary": summary,
        }
    }

    report = combined_markdown(payload)

    assert "drive head retained" in report
    assert "nominal_reference" in report
    assert "100%" in report


def test_random_batch_prefix_keeps_case_ids_unique() -> None:
    first = build_cases(2, 20261220, include_oat=False)
    second = build_cases(2, 20261221, include_oat=False, prefix="b")

    assert [case.case_id for case in first] == ["mc00", "mc01"]
    assert [case.case_id for case in second] == ["bmc00", "bmc01"]


def test_operation_window_must_include_stop_command() -> None:
    args = argparse.Namespace(
        replicates=1,
        seed_offset=0,
        surface="beads",
        startup_time_s=10.0,
        operation_duration_s=3.0,
        drive_before_stop_s=3.5,
        target_displacement_mm=30.0,
    )

    try:
        trial_specs_for_cases([nominal_case()], args)
    except ValueError as exc:
        assert "stop command" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("short operation window should fail")


def test_combine_payloads_rejects_duplicate_case_ids(tmp_path) -> None:
    import json

    case = nominal_case()
    row = classify_row(
        {
            "configuration": case.case_id,
            "success": True,
            "metrics": {
                "finite": True,
                "startup_retained": True,
                "head_retained": True,
                "detached_before_stop_command": False,
                "stop_performance_evaluable": True,
                "first_detach_time_s": None,
            },
        }
    )
    payload = {
        "surface": "beads",
        "backend": None,
        "wall_time_s": 1.0,
        "cases": [case.__dict__],
        "trials": [row],
        "summary": summarize_rows([row], [case]),
    }
    first = tmp_path / "first.json"
    second = tmp_path / "second.json"
    first.write_text(json.dumps(payload))
    second.write_text(json.dumps(payload))

    try:
        combine_payloads([first, second], tmp_path / "out")
    except ValueError as exc:
        assert "duplicate case ids" in str(exc)
    else:  # pragma: no cover
        raise AssertionError("duplicate merge should fail")
