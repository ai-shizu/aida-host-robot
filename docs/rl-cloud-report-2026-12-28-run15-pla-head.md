# AIDA MJX RL cloud run summary

- smoke: False
- total env steps requested: 30015488
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 0 / 14
- mean stop position error: 0.227942 m
- mean absolute heading error: 42.562 deg
- mean absolute head yaw error: 58.438 deg
- max head lateral offset: 7.260 mm
- mean cruise speed: 0.035258 m/s
- cruise steps in 0.15-0.20 m/s band: 0.0%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.068274 m
- emergency-stop max head slip: 7.260 mm
- emergency-stop max head lift: 0.000 mm
- emergency-stop min detachment margin: 0.142
- emergency-stop min gap margin: 0.488
- wall seconds, evaluation: 208.063
- nominal evaluation head: 56.17 g, CoM 12.15 mm above sphere top
- training timing: {"wall_seconds": 5295.365725613, "env_steps_per_second_after_compile": 6859.458436957851, "ppo_updates_per_second_after_compile": 27.3726537462336, "rollout_seconds_first_update": 13.090018383999961, "ppo_seconds_first_update": 1.6261478600000032}

## Head-mass evaluation suite

| case | head mass g | head CoM mm | detached | e-stop detached | e-stop min margin | max head slip mm | stop error m | heading err deg | head yaw err deg | cruise m/s | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| design_lw_pla_46g | 46.16 | 10.40 | 0 / 14 | 0 | 0.262 | 5.591 | 0.228 | 41.1 | 48.2 | 0.0345 | 1 / 14 |
| pla_085_56g | 56.17 | 12.15 | 0 / 14 | 0 | 0.142 | 7.260 | 0.228 | 42.6 | 58.4 | 0.0353 | 1 / 14 |
| pla_60g | 60.00 | 12.72 | 0 / 14 | 0 | 0.090 | 8.409 | 0.225 | 40.7 | 41.6 | 0.0358 | 1 / 14 |
| pla_64g | 64.00 | 13.24 | 0 / 14 | 0 | 0.014 | 10.604 | 0.226 | 42.5 | 48.5 | 0.0356 | 1 / 14 |

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 0 | 0.010 | +7.5 | -29.3 | 0.003 | nan | nan |
| drive_000 | drive | 0 | 0 | 0.179 | +8.3 | -55.7 | 0.018 | 0.0356 | 0.000 |
| drive_045 | drive | 0 | 0 | 0.204 | -8.6 | +22.7 | 0.029 | 0.0269 | 0.000 |
| drive_090 | drive | 0 | 0 | 0.214 | +29.6 | +17.8 | 0.016 | 0.0285 | 0.000 |
| drive_135 | drive | 0 | 0 | 0.264 | +59.4 | -20.5 | 0.038 | 0.0247 | 0.000 |
| drive_180 | drive | 0 | 0 | 0.303 | +34.7 | -41.8 | 0.020 | 0.0218 | 0.000 |
| drive_225 | drive | 0 | 0 | 0.252 | -38.8 | +14.1 | 0.059 | 0.0567 | 0.000 |
| drive_270 | drive | 0 | 0 | 0.185 | -30.0 | -16.6 | 0.032 | 0.0623 | 0.000 |
| drive_315 | drive | 0 | 0 | 0.247 | -35.6 | +77.7 | 0.033 | 0.0365 | 0.000 |
| curve_left | curve | 0 | 0 | 0.229 | -35.9 | +43.6 | 0.031 | 0.0312 | 0.000 |
| stop_and_go | stop_go | 0 | 0 | 0.214 | -4.5 | -60.9 | 0.023 | 0.0397 | 0.000 |
| combined_yaw_drive | combined | 0 | 0 | 0.211 | -58.7 | +137.6 | 0.036 | 0.0350 | 0.000 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.304 | -85.4 | -149.7 | 0.015 | 0.0956 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.378 | -158.8 | +130.0 | 0.013 | 0.1283 | 0.444 |

- scenario successes: 1 / 14
