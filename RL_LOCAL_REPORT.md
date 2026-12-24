# AIDA MJX RL local validation report

## Scope and commit

Implementation commit: `0d0144557d769acd2b9dfc1ea645846524ef745b` (`Add MJX reinforcement-learning controller stack`). This report is committed separately because a commit cannot contain its own hash. Branch: `aida/20261225-mjx-rl-controller`. Nothing was pushed.

Files added or changed:

- `.gitignore`
- `scripts/run_mjx_rl_cloud.sh`
- `simulation/rl/README.md`
- `simulation/rl/__init__.py`
- `simulation/rl/mjcf.py`
- `simulation/rl/env.py`
- `simulation/rl/policy.py`
- `simulation/rl/ppo.py`
- `simulation/rl/train.py`
- `simulation/rl/evaluate.py`
- `simulation/rl/export_cpp.py`
- `simulation/rl/requirements-rl.txt`
- `tests/test_mjx_rl_env.py`
- `tests/test_mjx_rl_training.py`
- `tests/test_mjx_rl_export.py`

`results/`, `simulation/rl/export/`, `.venv-rl-cloud/`, and `.venv` are not committed. The pre-existing untracked files `DR_AND_BRAKING_ADDENDUM.md` and `SPEED_REQUIREMENT_ADDENDUM.md` were left out of the commit.

## Final local smoke outputs

Command:

```bash
JAX_PLATFORMS=cpu .venv/bin/python -m simulation.rl.train --smoke
```

Last output lines:

```text
{"event": "train_done", "checkpoint": "results/mjx_rl/local/checkpoint.pkl", "metadata": {"obs_dim": 26, "action_dim": 3, "hidden_dim": 64, "smoke": true, "num_envs": 4, "num_steps": 8, "updates": 2, "total_env_steps": 64, "seed": 0}, "timing": {"wall_seconds": 19.301634577001096, "env_steps_per_second_after_compile": 6.867712572405084, "ppo_updates_per_second_after_compile": 3.1682607893210495, "rollout_seconds_first_update": 6.1535926350043155, "ppo_seconds_first_update": 0.4177689970092615}, "final_metrics": {"update": 1.0, "mean_reward": -0.03842618688941002, "max_reward": 0.04020578786730766, "done_rate": 0.0, "success_rate": 0.0, "detach_rate": 0.0, "loss": 0.04530511796474457, "policy_loss": -0.0024893581867218018, "value_loss": 0.09233406186103821, "entropy": -0.5424809455871582, "approx_kl": 6.101755570853129e-05, "rollout_seconds": 4.659484458999941, "ppo_seconds": 0.3156305829907069}}
EXIT:0
```

Measured CPU timing from that run: wall 19.302 s, 6.868 environment steps/s after compile, 3.168 PPO updates/s after compile. The first rollout took 6.154 s including compilation. The first PPO update took 0.418 s.

Command:

```bash
JAX_PLATFORMS=cpu .venv/bin/python -m simulation.rl.evaluate --smoke
```

Last output lines:

```text
{"event": "eval_done", "policy": "untrained", "smoke": true, "scenario_count": 3, "detachment_count": 0, "success_count": 0, "mean_stop_position_error_m": 0.1990942417566354, "mean_abs_heading_error_deg": 39.472273946251974, "mean_abs_head_yaw_error_deg": 65.27693069032308, "max_head_lateral_mm": 1.7527578165754676, "wall_seconds": 30.81153810500109, "output": "results/mjx_rl/eval"}
EXIT:0
```

These metrics are for the untrained policy. They are a pipeline check, not controller performance evidence.

Command:

```bash
JAX_PLATFORMS=cpu .venv/bin/python -m simulation.rl.export_cpp
```

Output:

```text
{"event": "export_done", "output_dir": "simulation/rl/export", "obs_dim": 26, "hidden_dim": 64, "action_dim": 3, "metadata": {"untrained": true, "hidden_dim": 64}, "test_vectors": 6}
{"event": "cpp_parity", "ok": true, "message": "max_abs_error=1.49011612e-08"}
EXIT:0
```

Command:

```bash
bash scripts/run_mjx_rl_cloud.sh --smoke
```

Important output lines from the completed run:

```text
{"event": "train_done", "checkpoint": "/workspace/aida-mjx-rl/results/mjx_rl/cloud_smoke/train/checkpoint.pkl", "metadata": {"obs_dim": 26, "action_dim": 3, "hidden_dim": 64, "smoke": true, "num_envs": 4, "num_steps": 8, "updates": 2, "total_env_steps": 64, "seed": 0}, "timing": {"wall_seconds": 110.83110670201131, "env_steps_per_second_after_compile": 6.960063337089535, "ppo_updates_per_second_after_compile": 3.4750797393029256, "rollout_seconds_first_update": 97.37171214699629, "ppo_seconds_first_update": 0.4022412399936002}, "final_metrics": {"update": 1.0, "mean_reward": -0.03843425214290619, "max_reward": 0.040205374360084534, "done_rate": 0.0, "success_rate": 0.0, "detach_rate": 0.0, "loss": 0.045460641384124756, "policy_loss": -0.002521827816963196, "value_loss": 0.09271006286144257, "entropy": -0.5424801707267761, "approx_kl": 6.157462485134602e-05, "rollout_seconds": 4.597659310005838, "ppo_seconds": 0.28776318099698983}}
{"event": "eval_done", "policy": "checkpoint", "smoke": true, "scenario_count": 3, "detachment_count": 0, "success_count": 0, "mean_stop_position_error_m": 0.2002490268787369, "mean_abs_heading_error_deg": 38.748500998020525, "mean_abs_head_yaw_error_deg": 65.41118716537859, "max_head_lateral_mm": 1.0110840667039156, "wall_seconds": 30.542951162991812, "output": "/workspace/aida-mjx-rl/results/mjx_rl/cloud_smoke/eval"}
{"event": "export_done", "output_dir": "/workspace/aida-mjx-rl/simulation/rl/export", "obs_dim": 26, "hidden_dim": 64, "action_dim": 3, "metadata": {"obs_dim": 26, "action_dim": 3, "hidden_dim": 64, "smoke": true, "num_envs": 4, "num_steps": 8, "updates": 2, "total_env_steps": 64, "seed": 0}, "test_vectors": 6}
{"event": "cpp_parity", "ok": true, "message": "max_abs_error=1.49011612e-08"}
AIDA_MJX_RL_CLOUD_OK output=/workspace/aida-mjx-rl/results/mjx_rl/cloud_smoke
EXIT:0
```

