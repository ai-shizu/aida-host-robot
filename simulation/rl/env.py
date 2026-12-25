"""Vectorizable MJX environment for AIDA head-retentive locomotion."""

from __future__ import annotations

import contextlib
import io
import math
from dataclasses import dataclass
from typing import NamedTuple

import jax
import jax.numpy as jnp
import mujoco

with contextlib.redirect_stdout(io.StringIO()):
    from mujoco import mjx

from .mjcf import DEFAULT_MODEL_CONFIG, RLModelConfig, build_model, randomized_model_config

OBS_DIM = 26
ACTION_DIM = 3
PARAM_DIM = 5
CAPTURE_LIMIT_M = 0.020625
NOMINAL_MAGNET_GAP_M = 0.018014239552214455
MAGNET_THICKNESS_M = 0.003
MAGNET_GAP_POWER = 2.2062145660470014
MAGNET_OFFSETS = (0.0, 0.005, 0.010, 0.015, 0.020)
# Piecewise-linear interpolations of the Ø15×3 Magpylib principal-axis curves
# in magnet_sweep.json.  X is the two-magnet separation axis and Y is the
# perpendicular axis; both values are restoring-force magnitudes in newtons.
MAGNET_X_RESTORING = (0.0, 0.19686, 0.30930, 0.35408, 0.37116)
MAGNET_Y_RESTORING = (0.0, 0.41050, 0.58536, 0.50976, 0.33180)
MAGNET_NORMAL_RATIO = (1.0, 0.9237, 0.7540, 0.5741, 0.3915)


@dataclass(frozen=True)
class EnvConfig:
    control_dt_s: float = 0.01
    goal_pos_tolerance_m: float = 0.02
    goal_yaw_tolerance_rad: float = math.radians(10.0)
    stop_speed_tolerance_m_s: float = 0.018
    stop_yaw_rate_tolerance_rad_s: float = 0.35
    wheel_accel_limit_rad_s2: float = 30.0
    rolling_damping_n_s_per_m: float = 0.08
    tilt_damping_nm_s_per_rad: float = 0.0015
    magnetic_yaw_gain_nm_rad: float = 0.0025
    max_episode_steps: int = 400
    terminate_on_success: bool = True
    naconmax: int = 64
    njmax: int = 128
    cruise_speed_min_m_s: float = 0.15
    cruise_speed_max_m_s: float = 0.20
    cruise_goal_distance_m: float = 0.08
    cruise_speed_reward_weight: float = 1.0
    seam_step_enabled: bool = True
    seam_step_height_m: float = 0.0005
    seam_disturbance_scale: float = 0.2

    @property
    def substeps(self) -> int:
        return int(round(self.control_dt_s / DEFAULT_MODEL_CONFIG.physics_dt_s))


class EnvState(NamedTuple):
    data: mjx.Data
    rng: jax.Array
    goal_pos: jax.Array
    goal_yaw: jax.Array
    head_yaw_cmd: jax.Array
    prev_action: jax.Array
    smoothed_action: jax.Array
    step_count: jax.Array
    params: jax.Array
    prev_dist: jax.Array
    target_cruise_speed: jax.Array
    cruise_reward_weight: jax.Array
    seam_normal: jax.Array
    seam_signed_distance: jax.Array
    done: jax.Array
    detached: jax.Array
    success: jax.Array


def wrap_angle(angle):
    return jnp.arctan2(jnp.sin(angle), jnp.cos(angle))


def yaw_from_matrix(matrix):
    return jnp.arctan2(matrix[1, 0], matrix[0, 0])


def rotation_z(yaw):
    return jnp.array([jnp.cos(yaw / 2.0), 0.0, 0.0, jnp.sin(yaw / 2.0)])


def cruise_speed_reward(speed, target_speed, dist, weight, goal_distance_m=0.08, width_m_s=0.035):
    """Dense cruise/braking shaping, positive near the desired speed in each phase."""
    far_from_goal = dist > goal_distance_m
    tracking = jnp.exp(-0.5 * jnp.square((speed - target_speed) / width_m_s))
    braking = jnp.exp(-0.5 * jnp.square(speed / width_m_s))
    return weight * 0.02 * jnp.where(far_from_goal, tracking, braking)


