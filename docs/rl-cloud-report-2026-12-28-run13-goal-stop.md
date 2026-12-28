# AIDA MJX RL cloud run summary

- smoke: False
- total env steps requested: 30015488
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 0 / 14
- mean stop position error: 0.215283 m
- mean absolute heading error: 46.383 deg
- mean absolute head yaw error: 47.294 deg
- max head lateral offset: 6.875 mm
- mean cruise speed: 0.034072 m/s
- cruise steps in 0.15-0.20 m/s band: 0.0%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.064795 m
- emergency-stop max head slip: 5.770 mm
- emergency-stop max head lift: 0.000 mm
- emergency-stop min detachment margin: 0.251
- emergency-stop min gap margin: 0.488
- wall seconds, evaluation: 213.517
- training timing: {"wall_seconds": 5321.955885568999, "env_steps_per_second_after_compile": 6929.287561553279, "ppo_updates_per_second_after_compile": 26.860188355236744, "rollout_seconds_first_update": 15.80955974699998, "ppo_seconds_first_update": 2.2317433070000163}

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 0 | 0.015 | -125.5 | +127.4 | 0.003 | nan | nan |
| drive_000 | drive | 0 | 0 | 0.200 | -43.5 | +7.0 | 0.053 | 0.0391 | 0.000 |
| drive_045 | drive | 0 | 0 | 0.194 | -18.7 | +9.6 | 0.024 | 0.0383 | 0.000 |
| drive_090 | drive | 0 | 0 | 0.172 | -10.8 | -12.5 | 0.040 | 0.0361 | 0.000 |
| drive_135 | drive | 0 | 0 | 0.196 | +8.1 | -37.9 | 0.050 | 0.0348 | 0.000 |
| drive_180 | drive | 0 | 0 | 0.234 | +35.9 | -54.0 | 0.043 | 0.0400 | 0.000 |
| drive_225 | drive | 0 | 0 | 0.227 | -29.2 | +24.2 | 0.045 | 0.0280 | 0.000 |
| drive_270 | drive | 0 | 0 | 0.207 | -29.1 | -9.9 | 0.027 | 0.0276 | 0.000 |
| drive_315 | drive | 0 | 0 | 0.211 | -32.0 | -46.0 | 0.027 | 0.0282 | 0.000 |
| curve_left | curve | 0 | 0 | 0.248 | -21.8 | -4.1 | 0.038 | 0.0358 | 0.000 |
| stop_and_go | stop_go | 0 | 0 | 0.247 | -25.9 | +5.5 | 0.050 | 0.0355 | 0.000 |
| combined_yaw_drive | combined | 0 | 0 | 0.187 | -25.7 | +44.1 | 0.039 | 0.0337 | 0.000 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.303 | -85.2 | -145.3 | 0.017 | 0.0988 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.374 | -158.1 | +134.5 | 0.017 | 0.1326 | 0.483 |

- scenario successes: 1 / 14
