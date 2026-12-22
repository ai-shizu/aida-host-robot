---
id: LOCAL-0023
title: Add body communication bridge
status: pr_ready
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: body-communication-bridge
base_branch: main
created: 2026-12-05
updated: 2026-12-06
---

## Goal

Connect body firmware to the head/server communication path without requiring the robot hardware for host-side validation.

## Scope notes

Existing docs say the body control core is implemented, but the body-side ESP-NOW peer, communication bridge, and robot-side HTTP/WebSocket client are missing. Start with the smallest host-verifiable unit: read `firmware/head/docs/wire-protocol.md`, reuse the existing wire protocol data shape, and implement the body-side command distribution that turns one MotionCommand into the body primitive plus the head MotionCue when a matching cue exists. Do not invent a parallel protocol. ESP-NOW transport and server client work are later units.

## Done when

- [x] Existing head wire protocol is inventoried and reused
- [x] Smallest body-peer message codec or bridge is host-testable
- [x] Motion command mapping into BodyController is covered by host tests
- [x] Docs state what remains hardware-dependent
- [ ] Validated and merged

## PR handoff

- Branch: body-communication-bridge
- Remote: origin/body-communication-bridge at 47e0fb3
- Commits: 47e0fb3 Add body motion command distribution bridge
- Validation: make -C firmware/body test passed; pio run -e esp32-s3-devkitc-1 succeeded; head pio test -e native 22/22 passed; full pytest 85 passed, 1 skipped, 4 subtests passed; ruff all checks passed; generated control constants current
- PR intent: Add the host-verifiable body motion distribution bridge that reuses the head wire protocol and prepares ESP-NOW transport without implementing transport yet
