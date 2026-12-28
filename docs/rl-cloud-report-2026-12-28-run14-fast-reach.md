# AIDA MJX RL cloud run summary

- smoke: False
- total env steps requested: 30015488
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 0 / 14
- mean stop position error: 0.176563 m
- mean absolute heading error: 52.099 deg
- mean absolute head yaw error: 48.577 deg
- max head lateral offset: 9.486 mm
- mean cruise speed: 0.049579 m/s
- cruise steps in 0.15-0.20 m/s band: 0.0%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.066650 m
- emergency-stop max head slip: 9.486 mm
- emergency-stop max head lift: 0.000 mm
- emergency-stop min detachment margin: 0.160
- emergency-stop min gap margin: 0.488
- wall seconds, evaluation: 232.985
- training timing: {"wall_seconds": 5302.152007016, "env_steps_per_second_after_compile": 6903.273978626188, "ppo_updates_per_second_after_compile": 26.691087234418244, "rollout_seconds_first_update": 15.358318528000012, "ppo_seconds_first_update": 2.308991397}

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 0 | 0.021 | -179.5 | +106.3 | 0.020 | nan | nan |
| drive_000 | drive | 0 | 0 | 0.118 | -0.6 | +47.5 | 0.029 | 0.0657 | 0.000 |
| drive_045 | drive | 0 | 0 | 0.102 | +15.9 | +41.0 | 0.030 | 0.0516 | 0.000 |
| drive_090 | drive | 0 | 0 | 0.140 | +33.1 | +17.8 | 0.048 | 0.0424 | 0.000 |
| drive_135 | drive | 0 | 0 | 0.170 | +46.0 | -30.0 | 0.111 | 0.0374 | 0.000 |
| drive_180 | drive | 0 | 0 | 0.211 | +11.9 | -60.3 | 0.039 | 0.0828 | 0.000 |
| drive_225 | drive | 0 | 0 | 0.289 | -62.7 | -7.1 | 0.035 | 0.0178 | 0.000 |
| drive_270 | drive | 0 | 0 | 0.196 | -41.4 | -12.9 | 0.022 | 0.0410 | 0.000 |
| drive_315 | drive | 0 | 0 | 0.130 | -22.6 | -23.3 | 0.038 | 0.0548 | 0.000 |
| curve_left | curve | 0 | 0 | 0.149 | -4.4 | -3.5 | 0.014 | 0.0454 | 0.000 |
| stop_and_go | stop_go | 0 | 0 | 0.157 | -4.0 | -2.9 | 0.069 | 0.0727 | 0.000 |
| combined_yaw_drive | combined | 0 | 0 | 0.115 | +62.7 | -123.7 | 0.026 | 0.0778 | 0.000 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.301 | -86.4 | -67.2 | 0.018 | 0.0983 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.375 | -158.2 | -136.6 | 0.017 | 0.1273 | 0.468 |

- scenario successes: 1 / 14
