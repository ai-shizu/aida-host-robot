---
id: LOCAL-0030
title: Production purchase decision workbook
status: pr_ready
owner: local-devin
repo: ai-shizu/aida-host-robot
branch: devin/20261222-production-purchase-decision
base_branch: devin/1797140000-final-purchase-integration
created: 2026-12-22
updated: 2026-12-22
---

## Goal

Produce one verified Excel workbook that decides the production-unit purchase list for the 2027-01-18 AIDA demonstration, with domestic stock, year-end shipping risk, and unresolved verification items separated.

## Done when

- [x] Handoff branch, three Bot artifacts, and related unmerged PRs are reviewed without overwriting existing work
- [x] 2026-12-20 purchase table is extracted and exclusions are applied
- [x] Domestic supplier URL, model, quantities, price, stock, shipping cutoff, and arrival estimate are checked for each production part
- [x] Mechanical and electrical open questions are split into calculation-verified and physical-verification-required items
- [x] Excel workbook is generated and machine-validated
- [x] Local branch, commits, validation, push command, and PR intent are prepared for user review

## Notes

Do not order, pay, print, push, merge, close, or comment on pull requests unless the user explicitly approves. Exclude spares, 3D printer bodies, and print materials. Use owned parts only when fit is confirmed. Prefer domestic stock and domestic shipping quality.

Final workbook path: `docs/aida-production-purchase-decision-2026-12-22.xlsx`. University handoff path: `docs/aida-purchase-university-handoff-2026-12-22.md`.

The workbook contains 51 order rows. Estimated totals are 82,383 JPY for items, 8,585 JPY for shipping, and 90,968 JPY landed. All order rows have positive quantities and HTTPS URLs. ILF-18-5A changed from purchase hold to a Marintec direct order so the part can be measured before printing. Its fit in the current 8 x 35 x 11 mm volume remains physically unverified and is listed as such.

## PR handoff

- Branch: `devin/20261222-production-purchase-decision`
- Commits: `3424a40 docs: finalize production purchase workbook`; `e438eb2 docs: add university purchase handoff`; `4c45474 docs: correct handoff presentation year`
- Validation: `scripts/generate_production_purchase_workbook_2026-12-22.py` run in the local openpyxl venv returned `ok: true`, 51 rows, item total 82,383 JPY, shipping estimate 8,585 JPY, landed total estimate 90,968 JPY. Workbook readback found no blank URLs, no blank quantities, and no nonpositive quantities. `git diff --cached --check` passed before commit.
- Push command: already pushed. Remote branch is `origin/devin/20261222-production-purchase-decision` at `4c45474`.
- PR intent: Create an incremental PR with base `devin/1797140000-final-purchase-integration` and head `devin/20261222-production-purchase-decision`. The PR adds the generated Excel workbook, generator script, validation JSON, and the `openpyxl` requirement. Do not merge without user approval.
