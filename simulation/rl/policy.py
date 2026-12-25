"""Small NumPy/JAX policy network shared by PPO, evaluation, and C++ export."""

from __future__ import annotations

import jax
import jax.numpy as jnp

OBS_SCALES = jnp.asarray(
    [
        0.5, 0.5,
        1.0, 1.0, 0.5,
        0.3, 0.3, 5.0,
        0.7, 0.7,
        0.025, 0.025,
        1.0, 1.0, 5.0,
        25.0, 25.0,
        3.14159265, 10.0,
        1.0, 1.0, 1.0,
        1.5, 0.035,
        1.0,
        0.2,
    ],
    dtype=jnp.float32,
)


def normalize_obs(obs):
    return obs / OBS_SCALES


def init_policy(rng, obs_dim: int, action_dim: int, hidden_dim: int = 64):
    keys = jax.random.split(rng, 5)

    def orthogonal(key, shape):
        return jax.nn.initializers.orthogonal()(key, shape, dtype=jnp.float32)

    return {
        "w1": orthogonal(keys[0], (obs_dim, hidden_dim)),
        "b1": jnp.zeros((hidden_dim,), dtype=jnp.float32),
        "w2": orthogonal(keys[1], (hidden_dim, hidden_dim)),
        "b2": jnp.zeros((hidden_dim,), dtype=jnp.float32),
        "wa": orthogonal(keys[2], (hidden_dim, action_dim)) * 0.05,
        "ba": jnp.zeros((action_dim,), dtype=jnp.float32),
        "wv": orthogonal(keys[3], (hidden_dim, 1)) * 0.05,
        "bv": jnp.zeros((1,), dtype=jnp.float32),
        "logstd": jnp.full((action_dim,), -1.6, dtype=jnp.float32),
    }


def policy_mean_value(params, obs):
    x = normalize_obs(obs)
    h = jnp.tanh(x @ params["w1"] + params["b1"])
    h = jnp.tanh(h @ params["w2"] + params["b2"])
    mean = jnp.tanh(h @ params["wa"] + params["ba"])
    value = (h @ params["wv"] + params["bv"])[..., 0]
    return mean, value, h


def sample_action(params, obs, rng):
    mean, value, _hidden = policy_mean_value(params, obs)
    noise = jax.random.normal(rng, mean.shape)
    raw = mean + noise * jnp.exp(params["logstd"])
    return jnp.clip(raw, -1.0, 1.0), raw, mean, value


def gaussian_log_prob(params, raw_action, mean):
    logstd = params["logstd"]
    var = jnp.exp(2.0 * logstd)
    return (-0.5 * jnp.sum(jnp.square(raw_action - mean) / var + 2.0 * logstd + jnp.log(2.0 * jnp.pi), axis=-1))


def deterministic_action(params, obs):
    mean, _value, _hidden = policy_mean_value(params, obs)
    return mean
