---
id: LOCAL-0031
title: University git handoff archive
status: in_progress
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: devin/20261222-university-handoff-archive
base_branch: devin/20261222-aida-handoff-materials
created: 2026-12-22
updated: 2026-12-22
---

## Goal

Put the current AIDA working state into git so the user can continue from the university computer without depending on this Mac's worktrees or untracked files.

## Done when

- [ ] Existing local branches and worktrees are inventoried with exact commits and remote status
- [ ] Untracked project evidence is archived in a dedicated handoff branch without secrets, raw session tokens, unrelated personal tickets, duplicate Unicode-normalized files, or the 282MB virtualenv
- [ ] Current print/purchase/mechanical status and university setup steps are documented in the archive
- [ ] Validation and secret scans pass
- [ ] Local commits and exact push/PR handoff state are recorded here

## Notes

The user asked in-session to put everything into git for the university PC handoff. Treat this as authorization to commit and push project handoff branches, but do not create, update, merge, close, or comment on pull requests. Do not commit unrelated personal file-organization tickets. Do not commit the NFC duplicate of the already-tracked guidance PDF because the same bytes are tracked under the other Unicode normalization. Do not commit the `.venv-workbook` virtualenv.

## PR handoff

- Branch:
- Commits:
- Validation:
- Push command:
- PR intent:
