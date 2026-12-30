# Evaluation fix and re-score: emergency-stop goal frame (2026-12-30)

Branch `aida/20261230-mjx-rl-run20`, local CPU only (JAX CPU, seed 0). Follows `docs/rl-stop-error-floor-analysis-2026-12-30.md`. No training. `firmware/body/rl_policy/aida_policy.hpp` is unchanged.

## Fix

- **Bug.** `initialize_emergency_speed()` in `simulation/rl/evaluate.py` reset the shell, chassis and head orientation to yaw 0, but left `state.initial_yaw` at the random yaw drawn by `env.reset()`. `_world_goal()` places the odometry-frame goal in the world with `initial_yaw`, so the two emergency-stop scenarios measured stop and heading error against a goal rotated by the stale yaw (about 0.300 m / −87° and 0.378 m / −157° for every policy).
- **Root fix.** After the orientation reset, `initialize_emergency_speed()` now sets `initial_yaw` to the chassis yaw of the new pose, and recomputes `prev_dist` (the progress-reward reference) against the goal in that frame. The metrics themselves are not patched.
- **Regression test.** `tests/test_mjx_rl_evaluation.py::test_emergency_stop_init_keeps_goal_frame_aligned_with_chassis` (both e-stop scenarios, seed chosen so the reset yaw is far from 0) checks that `initial_yaw` equals the chassis yaw, that the world goal lies straight ahead of the chassis, and that a perfectly stopped, aligned robot has about 0° heading error.

## New suite fields

`run_suite` and `run_head_mass_suite` now also report, per case:

- `non_emergency_mean_stop_position_error_m`, `non_emergency_mean_abs_heading_error_deg`: means over the 12 non-emergency-stop scenarios.
- `non_emergency_success_count` (of `non_emergency_scenario_count`) and `non_emergency_scenario_success` (per scenario).
- `non_emergency_worst_stop_position_error_m` and `non_emergency_worst_stop_scenario`.

The emergency-stop scenarios stay in the suite for detachment, braking distance and margin. The old all-14-scenario fields (`mean_stop_position_error_m`, `mean_abs_heading_error_deg`, `success_count`) are kept for continuity; `legacy_all_scenario_metric_note` labels them as legacy and points to the `non_emergency_*` fields.

**Gate.** `gate_report`, `suite_score` and `beats_run16` in `simulation/rl/run20.py` now use the 12-scenario stop and heading means. Detachment checks are unchanged (0/14 and e-stop 0/2). A suite without the new fields raises an error instead of falling back to the legacy means. `scripts/eval_run_on_v4.py` compares the 12-scenario means, success counts and worst scenario, lists the legacy 14-scenario means in a separate table, and no longer reuses a stored Run #16 baseline that lacks the new fields. The stored baseline `simulation/rl/baselines/run16_head_mass_suite_v4_cpu_seed0.json` was replaced by this re-score.

## Re-score: Run #16 (fixed evaluator, CPU, seed 0)

Policy: `simulation/rl/baselines/run16_aida_policy.hpp` (sha256 b9f85607…, identical to the firmware policy). Command: `scripts/eval_run_on_v4.py run16 --refresh-baseline`.

| Head | Detached | E-stop detached | E-stop min margin | Stop, fixed 14 | Heading, fixed 14 | Stop, 12 non-e-stop | Heading, 12 non-e-stop | Success, 12 non-e-stop | Worst stop (scenario) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 46.16 g | 0/14 | 0/2 | 0.2632 | 0.1815 m | 20.22° | 0.1726 m | 23.46° | 1/12 | 0.2954 m (drive_180) |
| 56.17 g | 0/14 | 0/2 | 0.1432 | 0.1812 m | 19.92° | 0.1728 m | 23.09° | 1/12 | 0.2906 m (drive_180) |
| 58.77 g | 0/14 | 0/2 | 0.1025 | 0.1785 m | 17.18° | 0.1698 m | 19.87° | 1/12 | 0.2861 m (drive_180) |
| 59.67 g | 0/14 | 0/2 | 0.0819 | 0.1800 m | 17.75° | 0.1716 m | 20.54° | 1/12 | 0.2887 m (drive_180) |
| 60.00 g | 0/14 | 0/2 | 0.0785 | 0.1791 m | 17.82° | 0.1706 m | 20.62° | 1/12 | 0.2853 m (drive_180) |
| 64.00 g | 0/14 | 0/2 | 0.0121 | 0.1789 m | 18.64° | 0.1707 m | 21.55° | 1/12 | 0.2915 m (drive_180) |

- The only successful scenario at every mass is `stationary_yaw_pan`. The legacy `success_count` is also 1 at every mass.
- After the fix the e-stop scenarios read stop 0.243–0.248 m / heading −1.5° to −0.6° (`emergency_stop_015`) and stop 0.215–0.222 m / heading −0.1° to +1.8° (`emergency_stop_020`). Before the fix they read about 0.300 m / −87° and 0.378 m / −157°.
- Detachment counts, e-stop detachment margins and max head lateral offset are identical to the stored pre-fix baseline at all 6 masses, so the fix changes only the goal-frame measurement.
- The 12-scenario means match the pre-fix analysis (for example 0.1716 m / 20.54° at 59.67 g).

### Run #20 actor00300 and Run #18

- **Run #20 `actor00300`:** the checkpoint is a Devin session artifact and is not committed; no exported header or npz is in the repository or on the box. It was not re-run. Its committed per-scenario result at 59.67 g (`docs/rl-cloud-report-2026-12-30-run20/evaluation.json`, old evaluator) gives, over the 12 non-e-stop scenarios, which the bug did not affect: stop 0.1714 m, heading 19.70°, success 1/12 (`stationary_yaw_pan`), worst 0.2833 m (drive_180), detached 0/14. This is derived from committed data, not a re-run. The other 5 masses have no committed per-scenario data.
- **Run #18:** no exported policy is committed (the firmware header on its branch is the Run #16 policy). Its committed per-scenario result at 58.77 g gives, over the 12 non-e-stop scenarios: stop 0.2728 m, heading 38.90°, success 1/12, worst 0.4239 m (drive_090), detached 0/14. Derived, not a re-run.

## Gate under the corrected metric

Run #20 gate: 0/14 detached and 0/2 e-stop detached at 56.17, 58.77, 59.67, 60 and 64 g; 12-scenario stop ≤ 0.18 m and heading ≤ 30° at 58.77 and 59.67 g; no worse than Run #16 at any shared mass.

- **Run #16 vs itself: pass.** 58.77 g: 0.1698 m / 19.87°. 59.67 g: 0.1716 m / 20.54°. All detachment checks pass.
- **Run #20 actor00300: not fully decidable without the policy.** At 59.67 g its derived 12-scenario values (0.1714 m / 19.70°) are within the limits and within tolerance of Run #16 (0.1716 m / 20.54°). The 58.77 g values and the other masses cannot be recomputed without the checkpoint.
- Caveat: the mean hides the rear-goal drives. The worst 12-scenario stop error for Run #16 is 0.285–0.295 m (drive_180), and only 1 of 12 scenarios succeeds.

## Tests

`pytest tests --junitxml=…`: 500 tests, 0 failures, 0 errors, 2 skipped. This includes 3 new tests (2 e-stop frame regression cases and 1 accuracy-metric test) and 1 new test that the gate rejects suites without the corrected fields. The Run #20 gate tests and the v4 comparison test were updated for the corrected metric.