def shell_seam_signed_distance(data, shell_body: int, seam_normal, sphere_radius_m: float):
    """Signed shell-local distance of the floor contact point from the seam plane."""
    shell_r = data.xmat[shell_body]
    contact_world = jnp.array([0.0, 0.0, -sphere_radius_m], dtype=jnp.float32)
    contact_shell = shell_r.T @ contact_world
    return jnp.dot(contact_shell, seam_normal) / sphere_radius_m


def seam_step_velocity_impulse(gravity_m_s2: float, step_height_m: float, scale: float) -> float:
    """Compliant-contact fraction of the ideal sqrt(2gh) kick from a seam step."""
    return scale * math.sqrt(max(2.0 * gravity_m_s2 * step_height_m, 0.0))


class AidaRLEnv:
    """Functional reset/step API around a fixed MJX model.

    The returned state is a plain JAX pytree.  Use ``jax.vmap(env.reset)`` and
    ``jax.vmap(env.step)`` for batched rollouts.  Contact coefficients are
    model-level quantities in MuJoCo/MJX, so friction and solref randomization
    is applied when constructing a randomized model batch; the same sampled
    coefficients are baked into each randomized model variant.
    """

    def __init__(
        self,
        config: EnvConfig | None = None,
        model_config: RLModelConfig = DEFAULT_MODEL_CONFIG,
        mj_model: mujoco.MjModel | None = None,
    ) -> None:
        self.config = config or EnvConfig()
        self.model_config = model_config
        self.mj_model = mj_model if mj_model is not None else build_model(model_config)
        self.model = mjx.put_model(self.mj_model)
        self.template_data = mjx.make_data(
            self.model,
            naconmax=self.config.naconmax,
            njmax=self.config.njmax,
        )

        def joint_id(name: str) -> int:
            return int(mujoco.mj_name2id(self.mj_model, mujoco.mjtObj.mjOBJ_JOINT, name))

        def body_id(name: str) -> int:
            return int(mujoco.mj_name2id(self.mj_model, mujoco.mjtObj.mjOBJ_BODY, name))

        self.joints = {name: joint_id(name) for name in (
            "shell_free", "chassis_free", "wheel_left_spin", "wheel_right_spin", "mast_yaw", "head_free"
        )}
        self.qposadr = {name: int(self.mj_model.jnt_qposadr[j]) for name, j in self.joints.items()}
        self.qveladr = {name: int(self.mj_model.jnt_dofadr[j]) for name, j in self.joints.items()}
        self.bodies = {name: body_id(name) for name in ("shell", "chassis", "wheel_left", "wheel_right", "mast", "head")}
        self.nbody = int(self.mj_model.nbody)
        self._offsets = jnp.asarray(MAGNET_OFFSETS, dtype=jnp.float32)
        self._x_restore = jnp.asarray(MAGNET_X_RESTORING, dtype=jnp.float32)
        self._y_restore = jnp.asarray(MAGNET_Y_RESTORING, dtype=jnp.float32)
        self._normal_ratio = jnp.asarray(MAGNET_NORMAL_RATIO, dtype=jnp.float32)

    def reset(
        self,
        rng,
        goal_pos=None,
        goal_yaw=None,
        head_yaw_cmd=None,
        model=None,
        cruise_speed_min=None,
        cruise_speed_max=None,
        cruise_reward_weight=None,
    ):
        if model is None:
            model = self.model
        rng, key_goal, key_yaw, key_head, key_tilt, key_params, key_noise, key_cruise, key_seam = jax.random.split(rng, 9)
        distance = jax.random.uniform(key_goal, (), minval=0.16, maxval=0.42)
        angle = jax.random.uniform(key_goal, (), minval=-math.pi, maxval=math.pi)
        sampled_goal = distance * jnp.array([jnp.cos(angle), jnp.sin(angle)])
        if goal_pos is None:
            goal_pos = sampled_goal
        else:
            goal_pos = jnp.asarray(goal_pos, dtype=jnp.float32)
        sampled_yaw = wrap_angle(angle + jax.random.uniform(key_yaw, (), minval=-0.8, maxval=0.8))
        if goal_yaw is None:
            goal_yaw = sampled_yaw
        else:
            goal_yaw = jnp.asarray(goal_yaw, dtype=jnp.float32)
        sampled_head_yaw = jax.random.uniform(key_head, (), minval=-math.pi, maxval=math.pi)
        if head_yaw_cmd is None:
            head_yaw_cmd = sampled_head_yaw
        else:
            head_yaw_cmd = jnp.asarray(head_yaw_cmd, dtype=jnp.float32)

        unit = jax.random.uniform(key_params, (PARAM_DIM,), minval=0.0, maxval=1.0)
        # magnet pull [N], magnetic gap offset [m], servo lag [s],
        # magnetic yaw/reaction scale, and observation-noise scale.
        lo = jnp.asarray([0.90, -0.001, 0.030, 0.75, 0.001], dtype=jnp.float32)
        hi = jnp.asarray([1.25, 0.001, 0.120, 1.15, 0.010], dtype=jnp.float32)
        params = lo + unit * (hi - lo)

        if cruise_speed_min is None:
            cruise_speed_min = self.config.cruise_speed_min_m_s
        if cruise_speed_max is None:
            cruise_speed_max = self.config.cruise_speed_max_m_s
        if cruise_reward_weight is None:
            cruise_reward_weight = self.config.cruise_speed_reward_weight
        cruise_speed_min = jnp.asarray(cruise_speed_min, dtype=jnp.float32)
        cruise_speed_max = jnp.asarray(cruise_speed_max, dtype=jnp.float32)
        cruise_reward_weight = jnp.asarray(cruise_reward_weight, dtype=jnp.float32)
        target_cruise_speed = jax.random.uniform(
            key_cruise, (), minval=cruise_speed_min, maxval=cruise_speed_max, dtype=jnp.float32
        )
        seam_normal = jax.random.normal(key_seam, (3,), dtype=jnp.float32)
        seam_normal = seam_normal / jnp.maximum(jnp.linalg.norm(seam_normal), 1e-8)

        qpos = self.template_data.qpos
        qvel = jnp.zeros_like(self.template_data.qvel)
        initial_yaw = jax.random.uniform(key_tilt, (), minval=-math.pi, maxval=math.pi)
        yaw_quat = rotation_z(initial_yaw)
        # The bead tracks are fixed in the shell, so a randomized initial
        # chassis yaw is physically consistent only when the shell (and the
        # resting head) begin with the same yaw.  Goals still cover every
        # direction in the robot frame.
        qpos = qpos.at[self.qposadr["shell_free"] + 3 : self.qposadr["shell_free"] + 7].set(yaw_quat)
        qpos = qpos.at[self.qposadr["chassis_free"] + 3 : self.qposadr["chassis_free"] + 7].set(yaw_quat)
        qpos = qpos.at[self.qposadr["head_free"] + 3 : self.qposadr["head_free"] + 7].set(yaw_quat)
        data = self.template_data.replace(
            qpos=qpos,
            qvel=qvel,
            ctrl=jnp.zeros_like(self.template_data.ctrl),
            time=jnp.zeros_like(self.template_data.time),
        )
        data = mjx.forward(model, data)

        shell_pos = data.qpos[self.qposadr["shell_free"] : self.qposadr["shell_free"] + 2]
        prev_dist = jnp.linalg.norm(goal_pos - shell_pos)
        seam_signed_distance = shell_seam_signed_distance(
            data, self.bodies["shell"], seam_normal, self.model_config.sphere_radius_m
        )
        state = EnvState(
            data=data,
            rng=rng,
            goal_pos=goal_pos.astype(jnp.float32),
            goal_yaw=jnp.asarray(goal_yaw, dtype=jnp.float32),
            head_yaw_cmd=jnp.asarray(head_yaw_cmd, dtype=jnp.float32),
            prev_action=jnp.zeros(ACTION_DIM, dtype=jnp.float32),
            smoothed_action=jnp.zeros(ACTION_DIM, dtype=jnp.float32),
            step_count=jnp.zeros((), dtype=jnp.int32),
            params=params.astype(jnp.float32),
            prev_dist=prev_dist,
            target_cruise_speed=target_cruise_speed,
            cruise_reward_weight=cruise_reward_weight,
            seam_normal=seam_normal,
            seam_signed_distance=seam_signed_distance,
            done=jnp.asarray(False),
            detached=jnp.asarray(False),
            success=jnp.asarray(False),
        )
        obs = self.observation(state, key_noise)
        return state, obs

    def _body_frame_goal(self, data, goal_pos):
        shell_pos = data.qpos[self.qposadr["shell_free"] : self.qposadr["shell_free"] + 2]
        chassis_r = data.xmat[self.bodies["chassis"]]
        yaw = yaw_from_matrix(chassis_r)
        delta = goal_pos - shell_pos
        c = jnp.cos(yaw)
        s = jnp.sin(yaw)
        return jnp.array([c * delta[0] + s * delta[1], -s * delta[0] + c * delta[1]]), yaw, delta

    def magnet_metrics(self, data, params):
        mast = self.bodies["mast"]
        head = self.bodies["head"]
        mast_r = data.xmat[mast]
        head_r = data.xmat[head]
        mast_anchor = data.xpos[mast] + mast_r @ jnp.array(
            [0.0, 0.0, self.model_config.mast_magnet_face_above_sphere_center_m - 0.04], dtype=jnp.float32
        )
        head_face = data.xpos[head] + head_r @ jnp.array(
            [0.0, 0.0, -self.model_config.head_magnet_face_below_com_m], dtype=jnp.float32
        )
        axis = mast_r[:, 2]
        rel = head_face - mast_anchor
        normal_distance = jnp.dot(rel, axis)
        lateral_vec = rel - normal_distance * axis
        lateral = jnp.linalg.norm(lateral_vec)
        effective_gap = jnp.maximum(normal_distance + params[1], 0.001)
        gap_scale = ((MAGNET_THICKNESS_M + NOMINAL_MAGNET_GAP_M) / (MAGNET_THICKNESS_M + effective_gap)) ** MAGNET_GAP_POWER
        normal_force = params[0] * jnp.interp(lateral, self._offsets, self._normal_ratio) * gap_scale
        local_lateral = mast_r.T @ lateral_vec
        shear_x_mag = jnp.interp(jnp.abs(local_lateral[0]), self._offsets, self._x_restore)
        shear_y_mag = jnp.interp(jnp.abs(local_lateral[1]), self._offsets, self._y_restore)
        restoring_local = -jnp.array(
            [jnp.sign(local_lateral[0]) * shear_x_mag, jnp.sign(local_lateral[1]) * shear_y_mag, 0.0]
        ) * (params[0] / 1.041)
        restoring_world = mast_r @ restoring_local
        return mast_anchor, head_face, lateral, normal_distance, normal_force, restoring_world

    def _magnetic_xfrc(self, data, params, detached):
        mast = self.bodies["mast"]
        head = self.bodies["head"]
        shell = self.bodies["shell"]
        chassis = self.bodies["chassis"]
        mast_anchor, head_face, lateral, _gap, normal_force, restoring_world = self.magnet_metrics(data, params)
        mast_r = data.xmat[mast]
        head_r = data.xmat[head]
        axis = mast_r[:, 2]
        force_head = -normal_force * axis + restoring_world
        force_mast = -force_head

        mast_yaw = yaw_from_matrix(mast_r)
        head_yaw = yaw_from_matrix(head_r)
        yaw_err = wrap_angle(mast_yaw - head_yaw)
        yaw_torque = self.config.magnetic_yaw_gain_nm_rad * (params[0] / 1.041) * params[3] * jnp.sin(yaw_err)
        torque_head = jnp.cross(head_face - data.xipos[head], force_head) + head_r[:, 2] * yaw_torque
        torque_mast = jnp.cross(mast_anchor - data.xipos[mast], force_mast) - mast_r[:, 2] * yaw_torque

        active = (1.0 - detached.astype(jnp.float32)) * (1.0 - (lateral > CAPTURE_LIMIT_M).astype(jnp.float32))
        xfrc = jnp.zeros((self.nbody, 6), dtype=jnp.float32)
        xfrc = xfrc.at[head, :3].add(force_head * active)
        xfrc = xfrc.at[head, 3:].add(torque_head * active)
        xfrc = xfrc.at[mast, :3].add(force_mast * active)
        xfrc = xfrc.at[mast, 3:].add(torque_mast * active)

        return xfrc, shell, chassis

    def _rolling_and_tilt_damping(self, data):
        shell_vel = data.qvel[self.qveladr["shell_free"] : self.qveladr["shell_free"] + 3]
        shell_force = jnp.array(
            [
                -self.config.rolling_damping_n_s_per_m * shell_vel[0],
                -self.config.rolling_damping_n_s_per_m * shell_vel[1],
                0.0,
            ],
            dtype=jnp.float32,
        )
        shell_omega = data.qvel[self.qveladr["shell_free"] + 3 : self.qveladr["shell_free"] + 6]
        shell_torque = -0.00012 * shell_omega
        chassis_omega = data.qvel[self.qveladr["chassis_free"] + 3 : self.qveladr["chassis_free"] + 6]
        chassis_torque = -self.config.tilt_damping_nm_s_per_rad * chassis_omega
        return shell_force, shell_torque, chassis_torque

    def _compose_ctrl(self, action):
        max_speed = self.model_config.motor_max_speed_rad_s
        return jnp.array(
            [action[0] * max_speed, action[1] * max_speed, action[2] * math.pi], dtype=jnp.float32
        )

    def step(self, state: EnvState, action, model=None):
        if model is None:
            model = self.model
        action = jnp.clip(jnp.asarray(action, dtype=jnp.float32), -1.0, 1.0)
        rng, noise_key = jax.random.split(state.rng)
        params = state.params
        max_speed = self.model_config.motor_max_speed_rad_s
        max_wheel_delta = self.config.wheel_accel_limit_rad_s2 * self.config.control_dt_s / max_speed
        wheel_delta = jnp.clip(action[:2] - state.smoothed_action[:2], -max_wheel_delta, max_wheel_delta)
        smoothed_wheels = state.smoothed_action[:2] + wheel_delta
        lag_alpha = self.config.control_dt_s / (self.config.control_dt_s + params[2])
        smoothed_yaw = state.smoothed_action[2] + lag_alpha * (action[2] - state.smoothed_action[2])
        smoothed_action = jnp.array([smoothed_wheels[0], smoothed_wheels[1], smoothed_yaw], dtype=jnp.float32)
        ctrl = self._compose_ctrl(smoothed_action)

        def one_physics_step(data, _unused):
            xfrc, _shell, _chassis = self._magnetic_xfrc(data, params, state.detached)
            rolling_force, shell_damping, chassis_damping = self._rolling_and_tilt_damping(data)
            xfrc = xfrc.at[self.bodies["shell"], 3:].add(shell_damping)
            xfrc = xfrc.at[self.bodies["shell"], :3].add(rolling_force)
            xfrc = xfrc.at[self.bodies["chassis"], 3:].add(chassis_damping)
            data = data.replace(ctrl=ctrl, xfrc_applied=xfrc)
            return mjx.step(model, data), None

        data, _ = jax.lax.scan(
            one_physics_step,
            state.data.replace(ctrl=ctrl),
            None,
            length=self.config.substeps,
        )

        # Approximate the shell's equatorial manufacturing seam as a velocity
        # impulse when the material point at the floor contact crosses the seam
        # plane.  MJX cannot represent a 0.5 mm height discontinuity on a
        # primitive sphere contact; the kick is the compliant-contact fraction
        # of the ideal sqrt(2gh) vertical impulse and is therefore linear in
        # the square root of the configured step height.
        seam_signed_distance = shell_seam_signed_distance(
            data, self.bodies["shell"], state.seam_normal, self.model_config.sphere_radius_m
        )
        seam_crossed = jnp.sign(state.seam_signed_distance) * jnp.sign(seam_signed_distance) < 0.0
        if self.config.seam_step_enabled:
            impulse = seam_step_velocity_impulse(
                self.model_config.gravity_m_s2,
                self.config.seam_step_height_m,
                self.config.seam_disturbance_scale,
            )
            vertical_kick = jnp.where(seam_crossed & (~state.done), impulse, 0.0)
            qvel = data.qvel.at[self.qveladr["shell_free"] + 2].add(vertical_kick)
            data = data.replace(qvel=qvel)
        else:
            seam_crossed = jnp.asarray(False)

        shell_pos = data.qpos[self.qposadr["shell_free"] : self.qposadr["shell_free"] + 2]
        delta = state.goal_pos - shell_pos
        dist = jnp.linalg.norm(delta)
        chassis_r = data.xmat[self.bodies["chassis"]]
        robot_yaw = yaw_from_matrix(chassis_r)
        heading_error = wrap_angle(state.goal_yaw - robot_yaw)
        shell_vel = data.qvel[self.qveladr["shell_free"] : self.qveladr["shell_free"] + 2]
        speed = jnp.linalg.norm(shell_vel)
        chassis_yaw_rate = data.qvel[self.qveladr["chassis_free"] + 5]
        _anchor, _face, lateral, magnet_gap, normal_force, _restoring = self.magnet_metrics(data, params)
        shell_xyz = data.xpos[self.bodies["shell"]]
        head_xyz = data.xpos[self.bodies["head"]]
        head_rel = head_xyz - shell_xyz
        horizontal_head = jnp.linalg.norm(head_rel[:2])
        vertical_head = head_rel[2]
        newly_detached = (
            (lateral > CAPTURE_LIMIT_M)
            | (magnet_gap > 0.035)
            | (horizontal_head > 0.055)
            | (vertical_head < 0.040)
        )
        detached = state.detached | newly_detached

        pose_ok = (dist < self.config.goal_pos_tolerance_m) & (jnp.abs(heading_error) < self.config.goal_yaw_tolerance_rad)
        stopped = (speed < self.config.stop_speed_tolerance_m_s) & (jnp.abs(chassis_yaw_rate) < self.config.stop_yaw_rate_tolerance_rad_s)
        success = pose_ok & stopped & (~detached) & (state.step_count > 5)
        timeout = (state.step_count + 1) >= self.config.max_episode_steps
        done = state.done | detached | (success if self.config.terminate_on_success else False) | timeout

        progress = state.prev_dist - dist
        head_r = data.xmat[self.bodies["head"]]
        head_yaw = yaw_from_matrix(head_r)
        head_yaw_error = wrap_angle(state.head_yaw_cmd - head_yaw)
        z_axis = chassis_r[:, 2]
        tilt = jnp.arccos(jnp.clip(z_axis[2], -1.0, 1.0))
        action_rate = jnp.sum(jnp.square(action - state.prev_action))
        cruise_reward = cruise_speed_reward(
            speed,
            state.target_cruise_speed,
            dist,
            state.cruise_reward_weight,
            goal_distance_m=self.config.cruise_goal_distance_m,
        )
        reward = (
            35.0 * progress
            - 0.025
            + cruise_reward
            + 0.08 * jnp.cos(head_yaw_error)
            + jnp.where(pose_ok & stopped, 0.20, 0.0)
            - 10.0 * jnp.square(lateral / CAPTURE_LIMIT_M)
            - 0.04 * jnp.sum(jnp.square(action))
            - 0.08 * action_rate
            - 0.35 * tilt * tilt
            - jnp.where(newly_detached & (~state.done), 100.0, 0.0)
            + jnp.where(success & (~state.done), 20.0, 0.0)
        )
        reward = jnp.where(state.done, 0.0, reward).astype(jnp.float32)

        next_state = EnvState(
            data=data,
            rng=rng,
            goal_pos=state.goal_pos,
            goal_yaw=state.goal_yaw,
            head_yaw_cmd=state.head_yaw_cmd,
            prev_action=action,
            smoothed_action=smoothed_action,
            step_count=state.step_count + 1,
            params=params,
            prev_dist=dist,
            target_cruise_speed=state.target_cruise_speed,
            cruise_reward_weight=state.cruise_reward_weight,
            seam_normal=state.seam_normal,
            seam_signed_distance=seam_signed_distance,
            done=done,
            detached=detached,
            success=state.success | success,
        )
        obs = self.observation(next_state, noise_key)
        info = {
            "dist": dist,
            "heading_error": heading_error,
            "speed": speed,
            "head_lateral": lateral,
            "magnet_gap": magnet_gap,
            "magnet_force": normal_force,
            "detached": detached,
            "success": next_state.success,
            "head_yaw_error": head_yaw_error,
            "tilt": tilt,
            "target_cruise_speed": state.target_cruise_speed,
            "cruise_reward": cruise_reward,
            "seam_crossed": seam_crossed,
        }
        return next_state, obs, reward, done, info

    def observation(self, state: EnvState, noise_key=None):
        data = state.data
        goal_body, robot_yaw, delta = self._body_frame_goal(data, state.goal_pos)
        dist = jnp.linalg.norm(delta)
        heading_error = wrap_angle(state.goal_yaw - robot_yaw)
        shell_vel = data.qvel[self.qveladr["shell_free"] : self.qveladr["shell_free"] + 2]
        chassis_yaw_rate = data.qvel[self.qveladr["chassis_free"] + 5]
        chassis_r = data.xmat[self.bodies["chassis"]]
        head_r = data.xmat[self.bodies["head"]]
        z_axis = chassis_r[:, 2]
        roll = jnp.arctan2(z_axis[1], z_axis[2])
        pitch = jnp.arctan2(-z_axis[0], jnp.sqrt(z_axis[1] * z_axis[1] + z_axis[2] * z_axis[2]))
        mast_r = data.xmat[self.bodies["mast"]]
        mast_yaw = yaw_from_matrix(mast_r)
        head_yaw = yaw_from_matrix(head_r)
        head_yaw_error = wrap_angle(state.head_yaw_cmd - head_yaw)
        mast_rel_yaw = wrap_angle(mast_yaw - robot_yaw)
        _anchor, _face, lateral, gap, normal_force, _restoring = self.magnet_metrics(data, state.params)
        # Reuse the vector decomposition for the two horizontal components.
        mast_anchor, head_face, _lat, _normal, _force, _restoring = self.magnet_metrics(data, state.params)
        offset_vec = (head_face - mast_anchor)[:2]
        wheel_l = data.qvel[self.qveladr["wheel_left_spin"]]
        wheel_r = data.qvel[self.qveladr["wheel_right_spin"]]
        mast_pos = data.qpos[self.qposadr["mast_yaw"]]
        mast_vel = data.qvel[self.qveladr["mast_yaw"]]
        head_yaw_rate = data.qvel[self.qveladr["head_free"] + 5]
        obs = jnp.asarray(
            [
                goal_body[0], goal_body[1],
                jnp.sin(heading_error), jnp.cos(heading_error), dist,
                shell_vel[0], shell_vel[1], chassis_yaw_rate,
                roll, pitch,
                offset_vec[0], offset_vec[1],
                jnp.sin(head_yaw_error), jnp.cos(head_yaw_error), head_yaw_rate,
                wheel_l, wheel_r,
                mast_pos, mast_vel,
                state.prev_action[0], state.prev_action[1], state.prev_action[2],
                normal_force, gap,
                state.smoothed_action[2],
                state.target_cruise_speed,
            ],
            dtype=jnp.float32,
        )
        if noise_key is not None:
            noise = jax.random.normal(noise_key, obs.shape) * state.params[4]
            obs = obs + noise
        return jnp.nan_to_num(obs, nan=0.0, posinf=10.0, neginf=-10.0)

    def batch_reset(self, rngs, models=None):
        if models is None:
            return jax.vmap(self.reset)(rngs)
        return jax.vmap(lambda key, model: self.reset(key, model=model))(rngs, models)

    def batch_step(self, states, actions, models=None):
        if models is None:
            return jax.vmap(self.step)(states, actions)
        return jax.vmap(self.step, in_axes=(0, 0, 0))(states, actions, models)


def stack_mjx_models(models: list[mjx.Model]):
    """Stack structurally identical MJX models along a leading batch axis."""
    if not models:
        raise ValueError("at least one model is required")
    leaves0, treedef = jax.tree.flatten(models[0])
    all_leaves = [jax.tree.flatten(model)[0] for model in models]
    batched = []
    for index in range(len(leaves0)):
        batched.append(jnp.stack([leaves[index] for leaves in all_leaves]))
    return jax.tree.unflatten(treedef, batched)


def sample_mjx_model_batch(num_envs: int, seed: int, variant_count: int = 8):
    """Sample friction/solref/ballast model variants and tile them over envs.

    The returned model is a dynamic JAX pytree.  Training can resample it
    between updates without changing array shapes, so episodes see freshly
    randomized contact parameters while the compiled rollout is reused.
    """
    variant_count = max(1, min(int(variant_count), int(num_envs)))
    variants = [
        mjx.put_model(build_model(randomized_model_config(seed + 1009 * index)))
        for index in range(variant_count)
    ]
    stacked = stack_mjx_models(variants)
    indices = jnp.arange(num_envs) % variant_count
    return jax.tree.map(lambda x: x[indices], stacked)
