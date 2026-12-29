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
# Onboard differential-drive geometry shared with the ESP32 RL bridge.
WHEEL_RADIUS_M = 0.016
DIFFERENTIAL_HALF_TRACK_M = 0.025
SERVO_MIN_ANGLE_RAD = math.radians(-60.0)
SERVO_MAX_ANGLE_RAD = math.radians(60.0)
SERVO_MAX_RATE_RAD_S = math.radians(286.0)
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
    # Run #13: training resets finished envs only between 128-step rollouts and
    # pays 0 on every step after done, so terminating on success threw away up
    # to ~1.3 s of later reward.  Evaluation already runs with False.
    terminate_on_success: bool = False
    naconmax: int = 64
    njmax: int = 128
    cruise_speed_min_m_s: float = 0.15
    cruise_speed_max_m_s: float = 0.20
    # Run #7: braking zone widened from 8 cm to 22 cm.  Run #6 (5f243a7)
    # reached drive_090 within 6 cm but crossed the goal at 0.163 m/s because
    # the 0.15-0.20 m/s cruise target stayed active until 8 cm.
    cruise_goal_distance_m: float = 0.22
    # Run #9 reward taper.  Kept separate from cruise_goal_distance_m, which
    # evaluate.py uses only to decide which steps count as cruise.
    # Run #11: drive scenarios start only ~0.30 m from the goal, so the Run #9
    # taper from 0.30 m asked for a crawl from the first step.  Hold the cruise
    # target until 0.14 m, then smoothstep down to 0 at the goal.
    # Run #12: 0.14 m left too little distance to stop (final 0.12-0.26 m/s,
    # 0.308 m stop error).  Start the taper at the midpoint, 0.22 m.
    # Run #16: start the taper slightly later, at 0.20 m, so the PLA-head
    # policy keeps cruising a little longer before braking (Run #14 used 0.18 m).
    brake_profile_distance_m: float = 0.20
    brake_stop_distance_m: float = 0.0
    # Run #11: 14 rad/s already caps wheel-surface speed near 0.224 m/s, so the
    # Run #9 overspeed penalty (limit 0.20, weight 2.5) is relaxed to a mild
    # penalty only above 0.21 m/s.
    # Run #12: midpoint between Run #10 (0.20 / 2.5) and Run #11 (0.21 / 0.6).
    overspeed_limit_m_s: float = 0.20
    overspeed_penalty_weight: float = 1.55
    # Run #12: penalize carrying more than the tapered desired speed inside the
    # braking zone more strongly so the robot decelerates before the goal.
    braking_excess_penalty_weight: float = 4.5
    goal_hold_bonus: float = 2.0
    goal_hold_distance_m: float = 0.06
    # Run #13 goal stop.  cruise_speed_reward is multiplied by a gate that is 0
    # inside cruise_zero_distance_m and smoothsteps to 1 at the braking distance,
    # and by the fraction of the speed that points toward the goal.
    # Run #16: cruise reward fades in over 0.08..0.20 m and is 0 inside 0.08 m.
    cruise_zero_distance_m: float = 0.08
    # Dense reward for holding still inside the goal zone (dist < 0.10 m,
    # speed < 0.03 m/s).  Minimum inside that set is 0.64 * bonus = 3.2, above
    # the best per-step reward available while cruising past the goal.
    # Run #16: raised to 6.5 with the faster cruise so the minimum hold
    # (0.64 * 6.5 = 4.16) still beats the best cruising step
    # (1.35 + 1.00 + 0.176 + 1.0 = 3.526).
    goal_stop_hold_bonus: float = 6.5
    goal_stop_distance_m: float = 0.10
    goal_stop_speed_m_s: float = 0.03
    # Absolute closeness shaping, paid every step: 1.0 at the goal, ~0.22 at 0.30 m.
    goal_attraction_weight: float = 1.0
    goal_attraction_scale_m: float = 0.20
    # Penalty on the speed component pointing away from the goal, inside the
    # braking zone (covers overshoot and drift away from a stationary goal).
    away_speed_penalty_weight: float = 3.0
    # Run #13: training never sampled goals closer than 0.16 m, so the
    # stationary yaw-pan scenario (goal at the start pose) was unseen.
    stationary_goal_fraction: float = 0.15
    stationary_goal_max_m: float = 0.05
    cruise_speed_reward_weight: float = 1.0
    # Run #12: stronger residual-speed penalty near the goal (target < 0.03 m/s).
    near_goal_speed_penalty_weight: float = 1.8
    settled_bonus: float = 2.5
    success_bonus: float = 40.0
    # Run #7 head retention: Run #6 detached in 9/14 scenarios after the
    # wheel torque cap was raised to the rated 0.0343 N m.
    # Run #12: Run #11 detached in 5/14 scenarios (yaw pan, 90/270/315 deg
    # drives, combined).  Restore detachment discipline.
    detachment_penalty: float = 220.0
    head_lateral_safe_m: float = 0.0055
    head_lateral_excess_weight: float = 9.0
    head_lift_safe_m: float = 0.003
    head_lift_weight: float = 4.0
    # Run #10: rescaled from 0.32 for 14 rad/s action ceiling (same physical jerk penalty)
    wheel_action_rate_weight: float = 0.12
    servo_action_rate_weight: float = 0.04
    # Run #11: 0.30 was too weak to stop bang-bang mast commands.
    # Run #16: modest polish (0.80 -> 1.00) so head-yaw tracking keeps pace
    # with the boosted progress reward (Run #15 head yaw error 58.4 deg at 56 g).
    head_yaw_reward_weight: float = 1.00
    # Run #12: Run #11 heading error rose to 72.9 deg (Run #10: 36.3 deg).
    # Run #16: modest polish (0.25 -> 0.35) so heading does not regress while
    # progress and cruise rewards are boosted (Run #14 heading rose to 52.1 deg).
    heading_penalty_weight: float = 0.35
    seam_step_enabled: bool = True
    seam_step_height_m: float = 0.0005
    seam_disturbance_scale: float = 0.2
    # Analytical wheel / inner-sphere contact (penalty spring-damper plus
    # regularized Coulomb friction).  The wheel geoms are spheres, so the
    # contact is exactly sphere-inside-sphere and identical at every
    # relative yaw.  3000 N/m gives ~1.2 mm static penetration under the
    # ~3.8 N per-wheel load; explicit integration at 1 ms stays stable.
    inner_contact_stiffness_n_per_m: float = 3000.0
    inner_contact_damping_n_s_per_m: float = 20.0
    inner_contact_slip_speed_m_s: float = 0.01
    advanced_dr: bool = False

    @property
    def substeps(self) -> int:
        return int(round(self.control_dt_s / DEFAULT_MODEL_CONFIG.physics_dt_s))


