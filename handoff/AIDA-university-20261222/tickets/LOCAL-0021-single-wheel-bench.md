---
id: LOCAL-0021
title: Add single-wheel bench probe
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: single-wheel-bench
base_branch: main
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Add a bounded single-wheel speed probe for motor direction, encoder sign, and speed-response bring-up while sharing one bench override state with YAWBENCH.

## Done when

- [x] Controller uses one wheel-speed bench override for yaw and single-wheel probes
- [x] Serial command WHEELBENCH is available after startup
- [x] Host tests cover yaw bench compatibility and single-wheel targeting/expiry
- [x] Docs explain the command and safety bounds
- [x] Validated and merged

## PR handoff
- Branch: `single-wheel-bench`
- Commit: `2a5f2d7 Add single-wheel bench probe`
- Result: merged directly into `main` at `3aa0334`
- Validation: firmware host tests passed, including single-wheel target/expiry/clamp and no-resume-after-IMU-fault; pytest passed with 82 passed, 1 skipped, 4 subtests passed; ruff passed; npm test passed; GitHub Actions run `47527577293` completed success
