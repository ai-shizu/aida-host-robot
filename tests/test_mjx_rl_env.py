from __future__ import annotations

import json
import math
from pathlib import Path

import jax
import jax.numpy as jnp
import mujoco
import numpy as np
import pytest

from simulation.rl.env import (
    ACTION_DIM,
    CAPTURE_LIMIT_M,
    OBS_DIM,
    PARAM_DIM,
    AidaRLEnv,
    EnvConfig,
    cruise_speed_reward,
    sample_mjx_model_batch,
    seam_step_velocity_impulse,
    shell_seam_signed_distance,
)
from simulation.rl.mjcf import DEFAULT_MODEL_CONFIG, build_model, randomized_model_config


@pytest.fixture(scope="module")
def env() -> AidaRLEnv:
    return AidaRLEnv(EnvConfig(max_episode_steps=30))


def test_mjx_model_builds_and_step_shapes_are_finite(env: AidaRLEnv) -> None:
    assert env.mj_model.nu == 3
    assert env.mj_model.nbody == 7
    state, obs = env.reset(jax.random.key(0))
    assert obs.shape == (OBS_DIM,)
    next_state, next_obs, reward, done, info = env.step(state, jnp.zeros(ACTION_DIM))
    assert next_obs.shape == (OBS_DIM,)
    assert np.all(np.isfinite(np.asarray(next_obs)))
    assert np.all(np.isfinite(np.asarray(next_state.data.qpos)))
    assert np.isfinite(float(reward))
    assert not bool(done)
    assert set(info) >= {"dist", "heading_error", "head_lateral", "detached", "success"}


def test_vectorized_reset_randomization_ranges(env: AidaRLEnv) -> None:
    keys = jax.random.split(jax.random.key(1), 8)
    states, obs = jax.jit(jax.vmap(env.reset))(keys)
    assert obs.shape == (8, OBS_DIM)
    params = np.asarray(states.params)
    assert params.shape == (8, PARAM_DIM)
    checks = [
        (0, 0.90, 1.25),
        (1, -0.001, 0.001),
        (2, 0.030, 0.120),
        (3, 0.75, 1.15),
        (4, 0.001, 0.010),
    ]
    for index, low, high in checks:
        assert np.all(params[:, index] >= low - 1e-6)
        assert np.all(params[:, index] <= high + 1e-6)


def test_batched_contact_randomized_models_step(env: AidaRLEnv) -> None:
    models = sample_mjx_model_batch(4, seed=9, variant_count=2)
    keys = jax.random.split(jax.random.key(9), 4)
    states, obs = jax.jit(env.batch_reset)(keys, models)
    assert obs.shape == (4, OBS_DIM)
    step = jax.jit(env.batch_step)
    infos = None
    for _ in range(10):
        states, obs, rewards, dones, infos = step(states, jnp.zeros((4, ACTION_DIM)), models)
    assert obs.shape == (4, OBS_DIM)
    assert np.all(np.isfinite(np.asarray(rewards)))
    assert not np.any(np.asarray(dones))
    assert not np.any(np.asarray(infos["detached"]))
    assert np.max(np.asarray(infos["head_lateral"])) < 0.005


def test_detachment_is_detected_from_excess_lateral_offset(env: AidaRLEnv) -> None:
    from mujoco import mjx

    state, _obs = env.reset(jax.random.key(2))
    qpos = state.data.qpos
    head_adr = env.qposadr["head_free"]
    qpos = qpos.at[head_adr].add(CAPTURE_LIMIT_M + 0.010)
    data = mjx.forward(env.model, state.data.replace(qpos=qpos))
    state = state._replace(data=data)
    _next_state, _obs, reward, done, info = env.step(state, jnp.zeros(ACTION_DIM))
    assert bool(info["detached"])
    assert bool(done)
    assert float(reward) < -10.0


