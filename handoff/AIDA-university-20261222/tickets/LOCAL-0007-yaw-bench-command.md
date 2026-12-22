---
id: LOCAL-0007
title: Add yaw coupling bench command and wheel telemetry
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: bringup-measurement-tooling
base_branch: main
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Add yaw coupling bench command and wheel telemetry.

## Done when

- [x] Implemented
- [x] Validated
- [x] Merged or handed off

## PR handoff
- Branch: `bringup-measurement-tooling`
- Commits: `3061893 Add yaw bench wheel-speed probe`
- Result: merged directly into `main` at `1f6b0d0`
- Validation: ruff passed; pytest passed with 72 passed, 1 skipped, 4 subtests passed; firmware host test passed; regenerated sanitized firmware binary passed with leak detection disabled on macOS; npm test and build passed; GitHub Actions run `47520241808` completed success
