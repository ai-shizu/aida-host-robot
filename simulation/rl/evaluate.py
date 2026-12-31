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

from mujoco import mjx

from .env import ACTION_DIM, CAPTURE_LIMIT_M, OBS_DIM, AidaRLEnv, EnvConfig, yaw_from_matrix
from .mjcf import (
    DEFAULT_MODEL_CONFIG,
    DESIGN_HEAD_COM_ABOVE_SHELL_TOP_M,
    DESIGN_HEAD_MASS_KG,
    RLModelConfig,
    V4_HEAD_COM_ABOVE_SHELL_TOP_M,
    V4_HEAD_MASS_KG,
    head_model_config,
)
from .policy import advance_recurrent, deterministic_action, init_policy, pack_recurrent


def load_policy_or_untrained(checkpoint: str | None, seed: int = 0, hidden_dim: int = 64):
    if checkpoint:
        with Path(checkpoint).open("rb") as handle:
            payload = pickle.load(handle)
        return jax.tree.map(lambda x: jnp.asarray(x), payload["params"]), "checkpoint"
    return init_policy(jax.random.key(seed), OBS_DIM, ACTION_DIM, hidden_dim), "untrained"


def initialize_emergency_speed(env: AidaRLEnv, state, speed_m_s: float):
    """Initialize a coherent rolling state for emergency-stop evaluation."""
    identity_quat = jnp.asarray([1.0, 0.0, 0.0, 0.0], dtype=jnp.float32)
    qpos = state.data.qpos
    for joint in ("shell_free", "chassis_free", "head_free"):
        qpos = qpos.at[env.qposadr[joint] + 3 : env.qposadr[joint] + 7].set(identity_quat)
    qvel = state.data.qvel
    shell_adr = env.qveladr["shell_free"]
    qvel = qvel.at[shell_adr].set(jnp.asarray(speed_m_s, dtype=jnp.float32))
    qvel = qvel.at[shell_adr + 4].set(jnp.asarray(speed_m_s / env.model_config.sphere_radius_m, dtype=jnp.float32))
    for joint in ("chassis_free", "head_free"):
        qvel = qvel.at[env.qveladr[joint]].set(jnp.asarray(speed_m_s, dtype=jnp.float32))
    wheel_speed = jnp.asarray(speed_m_s / env.model_config.wheel_radius_m, dtype=jnp.float32)
    qvel = qvel.at[env.qveladr["wheel_left_spin"]].set(wheel_speed)
    qvel = qvel.at[env.qveladr["wheel_right_spin"]].set(wheel_speed)
    data = mjx.forward(env.model, state.data.replace(qpos=qpos, qvel=qvel))
    # The goal is stored in the odometry frame defined by the reset pose.
    # Resetting the bodies to yaw 0 moves that frame, so re-anchor
    # initial_yaw (and the progress reference prev_dist) to the new pose;
    # otherwise the e-stop goal is rotated by the stale random reset yaw.
    initial_yaw = yaw_from_matrix(data.xmat[env.bodies["chassis"]]).astype(jnp.float32)
    shell_pos = data.qpos[env.qposadr["shell_free"] : env.qposadr["shell_free"] + 2]
    c = jnp.cos(initial_yaw)
    sn = jnp.sin(initial_yaw)
    world_goal = state.initial_shell_pos + jnp.array(
        [
            c * state.goal_pos[0] - sn * state.goal_pos[1],
            sn * state.goal_pos[0] + c * state.goal_pos[1],
        ],
        dtype=jnp.float32,
    )
    prev_dist = jnp.linalg.norm(world_goal - shell_pos).astype(jnp.float32)
    cruise_command = float(jnp.clip(wheel_speed / env.model_config.motor_max_speed_rad_s, -1.0, 1.0))
    cruise_action = jnp.asarray([cruise_command, cruise_command, 0.0], dtype=jnp.float32)
    return state._replace(
        data=data,
        prev_action=cruise_action,
        smoothed_action=cruise_action,
        initial_yaw=initial_yaw,
        prev_dist=prev_dist,
    )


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
            {"key": "emergency_stop_015", "kind": "emergency_stop", "goal": (0.30, 0.0), "goal_yaw": 0.0, "head_yaw": 0.0, "entry_speed": 0.15},
            {"key": "emergency_stop_020", "kind": "emergency_stop", "goal": (0.30, 0.0), "goal_yaw": 0.0, "head_yaw": 0.0, "entry_speed": 0.20},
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
    is_emergency = spec["kind"] == "emergency_stop"
    if is_emergency:
        max_steps = max(max_steps, 100)
        state = initialize_emergency_speed(env, state, float(spec["entry_speed"]))

    traj = []
    lateral = []
    rewards = []
    speeds = []
    dists = []
    memory = None
    detached = False
    success = False
    final_info = {}
    switch_step = max_steps // 2
    brake_step = 0
    brake_started = False
    brake_phase_reached = False
    brake_position = None
    entry_speed = float("nan")
    pre_brake_gap = float("nan")
    braking_distance = float("nan")
    stop_step = -1
    brake_lateral = []
    brake_gaps = []
    brake_horizontal = []
    brake_vertical = []

    for step in range(max_steps):
        if spec["kind"] == "curve" and step == switch_step:
            state = state._replace(goal_pos=jnp.asarray((0.30, -0.02), dtype=jnp.float32), goal_yaw=jnp.asarray(-0.25, dtype=jnp.float32))
        elif spec["kind"] == "stop_go" and step == max_steps // 3:
            state = state._replace(goal_pos=jnp.asarray((0.12, 0.0), dtype=jnp.float32))
        elif spec["kind"] == "stop_go" and step == 2 * max_steps // 3:
            state = state._replace(goal_pos=jnp.asarray(spec["goal"], dtype=jnp.float32))
        elif spec["kind"] in ("yaw", "combined") and step == switch_step:
            state = state._replace(head_yaw_cmd=-head_yaw)
            # Refresh only the command-dependent slots 23-25 so the policy
            # sees the flipped head-yaw command on this same control step.
            obs = obs.at[23:26].set(env.observation(state)[23:26])

        memory_obs = pack_recurrent(params, obs, memory) if "gru_wx" in params else obs
        action = deterministic_action(params, memory_obs)
        if is_emergency:
            if not brake_started:
                brake_started = True
                brake_phase_reached = True
                shell_adr = env.qveladr["shell_free"]
                shell_vel = np.asarray(state.data.qvel[shell_adr : shell_adr + 2])
                entry_speed = float(np.linalg.norm(shell_vel))
                pre_brake_gap = float(env.magnet_metrics(state.data, state.params)[3])
                brake_position = np.asarray(state.data.xpos[env.bodies["shell"], :2]).copy()
            action = action.at[:2].set(0.0)

        attached_before_step = not detached
        state, obs, reward, done, info = step_jit(state, action)
        if "gru_wx" in params:
            memory = advance_recurrent(params, memory_obs, obs, done)[26:]
        shell_xy = np.asarray(state.data.xpos[env.bodies["shell"], :2])
        traj.append(shell_xy)
        if attached_before_step:
            lateral.append(float(info["head_lateral"]))
        rewards.append(float(reward))
        speeds.append(float(info["speed"]))
        dists.append(float(info["dist"]))
        detached = detached or bool(info["detached"])
        success = success or bool(info["success"])
        final_info = {key: float(value) for key, value in info.items()}

        if brake_started:
            # Keep measuring after detachment: once the magnet releases, the
            # head keeps sliding, and those samples are part of the stop.
            brake_lateral.append(float(info["head_lateral"]))
            brake_gaps.append(float(info["magnet_gap"]))
            head_rel = np.asarray(
                state.data.xpos[env.bodies["head"]] - state.data.xpos[env.bodies["shell"]]
            )
            brake_horizontal.append(float(np.linalg.norm(head_rel[:2])))
            brake_vertical.append(float(head_rel[2]))
            if float(info["speed"]) < env.config.stop_speed_tolerance_m_s:
                stop_step = step
                braking_distance = float(np.linalg.norm(shell_xy - brake_position))
                break
        if bool(done) and not is_emergency:
            break

    final_info = final_info or {"dist": float("nan"), "heading_error": float("nan"), "head_yaw_error": float("nan"), "speed": float("nan")}
    cruise_pairs = [
        (speed, dist)
        for speed, dist in zip(speeds, dists)
        if dist > env.config.cruise_goal_distance_m
    ]
    cruise_speeds = [speed for speed, _dist in cruise_pairs]
    mean_cruise_speed = float(np.mean(cruise_speeds)) if cruise_speeds else float("nan")
    cruise_in_band = (
        float(np.mean([
            env.config.cruise_speed_min_m_s <= speed <= env.config.cruise_speed_max_m_s
            for speed in cruise_speeds
        ]))
        if cruise_speeds
        else float("nan")
    )
    result = {
        "scenario": spec["key"],
        "kind": spec["kind"],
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
        "mean_cruise_speed_m_s": mean_cruise_speed,
        "cruise_in_band_fraction": cruise_in_band,
        "cruise_step_count": len(cruise_speeds),
        "target_cruise_speed_m_s": final_info.get("target_cruise_speed", float(state.target_cruise_speed)),
        "trajectory_xy": np.asarray(traj),
    }
    if is_emergency:
        max_brake_lateral = max(brake_lateral or [float("nan")])
        max_brake_gap = max(brake_gaps or [float("nan")])
        max_brake_horizontal = max(brake_horizontal or [float("nan")])
        min_brake_vertical = min(brake_vertical or [float("nan")])
        max_head_lift_m = max(0.0, max_brake_gap - pre_brake_gap) if brake_gaps else float("nan")
        # Mirror every release condition in AidaRLEnv.step so a detached run
        # cannot report a positive detachment margin.
        detachment_margin = min(
            1.0 - max_brake_lateral / CAPTURE_LIMIT_M,
            1.0 - max_brake_gap / 0.035,
            1.0 - max_brake_horizontal / 0.055,
            (min_brake_vertical - 0.040) / 0.040,
        )
        result.update(
            {
                "entry_speed_target_m_s": float(spec["entry_speed"]),
                "entry_speed_m_s": entry_speed,
                "brake_step": brake_step,
                "brake_phase_reached": brake_phase_reached,
                "stopped": stop_step >= 0,
                "stop_step": stop_step,
                "braking_distance_m": braking_distance,
                "max_head_slip_mm": 1000.0 * max_brake_lateral,
                "max_head_lift_mm": 1000.0 * max_head_lift_m,
                "pre_brake_magnet_gap_m": pre_brake_gap,
                "max_magnet_gap_m": max_brake_gap,
                "max_head_horizontal_offset_mm": 1000.0 * max_brake_horizontal,
                "min_head_vertical_offset_mm": 1000.0 * min_brake_vertical,
                "detachment_margin": detachment_margin,
                "gap_detachment_margin": 1.0 - max_brake_gap / 0.035,
            }
        )
    return result