def test_model_level_randomization_ranges() -> None:
    config = randomized_model_config(3)
    assert 0.097 <= config.ballast_mass_kg <= 0.160
    assert 0.8 * 0.70 <= config.wheel_friction <= 0.8 * 1.20
    assert 0.002 * 0.70 <= config.contact_solref_timeconst_s <= 0.002 * 1.30
    assert 0.85 <= config.contact_solimp_scale <= 1.15
    assert 0.95 <= config.mass_inertia_scale <= 1.05
    assert 0.03 * 0.75 <= config.servo_max_torque_nm <= 0.03 * 1.15
    model = build_model(config)
    assert model.nu == 3
    # Wheel torque cap is the MG12 rated torque (0.0343 N*m), randomized
    # 0.75x-1.15x like the servo; it used to assert the old 0.003 N*m cap.
    assert 0.0343 * 0.75 - 1e-9 <= config.motor_max_torque_nm <= 0.0343 * 1.15 + 1e-9
    assert np.allclose(np.abs(model.actuator_forcerange[:2]), config.motor_max_torque_nm, atol=1e-7)


def test_cruise_target_sampling_range_and_reward_term(env: AidaRLEnv) -> None:
    keys = jax.random.split(jax.random.key(12), 16)
    states, _obs = jax.jit(jax.vmap(env.reset))(keys)
    targets = np.asarray(states.target_cruise_speed)
    assert np.all(targets >= 0.15 - 1e-6)
    assert np.all(targets <= 0.20 + 1e-6)

    state, _obs = env.reset(
        jax.random.key(13), cruise_speed_min=0.15, cruise_speed_max=0.16, cruise_reward_weight=0.3
    )
    assert 0.15 <= float(state.target_cruise_speed) <= 0.16
    assert float(state.cruise_reward_weight) == pytest.approx(0.3)
    noiseless_obs = env.observation(state)
    assert float(noiseless_obs[22]) == pytest.approx(float(state.target_cruise_speed))

    # Run #7 braking zone starts at 0.22 m, so cruise tracking is checked at 0.30 m.
    tracking_good = float(cruise_speed_reward(0.175, 0.175, 0.30, 1.0))
    tracking_bad = float(cruise_speed_reward(0.02, 0.175, 0.30, 1.0))
    braking_slow = float(cruise_speed_reward(0.005, 0.175, 0.02, 1.0))
    braking_fast = float(cruise_speed_reward(0.18, 0.175, 0.02, 1.0))
    assert tracking_good > tracking_bad
    assert braking_slow > braking_fast
    assert float(cruise_speed_reward(0.175, 0.175, 0.30, 0.5)) == pytest.approx(0.5 * tracking_good)
    # Run #12 starts the taper at 0.22 m, so 0.26 m still prefers the cruise
    # band.  Deep inside the taper (0.04 m) a slow speed beats cruising.
    assert float(cruise_speed_reward(0.175, 0.175, 0.26, 1.0)) > float(cruise_speed_reward(0.15, 0.175, 0.26, 1.0))
    assert float(cruise_speed_reward(0.02, 0.175, 0.04, 1.0)) > float(cruise_speed_reward(0.175, 0.175, 0.04, 1.0))


def test_table_tilt_randomization_angle_and_nominal_disable() -> None:
    config = randomized_model_config(4)
    tilt_deg = math.degrees(config.table_tilt_angle_rad)
    assert 1.0 <= tilt_deg <= 2.0
    model = build_model(config)
    gravity = np.asarray(model.opt.gravity, dtype=float)
    measured_tilt_deg = math.degrees(math.atan2(math.hypot(gravity[0], gravity[1]), -gravity[2]))
    assert measured_tilt_deg == pytest.approx(tilt_deg, rel=1e-5)
    assert np.linalg.norm(gravity) == pytest.approx(config.gravity_m_s2, rel=1e-6)

    nominal = randomized_model_config(
        4,
        DEFAULT_MODEL_CONFIG.with_overrides(
            randomize_table_tilt=False,
            randomize_chassis_cog=False,
        ),
    )
    assert nominal.table_tilt_angle_rad == 0.0
    assert nominal.chassis_com_x_offset_m == 0.0
    assert nominal.chassis_com_y_offset_m == 0.0
    assert np.asarray(build_model(nominal).opt.gravity)[:2] == pytest.approx(np.array([0.0, 0.0]))


