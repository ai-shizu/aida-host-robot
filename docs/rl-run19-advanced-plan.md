# MJX RL Run #19: recurrent policy with stronger domain randomization

Based on Run #18 (`aida/20261229-mjx-rl-run18-v3-warmstart`, `a143de2`). Run on a separate Devin session and branch, `aida/20261229-mjx-rl-run19-advanced`. Do not modify the Run #18 session or branch.

## Policy and budget

- Warm-start from the Run #16 firmware actor (`44567e7`), widened to the same 256×2 MLP as Run #18.
- Add a 64-unit GRU that reads the current 26 onboard observations. Its residual output is added to the MLP action logits and starts at zero, so initial deterministic actions equal Run #16. PPO trains consecutive chunks of up to 16 control steps. Memory persists across rollouts and resets with the episode.
- Keep Run #16 rewards, 20 critic-warmup updates, learning rate 5e-5, and entropy coefficient 0.001.
- Budget: **240,000,000 environment steps total**, 80,000,000 for each of seeds 0, 1, and 2 (slightly more when rounded to whole updates). At 6.5k steps/s this is 10.26 h. 300M steps would take 12.82 h. Training saves and stops after 11 h at the latest, leaving time for evaluation within roughly 12 h. In sequential mode, the 11-hour training window is divided evenly among the seeds so every seed receives training time. The 256-wide Run #18 reported about 5,620 steps/s including training overhead, so the time limit may end training before all 240M steps.
- Start seed 0 and measure GPU memory after two updates. If three copies fit with a 25% margin and 1 GiB free, run the other seeds in parallel; otherwise run them sequentially.

## Domain randomization

| Item | Run #19 range | Basis |
|---|---|---|
| Floor friction | 0.70–1.30 (nominal 1.00) | MJCF floor; `simulation/yaw_coupling.py` tests 0.5×–1.5× ground friction |
| Sphere outer friction | 0.63–1.17 (0.9 × 0.70–1.30) | MJCF acrylic sphere nominal 0.9 |
| Wheel / inner-sphere friction | 0.48–1.04 (0.8 × 0.60–1.30) | Nominal 0.8; previous range 0.70×–1.20× |
| Head mass | 46–66 g | Requested envelope around the 46.16 g LW-PLA design, 56.17 g PLA, 58.77 g v3 CAD, and 64 g evaluation heads |
| Head CoM | 10.0–14.5 mm | Documented 10.4–14.2 mm envelope plus about 0.3–0.4 mm assembly tolerance |
| Motor latency | First-order wheel-command time constant 0–40 ms | `simulation/drive3d/config.py`: `motor_time_constant_s = 0.04` |
| Motor torque | 0.70×–1.20× rated 0.0343 N·m | Battery and motor variation; upper bound 0.0412 N·m remains below 0.0785 N·m stall torque |
| IMU noise | Existing noise plus additional gyro noise up to 0.020 rad/s and accelerometer noise up to 0.10 m/s² | Drive3D uses 0.005 rad/s and 0.05 m/s² |
| IMU bias | Gyro ±0.020 rad/s, accelerometer ±0.10 m/s², roll/pitch ±1° per episode | Assumed residual error after calibration; gyro bias also enters odometry |
| Magnet strength | 1.041 N × 0.85–1.15 | Nominal N35 φ15×3 magnet force in the RL environment |
| Action delay | 0, 1, or 2 control ticks (0, 10, 20 ms) | 10 ms control period; two ticks allow one missed control cycle |

The explicit MuJoCo floor/sphere contact pair uses floor friction × sphere friction, which leaves the nominal contact at 0.9. These extra episode effects apply only to Run #19 training and its additional stress evaluation. Seed selection uses the standard five-mass evaluation suite so results remain comparable with previous runs.

## ESP32-S3 inference estimate

- Base MLP: 72,960 multiply-accumulates. GRU and residual: 17,472. Total: **90,432 MAC per 10 ms control tick**.
- At 240 MHz and a conservative 10 cycles per MAC, estimated time is **3.77 ms (37.7% of 10 ms)**. Add nonlinearities: 512 MLP tanh, 64 GRU tanh, and 128 sigmoid operations; at roughly 100 cycles each this is about 0.29 ms, giving roughly 4.1 ms.
- Flash weights: (91,139 inference parameters) × 4 = 364,556 bytes, within the 3,342,336-byte app partition alongside about 429 KB of existing firmware.
- Memory: 256 bytes persistent GRU state and 2,316 bytes for local activation arrays.
- This is an estimate. Benchmark on the ESP32-S3 before deploying; do not promote if measured inference plus the rest of the control loop exceeds 10 ms.

## Commands

```sh
bash scripts/run_mjx_rl_run19.sh --smoke
bash scripts/run_mjx_rl_run19.sh
```

The runner selects the seed that meets all targets, then has the fewest detachments, then the lowest combined normalized stop and heading error.

## Targets and firmware gate

At 46.16, 56.17 (reported as 56.2), 58.77, 60, and 64 g: 0/14 detached and 0/2 emergency-stop detachments. At 58.77 g: stop error ≤ 0.15 m and heading error ≤ 30°.

Replace the firmware policy only if every target is met and the selected policy beats both Run #16 and Run #18. "Beats" means no more total detachments and no worse average stop and heading errors across shared masses, with at least one strict improvement, compared with each baseline. If Run #18 results are unavailable, leave firmware unchanged. Otherwise write only the report.

```sh
bash scripts/run_mjx_rl_run19.sh promote --out results/mjx_rl/run19 --run18-suite <Run18 head_mass_suite.json>
# Add --apply only when the gate reports eligible.
```
