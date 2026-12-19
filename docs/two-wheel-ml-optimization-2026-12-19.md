# Two-wheel ML configuration screening

2026-12-19

## Verdict

The best validated candidate is the round-1 surrogate design 19.  It is a configuration proposal only.  It is not a final design, purchase decision, or print release.

In the T4/MJX smooth continuous-inner-surface holdout, design 19 kept the head attached in both drive directions, traveled 31.3 mm before the stop command, and stopped with mean final speed 0.000823 m/s.  The current configuration detached before the stop command in both matching cases.  This is the strongest simulation evidence in this report because the smooth inner surface is the higher-fidelity contact model.

In the CPU-bead held-out cases, design 19 kept the head attached in all four trials.  It passed both high-rolling-resistance trials under the strict stop criteria.  It remained attached in both hard narrow-contact trials but did not fully meet the strict post-stop path and final-speed thresholds there.

This report supersedes the first candidate-17 screening result.  That result was produced before the mast-cap contact-priority fix, so its low cap-friction values did not affect the actual cap/shell contact friction as intended.

## Proposed configuration

| parameter | current | proposed |
|---|---:|---:|
| operation acceleration limit | 0.060 m/s² | 0.0267 m/s² |
| operation speed limit | 0.055 m/s | 0.0260 m/s |
| operation stabilization torque limit | 0.005 N·m | 0.00777 N·m |
| x tilt-rate damping gain | 0 | 0.0557 m/rad |
| y tilt-rate damping gain | 0 | 0.1882 m/rad |
| wheel contact half-track | 25.0 mm | 29.75 mm |
| tire radial compression | 0 mm | 0.418 mm |
| mast-cap sliding friction | 0.5 | about 0.192 |

Physical interpretation:

- widen the wheel contact half-track by about 4.75 mm if the CAD envelope allows it;
- add about 0.42 mm effective silicone radial preload;
- use a lower-friction cap interface than bare resin at friction 0.5, but do not treat 0.192 as a measured material coefficient;
- use lower operation acceleration and speed limits with nonzero tilt-rate damping in the body controller.

The friction value is a design estimate.  It is not a measured material coefficient.  The wider track and preload need a CAD interference check before any hardware change.

## Method

The search used `scripts/optimize_two_wheel_configuration.py`.

1. Generate 16 space-filling candidates over eight control and contact dimensions.
2. Evaluate every candidate in two adverse CPU-bead environments and both drive directions.
3. Fit a `RandomForestRegressor` surrogate to the mean scalar score.
4. Use the surrogate to choose four refinement candidates.
5. Compare the current and selected designs in contact/seeding conditions not used for surrogate training.

The screen ran 80 CPU-bead trials in 124.7 s.  Training used the nominal contact case and a softer low-traction case.  Held-out evaluation used a hard narrow-contact case, a high-rolling-resistance case, and sensor-noise seeds not used in training.

The scalar score rewards correct-direction displacement close to 30 mm, head retention, low post-stop path, low final speed, low tilt, and low head lateral displacement.  Strict success also requires head retention, evaluable stopping data, correct direction, target error at most 15 mm, final speed at most 0.010 m/s, and post-stop path at most 60 mm.

The screening protocol used a deliberately short 1.5 s drive before the stop command.  It was a comparative stress screen, not the final mission test.  Validation used a 3.5 s drive before the stop command and 5 s of post-stop observation.  The 3.5 s time is an idealized target-arrival proxy in the smooth high-resistance case.  It is not a closed-loop position controller.

## Screening result

| design | mean score, lower is better | head-retained trials | mean target error | mean post-stop path | mean final speed |
|---|---:|---:|---:|---:|---:|
| current | 589.7 | 0/4 | 16.0 mm | 257.3 mm | 0.520 m/s |
| surrogate 19 | 116.5 | 4/4 | 26.7 mm | 35.6 mm | 0.0050 m/s |
| surrogate 16 | 131.0 | 2/4 | 25.2 mm | 35.0 mm | 0.0218 m/s |
| initial 2 | 139.1 | 2/4 | 24.1 mm | 31.4 mm | 0.0300 m/s |

No candidate satisfied every strict success term during the short screening protocol, mainly because 1.5 s is too short to approach the 30 mm target.  Design 19 was still the clearest candidate because it had the lowest mean score and was the only design that retained the head in all four training trials.

A random forest fitted to the initial screening round assigns the largest importance to contact half-track (0.440), then tire radial compression (0.245) and operation acceleration limit (0.193).  This is an inferred sensitivity ranking from 16 initial design points, not a causal measurement.