def test_chassis_cog_offset_magnitude_is_two_to_three_mm() -> None:
    for seed in range(8):
        config = randomized_model_config(seed)
        magnitude = math.hypot(config.chassis_com_x_offset_m, config.chassis_com_y_offset_m)
        assert 0.002 <= magnitude <= 0.003




def test_onboard_observation_reset_and_first_step_conventions(env: AidaRLEnv) -> None:
    state, _noisy_obs = env.reset(jax.random.key(31), goal_pos=jnp.array([0.25, -0.10]), goal_yaw=0.4)
    obs = env.observation(state)
    assert float(state.odom_x) == pytest.approx(0.0)
    assert float(state.odom_y) == pytest.approx(0.0)
    assert float(state.odom_yaw) == pytest.approx(0.0)
    assert float(obs[0]) == pytest.approx(0.25, abs=1e-6)
    assert float(obs[1]) == pytest.approx(-0.10, abs=1e-6)
    assert float(obs[2]) == pytest.approx(math.sin(0.4), abs=1e-6)
    assert float(obs[3]) == pytest.approx(math.cos(0.4), abs=1e-6)
    assert float(obs[4]) == pytest.approx(math.hypot(0.25, -0.10), abs=1e-6)
    assert float(obs[5]) == pytest.approx(0.0, abs=1e-6)
    assert float(obs[6]) == pytest.approx(0.0, abs=1e-6)
    assert float(obs[14]) == pytest.approx(9.81, rel=1e-4)

    action = jnp.asarray([0.2, 0.2, 1.0], dtype=jnp.float32)
    next_state, _reward_obs, _reward, _done, _info = env.step(state, action)
    next_obs = env.observation(next_state)
    qvel = next_state.data.qvel
    wheel_l = qvel[env.qveladr["wheel_left_spin"]]
    wheel_r = qvel[env.qveladr["wheel_right_spin"]]
    chassis_adr = env.qveladr["chassis_free"]
    gyro = qvel[chassis_adr + 3 : chassis_adr + 6]
    expected_speed = 0.016 * 0.5 * float(wheel_l + wheel_r)
    expected_yaw_rate = 0.016 * float(wheel_r - wheel_l) / (2.0 * 0.025)
    assert float(next_obs[5]) == pytest.approx(expected_speed, abs=1e-7)
    assert float(next_obs[6]) == pytest.approx(expected_yaw_rate, abs=1e-6)
    np.testing.assert_allclose(np.asarray(next_obs[7:10]), np.asarray(gyro), atol=1e-6)
    np.testing.assert_allclose(np.asarray(next_obs[15:17]), np.asarray([wheel_l, wheel_r]), atol=1e-6)

    dt = env.config.control_dt_s
    yaw_mid = 0.5 * float(gyro[2]) * dt
    assert float(next_state.odom_x) == pytest.approx(expected_speed * math.cos(yaw_mid) * dt, abs=1e-8)
    assert float(next_state.odom_y) == pytest.approx(expected_speed * math.sin(yaw_mid) * dt, abs=1e-8)
    assert float(next_state.odom_yaw) == pytest.approx(float(gyro[2]) * dt, abs=1e-7)

    # A full yaw command is clamped by the modeled 286 deg/s servo rate on the
    # first 10 ms control step.  The observation exposes the modeled command,
    # not the uninstrumented physical mast/head angle.
    expected_servo_rate = math.radians(286.0)
    assert float(next_obs[17]) == pytest.approx(expected_servo_rate * dt, rel=1e-5)
    assert float(next_obs[18]) == pytest.approx(expected_servo_rate, rel=1e-5)
    np.testing.assert_allclose(np.asarray(next_obs[19:22]), np.asarray(action), atol=1e-6)
    assert float(next_obs[22]) == pytest.approx(float(next_state.target_cruise_speed), abs=1e-7)


def _quat_multiply(a, b):
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return jnp.asarray(
        [
            aw * bw - ax * bx - ay * by - az * bz,
            aw * bx + ax * bw + ay * bz - az * by,
            aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw,
        ],
        dtype=jnp.float32,
    )


