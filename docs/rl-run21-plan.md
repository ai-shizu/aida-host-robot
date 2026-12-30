# AIDA MJX RL Run #21 Plan (2026-12-30)

Branch: `aida/20261230-mjx-rl-run21` (branched from `d5bbadf`).
Firmware baseline: Run #16 actor `44567e7` in `firmware/body/rl_policy/aida_policy.hpp` (remains untouched).

## 1. Local CPU Diagnosis (Before Changing Anything)

Using `simulation/rl/env.py` (v4 nominal head 59.67 g, seed 0) and scripted/oracle controllers, we broke down Run #16's reward terms and tested whether faster driving or turning first actually scores higher under the Run #16/#20 reward.

### Run #16 baseline across both horizons (12 non-e-stop scenarios, v4 nominal 59.67 g)
| Horizon | Success | Detached | Mean stop | Mean heading | Mean speed | Worst scenario |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| 400 steps (4.0 s, old) | 1/12 (`stationary_yaw_pan`) | 0/12 | 0.1697 m (suite: 0.172 m) | 18.3° (suite: 20.5°) | 0.039 m/s | `drive_180` (0.293 m) |
| 600 steps (6.0 s, new) | 1/12 (`stationary_yaw_pan`) | 0/12 | 0.1482 m | 19.0° | 0.035 m/s | `drive_180` (0.309 m) |

