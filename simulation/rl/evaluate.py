"""Fixed-suite evaluation for trained, untrained, or baseline AIDA policies."""

from __future__ import annotations

import argparse
import json
import math
import pickle
import time
from pathlib import Path

import jax
import jax.numpy as jnp
import numpy as np

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

from .env import ACTION_DIM, OBS_DIM, AidaRLEnv, EnvConfig
from .policy import deterministic_action, init_policy


def load_policy_or_untrained(checkpoint: str | None, seed: int = 0, hidden_dim: int = 64):
    if checkpoint:
        with Path(checkpoint).open("rb") as handle:
            payload = pickle.load(handle)
        return jax.tree.map(lambda x: jnp.asarray(x), payload["params"]), "checkpoint"
    return init_policy(jax.random.key(seed), OBS_DIM, ACTION_DIM, hidden_dim), "untrained"


def scenario_specs() -> list[dict]:
    specs = [
        {"key": "stationary_yaw_pan", "kind": "yaw", "goal": (0.0, 0.0), "goal_yaw": 0.0, "head_yaw": math.pi / 2.0},
    ]
    for degrees in range(0, 360, 45):
        angle = math.radians(degrees)
        specs.append(
            {
                "key": f"drive_{degrees:03d}",
                "kind": "drive",
                "goal": (0.30 * math.cos(angle), 0.30 * math.sin(angle)),
                "goal_yaw": angle,
                "head_yaw": 0.0,
            }
        )
    specs.extend(
        [
            {"key": "curve_left", "kind": "curve", "goal": (0.22, 0.18), "goal_yaw": math.pi / 3.0, "head_yaw": 0.0},
            {"key": "stop_and_go", "kind": "stop_go", "goal": (0.32, 0.0), "goal_yaw": 0.0, "head_yaw": 0.0},
            {"key": "combined_yaw_drive", "kind": "combined", "goal": (0.24, -0.18), "goal_yaw": -0.65, "head_yaw": -math.pi / 2.0},
        ]
    )
    return specs


def evaluate_scenario(env, params, spec: dict, seed: int, max_steps: int, deterministic: bool = True, step_jit=None) -> dict:
    del deterministic  # evaluation always uses the deterministic mean action
    if step_jit is None:
        step_jit = jax.jit(env.step)
    rng = jax.random.key(seed)
    goal_yaw = jnp.asarray(spec["goal_yaw"], dtype=jnp.float32)
    head_yaw = jnp.asarray(spec["head_yaw"], dtype=jnp.float32)
    state, obs = env.reset(
        rng,
        goal_pos=jnp.asarray(spec["goal"], dtype=jnp.float32),
        goal_yaw=goal_yaw,
        head_yaw_cmd=head_yaw,
    )
    traj = []
    lateral = []
    rewards = []
    detached = False
    success = False
    final_info = {}
    action = jnp.zeros((ACTION_DIM,), dtype=jnp.float32)
    switch_step = max_steps // 2
    for step in range(max_steps):
        if spec["kind"] == "curve" and step == switch_step:
            state = state._replace(goal_pos=jnp.asarray((0.30, -0.02), dtype=jnp.float32), goal_yaw=jnp.asarray(-0.25, dtype=jnp.float32))
        elif spec["kind"] == "stop_go" and step == max_steps // 3:
            state = state._replace(goal_pos=jnp.asarray((0.12, 0.0), dtype=jnp.float32))
        elif spec["kind"] == "stop_go" and step == 2 * max_steps // 3:
            state = state._replace(goal_pos=jnp.asarray(spec["goal"], dtype=jnp.float32))
        elif spec["kind"] in ("yaw", "combined") and step == switch_step:
            state = state._replace(head_yaw_cmd=-head_yaw)
        action = deterministic_action(params, obs)
        state, obs, reward, done, info = step_jit(state, action)
        traj.append(np.asarray(state.data.xpos[env.bodies["shell"], :2]))
        lateral.append(float(info["head_lateral"]))
        rewards.append(float(reward))
        detached = detached or bool(info["detached"])
        success = success or bool(info["success"])
        final_info = {key: float(value) for key, value in info.items()}
        if bool(done):
            break
    final_info = final_info or {"dist": float("nan"), "heading_error": float("nan"), "head_yaw_error": float("nan"), "speed": float("nan")}
    return {
        "scenario": spec["key"],
        "steps": len(rewards),
        "detached": detached,
        "success": success,
        "stop_position_error_m": final_info["dist"],
        "heading_error_rad": final_info["heading_error"],
        "heading_error_deg": math.degrees(final_info["heading_error"]),
        "head_yaw_error_rad": final_info["head_yaw_error"],
        "head_yaw_error_deg": math.degrees(final_info["head_yaw_error"]),
        "max_head_lateral_mm": 1000.0 * max(lateral or [0.0]),
        "final_speed_m_s": final_info.get("speed", float("nan")),
        "mean_reward": float(np.mean(rewards or [0.0])),
        "trajectory_xy": np.asarray(traj),
    }


