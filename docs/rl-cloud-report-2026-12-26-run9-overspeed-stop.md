# AIDA MJX RL cloud run summary

- smoke: False
- total env steps requested: 20004864
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 6 / 14
- mean stop position error: 0.281655 m
- mean absolute heading error: 89.724 deg
- mean absolute head yaw error: 108.673 deg
- max head lateral offset: 21.026 mm
- mean cruise speed: 0.090353 m/s
- cruise steps in 0.15-0.20 m/s band: 17.3%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.069981 m
- emergency-stop max head slip: 10.079 mm
- emergency-stop max head lift: 0.000 mm
- emergency-stop min detachment margin: 0.232
- emergency-stop min gap margin: 0.488
- wall seconds, evaluation: 168.633
- training timing: {"wall_seconds": 3967.3025587829998, "env_steps_per_second_after_compile": 6654.987435692209, "ppo_updates_per_second_after_compile": 37.02261666377175, "rollout_seconds_first_update": 10.096412010999984, "ppo_seconds_first_update": 1.8412550669999916}

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 0 | 0.004 | -58.8 | -152.4 | 0.007 | nan | nan |
| drive_000 | drive | 0 | 0 | 0.221 | -179.5 | +50.6 | 0.141 | 0.0348 | 0.025 |
| drive_045 | drive | 0 | 1 | 0.144 | -108.2 | +70.2 | 0.116 | 0.0284 | 0.019 |
| drive_090 | drive | 0 | 1 | 0.333 | +3.9 | +161.4 | 0.249 | 0.1583 | 0.094 |
| drive_135 | drive | 0 | 1 | 0.481 | -157.8 | -134.7 | 0.284 | 0.1715 | 0.062 |
| drive_180 | drive | 0 | 1 | 0.428 | -93.0 | -87.6 | 0.104 | 0.1666 | 0.315 |
| drive_225 | drive | 0 | 0 | 0.409 | +12.1 | +111.5 | 0.230 | 0.1595 | 0.475 |
| drive_270 | drive | 0 | 1 | 0.317 | -14.9 | +176.2 | 0.200 | 0.1179 | 0.207 |
| drive_315 | drive | 0 | 1 | 0.194 | -3.2 | -118.8 | 0.305 | 0.1525 | 0.119 |
| curve_left | curve | 0 | 0 | 0.171 | -128.5 | +47.8 | 0.115 | 0.0288 | 0.055 |
| stop_and_go | stop_go | 0 | 0 | 0.303 | -73.2 | +101.9 | 0.183 | 0.0782 | 0.329 |
| combined_yaw_drive | combined | 0 | 0 | 0.254 | +165.8 | -144.0 | 0.158 | 0.0402 | 0.073 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.303 | -92.8 | +118.9 | 0.015 | 0.0901 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.380 | -164.6 | +45.4 | 0.018 | 0.1221 | 0.441 |

- scenario successes: 1 / 14