## Held-out comparison

T4/MJX smooth continuous-inner-surface holdout, high rolling resistance, rolling friction 0.01, wheel friction 0.8, tire half-width 3.5 mm, contact time constant 0.02 s.  The stop command was issued at 13.5 s from simulation start, after 3.5 s of post-startup driving:

| configuration | direction | head at stop | displacement at stop | post-stop path | final speed | strict success |
|---|---|---|---:|---:|---:|---|
| current | forward | detached at 12.625 s | 46.4 mm | n/a | n/a | no |
| current | reverse | detached at 12.605 s | 46.7 mm | n/a | n/a | no |
| proposed | forward | retained | 31.3 mm | 23.3 mm | 0.0008 m/s | yes |
| proposed | reverse | retained | 31.3 mm | 23.1 mm | 0.0008 m/s | yes |

CPU-bead held-out comparison under the same stop timing:

| environment | configuration | direction | head retained | displacement at stop | post-stop path | final speed | strict success |
|---|---|---|---|---:|---:|---:|---|
| hard narrow contact | current | forward | no, detached at 0.545 s | 123.6 mm | n/a | n/a | no |
| hard narrow contact | current | reverse | no, detached at 0.540 s | 6.5 mm | n/a | n/a | no |
| hard narrow contact | proposed | forward | yes | 20.7 mm | 76.1 mm | 0.0181 m/s | no |
| hard narrow contact | proposed | reverse | yes | 19.3 mm | 61.9 mm | 0.0133 m/s | no |
| high rolling resistance | current | forward | no, detached at 12.875 s | 22.8 mm | n/a | n/a | no |
| high rolling resistance | current | reverse | no, detached at 12.325 s | 15.7 mm | n/a | n/a | no |
| high rolling resistance | proposed | forward | yes | 16.0 mm | 14.8 mm | 0.0011 m/s | yes |
| high rolling resistance | proposed | reverse | yes | 22.5 mm | 17.5 mm | 0.0002 m/s | yes |

The hard narrow-contact trials are not strict successes because the shell still wanders after the stop command.  They are still much better than the current configuration because the head remains attached and displacement is in the correct direction.

## Interpretation

The evidence supports three hypotheses:

1. A wider wheel track is the strongest stabilizing lever in the surrogate screen.
2. Tire preload is the second large lever, but 0.418 mm is high enough that CAD interference and wheel deformation need review.
3. Lower acceleration with active tilt-rate damping is more useful than raw speed for keeping the head attached long enough to complete a short mission.

The corrected cap-friction model does not show cap friction as a dominant screening factor.  The 0.192 value should therefore be treated as part of the selected combination, not as an independently proven friction target.

## Remaining validation gates

- Replace the fixed 3.5 s arrival-stop proxy with a closed-loop stop command driven by estimated target arrival.
- Repeat the smooth and CPU-bead comparison with several noise seeds per direction before treating the result as statistically meaningful.
- Measure shell-floor rolling resistance, cap sliding friction, tire compression, and actual wheel contact geometry on the materials.
- CAD-check the 29.75 mm half-track and 0.418 mm compression for wheel, shell, cap, and lower-chassis clearance.
- Improve post-stop settling in the hard narrow-contact regime before treating the configuration as robust.
- Do not order or print parts from this report alone.

## Artifacts and reproduction

Detailed machine-readable artifacts:

- `docs/two-wheel-ml-screen-2026-12-19.json`
- `docs/two-wheel-ml-holdout-2026-12-19.json`
- `docs/two-wheel-ml-smooth-2026-12-19.json`

Screening command:

```bash
.venv/bin/python scripts/optimize_two_wheel_configuration.py \
  --output-dir /tmp/aida-two-wheel-opt-fixed \
  --jobs 4 --initial-candidates 16 --rounds 1 --batch-size 4 \
  --startup-time-s 10 --operation-duration-s 6.5 \
  --drive-before-stop-s 1.5 --target-displacement-mm 30
```

Validation command:

```bash
.venv/bin/python scripts/optimize_two_wheel_configuration.py \
  --output-dir /tmp/aida-validation-fixed-3p5s \
  --skip-screen --validate --smooth-validation \
  --candidates-json /tmp/aida-two-wheel-opt-fixed/two_wheel_ml_screen.json \
  --candidate-design-id 19 --jobs 4 \
  --startup-time-s 10 --operation-duration-s 8.5 \
  --drive-before-stop-s 3.5 --target-displacement-mm 30
```
