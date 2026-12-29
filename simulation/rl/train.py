"""Train the AIDA MJX policy with a compact self-contained PPO loop."""

from __future__ import annotations

import argparse
import csv
import json
import pickle
import time
from dataclasses import dataclass
from pathlib import Path

import jax
import jax.numpy as jnp
import numpy as np
import optax

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from .env import ACTION_DIM, OBS_DIM, AidaRLEnv, EnvConfig, sample_mjx_model_batch
from .policy import add_gru, advance_recurrent, init_policy, pack_recurrent
from .ppo import compute_gae, make_optimizer, ppo_update, rollout_scan


@dataclass(frozen=True)
class VelocityCurriculumStage:
    """One cruise-speed curriculum stage.

    The target band widens from low-speed cruising to the owner-approved
    0.15-0.20 m/s band while the dense speed-tracking weight ramps in.  The
    episode-sampled target is never outside the configured global band.
    """

    name: str
    end_fraction: float
    cruise_speed_min_m_s: float
    cruise_speed_max_m_s: float
    reward_weight: float


VELOCITY_CURRICULUM = (
    # Run #5: bring the dense cruise weight in earlier (0.30 -> 0.60,
    # 0.65 -> 0.85) so slow cruising is penalized from the first updates.
    VelocityCurriculumStage("low_speed_warmup", 0.25, 0.15, 0.16, 0.60),
    VelocityCurriculumStage("mid_band", 0.60, 0.15, 0.18, 0.85),
    VelocityCurriculumStage("full_band", 1.01, 0.15, 0.20, 1.00),
)


def velocity_curriculum_stage(progress: float) -> VelocityCurriculumStage:
    progress = min(max(float(progress), 0.0), 1.0)
    for stage in VELOCITY_CURRICULUM:
        if progress < stage.end_fraction:
            return stage
    return VELOCITY_CURRICULUM[-1]


def velocity_curriculum_for_update(update: int, updates: int) -> VelocityCurriculumStage:
    denominator = max(int(updates) - 1, 1)
    return velocity_curriculum_stage(int(update) / denominator)


def save_checkpoint(path: str | Path, params, metadata: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "params": jax.tree.map(lambda x: np.asarray(x), params),
        "metadata": metadata,
    }
    with path.open("wb") as handle:
        pickle.dump(payload, handle)
    flat = {f"params/{k}": np.asarray(v) for k, v in payload["params"].items()}
    np.savez(path.with_suffix(".npz"), **flat, metadata_json=json.dumps(metadata))


def load_checkpoint(path: str | Path):
    with Path(path).open("rb") as handle:
        payload = pickle.load(handle)
    return jax.tree.map(lambda x: jnp.asarray(x), payload["params"]), payload.get("metadata", {})


def deterministic_eval_scan(env, params, initial_states, initial_obs, num_steps: int, models=None):
    from .policy import deterministic_action

    def one_step(carry, _unused):
        states, obs = carry
        previous_obs = obs
        actions = jax.vmap(deterministic_action, in_axes=(None, 0))(params, obs)
        if models is None:
            states, obs, rewards, dones, infos = jax.vmap(env.step)(states, actions)
        else:
            states, obs, rewards, dones, infos = jax.vmap(env.step, in_axes=(0, 0, 0))(states, actions, models)
        if "gru_wx" in params:
            obs = advance_recurrent(params, previous_obs, obs, dones)
        return (states, obs), {
            "rewards": rewards,
            "dones": dones,
            "detached": infos["detached"],
            "success": infos["success"],
            "dist": infos["dist"],
        }

    (last_states, last_obs), metrics = jax.lax.scan(
        one_step, (initial_states, pack_recurrent(params, initial_obs) if initial_obs.shape[-1] == 26 else initial_obs), None, length=num_steps
    )
    return metrics, last_states, last_obs


