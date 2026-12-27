# AIDA MJX RL cloud run summary

- smoke: False
- total env steps requested: 20021248
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 0 / 14
- mean stop position error: 0.212577 m
- mean absolute heading error: 36.268 deg
- mean absolute head yaw error: 118.308 deg
- max head lateral offset: 14.461 mm
- mean cruise speed: 0.058146 m/s
- cruise steps in 0.15-0.20 m/s band: 4.0%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.063912 m
- emergency-stop max head slip: 4.691 mm
- emergency-stop max head lift: 0.000 mm
- emergency-stop min detachment margin: 0.304
- emergency-stop min gap margin: 0.488
- wall seconds, evaluation: 185.384
- training timing: {"wall_seconds": 3409.461970962, "env_steps_per_second_after_compile": 7099.525542789575, "ppo_updates_per_second_after_compile": 25.892047067421302, "rollout_seconds_first_update": 12.096668480999995, "ppo_seconds_first_update": 1.6783359309999923}

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 0 | 0.156 | -20.0 | +80.4 | 0.006 | nan | nan |
| drive_000 | drive | 0 | 0 | 0.171 | +7.9 | -169.2 | 0.011 | 0.0508 | 0.000 |
| drive_045 | drive | 0 | 0 | 0.191 | -9.2 | -173.2 | 0.045 | 0.0492 | 0.000 |
| drive_090 | drive | 0 | 0 | 0.199 | +20.1 | +93.2 | 0.065 | 0.0393 | 0.000 |
| drive_135 | drive | 0 | 0 | 0.241 | +25.0 | +108.7 | 0.064 | 0.0586 | 0.034 |
| drive_180 | drive | 0 | 0 | 0.217 | +23.0 | +32.1 | 0.050 | 0.0750 | 0.179 |
| drive_225 | drive | 0 | 0 | 0.168 | -23.0 | -125.5 | 0.043 | 0.0505 | 0.000 |
| drive_270 | drive | 0 | 0 | 0.182 | +15.3 | -119.1 | 0.069 | 0.0526 | 0.000 |
| drive_315 | drive | 0 | 0 | 0.207 | -44.4 | -149.5 | 0.057 | 0.0448 | 0.000 |
| curve_left | curve | 0 | 0 | 0.197 | +24.2 | +84.0 | 0.008 | 0.0496 | 0.000 |
| stop_and_go | stop_go | 0 | 0 | 0.213 | -28.1 | -170.8 | 0.075 | 0.0984 | 0.030 |
| combined_yaw_drive | combined | 0 | 0 | 0.160 | -21.5 | -95.8 | 0.080 | 0.0598 | 0.141 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.301 | -87.0 | -83.8 | 0.017 | 0.0967 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.372 | -158.9 | -171.2 | 0.013 | 0.1271 | 0.500 |

- scenario successes: 1 / 14
