# Real-signal estimation and stopping control on the fixed 50 mm drive

2026-12-20

## Verdict

The fixed 50 mm drive is still not validated for a robust accurate stop in every tested unseen smooth-contact condition.  The failure is not primarily a missing remaining-distance calculation: it comes from the interaction of kinematically biased and slip-sensitive encoder odometry, firmware reference reset behavior, head-retention centering in the speed cascade, lateral drift that the tested x-only differential-drive command cannot correct, and loss of terminal position observability while the robot is rocking.  In the final audit, zero-command holding either recoiled or stayed at the wrong position, active servoing avoided catastrophic loss but kept residual motion, and a stall-adaptive pitch-increment estimator failed to generalize to an untuned noise seed.  The stationary-start baseline further separates the causes: hard narrow free-wheeling contact is passively unstable in this smooth model, while both zero command and active position hold inject motion even without a driving command.  No tested real-signal control row simultaneously achieved accurate 30 mm placement, head retention, and a settled stationary state.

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
8. **A zero command is still an active force-producing state.** With no outer translation command, stationary centering, LQR virtual torque, and tilt damping still create nonzero speed demand; in the stationary high-rolling diagnostic this moves the shell about 12 mm while the passive row moves 0.55 mm.
9. **Hard narrow free-wheeling contact is passively unstable in the smooth model.** Even with wheel actuators omitted, the stationary start creeps/rocks and detaches; a longer initial settle does not remove the instability.  This means terminal estimation failure is coupled to contact-dependent passive dynamics, not only a software measurement defect.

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

## Stop judgement, duration, and stationary-hold audit

The stopping premise audit separated three assumptions: whether the arrival gate can measure a stop, whether the nominal test is long enough, and whether either zero command or active servoing can hold position.  The nominal maneuver is 8.5 s after startup (end at 18.5 s); the extended diagnostic commands motion for 18.5 s after startup (end at 28.5 s).  Both use the steered centering-0.5 encoder+pitch servo unless noted.

The arrival gate is not evidence of a settled 30 mm stop.  In an offline reconstruction of the nominal seed-200/600/800 steered rows it has zero simultaneous position-plus-speed gate samples.  Hard narrow rows never come closer than 3.55-4.06 mm to the estimated target, and high-rolling rows usually stay just outside the 0.5 mm position band.  One seed-600 high-rolling forward row enters that band, but its estimated speed there is 2.84 mm/s, above the 2 mm/s speed gate.  In the extended seed-200 rows the gate eventually fires only in high rolling resistance: forward at 20.34 s and reverse at 25.54 s.  At those first gate samples shell truth is still 26.51/26.45 mm along the 30 mm path, while the estimator believes only 0.48/0.42 mm remains.  Thus the gate is late, contact-dependent, and estimator-biased; the nominal test is also too short to observe the hard-contact failure below.

Extending the same continuous servo exposes the duration problem.  Seed-200 extended rows:

| diagnostic | hard forward | hard reverse | high forward | high reverse |
|---|---:|---:|---:|---:|
| continuous servo, final target error [mm] | 2.16 | 27.76 | 5.29 | 4.61 |
| continuous servo, final mean speed [mm/s] | 0.54 | 64.93 | 1.20 | 1.82 |
| continuous servo, head retained | yes | no, detach at 27.95 s | yes | yes |

The hard reverse loss is reproducible rather than noise: by 27.9 s shell truth has passed the target at 30.39 mm, but the fused directed estimate has fallen back to 25.55 mm, so the controller still believes 4.45 mm remains and keeps commanding reverse motion as pitch grows.  The encoder contribution decreases from 12.12 mm at 18.5 s to 7.85 mm at 27.9 s while shell truth advances.  The encoder decrease is an internal-motion artifact, not shell reverse travel.

The zero-command hold diagnostic commands exactly zero after 18.5 s.  It shows that the present firmware command path cannot simply freeze a tilted robot at its current position:

| diagnostic | hard forward | hard reverse | high forward | high reverse |
|---|---:|---:|---:|---:|
| zero after 18.5 s, final target error [mm] | 35.50 | 29.34 | 11.99 | 12.91 |
| zero after 18.5 s, post-hold path / net [mm] | 47.59 / 32.12 | 34.63 / 27.60 | 8.84 / 8.40 | 9.81 / 9.49 |
| zero after 18.5 s, post-hold mean / max speed [mm/s] | 4.76 / 15.76 | 3.46 / 13.92 | 0.89 / 5.27 | 0.98 / 5.13 |
| active position hold after 18.5 s, final target error [mm] | 4.77 | 3.65 | 5.58 | 5.76 |
| active position hold after 18.5 s, post-hold path / net [mm] | 15.01 / 0.95 | 12.11 / 0.63 | 19.94 / 2.15 | 18.34 / 2.23 |
| active position hold after 18.5 s, post-hold mean / max speed [mm/s] | 1.50 / 7.20 | 1.21 / 7.74 | 1.99 / 6.15 | 1.83 / 6.67 |

