# AIDA MJX RL cloud run summary

- smoke: False
- total env steps requested: 20004864
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 4 / 14
- mean stop position error: 0.343718 m
- mean absolute heading error: 74.359 deg
- mean absolute head yaw error: 101.963 deg
- max head lateral offset: 9.690 mm
- mean cruise speed: 0.105883 m/s
- cruise steps in 0.15-0.20 m/s band: 10.4%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.067778 m
- emergency-stop max head slip: 9.585 mm
- emergency-stop max head lift: 0.000 mm
- emergency-stop min detachment margin: 0.262
- emergency-stop min gap margin: 0.488
- wall seconds, evaluation: 179.019
- training timing: {"wall_seconds": 3952.4109551529996, "env_steps_per_second_after_compile": 6624.77601442185, "ppo_updates_per_second_after_compile": 38.09993461261267, "rollout_seconds_first_update": 9.890158952999997, "ppo_seconds_first_update": 1.5772940909999988}

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 0 | 0.004 | -58.6 | -142.1 | 0.009 | nan | nan |
| drive_000 | drive | 0 | 1 | 0.387 | -14.0 | +140.3 | 0.219 | 0.0959 | 0.247 |
| drive_045 | drive | 0 | 1 | 0.375 | -17.4 | +73.3 | 0.173 | 0.0768 | 0.296 |
| drive_090 | drive | 0 | 0 | 0.539 | +4.2 | +90.5 | 0.279 | 0.1782 | 0.045 |
| drive_135 | drive | 0 | 0 | 0.432 | -13.1 | +25.0 | 0.381 | 0.1671 | 0.035 |
| drive_180 | drive | 0 | 0 | 0.287 | -134.2 | +72.9 | 0.030 | 0.0186 | 0.000 |
| drive_225 | drive | 0 | 0 | 0.315 | -101.5 | -164.7 | 0.061 | 0.0202 | 0.000 |
| drive_270 | drive | 0 | 0 | 0.288 | -89.6 | -143.1 | 0.154 | 0.1092 | 0.018 |
| drive_315 | drive | 0 | 0 | 0.307 | -136.3 | +57.9 | 0.180 | 0.1449 | 0.539 |
| curve_left | curve | 0 | 1 | 0.557 | -94.8 | +81.8 | 0.258 | 0.1022 | 0.054 |
| stop_and_go | stop_go | 0 | 1 | 0.254 | -35.8 | +135.6 | 0.224 | 0.0568 | 0.012 |
| combined_yaw_drive | combined | 0 | 0 | 0.388 | -98.1 | -91.8 | 0.256 | 0.1990 | 0.134 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.302 | -85.5 | -95.5 | 0.018 | 0.0929 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.377 | -157.7 | -112.8 | 0.015 | 0.1218 | 0.439 |

- scenario successes: 1 / 14
