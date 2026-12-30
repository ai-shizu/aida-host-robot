"""Unit tests for Run #21 reward fixes, horizon config, and gate."""

from __future__ import annotations

import copy
import dataclasses
import json
from pathlib import Path

import jax
import jax.numpy as jnp
import pytest

from simulation.rl.env import ACTION_DIM, AidaRLEnv
from simulation.rl.run21 import (
    ALL_GATE_MASSES_G,
    RUN21_EVAL_MAX_STEPS,
    gate_report_run21,
    run21_env_config,
    suite_score_run21,
)

BASELINE_DOC = json.loads(
    (Path(__file__).resolve().parents[1] / "simulation/rl/baselines/run16_head_mass_suite_v4_cpu_seed0.json").read_text()
)
BASELINE = BASELINE_DOC["suite"] if "suite" in BASELINE_DOC else BASELINE_DOC


def _suite_from(base: dict, **overrides) -> dict:
    out = copy.deepcopy(base)
    for case in out["cases"]:
        case.setdefault("emergency_stop_max_braking_distance_m", 0.05)
        for key, fn in overrides.items():
            case[key] = fn(case) if callable(fn) else fn
    return out


def test_run21_env_config_matches_diagnosed_fixes() -> None:
    cfg = run21_env_config()
    assert cfg.max_episode_steps == RUN21_EVAL_MAX_STEPS == 600
    assert cfg.terminate_on_success is False
    assert cfg.success_bonus_once is True
    assert cfg.head_lateral_safe_m == pytest.approx(0.010)
    assert cfg.head_lateral_excess_weight == pytest.approx(4.0)
    assert cfg.near_goal_speed_penalty_distance_m == pytest.approx(0.10)
    assert cfg.near_goal_speed_penalty_weight == pytest.approx(1.2)
    assert cfg.brake_profile_distance_m == pytest.approx(0.16)
    assert cfg.cruise_zero_distance_m == pytest.approx(0.06)
    assert cfg.cruise_speed_reward_weight == pytest.approx(1.5)


def test_success_bonus_once_stops_stationary_reward_explosion() -> None:
    cfg_once = run21_env_config(max_episode_steps=40)
    cfg_repeat = dataclasses.replace(cfg_once, success_bonus_once=False)
    env_repeat = AidaRLEnv(cfg_repeat)
    env_once = AidaRLEnv(cfg_once)
    zero = jnp.zeros(ACTION_DIM, dtype=jnp.float32)

    s_rep, _ = env_repeat.reset(jax.random.key(0), goal_pos=jnp.asarray((0.0, 0.0)), goal_yaw=jnp.float32(0.0), head_yaw_cmd=jnp.float32(0.0))
    s_once, _ = env_once.reset(jax.random.key(0), goal_pos=jnp.asarray((0.0, 0.0)), goal_yaw=jnp.float32(0.0), head_yaw_cmd=jnp.float32(0.0))
    r_rep = 0.0
    r_once = 0.0
    for _ in range(25):
        s_rep, _, rr, _, _ = env_repeat.step(s_rep, zero)
        s_once, _, ro, _, _ = env_once.step(s_once, zero)
        r_rep += float(rr)
        r_once += float(ro)
    # After settling, env_repeat pays +40 every step (~11 * 40 = 440 extra); env_once pays +40 once.
    assert r_rep - r_once >= 360.0
    assert bool(s_once.success) is True


def test_run21_gate_requires_strict_success_and_worst_stop_improvement() -> None:
    base = _suite_from(BASELINE)
    # Baseline itself must FAIL because success_count is not strictly greater and worst_stop not strictly better
    rep_self = gate_report_run21(base, base)
    assert rep_self["pass"] is False

    # Passing candidate: 0 detachments everywhere, higher success_count, better worst_stop, no e-stop regression
    good = _suite_from(
        base,
        detachment_count=0,
        emergency_stop_detached_count=0,
        non_emergency_mean_stop_position_error_m=0.09,
        non_emergency_mean_abs_heading_error_deg=12.0,
        non_emergency_success_count=lambda c: int(c["non_emergency_success_count"]) + 4,
        non_emergency_worst_stop_position_error_m=lambda c: float(c["non_emergency_worst_stop_position_error_m"]) - 0.10,
    )
    assert gate_report_run21(good, base)["pass"] is True
    assert suite_score_run21(good, True) < suite_score_run21(base, False)

    # Detachment at 46.16 g fails gate (all 6 masses enforced)
    det_46 = _suite_from(good, detachment_count=lambda c: 1 if abs(c["head_mass_g"] - 46.16) < 0.05 else 0)
    assert gate_report_run21(det_46, base)["pass"] is False

    # E-stop braking distance regression fails gate
    bad_brake = _suite_from(good, emergency_stop_max_braking_distance_m=0.09)
    assert gate_report_run21(bad_brake, base)["pass"] is False

    # Same success count (not strictly greater) fails gate
    tied_succ = _suite_from(good, non_emergency_success_count=lambda c: int(c["non_emergency_success_count"]) - 4)
    assert gate_report_run21(tied_succ, base)["pass"] is False

    # Worse worst-case stop fails gate
    bad_worst = _suite_from(good, non_emergency_worst_stop_position_error_m=0.35)
    assert gate_report_run21(bad_worst, base)["pass"] is False
    assert len(ALL_GATE_MASSES_G) == 6
