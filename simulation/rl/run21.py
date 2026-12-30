"""Run #21: evidence-based reward/horizon fix + relaxed KL anchor + scratch option.

Key changes over Run #20 (see docs/rl-run21-plan.md):
1. Reward fixes from local CPU rollout & oracle diagnosis:
   - Raise head_lateral_safe_m from 5.5 mm to 10.0 mm (weight 9.0 -> 4.0) so safe
     0.10-0.18 m/s cruising is no longer crushed by a -600/episode penalty cliff
     well below the 20.6 mm magnet capture limit.
   - Align near_goal_speed_penalty_distance_m to 0.10 m (weight 1.8 -> 1.2) to
     match goal_stop_distance_m = 0.10 m and remove the 0.10-0.20 m dead zone.
   - Pay success_bonus (+40) once per episode (success_bonus_once=True) instead
     of every step while terminate_on_success=False, eliminating the 30x return
     distortion from stationary_yaw_pan episodes.
   - Tighten brake_profile_distance_m (0.20 -> 0.16 m), braking_excess_penalty_weight
     (4.5 -> 2.5), cruise_zero_distance_m (0.08 -> 0.06 m), and boost
     cruise_speed_reward_weight (1.0 -> 1.5).
2. Episode & eval horizon: 600 steps (6.0 s) so 180-deg in-place turn (~2.19 s at
   max safe yaw rate) + 0.30 m smooth drive & stop is physically feasible.
3. Training recipe:
   - Warm-start mode keeps Run #20 critic warm-up to EV plateau but relaxes KL
     anchor (0.30 -> 0.02), actor_lr (3e-5), clip (0.15), init_logstd (-0.8) so
     the policy can leave Run #16's 0.043 m/s crawl without collapsing.
   - --from-scratch mode trains a fresh width-64 actor/critic with anchor=0.0,
     actor_lr=1e-4, critic_lr=3e-4, clip=0.20, init_logstd=-0.5.
4. Gate: 0/14 + 0/2 e-stop detachments at all 6 masses (46.16..64 g), e-stop
   braking no regression vs Run #16, and at 58.77 & 59.67 g: 12-scenario stop
   <= 0.18 m, heading <= 30 deg, success_count > Run #16, worst_stop < Run #16.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import shutil
import time
from pathlib import Path

import jax
import jax.numpy as jnp
import numpy as np

from .env import ACTION_DIM, OBS_DIM, AidaRLEnv, EnvConfig, sample_mjx_model_batch
from .evaluate import run_head_mass_suite, run_suite
from .policy import init_policy
from .ppo import compute_gae, rollout_scan
from .train import load_checkpoint, save_checkpoint
from .run20 import (
    accuracy_value,
    explained_variance,
    make_optimizer,
    ppo_update_run20,
    suite_cases,
)
from .warmstart_run16 import SOURCE_COMMIT, load_run16_actor

GAMMA = 0.995
GAE_LAMBDA = 0.95
ALL_GATE_MASSES_G = (46.16, 56.17, 58.77, 59.67, 60.0, 64.0)
TARGET_MASSES_G = (58.77, 59.67)
RUN21_EVAL_MAX_STEPS = 600
ESTOP_BRAKE_TOL_M = 0.005
ESTOP_MARGIN_TOL = 0.01


def run21_env_config(max_episode_steps: int = RUN21_EVAL_MAX_STEPS) -> EnvConfig:
    """Evidence-based Run #21 reward and horizon configuration."""
    return EnvConfig(
        max_episode_steps=max_episode_steps,
        terminate_on_success=False,
        success_bonus_once=True,
        head_lateral_safe_m=0.010,
        head_lateral_excess_weight=4.0,
        brake_profile_distance_m=0.16,
        braking_excess_penalty_weight=2.5,
        near_goal_speed_penalty_distance_m=0.10,
        near_goal_speed_penalty_weight=1.2,
        cruise_zero_distance_m=0.06,
        cruise_speed_reward_weight=1.5,
    )


