# Why the RL stop error sits at ~0.195 m and the heading error at ~35° (2026-12-30)

Scope: local CPU investigation on branch `aida/20261230-mjx-rl-run20` (def824a). No training, no cloud.
Policies: the Run #16 firmware actor (`simulation/rl/warmstart/run16_aida_policy.hpp`). The Run #20 `actor00300` checkpoint is not in the repo ("attached as a Devin session artifact and is not committed"), but its committed per-scenario results are almost the same as Run #16's (table below), so Run #16 stands in for it.
Scripts and logs: `/workspace/aida-stopfloor/` on the box (`yawcheck.py`, `traj.py`, `traj2.py`, `estop.py`, `traj_long.json`, `traj_act.json`). They are not committed.

## Conclusion

1. **Main cause: a bug in how the two emergency-stop scenarios are measured.** `initialize_emergency_speed()` (`simulation/rl/evaluate.py`) resets the shell, chassis and head orientation to identity (yaw 0), but leaves `state.initial_yaw` at the random yaw drawn by `env.reset()`. `_world_goal()` turns the goal from the odometry frame into the world frame with `initial_yaw`, and the heading error is `wrap(initial_yaw + goal_yaw - robot_yaw)`. So in these two scenarios the goal is rotated away from the direction the robot actually drives, and the heading error is offset by the stale `initial_yaw`.
   - The result is almost the same for every policy and every head mass: stop error ≈ 0.300 m (`emergency_stop_015`) and ≈ 0.378 m (`emergency_stop_020`), heading ≈ −87° and ≈ −157°.
   - These two scenarios are included in `mean_stop_position_error_m` and `mean_abs_heading_error_deg`, and the Run #20 firmware gate uses those means. They add a fixed offset of about **+0.024 m** to the stop mean and about **+17.5°** to the heading mean.
   - The emergency-stop scenarios were added in 56d4709 (2026-12-25 10:03 JST).
2. **Second cause, in the policy itself: Run #16 drives slowly and does not approach goals behind it.** Its cruise speed is ~0.043 m/s, against a 0.15–0.20 m/s band. In the 4.0 s episode (400 steps × 0.01 s) it covers only 0.09–0.20 m of path. Goals 135–225° behind it are still 0.24–0.29 m away at 4 s, and giving it 8 s does not fix that (drive_135 and drive_180 drift farther away). So the remaining error is not only a timeout floor.

## Evidence 1: per-scenario results (committed evaluation.json files)

| Scenario | Run #16 (orig, 56 g) stop / hdg | Run #16 v4 re-eval (58.77 g) | Run #20 actor00300 (59.67 g) | Run #18 (58.77 g) | Run #19 seed 0 (58.77 g) |
| --- | --- | --- | --- | --- | --- |
| stationary_yaw_pan | 0.009 / 2.9° | 0.007 / 4.2° | 0.007 / 5.4° | 0.035 / 56.5° | 0.137 / 110.0° |
| drive_000 | 0.153 / 20.9° | 0.140 / 1.8° | 0.144 / −6.0° | 0.225 / 25.3° | 0.304 / −67.7° |
| drive_045 | 0.123 / 15.2° | 0.122 / 16.1° | 0.121 / 11.3° | 0.285 / 45.9° | 0.168 / −32.7° |
| drive_090 | 0.164 / 35.1° | 0.168 / 32.6° | 0.166 / 30.2° | 0.424 / 8.4° | 0.086 / −10.3° |
| drive_135 | 0.249 / 63.7° | 0.245 / 65.7° | 0.245 / 63.9° | 0.394 / 42.0° | 0.384 / −80.2° |
| drive_180 | 0.279 / 52.9° | 0.283 / 45.9° | 0.283 / 48.1° | 0.303 / 43.5° | 0.358 / −48.0° |
| drive_225 | 0.238 / −31.9° | 0.241 / −28.8° | 0.238 / −29.5° | 0.254 / −14.9° | 0.264 / −27.6° |
| drive_270 | 0.184 / −7.8° | 0.183 / −11.8° | 0.186 / −11.8° | 0.211 / −0.7° | 0.034 / 28.9° |
| drive_315 | 0.158 / 9.2° | 0.156 / 4.6° | 0.155 / 4.0° | 0.302 / −84.0° | 0.333 / −91.5° |
| curve_left | 0.161 / 1.7° | 0.170 / −3.2° | 0.175 / −5.3° | 0.327 / −74.0° | 0.308 / −75.0° |
| stop_and_go | 0.186 / 21.4° | 0.175 / −6.3° | 0.179 / 5.5° | 0.250 / 21.9° | 0.334 / −69.7° |
| combined_yaw_drive | 0.155 / −21.3° | 0.148 / −19.9° | 0.155 / −15.4° | 0.261 / −49.7° | 0.086 / −6.6° |
| emergency_stop_015 | **0.300 / −87.7°** | **0.300 / −87.6°** | **0.300 / −87.5°** | **0.304 / −86.0°** | **0.300 / −87.6°** |
| emergency_stop_020 | **0.377 / −157.6°** | **0.378 / −157.2°** | **0.378 / −157.0°** | **0.380 / −157.8°** | **0.377 / −157.2°** |

