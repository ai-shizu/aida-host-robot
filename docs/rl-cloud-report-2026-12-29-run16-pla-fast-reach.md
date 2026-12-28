# AIDA MJX RL cloud run summary

- smoke: False
- total env steps requested: 30015488
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 0 / 14
- mean stop position error: 0.195366 m
- mean absolute heading error: 37.802 deg
- mean absolute head yaw error: 37.279 deg
- max head lateral offset: 8.046 mm
- mean cruise speed: 0.042763 m/s
- cruise steps in 0.15-0.20 m/s band: 0.0%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.068353 m
- emergency-stop max head slip: 6.687 mm
- emergency-stop max head lift: 0.000 mm
- emergency-stop min detachment margin: 0.145
- emergency-stop min gap margin: 0.488
- wall seconds, evaluation: 261.591
- nominal evaluation head: 56.17 g, CoM 12.15 mm above sphere top
- training timing: {"wall_seconds": 5476.423885872, "env_steps_per_second_after_compile": 6703.489566332444, "ppo_updates_per_second_after_compile": 26.67230874477087, "rollout_seconds_first_update": 15.102806370999986, "ppo_seconds_first_update": 1.8736558990000276}

## Head-mass evaluation suite

| case | head mass g | head CoM mm | detached | e-stop detached | e-stop min margin | max head slip mm | stop error m | heading err deg | head yaw err deg | cruise m/s | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| design_lw_pla_46g | 46.16 | 10.40 | 0 / 14 | 0 | 0.263 | 6.632 | 0.195 | 37.9 | 34.5 | 0.0430 | 1 / 14 |
| pla_085_56g | 56.17 | 12.15 | 0 / 14 | 0 | 0.145 | 8.046 | 0.195 | 37.8 | 37.3 | 0.0428 | 1 / 14 |
| pla_60g | 60.00 | 12.72 | 0 / 14 | 0 | 0.079 | 8.555 | 0.195 | 35.2 | 41.2 | 0.0430 | 1 / 14 |
| pla_64g | 64.00 | 13.24 | 0 / 14 | 0 | 0.010 | 17.381 | 0.194 | 35.9 | 38.8 | 0.0422 | 1 / 14 |

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 0 | 0.009 | +2.9 | -29.8 | 0.003 | nan | nan |
| drive_000 | drive | 0 | 0 | 0.153 | +20.9 | -44.0 | 0.029 | 0.0552 | 0.000 |
| drive_045 | drive | 0 | 0 | 0.123 | +15.2 | +48.5 | 0.025 | 0.0535 | 0.000 |
| drive_090 | drive | 0 | 0 | 0.164 | +35.1 | +24.5 | 0.024 | 0.0517 | 0.000 |
| drive_135 | drive | 0 | 0 | 0.249 | +63.7 | +7.4 | 0.029 | 0.0469 | 0.000 |
| drive_180 | drive | 0 | 0 | 0.279 | +52.9 | -43.4 | 0.063 | 0.0339 | 0.000 |
| drive_225 | drive | 0 | 0 | 0.238 | -31.9 | +15.9 | 0.027 | 0.0240 | 0.000 |
| drive_270 | drive | 0 | 0 | 0.184 | -7.8 | -9.6 | 0.034 | 0.0346 | 0.000 |
| drive_315 | drive | 0 | 0 | 0.158 | +9.2 | -18.6 | 0.033 | 0.0439 | 0.000 |
| curve_left | curve | 0 | 0 | 0.161 | +1.7 | +70.0 | 0.022 | 0.0434 | 0.000 |
| stop_and_go | stop_go | 0 | 0 | 0.186 | +21.4 | -53.0 | 0.055 | 0.0514 | 0.000 |
| combined_yaw_drive | combined | 0 | 0 | 0.155 | -21.3 | +49.0 | 0.032 | 0.0788 | 0.000 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.300 | -87.7 | -21.5 | 0.016 | 0.0955 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.377 | -157.6 | -86.9 | 0.015 | 0.1287 | 0.460 |

- scenario successes: 1 / 14
