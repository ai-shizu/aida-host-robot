---
id: LOCAL-0015
title: Add yaw bench serial capture tool
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: yaw-bench-capture-tool
base_branch: main
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Automate repeated YAWBENCH serial captures while preserving raw firmware telemetry logs.

## Done when

- [x] Capture script sends bounded YAWBENCH commands and records raw serial bytes
- [x] Startup-unavailable responses are retried safely
- [x] Unit tests cover serial buffering, retry, and logging behavior
- [x] Docs connect capture, parse, and analyze steps
- [x] Validated and merged

## PR handoff
- Branch: `yaw-bench-capture-tool`
- Commit: `bdb9ee8 Add yaw bench serial capture tool`
- Result: merged directly into `main` at `a71fc9a`
- Validation: pytest passed locally with 78 passed, 1 skipped, 4 subtests passed; ruff passed; npm test passed; CLI help passed; final main GitHub Actions run `47522488869` completed success
