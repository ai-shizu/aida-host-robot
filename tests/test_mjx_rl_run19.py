import copy

import jax
import jax.numpy as jnp
import numpy as np

from simulation.rl.evaluate import HEAD_MASS_EVAL_CASES
from simulation.rl.policy import TRAINABLE_ACTOR_KEYS as ACTOR_PARAM_KEYS, add_gru, advance_recurrent, deterministic_action, gru_step, pack_recurrent
from simulation.rl.run19 import can_run_parallel, promotion_decision, selection_key
from simulation.rl.warmstart_run16 import load_run16_actor


def test_run19_model_ranges():
    import mujoco
    from simulation.rl.mjcf import build_model, run19_model_config

    for seed in range(8):
        c = run19_model_config(seed)
        assert 0.70 <= c.floor_friction <= 1.30
        assert 0.63 <= c.shell_friction <= 1.17
        assert 0.046 <= c.head_mass_kg <= 0.066
        assert 0.0100 <= c.head_com_above_shell_top_m <= 0.0145
        assert 0.0343 * 0.70 - 1e-9 <= c.motor_max_torque_nm <= 0.0343 * 1.20 + 1e-9
        assert c.head_magnet_face_below_com_m == c.head_com_above_shell_top_m
    c = run19_model_config(0)
    m = build_model(c)
    floor = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, "floor")
    shell = mujoco.mj_name2id(m, mujoco.mjtObj.mjOBJ_GEOM, "shell_outer")
    pair = next(i for i in range(m.npair) if {int(m.pair_geom1[i]), int(m.pair_geom2[i])} == {floor, shell})
    np.testing.assert_allclose(m.pair_friction[pair, :2], c.floor_friction * c.shell_friction, rtol=1e-5)


def test_run19_gru_preserves_warm_start_and_exports(tmp_path):
    from simulation.rl.export_cpp import compile_and_run, export_policy
    from simulation.rl.train import save_checkpoint

    base = load_run16_actor(seed=0, hidden_dim=256)
    p = add_gru(base, seed=0, units=64)
    obs = jnp.asarray(np.random.default_rng(0).normal(size=(26,)), dtype=jnp.float32) * 0.1
    np.testing.assert_allclose(deterministic_action(p, obs), deterministic_action(base, obs), atol=1e-7)
    p["gru_out"] = jnp.full_like(p["gru_out"], 0.02)
    first = advance_recurrent(p, obs, obs, jnp.asarray(False))
    assert first.shape == (90,)
    assert float(jnp.max(jnp.abs(first[26:]))) > 0
    done = advance_recurrent(p, first, obs, jnp.asarray(True))
    np.testing.assert_array_equal(done[26:], np.zeros(64))
    ckpt = tmp_path / "p.pkl"
    save_checkpoint(ckpt, p, {})
    export_policy(ckpt, tmp_path / "export")
    ok, message = compile_and_run(tmp_path / "export")
    assert ok, message
    assert "AIDA_POLICY_RECURRENT" in (tmp_path / "export/aida_policy.hpp").read_text()


def test_run19_environment_and_training():
    from simulation.rl.env import AidaRLEnv, EnvConfig
    from simulation.rl.ppo import compute_gae, make_optimizer, ppo_update, rollout_scan

    env = AidaRLEnv(EnvConfig(max_episode_steps=3, advanced_dr=True))
    keys = jax.random.split(jax.random.key(3), 3)
    states, obs = jax.vmap(env.reset)(keys)
    magnets = np.asarray(states.params[:, 0]) / 1.041
    assert np.all((magnets >= 0.85 - 1e-6) & (magnets <= 1.15 + 1e-6))
    dr = np.asarray(states.dr)
    assert np.all(np.isin(dr[:, 0], [0, 1, 2]))
    assert np.all((dr[:, 1] >= 0) & (dr[:, 1] <= 0.04))
    assert np.all(np.abs(dr[:, 3:6]) <= 0.02 + 1e-7)

    state = jax.tree.map(lambda x: x[0], states)
    state = state._replace(dr=state.dr.at[0].set(1.0).at[1].set(0.04))
    step = jax.jit(env.step)
    s1, o1, _, _, _ = step(state, jnp.asarray([1.0, 1.0, 0.0]))
    np.testing.assert_allclose(s1.smoothed_action, 0.0)
    np.testing.assert_allclose(s1.motor_state, 0.0)
    s2, o2, _, _, _ = step(s1, jnp.asarray([1.0, 1.0, 0.0]))
    assert float(s2.smoothed_action[0]) > float(s2.motor_state[0]) > 0
    assert np.all(np.isfinite(np.asarray(o2)))

    p = add_gru(load_run16_actor(hidden_dim=64), units=64)
    tr, last, _, last_obs = rollout_scan(env, p, states, obs, jax.random.key(1), 4)
    assert last_obs.shape == (3, 90)
    adv, ret = compute_gae(tr["rewards"], tr["values"], tr["dones"], last, gamma=0.995, lam=0.95)
    opt = make_optimizer(5e-5)
    frozen, _, _ = ppo_update(p, opt.init(p), opt, tr, adv, ret, epochs=1, num_minibatches=1, freeze_actor=True)
    for k in ACTOR_PARAM_KEYS:
        np.testing.assert_array_equal(frozen[k], p[k])
    updated, _, metrics = ppo_update(p, opt.init(p), opt, tr, adv, ret, epochs=1, num_minibatches=1)
    assert np.isfinite(float(metrics["loss"]))
    assert not np.array_equal(np.asarray(updated["gru_out"]), np.asarray(p["gru_out"]))


def suite(stop=0.12, heading=20.0, detached=0):
    return {"smoke": False, "cases": [
        {"head_mass_g": mass * 1000, "scenario_count": 14, "detachment_count": detached,
         "emergency_stop_count": 2, "emergency_stop_detached_count": 0,
         "mean_stop_position_error_m": stop, "mean_abs_heading_error_deg": heading}
        for _, mass, _ in HEAD_MASS_EVAL_CASES
    ]}


def test_run19_selection_and_promotion_gate():
    good = suite()
    baseline = suite(stop=0.20, heading=38.0)
    bad = suite(stop=0.05, heading=10.0, detached=1)
    assert selection_key(good) < selection_key(bad)
    assert promotion_decision(good, baseline, baseline)["eligible"]
    assert not promotion_decision(good, baseline, None)["eligible"]
    assert not promotion_decision(good, baseline, suite(stop=0.10, heading=10))["eligible"]
    assert not promotion_decision(bad, baseline, baseline)["eligible"]
    assert not promotion_decision(suite(stop=0.16), baseline, baseline)["eligible"]
    missing = copy.deepcopy(good)
    missing["cases"].pop()
    assert not promotion_decision(missing, baseline, baseline)["eligible"]
    assert can_run_parallel(3000, 16384, 3)
    assert not can_run_parallel(6000, 16384, 3)
