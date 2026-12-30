# AIDA MJX RL Run #19 (advanced) cloud report

Run #19 fine-tuned the Run #16 firmware actor (`44567e7`) with a zero-initialized 64-unit residual GRU over the 26 onboard observations, the Run #19 domain randomization, Run #16 rewards, learning rate 5e-5, entropy coefficient 0.001, and 20 critic warm-up updates, following [the plan](rl-run19-advanced-plan.md). Seeds 0, 1 and 2 trained in parallel on one Tesla T4. Every seed's `train.log` begins with `{"event": "warm_start", "source": "Run #16", "commit": "44567e7b8b0d6280ab0af8046cf98070b0f215ab"}`, so no seed trained from scratch.

## Result and firmware decision

**Run #19 does not meet the targets and does not beat Run #16 or Run #18. The gate is not eligible, and the firmware keeps the Run #16 policy.**

`bash scripts/run_mjx_rl_run19.sh promote --out results/mjx_rl/run19 --run18-suite <Run #18 head_mass_suite.json>` was run without `--apply`, and its output is in [promotion.json](rl-cloud-report-2026-12-29-run19-advanced/promotion.json). The result was `targets_met: false`, `beats_run16: false`, `beats_run18: false` and `eligible: false`, for both the recorded and the freshly re-evaluated Run #16 baseline. The Run #18 suite is taken from `docs/rl-cloud-report-2026-12-29-run18-v3-warmstart/head_mass_suite.json` on `aida/20261229-mjx-rl-run18-v3-warmstart` (commit `7507a56`) and is copied [here](rl-cloud-report-2026-12-29-run19-advanced/run18_reference_head_mass_suite.json). `firmware/body/rl_policy/aida_policy.hpp` is unchanged.

The runner selected seed 0, the only seed with no detachments. It still fails the 58.77 g accuracy targets:

| Target | Required | Run #19 seed 0 | Pass |
|---|---|---|---|
| Detached, all 5 masses | 0/14 each | 0/14 each | yes |
| E-stop detached, all 5 masses | 0/2 each | 0/2 each | yes |
| 58.77 g stop error | ≤ 0.15 m | 0.248 m | no |
| 58.77 g heading error | ≤ 30° | 63.8° | no |

Seeds 1 and 2 also fail. Seed 1 detaches 25/70 times, and seed 2 detaches once at 64 g with a 58.77 g heading error of 44.9°. Run #16 itself does not meet the plan's tighter 0.15 m / 30° targets either: it gets 0.194 m and 34.7° at 58.77 g.

## Comparison with Run #16, Run #17 and Run #18

Each cell lists Run #16 (re-evaluated in this run) / Run #19 seed 0 (selected) / Run #18 / Run #17. The Run #18 and Run #17 values come from the [Run #18 report](rl-cloud-report-2026-12-29-run18-v3-warmstart.md) on its branch and from the [Run #17 report](rl-cloud-report-2026-12-29-run17-v3-cad.md). The [original Run #16 report](rl-cloud-report-2026-12-29-run16-pla-fast-reach.md) has no 58.77 g case. At its other masses it matches the re-evaluated baseline to within 0.001 m and 0.1°.

| Head (g) | Detached | E-stop detached | Stop error (m) | Heading (°) |
| ---: | ---: | ---: | ---: | ---: |
| 46.16 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0.195 / 0.246 / 0.283 / 0.353 | 37.9 / 62.9 / 47.2 / 79.0 |
| 56.17 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0.195 / 0.249 / 0.282 / 0.356 | 37.8 / 61.9 / 47.9 / 85.3 |
| 58.77 | 0 / 0 / 0 / 1 | 0 / 0 / 0 / 0 | 0.194 / 0.248 / 0.283 / 0.358 | 34.7 / 63.8 / 50.8 / 80.0 |
| 60.00 | 0 / 0 / 0 / 1 | 0 / 0 / 0 / 0 | 0.195 / 0.248 / 0.282 / 0.362 | 35.2 / 63.0 / 50.8 / 77.0 |
| 64.00 | 0 / 0 / 1 / 2 | 0 / 0 / 1 / 1 | 0.194 / 0.250 / 0.282 / 0.358 | 35.9 / 61.7 / 51.1 / 83.4 |

These are means across the five masses. "Detachments" uses the gate's metric, which counts scenario detachments plus e-stop detachments.

| Policy | Detachments | Mean stop error (m) | Mean heading (°) |
|---|---:|---:|---:|
| Run #16 (re-evaluated) | 0 | 0.195 | 36.3 |
| Run #19 seed 0 (selected) | 0 | 0.248 | 62.7 |
| Run #19 seed 1 | 25 | 0.189 | 78.9 |
| Run #19 seed 2 | 1 | 0.195 | 46.1 |
| Run #18 | 2 | 0.282 | 49.5 |

Against Run #16, seed 0 is worse on stop error and heading. Against Run #18, seed 0 has fewer detachments and a smaller stop error but a worse heading error, so it does not "beat" Run #18 under the plan's definition. The emergency-stop detachment margin improves slightly over Run #16 at every mass (for example 0.018 vs 0.010 at 64 g), and cruise speed rises from 0.042 to 0.045 m/s.

Per-seed suites, with every per-mass `evaluation.json` and trajectory plot: [seed_0](rl-cloud-report-2026-12-29-run19-advanced/seed_0/eval_head_mass/head_mass_suite.json), [seed_1](rl-cloud-report-2026-12-29-run19-advanced/seed_1/eval_head_mass/head_mass_suite.json), [seed_2](rl-cloud-report-2026-12-29-run19-advanced/seed_2/eval_head_mass/head_mass_suite.json), [Run #16 baseline](rl-cloud-report-2026-12-29-run19-advanced/run16_baseline/eval_head_mass/head_mass_suite.json).

## Stress evaluation (selected seed, Run #19 domain randomization)

Under the advanced randomization, seed 0 detaches in 22/70 scenarios, including 1 of the 2 e-stops at 64 g. Stop error stays about 0.25 m and heading error is 64–72° ([stress suite](rl-cloud-report-2026-12-29-run19-advanced/stress_eval/head_mass_suite.json)).

| Head (g) | Detached | E-stop detached | Stop error (m) | Heading (°) |
| ---: | ---: | ---: | ---: | ---: |
| 46.16 | 0/14 | 0 | 0.246 | 66.1 |
| 56.17 | 5/14 | 0 | 0.249 | 63.7 |
| 58.77 | 4/14 | 0 | 0.253 | 69.9 |
| 60.00 | 5/14 | 0 | 0.247 | 69.1 |
| 64.00 | 8/14 | 1 | 0.243 | 71.5 |

## Training

| Seed | PPO updates | Env steps | Env steps/s after compile | Training wall time (s) |
|---|---:|---:|---:|---:|
| 0 | 1,878 | 61,538,304 | 1,784 | 39,595 |
| 1 | 1,868 | 61,210,624 | 1,778 | 39,542 |
| 2 | 1,872 | 61,341,696 | 1,783 | 39,545 |
| Total | | 184,090,624 | 5,345 | |

The plan requests 240,000,000 steps (80,000,001 per seed). All three seeds hit the 11 h deadline and logged `deadline_reached`, so training stopped at 184.1M steps (77% of the request) and saved final checkpoints. With three seeds sharing the T4, each seed ran at about 1.8k steps/s. A first launch at 20:22 JST was killed when the VM restarted at about 22:43 JST, after updates 404/388/388. `train.py` cannot resume PPO state, so the run restarted at 22:47 JST from the Run #16 warm start, and the 11 h deadline was counted from the restart.

In the [seed 0 training curves](rl-cloud-report-2026-12-29-run19-advanced/seed_0/training_curves.png), mean rollout reward drops from about 0 to about -1.0 by update 500. It partly recovers around updates 900–1,200, then falls to about -1.0 again. The training detach rate rises from about 0.10 to about 0.20 by update 750, then settles near 0.13. Curves, CSV logs and summaries for every seed are in `seed_*/`.

Evaluation first failed after training: four parallel evaluation processes ran out of T4 memory (`failed to create cublas handle`). They were the only processes that did not set `XLA_PYTHON_CLIENT_PREALLOCATE=false`. `simulation/rl/run19.py` now sets it for evaluation and adds `--eval-only`. Evaluation was rerun from the saved checkpoints with `bash scripts/run_mjx_rl_run19.sh --eval-only`, without retraining. [selection.json](rl-cloud-report-2026-12-29-run19-advanced/selection.json) shows `wall_seconds: 3261.6` for that evaluation pass.

## Artifacts

- `selection.json`, `promotion.json`, `runner_summary.md` (the runner's raw table), `orchestration_train.log`, `orchestration_eval.log`.
- `seed_{0,1,2}/`: `training_summary.json`, `training_log.csv`, `training_curves.png`, and `eval_head_mass/` (suite JSON plus per-mass `evaluation.json` and `evaluation_trajectories.png`).
- `run16_baseline/eval_head_mass/`, `stress_eval/` and `run18_reference_head_mass_suite.json`.
- Checkpoints (`seed_*/train/checkpoint.{pkl,npz}`) are stored as session artifacts and are not committed.
