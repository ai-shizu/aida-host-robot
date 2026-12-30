# AIDA MJX RL Run #20 plan (2026-12-30)

Run #20 is a conservative fine-tune of the Run #16 actor (`44567e7`) on the v4 CAD head (59.67 g, CoM 12.82 mm). It keeps the exact Run #16 network width (64), fits the critic before the actor moves, anchors the actor to Run #16, and selects the best checkpoint on the head-mass suite, with Run #16 itself as a candidate.

Trainer: `simulation/rl/run20.py`. Runner: `scripts/run_mjx_rl_run20.sh`. Tests: `tests/test_mjx_rl_run20.py`.

## Why Runs #18 and #19 regressed

Both runs warm-started from Run #16 and ended worse than Run #16. Run #18 (widened 256x2 MLP, 80M steps) and Run #19 (GRU, 3 seeds) both lost heading accuracy, and Run #18 detached at 64 g.

Evidence from the Run #18 training log ([training_log.csv](rl-cloud-report-2026-12-29-run18-v3-warmstart/training_log.csv)):

| Evidence | Value | Reading |
| --- | --- | --- |
| `approx_kl` during the 20 critic warm-up updates (updates 0-19) | about 6.4e-14 | The actor really was frozen during warm-up; the warm-up itself did not change it. |
| Value loss | Run #18 mostly 1.6k-4.6k; Run #16 median 3,075 (min 1,150, max 7,691) | The large value loss is normal for this reward scale, not by itself a bug. |
| Critic explained variance at start | 0.000 | The critic is freshly initialised, because the firmware export has the actor but no critic. |
| Critic-only diagnostic, Run #18 learning rate, CPU, 64 envs | EV 0.03 after 20 updates | With Run #18's 20 warm-up updates the critic was still uninformative. |
| Same diagnostic at 10x learning rate | EV 0.084 at update 20, 0.273 at 50, 0.190 at 70 | Even 10x faster, the critic fits slowly and noisily. |
| Mean rollout reward | about -0.15 (updates 0-20), -0.25 (100-300), -0.33 (300-500), -0.68 (500-800), -1.62 (800-1200), -1.91 (1200-1600) | The policy stayed near Run #16 for a few hundred updates, then drifted away gradually. |
| Head mass | 56.17 g (Run #16 training) to 58.77 g (v3) | Not the cause: Run #16 still scores 0.194 m stop error and 34.7 deg heading at 58.77 g, with 0/14 detachments. |

Diagnosis: the most likely mechanism is that actor updates began while the critic's value estimates, and therefore the advantages, were still poor, so early policy gradients were noisy. Combined with Run #16-scale learning rate, PPO clip and exploration noise, and no constraint keeping the policy near Run #16, the actor drifted away from a policy that was already close to the best this reward gives. This is supported by the evidence above but was not isolated by a controlled ablation.

## Run #20 design

| Item | Setting | Rationale |
| --- | --- | --- |
| Network | hidden width 64, exact Run #16 actor | Avoids the widening used in Run #18; the start is exactly the Run #16 policy. |
| Critic warm-up | actor frozen; at least 30 updates, until mean EV over the last 10 updates >= 0.6, or EV improves by < 0.02 over 40 updates (plateau), or 300 updates (cap) | Start actor updates only once the critic explains returns, or once it stops improving. |
| Critic optimiser | separate Adam LR 1e-3; value loss divided by the running return variance | Faster critic fitting; the loss scale no longer depends on the reward magnitude. |
| Actor optimiser | Adam LR 1e-5, PPO clip 0.1 | Small steps away from Run #16. |
| Anchor | KL(Run #16 || current) penalty, coefficient 2.0 decaying linearly to 0.4 (20%) over the planned actor updates | Penalises drift from the frozen Run #16 actor throughout training. |
| Exploration | log-std initialised at -1.2, capped at -0.8; entropy coefficient 0 | Less noisy rollouts around the Run #16 behaviour. |
| Gradient clipping | actor and critic clipped separately at 0.5 | A large critic gradient cannot shrink the actor step, and vice versa. |
| Selection | head-mass suite every 100 actor updates; best checkpoint by (detachments, mean stop error, mean heading), Run #16 included; a gate-passing checkpoint is preferred | The final policy can never be worse than Run #16 on the selection score, and a late drift cannot replace a better earlier checkpoint. |
| Budget | default 50M steps, seed 0; stop training when elapsed + 1.5 x suite time would exceed 3.6 h | Leaves time for final evaluation, export and push before any session limit. |

## Firmware gate

A checkpoint may replace `firmware/body/rl_policy/aida_policy.hpp` only if all of the following hold on the full (non-smoke) head-mass suite:

- At 56.17, 58.77, 59.67, 60 and 64 g: 0/14 detachments and 0/2 emergency-stop detachments.
- At 58.77 g and 59.67 g: mean stop error <= 0.18 m and mean heading error <= 30 deg.
- On every shared mass (including 46.16 g): no worse than the Run #16 baseline evaluated in the same run (detachments, e-stop detachments, stop error within 0.001 m, heading within 0.1 deg).

Run #16 itself does not pass this gate (stop error about 0.194 m > 0.18 m), so keeping Run #16 is the default outcome. If the selected checkpoint is Run #16 or fails the gate, the firmware stays on Run #16.

## Expected runtime

On the T4, Run #18 trained at about 6,700 env steps/s. At that rate 50M steps take about 2.1 h, and up to 300 critic warm-up updates (about 9.8M steps) add up to about 0.4 h. Suite evaluations every 100 actor updates add further time that has not been measured on the T4. The 3.6 h budget caps training, so the run including final evaluation and export is expected to finish within about 4 h. These are estimates, not measurements of Run #20.

## Local verification (CPU, 2026-12-30)

- `VENV_DIR=/workspace/aida-mjx-rl/.venv bash scripts/run_mjx_rl_run20.sh --smoke`: finished in 6 min 12 s and ended with `AIDA_MJX_RL_CLOUD_OK`. Smoke mode uses 4 envs x 8 steps, 2 critic warm-up updates, 3 actor updates and the reduced smoke suite, so its numbers are not comparable with full evaluations.
- Full pytest: 496 tests, 0 failures, 0 errors, 2 skipped.
