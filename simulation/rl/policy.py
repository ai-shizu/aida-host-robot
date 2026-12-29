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

GRU_PARAM_KEYS = ("gru_wx", "gru_wh", "gru_b", "gru_out")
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


TRAINABLE_ACTOR_KEYS = ACTOR_PARAM_KEYS + GRU_PARAM_KEYS


def add_gru(params, seed: int = 0, units: int = 64):
    """Attach a residual GRU whose zero output initially preserves the actor."""
    if units < 1:
        raise ValueError("GRU units must be positive")
    k1, k2 = jax.random.split(jax.random.fold_in(jax.random.key(seed), 1900))
    init = jax.nn.initializers.orthogonal(0.5)
    out = dict(params)
    out["gru_wx"] = init(k1, (26, 3 * units), dtype=jnp.float32)
    out["gru_wh"] = init(k2, (units, 3 * units), dtype=jnp.float32)
    # Positive update-gate bias starts with a moderately persistent memory.
    bias = jnp.zeros((3, units), dtype=jnp.float32).at[0].set(1.0)
    out["gru_b"] = bias.reshape(-1)
    out["gru_out"] = jnp.zeros((units, 3), dtype=jnp.float32)
    out["vgru_out"] = jnp.zeros((units, 1), dtype=jnp.float32)
    return out


def gru_step(params, obs):
    x = normalize_obs(obs[..., :26])
    units = params["gru_wh"].shape[0]
    if obs.shape[-1] == 26:
        prev = jnp.zeros(obs.shape[:-1] + (units,), dtype=x.dtype)
    else:
        prev = obs[..., 26:]
    gx = x @ params["gru_wx"] + params["gru_b"]
    gh = prev @ params["gru_wh"]
    zx, rx, nx = jnp.split(gx, 3, axis=-1)
    zh, rh, nh = jnp.split(gh, 3, axis=-1)
    z = jax.nn.sigmoid(zx + zh)
    r = jax.nn.sigmoid(rx + rh)
    n = jnp.tanh(nx + r * nh)
    return z * prev + (1.0 - z) * n


def pack_recurrent(params, obs, hidden=None):
    if "gru_wx" not in params:
        return obs
    obs = obs[..., :26]
    if hidden is None:
        hidden = jnp.zeros(obs.shape[:-1] + (params["gru_wh"].shape[0],), dtype=obs.dtype)
    return jnp.concatenate([obs, hidden], axis=-1)


def advance_recurrent(params, obs, next_obs, done):
    hidden = gru_step(params, obs)
    hidden = jnp.where(done[..., None], jnp.zeros_like(hidden), hidden)
    return pack_recurrent(params, next_obs, hidden)


def policy_mean_value(params, obs):
    recurrent = "gru_wx" in params
    if recurrent:
        memory = gru_step(params, obs)
        obs = obs[..., :26]
    x = normalize_obs(obs)
    h = jnp.tanh(x @ params["w1"] + params["b1"])
    h = jnp.tanh(h @ params["w2"] + params["b2"])
    logits = h @ params["wa"] + params["ba"]
    if recurrent:
        logits = logits + memory @ params["gru_out"]
    mean = jnp.tanh(logits)
    if "vw1" in params:
        vh = jnp.tanh(x @ params["vw1"] + params["vb1"])
        vh = jnp.tanh(vh @ params["vw2"] + params["vb2"])
        value = (vh @ params["wv"] + params["bv"])[..., 0]
        if recurrent:
            value = value + (jax.lax.stop_gradient(memory) @ params["vgru_out"])[..., 0]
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
