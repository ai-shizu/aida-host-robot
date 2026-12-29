"""Self-contained PPO implementation using plain JAX and Optax."""

from __future__ import annotations

from typing import Any

import jax
import jax.numpy as jnp
import optax

from .policy import ACTOR_PARAM_KEYS, gaussian_log_prob, policy_mean_value, sample_action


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
            "speed": infos["speed"],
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


def _choose_minibatch_count(batch_size: int, requested: int) -> int:
    requested = max(1, min(int(requested), int(batch_size)))
    for count in range(requested, 0, -1):
        if batch_size % count == 0:
            return count
    return 1


def _clip_actor_critic_grads(grads: dict[str, jax.Array], max_grad_norm: float):
    """Clip actor and critic gradients independently so value spikes never crush policy updates."""
    actor_keys = {k for k in grads if k in ACTOR_PARAM_KEYS}
    actor_sq = sum(jnp.sum(jnp.square(v)) for k, v in grads.items() if k in actor_keys)
    critic_sq = sum(jnp.sum(jnp.square(v)) for k, v in grads.items() if k not in actor_keys)
    actor_norm = jnp.sqrt(actor_sq + 1e-12)
    critic_norm = jnp.sqrt(critic_sq + 1e-12)
    actor_scale = jnp.minimum(1.0, max_grad_norm / (actor_norm + 1e-8))
    critic_scale = jnp.minimum(1.0, max_grad_norm / (critic_norm + 1e-8))
    clipped = {
        k: (v * actor_scale if k in actor_keys else v * critic_scale)
        for k, v in grads.items()
    }
    return clipped, actor_norm, critic_norm


def ppo_update(
    params,
    opt_state,
    optimizer,
    transitions,
    advantages,
    returns,
    *,
    epochs: int = 6,
    num_minibatches: int = 16,
    clip_coef: float = 0.2,
    value_coef: float = 0.5,
    entropy_coef: float = 0.005,
    max_grad_norm: float = 0.5,
    logstd_min: float = -2.0,
    logstd_max: float = -0.2,
    rng=None,
    freeze_actor=False,
):
    dones = transitions["dones"].astype(jnp.bool_)
    prev_done = jnp.concatenate([jnp.zeros_like(dones[:1]), dones[:-1]], axis=0)
    valid = (1.0 - prev_done.astype(jnp.float32)).reshape((-1,))

    batch = flatten_time_batch(
        {
            "obs": transitions["obs"],
            "raw_actions": transitions["raw_actions"],
            "logprobs": transitions["logprobs"],
            "values": transitions["values"],
        }
    )
    advantages = advantages.reshape((-1,)).astype(jnp.float32)
    returns = returns.reshape((-1,)).astype(jnp.float32)
    valid_count = jnp.maximum(jnp.sum(valid), 1.0)
    adv_mean = jnp.sum(advantages * valid) / valid_count
    adv_var = jnp.sum(jnp.square(advantages - adv_mean) * valid) / valid_count
    advantages = (advantages - adv_mean) / (jnp.sqrt(adv_var) + 1e-6)

    batch_size = int(advantages.shape[0])
    mb_count = _choose_minibatch_count(batch_size, num_minibatches)
    mb_size = batch_size // mb_count
    if rng is None:
        rng = jax.random.key(0)

    def minibatch_loss_fn(current, mb_obs, mb_raw, mb_old_logp, mb_old_val, mb_adv, mb_ret, mb_valid):
        means, values, _hidden = policy_mean_value(current, mb_obs)
        logp = gaussian_log_prob(current, mb_raw, means)
        ratio = jnp.exp(jnp.clip(logp - mb_old_logp, -10.0, 10.0))
        pg1 = -mb_adv * ratio
        pg2 = -mb_adv * jnp.clip(ratio, 1.0 - clip_coef, 1.0 + clip_coef)
        mb_denom = jnp.maximum(jnp.sum(mb_valid), 1.0)
        policy_loss = jnp.sum(jnp.maximum(pg1, pg2) * mb_valid) / mb_denom

        val_clipped = mb_old_val + jnp.clip(values - mb_old_val, -clip_coef * 10.0, clip_coef * 10.0)
        vf1 = jnp.square(values - mb_ret)
        vf2 = jnp.square(val_clipped - mb_ret)
        value_loss = 0.5 * jnp.sum(jnp.maximum(vf1, vf2) * mb_valid) / mb_denom

        logstd = jnp.clip(current["logstd"], logstd_min, logstd_max)
        entropy = jnp.sum(logstd + 0.5 * jnp.log(2.0 * jnp.pi * jnp.e), axis=-1)
        entropy_loss = -jnp.mean(entropy)
        total = policy_loss + value_coef * value_loss + entropy_coef * entropy_loss
        approx_kl = jnp.sum(((ratio - 1.0) - jnp.log(jnp.maximum(ratio, 1e-8))) * mb_valid) / mb_denom
        return total, {
            "policy_loss": policy_loss,
            "value_loss": value_loss,
            "entropy": -entropy_loss,
            "approx_kl": approx_kl,
        }

    def one_minibatch(carry, idx):
        current, opt_state = carry
        mb_obs = batch["obs"][idx]
        mb_raw = batch["raw_actions"][idx]
        mb_old_logp = batch["logprobs"][idx]
        mb_old_val = batch["values"][idx]
        mb_adv = advantages[idx]
        mb_ret = returns[idx]
        mb_valid = valid[idx]
        (loss, metrics), grads = jax.value_and_grad(minibatch_loss_fn, has_aux=True)(
            current, mb_obs, mb_raw, mb_old_logp, mb_old_val, mb_adv, mb_ret, mb_valid
        )
        grads, actor_norm, critic_norm = _clip_actor_critic_grads(grads, max_grad_norm)
        grads = {
            k: (jnp.where(freeze_actor, jnp.zeros_like(v), v) if k in ACTOR_PARAM_KEYS else v)
            for k, v in grads.items()
        }
        updates, opt_state = optimizer.update(grads, opt_state, current)
        current = optax.apply_updates(current, updates)
        current = {**current, "logstd": jnp.clip(current["logstd"], logstd_min, logstd_max)}
        return (current, opt_state), {
            **metrics,
            "loss": loss,
            "grad_norm": actor_norm,
            "critic_grad_norm": critic_norm,
        }

    def one_epoch(carry, _unused):
        current, opt_state, epoch_rng = carry
        epoch_rng, perm_key = jax.random.split(epoch_rng)
        perm = jax.random.permutation(perm_key, batch_size).reshape((mb_count, mb_size))
        (current, opt_state), mb_metrics = jax.lax.scan(one_minibatch, (current, opt_state), perm)
        return (current, opt_state, epoch_rng), jax.tree.map(jnp.mean, mb_metrics)

    (params, opt_state, _rng), metrics = jax.lax.scan(one_epoch, (params, opt_state, rng), None, length=epochs)
    metrics = jax.tree.map(jnp.mean, metrics)
    return params, opt_state, metrics


def make_optimizer(learning_rate: float = 5e-4):
    return optax.adam(learning_rate, eps=1e-5)


def checkpoint_to_numpy(params) -> dict[str, Any]:
    import numpy as np

    return jax.tree.map(lambda x: np.asarray(x), params)
