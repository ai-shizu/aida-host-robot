# AIDA MJX RL cloud run summary

- smoke: False
- total env steps requested: 30015488
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 4 / 14
- mean stop position error: 0.492718 m
- mean absolute heading error: 66.533 deg
- mean absolute head yaw error: 33.857 deg
- max head lateral offset: 19.621 mm
- mean cruise speed: 0.134564 m/s
- cruise steps in 0.15-0.20 m/s band: 21.4%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.065841 m
- emergency-stop max head slip: 6.175 mm
- emergency-stop max head lift: 0.000 mm
- emergency-stop min detachment margin: 0.241
- emergency-stop min gap margin: 0.488
- wall seconds, evaluation: 222.018
- training timing: {"wall_seconds": 5226.9538945799995, "env_steps_per_second_after_compile": 6978.411595727091, "ppo_updates_per_second_after_compile": 26.700273119403665, "rollout_seconds_first_update": 14.200150705999988, "ppo_seconds_first_update": 2.151961838999995}

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 1 | 0.315 | -33.3 | -67.1 | 0.123 | 0.2079 | 0.271 |
| drive_000 | drive | 0 | 0 | 0.914 | +26.1 | -21.2 | 0.198 | 0.1710 | 0.200 |
| drive_045 | drive | 0 | 1 | 0.152 | +24.9 | +40.8 | 0.122 | 0.1296 | 0.109 |
| drive_090 | drive | 0 | 1 | 0.118 | +84.5 | +16.2 | 0.133 | 0.0465 | 0.087 |
| drive_135 | drive | 0 | 0 | 0.416 | +87.5 | +16.8 | 0.240 | 0.1002 | 0.261 |
| drive_180 | drive | 0 | 0 | 0.488 | +123.2 | -0.6 | 0.203 | 0.1094 | 0.205 |
| drive_225 | drive | 0 | 0 | 0.683 | -122.1 | -30.9 | 0.136 | 0.1322 | 0.292 |
| drive_270 | drive | 0 | 0 | 0.758 | -118.1 | -54.9 | 0.129 | 0.1357 | 0.323 |
| drive_315 | drive | 0 | 0 | 0.894 | -9.6 | -25.7 | 0.214 | 0.1567 | 0.198 |
| curve_left | curve | 0 | 0 | 0.376 | -13.2 | +41.5 | 0.048 | 0.1445 | 0.140 |
| stop_and_go | stop_go | 0 | 0 | 0.934 | +15.2 | -34.1 | 0.182 | 0.1658 | 0.243 |
| combined_yaw_drive | combined | 0 | 1 | 0.176 | +25.4 | -6.7 | 0.141 | 0.1238 | 0.128 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.300 | -88.5 | -29.3 | 0.016 | 0.0990 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.374 | -159.8 | -88.1 | 0.013 | 0.1300 | 0.483 |

- scenario successes: 1 / 14
