---
id: LOCAL-0002
title: Coupled differential yaw sensitivity model
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: yaw-coupled-model
base_branch: main
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Estimate how shell, chassis, wheel, motor-speed, and ground-contact coupling affect differential-drive yaw time without claiming a single unvalidated exact value.

## Done when

- [x] Two-inertia stick-slip sensitivity model exists
- [x] Reproduction script writes metrics and plots
- [x] Japanese report explains assumptions, sensitivity range, and required measurements
- [x] Tests and lint pass
- [x] Handoff is complete

## Notes

The model is for sensitivity analysis and experiment design. It must not present itself as a substitute for a multibody contact simulation or hardware measurement.

## PR handoff

- Branch: `yaw-coupled-model`
- Commits: `69f5abe Add coupled yaw sensitivity model`, `144c8b5 Document coupled yaw sensitivity limits`
- Result: merged directly into `main` at `ee45aca` after local validation, because the user explicitly authorized push and merge in-session
- Validation on merged tree: `.venv/bin/ruff check src tests scripts` passed; `.venv/bin/pytest -o addopts='' -q` passed with 68 passed, 1 skipped, 4 subtests passed; `npm test` passed 5 tests; `npm run build` passed; `scripts/sync_body_control_constants.py --check` passed; `make -C firmware/body test` passed; sanitized firmware binary passed with leak detection disabled because macOS does not support ASan leak detection
- GitHub Actions: run `47515729286` completed success on `ee45aca` with all 7 jobs green
