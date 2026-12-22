# AIDA purchase handoff for university PC

Date: 2026-12-22 JST

## Current state

The production purchase decision branch is pushed to GitHub.

- Repository: `ai-shizu/aida-host-robot`
- Branch: `devin/20261222-production-purchase-decision`
- Workbook: `docs/aida-production-purchase-decision-2026-12-22.xlsx`
- Generator: `scripts/generate_production_purchase_workbook_2026-12-22.py`
- Validation JSON: `docs/aida-production-purchase-decision-2026-12-22-validation.json`
- Validation result: 51 order rows, item total 82,383 JPY, shipping estimate 8,585 JPY, landed total estimate 90,968 JPY
- Orders placed: none
- Payments made: none

## Resume on the university PC

If the repository does not exist there:

```bash
git clone git@github.com:ai-shizu/aida-host-robot.git
cd aida-host-robot
git switch devin/20261222-production-purchase-decision
```

If the repository already exists there:

```bash
cd aida-host-robot
git fetch origin
git switch devin/20261222-production-purchase-decision
git pull --ff-only
```

Open `docs/aida-production-purchase-decision-2026-12-22.xlsx`.
Use the `発注チェック` sheet for item-by-item ordering.
Use the `発注実行` sheet for supplier grouping, shipping, and order-splitting instructions.

## Ordering rules that must not be lost

1. Order RobotShop `D30V30F5` first. The checked stock was only two units, and the design requires two units.
2. Keep the Marutsu in-stock order separate from the Marutsu MAX98357A order. Mixing them delays the in-stock items.
3. Order Akizuki immediately. The final year-end shipping deadline is 2026-12-24.
4. Order MAX98357A alone through the Marutsu DigiKey order route. Domestic immediate stock was not found.
5. For Marintec `ILF-18-5A`, select cable size AWG18 and fuse capacity 5A.
6. The round Waveshare LCD is a conditional order because domestic shipping could not be confirmed. No domestic immediate-shipping equivalent was found. Its listed arrival window is 2027-01-01 to 2027-01-04, before the 2027-01-18 presentation.
7. Recheck live stock and delivery dates at checkout. Supplier stock can change after the workbook snapshot.

## Technical caution

`ILF-18-5A` is now purchased so it can be measured early. Its fit in the current 8 x 35 x 11 mm reserved volume is still physically unverified. Measure it when it arrives. If it does not fit, change the fuse and XT30 placement before printing.

## PR intent

Create an incremental PR with base `devin/1797140000-final-purchase-integration` and head `devin/20261222-production-purchase-decision`.
Do not merge without user approval.
