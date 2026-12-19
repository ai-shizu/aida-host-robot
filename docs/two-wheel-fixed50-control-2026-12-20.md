# Fixed-50 mm two-wheel control re-search

2026-12-20

## Verdict

Use the original candidate-19 control settings on the current 50 mm mechanism for the first real-machine control trial.  The fixed-50 mm re-search found a new training winner, fixed50-19, but it did not validate better than candidate-19 control-only in the unused contact cases.

This is a control recommendation only.  It is not a mechanism, CAD, purchase, or print change.  The mechanism stays at contact half-track 25.0 mm, zero tire radial compression, and cap friction 0.5.

Neither control setting achieves exact 30 mm target placement.  The best smooth-case result still has about 19.6 mm mean final planar error because the shell settles after the fixed-time stop command.  A closed-loop arrival trigger is still required for accurate target stopping.

## Recommended control settings

| parameter | current | candidate-19 control-only, recommended | fixed50-19, re-search winner but not recommended |
|---|---:|---:|---:|
| operation acceleration limit | 0.060 m/s² | 0.0267 m/s² | 0.0523 m/s² |
| operation speed limit | 0.055 m/s | 0.0260 m/s | 0.0278 m/s |
| operation stabilization torque limit | 0.005 N·m | 0.00777 N·m | 0.00681 N·m |
| x tilt-rate damping gain | 0 | 0.0557 m/rad | 0.0303 m/rad |
| y tilt-rate damping gain | 0 | 0.1882 m/rad | 0.1900 m/rad |
| wheel contact half-track | 25.0 mm | 25.0 mm | 25.0 mm |
| tire radial compression | 0 mm | 0 mm | 0 mm |
| mast-cap sliding friction | 0.5 | 0.5 | 0.5 |

## Method

The re-search fixed the three mechanism dimensions to current values and searched only the five control dimensions.  The scalar objective used final planar distance to the 30 mm target instead of stopping-distance error alone.  For detached trials, final planar error was capped before scoring so uncontrolled shell motion could not look accurate by chance.  Detach time also shaped the score so later detachment scored better than immediate loss.

The search seeded candidate-19 control-only as a reference, evaluated 20 designs in 80 CPU-bead trials, and ran two random-forest surrogate refinement rounds in 140.4 s.  Training used nominal contact and soft low-traction CPU-bead cases.  Validation used contact conditions and noise seeds not used in training.

fixed50-19 won the training screen with mean score 588.6 against 618.9 for seeded candidate-19 control-only.  It retained the head in both nominal-contact training directions.  That training advantage did not hold up as a target-error advantage in validation, so the training score is not the recommendation basis.

## Held-out comparison

Values are forward/reverse pairs.  Final planar error is distance from the final shell position to the 30 mm target point.  Path curvature itself is not penalized.  `drive head` means the head stayed attached until the stop command.  Detached CPU hard narrow-contact rows are not controlled stopping evidence.  Strict success is the legacy stop-command criterion and does not include final planar error, so a strict-success row can still miss the final target point badly.

T4/MJX smooth continuous-inner-surface validation:

| environment | control | drive head, fwd/rev | displacement at stop, fwd/rev | post-stop path, fwd/rev | final planar error, fwd/rev | strict success |
|---|---|---|---:|---:|---:|---:|
| high rolling resistance | fixed50-19 | yes / yes | 33.6 / 33.6 mm | 26.8 / 26.8 mm | 20.2 / 20.1 mm | 2/2 |
| high rolling resistance | candidate-19 control-only | yes / yes | 27.9 / 27.8 mm | 22.1 / 22.3 mm | 19.6 / 19.7 mm | 2/2 |
| hard narrow contact | fixed50-19 | yes / yes | 22.7 / 30.5 mm | 74.7 / 100.3 mm | 47.1 / 48.2 mm | 0/2 |
| hard narrow contact | candidate-19 control-only | yes / yes | 26.4 / 15.3 mm | 47.4 / 48.7 mm | 39.1 / 50.8 mm | 2/2 |

CPU-bead validation under the same stop timing:

| environment | control | drive head, fwd/rev | displacement at stop, fwd/rev | post-stop path, fwd/rev | final planar error, fwd/rev | strict success |
|---|---|---|---:|---:|---:|---:|
| high rolling resistance | fixed50-19 | yes / yes | 24.7 / 25.9 mm | 36.5 / 40.1 mm | 38.2 / 41.7 mm | 2/2 |
| high rolling resistance | candidate-19 control-only | yes / yes | 25.9 / 18.4 mm | 43.7 / 32.1 mm | 33.8 / 39.2 mm | 1/2 |
| hard narrow contact | fixed50-19 | no / no, detached at 0.540 s | invalid | invalid | invalid | 0/2 |
| hard narrow contact | candidate-19 control-only | no / no, detached at 0.535 s | invalid | invalid | invalid | 0/2 |

## Interpretation

1. Candidate-19 control-only is the better first real-machine trial.  Its mean final planar error is lower in every valid smooth and CPU comparison, although the margin is only 0.5–3.5 mm.  The clearer separation is smooth hard narrow stopping behavior, where candidate-19 control-only passes both strict trials and has 47–49 mm post-stop path against 75–100 mm for fixed50-19.
2. fixed50-19 is not useless evidence.  It is more consistent in CPU-bead high rolling resistance, but its final planar error is worse there and its smooth hard narrow settling is much worse.  The smooth continuous-inner-surface model is the higher-fidelity check.
3. No control-only setting is robust across every simulated contact model.  Both controls detach at about 0.54 s in the CPU-bead hard narrow-contact case before driving starts.  This is a stress-case limitation, not proof that the real smooth shell must fail.
4. Final planar error remains large in every successful case.  The control parameters can keep the head and reach the target neighborhood, but the fixed-time open-loop stop does not place the shell accurately at 30 mm.
5. The training winner losing validation is the central result.  It means the surrogate screen is useful for generating candidates, but candidate selection must use unused contact cases.

## Remaining validation gates

- Replace the fixed 3.5 s arrival-stop proxy with a closed-loop stop command driven by measured or estimated target arrival.  Existing encoders plus IMU are dead reckoning and are slip-sensitive.
- Repeat the smooth validation with several sensor-noise seeds per direction.  These results are one seed per direction.
- Measure shell-floor rolling resistance, wheel/shell contact geometry, cap sliding friction, and slip on the real machine.
- If real-machine contact behaves like the CPU-bead hard narrow case, the current 50 mm mechanism has no validated control-only fix in this search.
- Do not change the mechanism, order parts, or print parts from this report.

## Artifacts and reproduction

Detailed machine-readable artifacts:

- `docs/two-wheel-fixed50-control-screen-2026-12-20.json`
- `docs/two-wheel-fixed50-control-holdout-2026-12-20.json`
- `docs/two-wheel-fixed50-control-smooth-high-rolling-2026-12-20.json`
- `docs/two-wheel-fixed50-control-smooth-hard-narrow-2026-12-20.json`

Each validation artifact contains both fixed50-19 and the independently referenced candidate-19 control-only rows.  `docs/two-wheel-ml-smooth-2026-12-19.json` and `docs/two-wheel-ml-smooth-hard-narrow-2026-12-19.json` retain the earlier full-mechanism comparison.

Screening command:

```bash
.venv/bin/python scripts/optimize_two_wheel_configuration.py \
  --output-dir /tmp/aida-fixed50-opt2 \
  --initial-candidates 12 --rounds 2 --batch-size 4 \
  --surrogate-pool-size 2048 --random-seed 20261220 --jobs 4 \
  --fixed-current-mechanism --use-final-position-objective \
  --seed-candidates-json docs/two-wheel-ml-screen-2026-12-19.json \
  --seed-design-id 19 \
  --startup-time-s 10 --operation-duration-s 8.5 \
  --drive-before-stop-s 3.5 --target-displacement-mm 30
```

The validation commands use the same timing and add `--skip-screen`, `--validate` or `--smooth-validation`, `--skip-baseline-validation`, `--candidate-design-id 19`, the fixed50 screening JSON as `--candidates-json`, plus `--control-only-validation --control-only-candidates-json docs/two-wheel-ml-screen-2026-12-19.json --control-only-design-id 19` so `control_only` means original candidate-19 control rather than fixed50-19 control.
