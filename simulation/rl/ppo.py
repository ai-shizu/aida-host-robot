"""Self-contained PPO implementation using plain JAX and Optax."""

from __future__ import annotations

from typing import Any

import jax
import jax.numpy as jnp
import optax

from .policy import gaussian_log_prob, policy_mean_value, sample_action


def rollout_scan(env, params, initial_states, initial_obs, rng, num_steps: int, models=None):
    """Collect a fixed-length vectorized rollout inside one lax.scan."""

    def one_step(carry, _unused):
        states, obs, rng = carry
        rng, action_key = jax.random.split(rng)
        action_keys = jax.random.split(action_key, obs.shape[0])
        actions, raw_actions, means, values = jax.vmap(sample_action, in_axes=(None, 0, 0))(params, obs, action_keys)
        logprobs = jax.vmap(gaussian_log_prob, in_axes=(None, 0, 0))(params, raw_actions, means)
        if models is None:
            next_states, next_obs, rewards, dones, infos = jax.vmap(env.step)(states, actions)
        else:
            next_states, next_obs, rewards, dones, infos = jax.vmap(env.step, in_axes=(0, 0, 0))(states, actions, models)
        transition = {
            "obs": obs,
            "actions": actions,
            "raw_actions": raw_actions,
            "means": means,
            "values": values,
            "logprobs": logprobs,
            "rewards": rewards,
            "dones": dones,
            "detached": infos["detached"],
            "success": infos["success"],
        }
        return (next_states, next_obs, rng), transition

    (last_states, last_obs, _rng), transitions = jax.lax.scan(
        one_step,
        (initial_states, initial_obs, rng),
        None,
        length=num_steps,
    )
    _mean, last_values, _hidden = jax.vmap(policy_mean_value, in_axes=(None, 0))(params, last_obs)
    return transitions, last_values, last_states, last_obs


def compute_gae(rewards, values, dones, last_values, gamma: float, lam: float):
    next_values = jnp.concatenate([values[1:], last_values[None, :]], axis=0)
    nonterminal = 1.0 - dones.astype(jnp.float32)
    deltas = rewards + gamma * next_values * nonterminal - values

    def backward(adv_next, inputs):
        delta, nonterm = inputs
        adv = delta + gamma * lam * nonterm * adv_next
        return adv, adv

    _last, advantages_rev = jax.lax.scan(
        backward,
        jnp.zeros_like(last_values),
        (deltas[::-1], nonterminal[::-1]),
    )
    advantages = advantages_rev[::-1]
    returns = advantages + values
    return advantages, returns


def flatten_time_batch(tree):
    return jax.tree.map(lambda x: jnp.reshape(x, (x.shape[0] * x.shape[1],) + x.shape[2:]), tree)


def ppo_update(
    params,
    opt_state,
    optimizer,
    transitions,
    advantages,
    returns,
    *,
    epochs: int = 4,
    clip_coef: float = 0.2,
    value_coef: float = 0.5,
    entropy_coef: float = 0.003,
    max_grad_norm: float = 0.5,
):
    batch = flatten_time_batch(transitions)
    advantages = advantages.reshape((-1,)).astype(jnp.float32)
    returns = returns.reshape((-1,)).astype(jnp.float32)
    advantages = (advantages - jnp.mean(advantages)) / (jnp.std(advantages) + 1e-6)

    def loss_fn(current):
        means, values, _hidden = policy_mean_value(current, batch["obs"])
        logp = gaussian_log_prob(current, batch["raw_actions"], means)
        old_logp = batch["logprobs"]
        ratio = jnp.exp(logp - old_logp)
        pg1 = -advantages * ratio
        pg2 = -advantages * jnp.clip(ratio, 1.0 - clip_coef, 1.0 + clip_coef)
        policy_loss = jnp.mean(jnp.maximum(pg1, pg2))
        value_loss = jnp.mean(jnp.square(values - returns))
        entropy = jnp.sum(current["logstd"] + 0.5 * jnp.log(2.0 * jnp.pi * jnp.e), axis=-1)
        entropy_loss = -jnp.mean(entropy)
        total = policy_loss + value_coef * value_loss + entropy_coef * entropy_loss
        approx_kl = jnp.mean((ratio - 1.0) - jnp.log(ratio))
        return total, {
            "policy_loss": policy_loss,
            "value_loss": value_loss,
            "entropy": -entropy_loss,
            "approx_kl": approx_kl,
        }

    def one_epoch(carry, _unused):
        current, opt_state = carry
        (loss, metrics), grads = jax.value_and_grad(loss_fn, has_aux=True)(current)
        grad_norm = optax.tree.norm(grads)
        scale = jnp.minimum(1.0, max_grad_norm / (grad_norm + 1e-8))
        grads = jax.tree.map(lambda g: g * scale, grads)
        updates, opt_state = optimizer.update(grads, opt_state, current)
        current = optax.apply_updates(current, updates)
        return (current, opt_state), {**metrics, "loss": loss, "grad_norm": grad_norm}

    (params, opt_state), metrics = jax.lax.scan(one_epoch, (params, opt_state), None, length=epochs)
    metrics = jax.tree.map(jnp.mean, metrics)
    return params, opt_state, metrics


def make_optimizer(learning_rate: float = 3e-4):
    return optax.adam(learning_rate)


def checkpoint_to_numpy(params) -> dict[str, Any]:
    import numpy as np

    return jax.tree.map(lambda x: np.asarray(x), params)
