# MJX RL sync to the v4 CAD head, and Run #16 evaluation (2026-12-29)

Branch `aida/20261229-mjx-rl-v4-cad-sync`, based on `aida/20261229-mjx-rl-v3-cad-sync` at `24792b2` (firmware policy restored to Run #16).

## Model change

The nominal head follows the v4 CAD (`aida/20261229-v4-cad`, `e389f2c`, `docs/v4_cad_verification_20261229.md`): **59.67 g**, CoM **12.82 mm** above the sphere top. The v3 nominal was 58.77 g / 12.58 mm. The head-mass evaluation suite gains `pla_v4_60g` (0.05967 kg, 0.01282 m); the existing cases (46.16 g, 56.17 g, v3 58.77 g, 60 g, 64 g) are kept. The head domain-randomization ranges are unchanged (49.4–68.5 g, CoM 10.4–14.2 mm), and both still contain the v4 nominal.

Tests: full pytest suite, 472 passed, 2 skipped (one GPU test is opt-in; the cloud_smoke header is absent).

Changed files: `simulation/rl/mjcf.py`, `simulation/rl/evaluate.py`, `tests/test_mjx_rl_env.py`, `tests/test_mjx_rl_evaluation.py`. The firmware policy `firmware/body/rl_policy/aida_policy.hpp` is unchanged (Run #16).

## Run #16 firmware policy evaluation

The policy was rebuilt from the checked-in `aida_policy.hpp`, which is byte-identical to the Run #16 export at `44567e7`. The evaluation ran on CPU (JAX CPU backend), seed 0, the full suite of 14 scenarios per head, including the 2 emergency stops.

| Case | Head (g) | CoM (mm) | Detached | E-stop detached | E-stop min margin | Stop error (m) | Heading (°) | Head yaw (°) | Success |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| design_lw_pla_46g | 46.16 | 10.40 | 0/14 | 0/2 | 0.2632 | 0.196 | 37.7 | 35.5 | 1/14 |
| pla_085_56g | 56.17 | 12.15 | 0/14 | 0/2 | 0.1432 | 0.196 | 37.3 | 36.7 | 1/14 |
| pla_v3_59g | 58.77 | 12.58 | 0/14 | 0/2 | 0.1025 | 0.194 | 34.5 | 40.2 | 1/14 |
| **pla_v4_60g** | **59.67** | **12.82** | **0/14** | **0/2** | **0.0819** | **0.196** | **35.1** | **39.7** | **1/14** |
| pla_60g | 60.00 | 12.72 | 0/14 | 0/2 | 0.0785 | 0.195 | 35.1 | 39.5 | 1/14 |
| pla_64g | 64.00 | 13.24 | 0/14 | 0/2 | 0.0121 | 0.195 | 35.9 | 36.6 | 1/14 |

The Run #16 policy does not detach at the v4 head. Its stop and heading errors are close to the 56.17 g case. The emergency-stop margin falls as the head gets heavier: 0.143 at 56.17 g, 0.082 at v4 59.67 g, and 0.012 at 64 g. It stays positive at v4.

On the shared cases, the CPU numbers differ slightly from the recorded Run #16 results, which were evaluated on the T4. For example, at 56.17 g the recorded stop error is 0.1954 m and heading 37.8°, against 0.1964 m and 37.3° here. Detachment counts match.

## Evaluating Run #18 / Run #19 on this suite

- Run #18 (256-wide MLP): `python -m simulation.rl.evaluate --checkpoint <run18>/train/checkpoint.pkl --head-mass-suite --seed 0 --output <dir>` on this branch. The evaluator infers layer sizes from the weight shapes.
- Run #19 (256-wide MLP + GRU): this branch's evaluator does not carry GRU memory, so evaluate on the Run #19 branch after merging or cherry-picking this v4 sync into it. Then run `python -m simulation.rl.evaluate --checkpoint <run19 selected>/train/checkpoint.pkl --head-mass-suite --seed 0 --output <dir>`. Leave out `--advanced-dr` for a comparison with the table above.