*(At 58.77 g in the 400-step head-mass suite, Run #16 is 0/14 detached, 0.170 m / 19.9°, 1/12 success.)*

### Four root causes identified with hard evidence
1. **Artificial 5.5 mm lateral-offset penalty wall (`head_lateral_safe_m = 0.0055`, `head_lateral_excess_weight = 9.0`)**:
   - The magnet capture limit is `20.625 mm`, yet `head_lateral_safe_m = 5.5 mm` (27% of capture limit) applies `-9.0 * ((lat - 5.5 mm) / 5.5 mm)^2` per step.
   - On `drive_000` with a smooth, 0-detachment controller under the **old reward**:
     - `a_cmd = 0.15` (`max_spd = 0.056 m/s`, `max_lat = 5.23 mm`, `det = 0`, 4 s `dist = 0.169 m`): return **`+516.7`** (4 s) / **`+785.1`** (6 s).
     - `a_cmd = 0.25` (`max_spd = 0.094 m/s`, `max_lat = 11.98 mm`, `det = 0`, 4 s `dist = 0.088 m` — twice as close!): return **`-12.1`** (4 s) / **`+693.0`** (6 s), because `lat_pen = -596.5` alone wiped out 15× the entire `progress` reward (`+38.1`).
   - Run #16's `max_lat = 6.15–8.50 mm` was hugging this 5.5 mm penalty wall, not a real detachment boundary.
2. **Near-goal speed penalty vs hold-reward dead zone (`0.10–0.20 m`)**:
   - `near_goal_speed_penalty` (`weight = 1.8`) turned on at `dist < 0.20 m`, while `goal_stop_hold` only paid inside `0.10 m` and `goal_hold` inside `0.06 m`.
   - At `a_cmd = 0.25`, `near_spd_pen = -72.1` alone nearly matched `progress (+38.1) + cruise (+38.8) = +76.9`.
3. **`success_bonus (+40.0)` paid every step when `terminate_on_success = False`**:
   - In `env.py`, `success & (~state.done)` paid `+40.0` on every step after step 5 while holding at the goal.
   - `stationary_yaw_pan` earned `ret = 9,911.7` for Run #16 (`success_bonus` mean `+506.67` across 12 scenarios), vs `70.7–434.2` on driving scenarios — a 25×–140× return scale distortion from the 15% stationary training episodes.
4. **4.0 s (400 steps) horizon is physically too short for `drive_180`**:
   - Measured in-place turn rates: `w_cmd = 1.0` turns 180° in `219 steps` (2.19 s, `max_lat = 2.26 mm`, `det = 0`); `w_cmd = 0.8` takes `346 steps` (3.46 s).
   - After a 2.2 s 180° turn, only 1.8 s remains in a 4.0 s episode to accelerate, cover 0.30 m, and decelerate smoothly to `< 0.018 m/s`. Extending to **600 steps (6.0 s)** makes `drive_180` physically reachable without risking head detachment.
5. **Success threshold (`0.02 m`, `10°`, `0.018 m/s`, `0.35 rad/s`)**:
   - Physically sensible for a Ø120 mm tabletop robot and already achieved on `stationary_yaw_pan`. Kept unchanged for honest comparison against Run #16.

## 2. Run #21 Changes (`simulation/rl/run21.py`)

### Reward & horizon (`run21_env_config()`)
| Parameter | Run #16/#20 | Run #21 | Reason |
| --- | ---: | ---: | --- |
| `max_episode_steps` / eval `max_steps` | 400 (4.0 s) | **600 (6.0 s)** | 2.19 s 180° turn + ~3.5 s smooth drive & stop |
| `success_bonus_once` | `False` | **`True`** | One-time +40 bonus; removes 30× stationary scale distortion |
| `head_lateral_safe_m` | 5.5 mm | **10.0 mm** | 48% of 20.6 mm capture limit; removes artificial crawl wall |
| `head_lateral_excess_weight` | 9.0 | **4.0** | Keeps strong protection >10 mm without crushing safe 0.10–0.18 m/s drive |
| `near_goal_speed_penalty_distance_m` | 0.20 m | **0.10 m** | Aligned with `goal_stop_distance_m = 0.10 m` (no dead zone) |
| `near_goal_speed_penalty_weight` | 1.8 | **1.2** | Encourages braking inside 0.10 m without stalling approach |
| `brake_profile_distance_m` | 0.20 m | **0.16 m** | Longer cruise window on 0.30 m drives |
| `braking_excess_penalty_weight` | 4.5 | **2.5** | Moderate braking taper penalty |
| `cruise_zero_distance_m` | 0.08 m | **0.06 m** | Aligned with `goal_hold_distance_m = 0.06 m` |
| `cruise_speed_reward_weight` | 1.0 | **1.5** | Stronger incentive for 0.15–0.20 m/s cruise |

**Verification under Run #21 reward (`drive_000`):**
- `a_cmd = 0.15` (`0.056 m/s`, `dist = 0.115 m`): `r400 = +532.4`, `r600 = +830.8`
- `a_cmd = 0.25` (`0.094 m/s`, `dist = 0.046 m`, `det = 0`): `r400 = +656.7` (+124.3), `r600 = +1,496.4` (+665.6 / 1.8× higher)

### Training recipe (4 h T4 budget: warm-start + from-scratch)
- **Phase 1 — Warm-start seed 0 (~2.0 h budget)**:
  - Keeps Run #20's anti-collapse foundations: exact width-64 network, critic warm-up to EV plateau (`critic_lr = 1e-3`, 40–150 updates, `ev_target = 0.50`), return-variance scaling, split grad clip.
  - Relaxes KL anchor from Run #20's `2.0 -> 0.4` to **`0.30 -> 0.02`** (`anchor_floor = 0.067`), raises `actor_lr` to `3e-5`, `clip_coef = 0.15`, `init_logstd = -0.8` so the policy can leave Run #16's slow basin without 1-update collapse.
- **Phase 2 — From-scratch seed 1 (~1.7 h budget)**:
  - Fresh width-64 policy with Run #21 reward, `anchor_coef = 0.0`, `actor_lr = 1e-4`, `critic_lr = 3e-4`, `clip_coef = 0.20`, `init_logstd = -0.5`, as insurance against warm-start local-minimum trapping.
- Driver `scripts/run_mjx_rl_run21.sh` runs both phases, compares candidates under the Run #21 gate, and exports `aida_policy_run21_candidate.hpp` + `aida_policy_run21_candidate_weights.npz`.

## 3. Run #21 Gate (`gate_report_run21`)

All of the following must hold (evaluated at `max_steps = 600` against Run #16 at `max_steps = 600`):
1. **Detachment**: `0/14` detached AND `0/2` e-stop detached at ALL 6 masses: `46.16 / 56.17 / 58.77 / 59.67 / 60 / 64 g`.
2. **Target masses (`58.77 g` and `59.67 g`, 12 non-e-stop scenarios)**:
   - `non_emergency_mean_stop_position_error_m <= 0.18`
   - `non_emergency_mean_abs_heading_error_deg <= 30.0`
   - `non_emergency_success_count > Run #16` (strictly greater)
   - `non_emergency_worst_stop_position_error_m < Run #16` (strictly better)
3. **Emergency-stop braking**: no regression vs Run #16 at every shared mass (`max_braking_distance <= baseline + 5 mm`, `min_detachment_margin >= baseline - 0.01`).

**Firmware safety rule**: NEVER overwrite `firmware/body/rl_policy/aida_policy.hpp`. Commit the exported candidate `.hpp` and `.npz` to `docs/rl-cloud-report-2026-12-30-run21/` (and `firmware/body/rl_policy/aida_policy_run21_candidate.hpp` only if the gate passes).
