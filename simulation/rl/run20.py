"""MJX PPO Run #20: conservative fine-tune of the Run #16 actor on the v4 CAD head.

Differences from the Run #18/#19 warm start:

* hidden width 64 (the exact Run #16 network, no widening);
* the critic is fitted with the actor frozen until its explained variance is
  high enough (or plateaus, or the warm-up cap is reached), with a separate,
  higher critic learning rate and a value loss normalised by the return variance;
* the actor is anchored to the frozen Run #16 actor by a decaying KL penalty,
  uses a lower learning rate, a smaller PPO clip and a smaller initial action std;
* the deterministic head-mass suite is evaluated periodically and the best
  checkpoint (Run #16 itself included) is selected at the end.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import time
from pathlib import Path

import jax
import jax.numpy as jnp
import numpy as np
import optax

from .env import ACTION_DIM, OBS_DIM, AidaRLEnv, EnvConfig, sample_mjx_model_batch
from .evaluate import run_head_mass_suite
from .policy import ACTOR_PARAM_KEYS, CRITIC_PARAM_KEYS, gaussian_log_prob, policy_mean_value
from .ppo import compute_gae, flatten_time_batch, rollout_scan
from .train import load_checkpoint, save_checkpoint
from .warmstart_run16 import SOURCE_COMMIT, load_run16_actor

GAMMA = 0.995
GAE_LAMBDA = 0.95
GATE_MASSES_G = (56.17, 58.77, 59.67, 60.0, 64.0)
ACCURACY_MASSES_G = (58.77, 59.67)
STOP_LIMIT_M = 0.18
HEADING_LIMIT_DEG = 30.0
TOL_STOP_M = 0.001
TOL_HEADING_DEG = 0.1


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", default="results/mjx_rl/run20")
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--total-steps", type=int, default=50_000_000)
    p.add_argument("--num-envs", type=int, default=None)
    p.add_argument("--num-steps", type=int, default=None)
    p.add_argument("--actor-lr", type=float, default=1e-5)
    p.add_argument("--critic-lr", type=float, default=1e-3)
    p.add_argument("--clip-coef", type=float, default=0.1)
    p.add_argument("--entropy-coef", type=float, default=0.0)
    p.add_argument("--init-logstd", type=float, default=-1.2)
    p.add_argument("--logstd-max", type=float, default=-0.8)
    p.add_argument("--anchor-coef", type=float, default=2.0)
    p.add_argument("--anchor-floor", type=float, default=0.2, help="fraction of --anchor-coef left at the end")
    p.add_argument("--critic-warmup-min", type=int, default=30)
    p.add_argument("--critic-warmup-max", type=int, default=300)
    p.add_argument("--critic-ev-target", type=float, default=0.6)
    p.add_argument("--critic-plateau-window", type=int, default=40)
    p.add_argument("--critic-plateau-delta", type=float, default=0.02)
    p.add_argument("--eval-interval", type=int, default=None, help="suite evaluations every N actor updates")
    p.add_argument("--time-budget-hours", type=float, default=3.6)
    p.add_argument("--resume", default=None, help="Run #20 checkpoint to resume actor+critic from")
    return p


def make_optimizer(actor_lr: float, critic_lr: float):
    labels = {k: "actor" for k in ACTOR_PARAM_KEYS}
    labels.update({k: "critic" for k in CRITIC_PARAM_KEYS})
    return optax.multi_transform(
        {"actor": optax.adam(actor_lr, eps=1e-5), "critic": optax.adam(critic_lr, eps=1e-5)},
        labels,
    )


def gaussian_kl_to_reference(params, ref, obs):
    """KL(pi_ref || pi) for diagonal Gaussians, averaged over the batch."""
    mean, _, _ = policy_mean_value(params, obs)
    ref_mean, _, _ = policy_mean_value(ref, obs)
    ls = jnp.clip(params["logstd"], -5.0, 0.0)
    rs = jnp.clip(ref["logstd"], -5.0, 0.0)
    kl = jnp.sum(ls - rs + (jnp.exp(2.0 * rs) + jnp.square(ref_mean - mean)) / (2.0 * jnp.exp(2.0 * ls)) - 0.5, axis=-1)
    return jnp.mean(kl)


def ppo_update_run20(
    params, opt_state, optimizer, transitions, advantages, returns, ref_params, *,
    freeze_actor, anchor_coef, ret_scale, clip_coef=0.1, entropy_coef=0.0,
    epochs=6, num_minibatches=16, max_grad_norm=0.5, logstd_min=-2.0, logstd_max=-0.8, rng=None,
):
    dones = transitions["dones"].astype(jnp.bool_)
    prev_done = jnp.concatenate([jnp.zeros_like(dones[:1]), dones[:-1]], axis=0)
    valid = (1.0 - prev_done.astype(jnp.float32)).reshape((-1,))
    batch = flatten_time_batch({k: transitions[k] for k in ("obs", "raw_actions", "logprobs", "values")})
    advantages = advantages.reshape((-1,)).astype(jnp.float32)
    returns = returns.reshape((-1,)).astype(jnp.float32)
    valid_count = jnp.maximum(jnp.sum(valid), 1.0)
    adv_mean = jnp.sum(advantages * valid) / valid_count
    adv_var = jnp.sum(jnp.square(advantages - adv_mean) * valid) / valid_count
    advantages = (advantages - adv_mean) / (jnp.sqrt(adv_var) + 1e-6)
    batch_size = int(advantages.shape[0])
    mb_count = num_minibatches if batch_size % num_minibatches == 0 else 1
    mb_size = batch_size // mb_count
    if rng is None:
        rng = jax.random.key(0)
    actor_keys = set(ACTOR_PARAM_KEYS)

    def loss_fn(current, mb_obs, mb_raw, mb_old_logp, mb_old_val, mb_adv, mb_ret, mb_valid):
        means, values, _ = policy_mean_value(current, mb_obs)
        logp = gaussian_log_prob(current, mb_raw, means)
        ratio = jnp.exp(jnp.clip(logp - mb_old_logp, -10.0, 10.0))
        pg1 = -mb_adv * ratio
        pg2 = -mb_adv * jnp.clip(ratio, 1.0 - clip_coef, 1.0 + clip_coef)
        denom = jnp.maximum(jnp.sum(mb_valid), 1.0)
        policy_loss = jnp.sum(jnp.maximum(pg1, pg2) * mb_valid) / denom
        # Value loss in units of the return variance (ret_scale = std of returns).
        inv = 1.0 / jnp.square(ret_scale)
        val_clipped = mb_old_val + jnp.clip(values - mb_old_val, -clip_coef * 10.0 * ret_scale, clip_coef * 10.0 * ret_scale)
        vf1 = jnp.square(values - mb_ret) * inv
        vf2 = jnp.square(val_clipped - mb_ret) * inv
        value_loss = 0.5 * jnp.sum(jnp.maximum(vf1, vf2) * mb_valid) / denom
        logstd = jnp.clip(current["logstd"], logstd_min, logstd_max)
        entropy = jnp.mean(jnp.sum(logstd + 0.5 * jnp.log(2.0 * jnp.pi * jnp.e), axis=-1))
        anchor_kl = gaussian_kl_to_reference(current, ref_params, mb_obs)
        total = policy_loss + 0.5 * value_loss - entropy_coef * entropy + anchor_coef * anchor_kl
        approx_kl = jnp.sum(((ratio - 1.0) - jnp.log(jnp.maximum(ratio, 1e-8))) * mb_valid) / denom
        return total, {"policy_loss": policy_loss, "value_loss": value_loss, "anchor_kl": anchor_kl, "approx_kl": approx_kl}

    def clip_split(grads):
        a = jnp.sqrt(sum(jnp.sum(jnp.square(v)) for k, v in grads.items() if k in actor_keys) + 1e-12)
        c = jnp.sqrt(sum(jnp.sum(jnp.square(v)) for k, v in grads.items() if k not in actor_keys) + 1e-12)
        sa = jnp.minimum(1.0, max_grad_norm / (a + 1e-8))
        sc = jnp.minimum(1.0, max_grad_norm / (c + 1e-8))
        return {k: v * (sa if k in actor_keys else sc) for k, v in grads.items()}

    def one_minibatch(carry, idx):
        current, ost = carry
        (loss, metrics), grads = jax.value_and_grad(loss_fn, has_aux=True)(
            current, batch["obs"][idx], batch["raw_actions"][idx], batch["logprobs"][idx],
            batch["values"][idx], advantages[idx], returns[idx], valid[idx],
        )
        grads = clip_split(grads)
        grads = {k: (jnp.where(freeze_actor, jnp.zeros_like(v), v) if k in actor_keys else v) for k, v in grads.items()}
        updates, ost = optimizer.update(grads, ost, current)
        current = optax.apply_updates(current, updates)
        current = {**current, "logstd": jnp.clip(current["logstd"], logstd_min, logstd_max)}
        return (current, ost), {**metrics, "loss": loss}

    def one_epoch(carry, _):
        current, ost, key = carry
        key, pk = jax.random.split(key)
        perm = jax.random.permutation(pk, batch_size).reshape((mb_count, mb_size))
        (current, ost), m = jax.lax.scan(one_minibatch, (current, ost), perm)
        return (current, ost, key), jax.tree.map(jnp.mean, m)

    (params, opt_state, _), metrics = jax.lax.scan(one_epoch, (params, opt_state, rng), None, length=epochs)
    return params, opt_state, jax.tree.map(jnp.mean, metrics)


def explained_variance(values, returns) -> float:
    v = np.asarray(values, dtype=np.float64).reshape(-1)
    r = np.asarray(returns, dtype=np.float64).reshape(-1)
    var = np.var(r)
    if not np.isfinite(var) or var <= 1e-12:
        return float("nan")
    return float(1.0 - np.var(r - v) / var)


def _mass_key(g: float) -> float:
    return round(float(g), 2)


def suite_cases(suite: dict) -> dict[float, dict]:
    cases = suite["cases"] if "cases" in suite else suite["suite"]["cases"]
    return {_mass_key(c["head_mass_g"]): c for c in cases}



STOP_METRIC_KEY = "non_emergency_mean_stop_position_error_m"
HEADING_METRIC_KEY = "non_emergency_mean_abs_heading_error_deg"


def accuracy_value(case: dict, key: str) -> float:
    """Read a corrected (non-emergency-stop) accuracy metric.

    Suites evaluated before the 2026-12-30 emergency-stop frame fix lack these
    fields; refuse them instead of silently falling back to the legacy
    all-14-scenario means.
    """
    if key not in case:
        raise KeyError(
            f"head-mass suite case {case.get('case')!r} has no {key!r}; "
            "re-evaluate with the fixed evaluator (2026-12-30 e-stop frame fix)"
        )
    return float(case[key])

def gate_report(candidate: dict, baseline: dict) -> dict:
    """Apply the Run #20 firmware gate to a head-mass suite against Run #16.

    Stop and heading checks use the corrected metric: means over the 12
    non-emergency-stop scenarios (non_emergency_* fields). Detachment checks
    are unchanged and still cover all 14 scenarios / both e-stops.
    """
    cand = suite_cases(candidate)
    base = suite_cases(baseline)
    checks = []
    for g in GATE_MASSES_G:
        c = cand.get(_mass_key(g))
        if c is None:
            checks.append({"mass_g": g, "check": "present", "pass": False})
            continue
        checks.append({"mass_g": g, "check": "detached==0/14", "value": c["detachment_count"], "pass": c["detachment_count"] == 0})
        checks.append({"mass_g": g, "check": "estop_detached==0/2", "value": c["emergency_stop_detached_count"], "pass": c["emergency_stop_detached_count"] == 0})
    for g in ACCURACY_MASSES_G:
        c = cand.get(_mass_key(g))
        if c is None:
            continue
        stop = accuracy_value(c, STOP_METRIC_KEY)
        checks.append({"mass_g": g, "check": f"stop_non_estop<={STOP_LIMIT_M}", "value": stop, "pass": stop <= STOP_LIMIT_M})
        heading = accuracy_value(c, HEADING_METRIC_KEY)
        checks.append({"mass_g": g, "check": f"heading_non_estop<={HEADING_LIMIT_DEG}", "value": heading, "pass": heading <= HEADING_LIMIT_DEG})
    for g, b in base.items():
        c = cand.get(g)
        if c is None:
            checks.append({"mass_g": g, "check": "shared mass present", "pass": False})
            continue
        ok = (
            c["detachment_count"] <= b["detachment_count"]
            and c["emergency_stop_detached_count"] <= b["emergency_stop_detached_count"]
            and accuracy_value(c, STOP_METRIC_KEY) <= accuracy_value(b, STOP_METRIC_KEY) + TOL_STOP_M
            and accuracy_value(c, HEADING_METRIC_KEY) <= accuracy_value(b, HEADING_METRIC_KEY) + TOL_HEADING_DEG
        )
        checks.append({
            "mass_g": g, "check": "no worse than Run #16",
            "candidate": [c["detachment_count"], c["emergency_stop_detached_count"], accuracy_value(c, STOP_METRIC_KEY), accuracy_value(c, HEADING_METRIC_KEY)],
            "run16": [b["detachment_count"], b["emergency_stop_detached_count"], accuracy_value(b, STOP_METRIC_KEY), accuracy_value(b, HEADING_METRIC_KEY)],
            "pass": bool(ok),
        })
    return {"pass": all(ch["pass"] for ch in checks), "checks": checks}


def suite_score(suite: dict) -> tuple:
    """Lower is better: detachments, then mean stop error, then mean heading."""
    cases = list(suite_cases(suite).values())
    det = sum(c["detachment_count"] + c["emergency_stop_detached_count"] for c in cases)
    stop = float(np.mean([accuracy_value(c, STOP_METRIC_KEY) for c in cases]))
    head = float(np.mean([accuracy_value(c, HEADING_METRIC_KEY) for c in cases]))
    return (det, stop, head)


def beats_run16(candidate: dict, baseline: dict) -> bool:
    """No worse than Run #16 on any shared mass and strictly better on the score."""
    cand = suite_cases(candidate)
    base = suite_cases(baseline)
    for g, b in base.items():
        c = cand.get(g)
        if c is None:
            return False
        if (
            c["detachment_count"] > b["detachment_count"]
            or c["emergency_stop_detached_count"] > b["emergency_stop_detached_count"]
            or accuracy_value(c, STOP_METRIC_KEY) > accuracy_value(b, STOP_METRIC_KEY) + TOL_STOP_M
            or accuracy_value(c, HEADING_METRIC_KEY) > accuracy_value(b, HEADING_METRIC_KEY) + TOL_HEADING_DEG
        ):
            return False
    return suite_score(candidate) < suite_score(baseline)


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    smoke = args.smoke
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    num_envs = args.num_envs or (4 if smoke else 256)
    num_steps = args.num_steps or (8 if smoke else 128)
    total_steps = 256 if smoke else args.total_steps
    updates = 3 if smoke else max(2, int(math.ceil(total_steps / float(num_envs * num_steps))))
    warm_min = 1 if smoke else args.critic_warmup_min
    warm_max = 2 if smoke else args.critic_warmup_max
    eval_interval = args.eval_interval or (3 if smoke else 100)
    hidden = 64

    env = AidaRLEnv(EnvConfig(max_episode_steps=48 if smoke else 400))
    rng = jax.random.key(args.seed)
    if args.resume:
        params, meta = load_checkpoint(args.resume)
        print(json.dumps({"event": "resume", "checkpoint": args.resume, "metadata": meta.get("completed_updates")}), flush=True)
    else:
        params = load_run16_actor(seed=args.seed, hidden_dim=hidden)
        params = {**params, "logstd": jnp.full((ACTION_DIM,), args.init_logstd, dtype=jnp.float32)}
        print(json.dumps({"event": "warm_start", "source": "Run #16", "commit": SOURCE_COMMIT, "hidden_dim": hidden}), flush=True)
    ref = load_run16_actor(seed=args.seed, hidden_dim=hidden)
    ref = {**ref, "logstd": jnp.full((ACTION_DIM,), args.init_logstd, dtype=jnp.float32)}
    ref = jax.tree.map(lambda x: jnp.asarray(x), ref)

    optimizer = make_optimizer(args.actor_lr, args.critic_lr)
    opt_state = optimizer.init(params)
    cruise = (jnp.float32(0.15), jnp.float32(0.2), jnp.float32(1.0))
    reset_jit = jax.jit(lambda keys, models: jax.vmap(lambda k, m: env.reset(
        k, model=m, cruise_speed_min=cruise[0], cruise_speed_max=cruise[1], cruise_reward_weight=cruise[2]))(keys, models))
    rollout_jit = jax.jit(lambda p, s, o, k, m: rollout_scan(env, p, s, o, k, num_steps, models=m))
    update_jit = jax.jit(
        lambda p, os_, tr, adv, ret, refp, key, freeze, anchor, scale: ppo_update_run20(
            p, os_, optimizer, tr, adv, ret, refp, freeze_actor=freeze, anchor_coef=anchor, ret_scale=scale,
            clip_coef=args.clip_coef, entropy_coef=args.entropy_coef, logstd_max=args.logstd_max, rng=key,
        ),
        static_argnames=("freeze",),
    )

    baseline_dir = out / "run16_baseline" / "eval_head_mass"
    save_checkpoint(out / "run16_baseline" / "checkpoint.pkl", ref, {"obs_dim": OBS_DIM, "action_dim": ACTION_DIM, "hidden_dim": hidden, "source": "Run #16 " + SOURCE_COMMIT})
    t_eval = time.perf_counter()
    baseline = run_head_mass_suite(str(out / "run16_baseline" / "checkpoint.pkl"), baseline_dir, smoke=smoke, seed=args.seed)
    eval_seconds = time.perf_counter() - t_eval
    print(json.dumps({"event": "baseline_suite", "seconds": eval_seconds, "score": suite_score(baseline)}), flush=True)

    candidates = [{"name": "run16", "update": -1, "checkpoint": str(out / "run16_baseline" / "checkpoint.pkl"), "suite": baseline}]
    rows = []
    ev_hist: list[float] = []
    ret_ms = 0.0
    ret_var = 1.0
    warm_done = False
    warm_reason = None
    actor_updates = 0
    planned_actor_updates = max(1, updates - warm_min)
    wall_start = time.perf_counter()
    budget_s = args.time_budget_hours * 3600.0
    model_batch = sample_mjx_model_batch(num_envs, args.seed + 7919)
    states = obs = None
    stopped_by_budget = False

    update = 0
    while update < updates + warm_max:
        elapsed = time.perf_counter() - wall_start
        if not smoke and warm_done and elapsed + 1.5 * eval_seconds > budget_s:
            stopped_by_budget = True
            print(json.dumps({"event": "time_budget_reached", "update": update, "elapsed_s": elapsed}), flush=True)
            break
        if warm_done and actor_updates >= updates:
            break
        rng, reset_key, rollout_key, ppo_key = jax.random.split(rng, 4)
        reset_keys = jax.random.split(reset_key, num_envs)
        if states is None:
            states, obs = reset_jit(reset_keys, model_batch)
        else:
            fresh = sample_mjx_model_batch(num_envs, args.seed + 7919 * (update + 1))
            rs, ro = reset_jit(reset_keys, fresh)
            dm = states.done
            f = lambda a, b: jnp.where(dm.reshape(dm.shape + (1,) * (a.ndim - 1)), b, a)
            states = jax.tree.map(f, states, rs)
            obs = jnp.where(dm[:, None], ro, obs)
            model_batch = jax.tree.map(f, model_batch, fresh)
        transitions, last_values, states, obs = rollout_jit(params, states, obs, rollout_key, model_batch)
        adv, ret = compute_gae(transitions["rewards"], transitions["values"], transitions["dones"], last_values, GAMMA, GAE_LAMBDA)
        ret_np = np.asarray(ret, dtype=np.float64)
        ret_ms = 0.95 * ret_ms + 0.05 * float(ret_np.mean())
        ret_var = 0.95 * ret_var + 0.05 * float(ret_np.var())
        ret_scale = jnp.float32(max(math.sqrt(ret_var), 1e-3))
        ev = explained_variance(transitions["values"], ret)
        freeze = not warm_done
        if freeze:
            anchor = 0.0
        else:
            frac = min(1.0, actor_updates / float(planned_actor_updates))
            anchor = args.anchor_coef * (1.0 - (1.0 - args.anchor_floor) * frac)
        previous = params
        params, opt_state, metrics = update_jit(
            params, opt_state, transitions, adv, ret, ref, ppo_key, freeze, jnp.float32(anchor), ret_scale
        )
        if freeze:
            params = {**params, **{k: previous[k] for k in ACTOR_PARAM_KEYS}}
        metrics = {k: float(v) for k, v in jax.tree.map(lambda x: np.asarray(x), jax.block_until_ready(metrics)).items()}
        row = {
            "update": update,
            "phase": "critic_warmup" if freeze else "actor",
            "actor_update": actor_updates,
            "mean_reward": float(np.mean(np.asarray(transitions["rewards"]))),
            "detach_rate": float(np.mean(np.asarray(transitions["detached"]))),
            "explained_variance": ev,
            "ret_scale": float(ret_scale),
            "anchor_coef": anchor,
            "logstd_mean": float(np.mean(np.asarray(params["logstd"]))),
            **metrics,
        }
        if freeze:
            ev_hist.append(ev)
            n = len(ev_hist)
            recent = float(np.nanmean(ev_hist[-10:]))
            if n >= warm_max:
                warm_reason = "cap"
            elif n >= warm_min and recent >= args.critic_ev_target:
                warm_reason = "ev_target"
            elif n >= warm_min + args.critic_plateau_window:
                before = float(np.nanmean(ev_hist[-args.critic_plateau_window - 10:-args.critic_plateau_window]))
                if recent - before < args.critic_plateau_delta:
                    warm_reason = "plateau"
            if smoke and n >= warm_max:
                warm_reason = "cap"
            if warm_reason:
                warm_done = True
                opt_state = optimizer.init(params)
                print(json.dumps({"event": "critic_warmup_done", "updates": n, "reason": warm_reason, "explained_variance": recent}), flush=True)
        else:
            actor_updates += 1
            if actor_updates % eval_interval == 0 or actor_updates == updates:
                ck = out / "periodic" / f"checkpoint_actor{actor_updates:05d}.pkl"
                save_checkpoint(ck, params, {"obs_dim": OBS_DIM, "action_dim": ACTION_DIM, "hidden_dim": hidden, "completed_updates": update + 1, "actor_updates": actor_updates})
                t_eval = time.perf_counter()
                suite = run_head_mass_suite(str(ck), out / "periodic" / f"eval_actor{actor_updates:05d}", smoke=smoke, seed=args.seed)
                eval_seconds = time.perf_counter() - t_eval
                gate = gate_report(suite, baseline)
                cand = {"name": f"actor{actor_updates:05d}", "update": update, "checkpoint": str(ck), "suite": suite}
                candidates.append(cand)
                row["suite_score"] = list(suite_score(suite))
                print(json.dumps({"event": "periodic_suite", "actor_update": actor_updates, "score": suite_score(suite), "gate_pass": gate["pass"], "beats_run16": beats_run16(suite, baseline), "seconds": eval_seconds}), flush=True)
        rows.append(row)
        print(json.dumps({"event": "update", **row}), flush=True)
        update += 1

    # Final checkpoint evaluation if it was not evaluated at the last actor update.
    if actor_updates > 0 and (actor_updates % eval_interval != 0):
        ck = out / "periodic" / f"checkpoint_actor{actor_updates:05d}.pkl"
        save_checkpoint(ck, params, {"obs_dim": OBS_DIM, "action_dim": ACTION_DIM, "hidden_dim": hidden, "completed_updates": update, "actor_updates": actor_updates})
        suite = run_head_mass_suite(str(ck), out / "periodic" / f"eval_actor{actor_updates:05d}", smoke=smoke, seed=args.seed)
        candidates.append({"name": f"actor{actor_updates:05d}", "update": update, "checkpoint": str(ck), "suite": suite})

    save_checkpoint(out / "checkpoint_final.pkl", params, {"obs_dim": OBS_DIM, "action_dim": ACTION_DIM, "hidden_dim": hidden, "completed_updates": update})
    ranked = sorted(candidates, key=lambda c: suite_score(c["suite"]))
    best = ranked[0]
    # Prefer a gate-passing candidate if any exists.
    passing = [c for c in ranked if c["name"] != "run16" and gate_report(c["suite"], baseline)["pass"]]
    selected = passing[0] if passing else best
    best_params, _ = load_checkpoint(selected["checkpoint"])
    save_checkpoint(out / "checkpoint.pkl", best_params, {"obs_dim": OBS_DIM, "action_dim": ACTION_DIM, "hidden_dim": hidden, "selected": selected["name"], "warm_start": "Run #16 " + SOURCE_COMMIT})
    selection = {
        "selected": selected["name"],
        "selected_is_run16": selected["name"] == "run16",
        "selected_gate": gate_report(selected["suite"], baseline),
        "selected_beats_run16": beats_run16(selected["suite"], baseline) if selected["name"] != "run16" else False,
        "replace_firmware": bool(passing),
        "candidates": [
            {"name": c["name"], "update": c["update"], "score": suite_score(c["suite"]), "gate_pass": gate_report(c["suite"], baseline)["pass"],
             "cases": list(suite_cases(c["suite"]).values())}
            for c in candidates
        ],
        "critic_warmup": {"reason": warm_reason, "updates": len(ev_hist), "ev_history": ev_hist},
        "actor_updates": actor_updates,
        "stopped_by_budget": stopped_by_budget,
        "wall_seconds": time.perf_counter() - wall_start,
        "args": vars(args),
        "smoke": smoke,
    }
    (out / "selection.json").write_text(json.dumps(selection, indent=2, default=str))
    if rows:
        with (out / "training_log.csv").open("w", newline="") as fh:
            keys = sorted({k for r in rows for k in r}, key=lambda k: (k != "update", k))
            w = csv.DictWriter(fh, fieldnames=keys)
            w.writeheader()
            w.writerows(rows)
    print(json.dumps({"event": "selection", "selected": selected["name"], "replace_firmware": bool(passing), "gate_pass": selection["selected_gate"]["pass"]}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