Every non-emergency scenario runs the full 400 steps. The emergency scenarios end when the speed drops below 0.018 m/s (57–65 steps).

### Means with and without the two emergency-stop scenarios

| Policy | Stop, all 14 | Stop, 12 without e-stop | Heading, all 14 | Heading, 12 without e-stop |
| --- | ---: | ---: | ---: | ---: |
| Run #16 (orig, 56 g) | 0.1954 m | 0.1716 m | 37.80° | 23.66° |
| Run #16 v4 re-eval (58.77 g) | 0.1939 m | 0.1698 m | 34.71° | 20.09° |
| Run #20 actor00300 (59.67 g) | 0.1953 m | 0.1714 m | 34.35° | 19.70° |
| Run #18 | 0.2826 m | 0.2728 m | 50.76° | 38.90° |
| Run #19 seed 0 | 0.2480 m | 0.2329 m | 63.79° | 54.02° |

Run #16 across head masses (local v4 suite `/workspace/aida-v4-rl-sync-eval/run16_suite`, which differs from the committed re-eval by ≤0.001 m):

| Head | All 14: stop / heading | 12 without e-stop: stop / heading | e-stop stop / heading |
| --- | --- | --- | --- |
| 46.16 g | 0.1961 / 37.71° | 0.1726 / 23.46° | 0.2999, 0.3731 / −88.1°, −158.3° |
| 56.17 g | 0.1964 / 37.31° | 0.1728 / 23.09° | 0.2997, 0.3765 / −87.7°, −157.5° |
| 58.77 g | 0.1939 / 34.52° | 0.1698 / 19.87° | 0.2997, 0.3776 / −87.6°, −157.2° |
| 59.67 g | 0.1955 / 35.07° | 0.1716 / 20.54° | 0.2996, 0.3780 / −87.5°, −157.0° |
| 60.00 g | 0.1946 / 35.14° | 0.1706 / 20.62° | 0.2996, 0.3781 / −87.5°, −157.0° |
| 64.00 g | 0.1948 / 35.87° | 0.1707 / 21.55° | 0.2995, 0.3798 / −87.2°, −156.4° |

The e-stop values barely change with head mass, which is why the all-scenario mean looks constant across masses.

## Evidence 2: the frame mismatch, reproduced locally (Run #16 actor, seed 0)

