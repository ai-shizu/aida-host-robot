# AIDA MJX RL cloud run summary

- smoke: False
- total env steps requested: 30015488
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 5 / 14
- mean stop position error: 0.308325 m
- mean absolute heading error: 72.867 deg
- mean absolute head yaw error: 43.435 deg
- max head lateral offset: 14.998 mm
- mean cruise speed: 0.129040 m/s
- cruise steps in 0.15-0.20 m/s band: 21.1%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.065164 m
- emergency-stop max head slip: 5.788 mm
- emergency-stop max head lift: 0.000 mm
- emergency-stop min detachment margin: 0.258
- emergency-stop min gap margin: 0.488
- wall seconds, evaluation: 181.414
- training timing: {"wall_seconds": 5221.166170161, "env_steps_per_second_after_compile": 6932.120806138235, "ppo_updates_per_second_after_compile": 26.925749842148505, "rollout_seconds_first_update": 12.82601553699999, "ppo_seconds_first_update": 1.8047502489999943}

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 1 | 0.061 | +48.4 | +12.6 | 0.062 | nan | nan |
| drive_000 | drive | 0 | 0 | 0.416 | +33.4 | -13.8 | 0.099 | 0.1499 | 0.197 |
| drive_045 | drive | 0 | 0 | 0.257 | +30.6 | -94.1 | 0.149 | 0.0846 | 0.215 |
| drive_090 | drive | 0 | 1 | 0.227 | +101.1 | +14.8 | 0.225 | 0.0955 | 0.072 |
| drive_135 | drive | 0 | 0 | 0.361 | -163.7 | +3.7 | 0.124 | 0.1319 | 0.309 |
| drive_180 | drive | 0 | 0 | 0.325 | -151.4 | -21.9 | 0.232 | 0.1288 | 0.273 |
| drive_225 | drive | 0 | 0 | 0.385 | -106.4 | -29.1 | 0.169 | 0.1282 | 0.307 |
| drive_270 | drive | 0 | 1 | 0.356 | -76.7 | -30.6 | 0.258 | 0.1405 | 0.193 |
| drive_315 | drive | 0 | 1 | 0.359 | -30.2 | -33.0 | 0.230 | 0.1386 | 0.184 |
| curve_left | curve | 0 | 0 | 0.316 | +4.5 | +22.9 | 0.217 | 0.1108 | 0.038 |
| stop_and_go | stop_go | 0 | 0 | 0.409 | +24.0 | -39.9 | 0.083 | 0.1503 | 0.211 |
| combined_yaw_drive | combined | 0 | 1 | 0.167 | +6.7 | -8.6 | 0.161 | 0.1326 | 0.110 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.303 | -85.8 | -148.1 | 0.015 | 0.0977 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.374 | -157.1 | +135.2 | 0.017 | 0.1310 | 0.475 |

- scenario successes: 1 / 14
