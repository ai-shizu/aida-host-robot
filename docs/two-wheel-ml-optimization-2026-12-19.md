# Two-wheel ML configuration screening

2026-12-19

> 2026-12-20 constraint update: the integrated-CAD review rules out the 59.5 mm contact spacing in the original candidate-19 mechanism.  With the current 1.0 mm electronics-carrier clearance preserved, 50 mm is the effective upper bound.  Use `docs/two-wheel-fixed50-control-2026-12-20.md` for the practical fixed-50 mm control recommendation.  This document remains the record of the unconstrained mechanism-plus-control search and ablation.

## Verdict

The best validated candidate is the round-1 surrogate design 19.  It is a configuration proposal only.  It is not a final design, purchase decision, or print release.

In the T4/MJX smooth continuous-inner-surface high-rolling-resistance holdout, design 19 kept the head attached in both drive directions, traveled 31.3 mm before the stop command, and stopped with mean final speed 0.000823 m/s.  The current configuration detached before the stop command in both matching cases.  Final planar error from the 30 mm target was 15.9–16.3 mm because the shell settled backward after the stop command, so this is evidence for head-retained arrival in the target neighborhood, not exact target placement.

In the CPU-bead held-out cases, design 19 kept the head attached in all four trials.  It passed both high-rolling-resistance trials under the strict stop criteria.  It remained attached in both hard narrow-contact trials but did not meet the strict post-stop path and final-speed thresholds there.

The control-only ablation changes the interpretation: candidate-19 control on the current 50 mm track/contact setup also passed both smooth high-rolling trials.  The mechanism change is therefore not proven necessary for that easier smooth case.  It is supported as robustness margin because the same control-only configuration detached almost immediately in the hard narrow-contact CPU-bead case, while full design 19 stayed attached.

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

The ablation report uses three separate measurements.  Drive-phase head retention means the head did not detach before the stop command.  Post-stop path is shell path length after the stop command while the head remains attached.  Final position error is the planar distance from the final shell position to the 30 mm target point; path curvature itself is not penalized.  Final directed displacement is also listed so undershoot or reversal along the command axis is visible.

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

## Held-out comparison and control-only ablation

The control-only configuration keeps the current 50 mm total track (`contact_half_track_m` 25 mm), zero tire radial compression, and cap friction 0.5, while copying the candidate-19 operation acceleration, speed, torque, and tilt-rate damping settings.  It isolates the effect of candidate-19 control from the wider track, tire preload, and cap-interface change.

Values below are forward/reverse pairs.  `drive head` means the head stayed attached until the stop command.  Final planar error is distance from the final point to the target point, independent of how curved the path was.  Values marked `*` are reference values only because the head detached before the stop command; they are not controlled stopping performance.

T4/MJX smooth continuous-inner-surface holdout.  The stop command was issued at 13.5 s from simulation start, after 3.5 s of post-startup driving:

| environment | configuration | drive head, fwd/rev | displacement at stop, fwd/rev | post-stop path, fwd/rev | final directed displacement, fwd/rev | final planar error, fwd/rev |
|---|---|---|---:|---:|---:|---:|
| high rolling resistance | current | no / no | 46.4 / 46.7 mm | n/a | 43.3* / 43.4* mm | 13.4* / 13.7* mm |
| high rolling resistance | proposed | yes / yes | 31.3 / 31.3 mm | 23.3 / 23.1 mm | 13.7 / 14.1 mm | 16.3 / 15.9 mm |
| high rolling resistance | control-only | yes / yes | 27.9 / 27.8 mm | 22.1 / 22.3 mm | 10.4 / 10.3 mm | 19.6 / 19.7 mm |
| hard narrow contact | current | no / no | 47.5 / 63.6 mm | n/a | -27.5* / 8.5* mm | 61.4* / 21.8* mm |
| hard narrow contact | proposed | yes / yes | 25.8 / 25.7 mm | 46.9 / 45.1 mm | 10.9 / 11.1 mm | 19.2 / 18.9 mm |
| hard narrow contact | control-only | yes / yes | 26.4 / 15.3 mm | 47.4 / 48.7 mm | -8.0 / -20.8 mm | 39.1 / 50.8 mm |

CPU-bead held-out comparison under the same stop timing:

