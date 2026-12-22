---
id: LOCAL-0031
title: University git handoff archive
status: pr_ready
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

- [x] Existing local branches and worktrees are inventoried with exact commits and remote status
- [x] Untracked project evidence is archived in a dedicated handoff branch without secrets, raw session tokens, unrelated personal tickets, duplicate Unicode-normalized files, or the 282MB virtualenv
- [x] Current print/purchase/mechanical status and university setup steps are documented in the archive
- [x] Validation and secret scans pass
- [x] Local commits and exact push/PR handoff state are recorded here

## Notes

The user asked in-session to put everything into git for the university PC handoff. This was treated as authorization to commit and push project handoff branches. No pull request was created, updated, merged, closed, or commented on. Unrelated personal file-organization tickets were not committed. The NFC duplicate of the already-tracked guidance PDF was not committed because the same bytes are tracked under the other Unicode normalization. The `.venv-workbook` virtualenv was not committed.

Archive contents include the purchase workbook, current print status, head production-candidate STL files, PR74 body STL files, dual-D30 validation-only STL/STEP/3dm files that were ignored in the source branch, supplier visible-text evidence, AIDA ticket snapshots, branch map, university setup instructions, and the reproducible archive builder script.

## PR handoff

- Branch: `devin/20261222-university-handoff-archive`
- Commits: `c6a0a28 docs: archive university handoff state`; plus the small ticket-state refresh commit at the current branch head
- Validation: `python3 -m py_compile scripts/build_university_handoff_archive.py` passed. `python3 scripts/build_university_handoff_archive.py` completed with 171 manifest file records and no warnings. JSON readback passed for the purchase validation, head validation, both mechanical validation files, and the manifest. Workbook readback passed with 10 sheets, 51 order-check rows, and the expected dual-D30 print boundary. High-confidence secret scan returned no matches. Local absolute path scan returned no matches. Audit archive contains no supplier raw HTML, venv paths, unrelated personal tickets, or `__pycache__`. `git diff --cached --check` passed after marking generated CAD artifacts binary. `git push --dry-run origin devin/20261222-university-handoff-archive` passed.
- Push command: already pushed with `git push -u origin devin/20261222-university-handoff-archive`
- PR intent: optional incremental PR with base `devin/20261222-aida-handoff-materials` and head `devin/20261222-university-handoff-archive`. The archive is already usable directly from the branch, so a PR is not required for the university migration.
