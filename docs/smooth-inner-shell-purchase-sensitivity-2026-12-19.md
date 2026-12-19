# 滑らかな内面での購入判断感度検証（2026-12-19）

## 結論

- 購入判断は、未測定の接触・タイヤ・床転がり特性を変えても不変ではない。摩擦、接触時定数、床転がり抵抗で頭部保持と停止成否が質的に変わった。
- ただし床転がり抵抗 0.01 の条件では、滑らかな内面で正逆とも剥離なし、停止指令まで符号の正しい走行、停止後 6 s で終端速度 0.00004〜0.00033 m/s に達した。この成否は sensor noise seed 0/10/20 でほぼ同じだった。
- 硬接触だけでは 6 s 後も 0.073〜0.077 m/s で停止しなかった。磁石力を 2〜4 倍にしても、保持は伸びても制御された停止は得られなかった。したがって決定的な未測定量は、床での殻の転がり抵抗とタイヤ接触であり、磁石強化ではない。
- 現時点で最終性能承認はできない。一方で成功領域が存在し、否定条件と成功条件の分岐点が実測可能な量に絞れたため、保留 6 品は「最終機構承認」ではなく「実測用 1 台分」として購入する判断を支持する。

## 判断

| 品目 | 判断 | 根拠 |
| --- | --- | --- |
| MG12 モーター | 実測用に購入可 | 実モーターの駆動・停止応答が必要。4 輪 fallback でも同じモーターを使う。 |
| Pololu 32 mm ホイール | 実測用に購入可 | 摩擦・圧縮・接触幅が主要な未測定量であり、実物タイヤ以外では分からない。 |
| φ15×3 磁石 | 実測用に購入可 | 法線力だけでなく横力と結合剛性の実測に必要。強い磁石や N52 は追加購入しない。 |
| NTN 6800ZZ ベアリング | 実測用に購入可 | 実寸 mast 回転系での結合・ヨー抵抗・駆動試験に必要。 |
| M3×16 mast cross pin | 実測用に購入可 | mast 固定の実測治具に必要。低額で年内調達遅延を避けられる。 |
| φ3×18 coupler shear pin | 実測用に購入可 | 実寸モーター結合と駆動試験に必要。低額で年内調達遅延を避けられる。 |

これは 6 品すべてを直ちに実機仕様として確定する意味ではない。測定と検証のための 1 台分である。φ20×5 磁石、強磁石、N52、追加ローラー、予備部品はこの判断に含めない。

## 必須実測の最小構成

静止初期計測だけなら acrylic shell、Pololu wheel、φ15×3 magnet の 3 種で始められる。ただしそれでは停止性能を判断できない。今回の購入判断に必要な最小構成は次の通り。

1. **殻の床転がり抵抗**: acrylic shell を実際の展示床候補で転がし、減速または引っ張り力から rolling coefficient を測る。低反発マット、カーペット、硬い床など使用候補ごとに測る。
2. **タイヤ接触**: Pololu wheel を acrylic shell に代表荷重で押し付け、半径方向 load-displacement、接触 patch、横滑り開始力を測る。
3. **磁気結合**: φ15×3 magnet を実ギャップで、法線力および横ずれ 0/5/10/15/20 mm の横力を測る。
4. **実寸動作確認**: MG12 motor、bearing、mast pin、coupler pin を使い、正転・逆転・単発停止を実測する。これが完全な最小構成であり、1〜3 の静止計測だけでは不足する。

## 実験条件

- 内面: smooth continuous spherical interior、exact custom MJX collision
- backend: NVIDIA Tesla T4、`mjx-cuda`
- 制御: hardware-default control
- 接触評価の分離: `encoder_traction_fraction=0`、`traction_effectiveness=0`
- 時刻: 起動保持 0〜10 s、±0.5 m/s 駆動 10〜12 s、停止指令 12 s
- 初期 1 因子 matrix: 14 s まで、seed offset 0
- 延長停止確認: 18 s まで、seed offset 0/10/20
- 詳細な生値: `smooth-inner-shell-purchase-sensitivity-2026-12-19.json`

`internal_contact_time_constant_s` は実材料硬度ではなく solver/contact-compliance surrogate、`differential_tire_radial_compression_m` は実圧縮ではなく radial interference/preload surrogate、`shell_floor_rolling_friction` はタイヤ摩擦ではなく殻と床の転がり抵抗である。大きな rigid penetration はシリコーン変形そのものではなく、剛体 surrogate の数値量として扱う。

## 1 因子 matrix（14 s）

F/R は forward_stop/reverse_stop。`detach` は初回剥離、`x@stop` は停止指令時の進行方向変位、`obs` は剥離前に観測できた停止後時間、`final v` は剥離前最終速度である。停止指令前に剥離していた case の停止指令時変位は `剥離後` と明記し、走行・停止性能として使わない。

