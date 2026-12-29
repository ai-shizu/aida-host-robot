# MJX RL Run #18: fine-tune Run #16 on the v3 CAD head

Run #17 retained Run #16's rewards, curriculum, seed 0, 26-input/64-hidden/3-action network, and 30M-step budget. The v3 sync (`3073e08`) changed only the nominal head and added its evaluation case. Both training logs begin with near-zero actions, consistent with training from scratch. Run #17 regressed at every shared head mass, including the original 46.16 g and 56.17 g heads, while Run #16 itself remained stable across those masses. The likely cause is a different, worse training result from starting over after the model perturbation.

The full Run #16 checkpoint was not committed. Run #18 exactly restores the deterministic Run #16 actor from its firmware export at `44567e7`, stored in `simulation/rl/warmstart/run16_aida_policy.hpp`. The critic and exploration scale were not exported. The first 20 updates train a new critic with the actor frozen; fine-tuning then uses learning rate 5e-5, entropy coefficient 0.001, initial log standard deviation -0.8, and the final full-band curriculum throughout.

Keep the v3 nominal head (58.77 g, CoM 12.58 mm), Run #16 rewards (cruise 1.35, progress 180, head-slip 9.0, detachment 220), randomization and seed 0.

```sh
bash scripts/run_mjx_rl_run18.sh --smoke
bash scripts/run_mjx_rl_run18.sh
```

The full run first evaluates the reconstructed Run #16 actor on the same five-mass suite, saving a baseline in `results/mjx_rl/cloud/run16_baseline/eval_head_mass/head_mass_suite.json`. It then trains for 80,000,000 steps.

Targets: 0/14 detachments and 0/2 emergency-stop detachments at 56.17, 58.77, 60, and 64 g; at 58.77 g, stop error <= 0.20 m and heading error <= 40 degrees.

## Wider network

Run #18 widens both actor and critic from two 64-unit hidden layers to two 256-unit hidden layers. The original Run #16 actor is embedded in the first 64 units of each layer. Added units initially have zero outgoing connections to the original second layer or action output, preserving the Run #16 deterministic actions. Only the actor is exported to firmware.

- Actor: 6,083 parameters (24,332 bytes of float32) at width 64; 73,731 parameters (294,924 bytes) at width 256.
- Multiply-accumulates per inference: 64-wide is 5,952; 256-wide is 72,960, with 128 or 512 hidden tanh operations respectively.
- Activation stack storage: 512 bytes at width 64; 2,048 bytes at width 256.
- ESP32-S3 app partition: 3,342,336 bytes. Existing differential firmware builds are about 429 KB. Control period: 10 ms.