def plot_evaluations(output_dir: Path, results: list[dict]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(7, 7))
    for result in results:
        traj = result.pop("trajectory_xy")
        if len(traj):
            ax.plot(traj[:, 0], traj[:, 1], label=result["scenario"], alpha=0.8)
            ax.plot(traj[-1, 0], traj[-1, 1], "k.", ms=3)
    ax.set_aspect("equal")
    ax.grid(True, alpha=0.3)
    ax.set_xlabel("x [m]")
    ax.set_ylabel("y [m]")
    ax.set_title("MJX evaluation shell trajectories")
    if len(results) <= 12:
        ax.legend(fontsize=6)
    fig.tight_layout()
    fig.savefig(output_dir / "evaluation_trajectories.png", dpi=150)
    plt.close(fig)


def run_suite(
    checkpoint: str | None,
    output: str | Path,
    smoke: bool = False,
    seed: int = 0,
    max_steps: int | None = None,
) -> dict:
    output_dir = Path(output)
    output_dir.mkdir(parents=True, exist_ok=True)
    params, policy_kind = load_policy_or_untrained(checkpoint, seed)
    steps = max_steps or (40 if smoke else 400)
    env = AidaRLEnv(EnvConfig(max_episode_steps=steps, terminate_on_success=False))
    specs = scenario_specs()
    if smoke:
        wanted = {"stationary_yaw_pan", "drive_000", "combined_yaw_drive"}
        specs = [spec for spec in specs if spec["key"] in wanted]
    started = time.perf_counter()
    step_jit = jax.jit(env.step)
    results = [
        evaluate_scenario(env, params, spec, seed + 1000 + index, steps, step_jit=step_jit)
        for index, spec in enumerate(specs)
    ]
    serializable = []
    trajectories = []
    for result in results:
        copy = dict(result)
        trajectories.append({"scenario": copy["scenario"], "trajectory_xy": copy.pop("trajectory_xy")})
        serializable.append(copy)
    aggregate = {
        "policy": policy_kind,
        "smoke": smoke,
        "scenario_count": len(serializable),
        "detachment_count": int(sum(bool(row["detached"]) for row in serializable)),
        "success_count": int(sum(bool(row["success"]) for row in serializable)),
        "mean_stop_position_error_m": float(np.mean([row["stop_position_error_m"] for row in serializable])),
        "mean_abs_heading_error_deg": float(np.mean([abs(row["heading_error_deg"]) for row in serializable])),
        "mean_abs_head_yaw_error_deg": float(np.mean([abs(row["head_yaw_error_deg"]) for row in serializable])),
        "max_head_lateral_mm": float(max(row["max_head_lateral_mm"] for row in serializable)),
        "wall_seconds": time.perf_counter() - started,
    }
    for row, traj in zip(serializable, trajectories):
        row["trajectory_xy"] = traj["trajectory_xy"]
    plot_evaluations(output_dir, [dict(row) for row in serializable])
    for row in serializable:
        row.pop("trajectory_xy", None)
    report = {"aggregate": aggregate, "scenarios": serializable}
    (output_dir / "evaluation.json").write_text(json.dumps(report, indent=2, allow_nan=True))
    print(json.dumps({"event": "eval_done", **aggregate, "output": str(output_dir)}), flush=True)
    return report


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--checkpoint", default=None)
    parser.add_argument("--output", default="results/mjx_rl/eval")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--max-steps", type=int, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    run_suite(args.checkpoint, args.output, smoke=args.smoke, seed=args.seed, max_steps=args.max_steps)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
