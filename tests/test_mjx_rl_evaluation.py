from __future__ import annotations

import math

import jax
import jax.numpy as jnp
import numpy as np
import pytest

from simulation.rl.env import ACTION_DIM, OBS_DIM, AidaRLEnv, EnvConfig, yaw_from_matrix
from simulation.rl.evaluate import accuracy_metrics, evaluate_scenario, initialize_emergency_speed, scenario_specs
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


def test_head_mass_suite_cases_and_nominal_v6_pla_head(tmp_path) -> None:
    import json

    from simulation.rl.evaluate import HEAD_MASS_EVAL_CASES, run_head_mass_suite, run_suite
    from simulation.rl.mjcf import DEFAULT_MODEL_CONFIG

    cases = {name: (mass, com) for name, mass, com in HEAD_MASS_EVAL_CASES}
    assert cases["design_lw_pla_46g"] == pytest.approx((0.04616, 0.0104))
    assert cases["pla_085_56g"] == pytest.approx((0.05617, 0.01215))
    assert cases["pla_v3_59g"] == pytest.approx((0.05877, 0.01258))
    assert cases["pla_v4_60g"] == pytest.approx((0.05967, 0.01282))
    assert cases["pla_60g"][0] == pytest.approx(0.060)
    assert cases["pla_64g"][0] == pytest.approx(0.064)
    assert cases["pla_v6_67g"] == pytest.approx((0.06735447, 0.01371473))
    assert DEFAULT_MODEL_CONFIG.head_mass_kg == pytest.approx(0.06735447)
    assert DEFAULT_MODEL_CONFIG.head_com_above_shell_top_m == pytest.approx(0.01371473)

    nominal = run_suite(None, tmp_path / "nominal", smoke=True, seed=0, max_steps=5)
    assert nominal["aggregate"]["head_mass_g"] == pytest.approx(67.35447)
    assert nominal["aggregate"]["head_com_mm"] == pytest.approx(13.71473)

    suite = run_head_mass_suite(None, tmp_path / "suite", smoke=True, seed=0, max_steps=5)
    assert [case["case"] for case in suite["cases"]] == [name for name, _, _ in HEAD_MASS_EVAL_CASES]
    for case in suite["cases"]:
        assert math.isfinite(case["emergency_stop_min_detachment_margin"])
        assert case["scenario_count"] == 5
    saved = json.loads((tmp_path / "suite" / "head_mass_suite.json").read_text())
    assert len(saved["cases"]) == 7


@pytest.mark.parametrize("key", ["emergency_stop_015", "emergency_stop_020"])
def test_emergency_stop_init_keeps_goal_frame_aligned_with_chassis(eval_setup, key) -> None:
    """Regression: initialize_emergency_speed resets the bodies to yaw 0 but
    used to leave initial_yaw at the random reset yaw, rotating the goal."""
    env, _params, _step_jit = eval_setup
    spec = next(spec for spec in scenario_specs() if spec["key"] == key)
    # Pick a seed whose reset yaw is clearly away from 0 so the old bug shows.
    for seed in range(5, 40):
        state, _obs = env.reset(
            jax.random.key(seed),
            goal_pos=jnp.asarray(spec["goal"], dtype=jnp.float32),
            goal_yaw=jnp.asarray(spec["goal_yaw"], dtype=jnp.float32),
            head_yaw_cmd=jnp.asarray(spec["head_yaw"], dtype=jnp.float32),
        )
        if abs(float(state.initial_yaw)) > 0.5:
            break
    assert abs(float(state.initial_yaw)) > 0.5
    fixed = initialize_emergency_speed(env, state, float(spec["entry_speed"]))
    chassis_yaw = float(yaw_from_matrix(fixed.data.xmat[env.bodies["chassis"]]))
    assert float(fixed.initial_yaw) == pytest.approx(chassis_yaw, abs=1e-5)

    # The goal is straight ahead in the odometry frame, so in the world it
    # must lie along the chassis heading.
    world_goal, world_goal_yaw = env._world_goal(fixed)
    shell_xy = np.asarray(fixed.data.xpos[env.bodies["shell"], :2])
    goal_dir = math.atan2(*(np.asarray(world_goal) - shell_xy)[::-1])
    assert math.cos(goal_dir - chassis_yaw) == pytest.approx(1.0, abs=1e-5)

    # A perfectly stopped robot (still at the start pose, aligned) has ~0 heading error.
    heading_error = math.atan2(math.sin(float(world_goal_yaw) - chassis_yaw), math.cos(float(world_goal_yaw) - chassis_yaw))
    assert abs(math.degrees(heading_error)) < 1e-3


def test_accuracy_metrics_exclude_emergency_stops() -> None:
    rows = [
        {"scenario": "drive_000", "kind": "drive", "success": True, "stop_position_error_m": 0.01, "heading_error_deg": 2.0},
        {"scenario": "drive_180", "kind": "drive", "success": False, "stop_position_error_m": 0.27, "heading_error_deg": -40.0},
        {"scenario": "emergency_stop_015", "kind": "emergency_stop", "success": False, "stop_position_error_m": 0.30, "heading_error_deg": -87.0},
    ]
    m = accuracy_metrics(rows)
    assert m["non_emergency_scenario_count"] == 2
    assert m["non_emergency_success_count"] == 1
    assert m["non_emergency_mean_stop_position_error_m"] == pytest.approx(0.14)
    assert m["non_emergency_mean_abs_heading_error_deg"] == pytest.approx(21.0)
    assert m["non_emergency_worst_stop_position_error_m"] == pytest.approx(0.27)
    assert m["non_emergency_worst_stop_scenario"] == "drive_180"
    assert m["non_emergency_scenario_success"] == {"drive_000": True, "drive_180": False}