The generated cloud smoke summary reported 0 detachments in 3 smoke evaluation scenarios, mean stop position error 0.200249 m, mean absolute heading error 38.749 deg, mean absolute head yaw error 65.411 deg, and maximum head lateral offset 1.011 mm. Those values came from a two-update smoke checkpoint and do not represent a trained controller.

Command:

```bash
.venv/bin/python -m pytest -q
```

Last output lines:

```text
........................................................................ [ 48%]
.................................................................... [ 63%]
........................................................................ [ 79%]
...............s........................................................ [ 95%]
......................                                                   [100%]
=============================== warnings summary ===============================
.venv/lib/python3.13/site-packages/fastapi/testclient.py:1
  /workspace/aida-mjx-rl/.venv/lib/python3.13/site-packages/fastapi/testclient.py:1: StarletteDeprecationWarning: Using `httpx` with `starlette.testclient` is deprecated; install `httpx2` instead.
    from starlette.testclient import TestClient as TestClient  # noqa

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
EXIT:0
```

The result symbols count to 449 passed and 1 skipped. Exit code was 0.

## One-shot cloud command

Run this on the Devin Cloud Ubuntu machine with the NVIDIA T4:

```bash
bash scripts/run_mjx_rl_cloud.sh
```

Useful overrides:

```bash
TOTAL_STEPS=10000000 NUM_ENVS=512 NUM_STEPS=128 HIDDEN_DIM=64 SEED=0 bash scripts/run_mjx_rl_cloud.sh
```

The full run defaults to 5,000,000 requested environment steps, 512 vector environments, 128 steps per rollout, and hidden width 64. It creates `.venv-rl-cloud`, installs `jax[cuda12]==0.12.2`, `mujoco==4.2.0`, `mujoco-mjx==4.2.0`, `optax==0.2.9`, NumPy, SciPy, Matplotlib, and pytest, verifies that JAX sees a GPU, trains, evaluates, writes plots, exports `.npz` weights and `aida_policy.hpp`, writes `results/mjx_rl/cloud/summary.md`, and exits nonzero if any step fails.

Assumptions:

- The cloud image has `uv`, or `PYTHON_BIN` points to Python 3.12 or newer. When `uv` is present, the script requests Python 3.13 for `.venv-rl-cloud`.
- The NVIDIA driver and CUDA 12 runtime accept the JAX CUDA 12 pip packages.
- The T4 has enough memory for 512 vector environments. Reduce `NUM_ENVS` if the driver reports out-of-memory.

Runtime was not measured on GPU. Guess. Expect 15 to 60 minutes for the default run. The local CPU smoke is too small and too compilation-heavy to predict the T4 accurately.

## Physics and implementation notes

- The model uses the verified 46.16 g head mass, 10.4 mm head CoM height, 396.7 g internal unit, 97 g nominal ballast, 18.014 mm nominal magnetic gap, and 20.625 mm capture limit.
- The hollow shell interior is approximated by two circumferential bead tracks. The outer shell is a primitive sphere.
- The two wheel velocity actuators are capped at 3 mN m per wheel. Two saturated wheels correspond to about 28 mN m at the sphere centre, close to the verified conservative 30 mN m budget.
- Magnetic normal and lateral forces use the measured piecewise-linear Magpylib curves. The coupling is applied as MJX `xfrc_applied` forces and torques.
- Domain randomization covers wheel friction, contact `solref` and `solimp`, ballast, magnet pull, magnetic gap offset, servo lag, servo torque, mass and inertia scale, and observation noise.
- Zero-action randomized batched models remain stable in the behavior test. Constant open-loop drive commands can still climb the shell and detach the head after about one second. The learned controller must use tilt, head-offset, velocity, and goal feedback; open-loop constant commands are not the retention requirement.

## Known limitations and blockers

- No local GPU exists, so full training performance and trained controller quality remain unverified.
- Smoke checkpoints are untrained or trained for only two PPO updates. The reported stop and yaw errors are expected to be poor.
- The contact model uses discrete inner-shell beads rather than a continuous hollow sphere. It is a training approximation, not a high-fidelity contact validation model.
- Model-level randomization uses up to 8 contact/ballast variants per vector batch by default, so simultaneous episodes can share a variant.
- The magnetic yaw torque is a compliant approximation. It does not model magnetization angle, shell thickness variation, or detailed 2D cross-axis coupling.
- The head model excludes the LCD mass because the supplied mass budget was for the head without LCD.
- No missing local Python dependencies remain. No external blocker prevents starting the cloud run.