| Scenario | `initial_yaw` after reset | Actual chassis yaw after `initialize_emergency_speed` | Reported heading at end | Physical heading error | Reported stop error | Predicted from rotated goal | If the goal were straight ahead |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| emergency_stop_015 | −86.6° | 0.0° (end 0.3°) | −86.9° | −0.3° | 0.3024 m | 0.3023 m | 0.30 − 0.0592 = 0.2408 m |
| emergency_stop_020 | −158.2° | 0.0° (end 0.3°) | −158.5° | −0.3° | 0.3777 m | 0.3777 m | 0.30 − 0.0823 = 0.2177 m |

The prediction puts the goal at `R(initial_yaw)·(0.30, 0)` and measures from the final position. For 015 the goal ends up at world (0.018, −0.300), almost sideways from the robot, which drives along +x. My reproduction forced both wheel actions to 0. The committed evaluation keeps the policy's servo action, which explains the small differences (0.2996 / −87.5°).
In the other 12 scenarios, `initial_yaw` equals the actual chassis yaw, so they are measured correctly.

## Evidence 3: goal distance vs distance covered in 4 s (Run #16, local, default model)

| Scenario | Goal distance | Distance to goal at 4 s | Path length in 4 s | Speed at 4 s | Distance to goal at 8 s | Minimum distance within 8 s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| stationary_yaw_pan | 0.000 | 0.007 | 0.025 | 0.004 | 0.018 | — |
| drive_000 | 0.300 | 0.142 | 0.170 | 0.021 | 0.101 | 0.101 |
| drive_045 | 0.300 | 0.121 | 0.196 | 0.019 | 0.070 | 0.070 |
| drive_090 | 0.300 | 0.165 | 0.200 | 0.015 | 0.145 | 0.143 |
| drive_135 | 0.300 | 0.247 | 0.189 | 0.045 | 0.272 | 0.244 |
| drive_180 | 0.300 | 0.289 | 0.131 | 0.051 | 0.326 | 0.285 |
| drive_225 | 0.300 | 0.240 | 0.092 | 0.020 | 0.190 | 0.190 |
| drive_270 | 0.300 | 0.185 | 0.133 | 0.033 | 0.104 | 0.104 |
| drive_315 | 0.300 | 0.154 | 0.166 | 0.036 | 0.077 | 0.077 |
| curve_left | 0.284 (goal moves at 2 s) | 0.172 | 0.166 | 0.026 | 0.071 | 0.071 |
| stop_and_go | 0.320 (goal moves twice) | 0.184 | 0.204 | 0.056 | 0.123 | 0.038 |
| combined_yaw_drive | 0.300 | 0.153 | 0.204 | 0.019 | 0.114 | 0.114 |

