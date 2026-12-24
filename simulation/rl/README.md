# AIDA MJX reinforcement-learning controller

This package builds a MuJoCo MJX model of the two-wheel AIDA internal drive,
the bottom-heavy chassis, the yaw-servo mast, and the magnetically coupled
head.  The magnetic coupling uses the measured Magpylib normal/lateral force
curves and the 20.625 mm capture limit.  Wheel velocity actuators are capped at
3 mN m per wheel, corresponding approximately to the verified 30 mN m
sphere-centre torque budget.  Episodes randomize ballast, magnet pull,
magnetic gap, servo lag/reaction scale, contact friction/compliance, mass and
inertia scale, and observation noise.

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