def write_plots(output_dir: Path, rows: list[dict[str, float]]) -> None:
    if not rows:
        return
    output_dir.mkdir(parents=True, exist_ok=True)
    updates = [row["update"] for row in rows]
    fig, axes = plt.subplots(2, 2, figsize=(10, 7))
    for ax, key, title in (
        (axes[0, 0], "mean_reward", "mean rollout reward"),
        (axes[0, 1], "detach_rate", "detach rate"),
        (axes[1, 0], "success_rate", "success rate"),
        (axes[1, 1], "loss", "PPO loss"),
    ):
        ax.plot(updates, [row.get(key, 0.0) for row in rows], marker="o")
        ax.set_title(title)
        ax.set_xlabel("update")
        ax.grid(True, alpha=0.3)
    fig.tight_layout()
    fig.savefig(output_dir / "training_curves.png", dpi=150)
    plt.close(fig)


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true", help="tiny CPU verification run")
    parser.add_argument("--output", default="results/mjx_rl/local")
    parser.add_argument("--total-steps", type=int, default=None)
    parser.add_argument("--num-envs", type=int, default=None)
    parser.add_argument("--num-steps", type=int, default=None)
    parser.add_argument("--updates", type=int, default=None)
    parser.add_argument("--hidden-dim", type=int, default=64)
    parser.add_argument("--learning-rate", type=float, default=5e-4)
    parser.add_argument("--ppo-epochs", type=int, default=None)
    parser.add_argument("--num-minibatches", type=int, default=None)
    parser.add_argument("--entropy-coef", type=float, default=0.005)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--checkpoint", default=None)
    parser.add_argument("--eval-interval", type=int, default=None)
    parser.add_argument("--warm-start-run16", action="store_true", help="initialize actor from the Run #16 firmware export")
    parser.add_argument("--critic-warmup-updates", type=int, default=0)
    parser.add_argument("--gru-units", type=int, default=0, help="attach a residual GRU to the Run #16 warm start")
    parser.add_argument("--advanced-dr", action="store_true", help="enable Run #19 domain randomization")
    parser.add_argument("--deadline-file", default=None)
    parser.add_argument("--deadline-epoch", type=float, default=0.0, help="save and stop at this Unix time")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    smoke = bool(args.smoke)
    num_envs = args.num_envs or (4 if smoke else 256)
    num_steps = args.num_steps or (8 if smoke else 64)
    ppo_epochs = args.ppo_epochs or (2 if smoke else 6)
    num_minibatches = args.num_minibatches or (1 if smoke else 16)
    default_total = num_envs * num_steps * (2 if smoke else 300)
    total_steps = args.total_steps or default_total
    updates = args.updates or max(1, int(np.ceil(total_steps / float(num_envs * num_steps))))
    if smoke:
        updates = min(updates, args.updates or 2)
    if args.eval_interval is None:
        args.eval_interval = 0 if smoke else 10
    output_dir = Path(args.output)
    output_dir.mkdir(parents=True, exist_ok=True)

    print(
        json.dumps(
            {
                "event": "train_start",
                "smoke": smoke,
                "num_envs": num_envs,
                "num_steps": num_steps,
                "updates": updates,
                "total_env_steps": num_envs * num_steps * updates,
                "devices": [str(device) for device in jax.devices()],
            }
        ),
        flush=True,
    )

    episode_steps = 48 if smoke else 400
    env = AidaRLEnv(EnvConfig(max_episode_steps=episode_steps, advanced_dr=args.advanced_dr))
    rng = jax.random.key(args.seed)
    if args.warm_start_run16 and args.checkpoint:
        raise ValueError("--warm-start-run16 and --checkpoint are mutually exclusive")
    if args.warm_start_run16:
        from .warmstart_run16 import SOURCE_COMMIT, load_run16_actor
        params = load_run16_actor(seed=args.seed, hidden_dim=args.hidden_dim)
        if args.gru_units:
            params = add_gru(params, seed=args.seed, units=args.gru_units)
        print(json.dumps({"event": "warm_start", "source": "Run #16", "commit": SOURCE_COMMIT}), flush=True)
    elif args.checkpoint:
        params, _metadata = load_checkpoint(args.checkpoint)
    else:
        rng, policy_key = jax.random.split(rng)
        params = init_policy(policy_key, OBS_DIM, ACTION_DIM, args.hidden_dim)
    if args.gru_units and not args.warm_start_run16:
        raise ValueError("--gru-units requires --warm-start-run16")
    optimizer = make_optimizer(args.learning_rate)
    opt_state = optimizer.init(params)

    reset_jit = jax.jit(
        lambda keys, models, cruise_min, cruise_max, cruise_weight: jax.vmap(
            lambda key, model: env.reset(
                key,
                model=model,
                cruise_speed_min=cruise_min,
                cruise_speed_max=cruise_max,
                cruise_reward_weight=cruise_weight,
            )
        )(keys, models)
    )
    rollout_jit = jax.jit(
        lambda p, states, obs, key, models: rollout_scan(env, p, states, obs, key, num_steps, models=models),
        donate_argnums=(),
    )
    update_jit = jax.jit(
        lambda p, os, tr, adv, ret, key, freeze_actor=False: ppo_update(
            p,
            os,
            optimizer,
            tr,
            adv,
            ret,
            epochs=ppo_epochs,
            num_minibatches=num_minibatches,
            entropy_coef=args.entropy_coef,
            rng=key,
            freeze_actor=freeze_actor,
        )
    )
    eval_jit = jax.jit(
        lambda p, states, obs, models: deterministic_eval_scan(env, p, states, obs, num_steps, models=models)
    )
    eval_count = min(32, num_envs)

    rows: list[dict[str, float]] = []
    env_step_seconds = 0.0
    ppo_seconds = 0.0
    wall_start = time.perf_counter()
    compiled_rollout = False
    compiled_update = False
    # Keep episodes alive across PPO updates.  Resetting every update limited
    # each episode to ``num_steps`` control steps (1.28 s at the default 128),
    # so braking and goal arrival were rarely observed.
    model_batch = sample_mjx_model_batch(num_envs, args.seed + 7919, variant_count=16 if args.advanced_dr else 8, advanced=args.advanced_dr)
    states = None
    obs = None

    for update in range(updates):
        curriculum = VELOCITY_CURRICULUM[-1] if args.warm_start_run16 else velocity_curriculum_for_update(update, updates)
        cruise_min = jnp.asarray(curriculum.cruise_speed_min_m_s, dtype=jnp.float32)
        cruise_max = jnp.asarray(curriculum.cruise_speed_max_m_s, dtype=jnp.float32)
        cruise_weight = jnp.asarray(curriculum.reward_weight, dtype=jnp.float32)
        rng, reset_key, rollout_key, ppo_key = jax.random.split(rng, 4)
        reset_keys = jax.random.split(reset_key, num_envs)
        if states is None:
            states, obs = reset_jit(reset_keys, model_batch, cruise_min, cruise_max, cruise_weight)
        else:
            fresh_models = sample_mjx_model_batch(num_envs, args.seed + 7919 * (update + 1), variant_count=16 if args.advanced_dr else 8, advanced=args.advanced_dr)
            reset_states, reset_obs = reset_jit(reset_keys, fresh_models, cruise_min, cruise_max, cruise_weight)
            done_mask = states.done
            states = jax.tree.map(
                lambda old, new: jnp.where(done_mask.reshape(done_mask.shape + (1,) * (old.ndim - 1)), new, old),
                states,
                reset_states,
            )
            if "gru_wx" in params:
                reset_obs = pack_recurrent(params, reset_obs)
            obs = jnp.where(done_mask[:, None], reset_obs, obs)
            model_batch = jax.tree.map(
                lambda old, new: jnp.where(done_mask.reshape(done_mask.shape + (1,) * (old.ndim - 1)), new, old),
                model_batch,
                fresh_models,
            )

        step_start = time.perf_counter()
        transitions, last_values, states, obs = rollout_jit(params, states, obs, rollout_key, model_batch)
        rewards = jax.block_until_ready(transitions["rewards"])
        rollout_elapsed = time.perf_counter() - step_start
        if compiled_rollout:
            env_step_seconds += rollout_elapsed
        compiled_rollout = True

        advantages, returns = compute_gae(
            transitions["rewards"],
            transitions["values"],
            transitions["dones"],
            last_values,
            gamma=0.995,
            lam=0.95,
        )
        update_start = time.perf_counter()
        freeze_actor = update < args.critic_warmup_updates
        previous_params = params
        params, opt_state, metrics = update_jit(
            params, opt_state, transitions, advantages, returns, ppo_key,
            **({"freeze_actor": True} if freeze_actor else {}),
        )
        if freeze_actor:
            from .policy import TRAINABLE_ACTOR_KEYS
            params = {**params, **{k: previous_params[k] for k in TRAINABLE_ACTOR_KEYS if k in previous_params}}
        if args.critic_warmup_updates > 0 and update + 1 == args.critic_warmup_updates:
            opt_state = optimizer.init(params)
        metrics = jax.tree.map(lambda x: float(np.asarray(x)), jax.block_until_ready(metrics))
        update_elapsed = time.perf_counter() - update_start
        if compiled_update:
            ppo_seconds += update_elapsed
        compiled_update = True

        row = {
            "update": float(update),
            "mean_reward": float(np.mean(np.asarray(rewards))),
            "mean_speed": float(np.mean(np.asarray(transitions["speed"]))),
            "action_abs_mean": float(np.mean(np.abs(np.asarray(transitions["means"])))),
            "logstd_mean": float(np.mean(np.asarray(params["logstd"]))),
            "max_reward": float(np.max(np.asarray(rewards))),
            "done_rate": float(np.mean(np.asarray(transitions["dones"][-1]))),
            "success_rate": float(np.mean(np.asarray(transitions["success"][-1]))),
            "detach_rate": float(np.mean(np.asarray(transitions["detached"][-1]))),
            "loss": float(metrics["loss"]),
            "policy_loss": float(metrics["policy_loss"]),
            "value_loss": float(metrics["value_loss"]),
            "entropy": float(metrics["entropy"]),
            "approx_kl": float(metrics["approx_kl"]),
            "curriculum_stage": curriculum.name,
            "cruise_speed_min_m_s": curriculum.cruise_speed_min_m_s,
            "cruise_speed_max_m_s": curriculum.cruise_speed_max_m_s,
            "cruise_reward_weight": curriculum.reward_weight,
            "rollout_seconds": rollout_elapsed,
            "ppo_seconds": update_elapsed,
        }
        if args.eval_interval > 0 and ((update + 1) % args.eval_interval == 0 or update + 1 == updates):
            rng, eval_reset_key = jax.random.split(rng)
            eval_states, eval_obs = reset_jit(
                jax.random.split(eval_reset_key, num_envs)[:eval_count],
                jax.tree.map(lambda x: x[:eval_count], model_batch),
                cruise_min,
                cruise_max,
                cruise_weight,
            )
            eval_metrics, _eval_states, _eval_obs = eval_jit(params, eval_states, eval_obs, jax.tree.map(lambda x: x[:eval_count], model_batch))
            eval_summary = {
                "eval_mean_reward": float(np.mean(np.asarray(eval_metrics["rewards"]))),
                "eval_detach_rate": float(np.mean(np.asarray(eval_metrics["detached"][-1]))),
                "eval_success_rate": float(np.mean(np.asarray(eval_metrics["success"][-1]))),
                "eval_final_dist": float(np.mean(np.asarray(eval_metrics["dist"][-1]))),
            }
            row.update(eval_summary)
            print(json.dumps({"event": "periodic_eval", "update": float(update), **eval_summary}), flush=True)

        rows.append(row)
        if args.warm_start_run16 and not smoke and (update + 1) % 200 == 0:
            save_checkpoint(output_dir / "checkpoint_periodic.pkl", params, {
                "obs_dim": OBS_DIM, "action_dim": ACTION_DIM,
                "hidden_dim": args.hidden_dim, "seed": args.seed,
                "completed_updates": update + 1,
                "warm_start": "Run #16 firmware actor (44567e7)",
            })
        print(json.dumps({"event": "update", **row}), flush=True)
        deadline = args.deadline_epoch
        if args.deadline_file and Path(args.deadline_file).exists():
            try:
                deadline = float(Path(args.deadline_file).read_text().strip())
            except ValueError:
                pass
        if deadline and time.time() >= deadline:
            updates = update + 1
            print(json.dumps({"event": "deadline_reached", "completed_updates": updates}), flush=True)
            break

    metadata = {
        "gru_units": args.gru_units,
        "advanced_dr": args.advanced_dr,
        "obs_dim": OBS_DIM,
        "action_dim": ACTION_DIM,
        "hidden_dim": args.hidden_dim,
        "smoke": smoke,
        "num_envs": num_envs,
        "num_steps": num_steps,
        "updates": updates,
        "total_env_steps": num_envs * num_steps * updates,
        "seed": args.seed,
        "warm_start": "Run #16 firmware actor (44567e7)" if args.warm_start_run16 else (args.checkpoint or "scratch"),
        "learning_rate": args.learning_rate,
        "entropy_coef": args.entropy_coef,
        "critic_warmup_updates": args.critic_warmup_updates,
        "velocity_curriculum": [
            {
                "name": stage.name,
                "end_fraction": stage.end_fraction,
                "cruise_speed_min_m_s": stage.cruise_speed_min_m_s,
                "cruise_speed_max_m_s": stage.cruise_speed_max_m_s,
                "reward_weight": stage.reward_weight,
            }
            for stage in ((VELOCITY_CURRICULUM[-1],) if args.warm_start_run16 else VELOCITY_CURRICULUM)
        ],
    }
    checkpoint_path = output_dir / "checkpoint.pkl"
    save_checkpoint(checkpoint_path, params, metadata)

    csv_path = output_dir / "training_log.csv"
    with csv_path.open("w", newline="") as handle:
        fieldnames = list(dict.fromkeys(key for row in rows for key in row)) or ["update"]
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)
    write_plots(output_dir, rows)

    measured_env_steps = max(0, updates - 1) * num_envs * num_steps
    measured_updates = max(0, updates - 1)
    timing = {
        "wall_seconds": time.perf_counter() - wall_start,
        "env_steps_per_second_after_compile": (measured_env_steps / env_step_seconds) if env_step_seconds else None,
        "ppo_updates_per_second_after_compile": (measured_updates / ppo_seconds) if ppo_seconds else None,
        "rollout_seconds_first_update": rows[0]["rollout_seconds"] if rows else None,
        "ppo_seconds_first_update": rows[0]["ppo_seconds"] if rows else None,
    }
    summary = {"metadata": metadata, "timing": timing, "final_metrics": rows[-1] if rows else {}}
    (output_dir / "training_summary.json").write_text(json.dumps(summary, indent=2))
    print(json.dumps({"event": "train_done", "checkpoint": str(checkpoint_path), **summary}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
