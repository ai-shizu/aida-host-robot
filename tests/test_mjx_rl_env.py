from __future__ import annotations

import math

import jax
import jax.numpy as jnp
import numpy as np
import pytest

from simulation.rl.env import ACTION_DIM, CAPTURE_LIMIT_M, OBS_DIM, PARAM_DIM, AidaRLEnv, EnvConfig, sample_mjx_model_batch
from simulation.rl.mjcf import build_model, randomized_model_config


@pytest.fixture(scope="module")
def env() -> AidaRLEnv:
    return AidaRLEnv(EnvConfig(max_episode_steps=30))


def test_mjx_model_builds_and_step_shapes_are_finite(env: AidaRLEnv) -> None:
    assert env.mj_model.nu == 3
    assert env.mj_model.nbody == 7
    state, obs = env.reset(jax.random.key(0))
    assert obs.shape == (OBS_DIM,)
    next_state, next_obs, reward, done, info = env.step(state, jnp.zeros(ACTION_DIM))
    assert next_obs.shape == (OBS_DIM,)
    assert np.all(np.isfinite(np.asarray(next_obs)))
    assert np.all(np.isfinite(np.asarray(next_state.data.qpos)))
    assert np.isfinite(float(reward))
    assert not bool(done)
    assert set(info) >= {"dist", "heading_error", "head_lateral", "detached", "success"}


def test_vectorized_reset_randomization_ranges(env: AidaRLEnv) -> None:
    keys = jax.random.split(jax.random.key(1), 8)
    states, obs = jax.jit(jax.vmap(env.reset))(keys)
    assert obs.shape == (8, OBS_DIM)
    params = np.asarray(states.params)
    assert params.shape == (8, PARAM_DIM)
    checks = [
        (0, 0.90, 1.25),
        (1, -0.001, 0.001),
        (2, 0.030, 0.120),
        (3, 0.75, 1.15),
        (4, 0.001, 0.010),
    ]
    for index, low, high in checks:
        assert np.all(params[:, index] >= low - 1e-6)
        assert np.all(params[:, index] <= high + 1e-6)


def test_batched_contact_randomized_models_step(env: AidaRLEnv) -> None:
    models = sample_mjx_model_batch(4, seed=9, variant_count=2)
    keys = jax.random.split(jax.random.key(9), 4)
    states, obs = jax.jit(env.batch_reset)(keys, models)
    assert obs.shape == (4, OBS_DIM)
    step = jax.jit(env.batch_step)
    infos = None
    for _ in range(10):
        states, obs, rewards, dones, infos = step(states, jnp.zeros((4, ACTION_DIM)), models)
    assert obs.shape == (4, OBS_DIM)
    assert np.all(np.isfinite(np.asarray(rewards)))
    assert not np.any(np.asarray(dones))
    assert not np.any(np.asarray(infos["detached"]))
    assert np.max(np.asarray(infos["head_lateral"])) < 0.005


def test_detachment_is_detected_from_excess_lateral_offset(env: AidaRLEnv) -> None:
    from mujoco import mjx

    state, _obs = env.reset(jax.random.key(2))
    qpos = state.data.qpos
    head_adr = env.qposadr["head_free"]
    qpos = qpos.at[head_adr].add(CAPTURE_LIMIT_M + 0.010)
    data = mjx.forward(env.model, state.data.replace(qpos=qpos))
    state = state._replace(data=data)
    _next_state, _obs, reward, done, info = env.step(state, jnp.zeros(ACTION_DIM))
    assert bool(info["detached"])
    assert bool(done)
    assert float(reward) < -10.0


def test_model_level_randomization_ranges() -> None:
    config = randomized_model_config(3)
    assert 0.097 <= config.ballast_mass_kg <= 0.160
    assert 0.8 * 0.70 <= config.wheel_friction <= 0.8 * 1.20
    assert 0.002 * 0.70 <= config.contact_solref_timeconst_s <= 0.002 * 1.30
    assert 0.85 <= config.contact_solimp_scale <= 1.15
    assert 0.95 <= config.mass_inertia_scale <= 1.05
    assert 0.03 * 0.75 <= config.servo_max_torque_nm <= 0.03 * 1.15
    model = build_model(config)
    assert model.nu == 3
    assert np.all(np.abs(model.actuator_forcerange[:2]) <= 0.003 + 1e-9)
