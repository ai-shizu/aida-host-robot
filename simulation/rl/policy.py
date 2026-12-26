"""Small NumPy/JAX policy network shared by PPO, evaluation, and C++ export."""

from __future__ import annotations

import jax
import jax.numpy as jnp

OBS_SCALES = jnp.asarray(
    [
        0.5, 0.5, 1.0, 1.0, 0.5,
        0.3, 5.0,
        5.0, 5.0, 5.0,
        0.7, 0.7,
        10.0, 10.0, 10.0,
        25.0, 25.0,
        3.14159265, 10.0,
        1.0, 1.0, 1.0,
        0.2,
        1.0, 1.0, 1.0,
    ],
    dtype=jnp.float32,
)

ACTOR_PARAM_KEYS = ("w1", "b1", "w2", "b2", "wa", "ba", "logstd")
CRITIC_PARAM_KEYS = ("vw1", "vb1", "vw2", "vb2", "wv", "bv")


def normalize_obs(obs):
    return obs / OBS_SCALES


def init_policy(rng, obs_dim: int, action_dim: int, hidden_dim: int = 64):
    keys = jax.random.split(rng, 7)

    def orthogonal(key, shape):
        return jax.nn.initializers.orthogonal()(key, shape, dtype=jnp.float32)

    return {
        # Actor MLP (exported directly to firmware/body/rl_policy/aida_policy.hpp)
        "w1": orthogonal(keys[0], (obs_dim, hidden_dim)),
        "b1": jnp.zeros((hidden_dim,), dtype=jnp.float32),
        "w2": orthogonal(keys[1], (hidden_dim, hidden_dim)),
        "b2": jnp.zeros((hidden_dim,), dtype=jnp.float32),
        "wa": orthogonal(keys[2], (hidden_dim, action_dim)) * 0.05,
        "ba": jnp.zeros((action_dim,), dtype=jnp.float32),
        # Run #10: moderate exploration (std ~ 0.50) to avoid clipping-driven
        # tanh saturation at +/-1.0 under the 14 rad/s rescaled action space.
        "logstd": jnp.full((action_dim,), -0.7, dtype=jnp.float32),
        # Separate critic MLP so value-loss gradients never corrupt the actor trunk.
        "vw1": orthogonal(keys[3], (obs_dim, hidden_dim)),
        "vb1": jnp.zeros((hidden_dim,), dtype=jnp.float32),
        "vw2": orthogonal(keys[4], (hidden_dim, hidden_dim)),
        "vb2": jnp.zeros((hidden_dim,), dtype=jnp.float32),
        "wv": orthogonal(keys[5], (hidden_dim, 1)) * 0.1,
        "bv": jnp.zeros((1,), dtype=jnp.float32),
    }


def policy_mean_value(params, obs):
    x = normalize_obs(obs)
    h = jnp.tanh(x @ params["w1"] + params["b1"])
    h = jnp.tanh(h @ params["w2"] + params["b2"])
    mean = jnp.tanh(h @ params["wa"] + params["ba"])
    if "vw1" in params:
        vh = jnp.tanh(x @ params["vw1"] + params["vb1"])
        vh = jnp.tanh(vh @ params["vw2"] + params["vb2"])
        value = (vh @ params["wv"] + params["bv"])[..., 0]
    else:
        value = (h @ params["wv"] + params["bv"])[..., 0]
    return mean, value, h


def sample_action(params, obs, rng):
    mean, value, _hidden = policy_mean_value(params, obs)
    noise = jax.random.normal(rng, mean.shape)
    logstd = jnp.clip(params["logstd"], -2.0, -0.2)
    raw = mean + noise * jnp.exp(logstd)
    return jnp.clip(raw, -1.0, 1.0), raw, mean, value


def gaussian_log_prob(params, raw_action, mean):
    logstd = jnp.clip(params["logstd"], -2.0, -0.2)
    var = jnp.exp(2.0 * logstd)
    return (-0.5 * jnp.sum(jnp.square(raw_action - mean) / var + 2.0 * logstd + jnp.log(2.0 * jnp.pi), axis=-1))


def deterministic_action(params, obs):
    mean, _value, _hidden = policy_mean_value(params, obs)
    return mean
