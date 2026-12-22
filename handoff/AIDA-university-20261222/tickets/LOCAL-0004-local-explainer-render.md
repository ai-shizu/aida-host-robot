---
id: LOCAL-0004
title: Finish local mechanism explainer MP4 rendering
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: explainer-local-render
base_branch: main
created: 2026-12-05
updated: 2026-12-05
---

## Goal

Make the interrupted mechanism explainer render locally and produce the final MP4 and stills without relying on a cloud-session browser or system ffmpeg.

## Done when

- [x] Renderer can start or reuse a local Chrome CDP endpoint
- [x] Python-managed ffmpeg is available through repo dependencies
- [x] MP4 and representative stills render successfully
- [x] Output video is inspected and documented
- [x] Handoff is complete

## Notes

The prior cloud bot stopped while installing GPU support. The local path should use deterministic CDP frame capture, not GPU rendering.

## PR handoff

- Branch: `explainer-local-render`
- Commits: `731b05e Make explainer rendering self-contained`
- Result: merged directly into `main` at `ee45aca` after local validation, because the user explicitly authorized push and merge in-session
- Validation on merged tree: `.venv/bin/ruff check src tests scripts` passed; `.venv/bin/pytest -o addopts='' -q` passed with 68 passed, 1 skipped, 4 subtests passed; `npm test` passed 5 tests; `npm run build` passed; `scripts/sync_body_control_constants.py --check` passed; `make -C firmware/body test` passed; sanitized firmware binary passed with leak detection disabled because macOS does not support ASan leak detection
- GitHub Actions: run `47515729286` completed success on `ee45aca` with all 7 jobs green
