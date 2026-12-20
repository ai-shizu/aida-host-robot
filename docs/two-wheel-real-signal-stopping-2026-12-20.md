# Real-signal estimation and stopping control on the fixed 50 mm drive

2026-12-20

## Verdict

The fixed 50 mm drive is still not validated for a robust accurate stop in every tested unseen smooth-contact condition.  The failure is not primarily a missing remaining-distance calculation: it comes from the interaction of kinematically biased and slip-sensitive encoder odometry, firmware reference reset behavior, head-retention centering in the speed cascade, and lateral drift that the tested x-only differential-drive command cannot correct.

The control-only lever with the largest measured effect is the x-axis head-retention centering gain.  In shell-truth diagnostics, halving that simulation parameter while using a position-plus-velocity servo improved high-rolling-resistance final planar error to 0.9-1.7 mm with the head retained in both directions.  Hard narrow contact improved to about 3.5 mm remaining along x, but lateral drift of about 7 mm dominated the planar error.  This is not a firmware default change and not hardware evidence; it is a simulation sensitivity result.

The most robust real-signal variant measured here is the encoder-plus-pitch fused servo in the centering-0.5 sensitivity model, with attitude-feedback yaw steering added for lateral drift.  The unstabilized fused servo retained the head in all 12 holdout trials across seed offsets 200, 600, and 800, and the steering correction also retained the head in all 12 corresponding trials while reducing hard narrow lateral drift from about 7 mm to about 1-2 mm.  It still does not prove accurate or settled stopping: directed x travel remains short of 30 mm, and terminal motion persists.  Lowering x tilt damping suppresses high-rolling jitter but destabilizes hard narrow reverse motion and loses the head, so no single tested constant setting is robust across the unseen contact conditions.

## Real-machine signal boundary

The production-facing controller never uses MuJoCo shell pose or shell velocity.  It uses only signals that exist inside the body firmware:

- wheel-encoder odometry position and velocity;
- complementary-filter body roll and pitch;
- raw gyro yaw and pitch rates;
- normalized velocity and yaw-rate commands sent by the outer behavior.

Shell pose and shell velocity appear only in `shell_truth` diagnostic rows.  The current ESP32 `STATUS` telemetry prints wheel speeds, raw IMU, tilt, reference velocity, and estimated velocity, but it does not print estimated or reference positions.  Those positions exist in `ControlOutput`; exposing them would be telemetry work, not evidence needed by this simulation.  Strictly, the fused controller is therefore not deployable through the present telemetry unchanged: either position telemetry must be exposed or the outer behavior must reconstruct odometry from the streamed wheel speeds.

The fused x position is an empirical regression, not a geometric identity:

```text
x_fused = 0.8005 * encoder_x_delta + 0.831 * 0.075 * pitch_delta
v_fused = first-order filtered finite difference of x_fused
```

The coefficients were fitted only on the two train contact cases (`train_nominal_contact`, `train_soft_low_traction`) using seed offset 400, then evaluated on the two holdout contact cases.  On the training trajectories the fit reduced position RMSE from 9.1 mm encoder-only to 0.92 mm fused; leave-one-trajectory-out coefficients stayed in narrow ranges (encoder 0.781-0.824, pitch 0.817-0.852).  Offline holdout validation against shell truth gives:

| holdout trajectory | encoder RMSE [mm] | fused RMSE [mm] | encoder final minus truth [mm] | fused final minus truth [mm] |
|---|---:|---:|---:|---:|
| hard narrow forward | 12.06 | 1.05 | -13.62 | +1.09 |
| hard narrow reverse | 12.18 | 0.55 | +14.10 | +0.28 |
| high rolling forward | 3.47 | 1.70 | -2.44 | +2.50 |
| high rolling reverse | 3.78 | 1.50 | +3.10 | -2.11 |