LEGACY_ALL_SCENARIO_METRIC_NOTE = (
    "mean_stop_position_error_m / mean_abs_heading_error_deg / success_count average or count all "
    "scenarios, including the 2 emergency-stop scenarios (legacy, kept for continuity). "
    "Before 2026-12-30 the emergency-stop scenarios were measured in a wrongly rotated goal frame. "
    "Accuracy metrics for gates use the non_emergency_* fields (the 12 non-emergency-stop scenarios)."
)


def accuracy_metrics(rows: list[dict]) -> dict:
    """Stop/heading accuracy over the non-emergency-stop scenarios.

    Emergency-stop scenarios start at speed and end when the robot brakes, so
    they test detachment, braking distance and margin, not goal arrival.
    """
    drive_rows = [row for row in rows if row["kind"] != "emergency_stop"]
    out = {
        "non_emergency_scenario_count": len(drive_rows),
        "non_emergency_success_count": int(sum(bool(row["success"]) for row in drive_rows)),
        "non_emergency_mean_stop_position_error_m": float("nan"),
        "non_emergency_mean_abs_heading_error_deg": float("nan"),
        "non_emergency_worst_stop_position_error_m": float("nan"),
        "non_emergency_worst_stop_scenario": None,
        "non_emergency_scenario_success": {row["scenario"]: bool(row["success"]) for row in drive_rows},
        "non_emergency_scenario_stop_error_m": {row["scenario"]: float(row["stop_position_error_m"]) for row in drive_rows},
    }
    if drive_rows:
        out["non_emergency_mean_stop_position_error_m"] = float(np.mean([row["stop_position_error_m"] for row in drive_rows]))
        out["non_emergency_mean_abs_heading_error_deg"] = float(
            np.mean([abs(row["heading_error_deg"]) for row in drive_rows])
        )
        worst = max(drive_rows, key=lambda row: float(row["stop_position_error_m"]))
        out["non_emergency_worst_stop_position_error_m"] = float(worst["stop_position_error_m"])
        out["non_emergency_worst_stop_scenario"] = worst["scenario"]
    return out


