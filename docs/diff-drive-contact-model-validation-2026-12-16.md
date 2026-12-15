# 差速車輪・マスト接触モデルのCAD照合と再検証(2026-12-16)

PR #63の接触モデルを実CADの寸法へ限定し、購入前判断に必要な「持続した有用な正逆走行」「通常起動」「1指令停止」「磁気頭部保持」の同時成立をシミュレーションだけで再評価した記録。購入・印刷・実機使用の承認ではない。

## 結論

**接触寸法はCADへ修正できたが、現行部品・現行制御では4条件の同時成立を示せなかった。** 修正後モデルではholdすら頭部保持に失敗し、正転・逆転・停止ケースも操作開始直後に剥離する。PR #63の旧接触モデルは頭部を保持するが、これはタイヤ幅外まで届く接触ストリップを含む結果であり、購入根拠には使えない。しかも旧モデルでも4秒の操作区間の変位は小さく、持続した有用走行の証拠にはならない。

したがって現時点で購入判断はできない。否定結果そのものも、剛体ビード内面・剛体タイヤ近似の artifact を含むため「実機不可能」の証明ではない。

## 修正した接触寸法

### 車輪

- BOM/CADどおり Pololu 32x7 mm タイヤを半径16 mm、接触半幅3.5 mmで表す
- 差速車輪の接触を中央1本の円柱へ変更し、軸方向接触範囲を `-3.5..+3.5 mm` に限定した
- PR #63の3本ストリップは中心から ±6.5 mmに置かれ、各半幅1.8 mmなので外側端は ±8.3 mmまで届いた。7 mm幅タイヤの半幅は3.5 mmなので、外側ストリップは全体がタイヤ幅外にあり、先端は4.8 mmはみ出していた
- 接触半幅、径方向圧縮、内部接触時定数は感度解析用パラメータにした。既定値はCAD包絡・圧縮なし・MuJoCo既定時定数0.02 sで、物理既定値は変更していない

### マストキャップ

- CADのslot2D形状 34.5 x 18.0 x 16.8 mm を、中央boxと両端のz軸円柱で近似した
- 連続球内面に対する解析的なピッチ接触開始角は約4.87°。PR #63の角張ったbox近似では約2.95°だった
- 端部円柱と中央boxは重なり合うため、重なり領域の接触力は二重計上され得る。絶対荷重の根拠にはできない

## マグネットなし接触診断(全体挙動ではない)

`scripts/probe_diff_drive_contact_geometry.py` はアクチュエータへ ±10 rad/sを直接ステップ入力し、実行時の磁気力モデルを呼ばない。したがって以下は接触幾何と traction の診断であり、磁気頭部保持を含む完成車挙動の予測ではない。

324条件(接触半幅1.8/3.5 mm、接触時定数0.01/0.02/0.05 s、圧縮0/0.1/0.3 mm、床転がり0.0001/0.001/0.01、車輪摩擦0.5/1.0/1.5、正逆)をCPUで swept した。各方向の指令時間は12秒である。`useful` は最後4秒で符号付き速度5 mm/s以上かつ50 mm以上進む screening threshold であり製品要件ではない。

代表値(半幅3.5 mm、圧縮なし、時定数0.02 s、床転がり0.001、車輪摩擦1.0):

| direction | x at 4 s | final x | late velocity | useful | wheel mean/max | cap mean/max | max penetration |
|---|---:|---:|---:|---|---:|---:|---:|
| forward | +10.6 mm | +11.7 mm | 0.0 mm/s | no | 28.4/28.6 N | 20.2/20.6 N | 1.24 mm |
| reverse | +21.1 mm(符号換算) | +35.2 mm(符号換算) | +0.8 mm/s | no | 28.3/28.8 N | 20.1/22.6 N | 1.52 mm |

324条件中111条件は screening threshold を通るが、その多くは1-2.4 mmの接触 penetration を伴う。penetration が0.5 mm以下の40条件では2条件だけ、0.25 mm以下の23条件では0条件だった。半径16 mmタイヤと半径4 mmビードの剛体表現でこの penetration を実材料変形と解釈することはできない。つまり、**速く動く条件ほど剛体接触の食い込みに依存している可能性が高く、正の走行結果は購入根拠にできない**。逆に、既定の硬い全幅接触で進まないことは、食い込みが接触力を大きく歪め得る条件下でも起きるため、この剛体包絡モデル内では強い否定側の証拠である。

正逆の非対称、床転がり係数に対する非単調な応答、ビード離散化への強い感度も残った。これらは物理というよりモデル離散化と接触ソルバー特性を含む。

## 静止接触荷重の妥当性

磁石なし・指令前のsettle直後の代表値(車輪摩擦1.0、床転がり0.001、forward行だが指令前の値):

