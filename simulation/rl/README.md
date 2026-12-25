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
the goal.  The final observation slot carries the sampled cruise target instead
of episode time, preserving `OBS_DIM=26` and C++ export parity.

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
use tilt, head-offset, velocity, and goal feedback to retain the head.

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
