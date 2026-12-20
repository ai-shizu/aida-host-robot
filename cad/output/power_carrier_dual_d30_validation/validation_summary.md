# dual D30 非対称電源キャリア検証（59.5mm幅）

**位置づけ:** 検証専用案です。現行製作図とは分離し、採用・購入・印刷・マージは保留です。
**比較表現の訂正:** 「端部強度を両立」「端部強度不足」は、ここでは端子穴FR4リガメントと銅箔の切断端余白の評価に限定します。落下・振動・疲労・実切断品質を含む実強度の証明ではありません。

## 幾何仕様

| 項目 | 値 |
| --- | ---: |
| 車輪接触間隔 | 50.00 mm（現行どおり） |
| キャリア外形x | -29.00 / +30.50 mm |
| キャリア幅 | 59.50 x 24.00 mm |
| 右側D30V30F5 | 中心x=+19.05mm、zオフセット+1.27mm、90°回転、端子列x=+27.94mm |
| 右側D30端子z | -1.27 / +1.27 / +3.81 / +6.35 / +8.89 mm、PG=(+25.40,-1.27) |

## 機械検証結果

| 項目 | 結果 | 判定 |
| --- | ---: | --- |
| 印刷部品-参照部品の干渉不合格 | 0 件 | pass |
| 参照部品同士の干渉不合格 | 0 件 | pass |
| 印刷部品同士の干渉不合格 | 0 件 | pass |
| タイヤ実包絡との最小隙間 | 2.12 mm | pass（1.50mm以上） |
| 端子パッド-ねじ頭の最小縁隙間 | 2.18 mm | pass |
| ピンヘッダ樹脂-ねじ頭の最小隙間 | 1.81 mm | pass（主列のみ2.02mm、PG樹脂まで保守的に含むと1.81mm） |
| 端子穴FR4リガメント | 公称2.06 / 切断誤差後1.56 mm | 端部余白としてpass |
| 端子銅箔の切断端余白 | 公称1.66 / 切断誤差後1.16 mm | 端部余白としてpass |
| キャリアboxの球殻隙間 | 5.05 mm | pass |
| 右D30参照boxの球殻隙間 | 2.26 mm | pass |
| +x配線包絡の球殻隙間 | 0.92 mm | pass（全高さを使う保守的包絡） |

## 半田アクセスとねじ裏面

| 項目 | 結果 |
| --- | ---: |
| 固定後に残る外面半田パッド | 28 点 |
| はんだごて先端3x15mmの最小部品マージン | 0.582 mm |
| 下部シャーシとのごて先端干渉体積 | 0.000 mm3 |
| 左D30ねじ直下の水平スクリーニング隙間 | 0.697 mm |
| 右D30ねじ直下の水平スクリーニング隙間 | 2.438 mm |

水平値は参考のスクリーニングです。絶縁判定は実測 `G-P >= 0.500mm` です。公式STEPの左下ねじ近傍参考値では `G=1.440mm`、`P=0.550mm`、上下隙間は `0.890mm` で、0.500mmに対する公称余裕は `0.390mm` です。ただし `P` はねじごとの実測最悪値ではなく、ピンヘッダ実寸・ねじ頭高さ・はんだ・個体差も未測定なので、実物判定は未完了のままです。

## 強度計算スクリーニング

50gの保守的計算では、質量上限 16.08g、ボス曲げ余裕は下側 2.39倍・上側 4.74倍、ねじ山摩擦クランプ余裕は 10.89倍でした。これは計算スクリーニングであり、タップ加工トルク・割れ・振動・落下は未検証です。

## 未判定の実測事項

- 両D30裏面で実測した `G` と最悪導電部突出 `P`、および測定誤差込みの `G-P >= 0.500mm`。
- ピンヘッダ樹脂厚・ピン長・ねじ頭高さ・印刷ボス位置。
- 右D30のPG端子を実装するか、+x配線扁平化とstrain reliefが包絡内に収まるか。
- M2タップの挿入/ストリップトルク、ボス割れ・白化・層間剥離、振動・落下。
- 切断端の実寸とバリ、車輪1回転での実測最小隙間。

## 再現コマンド

```bash
python3 cad/generate_power_carrier_dual_d30_validation.py
python3 cad/check_power_carrier_dual_d30_asymmetric.py --chassis-stl cad/output/power_carrier_dual_d30_validation/aida_diff_lower_chassis.stl --output cad/output/power_carrier_dual_d30_validation/power_carrier_assembly_check.json
python3 cad/check_power_carrier_strength.py cad/output/power_carrier_dual_d30_validation/diff_drive_validation.json cad/output/power_carrier_dual_d30_validation/power_carrier_strength_check.json
```

または一括で `python3 cad/run_power_carrier_dual_d30_validation.py`。

主な成果物は `power_carrier_mounting_drawing.svg`、`diff_drive_validation.json`、`diff_drive_layout.json`、`power_carrier_assembly_check.json`、`power_carrier_strength_check.json`、および `cad/renders/aida_diff_drive_unit_dual_d30_validation_*.png` です。