class EnvState(NamedTuple):
    data: mjx.Data
    rng: jax.Array
    goal_pos: jax.Array
    goal_yaw: jax.Array
    initial_yaw: jax.Array
    initial_shell_pos: jax.Array
    head_yaw_cmd: jax.Array
    prev_action: jax.Array
    smoothed_action: jax.Array
    odom_x: jax.Array
    odom_y: jax.Array
    odom_yaw: jax.Array
    modeled_yaw_servo_angle: jax.Array
    prev_modeled_yaw_servo_angle: jax.Array
    prev_chassis_linvel_world: jax.Array
    measured_accel_body: jax.Array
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
    dr: jax.Array | None = None
    action_queue: jax.Array | None = None
    motor_state: jax.Array | None = None


def wrap_angle(angle):
    return jnp.arctan2(jnp.sin(angle), jnp.cos(angle))


def yaw_from_matrix(matrix):
    return jnp.arctan2(matrix[1, 0], matrix[0, 0])


def rotation_z(yaw):
    return jnp.array([jnp.cos(yaw / 2.0), 0.0, 0.0, jnp.sin(yaw / 2.0)])


def body_frame_accelerometer(chassis_r, accel_world, gravity_world):
    """Specific force measured by an ideal body-frame accelerometer."""
    return chassis_r.T @ (accel_world - gravity_world)


# Run #3 cruised at ~0.06 m/s with wheel actions ~0.35; open-loop 0.45/0.45
# reaches ~0.18 m/s without detachment, so the band-tracking term is doubled
# (0.25 -> 0.50) to make the 0.15-0.20 m/s band clearly worth the action cost.
# Run #16: halfway from Run #15 (0.80) to Run #14 (1.80).  Run #14 also
# weakened head_lateral_excess_weight and trained only at 46.16 g; Run #16
# keeps the Run #15 safety weight 9.0 and the real PLA head nominal + DR.
CRUISE_REWARD_SCALE = 1.35
# Run #16: progress reward halfway from Run #15 (120) to Run #14 (240).
# Potential-based, so it cannot pay for leaving the goal and coming back.
PROGRESS_REWARD_SCALE = 180.0


def braking_speed_profile(target_speed, dist, brake_distance_m=0.22, stop_distance_m=0.0):
    """Desired speed: cruise target at and beyond the braking distance, tapering to 0 as dist -> stop distance.

    Run #9 starts the taper at 0.30 m (the drive-scenario goal distance) and
    ends it at the goal itself, using a smoothstep so the commanded speed has
    no kink at either end.  Run #7 only began tapering at 0.22 m and still
    carried 0.22-0.38 m/s through the goal.
    """
    span = jnp.maximum(brake_distance_m - stop_distance_m, 1e-6)
    fraction = jnp.clip((dist - stop_distance_m) / span, 0.0, 1.0)
    smooth = fraction * fraction * (3.0 - 2.0 * fraction)
    return jnp.where(dist > brake_distance_m, target_speed, target_speed * smooth)


