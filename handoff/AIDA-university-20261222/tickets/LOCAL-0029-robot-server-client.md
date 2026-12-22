---
id: LOCAL-0029
title: Add robot-side server client
status: backlog
owner: local-devin
repo: ai-shizu/aida-host-robot
branch:
base_branch: main
created: 2026-12-06
updated: 2026-12-06
---

## Goal

Connect the robot body to the server decision layer so server motion commands become BodyMotionDistribution inputs and robot telemetry can return to the server.

## Done when

- [ ] Server transport contract is inventoried and reused
- [ ] Robot-side client maps server motion commands into MotionCommand without duplicating the wire protocol
- [ ] Command validation and reconnect behavior are specified
- [ ] Host-testable parsing or mapping is covered
- [ ] Hardware-dependent Wi-Fi integration is documented separately

## PR handoff

- Branch:
- Commits:
- Validation:
- Push command:
- PR intent:
