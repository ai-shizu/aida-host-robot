# AIDA MJX RL Run #20 summary

Run #20 conservatively fine-tuned the Run #16 firmware actor (`44567e7`, hidden width 64) on the v4 CAD head (59.67 g, CoM 12.82 mm above the sphere top) on a Tesla T4 (`seed=0`, `num_envs=256`, `num_steps=128`, actor LR `1e-5`, critic LR `1e-3`, PPO clip `0.1`, log-std init `-1.2` capped at `-0.8`, KL anchor decaying from `2.0` to `0.4`, 3.6 h time budget). Both `warm_start` (`source: Run #16`, `commit: 44567e7b8b0d6280ab0af8046cf98070b0f215ab`, `hidden_dim: 64`) and `critic_warmup_done` (`updates: 106`, `reason: plateau`, `explained_variance: 0.4992`) are recorded in the training log.

- smoke: False
- selected checkpoint: actor00300
- selected is Run #16: False
- gate passed by selected: False
- replace firmware: False
- critic warm-up: 106 updates, stop reason plateau (final 10-update mean EV 0.4992)
- actor updates: 700 (22,937,600 actor env steps; 26,411,008 total env steps including 106 critic warm-up updates)
- stopped by time budget: True
- wall seconds: 12151.4 (training + periodic suites)
- C++ export parity (`export_cpp` on `actor00300`): `ok=true`, `max_abs_error=1.1920929e-07`

## Firmware decision

**No checkpoint passed the firmware gate (`replace_firmware: false`), so `firmware/body/rl_policy/aida_policy.hpp` keeps the Run #16 policy and `simulation/rl/warmstart/run16_aida_policy.hpp` is unchanged.**

