---
id: LOCAL-0017
title: Add yaw bench settle diagnostics
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: yaw-settle-diagnostics
base_branch: main
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Expose whether YAWBENCH coefficient estimates come from a settled plateau or a still-rising transient.

## Done when

- [x] Episodes report final-window coefficient and plateau diagnostics
- [x] Aggregate telemetry summary medians repeated episode diagnostics
- [x] Docs explain when to lengthen the bench instead of trusting the coefficient
- [x] Validated and merged

## PR handoff
- Branch: `yaw-settle-diagnostics`
- Commit: `05ef531 Diagnose unsettled yaw bench coefficient estimates`
- Result: merged directly into `main` at `d367d69`
- Validation: synthetic first-order prototype showed regression/final mismatch of 1.1716 at tau 0.4s; pytest passed with 79 passed, 1 skipped, 4 subtests passed; ruff passed; npm test passed; firmware host test passed; GitHub Actions run `47524943666` completed success
