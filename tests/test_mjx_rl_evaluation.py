from __future__ import annotations

import math

import jax
import pytest

from simulation.rl.env import ACTION_DIM, OBS_DIM, AidaRLEnv, EnvConfig
from simulation.rl.evaluate import evaluate_scenario, scenario_specs
from simulation.rl.policy import init_policy


@pytest.fixture(scope="module")
def eval_setup():
    env = AidaRLEnv(EnvConfig(max_episode_steps=100, terminate_on_success=False))
    params = init_policy(jax.random.key(0), OBS_DIM, ACTION_DIM, hidden_dim=32)
    return env, params, jax.jit(env.step)


def test_emergency_stop_scenarios_cover_015_and_020(eval_setup) -> None:
    env, params, step_jit = eval_setup
    specs = {spec["key"]: spec for spec in scenario_specs()}
    assert "emergency_stop_015" in specs
    assert "emergency_stop_020" in specs

    result = evaluate_scenario(env, params, specs["emergency_stop_020"], seed=5, max_steps=90, step_jit=step_jit)
    required = {
        "entry_speed_m_s",
        "brake_phase_reached",
        "braking_distance_m",
        "max_head_slip_mm",
        "max_head_lift_mm",
        "detachment_margin",
        "gap_detachment_margin",
        "detached",
    }
    assert required <= set(result)
    assert result["brake_phase_reached"] is True
    assert result["entry_speed_m_s"] == pytest.approx(0.20, abs=1e-5)
    assert result["stopped"] is True
    assert math.isfinite(result["braking_distance_m"])
    assert result["braking_distance_m"] >= 0.0
    assert math.isfinite(result["max_head_slip_mm"])
    assert math.isfinite(result["max_head_lift_mm"])
    assert math.isfinite(result["detachment_margin"])
    assert math.isfinite(result["gap_detachment_margin"])
    assert math.isfinite(result["max_head_horizontal_offset_mm"])
    assert math.isfinite(result["min_head_vertical_offset_mm"])
    # The reported margin must agree with the environment's detachment flag.
    if result["detached"]:
        assert result["detachment_margin"] <= 0.0
    else:
        assert result["detachment_margin"] > 0.0


def test_drive_scenario_reports_cruise_speed_metrics(eval_setup) -> None:
    env, params, step_jit = eval_setup
    spec = next(spec for spec in scenario_specs() if spec["key"] == "drive_000")
    result = evaluate_scenario(env, params, spec, seed=6, max_steps=4, step_jit=step_jit)
    assert "mean_cruise_speed_m_s" in result
    assert "cruise_in_band_fraction" in result
    assert result["cruise_step_count"] > 0
    assert math.isfinite(result["mean_cruise_speed_m_s"])
    assert 0.0 <= result["cruise_in_band_fraction"] <= 1.0