| 条件 | F/R detach [s] | F/R x@stop [mm] | F/R obs [s] | 解釈 |
| --- | ---: | ---: | ---: | --- |
| nominal | 12.01 / 11.82 | +59.4 / 剥離後 | 0.01 / 0.00 | 停止評価前または直後に剥離。 |
| wheel friction 0.3 | 12.30 / 12.20 | +33.2 / −39.8 | 0.30 / 0.20 | 保持は改善するが評価時間不足。 |
| wheel friction 1.5 | 3.88 / 3.75 | 剥離後 / 剥離後 | 0 / 0 | 起動中に剥離。 |
| contact width 0.0018 m | 11.92 / 13.12 | 剥離後 / −49.6 | 0 / 1.12 | 正逆で非対称。逆転だけ限定的。 |
| compression 0.1 mm | 12.04 / 11.87 | +57.7 / 剥離後 | 0.04 / 0 | nominal の失敗を覆さない。 |
| compression 0.3 mm | 12.10 / 11.96 | +51.8 / 剥離後 | 0.10 / 0 | nominal の失敗を覆さない。 |
| contact tc 0.01 s | none / none | +23.5 / −23.5 | 2.0 / 2.0 | 2 s 観測では保持。後述の延長では停止しない。 |
| contact tc 0.05 s | 3.01 / 2.99 | 剥離後 / 剥離後 | 0 / 0 | 起動中に剥離。 |
| rolling 0.0001 | 12.02 / 11.86 | +57.9 / 剥離後 | 0.02 / 0 | nominal の失敗を覆さない。 |
| rolling 0.01 | none / none | +28.3 / −28.2 | 2.0 / 2.0 | 保持と方向性は成立。延長確認を参照。 |
| magnet 2x | 12.29 / 12.24 | +62.6 / −67.6 | 0.29 / 0.24 | 保持は少し伸びるが停止評価不足。 |
| magnet 4x | none / none | +46.5 / −53.5 | 2.0 / 2.0 | 保持しても終端速度約 0.39 m/s で停止しない。 |

## 延長停止確認（停止後 6 s）

| 条件 | seed offset | F/R x@stop [mm] | F/R post-stop path [mm] | F/R post-stop net [mm] | F/R final speed [mm/s] |
| --- | ---: | ---: | ---: | ---: | ---: |
| rolling 0.01, tc 0.02 s | 0 | +28.3 / −28.2 | 58.9 / 58.4 | 26.6 / 26.9 | 0.23 / 0.04 |
| rolling 0.01, tc 0.02 s | 10 | +28.2 / −28.1 | 58.9 / 58.2 | 26.7 / 26.7 | 0.29 / 0.21 |
| rolling 0.01, tc 0.02 s | 20 | +28.2 / −28.0 | 58.8 / 58.3 | 26.8 / 27.0 | 0.33 / 0.12 |
| contact tc 0.01 s, rolling 0.001 | 0 | +23.5 / −23.5 | 247.8 / 252.4 | 8.7 / 9.2 | 73.1 / 76.9 |
| rolling 0.01 + contact tc 0.01 s | 0 | +19.2 / −19.3 | 31.9 / 31.8 | 11.1 / 11.3 | 0.30 / 0.23 |
| rolling 0.01 + contact tc 0.01 s | 10 | +19.1 / −19.1 | 31.7 / 32.3 | 11.1 / 11.4 | 0.37 / 0.34 |

床転がり 0.01 は剥離せず最終的にほぼ停止するが、停止指令後にも約 27 mm の net movement と 58 mm の path がある。operation 全体の最終変位は +1.1〜+1.7 mm / −1.1〜−1.4 mm で、停止後に戻る振動を含む。したがってこれは「最終的に速度がほぼ 0 になる」証拠であり、短距離で停止する証拠ではない。

硬い接触 surrogate だけでは停止しない。rolling 0.01 と硬接触を併用すると post-stop movement は減るが、どちらも未測定 surrogate に依存するため、実測なしで購入後性能を保証できない。

## 再現方法

各 row は PR の validation script を smooth surface で実行したものである。代表的な nominal 条件は次の通り。

```bash
.venv/bin/python scripts/validate_diff_drive_head_retention.py \
  --output-dir /tmp/aida-smooth-purchase-nominal \
  --gpu --inner-surface-model smooth \
  --operation-duration-s 4 --drive-before-stop-s 2 \
  --cases forward_stop reverse_stop \
  --rolling-frictions 0.001 \
  --wheel-frictions 1.0 \
  --tire-contact-half-widths 0.0035 \
  --contact-time-constants 0.02 \
  --tire-compressions 0 \
  --magnet-force-scales 1.0 \
  --encoder-traction-fraction 0 \
  --seed-offset 0
```

1 因子 matrix では上記の `--rolling-frictions`、`--wheel-frictions`、`--tire-contact-half-widths`、`--contact-time-constants`、`--tire-compressions`、`--magnet-force-scales` を JSON に記録した値へ一つだけ変更した。延長確認は `--operation-duration-s 8` に変更し、seed replication は `--seed-offset 10` または `20` を使った。T4 上では `XLA_PYTHON_CLIENT_MEM_FRACTION=0.08` を設定して複数条件を並列実行した。軌跡名には実 seed を含め、集計は `head_retention_validation_seed_offset_<offset>.json/md` にも保存されるため、同じ output dir への再実行で別 seed の結果を上書きしない。

## 限界

- 実 silicone tire の load-displacement、contact patch、摩擦、creep、rolling resistance は未測定のままである。
- 床転がり 0.01 が実展示床で実現できるかは不明である。床材を選べるなら設計変数になり得るが、現時点では仮定である。
- 成功領域でも rigid penetration が約 1.33 mm あり、実タイヤ変形として直接解釈できない。
- 3 seeds は noise fragility の確認であり統計保証ではない。
- この検証は実機既定値を変えていない。モーター制御や磁石を強化した設計提案ではない。