ACCURACY_CASE_KEYS = (
    "non_emergency_scenario_count",
    "non_emergency_success_count",
    "non_emergency_mean_stop_position_error_m",
    "non_emergency_mean_abs_heading_error_deg",
    "non_emergency_worst_stop_position_error_m",
    "non_emergency_worst_stop_scenario",
    "non_emergency_scenario_success",
)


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


# Run #15: fixed head-mass evaluation cases.  CoM heights for 60 g and 64 g
# are linearly interpolated from the PLA shell thickness sweep
# (56.17 g / 12.15 mm at 0.85 mm, 59.54 g / 12.65 mm at 1.0 mm,
# 64.06 g / 13.25 mm at 1.2 mm).
HEAD_MASS_EVAL_CASES: tuple[tuple[str, float, float], ...] = (
    ("design_lw_pla_46g", DESIGN_HEAD_MASS_KG, DESIGN_HEAD_COM_ABOVE_SHELL_TOP_M),
    ("pla_085_56g", 0.05617, 0.01215),
    ("pla_v3_59g", 0.05877, 0.01258),
    ("pla_v4_60g", V4_HEAD_MASS_KG, V4_HEAD_COM_ABOVE_SHELL_TOP_M),
    ("pla_60g", 0.06000, 0.01272),
    ("pla_64g", 0.06400, 0.01324),
    ("pla_v6_67g", DEFAULT_MODEL_CONFIG.head_mass_kg, DEFAULT_MODEL_CONFIG.head_com_above_shell_top_m),
)