The corresponding finite-difference velocity is much less reliable: RMSE is 2.75-2.81 mm/s in hard narrow contact and 2.93-2.96 mm/s in high rolling resistance, comparable to the 2 mm/s zero-speed gate.  Direct linear fusion of encoder velocity and gyro pitch rate was tested and rejected because its train-fit coefficients did not generalize to hard narrow holdout motion (7.7-7.9 mm/s RMSE).  The fusion is still a maneuver-specific calibration surrogate.  Pitch returns toward upright when the internal mass recenters, so pitch cannot provide absolute position after the motion is over.

## Root causes found

1. **Encoder odometry mixes shell translation with chassis pitch, then contact changes the gain.** The firmware integrates `differential_wheel_radius_m * mean(wheel_speed)`.  Those encoders measure wheel rotation relative to the pitching chassis, not shell rotation in the world, so chassis pitch enters the apparent translation even without tire slip.  In the centering-0.5 servo diagnostics, directed encoder travel differed from shell travel by about 12 mm in hard narrow contact, while the error was only 3-4 mm in high rolling resistance.  No single scale factor fits both.
2. **Zeroing at the target is not a safe stop.** Even with shell-truth triggering, high-rolling trials commanded zero at about 26 mm and ended near 10 mm; hard narrow forward ended 36.6 mm from the target after post-zero motion.  The zero command resets the firmware position reference to encoder odometry and enables stationary centering while the internal mass is still tilted.
3. **Continuous distance profiles can lose authority through reference runaway.** Once the reference position runs up to 145 mm ahead of encoder odometry, the LQR virtual torque remains saturated and further reductions of the outer speed command do not reliably reduce actuator effort.
4. **X centering directly opposes translation.** The speed cascade adds `0.1 m/s/rad * tilt` while x movement is commanded.  At an 11 degree tilt this is about 19 mm/s opposite the translation direction, comparable to the entire 26 mm/s operation speed limit.  Raising the outer servo gain therefore increases tilt and head risk instead of solving the stall.
5. **The operation torque cap is not the main bottleneck.** Scaling candidate-19's virtual torque cap by 1.25, 1.5, and 2.0 changed hard narrow forward travel only from about 15 mm to 16, 17, and 18 mm.  Head retention remained in those rows, but the increase did not reach the target.
6. **Hard narrow contact has lateral drift; roll and pitch make it observable.** Even when x travel reaches 26.6 mm of the 30 mm target, lateral drift of about 7 mm produces most of the planar final error.  During the straight maneuver a yaw-rotated combination of complementary-filter roll and pitch recovers the maneuver-relative lateral tilt; shell y follows `-0.075 * lateral_tilt` closely in the tested rows.  This is a real-machine attitude signal, not shell position truth, but it is only a short-maneuver relative observable.
7. **Terminal rocking is contact-dependent, not just sensor noise.** In the unstabilized last two seconds, gyro pitch rate correlates with shell x velocity at 0.88-0.95, but the fitted velocity/pitch-rate ratio is about 0.077-0.083 m/rad in hard narrow contact versus about 0.022 m/rad in high rolling resistance.  A fixed gyro feedback gain therefore cannot represent the same physical damping in both conditions.  Reducing the firmware x tilt-damping sensitivity makes high-rolling motion much quieter, yet hard narrow reverse develops a growing pitch/velocity oscillation and detaches the head.

## Diagnostic control comparison

All rows use candidate-19 operation speed and acceleration, fixed 50 mm geometry, smooth T4/MJX contact, seed offset 200, and both directions.  `center` is the multiplier applied to the simulation's x centering gain; the firmware default is unchanged.

