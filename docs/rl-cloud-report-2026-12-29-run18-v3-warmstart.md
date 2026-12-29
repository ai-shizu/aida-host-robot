# AIDA MJX RL cloud run summary

Run #18 fine-tuned the Run #16 firmware actor (`44567e7`), widened in a function-preserving way to two 256-unit hidden layers, for 2,442 updates (80,019,456 environment steps) on a Tesla T4. It used seed 0, Run #16 rewards, the v3 CAD head (58.77 g, CoM 12.58 mm), learning rate 5e-5, entropy coefficient 0.001, and 20 critic warm-up updates. The training log records the `warm_start` event (source Run #16, commit `44567e7`). Training took 14,409 s at 6,688 env steps/s after compilation. A first attempt was interrupted at update 1259 when the VM slept, so the run was restarted from the beginning.

## Comparison and firmware decision

**Run #18 does not meet the targets, so the firmware keeps the restored Run #16 policy.**

Targets: 0/14 detachments and 0/2 emergency-stop detachments at 56.17, 58.77, 60, and 64 g; at 58.77 g, stop error <= 0.20 m and heading error <= 40°.

Run #18 failures:

- 64 g: 1/14 detachments, including 1 of the 2 emergency stops (minimum margin -0.014).
- 58.77 g: stop error 0.283 m (target 0.20 m) and heading error 50.8° (target 40°).

The re-evaluated Run #16 actor ([baseline](rl-cloud-report-2026-12-29-run18-v3-warmstart/run16_baseline_head_mass_suite.json)) meets every target on the current suite, including 58.77 g.

Each cell is baseline / Run #18 / Run #17. The baseline is the reconstructed Run #16 actor on the current suite. Run #17 is from [its report](rl-cloud-report-2026-12-29-run17-v3-cad.md). The [original Run #16 report](rl-cloud-report-2026-12-29-run16-pla-fast-reach.md) has no 58.77 g case, and its other masses match the baseline to the reported precision.

| Head (g) | Detached | E-stop detached | Min e-stop margin | Stop error (m) | Heading (°) | Head yaw (°) | Cruise (m/s) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 46.16 | 0 / 0 / 0 | 0 / 0 / 0 | 0.263 / 0.251 / 0.252 | 0.195 / 0.283 / 0.353 | 37.9 / 47.2 / 79.0 | 34.5 / 52.1 / 54.4 | 0.0430 / 0.0215 / 0.0552 |
| 56.17 | 0 / 0 / 0 | 0 / 0 / 0 | 0.145 / 0.122 / 0.131 | 0.195 / 0.282 / 0.356 | 37.8 / 47.9 / 85.3 | 37.3 / 53.5 / 57.7 | 0.0428 / 0.0214 / 0.0582 |
| 58.77 | 0 / 0 / 1 | 0 / 0 / 0 | 0.103 / 0.077 / 0.087 | 0.194 / 0.283 / 0.358 | 34.7 / 50.8 / 80.0 | 36.6 / 60.9 / 64.6 | 0.0423 / 0.0216 / 0.0580 |
| 60.00 | 0 / 0 / 1 | 0 / 0 / 0 | 0.079 / 0.055 / 0.064 | 0.195 / 0.282 / 0.362 | 35.2 / 50.8 / 77.0 | 41.2 / 60.9 / 63.8 | 0.0430 / 0.0217 / 0.0589 |
| 64.00 | 0 / 1 / 2 | 0 / 1 / 1 | 0.010 / -0.014 / -0.014 | 0.194 / 0.282 / 0.358 | 35.9 / 51.1 / 83.4 | 38.8 / 62.1 / 59.5 | 0.0422 / 0.0218 / 0.0584 |

Run #18 is better than Run #17 on stop error and heading at every mass, but worse than its own starting point on every target metric. Fine-tuning degraded the warm-started actor. Mean rollout reward fell from about 0 to about -2.3 by update 1,200, and the training detachment rate rose. Both recovered only partly by update 2,442 ([training curves](rl-cloud-report-2026-12-29-run18-v3-warmstart/training_curves.png)). Cruise speed halved to about 0.022 m/s, and the emergency-stop margin decreased at every mass.

