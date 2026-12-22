---
id: LOCAL-0014
title: Split repeated yaw bench runs into episodes
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: yaw-bench-episodes
base_branch: main
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Analyze repeated YAWBENCH runs in one telemetry CSV as separate episodes instead of treating the whole file as one run.

## Done when

- [x] Bench runs are segmented by state and timestamp gaps
- [x] Per-episode coefficient and angle are reported
- [x] Aggregate summary uses repeated trials correctly
- [x] Validated and merged

## PR handoff
- Branch: `yaw-bench-episodes`
- Commit: `89f2502 Split repeated yaw bench runs into episodes`
- Result: merged directly into `main` at `8871c53`
- Validation: pytest passed with 75 passed, 1 skipped, 4 subtests passed; ruff passed; GitHub Actions run `47522084252` completed success