def run_suite(
    checkpoint: str | None,
    output: str | Path,
    smoke: bool = False,
    seed: int = 0,
    max_steps: int | None = None,
    model_config: RLModelConfig | None = None,
    params_override=None,
    policy_label: str | None = None,
) -> dict:
    output_dir = Path(output)
    output_dir.mkdir(parents=True, exist_ok=True)
    if params_override is None:
        params, policy_kind = load_policy_or_untrained(checkpoint, seed)
    else:
        params = params_override
        policy_kind = policy_label or "provided"
    steps = max_steps or (40 if smoke else 400)
    env = AidaRLEnv(
        EnvConfig(max_episode_steps=max(steps, 100), terminate_on_success=False),
        model_config=model_config if model_config is not None else DEFAULT_MODEL_CONFIG,
    )
    specs = scenario_specs()
    if smoke:
        wanted = {"stationary_yaw_pan", "drive_000", "combined_yaw_drive", "emergency_stop_015", "emergency_stop_020"}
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
    cruise_rows = [
        row
        for row in serializable
        if row["kind"] in {"drive", "curve", "stop_go", "combined"} and row["cruise_step_count"] > 0
    ]
    cruise_steps = int(sum(row["cruise_step_count"] for row in cruise_rows))
    if cruise_steps:
        mean_cruise_speed = sum(row["mean_cruise_speed_m_s"] * row["cruise_step_count"] for row in cruise_rows) / cruise_steps
        cruise_in_band = sum(row["cruise_in_band_fraction"] * row["cruise_step_count"] for row in cruise_rows) / cruise_steps
    else:
        mean_cruise_speed = float("nan")
        cruise_in_band = float("nan")
    emergency_rows = [row for row in serializable if row["kind"] == "emergency_stop"]

    def finite_values(key: str, rows=emergency_rows) -> list[float]:
        return [float(row[key]) for row in rows if np.isfinite(float(row.get(key, float("nan"))))]

    def finite_mean(key: str) -> float:
        values = finite_values(key)
        return float(np.mean(values)) if values else float("nan")

    def finite_max(key: str) -> float:
        values = finite_values(key)
        return float(np.max(values)) if values else float("nan")

    def finite_min(key: str) -> float:
        values = finite_values(key)
        return float(np.min(values)) if values else float("nan")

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
        "mean_cruise_speed_m_s": float(mean_cruise_speed),
        "cruise_in_band_fraction": float(cruise_in_band),
        "emergency_stop_count": len(emergency_rows),
        "emergency_stop_detached_count": int(sum(bool(row["detached"]) for row in emergency_rows)),
        "emergency_stop_mean_entry_speed_m_s": finite_mean("entry_speed_m_s"),
        "emergency_stop_mean_braking_distance_m": finite_mean("braking_distance_m"),
        "emergency_stop_max_braking_distance_m": finite_max("braking_distance_m"),
        "emergency_stop_max_head_slip_mm": finite_max("max_head_slip_mm"),
        "emergency_stop_max_head_lift_mm": finite_max("max_head_lift_mm"),
        "emergency_stop_min_detachment_margin": finite_min("detachment_margin"),
        "emergency_stop_min_gap_detachment_margin": finite_min("gap_detachment_margin"),
        "wall_seconds": time.perf_counter() - started,
    }
    aggregate.update(accuracy_metrics(serializable))
    aggregate["legacy_all_scenario_metric_note"] = LEGACY_ALL_SCENARIO_METRIC_NOTE
    for row, traj in zip(serializable, trajectories):
        row["trajectory_xy"] = traj["trajectory_xy"]
    plot_evaluations(output_dir, [dict(row) for row in serializable])
    for row in serializable:
        row.pop("trajectory_xy", None)
    aggregate["head_mass_g"] = 1000.0 * float(env.model_config.head_mass_kg)
    aggregate["head_com_mm"] = 1000.0 * float(env.model_config.head_com_above_shell_top_m)
    report = {"aggregate": aggregate, "scenarios": serializable}
    (output_dir / "evaluation.json").write_text(json.dumps(report, indent=2, allow_nan=True))
    print(json.dumps({"event": "eval_done", **aggregate, "output": str(output_dir)}), flush=True)
    return report