The post-hold rows above are recomputed from the saved trajectories with the corrected fixed 18.5 s hold time; the earlier scoring bug only omitted these stop-window metrics, so it does not change the target-error or head-retention conclusions.  All eight zero/active rows retained the head, but the zero rows move far backward while the internal mass recenters.  High-rolling zero rows eventually become almost stationary at the wrong position; hard rows remain in motion.  Active position hold avoids the hard-reverse catastrophe and bounds net displacement to 0.63-2.23 mm, yet it does so through 12.11-19.94 mm of post-hold path with several mm/s speed peaks, so it is bounded rocking rather than a settled stop.  The immediate force-level cause is visible in the speed cascade: at 18.5 s in hard reverse, reference velocity -7.62 mm/s plus torque correction -4.03 mm/s is almost exactly cancelled by +11.70 mm/s of centering; hard forward has the same cancellation with opposite signs.  Reducing centering is not a free fix: the centering-0.2 hard-only counter-diagnostic detached in both directions (19.29 s forward, 21.28 s reverse).

Terminal observability explains why estimation gets worse exactly when stopping matters.  After 14 s in the extended rows, incremental encoder motion is weak or opposite to shell truth while pitch follows the rocking much better:

| row | encoder slope vs truth | pitch slope vs truth | fixed-fusion slope vs truth | fixed-fusion correlation |
|---|---:|---:|---:|---:|
| hard forward | -1.04 | 0.90 | -0.08 | -0.33 |
| hard reverse | -0.07 | 0.96 | 0.75 | 0.95 |
| high-rolling forward | -2.11 | 2.19 | 0.13 | 0.09 |
| high-rolling reverse | -1.01 | 1.71 | 0.61 | 0.36 |

A stall-adaptive countermeasure was therefore tested only after this cause was reproduced.  When estimated progress stays within 0.2 mm for 2 s, the controller latches the current fused position and then uses only pitch increments for terminal position.  This uses no shell truth and no new hardware signal.  A simpler stall-triggered position hold was also measured; it retargets the servo to the stalled position instead of continuing to 30 mm.

Seed-200 comparison:

| countermeasure | hard error f/r [mm] | hard speed f/r [mm/s] | high error f/r [mm] | high speed f/r [mm/s] | head |
|---|---:|---:|---:|---:|---:|
| stall retarget hold | 4.86/3.80 | 0.82/0.41 | 6.19/6.50 | 1.22/0.26 | 4/4 |
| stall pitch-increment servo | 8.72/3.59 | 9.59/5.89 | 4.10/1.56 | 3.08/2.64 | 4/4 |

The retargeted hold is a stationarity diagnostic, not a 30 mm solution: it triggers at 16.48-17.05 s, when the estimate is 26.2-28.4 mm but shell truth is only 25.7-27.0 mm, and then accepts that wrong position.  The pitch-increment servo improves high-rolling reverse target error to 1.56 mm, but it does not settle: terminal speed stays 2.64 mm/s there and rises to 9.59 mm/s in hard forward.  Pitch increments are a better relative rocking observable than encoder increments, but they are not an absolute shell-position measurement.  Once the fixed fusion offset is latched, pitch drift and recentering are interpreted as translation; the rows are consistent with wrong velocity feedback injecting energy instead of damping the rock.  A terminal gyro-damping recheck in high rolling resistance also failed to improve the continuous rows (final error 5.36/4.39 mm, speed 1.32/2.06 mm/s), so it is rejected as a settling fix.

Untuned noise-seed validation of the same pitch-increment countermeasure:

| seed | hard error f/r [mm] | hard speed f/r [mm/s] | hard head | high error f/r [mm] | high speed f/r [mm/s] | high head |
|---:|---:|---:|---:|---:|---:|---:|
| 600 | 16.33/12.39 | 13.12/14.23 | 1/2; f detach 23.46s | 4.29/1.32 | 3.06/2.66 | 2/2 |
| 800 | 5.61/5.29 | 3.56/10.39 | 2/2 | 4.78/1.44 | 3.02/2.77 | 2/2 |

The untuned result is not a small degradation: seed 600 hard forward overshoots to 42.53 mm directed travel with 10.48 mm lateral displacement and detaches at 23.46 s, while hard reverse ends 12.39 mm from the target with 14.23 mm/s mean terminal speed.  The countermeasure is therefore rejected on both tuned-seed settling and untuned-seed retention grounds.