| controller diagnostic | center | head retained, hard | hard final planar error [mm] | hard final mean speed [mm/s] | head retained, high rolling | high final planar error [mm] | high final mean speed [mm/s] |
|---|---:|---:|---:|---:|---:|---:|---:|
| servo gain 0.8 | 1.0 | 2/2 | 16.4, 19.0 | 2.7, 1.5 | 2/2 | 7.9, 7.7 | 3.2, 3.4 |
| servo gain 2.0 | 1.0 | 2/2 | 10.0, 10.3 | 1.9, 0.9 | 2/2 | 4.1, 3.9 | 3.4, 3.3 |
| servo gain 4.0 | 1.0 | 1/2 | 7.8, 22.5 | 1.8, 39.3 | 2/2 | 2.8, 2.2 | 3.5, 3.5 |
| servo gain 2.0 | 0.5 | 2/2 | 8.0, 8.1 | 0.5, 0.3 | 2/2 | 1.7, 0.9 | 3.6, 3.5 |
| servo gain 2.0 | 0.2 | 1/2 | 19.8, 7.4 | 64.0, 1.0 | 2/2 | 2.1, 1.9 | 3.4, 3.6 |
| servo gain 2.0, velocity damping 1.0 | 0.5 | 2/2 | 7.8, 8.0 | 1.1, 1.0 | 2/2 | 2.2, 1.7 | 3.2, 3.6 |

The centering-0.5 case is the best compromise measured here: it keeps the head in all four shell-truth holdout trials and substantially reduces position error.  Reducing centering further to 0.2 detached the head in hard narrow forward.  Increasing velocity damping did not settle the high-rolling oscillation.  Even when net end drift is below 0.2 mm/s, high-rolling mean speed remains about 3.5 mm/s because the shell oscillates instead of settling; the last-two-second shell x range is only about 0.7 mm, so this is bounded jitter rather than large net drift.

## Final production-signal validation

The final validation compares fixed time, encoder-only servo, fused-signal servo, and shell-truth diagnostic servo under the same centering-0.5 simulation setting.  It also retains the centering-1.0 candidate-19 fixed-time and continuous-profile rows from PR #67 as the original control-only baseline.  In that original baseline the fixed-time zero did not mean stopped: post-stop path while attached was 47.4/48.7 mm in hard narrow contact and 22.1/22.3 mm in high rolling resistance.  Because the improved servo never reaches a safe zero state in these rows, terminal motion below is reported as mean shell speed over the last 0.5 s rather than post-zero path.  Results are in `docs/two-wheel-real-signal-stopping-2026-12-20.json` and the generated table below.  The centering-1.0 continuous row is the historical phase-1 row before the overspeed-braking correction; it is context for the original comparison, not a claim about the current control law.

| control and input | hard head | hard error f/r [mm] | hard mean speed f/r [mm/s] | high-rolling head | high error f/r [mm] | high mean speed f/r [mm/s] |
|---|---:|---:|---:|---:|---:|---:|
| fixed time, encoder-independent, center 1.0 | 2/2 | 39.1/50.8 | 6.5/7.0 | 2/2 | 19.6/19.7 | 1.1/1.1 |
| continuous profile, encoder, center 1.0 | 1/2 | 7.8/8.4 | 1.1/40.3 | 2/2 | 2.1/1.4 | 3.4/3.4 |
| fixed time, encoder-independent, center 0.5 | 0/2 | 20.1/23.5 | 5.0/5.9 | 2/2 | 7.6/7.7 | 1.9/2.0 |
| servo, encoder, center 0.5 | 0/2 | 9.2/9.7 | 4.4/4.8 | 2/2 | 2.8/3.0 | 3.3/3.4 |
| servo, encoder+pitch fusion, center 0.5 | 2/2 | 8.2/7.9 | 0.6/0.3 | 2/2 | 4.0/3.6 | 2.9/3.1 |
| servo, shell truth diagnostic, center 0.5 | 2/2 | 8.0/8.1 | 0.5/0.3 | 2/2 | 1.7/0.9 | 3.6/3.5 |
| speed-gated continuous, encoder+pitch fusion, center 0.5 | 2/2 | 8.0/7.8 | 1.1/0.3 | 2/2 | 3.2/2.8 | 4.3/4.7 |
| no-zero continuous, encoder+pitch fusion, center 0.5 | 2/2 | 8.0/7.8 | 1.1/0.3 | 2/2 | 3.0/2.5 | 3.1/4.2 |

## Lateral steering and terminal rocking comparison