def run_head_mass_suite(
    checkpoint: str | None,
    output: str | Path,
    smoke: bool = False,
    seed: int = 0,
    max_steps: int | None = None,
    params_override=None,
    policy_label: str | None = None,
) -> dict:
    """Evaluate one checkpoint at each fixed head mass / CoM case."""
    output_dir = Path(output)
    output_dir.mkdir(parents=True, exist_ok=True)
    cases = []
    for name, mass_kg, com_m in HEAD_MASS_EVAL_CASES:
        report = run_suite(
            checkpoint,
            output_dir / name,
            smoke=smoke,
            seed=seed,
            max_steps=max_steps,
            model_config=head_model_config(mass_kg, com_m),
            params_override=params_override,
            policy_label=policy_label,
        )
        agg = report["aggregate"]
        cases.append(
            {
                "case": name,
                "head_mass_g": 1000.0 * mass_kg,
                "head_com_mm": 1000.0 * com_m,
                "scenario_count": agg["scenario_count"],
                "detachment_count": agg["detachment_count"],
                "emergency_stop_detached_count": agg["emergency_stop_detached_count"],
                "emergency_stop_count": agg["emergency_stop_count"],
                "emergency_stop_mean_braking_distance_m": agg["emergency_stop_mean_braking_distance_m"],
                "emergency_stop_max_braking_distance_m": agg["emergency_stop_max_braking_distance_m"],
                "emergency_stop_min_detachment_margin": agg["emergency_stop_min_detachment_margin"],
                "max_head_lateral_mm": agg["max_head_lateral_mm"],
                "mean_stop_position_error_m": agg["mean_stop_position_error_m"],
                "mean_abs_heading_error_deg": agg["mean_abs_heading_error_deg"],
                "mean_abs_head_yaw_error_deg": agg["mean_abs_head_yaw_error_deg"],
                "mean_cruise_speed_m_s": agg["mean_cruise_speed_m_s"],
                "success_count": agg["success_count"],
            }
        )
        cases[-1].update({key: agg[key] for key in ACCURACY_CASE_KEYS})
    summary = {
        "smoke": smoke,
        "max_steps": max_steps,
        "legacy_all_scenario_metric_note": LEGACY_ALL_SCENARIO_METRIC_NOTE,
        "cases": cases,
    }
    (output_dir / "head_mass_suite.json").write_text(json.dumps(summary, indent=2, allow_nan=True))
    print(json.dumps({"event": "head_mass_suite_done", **summary, "output": str(output_dir)}), flush=True)
    return summary


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser()
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--checkpoint", default=None)
    parser.add_argument("--output", default="results/mjx_rl/eval")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--head-mass-g", type=float, default=None, help="override head mass in grams")
    parser.add_argument(
        "--head-com-mm",
        type=float,
        default=None,
        help="override head CoM height above the sphere top in mm (defaults to the nominal)",
    )
    parser.add_argument(
        "--head-mass-suite",
        action="store_true",
        help="evaluate the design 46.16 g head and the PLA 56.17 g, v3 58.77 g, v4 59.67 g, 60 g, 64 g and v6 67.35 g heads",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_arg_parser().parse_args(argv)
    if args.head_mass_suite:
        run_head_mass_suite(args.checkpoint, args.output, smoke=args.smoke, seed=args.seed, max_steps=args.max_steps)
        return 0
    model_config = None
    if args.head_mass_g is not None or args.head_com_mm is not None:
        mass_kg = args.head_mass_g / 1000.0 if args.head_mass_g is not None else DEFAULT_MODEL_CONFIG.head_mass_kg
        com_m = (
            args.head_com_mm / 1000.0
            if args.head_com_mm is not None
            else DEFAULT_MODEL_CONFIG.head_com_above_shell_top_m
        )
        model_config = head_model_config(mass_kg, com_m)
    run_suite(
        args.checkpoint,
        args.output,
        smoke=args.smoke,
        seed=args.seed,
        max_steps=args.max_steps,
        model_config=model_config,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
