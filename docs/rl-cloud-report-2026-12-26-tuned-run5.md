# AIDA MJX RL cloud run summary

- smoke: False
- total env steps requested: 10010624
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 0 / 14
- mean stop position error: 0.325103 m
- mean absolute heading error: 72.951 deg
- mean absolute head yaw error: 90.975 deg
- max head lateral offset: 11.033 mm
- mean cruise speed: 0.118180 m/s
- cruise steps in 0.15-0.20 m/s band: 41.1%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.065353 m
- emergency-stop max head slip: 8.238 mm
- emergency-stop max head lift: 0.047 mm
- emergency-stop min detachment margin: 0.173
- emergency-stop min gap margin: 0.484
- wall seconds, evaluation: 288.667
- training timing: {"wall_seconds": 19882.626767480997, "env_steps_per_second_after_compile": 523.934113736492, "ppo_updates_per_second_after_compile": 32.77823673498066, "rollout_seconds_first_update": 32.701324548, "ppo_seconds_first_update": 2.4185593629999858}

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 0 | 0.571 | -5.2 | -168.8 | 0.130 | 0.1679 | 0.857 |
| drive_000 | drive | 1 | 0 | 0.013 | +9.1 | -95.2 | 0.031 | 0.1150 | 0.309 |
| drive_045 | drive | 0 | 0 | 0.213 | +48.6 | -73.9 | 0.046 | 0.0736 | 0.110 |
| drive_090 | drive | 0 | 0 | 0.404 | +87.0 | +20.5 | 0.141 | 0.0673 | 0.000 |
| drive_135 | drive | 0 | 0 | 0.363 | +133.6 | +77.8 | 0.101 | 0.1280 | 0.380 |
| drive_180 | drive | 0 | 0 | 0.238 | -173.7 | +147.7 | 0.139 | 0.1234 | 0.386 |
| drive_225 | drive | 0 | 0 | 0.407 | -135.0 | -116.2 | 0.095 | 0.1385 | 0.570 |
| drive_270 | drive | 0 | 0 | 0.672 | -97.4 | -58.0 | 0.179 | 0.1467 | 0.665 |
| drive_315 | drive | 0 | 0 | 0.423 | -44.4 | -165.7 | 0.170 | 0.1454 | 0.672 |
| curve_left | curve | 0 | 0 | 0.223 | -4.3 | -97.7 | 0.160 | 0.1246 | 0.481 |
| stop_and_go | stop_go | 0 | 0 | 0.017 | +9.7 | -61.9 | 0.065 | 0.0951 | 0.228 |
| combined_yaw_drive | combined | 0 | 0 | 0.334 | -30.3 | -131.4 | 0.163 | 0.1337 | 0.603 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.301 | -86.4 | +22.1 | 0.016 | 0.0986 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.374 | -156.6 | +36.8 | 0.016 | 0.1302 | 0.467 |

- scenario successes: 2 / 14