The audit conclusion is therefore negative but narrower than “no control works”: head retention and bounded active holding can coexist in these smooth-contact simulations, but no tested real-signal control row simultaneously achieves accurate 30 mm placement, head retention, and a settled stationary state.  The best stationary-like rows sacrifice several millimetres of target position and still have residual motion; the best target-accuracy row remains in oscillation.  This is evidence against the current signal set and command shape as a robust stopping solution, not a mathematical impossibility proof.


## Stationary-start cause separation

The stationary-start diagnostic removes driving entirely: the shell starts at rest, receives no translation or yaw command, and is observed through the same 10 s startup plus 18.5 s window as the extended audit.  Each control mode is run in both contact conditions at simulation seeds 201/601/801 to distinguish the causes.  `control_off` omits the wheel velocity actuators but keeps passive contact, joint damping, friction loss, sensors, and firmware estimation; it is a free-wheeling bound, not a faithful model of powered-off gearmotor backdrive.  `zero_command` keeps the production controller active at zero command.  `active_servo_hold` keeps the same zero startup and then holds the fused position measured at the operation boundary.  Shell pose is simulator truth; encoder, pitch, fusion, duty, and attitude estimates are real-machine-internal signals.

Aggregate smooth-T4 results (final speed and peak-to-peak values over the last 2 s):

| contact | mode | head | operation final xy [mm] | operation path [mm] | final mean speed [mm/s] | final x p-p [mm] | final tilt p-p [deg] | stationary outcome |
|---|---|---:|---:|---:|---:|---:|---:|---|
| hard narrow | control off | 0/3 | 17.93 | 172.80 | 2.22 | 0.76 | 0.43 | passive drift; detach at 18.065 s |
| hard narrow | zero command | 3/3 | 11.65-13.24 | 46.15-49.49 | 1.53-1.60 | 1.55-1.82 | 0.38-0.41 | sustained rocking, seed-dependent direction |
| hard narrow | active servo hold | 3/3 | 11.60-38.07 | 170.12-180.16 | 11.19-12.74 | 5.21-6.56 | 6.15-6.89 | severe controlled rocking |
| high rolling | control off | 3/3 | 0.55 | 0.55 | 0.02 | 0.03 | 0.04 | quiet stationary reference |
| high rolling | zero command | 3/3 | 12.00-12.10 | 12.14-12.31 | 0.28-0.31 | 0.57-0.62 | 0.05-0.08 | slow control-induced drift |
| high rolling | active servo hold | 3/3 | 0.93-1.60 | 12.73-13.41 | 0.77-0.81 | 1.40-1.46 | 0.10-0.32 | bounded rocking around the target |

The high-rolling control-off row is the useful numerical noise floor: after startup it moves only 0.55 mm, ends at 0.02 mm/s mean speed, and has 0.03 mm final x peak-to-peak motion.  Integration noise and sensor noise alone therefore do not create millimetre-scale shell motion in this harness.  Hard narrow contact is different even with no actuator torque: it creeps and rocks from rest, reaches 16.55 degrees of tilt, and detaches at 18.065 s in every noise seed.  Because the control-off physics is deterministic, the seed rows repeat exactly apart from measurement noise.  A 3 s instead of 0.8 s initial settle still leaves the same instability (25.55 mm startup path, 173.72 mm operation path, detach at 15.865 s), so this is not just an initialization transient.  It remains a simulation/free-wheeling result, not a prediction for a real powered-off geared motor.

Measurement error is state-dependent rather than a fixed noise floor.  In the quiet high-rolling control-off rows, final fusion x error is only -0.00 to +0.11 mm while encoder xy error is 0.53-0.56 mm, including the lateral component the two-wheel encoder cannot measure.  Once the robot is driven into rocking by the control loop, the errors grow: zero-command rows end with 2.85-3.13 mm encoder xy error and -4.08 to -3.84 mm fusion x error in high rolling resistance, and 16.94-18.85 mm encoder xy error in hard narrow contact.  Pitch-only relative x displacement is not a fallback there: its final error is +7.10 to +7.35 mm in the high-rolling zero rows and changes sign across hard rows.  Post-detachment samples are excluded from maximum measurement errors because after detachment they no longer measure attached-state observability.

The zero-command drift is control-induced, not caused by position feedback noise.  The outer command is exactly zero for the entire operation window, yet high-rolling rows drift 12.00-12.10 mm from the operation-start position while the passive row moves 0.55 mm.  In a representative seed-601 high-rolling row the virtual-torque velocity correction is saturated at -4.03 mm/s while centering contributes about +3.2 mm/s, leaving a persistent sub-mm/s signed cascade demand rather than a true zero.  In hard narrow rows the same stationary centering/LQR/damping terms swing the reconstructed x speed demand by several mm/s.  Thus the production zero command is an active force-producing state, not a passive stop.  In hard narrow rows it retains the head and reduces operation path relative to free-wheeling, but it still ends near 1.5 mm/s rather than settling, so retention does not imply stationarity.