def cruise_speed_reward(
    speed,
    target_speed,
    dist,
    weight,
    goal_distance_m=0.22,
    width_m_s=0.045,
    stop_distance_m=0.0,
    speed_toward_goal=None,
    zero_distance_m=None,
):
    """Dense cruise/braking shaping, positive near the distance-dependent desired speed.

    Run #13: the Run #12 term used the scalar speed and depended only on the
    distance to the goal, which is symmetric around the goal.  After an
    overshoot the distance grows again, so once the robot was more than
    0.22 m past the goal the full cruise reward came back and every braking
    penalty switched off.  Pass ``speed_toward_goal`` to reward only the
    velocity component pointing at the goal (0 when moving away, sideways or
    circling), and ``zero_distance_m`` to fade the term out to 0 inside the
    goal zone.  Both default to the Run #12 behaviour.
    """
    desired = braking_speed_profile(target_speed, dist, goal_distance_m, stop_distance_m)
    if speed_toward_goal is None:
        tracked_speed = speed
        direction_gate = 1.0
    else:
        tracked_speed = jnp.maximum(speed_toward_goal, 0.0)
        # Standing still keeps the (distance-gated) tracking value; any motion
        # is scaled by the cosine between velocity and the goal direction.
        cosine = speed_toward_goal / jnp.maximum(speed, 1e-6)
        direction_gate = jnp.where(speed > 0.01, jnp.clip(cosine, 0.0, 1.0), 1.0)
    tracking = jnp.exp(-0.5 * jnp.square((tracked_speed - desired) / width_m_s))
    if zero_distance_m is None:
        zone_gate = 1.0
    else:
        span = jnp.maximum(goal_distance_m - zero_distance_m, 1e-6)
        fraction = jnp.clip((dist - zero_distance_m) / span, 0.0, 1.0)
        zone_gate = fraction * fraction * (3.0 - 2.0 * fraction)
    return weight * CRUISE_REWARD_SCALE * tracking * direction_gate * zone_gate


