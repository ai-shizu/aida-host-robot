# Two-wheel ML configuration screening

2026-12-19

## Verdict

The best validated candidate is the round-1 surrogate design 17.  It is a configuration proposal only.  It is not a final design, purchase decision, or print release.

In the held-out high-rolling-resistance CPU-bead case it kept the head attached in both drive directions, traveled about 24 mm before the stop command, and stopped with final speed below 0.6 mm/s.  The current configuration detached before the stop command in both matching cases.

The same candidate still detached in the harder narrow-contact/low-rolling-resistance holdout.  Shell-floor rolling resistance, tire preload, cap friction, and the smooth-shell cross-check therefore remain release blockers.

## Proposed configuration

| parameter | current | proposed |
|---|---:|---:|
| operation acceleration limit | 0.060 m/s² | 0.066 m/s² |
| operation speed limit | 0.055 m/s | 0.064 m/s |
| operation stabilization torque limit | 0.005 N·m | 0.00592 N·m |
| x tilt-rate damping gain | 0 | 0.03495 m/rad |
| y tilt-rate damping gain | 0 | 0.00724 m/rad |
| wheel contact half-track | 25.0 mm | 29.62 mm |
| tire radial compression | 0 mm | 0.262 mm |
| mast-cap sliding friction | 0.5 | about 0.095 |

Physical interpretation:

- widen the wheel contact half-track by about 4.6 mm if the CAD envelope allows it;
- add about 0.26 mm effective silicone radial preload;
- use a low-friction cap interface, for example a PTFE-type cap pad or film, rather than bare resin at friction 0.5;
- enable the small x-axis tilt-rate damping term in the body controller.

The friction value is a design estimate.  It is not a measured material coefficient.  The wider track and preload need a CAD interference check before any hardware change.

## Method

The search used `scripts/optimize_two_wheel_configuration.py`.

1. Generate 16 space-filling candidates over eight control and contact dimensions.
2. Evaluate every candidate in two adverse CPU-bead environments and both drive directions.
3. Fit a `RandomForestRegressor` surrogate to the mean scalar score.
4. Use the surrogate to choose four refinement candidates.
5. Compare the current and selected designs in contact/seeding conditions not used for surrogate training.

The screen ran 80 CPU-bead trials in 130.5 s.  Training used the nominal contact case and a softer low-traction case.  Held-out evaluation used a hard narrow-contact case, a high-rolling-resistance case, and different sensor-noise seeds.  The stop command was issued 4 s after operation start, with 4 s of post-stop observation.

The scalar score rewards correct-direction displacement close to 30 mm, head retention, low post-stop path, low final speed, low tilt, and low head lateral displacement.  No candidate satisfied every strict success term during the short screening protocol, so the numerical scores are comparative evidence, not proof of production readiness.

## Screening result

| design | mean score, lower is better | retained trials | mean target error | mean post-stop path | mean final speed |
|---|---:|---:|---:|---:|---:|
| current | 589.7 | 0/4 | 16.0 mm | 257.3 mm | 0.520 m/s |
| surrogate 16 | 131.6 | 3/4 | 16.1 mm | 121.6 mm | 0.035 m/s |
| surrogate 17 | 142.3 | 2/4 | 17.5 mm | 66.8 mm | 0.029 m/s |

Design 16 had the best surrogate-screen mean.  Design 17 was nearly tied and had much lower post-stop motion, so it was the more useful stopping candidate for held-out comparison.

A random forest fitted to the small screening set assigns the largest importance to contact half-track (0.425), then x tilt damping (0.201), tire compression (0.097), and operation torque limit (0.083).  This is an inferred sensitivity ranking from 20 design points, not a causal measurement.

## Held-out comparison

High rolling resistance holdout, CPU-bead model, rolling friction 0.01, wheel friction 0.8, tire half-width 3.5 mm, contact time constant 0.02 s:

| configuration | direction | head at stop | displacement at stop | post-stop path while attached | final speed | max head lateral |
|---|---|---|---:|---:|---:|---:|
| current | forward | detached at 12.875 s | 28.23 mm | n/a | n/a | 141.66 mm |
| current | reverse | detached at 12.325 s | 14.57 mm | n/a | n/a | 132.38 mm |
| proposed | forward | retained | 24.38 mm | 26.49 mm | 0.000385 m/s | 9.09 mm |
| proposed | reverse | retained | 23.31 mm | 21.51 mm | 0.000599 m/s | 8.04 mm |

Hard narrow-contact holdout, rolling friction 0.001, wheel friction 1.2, tire half-width 1.8 mm, contact time constant 0.01 s:

| configuration | direction | result |
|---|---|---|
| proposed | forward | detached at 12.740 s, before the 14.0 s stop command |
| proposed | reverse | detached at 12.465 s, before the 14.0 s stop command |

The proposed design therefore improves the validated high-resistance regime but is not yet robust across the wider contact uncertainty envelope.

## Interpretation

The evidence supports three hypotheses:

1. A wider wheel track is the strongest stabilizing lever in the surrogate screen.
2. Moderate tire preload helps maintain wheel contact, but excessive preload can increase cap/shell disturbance.
3. Lower cap sliding friction reduces the pitching impulse transmitted when the cap touches the shell interior.

These are still model-based inferences.  The high-rolling-resistance success should not be read as proof that the robot stops on the actual table.  The shell-floor rolling resistance in the model remains an unmeasured effective contact parameter.

## Remaining validation gates

- Finish the T4/MJX smooth continuous-inner-surface comparison for the same candidate and baseline.
- Measure shell-floor rolling resistance and cap sliding friction on the actual materials.
- CAD-check the 29.62 mm half-track and 0.262 mm compression for wheel, shell, cap, and lower-chassis clearance.
- Repeat the held-out comparison with several noise seeds per direction before treating the result as statistically meaningful.
- Do not order or print parts from this report alone.

## Artifacts and reproduction

Detailed machine-readable artifacts:

- `docs/two-wheel-ml-screen-2026-12-19.json`
- `docs/two-wheel-ml-holdout-2026-12-19.json`

Screening command:

```bash
.venv/bin/python scripts/optimize_two_wheel_configuration.py \
  --output-dir /tmp/aida-two-wheel-opt \
  --jobs 4 --initial-candidates 16 --rounds 1 --batch-size 4 \
  --startup-time-s 10 --operation-duration-s 6.5 \
  --drive-before-stop-s 1.5 --target-displacement-mm 30
```

The held-out rows in `two-wheel-ml-holdout-2026-12-19.json` use the same trial runner with operation duration 8.0 s and stop at 4.0 s after operation start.  To reproduce the candidate-17 validation path through the CLI, pass `--skip-screen --validate --candidate-design-id 17 --candidates-json docs/two-wheel-ml-screen-2026-12-19.json`.
