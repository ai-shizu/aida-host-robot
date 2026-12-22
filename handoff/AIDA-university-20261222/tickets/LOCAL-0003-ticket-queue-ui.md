---
id: LOCAL-0003
title: Local ticket queue click UI
status: done
owner: local-devin
repo: local-workflow
branch: none
base_branch: none
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Give the user a browser-based clickable view of the local ticket queue without using paid Devin Cloud sessions.

## Done when

- [x] Ticket cards render in a browser
- [x] Ticket status can be changed by clicking
- [x] New tickets can be created from the browser
- [x] PR handoff commands can be copied from the browser
- [x] The UI is verified in a real browser

## Notes

This is a local approximation of the Devin Bots workflow. It cannot inject items into Devin's first-party Needs you UI because there is no public API for that.

## PR handoff

- Branch: none; local workflow artifact
- Commits: none
- Validation: HTTP smoke test covered list, detail, status update, ticket creation, cleanup, and copy-command rendering; browser inspection confirmed the ticket cards and PR handoff command render at http://127.0.0.1:8765
- Push command: none
- PR intent: none
