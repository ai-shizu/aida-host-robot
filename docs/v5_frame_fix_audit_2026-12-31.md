# AIDA v5 フレーム接合修正・再監査・スライス完了レポート（2026-12-31）

- **ブランチ**: `aida/20261231-v5-frame-fix`（`aida/20261231-v4-assembly-audit` 派生）
- **対象 STL**: `/workspace/aida-print-3mf/final_9parts_v5_20261231_stls/`（`lower_chassis` のみ再生成、他 8 部品は v4 とバイト単位で同一）
- **対象 3MF**: `/workspace/aida-print-3mf/sliced_v5_20261231/`（全 9 部品、警告 0 件、本体メッシュ 9/9 STL 一致確認済）
- **配布 ZIP**: `/workspace/aida-print-3mf/AIDA_v5_9parts_3mf_20261231.zip`（16.67 MB）
- **レンダ画像**: `/workspace/aida-print-3mf/v5_9parts_render.png`

## 1. BLOCKER-1 修正内容と選定根拠
- **選定方式**: `lower_chassis` 上面の 4 箇所の M3×10 締結ボス `(±13, ±12)` に **高さ 1.25 mm・外径 Ø9.0 mm・内径 Ø3.4 mm のスタンドオフボス**（`z = -20.50 .. -19.25 mm`）を追加し、`upper_frame` のデッキ底面をパラメトリックに `upper_frame_deck_bottom_z = frame_bottom_z + frame_standoff_height`（`-19.25 mm`）へ統一した。あわせて `lower_chassis` の `+X/-Y` XT30U エンドストップリップ高さを `1.1 → 0.7 mm`（上面 `z = -19.80 mm`）へ短縮した。
- **選定理由**:
  1. `upper_frame` の Z 座標（`-19.25 mm`）を動かさないため、**マスト高さ・軸受位置・サーボ高さ・磁石対向ギャップ（18.03 mm）が一切変化しない**。
  2. 変更対象が `aida_diff_lower_chassis` **1 部品のみ** で完結し、検証済みの他 8 部品を一切変更せずに済む。
  3. `+X/-Y` XT30U リップから `upper_frame` スピーカー張出棚までのクリアランスを `0.150 mm → 0.550 mm`（≥ 0.50 mm）へ拡大。
  4. M3×10 皿ねじ（`EA949NB-310`）締結スタックは `3.0 + 1.25 + 2.5 + 2.4(M3 ナット) = 9.15 mm ≤ 10.0 mm`（ナット先突出 `+1.45 mm`、電池ボックス余裕 `4.10 mm`）で完全適合。
  5. あわせて `DiffDriveParams` に実運用値（`motor_body_length=32.0`, `battery_box_length=86.0`, `battery_box_height=20.5`）と v3 の `lower_chassis` 補強 2 箇所（XT30U 棚 `+2 mm`・電池ストラップスロット `x=±26`）を明示固定し、v4→v5 ブーリアン差分が **スタンドオフ 4 箇所（+272.59 mm³）とリップ短縮（-5.52 mm³）のみ** であることを確認した。

## 2. 再監査結果（総合判定: **印刷・組立 OK**）
- **密着・非干渉（全 16 ペア + 購入品参照）**: `lower_chassis` ↔ `upper_frame` 4 ボスすべて隙間 **`0.000 mm`**・貫通 **`0.000 mm`**、リップ隙間 **`+0.550 mm`**。他全ペアもブロッキング干渉・浮きなし。
- **禁止フィーチャー**: 屋根窓・LCD 穴・ToF 関連すべて不在（PASS）。
- **頭部質量・重心・磁石ギャップ**: 変更なし（`59.67 g` / CoM `12.82 mm` / 磁石対向ギャップ `18.03 mm`）。
- **回帰テスト追加**: `tests/test_cad_mating_contact.py`（全組立メイトの浮き・貫通・クリアランス・磁石ギャップ・パラメトリック定義を検証）。

## 3. v5 スライス結果（Bambu Lab P1S / 0.4 mm / PLA、警告 0 件）

| # | 部品名 | 変更 | 印刷時間 | フィラメント (g) | 3MF↔STL 照合 |
|---|---|---|---:|---:|---|
| 1 | `aida_head_cosmetic_front` | v4 維持 | 1h 32m 26s | 16.46 | MATCH |
| 2 | `aida_head_cosmetic_rear` | v4 維持 | 1h 21m 32s | 14.50 | MATCH |
| 3 | `aida_head_core_m15x3` | v4 維持 | 1h 52m 31s | 27.85 | MATCH |
| 4 | `aida_head_core_rear_cover` | v4 維持 | 4m 16s | 1.51 | MATCH |
| 5 | `aida_diff_lower_chassis` | **v5 更新** | **2h 57m 19s** | **58.33** | **MATCH** |
| 6 | `aida_diff_upper_frame` | v4 維持 | 1h 32m 12s | 29.20 | MATCH |
| 7 | `aida_diff_mast_cap_m15x3` | v4 維持 | 28m 07s | 6.33 | MATCH |
| 8 | `aida_diff_mast_servo_shaft` | v4 維持 | 27m 32s | 2.58 | MATCH |
| 9 | `aida_diff_mast_horn_coupler` | v4 維持 | 12m 14s | 2.56 | MATCH |
| | **合計（9 部品）** | 1 変更 | **10h 28m 09s** | **159.32** | **9/9 MATCH** |
