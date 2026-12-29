import hashlib
import subprocess
from pathlib import Path

import jax
import jax.numpy as jnp
import numpy as np
import pytest

from simulation.rl.export_cpp import export_policy
from simulation.rl.policy import deterministic_action
from simulation.rl.warmstart_run16 import SOURCE, SOURCE_SHA256, load_run16_actor

ROOT = Path(__file__).resolve().parents[1]


def test_run18_warm_start_reproduces_run16_export(tmp_path):
    from simulation.rl.train import save_checkpoint

    params = load_run16_actor()
    assert hashlib.sha256(SOURCE.read_bytes()).hexdigest() == SOURCE_SHA256
    assert params["w1"].shape == (26, 64)
    checkpoint = tmp_path / "checkpoint.pkl"
    save_checkpoint(checkpoint, params, {})
    export_policy(checkpoint, tmp_path / "export")
    # Optimizer/critic are not part of the firmware export; actor must be identical.
    assert (tmp_path / "export" / "aida_policy.hpp").read_bytes() == SOURCE.read_bytes()
    action = deterministic_action(params, jnp.zeros((26,), dtype=jnp.float32))
    assert np.all(np.isfinite(np.asarray(action)))


def test_run18_rejects_changed_source(tmp_path):
    changed = tmp_path / "changed.hpp"
    changed.write_bytes(SOURCE.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="checksum"):
        load_run16_actor(changed)


def test_run18_critic_warmup_preserves_actor():
    from simulation.rl.policy import ACTOR_PARAM_KEYS
    from simulation.rl.ppo import make_optimizer, rollout_scan, compute_gae, ppo_update
    from simulation.rl.env import AidaRLEnv, EnvConfig

    params = load_run16_actor()
    env = AidaRLEnv(EnvConfig(max_episode_steps=4))
    keys = jax.random.split(jax.random.key(0), 2)
    states, obs = jax.vmap(env.reset)(keys)
    # Use the same rollout entry point as training.
    transitions, last_values, _, _ = rollout_scan(
        env, params, states, obs, jax.random.key(1), 2
    )
    advantages, returns = compute_gae(
        transitions["rewards"], transitions["values"], transitions["dones"],
        last_values, gamma=0.995, lam=0.95,
    )
    optimizer = make_optimizer(5e-5)
    updated, _, _ = ppo_update(
        params, optimizer.init(params), optimizer, transitions, advantages, returns,
        epochs=1, num_minibatches=1, rng=jax.random.key(2), freeze_actor=True,
    )
    for key in ACTOR_PARAM_KEYS:
        np.testing.assert_allclose(np.asarray(updated[key]), np.asarray(params[key]), rtol=0, atol=0)
    assert any(
        not np.array_equal(np.asarray(updated[k]), np.asarray(params[k]))
        for k in params if k not in ACTOR_PARAM_KEYS
    )


def test_run18_conflicting_initialization_fails(tmp_path):
    from simulation.rl.train import main

    with pytest.raises(ValueError, match="mutually exclusive"):
        main(["--warm-start-run16", "--checkpoint", "unused.pkl", "--output", str(tmp_path)])


def test_run18_widening_preserves_run16_actions(tmp_path):
    from simulation.rl.train import save_checkpoint

    base = load_run16_actor(hidden_dim=64)
    wide = load_run16_actor(hidden_dim=256)
    assert wide["w1"].shape == (26, 256)
    assert wide["w2"].shape == (256, 256)
    assert wide["vw2"].shape == (256, 256)
    obs = jnp.asarray(np.random.default_rng(1).normal(size=(8, 26)), dtype=jnp.float32) * 0.1
    np.testing.assert_allclose(
        np.asarray(jax.vmap(deterministic_action, in_axes=(None, 0))(wide, obs)),
        np.asarray(jax.vmap(deterministic_action, in_axes=(None, 0))(base, obs)),
        atol=1e-6, rtol=1e-6,
    )
    checkpoint = tmp_path / "wide.pkl"
    save_checkpoint(checkpoint, wide, {})
    info = export_policy(checkpoint, tmp_path / "wide")
    assert info["hidden_dim"] == 256
    from simulation.rl.export_cpp import compile_and_run
    ok, message = compile_and_run(tmp_path / "wide")
    assert ok, message