The stabilization comparison keeps the same fixed 50 mm mechanism, centering-0.5 simulation sensitivity, encoder-plus-pitch fused input, servo gain 2.0, and velocity damping 0.5.  The lateral correction uses only attitude and gyro signals: integrate gyro z during the maneuver, rotate the measured roll/pitch deltas back into the maneuver frame, and convert lateral tilt into a capped yaw-rate command.  The yaw correction fades out inside 2 mm of the target; because the tested rows stop short of that region, terminal yaw feedback often remains active and is part of the measured cost.  It does not use shell y or shell lateral velocity.

Seed-200 holdout rows:

| variant | hard head | hard error f/r [mm] | hard lateral f/r [mm] | hard mean speed f/r [mm/s] | high-rolling head | high error f/r [mm] | high lateral f/r [mm] | high mean speed f/r [mm/s] |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| fused servo, no stabilization | 2/2 | 8.2/7.9 | -7.1/+7.3 | 0.62/0.34 | 2/2 | 4.0/3.6 | -1.4/+0.1 | 2.87/3.07 |
| + attitude yaw steering, 150 dps/rad, 2 mm fade | 2/2 | 3.8/2.7 | -0.2/-0.9 | 1.36/1.19 | 2/2 | 3.6/3.4 | -0.2/-0.7 | 2.17/2.52 |
| + terminal gyro damping, 25 mm/rad, no yaw steering | 2/2 | 8.2/7.9 | -7.1/+7.3 | 0.60/0.37 | 2/2 | 3.7/3.1 | -1.4/+0.3 | 2.26/2.46 |
| x tilt damping 0.75x, no yaw steering | 1/2 | 4.9/21.0 | -2.9/-3.5 | 1.34/34.64 | 2/2 | 4.7/4.5 | -1.4/+0.7 | 1.67/1.69 |
| x tilt damping 0.5x, no yaw steering | 1/2 | 5.1/10.0 | -3.3/+3.5 | 9.13/44.23 | 2/2 | 4.6/4.3 | -1.5/+0.9 | 0.20/0.24 |
| x tilt damping 0.5x + terminal gyro damping | 1/2 | 4.7/8.1 | -3.3/+2.0 | 5.09/32.00 | 2/2 | 4.7/4.4 | -1.5/+0.8 | 0.37/0.17 |

Attitude yaw steering is a real improvement in lateral placement: hard narrow planar error falls from about 8 mm to 2.7-3.8 mm, with the head retained in both directions.  It does not solve x travel or settling.  Directed shell x travel remains 26.2-27.5 mm in hard narrow contact and 26.4-26.7 mm in high rolling resistance, so even the best planar rows are short of the 30 mm target.  In the last 0.5 s the shell still moves: hard narrow net speed is about 0.67/0.70 mm/s, while high-rolling mean speed remains 2.17/2.52 mm/s.

The remaining x error has different dominant causes by contact condition.  In hard narrow rows both the controller's fused displacement and shell truth stop near 26 mm while the firmware reference gap grows to 60-72 mm, so actuator/centering stall dominates.  In high-rolling rows the controller's fused displacement reaches about 29 mm while shell truth is only 26.2-26.7 mm, so the empirical fusion residual dominates.  This split is why neither a higher outer gain nor a single refit of the fusion coefficients is a robust fix.

The terminal-rocking experiments are a negative result, not a tuning omission.  High-rolling jitter decreases monotonically as x tilt damping is reduced, but hard narrow reverse becomes self-excited at 0.75x and loses the head; at 0.5x the same failure remains even when terminal gyro damping is added.  The original 1.0x damping is therefore not merely a conservative noise source in this model: it is also what keeps the hard narrow contact row attached.  A contact-independent constant gain does not produce both quiet high-rolling stopping and hard-contact head retention in these tests.

## Seed sensitivity check

A second noise-seed spot check at offset 600 compared the two real-signal fusion controllers.  The unstabilized fused servo retained the head in all four additional trials: hard narrow planar error was 5.3/8.2 mm with final mean speed 0.65/0.51 mm/s, and high-rolling planar error was 3.9/3.4 mm with final mean speed 3.09/3.39 mm/s.  Its directed shell travel stayed short of the 30 mm target (25.8-26.6 mm), so this is robust bounded motion in these rows, not accurate arrival.