def test_seam_step_disturbance_triggers_and_scales_with_half_mm_step(env: AidaRLEnv) -> None:
    from mujoco import mjx

    state, _obs = env.reset(jax.random.key(21))
    radius = env.model_config.sphere_radius_m
    shell_body = env.bodies["shell"]
    shell_qpos = env.qposadr["shell_free"]
    contact0 = state.data.xmat[shell_body].T @ jnp.array([0.0, 0.0, -radius], dtype=jnp.float32)

    angle = 0.12
    rot_y = jnp.asarray([math.cos(angle / 2.0), 0.0, math.sin(angle / 2.0), 0.0], dtype=jnp.float32)
    quat = state.data.qpos[shell_qpos + 3 : shell_qpos + 7]
    qpos = state.data.qpos.at[shell_qpos + 3 : shell_qpos + 7].set(_quat_multiply(rot_y, quat))
    data = mjx.forward(env.model, state.data.replace(qpos=qpos))
    contact1 = data.xmat[shell_body].T @ jnp.array([0.0, 0.0, -radius], dtype=jnp.float32)
    seam_normal = (contact0 - contact1) / jnp.linalg.norm(contact0 - contact1)
    signed0 = float(jnp.dot(contact0, seam_normal) / radius)
    signed1 = float(jnp.dot(contact1, seam_normal) / radius)
    assert signed0 > 0.0
    assert signed1 < 0.0

    state = state._replace(
        data=data,
        seam_normal=seam_normal,
        seam_signed_distance=jnp.asarray(signed0, dtype=jnp.float32),
    )
    disabled_env = AidaRLEnv(EnvConfig(max_episode_steps=30, seam_step_enabled=False))
    enabled_next, _obs, _reward, _done, enabled_info = env.step(state, jnp.zeros(ACTION_DIM))
    disabled_next, _obs, _reward, _done, disabled_info = disabled_env.step(state, jnp.zeros(ACTION_DIM))
    shell_qvel = env.qveladr["shell_free"] + 2
    impulse_difference = float(enabled_next.data.qvel[shell_qvel] - disabled_next.data.qvel[shell_qvel])
    expected = seam_step_velocity_impulse(
        env.model_config.gravity_m_s2,
        env.config.seam_step_height_m,
        env.config.seam_disturbance_scale,
    )
    assert bool(enabled_info["seam_crossed"])
    assert not bool(disabled_info["seam_crossed"])
    assert impulse_difference == pytest.approx(expected, rel=1e-5, abs=1e-7)

    full_scale = seam_step_velocity_impulse(9.81, 0.0005, 1.0)
    half_height = seam_step_velocity_impulse(9.81, 0.00025, 1.0)
    assert full_scale == pytest.approx(math.sqrt(2.0 * 9.81 * 0.0005))
    assert half_height == pytest.approx(full_scale / math.sqrt(2.0))
    assert shell_seam_signed_distance(data, shell_body, seam_normal, radius) == pytest.approx(signed1)


def test_head_yaw_command_observation_slots(env: AidaRLEnv) -> None:
    state, _obs = env.reset(
        jax.random.key(5),
        goal_pos=jnp.array([0.25, 0.0]),
        goal_yaw=0.0,
        head_yaw_cmd=math.pi / 2.0,
    )
    obs = env.observation(state)
    assert obs.shape == (26,)
    # Reset odometry yaw and modeled servo angle are zero.
    assert float(obs[23]) == pytest.approx(1.0, abs=1e-6)
    assert float(obs[24]) == pytest.approx(0.0, abs=1e-6)
    assert float(obs[25]) == pytest.approx(0.5, abs=1e-6)

    moved = state._replace(
        odom_yaw=jnp.asarray(math.pi / 2.0 + 0.3, dtype=jnp.float32),
        modeled_yaw_servo_angle=jnp.asarray(-0.2, dtype=jnp.float32),
        head_yaw_cmd=jnp.asarray(-math.pi / 2.0, dtype=jnp.float32),
    )
    obs = env.observation(moved)
    rel = -math.pi / 2.0 - (math.pi / 2.0 + 0.3)
    rel = math.atan2(math.sin(rel), math.cos(rel))
    err = math.atan2(math.sin(rel + 0.2), math.cos(rel + 0.2))
    assert float(obs[23]) == pytest.approx(math.sin(rel), abs=1e-6)
    assert float(obs[24]) == pytest.approx(math.cos(rel), abs=1e-6)
    assert float(obs[25]) == pytest.approx(err / math.pi, abs=1e-6)


