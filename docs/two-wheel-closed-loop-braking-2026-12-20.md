# Closed-loop braking on the fixed 50 mm drive

2026-12-20

## Verdict

The current 50 mm drive is not validated for accurate stopping with the tested distance-and-speed controller.  The controller reduces final planar target error from 19.6-19.7 mm to 1.4-2.1 mm in high rolling resistance and from 39.1-50.8 mm to 7.8-8.4 mm in hard narrow contact.  However, no production-signal trial reaches a clean zero-command stop within the 8.5 s operation window.  The only arrival zero occurs in hard narrow reverse at 18.12 s, after the head has already detached at 16.755 s.

This is evidence against the tested control-only implementation, not proof that every possible controller must fail.  It does show that remaining-distance braking with the present encoder odometry and candidate-19 control limits is not ready for the real robot.

## Method

The comparison uses the original candidate-19 control-only settings from PR #66 on the fixed 50 mm mechanism.  The fixed-time baseline keeps the original saturated normalized command 0.5 and commands zero 3.5 s after operation start.  The distance-speed controller instead computes remaining distance and a braking speed profile from the current position and velocity.  It converts the profile speed to a normalized command with the body controller's 0.2 m/s full-scale normalized speed.  Inside a 0.5 mm arrival tolerance it commands zero.  If the estimate later leaves that tolerance, it resumes closed-loop correction.

The production-facing rows use only the body controller's estimated x position and velocity.  Those encoder-odometry signals exist on the real robot, but they are sensitive to slip and traction.  The `shell truth` rows use the MuJoCo shell pose and velocity.  Those rows are diagnostics only because the real robot does not have shell ground truth.

Final target error is planar distance from the final shell position to the 30 mm target point.  End drift is net planar shell displacement during the final 2 s.  Each direction uses one sensor-noise seed, and the same seed is shared across braking modes.  The two contact conditions are the unused hard narrow-contact and high-rolling-resistance cases from the fixed-50 mm validation.

## Results

| contact condition | braking | direction | head retained | first zero [s] | final target error, truth [mm] | final target error, encoder [mm] | post-stop path [mm] | end drift [mm/s] |
|---|---|---|---|---:|---:|---:|---:|---:|
| hard narrow | fixed time | forward | yes | 13.50 | 39.1 | 37.9 | 47.4 | 4.75 |
| hard narrow | fixed time | reverse | yes | 13.50 | 50.8 | 45.9 | 48.7 | 5.09 |
| hard narrow | distance-speed | forward | yes | none | 7.8 | 8.9 | n/a | 0.49 |
| hard narrow | distance-speed | reverse | no | 18.12 | 8.4 | 2.0 | n/a | 2.81 |
| hard narrow | shell truth diagnostic | forward | yes | none | 8.5 | 17.9 | n/a | 0.33 |
| hard narrow | shell truth diagnostic | reverse | yes | none | 8.5 | 15.4 | n/a | 0.50 |
| high rolling | fixed time | forward | yes | 13.50 | 19.6 | 21.8 | 22.1 | 1.67 |
| high rolling | fixed time | reverse | yes | 13.50 | 19.7 | 22.1 | 22.3 | 1.70 |
| high rolling | distance-speed | forward | yes | none | 2.1 | 2.4 | n/a | 0.41 |
| high rolling | distance-speed | reverse | yes | none | 1.4 | 2.5 | n/a | 0.44 |
| high rolling | shell truth diagnostic | forward | yes | none | 2.7 | 3.6 | n/a | 0.10 |
| high rolling | shell truth diagnostic | reverse | yes | none | 2.2 | 4.5 | n/a | 0.10 |

## Interpretation

1. Fixed-time stopping keeps the head in these smooth T4 cases, but it does not place the shell at the target.  The shell recoils after the zero command.  Final planar error is 19.6-50.8 mm, and the shell still drifts at 1.67-5.09 mm/s at the end.
2. Distance-speed control greatly reduces final error and end drift.  In high rolling resistance it finishes 1.4-2.1 mm from the target with the head retained.  This is promising positioning evidence, but it is not stopping evidence because neither direction commands zero.
3. Hard narrow contact remains unsafe.  Forward keeps the head but never reaches the encoder target.  Reverse loses the head at 16.755 s and reaches the encoder arrival tolerance only at 18.12 s.
4. Encoder odometry does not measure shell travel consistently.  In the production-signal rows, directed encoder travel differs from directed shell travel by 3.6-3.9 mm in high rolling resistance and by 5.8-12.9 mm in hard narrow contact.  A fixed correction factor would not fit both contact conditions.
5. Sensing is not the only limitation.  Even the shell-truth diagnostic never reaches the 0.5 mm arrival tolerance.  It stalls short of the target in hard narrow contact and finishes 2.2-2.7 mm away in high rolling resistance.
6. The result does not rule out a better controller.  It rules out the tested candidate-19-parameter distance-speed law as a validated control-only fix.

## Next validation gates

- Measure shell displacement, wheel slip, and contact rolling resistance on the real machine before trusting encoder distance.
- Treat lateral drift separately.  Even perfect x stopping cannot remove lateral error, which reaches 6.6 mm in the distance-speed rows.
- Evaluate any revised controller with more than one noise seed per direction and with enough post-zero observation time.
- Do not change firmware defaults, CAD, purchases, or prints from this report.

## Artifact and reproduction

Machine-readable results are in `docs/two-wheel-closed-loop-braking-2026-12-20.json`.  Per-run NPZ, XML, and plot files are not committed.  This command regenerates them:

```bash
CUDA_VISIBLE_DEVICES=0 .venv/bin/python scripts/compare_closed_loop_braking.py \
  --output-dir /tmp/aida-closed-loop-braking \
  --gpu --surface smooth --jobs 2 --seed-offset 200 --save-artifacts \
  --braking-modes fixed_time distance_speed distance_speed_shell_truth
```

The reported run used a Tesla T4, MuJoCo/MJX smooth continuous inner-surface contact, 12 trials, and 616.9 s of wall time.
