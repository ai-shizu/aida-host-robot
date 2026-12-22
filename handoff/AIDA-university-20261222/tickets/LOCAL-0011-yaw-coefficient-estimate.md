---
id: LOCAL-0011
title: Estimate yaw coupling coefficient from bench telemetry
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: yaw-coefficient-estimate
base_branch: main
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Estimate the firmware yaw_rate_to_wheel_delta coefficient from YAWBENCH telemetry.

## Done when

- [x] Analyzer estimates coefficient with a small-yaw guard
- [x] Docs explain how to apply it
- [x] Validated and merged

## PR handoff
- Branch: `yaw-coefficient-estimate`
- Commit: `4ddcf58 Estimate yaw coupling from bench telemetry`
- Result: merged directly into `main` at `6b1fb88`
- Validation: pytest passed with 74 passed, 1 skipped, 4 subtests passed; ruff passed; GitHub Actions run `47521189253` completed success