def test_training_reset_samples_head_yaw_command_range(env: AidaRLEnv) -> None:
    keys = jax.random.split(jax.random.key(11), 512)
    states, _obs = jax.jit(jax.vmap(env.reset))(keys)
    commands = np.asarray(states.head_yaw_cmd)
    assert np.all(commands >= -math.pi / 2.0 - 1e-6)
    assert np.all(commands <= math.pi / 2.0 + 1e-6)
    assert np.any(commands == 0.0)
    assert np.any(commands > 1.0)
    assert np.any(commands < -1.0)


def test_run12_braking_profile_tapers_from_22cm_to_goal() -> None:
    from simulation.rl.env import AidaRLEnv, braking_speed_profile

    assert AidaRLEnv().config.brake_profile_distance_m == pytest.approx(0.20)
    assert AidaRLEnv().config.cruise_goal_distance_m == pytest.approx(0.22)
    assert float(braking_speed_profile(0.175, 0.22)) == pytest.approx(0.175)
    assert float(braking_speed_profile(0.175, 0.30)) == pytest.approx(0.175)
    assert float(braking_speed_profile(0.175, 0.0)) == pytest.approx(0.0)
    mid = float(braking_speed_profile(0.175, 0.11))
    assert 0.0 < mid < 0.175
    assert float(braking_speed_profile(0.175, 0.06)) < mid
    # Inside the taper, holding the cruise-band speed is worse than following it.
    assert float(cruise_speed_reward(mid, 0.175, 0.11, 1.0)) > float(
        cruise_speed_reward(0.175, 0.175, 0.11, 1.0)
    )
    # Outside the taper, the cruise-band speed is preferred.
    assert float(cruise_speed_reward(0.175, 0.175, 0.26, 1.0)) > float(
        cruise_speed_reward(mid, 0.175, 0.26, 1.0)
    )

def test_differential_turn_encoder_and_gyro_yaw_rate_match_sign(env: AidaRLEnv) -> None:
    state, _obs = env.reset(
        jax.random.key(7),
        goal_pos=jnp.asarray([0.0, 0.30], dtype=jnp.float32),
        goal_yaw=jnp.asarray(math.pi / 2.0, dtype=jnp.float32),
        head_yaw_cmd=jnp.asarray(0.0, dtype=jnp.float32),
    )
    action = jnp.asarray([-0.6, 0.6, 0.0], dtype=jnp.float32)

    @jax.jit
    def rollout(st):
        def body(s, _):
            s_next, ob, _r, _d, _i = env.step(s, action)
            return s_next, ob
        return jax.lax.scan(body, st, None, length=40)

    state, obs_seq = rollout(state)
    obs = obs_seq[-1]
    # Left wheel at +y, right wheel at -y: wr > wl turns CCW (+yaw).
    assert float(state.odom_yaw) > math.radians(15.0)
    assert float(obs[6]) > 0.5  # encoder_yaw_rate
    assert float(obs[9]) > 0.2  # imu_gyro_z


def test_straight_drive_has_no_nyquist_wheel_limit_cycle(env: AidaRLEnv) -> None:
    state, _obs = env.reset(
        jax.random.key(11),
        goal_pos=jnp.asarray([0.30, 0.0], dtype=jnp.float32),
        goal_yaw=jnp.asarray(0.0, dtype=jnp.float32),
        head_yaw_cmd=jnp.asarray(0.0, dtype=jnp.float32),
    )
    action = jnp.asarray([0.75, 0.75, 0.0], dtype=jnp.float32)
    wl_adr = env.qveladr["wheel_left_spin"]

    @jax.jit
    def rollout(st):
        def body(s, _):
            s_next, _ob, _r, _d, _i = env.step(s, action)
            return s_next, s_next.data.qvel[wl_adr]
        return jax.lax.scan(body, st, None, length=60)

    _state, wheel_l_hist = rollout(state)
    wl = np.asarray(wheel_l_hist)
    # After ramp-up, step-to-step wheel speed deltas must stay smooth (no 500 Hz chatter).
    deltas = np.abs(np.diff(wl[44:]))
    assert float(np.max(deltas)) < 1.5, f"wheel speed limit-cycled: max delta={float(np.max(deltas)):.2f} rad/s"