def goal_stop_hold_reward(dist, speed, bonus=5.0, zone_m=0.10, speed_limit_m_s=0.03):
    """Dense reward for staying still inside the goal zone, independent of heading."""
    closeness = jnp.clip(1.0 - dist / zone_m, 0.0, 1.0)
    stillness = jnp.clip(1.0 - speed / speed_limit_m_s, 0.0, 1.0)
    value = bonus * (0.8 + 0.2 * closeness) * (0.8 + 0.2 * stillness)
    return jnp.where((dist < zone_m) & (speed < speed_limit_m_s), value, 0.0)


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
        self.wheel_geom_ids = [
            int(mujoco.mj_name2id(self.mj_model, mujoco.mjtObj.mjOBJ_GEOM, name))
            for name in ("wheel_left_geom", "wheel_right_geom")
        ]
        self.body_rootid = jnp.asarray(self.mj_model.body_rootid, dtype=jnp.int32)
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
        key_goal_dist, key_goal_near, key_goal_pick = jax.random.split(key_goal, 3)
        distance = jax.random.uniform(key_goal_dist, (), minval=0.16, maxval=0.42)
        near_distance = jax.random.uniform(
            key_goal_near, (), minval=0.0, maxval=self.config.stationary_goal_max_m
        )
        distance = jnp.where(
            jax.random.uniform(key_goal_pick, ()) < self.config.stationary_goal_fraction,
            near_distance,
            distance,
        )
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
        # Run #8: slots 23-25 expose the odometry-frame head-yaw command and
        # the mast tracking error, so training samples the command again.
        # One quarter of episodes hold exactly 0 (zero-pan head stabilization,
        # the drive scenarios); the rest span the full [-pi/2, +pi/2] range of
        # the +/-90 degree pan scenarios.
        key_head_value, key_head_zero = jax.random.split(key_head)
        sampled_head_yaw = jnp.where(
            jax.random.uniform(key_head_zero, ()) < 0.25,
            0.0,
            jax.random.uniform(key_head_value, (), minval=-0.5 * math.pi, maxval=0.5 * math.pi),
        ).astype(jnp.float32)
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
        dr = action_queue = motor_state = None
        if self.config.advanced_dr:
            u = jax.random.uniform(jax.random.fold_in(key_params, 19), (19,), dtype=jnp.float32)
            signed = 2.0 * u - 1.0
            params = params.at[0].set(1.041 * (0.85 + 0.30 * u[0])).astype(jnp.float32)
            # delay in control ticks, motor time constant, IMU noise level,
            # gyro bias (3), roll/pitch bias (2), accelerometer bias (3).
            dr = jnp.concatenate([
                jnp.asarray([
                    jnp.minimum(jnp.floor(u[1] * 3.0), 2.0),
                    0.040 * u[2],
                    u[3],
                ], dtype=jnp.float32),
                0.020 * signed[4:7],
                math.radians(1.0) * signed[7:9],
                0.10 * signed[9:12],
            ])
            action_queue = jnp.zeros((2, ACTION_DIM), dtype=jnp.float32)
            motor_state = jnp.zeros((2,), dtype=jnp.float32)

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
        # Start the shell, chassis and resting head at the same yaw so the
        # episode begins aligned; goals still cover every direction in the
        # robot frame.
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
        initial_yaw = yaw_from_matrix(data.xmat[self.bodies["chassis"]])
        cyaw = jnp.cos(initial_yaw)
        syaw = jnp.sin(initial_yaw)
        world_goal_pos = shell_pos + jnp.array(
            [
                cyaw * goal_pos[0] - syaw * goal_pos[1],
                syaw * goal_pos[0] + cyaw * goal_pos[1],
            ],
            dtype=jnp.float32,
        )
        prev_dist = jnp.linalg.norm(world_goal_pos - shell_pos)
        seam_signed_distance = shell_seam_signed_distance(
            data, self.bodies["shell"], seam_normal, self.model_config.sphere_radius_m
        )
        chassis_r = data.xmat[self.bodies["chassis"]]
        linvel_world, _gyro_body, _wheel_l, _wheel_r = self._onboard_sensor_values(data)
        measured_accel_body = self._accel_measurement(
            chassis_r, linvel_world, linvel_world, jnp.asarray(model.opt.gravity, dtype=jnp.float32)
        )
        state = EnvState(
            data=data,
            rng=rng,
            goal_pos=goal_pos.astype(jnp.float32),
            goal_yaw=jnp.asarray(goal_yaw, dtype=jnp.float32),
            initial_yaw=initial_yaw.astype(jnp.float32),
            initial_shell_pos=shell_pos.astype(jnp.float32),
            head_yaw_cmd=jnp.asarray(head_yaw_cmd, dtype=jnp.float32),
            prev_action=jnp.zeros(ACTION_DIM, dtype=jnp.float32),
            smoothed_action=jnp.zeros(ACTION_DIM, dtype=jnp.float32),
            odom_x=jnp.zeros((), dtype=jnp.float32),
            odom_y=jnp.zeros((), dtype=jnp.float32),
            odom_yaw=jnp.zeros((), dtype=jnp.float32),
            modeled_yaw_servo_angle=jnp.zeros((), dtype=jnp.float32),
            prev_modeled_yaw_servo_angle=jnp.zeros((), dtype=jnp.float32),
            prev_chassis_linvel_world=linvel_world.astype(jnp.float32),
            measured_accel_body=measured_accel_body.astype(jnp.float32),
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
            dr=dr,
            action_queue=action_queue,
            motor_state=motor_state,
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

    def _world_goal(self, state: EnvState):
        """Transform the odometry-frame goal into world coordinates for ground-truth rewards."""
        c = jnp.cos(state.initial_yaw)
        s = jnp.sin(state.initial_yaw)
        world_pos = state.initial_shell_pos + jnp.array(
            [
                c * state.goal_pos[0] - s * state.goal_pos[1],
                s * state.goal_pos[0] + c * state.goal_pos[1],
            ],
            dtype=jnp.float32,
        )
        world_yaw = wrap_angle(state.initial_yaw + state.goal_yaw)
        return world_pos, world_yaw

    def _onboard_sensor_values(self, data):
        """Noise-free onboard sensor quantities in the chassis body frame.

        MuJoCo free-joint angular qvel is expressed in the body-local frame.
        This was checked numerically against ``R.T @ cvel[:3]`` for a rotated
        chassis, matching the ICM-42688 gyroscope convention used by the
        firmware attitude estimator (x roll, y pitch, z yaw).
        """
        chassis_qvel = data.qvel[self.qveladr["chassis_free"] : self.qveladr["chassis_free"] + 6]
        wheel_l = data.qvel[self.qveladr["wheel_left_spin"]]
        wheel_r = data.qvel[self.qveladr["wheel_right_spin"]]
        return chassis_qvel[:3], chassis_qvel[3:6], wheel_l, wheel_r

    def _accel_measurement(self, chassis_r, linvel_world, prev_linvel_world, gravity_world):
        finite_difference_accel = (linvel_world - prev_linvel_world) / self.config.control_dt_s
        return body_frame_accelerometer(chassis_r, finite_difference_accel, gravity_world)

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
        force_head = -normal_force * head_r[:, 2] + restoring_world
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

    def _body_com_velocity(self, data, body: int):
        """World-frame angular velocity and CoM linear velocity of a body.

        ``cvel`` is the com-based spatial velocity [angular, linear] whose
        linear part is referenced to the subtree CoM, so it is shifted to the
        body CoM (checked against ``mj_objectVelocity``).
        """
        omega = data.cvel[body, :3]
        linvel = data.cvel[body, 3:] + jnp.cross(
            omega, data.xipos[body] - data.subtree_com[self.body_rootid[body]]
        )
        return omega, linvel

    def _inner_shell_contact_xfrc(self, model, data):
        """Wheel contact with the spherical inner wall, at any relative yaw.

        Each wheel geom is a sphere of radius ``wheel_radius_m`` and the inner
        wall is a sphere of radius ``inner_radius_m`` centred on the shell
        body origin, so the gap is ``inner_radius - wheel_radius - |W - S|``
        independent of orientation.  A penalty spring-damper gives the normal
        force (directed toward the shell centre) and regularized Coulomb
        friction acts along the tangential relative velocity at the contact
        point.  Equal-and-opposite forces and their torques about each body
        CoM are returned as an ``xfrc_applied`` array, so the friction also
        produces the wheel spin torque.
        """
        shell = self.bodies["shell"]
        inner_radius = self.model_config.inner_radius_m
        wheel_radius = self.model_config.wheel_radius_m
        stiffness = self.config.inner_contact_stiffness_n_per_m
        damping = self.config.inner_contact_damping_n_s_per_m
        slip = self.config.inner_contact_slip_speed_m_s
        shell_pos = data.xpos[shell]
        shell_com = data.xipos[shell]
        shell_omega, shell_vel = self._body_com_velocity(data, shell)
        xfrc = jnp.zeros((self.nbody, 6), dtype=jnp.float32)
        for name, geom in zip(("wheel_left", "wheel_right"), self.wheel_geom_ids):
            wheel = self.bodies[name]
            wheel_pos = data.xpos[wheel]
            offset = wheel_pos - shell_pos
            dist = jnp.maximum(jnp.linalg.norm(offset), 1e-9)
            outward = offset / dist
            penetration = dist + wheel_radius - inner_radius
            wheel_omega, wheel_vel = self._body_com_velocity(data, wheel)
            point = wheel_pos + wheel_radius * outward
            vel_wheel = wheel_vel + jnp.cross(wheel_omega, point - data.xipos[wheel])
            vel_shell = shell_vel + jnp.cross(shell_omega, point - shell_com)
            rel_vel = vel_wheel - vel_shell
            normal_speed = jnp.dot(rel_vel, outward)
            normal_force = jnp.where(
                penetration > 0.0,
                jnp.maximum(stiffness * penetration + damping * normal_speed, 0.0),
                0.0,
            )
            tangent_vel = rel_vel - normal_speed * outward
            tangent_speed = jnp.linalg.norm(tangent_vel)
            friction = model.geom_friction[geom, 0]
            friction_force = -friction * normal_force * tangent_vel / jnp.sqrt(tangent_speed**2 + slip**2)
            force_wheel = -normal_force * outward + friction_force
            xfrc = xfrc.at[wheel, :3].add(force_wheel)
            xfrc = xfrc.at[wheel, 3:].add(jnp.cross(point - data.xipos[wheel], force_wheel))
            xfrc = xfrc.at[shell, :3].add(-force_wheel)
            xfrc = xfrc.at[shell, 3:].add(jnp.cross(point - shell_com, -force_wheel))
        return xfrc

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
        command = action
        action_queue = state.action_queue
        motor_state = state.motor_state
        if self.config.advanced_dr:
            action_queue = jnp.stack([action, state.action_queue[0]], axis=0)
            command = jnp.where(
                state.dr[0] < 0.5, action,
                jnp.where(state.dr[0] < 1.5, state.action_queue[0], state.action_queue[1]),
            )
        max_speed = self.model_config.motor_max_speed_rad_s
        max_wheel_delta = self.config.wheel_accel_limit_rad_s2 * self.config.control_dt_s / max_speed
        wheel_delta = jnp.clip(command[:2] - state.smoothed_action[:2], -max_wheel_delta, max_wheel_delta)
        smoothed_wheels = state.smoothed_action[:2] + wheel_delta
        lag_alpha = self.config.control_dt_s / (self.config.control_dt_s + params[2])
        smoothed_yaw = state.smoothed_action[2] + lag_alpha * (command[2] - state.smoothed_action[2])
        smoothed_action = jnp.array([smoothed_wheels[0], smoothed_wheels[1], smoothed_yaw], dtype=jnp.float32)
        # Firmware decoder-equivalent neck servo model.  The normalized
        # smoothed yaw action maps to pi radians, is clamped to +/-60 degrees,
        # and is rate limited at 286 deg/s.  Apply that decoded angle to the
        # position actuator.  Previously ctrl[2] was the unclamped
        # smoothed_action[2] * pi (up to +/-180 deg) while the observation
        # modeled the +/-60 deg firmware clamp, so a saturated yaw action spun
        # the mast, and the magnetically coupled head, through ~180 deg.
        servo_angle_target = jnp.clip(
            smoothed_action[2] * math.pi,
            SERVO_MIN_ANGLE_RAD,
            SERVO_MAX_ANGLE_RAD,
        )
        max_servo_delta = SERVO_MAX_RATE_RAD_S * self.config.control_dt_s
        modeled_yaw_servo_angle = state.modeled_yaw_servo_angle + jnp.clip(
            servo_angle_target - state.modeled_yaw_servo_angle,
            -max_servo_delta,
            max_servo_delta,
        )
        physical_action = smoothed_action
        if self.config.advanced_dr:
            tau = state.dr[1]
            alpha = jnp.where(tau > 1e-6, 1.0 - jnp.exp(-self.config.control_dt_s / jnp.maximum(tau, 1e-6)), 1.0)
            motor_state = state.motor_state + alpha * (smoothed_action[:2] - state.motor_state)
            physical_action = smoothed_action.at[:2].set(motor_state)
        ctrl = self._compose_ctrl(physical_action).at[2].set(modeled_yaw_servo_angle)

        def one_physics_step(data, _unused):
            xfrc, _shell, _chassis = self._magnetic_xfrc(data, params, state.detached)
            rolling_force, shell_damping, chassis_damping = self._rolling_and_tilt_damping(data)
            xfrc = xfrc.at[self.bodies["shell"], 3:].add(shell_damping)
            xfrc = xfrc.at[self.bodies["shell"], :3].add(rolling_force)
            xfrc = xfrc.at[self.bodies["chassis"], 3:].add(chassis_damping)
            xfrc = xfrc + self._inner_shell_contact_xfrc(model, data)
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
        world_goal_pos, world_goal_yaw = self._world_goal(state)
        delta = world_goal_pos - shell_pos
        dist = jnp.linalg.norm(delta)
        chassis_r = data.xmat[self.bodies["chassis"]]
        robot_yaw = yaw_from_matrix(chassis_r)
        heading_error = wrap_angle(world_goal_yaw - robot_yaw)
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
        goal_dir = delta / jnp.maximum(dist, 1e-6)
        speed_toward_goal = jnp.dot(shell_vel, goal_dir)
        head_r = data.xmat[self.bodies["head"]]
        head_yaw = yaw_from_matrix(head_r)
        # head_yaw_cmd is expressed in the odometry frame (the reset pose),
        # like goal_pos and goal_yaw, so rotate it into world coordinates
        # before comparing with the world-frame head yaw.  Previously the
        # command was compared as if it were a world yaw, which offset every
        # error by the random initial yaw.
        world_head_yaw_cmd = wrap_angle(state.initial_yaw + state.head_yaw_cmd)
        head_yaw_error = wrap_angle(world_head_yaw_cmd - head_yaw)
        z_axis = chassis_r[:, 2]
        tilt = jnp.arccos(jnp.clip(z_axis[2], -1.0, 1.0))
        action_delta = action - state.prev_action
        wheel_action_rate = jnp.sum(jnp.square(action_delta[:2]))
        servo_action_rate = jnp.square(action_delta[2])
        cruise_reward = cruise_speed_reward(
            speed,
            state.target_cruise_speed,
            dist,
            state.cruise_reward_weight,
            goal_distance_m=self.config.brake_profile_distance_m,
            stop_distance_m=self.config.brake_stop_distance_m,
            speed_toward_goal=speed_toward_goal,
            zero_distance_m=self.config.cruise_zero_distance_m,
        )
        desired_speed = braking_speed_profile(
            state.target_cruise_speed,
            dist,
            self.config.brake_profile_distance_m,
            self.config.brake_stop_distance_m,
        )
        # Run #7 wheel actions sat near +/-1 (mean |action| ~0.94) and shell
        # speed reached 0.38-0.40 m/s, almost the 0.40 m/s wheel-surface limit.
        # The cruise Gaussian only withholds its +0.5 bonus above 0.20 m/s; it
        # never goes negative, so overspeed was cheap.  Penalize it directly.
        overspeed = jnp.maximum(speed - self.config.overspeed_limit_m_s, 0.0) / 0.05
        overspeed_penalty = self.config.overspeed_penalty_weight * jnp.square(overspeed)
        braking_excess = jnp.maximum(speed - desired_speed, 0.0) / 0.05
        braking_excess_penalty = jnp.where(
            dist < self.config.brake_profile_distance_m,
            self.config.braking_excess_penalty_weight * jnp.square(braking_excess),
            0.0,
        )
        # Cruise assist stays on until the braking taper, not the 0.22 m
        # evaluation cruise window (cruise_goal_distance_m).
        far_from_goal = dist > self.config.brake_profile_distance_m
        # Run #3 (03c42f7) reached goals (curve_left: 6 mm, heading -8.7 deg)
        # but kept 0.07-0.10 m/s with wheel actions ~0.38, so the pose never
        # counted as stopped.  Near the goal, penalize residual speed and pay a
        # dense bonus only for the full success condition (pose + stopped).
        # Residual-speed penalty grows as the robot closes on the goal inside
        # the braking zone, so carrying cruise speed through the goal is costly.
        brake_progress = jnp.clip(
            (self.config.brake_profile_distance_m - dist)
            / jnp.maximum(self.config.brake_profile_distance_m - self.config.brake_stop_distance_m, 1e-6),
            0.0,
            1.0,
        )
        near_goal_speed_penalty = jnp.where(
            dist > self.config.brake_profile_distance_m,
            0.0,
            self.config.near_goal_speed_penalty_weight
            * (0.35 + 0.65 * brake_progress)
            * jnp.clip(speed / self.config.cruise_speed_min_m_s, 0.0, 1.5),
        )
        settled_bonus = jnp.where(pose_ok & stopped, self.config.settled_bonus, 0.0)
        # Dense hold reward near the goal: low speed, small heading error and
        # small head-yaw error.  Progress itself is potential-based
        # (prev_dist - dist), so leaving the goal and coming back cannot earn
        # more than arriving once and staying.
        goal_hold = jnp.where(
            dist < self.config.goal_hold_distance_m,
            self.config.goal_hold_bonus
            * jnp.exp(-dist / 0.025)
            * jnp.exp(-speed / 0.04)
            * (0.5 + 0.5 * jnp.cos(heading_error))
            * (0.5 + 0.5 * jnp.cos(head_yaw_error)),
            0.0,
        )
        # Heading is part of success (<10 deg) but had no dense shaping, and
        # the chassis yaw authority in this model is small, so reward keeping
        # the heading error small instead of letting it drift.
        heading_penalty = self.config.heading_penalty_weight * (1.0 - jnp.cos(heading_error))
        # Run #13: stopping and holding at the goal must beat cruising past it.
        goal_stop_hold = goal_stop_hold_reward(
            dist,
            speed,
            self.config.goal_stop_hold_bonus,
            self.config.goal_stop_distance_m,
            self.config.goal_stop_speed_m_s,
        )
        goal_attraction = self.config.goal_attraction_weight * jnp.exp(-dist / self.config.goal_attraction_scale_m)
        away_speed_penalty = jnp.where(
            dist < self.config.brake_profile_distance_m,
            self.config.away_speed_penalty_weight
            * jnp.maximum(-speed_toward_goal, 0.0)
            / self.config.cruise_speed_min_m_s,
            0.0,
        )
        lat_ratio = lateral / CAPTURE_LIMIT_M
        lateral_excess = jnp.maximum(lateral - self.config.head_lateral_safe_m, 0.0) / self.config.head_lateral_safe_m
        lateral_penalty = (
            0.35 * jnp.square(lat_ratio)
            + 2.5 * jnp.square(jnp.maximum(lat_ratio - 0.55, 0.0))
            + self.config.head_lateral_excess_weight * jnp.square(lateral_excess)
        )
        # Head lift above the nominal magnet gap (gap growth beyond the safe margin).
        head_lift = jnp.maximum(magnet_gap - NOMINAL_MAGNET_GAP_M - self.config.head_lift_safe_m, 0.0)
        lift_penalty = self.config.head_lift_weight * jnp.square(head_lift / 0.005)
        reward = (
            PROGRESS_REWARD_SCALE * progress
            - 0.025
            + cruise_reward
            + jnp.where(far_from_goal, 0.80 * speed_toward_goal, 0.0)
            - jnp.where(far_from_goal & (speed < 0.04), 0.08, 0.0)
            + self.config.head_yaw_reward_weight * jnp.cos(head_yaw_error)
            - 0.5 * self.config.head_yaw_reward_weight * (1.0 - jnp.cos(head_yaw_error))
            + jnp.where(pose_ok & stopped, 0.25, 0.0)
            + settled_bonus
            - near_goal_speed_penalty
            - overspeed_penalty
            - braking_excess_penalty
            + goal_hold
            + goal_stop_hold
            + goal_attraction
            - away_speed_penalty
            - heading_penalty
            - lateral_penalty
            - lift_penalty
            - 0.03 * jnp.sum(jnp.square(action))
            - self.config.wheel_action_rate_weight * wheel_action_rate
            - self.config.servo_action_rate_weight * servo_action_rate
            - 0.25 * tilt * tilt
            - jnp.where(newly_detached & (~state.done), self.config.detachment_penalty, 0.0)
            + jnp.where(success & (~state.done), self.config.success_bonus, 0.0)
        )
        reward = jnp.where(state.done, 0.0, reward).astype(jnp.float32)

        # Integrate the post-step encoder/gyroscope readings once, before
        # building the observation.  Reset leaves odometry at zero; therefore
        # the observation after control step k has consumed exactly k samples.
        linvel_world, gyro_body, wheel_l, wheel_r = self._onboard_sensor_values(data)
        encoder_forward_speed = WHEEL_RADIUS_M * 0.5 * (wheel_l + wheel_r)
        if self.config.advanced_dr:
            gyro_body = gyro_body + state.dr[3:6]
        yaw_mid = state.odom_yaw + 0.5 * gyro_body[2] * self.config.control_dt_s
        odom_x = state.odom_x + encoder_forward_speed * jnp.cos(yaw_mid) * self.config.control_dt_s
        odom_y = state.odom_y + encoder_forward_speed * jnp.sin(yaw_mid) * self.config.control_dt_s
        odom_yaw = wrap_angle(state.odom_yaw + gyro_body[2] * self.config.control_dt_s)

        measured_accel_body = self._accel_measurement(
            chassis_r,
            linvel_world,
            state.prev_chassis_linvel_world,
            jnp.asarray(model.opt.gravity, dtype=jnp.float32),
        )

        # modeled_yaw_servo_angle was advanced before the physics step and is
        # the angle written to the mast position actuator.

        next_state = EnvState(
            data=data,
            rng=rng,
            goal_pos=state.goal_pos,
            goal_yaw=state.goal_yaw,
            initial_yaw=state.initial_yaw,
            initial_shell_pos=state.initial_shell_pos,
            head_yaw_cmd=state.head_yaw_cmd,
            prev_action=action,
            smoothed_action=smoothed_action,
            odom_x=odom_x,
            odom_y=odom_y,
            odom_yaw=odom_yaw,
            modeled_yaw_servo_angle=modeled_yaw_servo_angle,
            prev_modeled_yaw_servo_angle=state.modeled_yaw_servo_angle,
            prev_chassis_linvel_world=linvel_world,
            measured_accel_body=measured_accel_body,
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
            dr=state.dr,
            action_queue=action_queue,
            motor_state=motor_state,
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
        """Build the 26-slot strictly onboard actor observation.

        Exact slot order:
        0 odom_goal_dx_body_m, 1 odom_goal_dy_body_m,
        2 sin(odom_heading_error), 3 cos(odom_heading_error),
        4 odom_goal_distance_m, 5 odom_linear_velocity_m_s,
        6 odom_angular_velocity_rad_s, 7 imu_gyro_x_rad_s,
        8 imu_gyro_y_rad_s, 9 imu_gyro_z_rad_s, 10 roll_rad,
        11 pitch_rad, 12 imu_accel_x_m_s2, 13 imu_accel_y_m_s2,
        14 imu_accel_z_m_s2, 15 wheel_left_rad_s, 16 wheel_right_rad_s,
        17 modeled_yaw_servo_angle_rad, 18 modeled_yaw_servo_rate_rad_s,
        19-21 prev_action[0..2], 22 target_cruise_speed_m_s,
        23 sin(head_yaw_cmd_rel), 24 cos(head_yaw_cmd_rel),
        25 mast_tracking_error / pi.

        head_yaw_cmd is in the odometry frame, so the commanded mast yaw
        relative to the chassis is head_yaw_cmd_rel =
        wrap(head_yaw_cmd - odom_yaw).  Slot 25 is
        wrap(head_yaw_cmd_rel - modeled_yaw_servo_angle) / pi, the error
        between that command and the decoder-modeled mast servo angle
        (already slot 17).  All three use only the head-yaw command, onboard
        odometry yaw, and the modeled servo angle.

        Odometry is a local frame initialized to zero at reset/RL enable.  It
        uses encoder translation and gyro z rotation with midpoint heading.
        """
        data = state.data
        chassis_r = data.xmat[self.bodies["chassis"]]
        z_axis = chassis_r[:, 2]
        roll = jnp.arctan2(z_axis[1], z_axis[2])
        pitch = jnp.arctan2(-z_axis[0], jnp.sqrt(z_axis[1] * z_axis[1] + z_axis[2] * z_axis[2]))
        _linvel_world, gyro_body, wheel_l, wheel_r = self._onboard_sensor_values(data)

        dx = state.goal_pos[0] - state.odom_x
        dy = state.goal_pos[1] - state.odom_y
        c = jnp.cos(state.odom_yaw)
        s = jnp.sin(state.odom_yaw)
        goal_body_x = c * dx + s * dy
        goal_body_y = -s * dx + c * dy
        heading_error = wrap_angle(state.goal_yaw - state.odom_yaw)
        encoder_forward_speed = WHEEL_RADIUS_M * 0.5 * (wheel_l + wheel_r)
        encoder_yaw_rate = WHEEL_RADIUS_M * (wheel_r - wheel_l) / (2.0 * DIFFERENTIAL_HALF_TRACK_M)
        modeled_servo_rate = (
            state.modeled_yaw_servo_angle - state.prev_modeled_yaw_servo_angle
        ) / self.config.control_dt_s
        head_yaw_cmd_rel = wrap_angle(state.head_yaw_cmd - state.odom_yaw)

        obs = jnp.asarray(
            [
                goal_body_x,
                goal_body_y,
                jnp.sin(heading_error),
                jnp.cos(heading_error),
                jnp.sqrt(dx * dx + dy * dy),
                encoder_forward_speed,
                encoder_yaw_rate,
                gyro_body[0],
                gyro_body[1],
                gyro_body[2],
                roll,
                pitch,
                state.measured_accel_body[0],
                state.measured_accel_body[1],
                state.measured_accel_body[2],
                wheel_l,
                wheel_r,
                state.modeled_yaw_servo_angle,
                modeled_servo_rate,
                state.prev_action[0],
                state.prev_action[1],
                state.prev_action[2],
                state.target_cruise_speed,
                jnp.sin(head_yaw_cmd_rel),
                jnp.cos(head_yaw_cmd_rel),
                wrap_angle(head_yaw_cmd_rel - state.modeled_yaw_servo_angle) / math.pi,
            ],
            dtype=jnp.float32,
        )
        if noise_key is not None:
            # params[4] is the episode-level sensor-noise scale.  The vector
            # below maps that scalar to representative sensor units.  Goal slots
            # receive only small readout noise; odometry error otherwise enters
            # through the integrated encoder and gyroscope quantities.
            noise_scale = state.params[4]
            per_slot_units = jnp.asarray(
                [
                    0.2, 0.2, 0.2, 0.2, 0.2,
                    1.0, 1.0,
                    1.0, 1.0, 1.0,
                    0.2, 0.2,
                    1.0, 1.0, 1.0,
                    1.0, 1.0,
                    0.2, 1.0,
                    0.2, 0.2, 0.2,
                    0.0,
                    0.0, 0.0, 0.0,
                ],
                dtype=jnp.float32,
            )
            noise = jax.random.normal(noise_key, obs.shape) * per_slot_units * noise_scale
            obs = obs + noise
            if self.config.advanced_dr:
                level = state.dr[2]
                extra = jax.random.normal(jax.random.fold_in(noise_key, 19), (8,), dtype=jnp.float32)
                obs = obs.at[7:10].add(state.dr[3:6] + extra[0:3] * 0.020 * level)
                obs = obs.at[10:12].add(state.dr[6:8] + extra[3:5] * math.radians(0.2) * level)
                obs = obs.at[12:15].add(state.dr[8:11] + extra[5:8] * 0.10 * level)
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


def sample_mjx_model_batch(num_envs: int, seed: int, variant_count: int = 8, advanced: bool = False):
    """Sample friction/solref/ballast model variants and tile them over envs.

    The returned model is a dynamic JAX pytree.  Training can resample it
    between updates without changing array shapes, so episodes see freshly
    randomized contact parameters while the compiled rollout is reused.
    """
    from .mjcf import run19_model_config

    sampler = run19_model_config if advanced else randomized_model_config
    variant_count = max(1, min(int(variant_count), int(num_envs)))
    variants = [
        mjx.put_model(build_model(sampler(seed + 1009 * index)))
        for index in range(variant_count)
    ]
    stacked = stack_mjx_models(variants)
    indices = jnp.arange(num_envs) % variant_count
    return jax.tree.map(lambda x: x[indices], stacked)
