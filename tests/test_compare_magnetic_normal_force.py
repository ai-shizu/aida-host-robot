from __future__ import annotations

from scripts.compare_magnetic_normal_force import summarize


def row(scale: float, *, retained: bool, evaluable: bool, position_error_mm: float) -> dict:
    return {
        "normal_scale": scale,
        "surface": "beads",
        "environment": {"key": "env"},
        "metrics": {
            "finite": True,
            "head_retained": retained,
            "stop_performance_evaluable": evaluable,
            "final_position_error_from_target_mm": position_error_mm,
        },
    }


def test_summary_excludes_detached_trials_from_rolling_means() -> None:
    rows = [
        row(1.0, retained=True, evaluable=True, position_error_mm=10.0),
        row(1.308, retained=True, evaluable=True, position_error_mm=14.0),
        row(1.0, retained=False, evaluable=False, position_error_mm=500.0),
        row(1.308, retained=False, evaluable=False, position_error_mm=900.0),
    ]

    summary = summarize(rows)["env/beads"]

    assert summary["trial_count_by_scale"] == {"1.0": 2, "1.308": 2}
    assert summary["evaluable_trial_count_by_scale"] == {"1.0": 1, "1.308": 1}
    assert summary["mean_metrics_by_scale"]["1.0"]["final_position_error_from_target_mm"] == 10.0
    assert summary["mean_metrics_by_scale"]["1.308"]["final_position_error_from_target_mm"] == 14.0
    assert summary["increased_minus_nominal"]["final_position_error_from_target_mm"] == 4.0


def test_summary_marks_environment_without_evaluable_trials() -> None:
    rows = [
        row(1.0, retained=False, evaluable=False, position_error_mm=500.0),
        row(1.308, retained=False, evaluable=False, position_error_mm=900.0),
    ]

    summary = summarize(rows)["env/beads"]

    assert summary["evaluable_trial_count_by_scale"] == {"1.0": 0, "1.308": 0}
    assert summary["mean_metrics_by_scale"]["1.0"]["final_position_error_from_target_mm"] is None
    assert summary["increased_minus_nominal"]["final_position_error_from_target_mm"] is None