def gate_report_run21(candidate: dict, baseline: dict) -> dict:
    """Evaluate candidate against the Run #21 firmware gate."""
    cand = suite_cases(candidate)
    base = suite_cases(baseline)
    checks: list[dict] = []

    for mass in ALL_GATE_MASSES_G:
        if mass not in cand:
            checks.append({"mass_g": mass, "check": "mass present", "pass": False})
            continue
        c = cand[mass]
        checks.append({
            "mass_g": mass,
            "check": "0/14 detachments",
            "value": int(c["detachment_count"]),
            "pass": int(c["detachment_count"]) == 0,
        })
        checks.append({
            "mass_g": mass,
            "check": "0/2 emergency-stop detachments",
            "value": int(c["emergency_stop_detached_count"]),
            "pass": int(c["emergency_stop_detached_count"]) == 0,
        })
        if mass in base:
            b = base[mass]
            c_brk = float(c.get("emergency_stop_max_braking_distance_m", float("nan")))
            b_brk = float(b.get("emergency_stop_max_braking_distance_m", float("nan")))
            if math.isfinite(c_brk) and math.isfinite(b_brk):
                checks.append({
                    "mass_g": mass,
                    "check": "e-stop max braking distance <= Run #16 + 5mm",
                    "value": c_brk,
                    "baseline": b_brk,
                    "pass": c_brk <= b_brk + ESTOP_BRAKE_TOL_M,
                })
            c_mgn = float(c.get("emergency_stop_min_detachment_margin", float("nan")))
            b_mgn = float(b.get("emergency_stop_min_detachment_margin", float("nan")))
            if math.isfinite(c_mgn) and math.isfinite(b_mgn):
                checks.append({
                    "mass_g": mass,
                    "check": "e-stop min detachment margin >= Run #16 - 0.01",
                    "value": c_mgn,
                    "baseline": b_mgn,
                    "pass": c_mgn >= b_mgn - ESTOP_MARGIN_TOL,
                })

    for mass in TARGET_MASSES_G:
        if mass not in cand or mass not in base:
            checks.append({"mass_g": mass, "check": "target mass present", "pass": False})
            continue
        c = cand[mass]
        b = base[mass]
        stop_err = accuracy_value(c, "mean_stop_position_error_m")
        hdg_err = accuracy_value(c, "mean_abs_heading_error_deg")
        c_succ = int(c["non_emergency_success_count"])
        b_succ = int(b["non_emergency_success_count"])
        c_worst = float(c["non_emergency_worst_stop_position_error_m"])
        b_worst = float(b["non_emergency_worst_stop_position_error_m"])
        checks.append({
            "mass_g": mass,
            "check": "12-scenario stop <= 0.18 m",
            "value": stop_err,
            "pass": stop_err <= 0.18,
        })
        checks.append({
            "mass_g": mass,
            "check": "12-scenario heading <= 30 deg",
            "value": hdg_err,
            "pass": hdg_err <= 30.0,
        })
        checks.append({
            "mass_g": mass,
            "check": "12-scenario success_count > Run #16",
            "value": c_succ,
            "baseline": b_succ,
            "pass": c_succ > b_succ,
        })
        checks.append({
            "mass_g": mass,
            "check": "12-scenario worst_stop < Run #16",
            "value": c_worst,
            "baseline": b_worst,
            "pass": c_worst < b_worst - 1e-6,
        })

    return {"pass": all(item["pass"] for item in checks), "checks": checks}


