---
id: LOCAL-0005
title: Yaw bring-up measurement kit
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: yaw-bringup-measurement-kit
base_branch: main
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Turn the yaw sensitivity model's uncertain inputs into an executable bench measurement plan for the first rolling test.

## Done when

- [x] Measurement procedures cover yaw inertia, wheel load/friction, motor torque-speed, shell-ground friction, and step response
- [x] Record templates make the required units and derived values explicit
- [x] Docs link from the yaw sensitivity report or README
- [x] Validation passes
- [x] Handoff or merge is complete

## Notes

Prioritize measurements that can be done before the 12/14 rolling test with simple tools. Do not claim that calculated parameters are final.

## PR handoff
- Branch: `yaw-bringup-measurement-kit`
- Commit: `d52875d Add yaw bring-up measurement kit`
- Result: merged directly into `main` at `b7efc23`
- Validation: `.venv/bin/ruff check src tests scripts` passed; `.venv/bin/pytest -o addopts='' -q` passed with 69 passed, 1 skipped, 4 subtests passed
- GitHub Actions: run `47518462882` completed success on `b7efc23`
