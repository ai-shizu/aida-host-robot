# AIDA MJX RL cloud run summary

- smoke: False
- total env steps requested: 10010624
- checkpoint: train/checkpoint.pkl
- weights npz: aida_policy_weights.npz
- C++ header: aida_policy.hpp
- detachments in evaluation: 9 / 14
- mean stop position error: 0.223187 m
- mean absolute heading error: 35.904 deg
- mean absolute head yaw error: 95.473 deg
- max head lateral offset: 13.583 mm
- mean cruise speed: 0.112642 m/s
- cruise steps in 0.15-0.20 m/s band: 15.5%
- emergency stops: 2 scenarios, 0 detached
- emergency-stop mean entry speed: 0.175000 m/s
- emergency-stop mean braking distance: 0.068044 m
- emergency-stop max head slip: 6.175 mm
- emergency-stop max head lift: 0.000 mm
- emergency-stop min detachment margin: 0.348
- emergency-stop min gap margin: 0.488
- wall seconds, evaluation: 161.504
- training timing: {"wall_seconds": 2013.039432598, "env_steps_per_second_after_compile": 6562.369454281563, "ppo_updates_per_second_after_compile": 35.58411238520445, "rollout_seconds_first_update": 9.658263863000002, "ppo_seconds_first_update": 1.5725266340000132}

## Per-scenario evaluation

| scenario | kind | success | detached | stop error m | heading err deg | head yaw err deg | final speed m/s | cruise speed m/s | in-band |
|---|---|---|---|---|---|---|---|---|---|
| stationary_yaw_pan | yaw | 1 | 0 | 0.259 | +51.2 | +90.8 | 0.196 | 0.1866 | 0.346 |
| drive_000 | drive | 0 | 0 | 0.173 | +26.0 | +77.8 | 0.132 | 0.1533 | 0.260 |
| drive_045 | drive | 0 | 1 | 0.132 | +34.0 | +72.4 | 0.175 | 0.1196 | 0.132 |
| drive_090 | drive | 0 | 1 | 0.060 | +6.9 | -138.5 | 0.163 | 0.1026 | 0.246 |
| drive_135 | drive | 0 | 0 | 0.204 | -1.0 | +75.0 | 0.120 | 0.0848 | 0.295 |
| drive_180 | drive | 0 | 1 | 0.311 | -19.1 | +46.9 | 0.183 | 0.0763 | 0.073 |
| drive_225 | drive | 0 | 1 | 0.295 | -11.0 | +89.1 | 0.199 | 0.0874 | 0.043 |
| drive_270 | drive | 0 | 1 | 0.247 | -5.8 | -65.2 | 0.206 | 0.0927 | 0.053 |
| drive_315 | drive | 0 | 1 | 0.228 | +8.8 | -176.6 | 0.202 | 0.1529 | 0.110 |
| curve_left | curve | 0 | 1 | 0.157 | +52.3 | -95.5 | 0.191 | 0.1163 | 0.115 |
| stop_and_go | stop_go | 0 | 1 | 0.162 | +16.2 | -74.5 | 0.237 | 0.1564 | 0.091 |
| combined_yaw_drive | combined | 0 | 1 | 0.217 | +15.2 | +26.7 | 0.195 | 0.1547 | 0.113 |
| emergency_stop_015 | emergency_stop | 0 | 0 | 0.303 | -91.6 | +152.8 | 0.014 | 0.0910 | 0.000 |
| emergency_stop_020 | emergency_stop | 0 | 0 | 0.377 | -163.6 | +154.7 | 0.015 | 0.1223 | 0.439 |

- scenario successes: 1 / 14