def suite_score_run21(suite: dict, gate_pass: bool = False) -> tuple:
    """Lower is better: gate pass first, then 0 detachments, more successes, lower worst stop."""
    cases = suite_cases(suite)
    det = sum(int(c["detachment_count"]) + int(c["emergency_stop_detached_count"]) for c in cases.values())
    targets = [cases[m] for m in TARGET_MASSES_G if m in cases]
    succ = sum(int(c.get("non_emergency_success_count", 0)) for c in targets)
    worst = float(np.mean([float(c.get("non_emergency_worst_stop_position_error_m", 9.9)) for c in targets])) if targets else 9.9
    stop = float(np.mean([accuracy_value(c, "mean_stop_position_error_m") for c in targets])) if targets else 9.9
    hdg = float(np.mean([accuracy_value(c, "mean_abs_heading_error_deg") for c in targets])) if targets else 999.0
    return (0 if gate_pass else 1, det, -succ, worst, stop, hdg)


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Run #21: reward/horizon fix + relaxed KL anchor or scratch.")
    p.add_argument("--smoke", action="store_true")
    p.add_argument("--from-scratch", action="store_true", help="train from random init instead of Run #16 warm-start")
    p.add_argument("--output", default="results/mjx_rl/run21")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--total-steps", type=int, default=20_000_000)
    p.add_argument("--num-envs", type=int, default=None)
    p.add_argument("--num-steps", type=int, default=None)
    p.add_argument("--max-episode-steps", type=int, default=RUN21_EVAL_MAX_STEPS)
    p.add_argument("--eval-max-steps", type=int, default=RUN21_EVAL_MAX_STEPS)
    p.add_argument("--actor-lr", type=float, default=None)
    p.add_argument("--critic-lr", type=float, default=None)
    p.add_argument("--clip-coef", type=float, default=None)
    p.add_argument("--entropy-coef", type=float, default=0.002)
    p.add_argument("--anchor-coef", type=float, default=None)
    p.add_argument("--anchor-floor", type=float, default=0.067)
    p.add_argument("--init-logstd", type=float, default=None)
    p.add_argument("--logstd-max", type=float, default=-0.2)
    p.add_argument("--critic-warmup-min", type=int, default=40)
    p.add_argument("--critic-warmup-max", type=int, default=150)
    p.add_argument("--critic-ev-target", type=float, default=0.50)
    p.add_argument("--eval-interval", type=int, default=None)
    p.add_argument("--time-budget-hours", type=float, default=2.0)
    p.add_argument("--resume", default=None)
    p.add_argument("--baseline-suite", default=None, help="optional precomputed Run #16 head_mass_suite.json")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    smoke = args.smoke
    from_scratch = args.from_scratch
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    # Defaults depend on warm-start vs from-scratch
    actor_lr = args.actor_lr if args.actor_lr is not None else (1e-4 if from_scratch else 3e-5)
    critic_lr = args.critic_lr if args.critic_lr is not None else (3e-4 if from_scratch else 1e-3)
    clip_coef = args.clip_coef if args.clip_coef is not None else (0.20 if from_scratch else 0.15)
    anchor_coef = args.anchor_coef if args.anchor_coef is not None else (0.0 if from_scratch else 0.30)
    init_logstd = args.init_logstd if args.init_logstd is not None else (-0.5 if from_scratch else -0.8)

    num_envs = args.num_envs or (4 if smoke else 256)
    num_steps = args.num_steps or (8 if smoke else 128)
    total_steps = 256 if smoke else args.total_steps
    updates = 3 if smoke else max(2, int(math.ceil(total_steps / float(num_envs * num_steps))))
    warm_min = 0 if from_scratch else (1 if smoke else args.critic_warmup_min)
    warm_max = 0 if from_scratch else (2 if smoke else args.critic_warmup_max)
    eval_interval = args.eval_interval or (3 if smoke else 100)
    eval_max_steps = 40 if smoke else args.eval_max_steps
    train_max_steps = 48 if smoke else args.max_episode_steps
    hidden = 64

    env_cfg = run21_env_config(max_episode_steps=train_max_steps)
    env = AidaRLEnv(env_cfg)
    rng = jax.random.key(args.seed)

    ref = load_run16_actor(seed=args.seed, hidden_dim=hidden)
    ref = {**ref, "logstd": jnp.full((ACTION_DIM,), init_logstd, dtype=jnp.float32)}
    ref = jax.tree.map(lambda x: jnp.asarray(x), ref)

    if args.resume:
        params, meta = load_checkpoint(args.resume)
        print(json.dumps({"event": "resume", "checkpoint": args.resume, "metadata": meta.get("completed_updates")}), flush=True)
    elif from_scratch:
        rng, init_key = jax.random.split(rng)
        params = init_policy(init_key, OBS_DIM, ACTION_DIM, hidden_dim=hidden)
        params = {**params, "logstd": jnp.full((ACTION_DIM,), init_logstd, dtype=jnp.float32)}
        print(json.dumps({"event": "from_scratch", "seed": args.seed, "hidden_dim": hidden}), flush=True)
    else:
        params = load_run16_actor(seed=args.seed, hidden_dim=hidden)
        params = {**params, "logstd": jnp.full((ACTION_DIM,), init_logstd, dtype=jnp.float32)}
        print(json.dumps({"event": "warm_start", "source": "Run #16", "commit": SOURCE_COMMIT, "hidden_dim": hidden}), flush=True)

    optimizer = make_optimizer(actor_lr, critic_lr)
    opt_state = optimizer.init(params)
    cruise = (
        jnp.float32(env_cfg.cruise_speed_min_m_s),
        jnp.float32(env_cfg.cruise_speed_max_m_s),
        jnp.float32(env_cfg.cruise_speed_reward_weight),
    )
    reset_jit = jax.jit(lambda keys, models: jax.vmap(lambda k, m: env.reset(
        k, model=m, cruise_speed_min=cruise[0], cruise_speed_max=cruise[1], cruise_reward_weight=cruise[2]
    ))(keys, models))
    rollout_jit = jax.jit(lambda p, s, o, k, m: rollout_scan(env, p, s, o, k, num_steps, models=m))
    update_jit = jax.jit(
        lambda p, os_, tr, adv, ret, refp, key, freeze, anchor, scale: ppo_update_run20(
            p, os_, optimizer, tr, adv, ret, refp, freeze_actor=freeze, anchor_coef=anchor, ret_scale=scale,
            clip_coef=clip_coef, entropy_coef=args.entropy_coef, logstd_max=args.logstd_max, rng=key,
        ),
        static_argnames=("freeze",),
    )

    baseline_dir = out / "run16_baseline" / "eval_head_mass"
    baseline_ckpt = out / "run16_baseline" / "checkpoint.pkl"
    save_checkpoint(baseline_ckpt, ref, {"obs_dim": OBS_DIM, "action_dim": ACTION_DIM, "hidden_dim": hidden, "source": "Run #16 " + SOURCE_COMMIT})
    t_eval = time.perf_counter()
    if args.baseline_suite and Path(args.baseline_suite).exists():
        baseline = json.loads(Path(args.baseline_suite).read_text())
        eval_seconds = 60.0
    else:
        baseline = run_head_mass_suite(str(baseline_ckpt), baseline_dir, smoke=smoke, seed=args.seed, max_steps=eval_max_steps)
        eval_seconds = time.perf_counter() - t_eval
    print(json.dumps({"event": "baseline_suite", "seconds": eval_seconds, "max_steps": eval_max_steps, "score": suite_score_run21(baseline, False)}), flush=True)

    candidates = [{"name": "run16", "update": -1, "checkpoint": str(baseline_ckpt), "suite": baseline}]
    rows = []
    ev_hist: list[float] = []
    ret_ms = 0.0
    ret_var = 1.0
    warm_done = from_scratch
    warm_reason = "skipped_from_scratch" if from_scratch else None
    actor_updates = 0
    planned_actor_updates = max(1, updates)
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
        if freeze or from_scratch:
            anchor = 0.0
        else:
            frac = min(1.0, actor_updates / float(planned_actor_updates))
            anchor = anchor_coef * (1.0 - (1.0 - args.anchor_floor) * frac)

        params, opt_state, m = update_jit(
            params, opt_state, transitions, adv, ret, ref, ppo_key, freeze, jnp.float32(anchor), ret_scale
        )
        m = {k: float(v) for k, v in m.items()}
        m.update({
            "update": update,
            "actor_updates": actor_updates,
            "phase": "critic_warmup" if freeze else ("scratch" if from_scratch else "joint"),
            "anchor_coef": float(anchor),
            "ev": ev,
            "ret_std": float(ret_scale),
            "mean_reward": float(np.asarray(transitions["rewards"]).mean()),
            "detached_rate": float(np.asarray(transitions["detached"]).mean()),
            "wall_s": time.perf_counter() - wall_start,
        })
        rows.append(m)
        if freeze:
            ev_hist.append(ev)
            done_u = update + 1
            plateau = len(ev_hist) >= 20 and (max(ev_hist[-10:]) - max(ev_hist[-20:-10])) < 0.01
            if done_u >= warm_min and (ev >= args.critic_ev_target or plateau or done_u >= warm_max):
                warm_done = True
                warm_reason = "ev_target" if ev >= args.critic_ev_target else ("plateau" if plateau else "max_updates")
                print(json.dumps({"event": "critic_warmup_done", "updates": done_u, "ev": ev, "reason": warm_reason}), flush=True)
        else:
            actor_updates += 1
            if actor_updates % eval_interval == 0 or actor_updates == updates:
                tag = f"actor{actor_updates:05d}"
                ckpt = out / "periodic" / tag / "checkpoint.pkl"
                save_checkpoint(ckpt, params, {
                    "obs_dim": OBS_DIM, "action_dim": ACTION_DIM, "hidden_dim": hidden,
                    "completed_updates": update + 1, "actor_updates": actor_updates,
                    "mode": "from_scratch" if from_scratch else "warm_start",
                })
                t0 = time.perf_counter()
                suite = run_head_mass_suite(str(ckpt), out / "periodic" / tag, smoke=smoke, seed=args.seed, max_steps=eval_max_steps)
                eval_seconds = time.perf_counter() - t0
                g = gate_report_run21(suite, baseline)
                candidates.append({"name": tag, "update": actor_updates, "checkpoint": str(ckpt), "suite": suite})
                print(json.dumps({
                    "event": "periodic_eval", "tag": tag, "gate_pass": g["pass"],
                    "score": suite_score_run21(suite, g["pass"]),
                }), flush=True)
        if update % (1 if smoke else 10) == 0:
            print(json.dumps({"event": "update", **m}), flush=True)
        update += 1

    # Always evaluate the final weights if not just evaluated
    if not any(c["update"] == actor_updates for c in candidates) and actor_updates > 0:
        tag = f"final_{actor_updates:05d}"
        ckpt = out / "periodic" / tag / "checkpoint.pkl"
        save_checkpoint(ckpt, params, {
            "obs_dim": OBS_DIM, "action_dim": ACTION_DIM, "hidden_dim": hidden,
            "completed_updates": update, "actor_updates": actor_updates,
            "mode": "from_scratch" if from_scratch else "warm_start",
        })
        suite = run_head_mass_suite(str(ckpt), out / "periodic" / tag, smoke=smoke, seed=args.seed, max_steps=eval_max_steps)
        candidates.append({"name": tag, "update": actor_updates, "checkpoint": str(ckpt), "suite": suite})

    if rows:
        with (out / "training_log.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    for c in candidates:
        c["gate"] = gate_report_run21(c["suite"], baseline)
        c["score"] = suite_score_run21(c["suite"], c["gate"]["pass"])

    passing = [c for c in candidates if c["name"] != "run16" and c["gate"]["pass"]]
    if passing:
        best = min(passing, key=lambda c: c["score"])
    else:
        non_base = [c for c in candidates if c["name"] != "run16"]
        best = min(non_base, key=lambda c: c["score"]) if non_base else candidates[0]

    shutil.copy2(best["checkpoint"], out / "checkpoint.pkl")
    eval_final = run_suite(str(out / "checkpoint.pkl"), out / "eval", smoke=smoke, seed=args.seed, max_steps=eval_max_steps)
    best_suite = run_head_mass_suite(str(out / "checkpoint.pkl"), out / "eval_head_mass", smoke=smoke, seed=args.seed, max_steps=eval_max_steps)
    best_gate = gate_report_run21(best_suite, baseline)

    summary = {
        "smoke": smoke,
        "mode": "from_scratch" if from_scratch else "warm_start",
        "seed": args.seed,
        "eval_max_steps": eval_max_steps,
        "train_max_steps": train_max_steps,
        "hyperparams": {
            "actor_lr": actor_lr,
            "critic_lr": critic_lr,
            "clip_coef": clip_coef,
            "anchor_coef": anchor_coef,
            "anchor_floor": args.anchor_floor,
            "init_logstd": init_logstd,
        },
        "critic_warmup": {"updates": len(ev_hist), "reason": warm_reason, "final_ev": ev_hist[-1] if ev_hist else None},
        "actor_updates": actor_updates,
        "stopped_by_budget": stopped_by_budget,
        "wall_seconds": time.perf_counter() - wall_start,
        "selected": best["name"],
        "selected_is_run16": best["name"] == "run16",
        "selected_gate": best_gate,
        "gate_passed": best_gate["pass"],
        "candidates": [
            {"name": c["name"], "update": c["update"], "score": list(c["score"]), "gate_pass": c["gate"]["pass"]}
            for c in candidates
        ],
        "final_nominal_aggregate": eval_final["aggregate"],
    }
    (out / "selection.json").write_text(json.dumps(summary, indent=2, allow_nan=True))
    print(json.dumps({"event": "run21_done", "selected": best["name"], "gate_passed": best_gate["pass"]}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