def test_run12_balanced_stop_reward_config() -> None:
    from simulation.rl.env import AidaRLEnv, OBS_DIM, SERVO_MAX_ANGLE_RAD, SERVO_MIN_ANGLE_RAD

    config = AidaRLEnv().config
    assert OBS_DIM == 26
    assert config.brake_profile_distance_m == pytest.approx(0.20)
    assert config.overspeed_limit_m_s == pytest.approx(0.20)
    assert config.overspeed_penalty_weight == pytest.approx(1.55)
    assert config.braking_excess_penalty_weight == pytest.approx(4.5)
    assert config.near_goal_speed_penalty_weight == pytest.approx(1.8)
    assert config.detachment_penalty == pytest.approx(220.0)
    assert config.head_lateral_excess_weight == pytest.approx(9.0)
    # Run #16 modest heading / head-yaw polish.
    assert config.heading_penalty_weight == pytest.approx(0.35)
    assert config.head_yaw_reward_weight == pytest.approx(1.00)
    assert math.degrees(SERVO_MAX_ANGLE_RAD) == pytest.approx(60.0)
    assert math.degrees(SERVO_MIN_ANGLE_RAD) == pytest.approx(-60.0)


def test_run13_cruise_reward_is_directional_and_zero_in_goal_zone() -> None:
    from simulation.rl.env import AidaRLEnv

    config = AidaRLEnv().config

    def cruise(speed, dist, toward):
        return float(
            cruise_speed_reward(
                speed,
                0.175,
                dist,
                1.0,
                speed_toward_goal=toward,
                zero_distance_m=config.cruise_zero_distance_m,
            )
        )

    # Approaching the goal outside the braking zone still earns the cruise reward.
    assert cruise(0.175, 0.30, 0.175) == pytest.approx(1.35, abs=1e-5)
    # Moving away from the goal (after an overshoot) earns nothing.
    assert cruise(0.175, 0.30, -0.175) == pytest.approx(0.0, abs=1e-6)
    assert cruise(0.19, 0.50, -0.19) == pytest.approx(0.0, abs=1e-6)
    # Sideways / circling motion earns nothing.
    assert cruise(0.175, 0.30, 0.0) == pytest.approx(0.0, abs=1e-6)
    # Inside the goal zone the cruise reward is off, moving or still.
    # Run #16: cruise reward is zero inside 0.08 m.
    for dist in (0.0, 0.03, 0.06, 0.08):
        assert cruise(0.18, dist, 0.18) == pytest.approx(0.0, abs=1e-6)
        assert cruise(0.0, dist, 0.0) == pytest.approx(0.0, abs=1e-6)
    # Stationary goal: drifting away at cruise speed earns nothing.
    assert cruise(0.20, 0.15, -0.20) == pytest.approx(0.0, abs=1e-6)
    # Between the goal zone and the braking distance the reward fades in.
    mid = cruise(0.10, 0.16, 0.10)
    assert 0.0 < mid < cruise(0.175, 0.30, 0.175)


def test_run13_goal_hold_dominates_cruising_past_goal() -> None:
    from simulation.rl.env import CRUISE_REWARD_SCALE, goal_stop_hold_reward

    config = AidaRLEnv().config
    assert config.terminate_on_success is False
    max_cruise = CRUISE_REWARD_SCALE * 1.0
    # Best other per-step positives while cruising: head-yaw tracking and the
    # far-from-goal speed-toward-goal assist.
    best_cruising = max_cruise + config.head_yaw_reward_weight + 0.80 * 0.22 + config.goal_attraction_weight
    for dist in (0.0, 0.02, 0.05, 0.08, 0.099):
        for speed in (0.0, 0.01, 0.02, 0.029):
            hold = float(
                goal_stop_hold_reward(
                    dist,
                    speed,
                    config.goal_stop_hold_bonus,
                    config.goal_stop_distance_m,
                    config.goal_stop_speed_m_s,
                )
            )
            assert hold >= 0.64 * config.goal_stop_hold_bonus - 1e-6
            assert hold > best_cruising
    # Cruising through the goal zone earns no hold reward.
    assert float(goal_stop_hold_reward(0.02, 0.18)) == pytest.approx(0.0)
    assert float(goal_stop_hold_reward(0.15, 0.0)) == pytest.approx(0.0)