Selected checkpoint `actor00300` passed all detachment checks (0/14 suite detachments and 0/2 emergency-stop detachments at 56.17, 58.77, 59.67, 60.0, and 64.0 g) and improved mean heading error across the 6-mass suite from 36.27 deg (Run #16) to 35.06 deg while matching mean stop error (0.1947 m vs 0.1947 m). However, it failed five gate checks:

- 58.77 g stop error: 0.1945 m > 0.18 m
- 58.77 g heading error: 35.25 deg > 30.0 deg
- 59.67 g stop error: 0.1953 m > 0.18 m
- 59.67 g heading error: 34.35 deg > 30.0 deg
- 58.77 g no-worse-than-Run-#16 check: heading 35.25 deg vs Run #16's 34.71 deg (+0.54 deg, exceeds 0.1 deg tolerance) and stop error 0.1945 m vs 0.1939 m

Every other periodic candidate also failed the gate (`gate_pass: false`).

## Critic warm-up history

Critic warm-up ran for 106 updates with the actor frozen (`approx_kl` ~ 1.4e-13) and stopped on the plateau criterion (EV improvement < 0.02 over a 40-update window; peak single-update EV 0.6162, final 10-update mean EV 0.4992):

| Warm-up updates | Mean EV | Min EV | Max EV |
| --- | ---: | ---: | ---: |
| 0–9 | 0.0433 | 0.0001 | 0.0903 |
| 10–19 | 0.1496 | 0.0880 | 0.2008 |
| 20–29 | 0.2331 | 0.1617 | 0.3132 |
| 30–39 | 0.3233 | 0.2165 | 0.4151 |
| 50–59 | 0.4737 | 0.4143 | 0.5626 |
| 70–79 | 0.4901 | 0.3832 | 0.6032 |
| 90–99 | 0.5076 | 0.3585 | 0.6098 |
| 96–105 (stop window) | 0.4992 | 0.3004 | 0.6098 |

## Candidate summary (6-mass head suite)

| Candidate | Update | Detachments (suite + e-stop) | Mean stop error (m) | Mean heading (deg) | 58.77 g (det / stop / hdg) | 59.67 g (det / stop / hdg) | 64 g (det / stop / hdg) | Gate pass |
| --- | ---: | ---: | ---: | ---: | --- | --- | --- | --- |
| run16 | -1 | 0 | 0.1947 | 36.27 | 0 / 0.1939 m / 34.71 deg | 0 / 0.1948 m / 36.21 deg | 0 / 0.1944 m / 35.85 deg | False |
| actor00100 | 205 | 1 | 0.1956 | 35.52 | 0 / 0.1955 m / 34.29 deg | 0 / 0.1952 m / 35.12 deg | 1 / 0.1993 m / 35.77 deg | False |
| actor00200 | 305 | 0 | 0.1949 | 35.84 | 0 / 0.1960 m / 35.65 deg | 0 / 0.1951 m / 34.80 deg | 0 / 0.1942 m / 37.08 deg | False |
| actor00300 (selected) | 405 | 0 | 0.1947 | 35.06 | 0 / 0.1945 m / 35.25 deg | 0 / 0.1953 m / 34.35 deg | 0 / 0.1948 m / 35.47 deg | False |
| actor00400 | 505 | 0 | 0.1954 | 35.68 | 0 / 0.1969 m / 36.30 deg | 0 / 0.1955 m / 34.77 deg | 0 / 0.1935 m / 35.95 deg | False |
| actor00500 | 605 | 0 | 0.1956 | 36.20 | 0 / 0.1964 m / 34.63 deg | 0 / 0.1963 m / 36.15 deg | 0 / 0.1941 m / 37.32 deg | False |
| actor00600 | 705 | 0 | 0.1948 | 35.20 | 0 / 0.1950 m / 35.76 deg | 0 / 0.1954 m / 33.59 deg | 0 / 0.1935 m / 35.12 deg | False |
| actor00700 | 805 | 1 | 0.1958 | 36.29 | 0 / 0.1965 m / 36.75 deg | 0 / 0.1951 m / 35.20 deg | 1 / 0.1988 m / 35.89 deg | False |

## Per-mass comparison: Run #20 (`actor00300`) vs Run #16 baseline, Run #18, and Run #19

Each cell lists Run #16 (re-evaluated in Run #20) / Run #20 (`actor00300`) / Run #18 (`7507a56`) / Run #19 seed 0 (`2a8cb5f`). Run #18 and Run #19 did not evaluate the 59.67 g v4 head mass.

| Head (g) | Detached (of 14) | E-stop detached (of 2) | Stop error (m) | Heading (deg) |
| ---: | --- | --- | --- | --- |
| 46.16 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0.1952 / 0.1952 / 0.283 / 0.246 | 37.87 / 36.38 / 47.2 / 62.9 |
| 56.17 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0.1954 / 0.1937 / 0.282 / 0.249 | 37.80 / 34.33 / 47.9 / 61.9 |
| 58.77 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0.1939 / 0.1945 / 0.283 / 0.248 | 34.71 / 35.25 / 50.8 / 63.8 |
| 59.67 | 0 / 0 / — / — | 0 / 0 / — / — | 0.1948 / 0.1953 / — / — | 36.21 / 34.35 / — / — |
| 60.00 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0.1947 / 0.1944 / 0.282 / 0.248 | 35.20 / 34.60 / 50.8 / 63.0 |
| 64.00 | 0 / 0 / 1 / 0 | 0 / 0 / 1 / 0 | 0.1944 / 0.1948 / 0.282 / 0.250 | 35.85 / 35.47 / 51.1 / 61.7 |

Unlike Runs #18 and #19 — both of which drifted far from Run #16 (stop error 0.282–0.283 m / 0.246–0.250 m and heading 47–51 deg / 62–64 deg) — Run #20 stayed tightly anchored (`anchor_kl` ~ 1e-4), prevented policy collapse, and slightly improved mean heading (35.06 deg vs 36.27 deg) and 59.67 g heading (34.35 deg vs 36.21 deg) with 0 detachments across all 6 masses. However, the conservative updates did not move stop error below ~0.194 m or heading below ~34 deg, so the firmware gate (<= 0.18 m and <= 30 deg) was not reached.

## Artifacts

- [selection.json](rl-cloud-report-2026-12-30-run20/selection.json)
- [training_log.csv](rl-cloud-report-2026-12-30-run20/training_log.csv)
- [evaluation.json](rl-cloud-report-2026-12-30-run20/evaluation.json) and [evaluation_trajectories.png](rl-cloud-report-2026-12-30-run20/evaluation_trajectories.png)
- [head_mass_suite.json](rl-cloud-report-2026-12-30-run20/head_mass_suite.json)
- [run16_baseline_head_mass_suite.json](rl-cloud-report-2026-12-30-run20/run16_baseline_head_mass_suite.json)
- Periodic head-mass suites: `rl-cloud-report-2026-12-30-run20/periodic/eval_actor00{100..700}/head_mass_suite.json`
- Selected checkpoint (`checkpoint.pkl`) is attached as a Devin session artifact and is not committed.