| tire half width | compression | contact tc | wheel normal | cap normal | max penetration | (wheel+cap)/total weight |
|---:|---:|---:|---:|---:|---:|---:|
| 1.8 mm | 0.0 mm | 0.02 s | 6.92 N | 1.56 N | 0.479 mm | 1.26 |
| 1.8 mm | 0.0 mm | 0.05 s | 6.39 N | 0.00 N | 0.944 mm | 0.95 |
| 3.5 mm | 0.0 mm | 0.02 s | 11.05 N | 5.60 N | 0.441 mm | 2.48 |
| 3.5 mm | 0.0 mm | 0.05 s | 6.39 N | 3.69 N | 1.112 mm | 1.50 |
| 3.5 mm | 0.1 mm | 0.02 s | 11.52 N | 6.82 N | 0.422 mm | 2.73 |
| 3.5 mm | 0.3 mm | 0.05 s | 6.95 N | 3.36 N | 1.263 mm | 1.54 |

総重量は約6.71 N。内部で車輪とキャップが球殻を挟む構造なので合力が重量を超えること自体はあり得るが、全幅・硬い接触で2.5倍前後へ跳ね上がり、0.1-0.3 mmのタイヤ圧縮よりビード離散化と接触時定数の方が大きく効く。したがって**接触寸法はCAD照合できるが、接触荷重の絶対値は購入品質の根拠にならない**。キャップ近似の重なりによる二重計上も残る。

## 磁気力込み閉ループ比較

共通条件: bead数3072、起動10秒、トルクランプ10秒、操作4秒、停止ケースは操作2秒後に停止指令、`encoder_traction_fraction=0`、`tilt_damping_x_gain=0.10`。T4列は `mjx-cuda`、CPU列はMuJoCo CPU。wall timeは並列実行の影響を含む。

### CPU: PR #63旧接触モデルとの比較

| model | case | retained | first detach | operation dx | operation max tilt | operation max head lateral |
|---|---|---|---:|---:|---:|---:|
| PR63旧接触 | hold | yes | none | -0.4 mm | 2.3° | 1.2 mm |
| PR63旧接触 | forward | yes | none | +15.4 mm | 8.3° | 3.6 mm |
| PR63旧接触 | reverse | yes | none | -11.5 mm | 8.3° | 2.9 mm |
| 修正接触 | hold | no | 12.48 s | -59.4 mm | 38.3° | 141.6 mm |
| 修正接触 | forward | no | 12.64 s | -32.8 mm | 31.5° | 143.7 mm |
| 修正接触 | reverse | no | 12.46 s | -68.0 mm | 34.6° | 143.5 mm |
| 修正接触 | forward_stop | no | 12.69 s | -41.9 mm | 26.8° | 151.1 mm |
| 修正接触 | reverse_stop | no | 12.62 s | -67.3 mm | 30.7° | 131.9 mm |

停止ケースでは停止指令時刻が12.0 s、剥離が約12.6-12.7 sなので、停止後の大きなpathは剥離後漂流に支配される。修正接触のforward_stopは停止指令後path 143.5 mm、reverse_stopは159.6 mmだったが、これは正常停止性能の測定として使えない。PR63旧接触は頭部を保持し、停止指令後の純変位はforward +5.9 mm、reverse +4.3 mm、pathはそれぞれ17.0/18.9 mmだった。ただし旧接触のforward/reverse操作変位は4秒で+15.4/-11.5 mmにとどまり、有用な持続走行の証拠ではない。

### 要因切り分け

同じCPU条件で、生成XMLだけを旧/新接触へ入れ替えたablationを行った。対象はholdとforward、操作4秒。

| wheel contact | mast cap | hold | forward |
|---|---|---|---|
| corrected single cylinder | corrected capsule | detach 12.48 s | detach 12.65 s |
| corrected single cylinder | PR63 box | detach 13.45 s | detach 12.59 s |
| PR63 3 strips | corrected capsule | retained, op dx +1.3 mm | retained, op dx +9.9 mm |
| PR63 3 strips | PR63 box | retained, op dx -0.4 mm | retained, op dx +15.4 mm |

保持喪失の主因はマストキャップ capsule化ではなく、タイヤ幅外ストリップをCAD包絡の単一円柱へ直した車輪接触側にある。キャップ形状は剥離時刻へ影響するが、単独では保持を崩さなかった。つまりPR #63の保持結果は、実在しないタイヤ幅外接触による支持・安定化へ強く依存していた。

### T4再現性チェック

