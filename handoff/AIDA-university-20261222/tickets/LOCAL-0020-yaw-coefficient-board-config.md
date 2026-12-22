---
id: LOCAL-0020
title: Wire measured yaw coefficient into board config
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: yaw-coefficient-board-config
base_branch: main
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Provide a board-configured yaw_rate_to_wheel_delta value and prove that turn_to wheel targets use it.

## Done when

- [x] Board config exposes yaw coefficient constant
- [x] ESP32 controller config consumes it
- [x] Host test proves turn_to uses configured coupling
- [x] Docs identify the exact setting location
- [x] Validated and merged

## PR handoff
- Branch: `yaw-coefficient-board-config`
- Commit: `3859631 Wire yaw coefficient through board config`
- Result: merged directly into `main` at `950c38c`
- Validation: firmware host test passed including `turn_to uses configured yaw coupling`; pytest passed with 82 passed, 1 skipped, 4 subtests passed; ruff passed; npm test passed; GitHub Actions run `47526634461` completed success
