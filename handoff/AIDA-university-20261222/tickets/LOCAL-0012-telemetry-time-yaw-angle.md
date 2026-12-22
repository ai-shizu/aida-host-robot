---
id: LOCAL-0012
title: Telemetry timestamps and yaw angle estimate
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: telemetry-time-yaw-angle
base_branch: main
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Use firmware timestamps in telemetry and estimate yaw angle from measured yaw rate during YAWBENCH.

## Done when

- [x] Firmware telemetry includes milliseconds timestamp
- [x] Parser prefers firmware time over line-count time
- [x] Analyzer estimates yaw angle by time integration
- [x] Validated and merged

## PR handoff
- Branch: `telemetry-time-yaw-angle`
- Commit: `381d34c Timestamp telemetry and integrate yaw angle`
- Result: merged directly into `main` at `917aa6c`
- Validation: pytest passed with 74 passed, 1 skipped, 4 subtests passed; ruff passed; firmware host test passed; GitHub Actions run `47521526825` completed success
