# Fixed-width mechanism search under closed-loop braking

2026-12-20

## Verdict

With the track width fixed at the CAD-safe 50 mm and the candidate-19 control parameters fixed, the useful mechanism region is high tire preload with a moderately low-friction mast cap: approximately 0.42-0.45 mm radial-compression preload and cap friction 0.17-0.21.  The best searched point was 0.452 mm preload and 0.168 cap friction.  The original candidate-19 mechanism point, 0.418 mm preload and 0.192 cap friction, is on the same plateau and is nearly equivalent.

This is a simulation-backed mechanism region, not a final CAD or material specification.  The compression value is a preload/contact-interference surrogate, not a measured silicone material constant.  The cap friction value is a design estimate until bench measurements select a real cap material or surface treatment.

No tested mechanism produced a clean zero-command stop under the production encoder-odometry braking signal.  The mechanism change improves head retention and final positioning, but exact stopping remains a separate estimator/controller problem.

## Fixed inputs and searched parameters

The control parameters were fixed to the original candidate-19 control-only values.  Contact half-track remained 25 mm, so wheel contact spacing remained 50 mm.  Only these mechanism parameters were searched:

| parameter | range | physical interpretation |
|---|---:|---|
| tire radial compression | 0-0.50 mm | preload/contact-interference sensitivity surrogate |
| mast-cap sliding friction | 0.02-0.50 | design estimate for the cap/shell interface |

The braking law was the PR67 distance-speed law at commit `bd3aaf8366b5c8674de753f2b646d3f7c8744a3e`.  Production rows use encoder odometry, as the real robot would.  Shell-truth rows are diagnostic only.

## Learning search result

The initial search used the CPU discrete-bead inner surface because it is fast and pessimistic.  It evaluated 20 mechanism designs, 80 trials total, across two training contact conditions, two directions, and paired noise seeds.  The learned optimum was stable across two surrogate rounds.

| rank | configuration | preload [mm] | cap friction | mean training score | head retained | mean final planar error [mm] |
|---:|---|---:|---:|---:|---:|---:|
| 1 | best train | 0.452 | 0.168 | 67.6 | 4/4 | 8.2 |
| 2 | surrogate round 1 | 0.427 | 0.062 | 68.7 | 4/4 | 8.6 |
| 3 | surrogate round 2 | 0.455 | 0.208 | 69.5 | 4/4 | 8.5 |
| 4 | candidate-19 mechanism | 0.418 | 0.192 | 70.1 | 4/4 | 9.4 |
| 20 | current mechanism | 0.000 | 0.500 | 411.7 | 0/4 | 17.6 |

Compression dominated the screen: its simple correlation with mean score was -0.951, while cap friction alone was weak at +0.157.  That does not mean friction is irrelevant.  At high preload, friction around 0.17-0.21 formed the best plateau; both very high friction and the extreme lower bound were worse in the surrogate search.  The interaction matters more than the friction main effect.

![Training score map](two-wheel-mechanism-closed-loop-screen-2026-12-20.svg)

## Unused-condition validation: smooth continuous inner surface

The production-signal T4/MJX validation used the two contact/noise conditions not used in learning.  Seeds 200 and 400 were both unused by the mechanism-learning screen, whose training seed offset was 300; seed 200 had previously appeared in the PR67 baseline comparison, but not in any mechanism-learning data.  Results were consistent across the two seeds.

| configuration | contact condition | head retained | arrival zero | final planar error, truth [mm] | max head lateral [mm] |
|---|---|---:|---:|---:|---:|
| candidate-19 mechanism | hard narrow | 4/4 | 0/4 | 3.1-3.4 | 14.4 |
| candidate-19 mechanism | high rolling | 4/4 | 0/4 | 6.1-6.4 | 14.0 |
| best train | hard narrow | 4/4 | 0/4 | 2.7-3.1 | 14.9 |
| best train | high rolling | 4/4 | 0/4 | 5.5-6.0 | 14.4 |

For comparison, the PR67 current-mechanism run at seed 200 finished 7.8-8.4 mm away in hard narrow contact and 1.4-2.1 mm away in high rolling resistance.  It retained the head in 3/4 smooth trials; hard narrow reverse detached at 16.755 s and reached 127 mm lateral excursion.  The mechanism candidates trade a few millimetres of high-rolling accuracy for a large hard-narrow improvement: worst-case final error falls from 8.4 mm to 6.4 mm for candidate-19 mechanism and 6.0 mm for best train, while all eight candidate trials per configuration retain the head.

End drift at the final measurement was only 0.2-0.4 mm/s in these smooth trials, but the controller still did not command zero.  These are good positioning results, not validated stop results.

## Shell-truth diagnostic

The shell-truth rows replace encoder odometry with simulator shell position and velocity.  They are not realizable on the robot, but they separate estimation error from physical/control error.  Even with perfect shell-state input, neither configuration reached the arrival tolerance.

