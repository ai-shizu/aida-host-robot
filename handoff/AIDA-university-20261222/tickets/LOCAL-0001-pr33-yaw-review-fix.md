---
id: LOCAL-0001
title: PR #33 yaw review fix
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: pr33
base_branch: devin/1796428223-drive-architecture-sim
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Resolve the remaining Devin Review finding on PR #33 without presenting an unsupported differential-drive yaw time.

## Done when

- [x] The misleading rigid-assembly 90 degree yaw time is removed
- [x] The comparison reports yaw authority and model boundaries instead
- [x] Tests, lint, and artifact regeneration pass
- [x] Handoff is complete

## Notes

Merged as https://github.com/ai-shizu/aida-host-robot/pull/33 with merge commit `90f2df061179a9a38ea6620d0c45c979af61e7e9`. The stale pre-fix PR body could not be edited because GitHub API/browser auth was unavailable, but the merged code and docs contain the corrected yaw-language.

The review finding was correct in substance. The original calculation subtracted shell-ground resistance from an internal reaction torque and treated shell plus chassis as one rigid assembly. That does not model the opposing torques or coupled contact dynamics. The PR now keeps the architecture conclusion but marks 90 degree yaw timing as requiring a coupled contact model.

## PR handoff

- Branch: `pr33`
- Commits: `5ad2f28 Remove unvalidated differential yaw timing`
- Validation: `.venv/bin/pytest -q` passed; `.venv/bin/ruff check simulation/drive_architectures.py compare_drive_architectures.py tests/test_drive_architectures.py` passed; `.venv/bin/python compare_drive_architectures.py` regenerated the JSON and PNG artifacts
- Push command: `cd <local-devin-root>/aida-host-robot && git push origin pr33:devin/1796428223-drive-architecture-sim`
- PR intent: update https://github.com/ai-shizu/aida-host-robot/pull/33; replacement PR body is `<local-devin-root>/tickets/handoffs/LOCAL-0001-pr33-body.md`
