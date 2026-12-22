---
id: LOCAL-0027
title: Generate purchase list PDF
status: done
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: purchase-list-pdf
base_branch: main
created: 2026-12-05
updated: 2026-12-06
---

## Goal

Generate a concise purchase-list PDF from the authoritative BOM markdown so the PDF can be regenerated instead of hand-edited.

## Done when

- [x] Generator parses purchase tables from docs/bom-order-2026-12.md
- [x] PDF includes sections A/B/C, totals, delivery risks, and shop links
- [x] Generated PDF is text-searchable and visually inspected
- [x] Validated and merged

## PR handoff

- Branch: purchase-list-pdf
- Commits: 8c2dcaf Generate purchase list PDF; merged in c717cdb
- Validation: 2 generator tests passed; full pytest 85 passed, 1 skipped, 4 subtests passed; ruff all checks passed; generated PDF inspected as 2 searchable pages with 24 links