| configuration | contact condition | head retained | arrival zero | final planar error, truth [mm] | end drift [mm/s] |
|---|---|---:|---:|---:|---:|
| candidate-19 mechanism | hard narrow | 2/2 | 0/2 | 3.0-3.2 | 0.05-0.07 |
| candidate-19 mechanism | high rolling | 2/2 | 0/2 | 1.7-1.7 | 0.01-0.03 |
| best train | hard narrow | 2/2 | 0/2 | 2.9-3.2 | 0.05-0.09 |
| best train | high rolling | 2/2 | 0/2 | 1.7-1.7 | 0.05-0.09 |

Comparing these rows with production rows shows both error sources.  In high rolling, perfect state information improves truth error from about 6 mm to 1.7 mm, so encoder/slip estimation is the dominant residual there.  In hard narrow contact, truth error remains about 3 mm even with perfect state information, so low-speed actuation/contact response or the fixed control law itself is also limiting.  The exact mechanism of that residual is not identified by this test.

## Unused-condition validation: CPU bead stress surface

The CPU discrete-bead surface is a pessimistic stress model rather than the best geometric approximation.  It is still useful because it exposes sensitivity to contact discretization and traction loss.  Three independent unused noise-seed offsets, 200, 400, and 500, gave the same ordering.

| configuration | contact condition | head retained, 3 seeds | final planar error range [mm] |
|---|---|---:|---:|
| current mechanism | hard narrow | 0/6 | 7.8-30.0 |
| current mechanism | high rolling | 3/6 | 2.0-22.4 |
| candidate-19 mechanism | hard narrow | 3/6 | 23.8-43.9 |
| candidate-19 mechanism | high rolling | 6/6 | 5.5-17.0 |
| best train | hard narrow | 3/6 | 18.8-44.5 |
| best train | high rolling | 6/6 | 5.4-17.9 |

The headline stress-test result is retention, not exact error magnitude.  Current mechanism trials often detach almost immediately in hard narrow contact, so their final positions are not operationally useful even when the numeric error is small.  Candidate and best-train mechanisms retain the head in every high-rolling bead trial and in the forward hard-narrow trials.  Reverse hard narrow remains the hardest case: it detaches late, around 12.9-14.2 s, even with high preload.

An additional probe at 0.241 mm preload and 0.113 cap friction detached at about 0.8 s in both hard narrow directions.  This single-seed probe supports the training result that roughly 0.4 mm preload is a threshold region rather than a minor continuous improvement.

## Why the exact stop is still unresolved

Across the smooth production validation, neither candidate configuration reached the 0.5 mm encoder-arrival tolerance in any of 8 trials per configuration.  CPU bead arrivals were likewise absent or invalid because the head detached or the final error was large.  Therefore the mechanism search does not validate a complete stop.

The encoder/truth mismatch remains significant.  In smooth high rolling, mean final planar error is 5.8-6.2 mm in shell truth but only 0.6-0.7 mm in encoder odometry, an underestimate of 5.1-5.6 mm.  In smooth hard narrow contact the corresponding means are much closer, 2.9-3.2 mm truth versus 2.5-2.7 mm encoder.  A fixed correction factor would therefore not fit both contact conditions.  Shell-truth diagnostics isolate how much of the residual failure is physical/control rather than estimation.

## Recommendation

1. Use the high-preload/low-friction plateau as the mechanism direction for the next simulation-backed prototype discussion: 0.42-0.45 mm compression preload and 0.17-0.21 cap friction.
2. If one point must be named, use best train: 0.452 mm preload and 0.168 cap friction.  Candidate-19 mechanism, 0.418 mm and 0.192, is the lower-preload alternative with almost the same evidence.
3. Do not treat 0.5 mm as a free optimum.  It is near the searched boundary and high preload may cost torque, rolling resistance, tire wear, and shell scratching.  The recommended point is inside the plateau, not at the upper bound.
4. Measure actual silicone compression, cap friction, wheel slip, and shell scratching before translating the preload surrogate into CAD geometry or material hardness.
5. Keep estimator/controller closure as a separate gate.  This mechanism result improves retention and positioning but does not prove a zero-command stop.

## Scope and artifacts

No CAD, product, purchase, print, or merge decision is made here.  Machine-readable artifacts:

- `docs/two-wheel-mechanism-closed-loop-screen-2026-12-20.json`
- `docs/two-wheel-mechanism-closed-loop-validation-2026-12-20.json`

The search can be regenerated with:

```bash
.venv/bin/python scripts/optimize_mechanism_closed_loop.py \
  --output-dir /tmp/aida-mech-closed-loop-screen \
  --validate --validation-jobs 3 --smooth-validation \
  --startup-time-s 10 --operation-duration-s 8.5 \
  --drive-before-stop-s 3.5 --target-displacement-mm 30
```

The reported search used 20 designs and 80 CPU screening trials in 144.2 s.  Validation added CPU bead seeds 200/400/500, T4/MJX production seeds 200/400, a CPU preload-threshold probe, and smooth shell-truth diagnostics.