| parameters | case | backend | retained | first detach | operation dx | operation max tilt |
|---|---|---|---|---:|---:|---:|
| width3.5 mm, comp0, tc0.02 | forward | mjx-cuda | no | 11.435 s | -34.1 mm | 34.7° |
| width3.5 mm, comp0, tc0.02 | reverse | mjx-cuda | no | 11.455 s | -87.2 mm | 46.9° |
| width3.5 mm, comp0, tc0.02 | forward_stop | mjx-cuda | no | 11.385 s | -3.4 mm | 27.6° |
| width3.5 mm, comp0.1 mm, tc0.02 | forward | mjx-cuda | no | 11.775 s | -19.4 mm | 21.6° |
| width3.5 mm, comp0, tc0.05 | forward | mjx-cuda | no | 0.680 s | +13.7 mm(剥離後を含む) | 44.5° |
| width3.5 mm, comp0, tc0.02, rolling0.0001 | forward | mjx-cuda | no | 12.205 s | -0.7 mm | 19.6° |
| width3.5 mm, comp0, tc0.02, rolling0.01 | forward | mjx-cuda | no | 12.440 s | -7.1 mm | 22.5° |

CPUとT4で絶対値は違うが、修正接触では正転・逆転とも操作開始直後に保持へ失敗する結論は一致した。T4のforward_stopは停止指令時刻12.0 s前の11.385 sに剥離しており、停止性能の測定にはならない。0.1 mm圧縮では剥離がわずかに遅れるだけで、柔らかい接触時定数0.05 sではsettle中に剥離する。床転がり係数を0.0001/0.01へ変えても剥離は残り、床条件の不確実性だけでは保持失敗を説明できない。これらの運動量・変位は剥離後を含むため、製品走行性能として解釈しない。

## 判断を阻む残りの不確実性

1. **タイヤ接触幅と圧縮**: シリコンタイヤの実接触幅、径方向つぶれ、圧力分布が未計測。剛体円柱の半幅1.8/3.5 mmは感度代理であって実測値ではない
2. **タイヤ/アクリル摩擦とクリープ**: 公表値の範囲は広く、グリップ・クリープ・表面粗さで大きく変わる
3. **床との転がり抵抗**: 転がり抵抗と滑りの分離が不十分で、 swept 結果は単調でない
4. **内面ビード離散化**: 3072個の半径4 mm球で滑らかな内面を近似しており、 penetration・荷重・初期姿勢に強く効く。滑らかな内面接触またはビード数依存性の定量が必要
5. **マストキャップ接触**: box+円柱の重なりで接触力を二重計上し得る。磁気プリロード込みの実接触開始角・荷重配分が未検証
6. **起動初期条件と制御**: settle開始時の接触確立、実機へ静かに置く操作、LQR/頭部保持制御の再整定が未分離
7. **磁石特性**: 実ギャップでの法線力、横剛性、角度依存性はカタログ外挿であり、頭部保持限界を直接決める

## 再現コマンド

```bash
# 磁石なし接触診断(CPU)
.venv/bin/python scripts/probe_diff_drive_contact_geometry.py \
  --output-dir /tmp/contact_probe_matrix \
  --tire-contact-half-widths 0.0018 0.0035 \
  --contact-time-constants 0.01 0.02 0.05 \
  --tire-compressions 0 0.0001 0.0003 \
  --rolling-frictions 0.0001 0.001 0.01 \
  --wheel-frictions 0.5 1.0 1.5 --workers 4

# 修正モデルの磁気力込みCPU比較
.venv/bin/python scripts/validate_diff_drive_head_retention.py \
  --output-dir /tmp/cpu_corrected_nominal --bead-count 3072 \
  --rolling-frictions 0.001 --wheel-frictions 1.0 \
  --tire-contact-half-widths 0.0035 --contact-time-constants 0.02 \
  --tire-compressions 0 --magnet-force-scales 1.0 \
  --cases hold forward reverse forward_stop reverse_stop \
  --operation-duration-s 4 --drive-before-stop-s 2 \
  --encoder-traction-fraction 0 --tilt-damping-x-gain 0.10

# T4比較(例: nominal/comp0.1/soft-contactのforward、nominalのreverse/stop)
XLA_PYTHON_CLIENT_MEM_FRACTION=0.20 .venv/bin/python scripts/validate_diff_drive_head_retention.py \
  --output-dir /tmp/t4_nominal --gpu --bead-count 3072 \
  --rolling-frictions 0.001 --wheel-frictions 1.0 \
  --tire-contact-half-widths 0.0035 --contact-time-constants 0.02 \
  --tire-compressions 0 --magnet-force-scales 1.0 \
  --cases forward reverse forward_stop \
  --operation-duration-s 4 --drive-before-stop-s 2 \
  --encoder-traction-fraction 0 --tilt-damping-x-gain 0.10
```