| environment | configuration | drive head, fwd/rev | displacement at stop, fwd/rev | post-stop path, fwd/rev | final directed displacement, fwd/rev | final planar error, fwd/rev |
|---|---|---|---:|---:|---:|---:|
| high rolling resistance | current | no / no | 22.8 / 15.7 mm | n/a | 16.8* / 2.5* mm | 14.8* / 27.9* mm |
| high rolling resistance | proposed | yes / yes | 16.0 / 22.5 mm | 14.8 / 17.5 mm | 3.2 / 8.7 mm | 26.8 / 21.3 mm |
| high rolling resistance | control-only | yes / yes | 25.9 / 18.4 mm | 43.7 / 32.1 mm | -3.7 / -8.2 mm | 33.8 / 39.2 mm |
| hard narrow contact | current | no / no | 123.6 / 6.5 mm | n/a | 118.1* / -2.1* mm | 91.3* / 32.7* mm |
| hard narrow contact | proposed | yes / yes | 20.7 / 19.3 mm | 76.1 / 61.9 mm | -10.4 / -10.1 mm | 40.9 / 40.1 mm |
| hard narrow contact | control-only | no / no | 4.1 / 47.2 mm | n/a | -23.7* / 32.6* mm | 53.7* / 6.4* mm |

The detached baseline sometimes has a small final planar error, especially in the smooth high-rolling case.  That is not evidence of usable target arrival because the shell continued moving after the head detached.  It only shows why final position error must be interpreted together with drive-phase head retention.

## Interpretation

The ablation gives a narrower answer than the original screen:

1. Candidate-19 control is the main reason basic head-retained stopping works in the smooth high-rolling case.  Control-only passed both directions without any mechanism change and had nearly the same post-stop path as full design 19.
2. The mechanism change is not proven necessary for that easier smooth case.  Its benefit there is only about 3.4–3.8 mm of final planar error reduction.
3. The mechanism change is justified as robustness margin.  In smooth hard narrow contact, full design 19 finished 19 mm from the target while control-only finished 39–51 mm away because it reversed after the stop command.  In CPU-bead hard narrow contact, control-only detached before driving while full design 19 stayed attached.
4. Even full design 19 does not achieve exact target placement.  Its final planar error is about 16–19 mm against a 30 mm target in the smooth cases because the shell settles backward after the fixed-time stop command.

The practical implication is that a control-first real-machine trial is the cheapest next step.  The wider track, preload, and cap-interface change are supported when hard narrow contact is credible or when the real machine shows unstable post-stop settling; they are not yet proven necessary merely to keep the head in the easier smooth high-rolling regime.

The corrected cap-friction model does not show cap friction as a dominant screening factor.  The 0.192 value should therefore be treated as part of the selected combination, not as an independently proven friction target.

## Remaining validation gates

- Replace the fixed 3.5 s arrival-stop proxy with a closed-loop stop command driven by estimated target arrival.  Existing encoders plus IMU provide dead-reckoning rather than strict arrival detection because wheel slip and shell/contact compliance decorrelate wheel rotation from shell displacement; calibrate them on the real machine or use external position measurement when exact arrival matters.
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
- `docs/two-wheel-ml-smooth-hard-narrow-2026-12-19.json`

Screening command:

```bash
.venv/bin/python scripts/optimize_two_wheel_configuration.py \
  --output-dir /tmp/aida-two-wheel-opt-fixed \
  --jobs 4 --initial-candidates 16 --rounds 1 --batch-size 4 \
  --startup-time-s 10 --operation-duration-s 6.5 \
  --drive-before-stop-s 1.5 --target-displacement-mm 30
```

Control-only validation commands:

```bash
.venv/bin/python scripts/optimize_two_wheel_configuration.py \
  --output-dir /tmp/aida-control-cpu \
  --skip-screen --validate --control-only-validation \
  --candidates-json /tmp/aida-two-wheel-opt-fixed/two_wheel_ml_screen.json \
  --candidate-design-id 19 --jobs 2 \
  --startup-time-s 10 --operation-duration-s 8.5 \
  --drive-before-stop-s 3.5 --target-displacement-mm 30

.venv/bin/python scripts/optimize_two_wheel_configuration.py \
  --output-dir /tmp/aida-control-smooth \
  --skip-screen --smooth-validation --control-only-validation \
  --candidates-json /tmp/aida-two-wheel-opt-fixed/two_wheel_ml_screen.json \
  --candidate-design-id 19 --jobs 2 \
  --startup-time-s 10 --operation-duration-s 8.5 \
  --drive-before-stop-s 3.5 --target-displacement-mm 30

.venv/bin/python scripts/optimize_two_wheel_configuration.py \
  --output-dir /tmp/aida-control-smooth-hard \
  --skip-screen --smooth-validation --smooth-environment holdout_hard_narrow_contact \
  --control-only-validation \
  --candidates-json /tmp/aida-two-wheel-opt-fixed/two_wheel_ml_screen.json \
  --candidate-design-id 19 --jobs 2 \
  --startup-time-s 10 --operation-duration-s 8.5 \
  --drive-before-stop-s 3.5 --target-displacement-mm 30
```