The attitude-steered variant was then repeated at seed offsets 600 and 800, with an additional unstabilized seed-800 baseline.  Each cell is one trial per contact direction, so this is reproducibility evidence rather than a statistical proof.

| rows | hard head | hard error f/r [mm] | hard lateral f/r [mm] | hard mean speed f/r [mm/s] | high-rolling head | high error f/r [mm] | high lateral f/r [mm] | high mean speed f/r [mm/s] |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| unstabilized, seed 200 | 2/2 | 8.2/7.9 | -7.1/+7.3 | 0.62/0.34 | 2/2 | 4.0/3.6 | -1.4/+0.1 | 2.87/3.07 |
| attitude yaw steering, seed 200 | 2/2 | 3.8/2.7 | -0.2/-0.9 | 1.36/1.19 | 2/2 | 3.6/3.4 | -0.2/-0.7 | 2.17/2.52 |
| unstabilized, seed 600 | 2/2 | 5.3/8.2 | -3.2/+7.2 | 0.65/0.51 | 2/2 | 3.9/3.4 | -1.5/-0.1 | 3.09/3.39 |
| attitude yaw steering, seed 600 | 2/2 | 4.4/3.3 | +2.4/-0.6 | 0.59/0.93 | 2/2 | 3.9/3.6 | +0.7/-1.0 | 2.25/2.82 |
| unstabilized, seed 800 | 2/2 | 7.5/8.2 | -6.9/+7.1 | 1.65/0.49 | 2/2 | 4.0/3.3 | -1.9/+0.3 | 2.47/2.31 |
| attitude yaw steering, seed 800 | 2/2 | 3.2/3.9 | +1.9/-0.9 | 2.56/1.46 | 2/2 | 3.7/3.4 | +0.6/-0.9 | 2.27/2.16 |

Across these spot checks the steered controller retained the head in 12/12 trials.  It consistently reduced hard narrow lateral magnitude and planar error, although seed 600 forward slightly overcorrected to +2.4 mm lateral.  Directed shell x travel stayed 26.2-27.5 mm, so the target was still short by 2.5-3.8 mm before lateral error.  No steered row reached a zero-command stop.  Terminal motion therefore means motion in the last 0.5 s of the nominal maneuver: high-rolling mean speed remained 2.16-2.82 mm/s, and hard narrow mean speed reached 2.56 mm/s in the seed-800 forward row.  The lateral correction is reproducible in these rows; settled stopping is not.

The older pre-review continuous profile also detached in the seed-600 hard narrow forward spot check, but that row used the incorrect overspeed correction and is not treated as evidence for the current controller.  The current continuous profile is rejected already by the seed-200 zero-command failure above; the seed sensitivity claim is therefore limited to the fused servo.

## Interpretation

- The improvement is real but incomplete.  Fusing encoder odometry with pitch is a useful short-maneuver estimator, centering reduction removes a large artificial opposing speed term, and attitude-feedback yaw steering reproducibly reduces lateral drift in the tested rows.
- Accurate settled stopping is still not proven.  Even the steered rows stop 2.5-3.8 mm short along x before lateral error, high-rolling motion oscillates at several mm/s, and hard narrow terminal motion is not consistently reduced.  Even after the overspeed-braking fix, the speed-gated continuous profile commanded zero when shell-truth speed was 5.4/7.1 mm/s in high rolling resistance; post-zero attached path was 19.9/21.7 mm.
- A stronger magnetic coupling may create control margin for reduced centering, but this report does not validate or request any CAD, purchase, print, or firmware-default change.  It gives no basis to lift the purchase hold: even the best real-signal control rows still either oscillate or retain several millimetres of planar error.
- The next real-machine measurement should record encoder odometry, complementary body pitch/roll, target wheel speeds, raw IMU, and shell displacement simultaneously during short 30 mm translations.  Without that measurement, the fusion coefficients and the centering tradeoff remain simulation hypotheses.

