# AIDA MJX RL cloud run summary

- smoke: False
- total env steps requested: 30015488
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 1 / 14
- mean stop position error: 0.358277 m
- mean absolute heading error: 79.988 deg
- mean absolute head yaw error: 64.609 deg
- max head lateral offset: 20.687 mm
- mean cruise speed: 0.058040 m/s
- cruise steps in 0.15-0.20 m/s band: 0.6%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.069905 m
- emergency-stop max head slip: 8.476 mm
- emergency-stop max head lift: 0.000 mm
- emergency-stop min detachment margin: 0.087
- emergency-stop min gap margin: 0.488
- wall seconds, evaluation: 287.047
- nominal evaluation head: 58.77 g, CoM 12.58 mm above sphere top
- training timing: {"wall_seconds": 5830.682204171, "env_steps_per_second_after_compile": 6469.967236630712, "ppo_updates_per_second_after_compile": 25.2661537854748, "rollout_seconds_first_update": 18.44616470799997, "ppo_seconds_first_update": 3.0061457990000235}

## Head-mass evaluation suite

| case | head mass g | head CoM mm | detached | e-stop detached | e-stop min margin | max head slip mm | stop error m | heading err deg | head yaw err deg | cruise m/s | success |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| design_lw_pla_46g | 46.16 | 10.40 | 0 / 14 | 0 | 0.252 | 6.706 | 0.353 | 79.0 | 54.4 | 0.0552 | 1 / 14 |
| pla_085_56g | 56.17 | 12.15 | 0 / 14 | 0 | 0.131 | 7.663 | 0.356 | 85.3 | 57.7 | 0.0582 | 1 / 14 |
| pla_v3_59g | 58.77 | 12.58 | 1 / 14 | 0 | 0.087 | 20.687 | 0.358 | 80.0 | 64.6 | 0.0580 | 1 / 14 |
| pla_60g | 60.00 | 12.72 | 1 / 14 | 0 | 0.064 | 20.645 | 0.362 | 77.0 | 63.8 | 0.0589 | 1 / 14 |
| pla_64g | 64.00 | 13.24 | 2 / 14 | 1 | -0.014 | 19.497 | 0.358 | 83.4 | 59.5 | 0.0584 | 1 / 14 |

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 0 | 0.029 | -162.9 | -166.3 | 0.051 | nan | nan |
| drive_000 | drive | 0 | 0 | 0.438 | -48.7 | -5.3 | 0.045 | 0.0616 | 0.000 |
| drive_045 | drive | 0 | 0 | 0.474 | -45.6 | -49.0 | 0.141 | 0.0595 | 0.000 |
| drive_090 | drive | 0 | 0 | 0.476 | -45.9 | -67.6 | 0.097 | 0.0466 | 0.000 |
| drive_135 | drive | 0 | 0 | 0.446 | -32.4 | -54.8 | 0.048 | 0.0403 | 0.000 |
| drive_180 | drive | 0 | 0 | 0.403 | -4.4 | -70.0 | 0.019 | 0.0568 | 0.000 |
| drive_225 | drive | 0 | 0 | 0.197 | -165.6 | -27.8 | 0.016 | 0.0542 | 0.000 |
| drive_270 | drive | 0 | 1 | 0.296 | -67.2 | +88.9 | 0.034 | 0.0587 | 0.000 |
| drive_315 | drive | 0 | 0 | 0.369 | -56.1 | +17.8 | 0.064 | 0.0676 | 0.062 |
| curve_left | curve | 0 | 0 | 0.409 | -62.7 | -11.5 | 0.121 | 0.0570 | 0.000 |
| stop_and_go | stop_go | 0 | 0 | 0.435 | -63.3 | -11.4 | 0.087 | 0.0462 | 0.000 |
| combined_yaw_drive | combined | 0 | 0 | 0.362 | -121.0 | +52.3 | 0.112 | 0.0838 | 0.000 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.304 | -86.2 | -151.8 | 0.017 | 0.0966 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.379 | -157.9 | +129.9 | 0.017 | 0.1292 | 0.469 |

- scenario successes: 1 / 14
