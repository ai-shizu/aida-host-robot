# AIDA MJX RL cloud run summary

- smoke: False
- total env steps requested: 20004864
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 7 / 14
- mean stop position error: 0.317272 m
- mean absolute heading error: 85.742 deg
- mean absolute head yaw error: 86.382 deg
- max head lateral offset: 20.819 mm
- mean cruise speed: 0.153938 m/s
- cruise steps in 0.15-0.20 m/s band: 24.8%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.066375 m
- emergency-stop max head slip: 5.863 mm
- emergency-stop max head lift: 0.000 mm
- emergency-stop min detachment margin: 0.356
- emergency-stop min gap margin: 0.488
- wall seconds, evaluation: 165.558
- training timing: {"wall_seconds": 3960.5219771570005, "env_steps_per_second_after_compile": 6597.550393089689, "ppo_updates_per_second_after_compile": 36.27682230666542, "rollout_seconds_first_update": 10.10108126099999, "ppo_seconds_first_update": 1.7574427520000029}

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 0 | 0.285 | +148.4 | +60.7 | 0.309 | 0.3098 | 0.000 |
| drive_000 | drive | 0 | 1 | 0.330 | -65.1 | -30.9 | 0.336 | 0.1388 | 0.000 |
| drive_045 | drive | 0 | 1 | 0.294 | +9.0 | -169.5 | 0.156 | 0.1236 | 0.540 |
| drive_090 | drive | 0 | 1 | 0.372 | -123.8 | -141.2 | 0.168 | 0.1139 | 0.500 |
| drive_135 | drive | 0 | 0 | 0.639 | -26.4 | +66.5 | 0.183 | 0.1827 | 0.088 |
| drive_180 | drive | 0 | 1 | 0.224 | -61.6 | +102.5 | 0.301 | 0.1315 | 0.082 |
| drive_225 | drive | 0 | 1 | 0.150 | -32.1 | -36.3 | 0.321 | 0.1295 | 0.134 |
| drive_270 | drive | 0 | 0 | 0.389 | +177.7 | +14.8 | 0.270 | 0.2019 | 0.114 |
| drive_315 | drive | 0 | 0 | 0.236 | -95.9 | -116.3 | 0.164 | 0.1273 | 0.624 |
| curve_left | curve | 0 | 0 | 0.314 | -129.9 | +78.4 | 0.184 | 0.1636 | 0.398 |
| stop_and_go | stop_go | 0 | 1 | 0.114 | -30.3 | -178.7 | 0.158 | 0.0919 | 0.226 |
| combined_yaw_drive | combined | 0 | 1 | 0.419 | -54.0 | +7.7 | 0.270 | 0.2044 | 0.063 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.301 | -86.8 | -79.6 | 0.011 | 0.0949 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.374 | -159.5 | -126.5 | 0.014 | 0.1263 | 0.484 |

- scenario successes: 1 / 14
