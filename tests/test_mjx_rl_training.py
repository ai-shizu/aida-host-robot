from __future__ import annotations

import jax
import jax.numpy as jnp
import numpy as np

from simulation.rl.env import ACTION_DIM, OBS_DIM
from simulation.rl.policy import init_policy
from simulation.rl.ppo import compute_gae, flatten_time_batch, make_optimizer, ppo_update
from simulation.rl.train import load_checkpoint, save_checkpoint


def synthetic_batch(time_steps: int = 4, envs: int = 3):
    rng = np.random.default_rng(0)
    obs = rng.normal(size=(time_steps, envs, OBS_DIM)).astype(np.float32)
    actions = rng.uniform(-1, 1, size=(time_steps, envs, ACTION_DIM)).astype(np.float32)
    means = np.zeros_like(actions)
    return {
        "obs": jnp.asarray(obs),
        "actions": jnp.asarray(actions),
        "raw_actions": jnp.asarray(actions),
        "means": jnp.asarray(means),
        "values": jnp.zeros((time_steps, envs), dtype=jnp.float32),
        "logprobs": jnp.zeros((time_steps, envs), dtype=jnp.float32),
        "rewards": jnp.asarray(rng.normal(size=(time_steps, envs)).astype(np.float32)),
        "dones": jnp.zeros((time_steps, envs), dtype=bool),
        "detached": jnp.zeros((time_steps, envs), dtype=bool),
        "success": jnp.zeros((time_steps, envs), dtype=bool),
    }


def test_ppo_one_update_changes_finite_parameters() -> None:
    params = init_policy(jax.random.key(0), OBS_DIM, ACTION_DIM, hidden_dim=32)
    transitions = synthetic_batch()
    advantages, returns = compute_gae(
        transitions["rewards"], transitions["values"], transitions["dones"], jnp.zeros(3), 0.99, 0.95
    )
    assert advantages.shape == (4, 3)
    flat = flatten_time_batch(transitions)
    assert flat["obs"].shape == (12, OBS_DIM)
    optimizer = make_optimizer(1e-3)
    opt_state = optimizer.init(params)
    updated, _opt_state, metrics = jax.jit(
        lambda p, os: ppo_update(p, os, optimizer, transitions, advantages, returns, epochs=1)
    )(params, opt_state)
    assert np.isfinite(float(metrics["loss"]))
    assert not np.array_equal(np.asarray(params["w1"]), np.asarray(updated["w1"]))
    assert np.all(np.isfinite(np.asarray(updated["w1"])))


def test_checkpoint_round_trip(tmp_path) -> None:
    params = init_policy(jax.random.key(1), OBS_DIM, ACTION_DIM, hidden_dim=32)
    path = tmp_path / "checkpoint.pkl"
    save_checkpoint(path, params, {"test": True})
    loaded, metadata = load_checkpoint(path)
    assert metadata["test"] is True
    assert path.with_suffix(".npz").exists()
    np.testing.assert_allclose(np.asarray(loaded["w1"]), np.asarray(params["w1"]), rtol=0, atol=0)
