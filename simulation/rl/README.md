# AIDA MJX reinforcement-learning controller

This package builds a MuJoCo MJX model of the two-wheel AIDA internal drive,
the bottom-heavy chassis, the yaw-servo mast, and the magnetically coupled
head.  The magnetic coupling uses the measured Magpylib normal/lateral force
curves and the 20.625 mm capture limit.  Wheel velocity actuators are capped at
3 mN m per wheel, corresponding approximately to the verified 30 mN m
sphere-centre torque budget.  Episodes randomize ballast, magnet pull,
magnetic gap, servo lag/reaction scale, contact friction/compliance, mass and
inertia scale, horizontal chassis centre-of-gravity offsets of 2-3 mm, table
tilt of 1-2 degrees at a random azimuth, and observation noise.  The nominal
`RLModelConfig` has zero tilt and zero horizontal CoG offset; the independent
`randomize_table_tilt` and `randomize_chassis_cog` flags disable those
randomized perturbations.

Each episode samples a cruise-speed target inside the approved 0.15-0.20 m/s
band.  Training uses a three-stage velocity curriculum: a low-speed warmup
(0.15-0.16 m/s, weight 0.30), a middle band (0.15-0.18 m/s, weight 0.65), and
the full band (0.15-0.20 m/s, weight 1.0).  The reward tracks the sampled
cruise target while farther than 8 cm from the goal and rewards low speed near
the goal.  The final observation slot carries the sampled cruise target.  The
actor observation is `OBS_DIM=23` and uses only quantities measurable or
modelable on the ESP32-S3 robot.  Rewards, termination, evaluation, and info
still use full simulation ground truth; oracle quantities are intentionally
absent only from the actor observation.

## Actor observation and odometry

The odometry frame is the robot pose at episode reset in simulation and at
successful `RL on` in firmware.  A goal is expressed in that local odometry
frame.  If a new goal arrives while firmware RL is active, the firmware resets
odometry to zero at that moment so the new goal is relative to the current pose.
Ground-truth rewards and termination rotate that odometry-frame goal into world
coordinates through the episode's initial pose; the reward terms themselves are
unchanged.

At every 10 ms control step the current encoder/gyro sample is integrated once
before the post-step observation is built:

```text
v       = 0.016 * 0.5 * (wheel_left + wheel_right)
yaw_mid = odom_yaw + 0.5 * gyro_z * dt
odom_x += v * cos(yaw_mid) * dt
odom_y += v * sin(yaw_mid) * dt
odom_yaw = wrap(odom_yaw + gyro_z * dt)
```

The reset observation is before integration.  The observation after control
step `k` has integrated exactly the post-step readings of those `k` steps.
Wheel radius `0.016 m` and differential half track `0.025 m` are named
constants in both Python and C++.

| slot | name | units | source |
| ---: | --- | --- | --- |
| 0 | `odom_goal_dx_body_m` | m | odometry goal, body forward |
| 1 | `odom_goal_dy_body_m` | m | odometry goal, body left |
| 2 | `sin(odom_heading_error)` | 1 | `wrap(goal_yaw - odom_yaw)` |
| 3 | `cos(odom_heading_error)` | 1 | same |
| 4 | `odom_goal_distance_m` | m | odometry |
| 5 | `odom_linear_velocity_m_s` | m/s | wheel encoders |
| 6 | `odom_angular_velocity_rad_s` | rad/s | encoder differential |
| 7-9 | `imu_gyro_x/y/z_rad_s` | rad/s | ICM-42688, chassis body frame |
| 10 | `roll_rad` | rad | attitude estimator |
| 11 | `pitch_rad` | rad | attitude estimator |
| 12-14 | `imu_accel_x/y/z_m_s2` | m/s² | accelerometer specific force |
| 15 | `wheel_left_rad_s` | rad/s | left encoder |
| 16 | `wheel_right_rad_s` | rad/s | right encoder |
| 17 | `modeled_yaw_servo_angle_rad` | rad | firmware-equivalent decoder model |
| 18 | `modeled_yaw_servo_rate_rad_s` | rad/s | finite difference over 10 ms |
| 19-21 | `prev_action[0..2]` | 1 | previous clipped raw action |
| 22 | `target_cruise_speed_m_s` | m/s | commanded cruise target |

The simulated gyro uses the MuJoCo free-joint angular velocity in the chassis
body frame (numerically verified against the orientation matrix).  The
simulated accelerometer is specific force `R_chassis^T * (a_world - g_world)`,
with `g_world` nominally `(0, 0, -9.81)`, so a level resting robot reads about
`+9.81` on z.  Linear acceleration is a documented finite difference of chassis
world velocity across the 10 ms control step.  The modeled yaw servo reproduces
the firmware decoder: `clamp(smoothed_action[2] * pi, -60 deg, +60 deg)` with a
`286 deg/s` rate limit.  The rate limit can bind and is modeled explicitly.

The shell's equatorial seam is randomized as a plane fixed in the shell.  MJX
primitive-sphere contacts cannot represent the physical 0.5 mm height step, so
the environment uses the documented impulse approximation: when the shell-local
floor contact point crosses the seam plane, the shell receives a small vertical
velocity kick equal to `seam_disturbance_scale * sqrt(2 g h)` for
`h = 0.5 mm`.  The default scale of 0.2 represents compliant-contact losses;
`seam_step_enabled`, `seam_step_height_m`, and `seam_disturbance_scale` expose
nominal and sensitivity configurations.

Evaluation reports per-scenario cruise speed and the fraction of far-from-goal
steps in the 0.15-0.20 m/s band.  The `emergency_stop_015` and
`emergency_stop_020` scenarios initialize coherent rolling motion at those
entry speeds, command zero wheel velocity, and report braking distance, head
slip, head lift, detachment margins, and detachment.  Slip, lift, and
the margins are measured over the whole braking phase, including samples after
the head releases, and the detachment margin is the minimum remaining margin
across all four release conditions used by the environment (magnet lateral
offset, magnet gap, head horizontal offset above 55 mm, and head vertical
offset below 40 mm), so a detached run reports a non-positive margin.  Smoke evaluation includes
both emergency-stop cases and runs them for at least 100 control steps.

The model is intended for controller training.  Constant open-loop wheel
commands can climb the shell and eventually detach the head; the policy must
use attitude, IMU, encoder, odometry, servo-model, and goal feedback to retain
the head.

## Local CPU smoke

```bash
JAX_PLATFORMS=cpu .venv/bin/python -m simulation.rl.train --smoke
JAX_PLATFORMS=cpu .venv/bin/python -m simulation.rl.evaluate --smoke
JAX_PLATFORMS=cpu .venv/bin/python -m simulation.rl.export_cpp
bash scripts/run_mjx_rl_cloud.sh --smoke
```

Outputs default to `results/mjx_rl/` and include checkpoints, `.npz` weights,
CSV/JSON logs, training and evaluation plots, and `simulation/rl/export/
aida_policy.hpp` for ESP32-S3 inference.

## One-shot cloud run

```bash
bash scripts/run_mjx_rl_cloud.sh
```

Environment overrides include `TOTAL_STEPS`, `NUM_ENVS`, `NUM_STEPS`,
`HIDDEN_DIM`, `SEED`, `VENV_DIR`, and `OUT_DIR`.  Full mode requires a CUDA GPU
visible to JAX.  `--smoke` intentionally uses CPU and skips that requirement.