The active position-hold diagnostic separates measurement error from loop-induced motion.  In high rolling resistance, final fusion x error is only -0.07 to +0.04 mm, yet the shell still traverses 12.73-13.41 mm and ends with 0.77-0.81 mm/s mean speed.  The servo never emits an exactly zero normalized command (zero-command fraction 0.0): mean absolute normalized command is 0.0046-0.0049, or about 0.9-1.0 mm/s at the 0.20 m/s full scale.  The fixed minimum nonzero command and the feedback loop are therefore sufficient to create a limit cycle even when the fused position is accurate.  In hard narrow contact the same loop is destabilizing: mean command is 0.0315-0.0323 (about 6.3-6.5 mm/s full-scale), final mean shell speed is 11.19-12.74 mm/s, and final x peak-to-peak motion is 5.21-6.56 mm.  Hard zero/active rows also flip net x direction between noise seeds, so the terminal behavior is a nonlinear rocking/bistability problem rather than a stable offset.

The stationary baseline answer is therefore threefold.  First, the smooth high-rolling passive model can remain stationary to sub-millimetre precision.  Second, hard narrow free-wheeling contact is itself unstable in this model and can detach without any control input.  Third, both tested control interpretations of “stop” inject motion: zero command through stationary centering/LQR torque, and active position hold through nonzero servo feedback.  Measurement error becomes large under that motion, but the high-rolling active rows show that accurate fused measurement alone would not remove the control-induced oscillation.

## Interpretation

- The improvement is real but incomplete.  Fusing encoder odometry with pitch is a useful short-maneuver estimator, centering reduction removes a large artificial opposing speed term, and attitude-feedback yaw steering reproducibly reduces lateral drift in the tested rows.
- Accurate settled stopping is still not proven.  Even the steered rows stop 2.5-3.8 mm short along x before lateral error, high-rolling motion oscillates at several mm/s, and hard narrow terminal motion is not consistently reduced.  Even after the overspeed-braking fix, the speed-gated continuous profile commanded zero when shell-truth speed was 5.4/7.1 mm/s in high rolling resistance; post-zero attached path was 19.9/21.7 mm.
- The stopping failure is not only an absence of evidence.  The premise and stationary-start audits reproduced three mechanisms: hard narrow free-wheeling contact is passive unstable in this smooth model, zero or centering-dominated commands actively inject shell motion, and terminal encoder/fusion/pitch position loses reliable observability as that rocking grows.  Active position hold is safer than zero for head retention but remains a bounded-motion behavior rather than a settled stop.
- The stall-adaptive pitch-increment estimator is rejected.  It was the minimal cause-informed countermeasure, but it increased terminal oscillation in the tuned seed and lost hard-contact head retention in the first untuned seed.  Further fixed-gain searching is not justified by these results.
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

Run the extended continuous premise diagnostic by adding `--operation-duration-s 18.5` to the steered command.  The zero-hold and active-hold diagnostics use the same extended command plus `--zero-hold-after-s 18.5` or `--active-hold-after-s 18.5 --arrival-tolerance-mm 0.0`.

Run the stall-adaptive pitch-increment countermeasure comparison.  Repeat with `--seed-offset 600` and `--seed-offset 800` for the untuned noise seeds:

```bash
CUDA_VISIBLE_DEVICES=0 .venv/bin/python scripts/compare_closed_loop_braking.py \
  --output-dir /tmp/aida-stop-counter-pitchstall-seed200 \
  --gpu --surface smooth --jobs 4 --seed-offset 200 --save-artifacts \
  --braking-modes servo_fusion --operation-duration-s 18.5 \
  --arrival-tolerance-mm 0.0 \
  --servo-stall-hold-progress-tolerance-mm 0.2 \
  --servo-stall-hold-window-s 2.0 \
  --servo-stall-pitch-only-position \
  --servo-position-gain-per-s 2.0 --servo-velocity-damping 0.5 \
  --centering-x-gain-scale 0.5 \
  --lateral-roll-to-yaw-gain-dps-per-rad 150 \
  --lateral-terminal-fade-mm 2.0
```

Run the stationary-start baseline.  The default is all three control modes at seed offsets 200/600/800, corresponding to simulation seeds 201/601/801:

```bash
CUDA_VISIBLE_DEVICES=0 XLA_PYTHON_CLIENT_MEM_FRACTION=0.15 \
  .venv/bin/python scripts/compare_stationary_start.py \
  --output-dir /tmp/aida-stationary-start \
  --gpu --surface smooth --jobs 4 --save-artifacts
```

The initial-settle sensitivity uses the same command with `--control-modes control_off --seed-offsets 200 --settle-time-s 3.0 --jobs 2`.

Per-run NPZ, XML, and plot artifacts are not committed.
