---
id: LOCAL-0018
title: Sweep yaw bench wheel deltas and group analysis by condition
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: yaw-delta-sweep
base_branch: main
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Capture repeated YAWBENCH runs across signed wheel deltas and summarize coefficients per condition so asymmetry and nonlinearity are visible.

## Done when

- [x] Capture accepts a comma-separated signed wheel delta sweep
- [x] Analyzer groups episodes by commanded delta
- [x] Docs show a signed sweep command
- [x] Validated and merged

## PR handoff
- Branch: `yaw-delta-sweep`
- Commit: `febfd77 Sweep yaw bench wheel deltas by condition`
- Result: merged directly into `main` at `a771ff4`
- Validation: pytest passed with 82 passed, 1 skipped, 4 subtests passed; ruff passed; npm test passed; firmware host test passed; GitHub Actions run 119 completed success