def test_run13_training_samples_stationary_goals(env: AidaRLEnv) -> None:
    keys = jax.random.split(jax.random.key(21), 256)
    states, _obs = jax.jit(jax.vmap(env.reset))(keys)
    dist = np.asarray(states.prev_dist)
    near = dist < 0.05 + 1e-6
    assert 0.08 < near.mean() < 0.25
    assert np.all((dist[~near] >= 0.16 - 1e-5) & (dist[~near] <= 0.42 + 1e-5))
    # Explicit goals (evaluation scenarios) are untouched.
    state, _obs = env.reset(jax.random.key(3), goal_pos=jnp.asarray((0.30, 0.0)))
    assert float(state.prev_dist) == pytest.approx(0.30, abs=1e-5)


def test_v6_nominal_head_matches_cad_inertia_json() -> None:
    from simulation.rl.mjcf import (
        DESIGN_HEAD_COM_ABOVE_SHELL_TOP_M,
        DESIGN_HEAD_MASS_KG,
        head_model_config,
    )

    root = Path(__file__).resolve().parents[1]
    head_inertia = json.loads((root / "cad/v6_verification/head_inertia_v6.json").read_text())
    head_checks = json.loads((root / "cad/v6_verification/v6_head_checks.json").read_text())
    nominal = head_inertia["nominal"]
    nominal_mass_kg = nominal["mass_g"] / 1000.0
    nominal_com_m = nominal["com_mm"][2] / 1000.0

    assert DEFAULT_MODEL_CONFIG.head_mass_kg == pytest.approx(nominal_mass_kg, abs=3e-9)
    assert DEFAULT_MODEL_CONFIG.head_com_above_shell_top_m == pytest.approx(nominal_com_m, abs=2e-9)
    assert DEFAULT_MODEL_CONFIG.head_magnet_face_below_com_m == pytest.approx(nominal_com_m, abs=2e-9)
    assert DEFAULT_MODEL_CONFIG.head_diaginertia_kg_m2 == pytest.approx(nominal["diaginertia_kg_m2"], abs=1e-11)

    model = build_model(DEFAULT_MODEL_CONFIG)
    head = mujoco.mj_name2id(model, mujoco.mjtObj.mjOBJ_BODY, "head")
    assert float(model.body_mass[head]) == pytest.approx(nominal_mass_kg, abs=5e-9)
    model_com_m = float(model.body_pos[head][2] - 2.0 * DEFAULT_MODEL_CONFIG.sphere_radius_m)
    assert model_com_m == pytest.approx(nominal_com_m, abs=5e-9)
    assert np.asarray(model.body_inertia[head]) == pytest.approx(nominal["diaginertia_kg_m2"], abs=1e-10)

    for case in ("nominal", "conservative"):
        assert abs(head_inertia[case]["mass_g"] - head_checks["mass_com"][case]["mass_g"]) <= 0.01
        assert abs(head_inertia[case]["com_mm"][2] - head_checks["mass_com"][case]["com_z_mm"]) <= 0.01

    design = head_model_config(DESIGN_HEAD_MASS_KG, DESIGN_HEAD_COM_ABOVE_SHELL_TOP_M)
    assert design.head_mass_kg == pytest.approx(0.04616)
    assert design.head_magnet_face_below_com_m == pytest.approx(0.0104)