## Reproduction

Run the training trajectories and fit the fusion coefficients:

```bash
CUDA_VISIBLE_DEVICES=0 .venv/bin/python scripts/compare_closed_loop_braking.py \
  --output-dir /tmp/aida-fusion-train \
  --gpu --surface smooth --jobs 2 --seed-offset 400 --save-artifacts \
  --environments train_nominal_contact train_soft_low_traction \
  --braking-modes servo_shell_truth \
  --servo-position-gain-per-s 2.0 --servo-velocity-damping 0.5 \
  --centering-x-gain-scale 0.5

.venv/bin/python scripts/calibrate_pitch_encoder_fusion.py \
  /tmp/aida-fusion-train/runs/*trajectory.npz \
  --output /tmp/aida-fusion-train/calibration.json
```

Run the holdout validation:

```bash
CUDA_VISIBLE_DEVICES=0 .venv/bin/python scripts/compare_closed_loop_braking.py \
  --output-dir /tmp/aida-final-validation \
  --gpu --surface smooth --jobs 2 --seed-offset 200 --save-artifacts \
  --braking-modes fixed_time servo servo_fusion servo_shell_truth \
  --servo-position-gain-per-s 2.0 --servo-velocity-damping 0.5 \
  --centering-x-gain-scale 0.5
```

Run the continuous-profile comparisons with and without the speed-gated zero-arrival path:

```bash
CUDA_VISIBLE_DEVICES=0 .venv/bin/python scripts/compare_closed_loop_braking.py \
  --output-dir /tmp/aida-continuous-fixed-gated \
  --gpu --surface smooth --jobs 2 --seed-offset 200 --save-artifacts \
  --braking-modes distance_speed_fusion \
  --centering-x-gain-scale 0.5 \
  --zero-speed-tolerance-mm-s 2.0

CUDA_VISIBLE_DEVICES=0 .venv/bin/python scripts/compare_closed_loop_braking.py \
  --output-dir /tmp/aida-continuous-fixed-nozero \
  --gpu --surface smooth --jobs 2 --seed-offset 200 --save-artifacts \
  --braking-modes distance_speed_fusion \
  --centering-x-gain-scale 0.5 \
  --zero-speed-tolerance-mm-s 0.0
```

Run the seed-200 stabilization comparison.  The terminal ablations change exactly one additional flag group: `--servo-terminal-damping-fade-mm 5.0 --servo-terminal-gyro-velocity-coefficient-mm-per-rad 25` for gyro damping, or `--tilt-damping-x-gain-scale 0.75` / `0.5` for the tilt-damping sensitivity rows.

```bash
CUDA_VISIBLE_DEVICES=0 .venv/bin/python scripts/compare_closed_loop_braking.py \
  --output-dir /tmp/aida-stab-yaw150fade \
  --gpu --surface smooth --jobs 4 --seed-offset 200 --save-artifacts \
  --braking-modes servo_fusion \
  --servo-position-gain-per-s 2.0 --servo-velocity-damping 0.5 \
  --centering-x-gain-scale 0.5 \
  --lateral-roll-to-yaw-gain-dps-per-rad 150 \
  --lateral-terminal-fade-mm 2.0
```

Run the unstabilized and attitude-steered seed reproducibility checks by repeating the same command with `--seed-offset 600` or `--seed-offset 800`; omit the two lateral flags for the unstabilized seed-800 baseline.

Run the seed-600 sensitivity spot check:

```bash
CUDA_VISIBLE_DEVICES=0 .venv/bin/python scripts/compare_closed_loop_braking.py \
  --output-dir /tmp/aida-seed600-validation \
  --gpu --surface smooth --jobs 2 --seed-offset 600 --save-artifacts \
  --braking-modes servo_fusion \
  --servo-position-gain-per-s 2.0 --servo-velocity-damping 0.5 \
  --centering-x-gain-scale 0.5
```

Per-run NPZ, XML, and plot artifacts are not committed.