The firmware therefore keeps the restored Run #16 policy in `firmware/body/rl_policy/aida_policy.hpp`. `simulation/rl/warmstart/run16_aida_policy.hpp` is unchanged. The full Run #18 checkpoint is stored as a session artifact and is not committed.


- smoke: False
- total env steps requested: 80019456
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 0 / 14
- mean stop position error: 0.282630 m
- mean absolute heading error: 50.759 deg
- mean absolute head yaw error: 60.925 deg
- max head lateral offset: 8.776 mm
- mean cruise speed: 0.021559 m/s
- cruise steps in 0.15-0.20 m/s band: 0.0%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.070388 m
- emergency-stop max head slip: 8.776 mm
- emergency-stop max head lift: 0.000 mm
- emergency-stop min detachment margin: 0.077
- emergency-stop min gap margin: 0.488
- wall seconds, evaluation: 193.834
- nominal evaluation head: 58.77 g, CoM 12.58 mm above sphere top
- training timing: {"wall_seconds": 14409.017474821, "env_steps_per_second_after_compile": 6687.720939673239, "ppo_updates_per_second_after_compile": 11.886768808196523, "rollout_seconds_first_update": 13.034889034999878, "ppo_seconds_first_update": 1.8263684199998806}

## Head-mass evaluation suite

| case | head mass g | head CoM mm | detached | e-stop detached | e-stop min margin | max head slip mm | stop error m | heading err deg | head yaw err deg | cruise m/s | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| design_lw_pla_46g | 46.16 | 10.40 | 0 / 14 | 0 | 0.251 | 5.794 | 0.283 | 47.2 | 52.1 | 0.0215 | 1 / 14 |
| pla_085_56g | 56.17 | 12.15 | 0 / 14 | 0 | 0.122 | 7.608 | 0.282 | 47.9 | 53.5 | 0.0214 | 1 / 14 |
| pla_v3_59g | 58.77 | 12.58 | 0 / 14 | 0 | 0.077 | 8.776 | 0.283 | 50.8 | 60.9 | 0.0216 | 1 / 14 |
| pla_60g | 60.00 | 12.72 | 0 / 14 | 0 | 0.055 | 9.498 | 0.282 | 50.8 | 60.9 | 0.0217 | 1 / 14 |
| pla_64g | 64.00 | 13.24 | 1 / 14 | 1 | -0.014 | 11.049 | 0.282 | 51.1 | 62.1 | 0.0218 | 1 / 14 |

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 0 | 0.035 | +56.5 | -120.5 | 0.031 | nan | nan |
| drive_000 | drive | 0 | 0 | 0.225 | +25.3 | -40.8 | 0.012 | 0.0224 | 0.000 |
| drive_045 | drive | 0 | 0 | 0.285 | +45.9 | -57.8 | 0.017 | 0.0090 | 0.000 |
| drive_090 | drive | 0 | 0 | 0.424 | +8.4 | -4.6 | 0.047 | 0.0328 | 0.000 |
| drive_135 | drive | 0 | 0 | 0.394 | +42.0 | -16.5 | 0.051 | 0.0314 | 0.000 |
| drive_180 | drive | 0 | 0 | 0.303 | +43.5 | -38.0 | 0.007 | 0.0200 | 0.000 |
| drive_225 | drive | 0 | 0 | 0.254 | -14.9 | +47.5 | 0.038 | 0.0185 | 0.000 |
| drive_270 | drive | 0 | 0 | 0.211 | -0.7 | +22.2 | 0.040 | 0.0276 | 0.000 |
| drive_315 | drive | 0 | 0 | 0.302 | -84.0 | +31.8 | 0.008 | 0.0051 | 0.000 |
| curve_left | curve | 0 | 0 | 0.327 | -74.0 | +12.7 | 0.021 | 0.0172 | 0.000 |
| stop_and_go | stop_go | 0 | 0 | 0.250 | +21.9 | -40.0 | 0.024 | 0.0219 | 0.000 |
| combined_yaw_drive | combined | 0 | 0 | 0.261 | -49.7 | +143.0 | 0.050 | 0.0318 | 0.000 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.304 | -86.0 | -149.2 | 0.018 | 0.0977 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.380 | -157.8 | +128.3 | 0.016 | 0.1278 | 0.462 |

- scenario successes: 1 / 14