def test_run15_head_mass_and_com_domain_randomization() -> None:
    from simulation.rl.mjcf import HEAD_COM_RANDOM_RANGE_M, HEAD_MASS_RANDOM_RANGE_KG

    assert HEAD_MASS_RANDOM_RANGE_KG == pytest.approx((0.0494, 0.0685))
    assert HEAD_COM_RANDOM_RANGE_M == pytest.approx((0.0104, 0.0142))
    masses, coms = [], []
    for seed in range(64):
        config = randomized_model_config(seed)
        assert HEAD_MASS_RANDOM_RANGE_KG[0] <= config.head_mass_kg <= HEAD_MASS_RANDOM_RANGE_KG[1]
        assert HEAD_COM_RANDOM_RANGE_M[0] <= config.head_com_above_shell_top_m <= HEAD_COM_RANDOM_RANGE_M[1]
        # Magnet face stays on the sphere top.
        assert config.head_magnet_face_below_com_m == pytest.approx(config.head_com_above_shell_top_m)
        masses.append(config.head_mass_kg)
        coms.append(config.head_com_above_shell_top_m)
    # The final v6 nominal and conservative heads are inside the Run #21 envelope.
    assert HEAD_MASS_RANDOM_RANGE_KG[0] < 0.06735447238928347 < HEAD_MASS_RANDOM_RANGE_KG[1]
    assert HEAD_MASS_RANDOM_RANGE_KG[0] < 0.06835447238928347 < HEAD_MASS_RANDOM_RANGE_KG[1]
    assert HEAD_COM_RANDOM_RANGE_M[0] < 0.01371473159421332 < HEAD_COM_RANDOM_RANGE_M[1]
    assert HEAD_COM_RANDOM_RANGE_M[0] < 0.014168580163365373 < HEAD_COM_RANDOM_RANGE_M[1]
    assert max(masses) > 0.064
    # Training model batch carries the randomized head mass into MJX.
    batch = sample_mjx_model_batch(8, 5, variant_count=8)
    head = mujoco.mj_name2id(build_model(), mujoco.mjtObj.mjOBJ_BODY, "head")
    batch_mass = np.asarray(batch.body_mass)[:, head]
    assert np.all(batch_mass >= HEAD_MASS_RANDOM_RANGE_KG[0] - 1e-7)
    assert np.all(batch_mass <= HEAD_MASS_RANDOM_RANGE_KG[1] + 1e-7)
    assert np.ptp(batch_mass) > 0.0
    batch_inertia = np.asarray(batch.body_inertia)[:, head, :]
    nominal_inertia = np.asarray(DEFAULT_MODEL_CONFIG.head_diaginertia_kg_m2)
    assert np.all(batch_inertia >= 0.95 * nominal_inertia - 1e-10)
    assert np.all(batch_inertia <= 1.05 * nominal_inertia + 1e-10)
    assert np.all(np.ptp(batch_inertia, axis=0) > 0.0)


def test_run16_fast_reach_keeps_pla_head_safety() -> None:
    from simulation.rl.env import CRUISE_REWARD_SCALE, PROGRESS_REWARD_SCALE

    config = AidaRLEnv().config
    # Balanced boost between Run #15 and Run #14.
    assert PROGRESS_REWARD_SCALE == pytest.approx(180.0)
    assert CRUISE_REWARD_SCALE == pytest.approx(1.35)
    assert config.brake_profile_distance_m == pytest.approx(0.20)
    assert config.cruise_zero_distance_m == pytest.approx(0.08)
    assert config.goal_stop_hold_bonus == pytest.approx(6.5)
    assert config.heading_penalty_weight == pytest.approx(0.35)
    assert config.head_yaw_reward_weight == pytest.approx(1.00)
    # Run #15 safety guardrails stay intact.
    assert config.head_lateral_excess_weight == pytest.approx(9.0)
    assert config.detachment_penalty == pytest.approx(220.0)
    assert config.terminate_on_success is False
    assert config.stationary_goal_fraction == pytest.approx(0.15)
    assert OBS_DIM == 26
    # Strict dominance: holding still at the goal beats the best cruising step.
    min_goal_stop_hold = 0.64 * config.goal_stop_hold_bonus
    max_cruise_step_reward = (
        CRUISE_REWARD_SCALE
        + config.head_yaw_reward_weight
        + 0.80 * 0.22
        + config.goal_attraction_weight
    )
    assert min_goal_stop_hold == pytest.approx(4.16)
    assert max_cruise_step_reward == pytest.approx(3.526)
    assert min_goal_stop_hold > max_cruise_step_reward