- At 0.15 m/s the robot would cover 0.60 m in 4 s, so every goal is reachable within the time limit. The motor limit is 14 rad/s × 0.016 m wheel radius = 0.224 m/s at the wheel surface.
- Run #16's actual peak speeds are 0.038–0.122 m/s. In the first 2 s its mean smoothed forward command is 0.07–0.30 of full scale, which is 0.016–0.067 m/s at the wheel surface. The actual speed matches that command (ratio ≈ 1.0), so the robot is slow because the policy commands a low speed, not because of a motor or physics limit.
- Timeout is only part of the story. With 8 s, the forward and sideways drives close to 0.07–0.10 m, but none reaches the 0.02 m success radius. drive_135 and drive_180 get worse (0.247 → 0.272 m, 0.289 → 0.326 m). In drive_180 the robot turns from −180° to about 50–100° heading error and never faces the goal.
- At 4 s, 10 of the 11 moving scenarios still have a final speed above the 0.018 m/s stop tolerance (Run #20 evaluation.json).

## Reward, limits and heading definition

- Success means distance < 0.02 m, heading error < 10°, speed < 0.018 m/s, yaw rate < 0.35 rad/s, and not detached. `terminate_on_success=False`, so the episode always runs to 400 steps and the "stop error" is the distance at the final step.
- Near the goal, `near_goal_speed_penalty` (weight 1.8) penalizes speed inside 0.20 m whatever the direction. `goal_stop_hold` (6.5) pays only inside 0.10 m at speed < 0.03 m/s, and `goal_hold` (2.0) pays only inside 0.06 m. A policy that stops 0.10–0.20 m short is therefore not pushed hard to close the last gap. This is a plausible contributor, but I did not test it by changing the reward.
- Wheel actions are clipped to ±1 and rate-limited to 30 rad/s² (0.0214 of full scale per step). Run #16's raw actions are large (mean |a| 0.74–0.85, about half the samples above 0.9) and often of opposite sign on the two wheels. The smoothed command stays small, as above.
- Safety: in the local Run #16 runs the maximum head lateral offset was 6.15 mm in the drives, against a capture limit of 20.6 mm. The e-stop detachment margin was 0.265 (0.15 m/s entry) and 0.081 (0.20 m/s entry) in the Run #20 evaluation. Nothing shows that the detachment margin forces the ~0.043 m/s cruise. Earlier runs did cruise faster: Run #11 at 0.129 m/s and Run #12 at 0.135 m/s, but with 5 and 4 detachments.
- Heading error is the chassis yaw relative to the goal yaw, measured at the final step. It is not the direction of travel. Apart from the e-stop bug, there is no built-in floor: without the e-stop scenarios the mean is 19.7–23.7° for Run #16 and Run #20. The large values come from the rear-goal drives (drive_135 63.9°, drive_180 48.1°).

## Are 0.18 m / 30° achievable?

- **With the current metric (all 14 scenarios):** the 12 non-e-stop scenarios would need a mean stop error ≤ 0.1535 m and a mean heading error ≤ 14.62° to bring the 14-scenario means to 0.18 m and 30°. Run #16 and Run #20 are at 0.171 m and 19.7°.
- **If the e-stop scenarios are left out of the accuracy means:** Run #16 and Run #20 actor00300 already meet both targets (0.171 m ≤ 0.18 m, 19.7° ≤ 30°).
- **If only the frame bug is fixed and the e-stops stay in the mean:** the e-stop stop errors would become about 0.244 m and 0.217 m (0.30 minus the braking distance), and the 14-scenario stop mean would be about 0.180 m. The heading mean would be about 16.9°, assuming the e-stop heading is about 0.3°. The stop mean would then sit right at the limit. These are arithmetic estimates, not a re-run with the fix.
- Physically, reaching the goals within 4 s at 0.15–0.20 m/s is possible in terms of distance and motor speed. Whether it is safe at the higher speed is not shown here. The e-stop margin at 0.20 m/s entry is positive but small (0.081).

## Proposal for Run #21 (minimal)

1. **Fix the evaluation before any new training.**
   - In `initialize_emergency_speed`, also set `initial_yaw` (and the odometry origin) to the post-reset orientation, or apply the yaw reset inside `reset`. Add a test that checks `initial_yaw` equals the chassis yaw after the e-stop init.
   - Report the accuracy means (stop, heading) over the 12 non-e-stop scenarios. Keep the e-stop scenarios for what they test: detachment, braking distance and margin.
   - Re-score the existing Run #16, #18, #19 and #20 suites with the fixed metric. This costs only CPU evaluation.
   - Expected effect: the constant ~0.195 m / ~35° floor goes away. Run #16 and Run #20 would read about 0.171 m and 20–24°.
2. **Then decide on the gate.** If the owner accepts the 12-scenario means, Run #16 already passes 0.18 m / 30°. If the gate should measure arrival, add a per-scenario success count or a worst-scenario limit, because the mean hides drive_135, drive_180 and drive_225 (0.24–0.29 m).
3. **Only if the policy itself must improve** (rear goals, success count): target the rear-goal drives, for example with more training episodes whose goal is behind the robot, and reward turning to face the goal before driving. Consider weakening `near_goal_speed_penalty` inside 0.10–0.20 m. Keep the Run #20 KL anchor and detachment checks. Do not loosen the magnet safety limits without evidence.
