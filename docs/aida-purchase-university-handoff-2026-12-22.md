# AIDA purchase handoff for university PC

Date: 2026-12-23 JST

## Current state

The production purchase decision branch is pushed to GitHub.

- Repository: `ai-shizu/aida-host-robot`
- Branch: `devin/20261222-production-purchase-decision`
- PR: `#75`, base `devin/1797140000-final-purchase-integration`
- Workbook: `docs/aida-production-purchase-decision-2026-12-22.xlsx`
- Generator: `scripts/generate_production_purchase_workbook_2026-12-22.py`
- Validation JSON: `docs/aida-production-purchase-decision-2026-12-22-validation.json`
- Validation result: 50 order rows, item total 77,498 JPY, shipping/fee estimate 8,805 JPY, landed total estimate 86,303 JPY
- Head redesign branch: `devin/20261223-bb8-head-no-display` (LCD-less BB-8 head CAD/docs)
- Orders placed: none
- Payments made: none

The workbook supersedes older purchase lists and risk tables. Keep dated historical documents as evidence, but do not use them as the current order source.

## User decisions reflected in this revision

1. Use the current split-rail design: one `D30V30F5` for 5 V logic and one `D24V22F6` for 6 V servo power. Do not buy a second `D30V30F5`; the dual-D30 validation concept is rejected.
2. Remove the round Waveshare `ESP32-S3-Touch-LCD-1.28` from the head to make the exterior more BB-8-like. The XIAO camera, microphone, and ESP-NOW role remain in the current scope.
3. Buy the Kyoritsu `LF-K2828B112A` speaker.

## Resume on the university PC

If the repository does not exist there:

```bash
git clone https://github.com/ai-shizu/aida-host-robot.git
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
The quantity column in `発注チェック` is formatted as `発注数量 × 販売単位`; for example `1 × 2本組` means one retail pack containing two batteries, not twelve packs.

## Ordering rules that must not be lost

1. Split RobotShop into two orders. Put in-stock `D30V30F5` in one order and on-demand `D24V22F6` in another. RobotShop states that an order containing backordered items ships only when all items are available, so mixing them can hold the in-stock regulator.
2. Keep the Marutsu in-stock order separate from the Marutsu DigiKey ordered-item order. Mixing them delays the in-stock items.
3. Put Keystone 1047 and MAX98357A in the same Marutsu DigiKey ordered-item order. Domestic immediate stock was not found for either part.
4. Split Kyoritsu into two orders. Put in-stock Micro Lipo charger `ID:1304` in one order and the store-handled speaker in another. Kyoritsu states that mixed orders can require separate shipment and shipment-specific shipping charges.
5. Process Akizuki as early as possible on 2026-12-23. The verified official holiday closure is 2026-12-30 through 2027-01-03, reopening on 2027-01-04 at 11:00. The final Akihabara-store business day is 2026-12-29. The 2026-12-23 mail-order same-day shipping cutoff is unconfirmed, so do not treat any specific same-day deadline as verified.
6. For Marintec `ILF-18-5A`, select cable size AWG18 and fuse capacity 5A.
7. Do not order the round Waveshare LCD, PicoBlade harness, second `D30V30F5`, or tesa Kapton tape listed in the workbook's `保留・不採用` sheet.
8. Recheck live stock, shipping cutoff, shipping date, and arrival date at checkout. Supplier stock can change after the workbook snapshot.

## Technical cautions

`ILF-18-5A` is purchased so it can be measured early. Its fit in the current reserved volume is still physically unverified. PR #74 could not prove a real ILF/XT30 implementation inside the PR #73-series volume. PR #73 and PR #74 are not adopted by the current 5 V + 6 V design. Measure the fuse and XT30 assembly when it arrives, and change the placement before printing if it does not fit.

Removing the round LCD is a design change, not only a purchasing change. The head loses the face display, head IMU, and the display module's built-in battery voltage ADC. The LCD-less BB-8 head redesign is carried on branch `devin/20261223-bb8-head-no-display`: the round-display pocket is removed from the functional core, the former LCD face area is closed as a continuous smooth cosmetic shell with no aperture, bezel, or display-surface insert, and the XIAO camera/PDM microphone remain. CAD validation passes for watertight STL output, printed/reference-part interference, M2 screw clearance, and the microphone acoustic bore. Physical printing fit, XIAO-only ESP-NOW behavior, camera power consumption/brownout behavior, head mass, and battery monitoring still require hardware verification. Camera firmware now boots with streaming stopped and limits `Start` streaming to 10 seconds, but this is not yet hardware-tested. The Waveshare display node remains only as legacy reference firmware.

PR #68, the current 5 V + 6 V power-carrier CAD, is still unmerged. Printing, adoption, and merge require separate user approval.

## PR intent

PR `#75` is the incremental PR with base `devin/1797140000-final-purchase-integration` and head `devin/20261222-production-purchase-decision`.
Do not merge without user approval.
