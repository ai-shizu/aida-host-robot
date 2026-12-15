# 差速車輪・マスト接触モデルのCAD照合と再検証(2026-12-16)

PR #63の接触モデルを実CADの寸法へ限定し、購入前判断に必要な「持続した有用な正逆走行」「通常起動」「1指令停止」「磁気頭部保持」の同時成立をシミュレーションだけで再評価した記録。購入・印刷・実機使用の承認ではない。

## 結論

**接触寸法はCADへ修正できたが、現行部品と実機既定制御では4条件の同時成立を示せなかった。** 修正後モデルのT4 nominal条件では、実機既定の`tilt_damping_x_gain=0`でも10秒の通常起動自体は全ケースで保持したが、hold/forward/reverseは操作開始後約2秒で剥離した。forwardは+44.0 mm、reverseは-13.9 mmで剥離した。forward_stopは停止指令までは保持したが0.195 s後に剥離して正常停止せず、reverse_stopは停止指令前に剥離したため停止性能は判定不能である。PR #63の旧接触モデルは頭部を保持するが、これはタイヤ幅外まで届く接触ストリップを含む結果であり、購入根拠には使えない。しかも旧モデルでも4秒の操作区間の変位は小さく、持続した有用走行の証拠にはならない。

接触幅1.8 mmまたは接触時定数0.05 sの感度条件ではT4でも起動中1.045/0.680 sに剥離したため、nominal条件で見えた通常起動の保持は未計測の接触状態へ敏感である。内面ビード数の追加確認では、静止荷重は12288個まででも収束を示せず、T4では768/3072/6144で起動保持の成否・剥離時刻・停止判定可能性が変わった。768/3072/6144のいずれでも頭部保持と停止は同時に成立しなかったが、定量的な否定はビード近似誤差に支配される。したがって現時点で購入判断はできない。否定結果そのものも、剛体ビード内面・剛体タイヤ近似の artifact を含むため「実機不可能」の証明ではない。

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
- capsule近似は差速2輪モデルだけに適用し、既定cross4モデルの従来box端近似は変えていない

## マグネットなし接触診断(全体挙動ではない)

`scripts/probe_diff_drive_contact_geometry.py` はアクチュエータへ ±10 rad/sを直接ステップ入力し、実行時の磁気力モデルを呼ばない。したがって以下は接触幾何と traction の診断であり、磁気頭部保持を含む完成車挙動の予測ではない。

324条件(接触半幅1.8/3.5 mm、接触時定数0.01/0.02/0.05 s、圧縮0/0.1/0.3 mm、床転がり0.0001/0.001/0.01、車輪摩擦0.5/1.0/1.5、正逆)をCPUで swept した。各方向の指令時間は12秒である。`useful` は最後4秒で符号付き速度5 mm/s以上かつ50 mm以上進む screening threshold であり製品要件ではない。

代表値(半幅3.5 mm、圧縮なし、時定数0.02 s、床転がり0.001、車輪摩擦1.0):

| direction | x at 4 s | final x | late velocity | useful | wheel mean/max | cap mean/max | max penetration |
|---|---:|---:|---:|---|---:|---:|---:|
| forward | +10.6 mm | +11.7 mm | 0.0 mm/s | no | 28.4/28.6 N | 20.2/20.6 N | 1.24 mm |
| reverse | +21.1 mm(符号換算) | +35.2 mm(符号換算) | +0.8 mm/s | no | 28.3/28.8 N | 20.1/22.6 N | 1.52 mm |

324条件中107条件は screening threshold を通る。ただし全物理stepで追跡した penetration 最大値は全条件で0.675 mm以上(中央値1.39 mm)あり、0.5 mm以下の条件は1つもない。`useful`条件の中央値は2.36 mmで、非useful条件の1.26 mmより大きい。特に接触時定数0.05 sや車輪摩擦1.5で`useful`率が高く、正の走行結果は柔らかい接触・大きな食い込み・未計測摩擦へ強く依存する。半径16 mmタイヤと半径4 mmビードの剛体表現でこの penetration を実材料変形と解釈することはできない。したがって**正の走行結果は購入根拠にできない**。逆に、既定の硬い全幅接触で進まないことは、食い込みが接触力を大きく歪め得る条件下でも起きるため、この剛体包絡モデル内では強い否定側の証拠である。

正逆の非対称、床転がり係数に対する非単調な応答、ビード離散化への強い感度も残った。これらは物理というよりモデル離散化と接触ソルバー特性を含む。

## 静止接触荷重の妥当性

磁石なし・指令前のsettle直後の代表値(車輪摩擦1.0、床転がり0.001、forward行だが指令前の値):

| tire half width | compression | contact tc | wheel normal | cap normal | settle penetration | (wheel+cap)/total weight |
|---:|---:|---:|---:|---:|---:|---:|
| 1.8 mm | 0.0 mm | 0.02 s | 5.10 N | 0.83 N | 0.479 mm | 0.88 |
| 1.8 mm | 0.0 mm | 0.05 s | 4.02 N | 0.00 N | 0.944 mm | 0.60 |
| 3.5 mm | 0.0 mm | 0.02 s | 5.31 N | 0.41 N | 0.441 mm | 0.85 |
| 3.5 mm | 0.0 mm | 0.05 s | 5.04 N | 0.72 N | 1.112 mm | 0.86 |
| 3.5 mm | 0.1 mm | 0.02 s | 5.39 N | 0.46 N | 0.422 mm | 0.87 |
| 3.5 mm | 0.3 mm | 0.05 s | 5.67 N | 0.89 N | 1.263 mm | 0.98 |

総重量は約6.71 N。車輪+キャップの法線力の単純和は重量と同じ程度だが、接触方向には水平成分があり、床が外部支持を受け持つため、この比だけでは荷重配分を検証できない。0.8 s settleは完全には収束していないが、全幅・圧縮なし・時定数0.02 sではsettle 0.8/2/4 sで車輪5.31/5.60/5.70 N、キャップ0.41/0.58/0.67 N、penetration 0.441/0.441/0.424 mmとなり、少なくとも桁は安定している。それでも0.42-1.26 mmの剛体penetrationへ依存し、0.1-0.3 mmのタイヤ圧縮よりビード離散化と接触時定数の方が大きく効く。したがって**接触寸法はCAD照合できるが、接触荷重の絶対値は購入品質の根拠にならない**。キャップ近似の重なりによる二重計上も残る。

## 内面ビード分割数の近似誤差

設計幅3.5 mm、圧縮なし、接触時定数0.02 s、床転がり0.001、車輪摩擦1.0、磁石scale1.0、実機既定`tilt_damping_x_gain=0`を固定し、内面ビード数だけを変えた。ここでの radial gap は、理想球内面を超えて放射方向へ進んだ光線が最も近い接ビード表面へ当たるまでの幾何proxyであり、タイヤ接触パッチ全体の厳密な clearance ではない。ビードは半径4 mm球を理想内面へ接するように置くため、有限個数では連続面ではなく点状支持になる。

| beads | ray coverage | radial gap median/p95/max | settle wheel normal | settle cap normal | settle penetration | direct probe useful |
|---:|---:|---:|---:|---:|---:|---|
| 768 | 0.525 | 1.118/2.998/3.804 mm | 7.011 N | 0.000 N | 0.548 mm | forward/reverseともyes |
| 1536 | 0.934 | 0.975/2.629/3.891 mm | 5.169 N | 0.224 N | 0.392 mm | forwardのみyes |
| 3072 | 1.000 | 0.485/1.166/2.248 mm | 5.314 N | 0.410 N | 0.441 mm | 両方向no |
| 6144 | 1.000 | 0.233/0.516/0.760 mm | 5.389 N | 0.692 N | 0.366 mm | 両方向no |
| 12288 | 1.000 | 0.114/0.261/0.351 mm | 9.443 N | 4.512 N | 0.478 mm | 両方向no |

読み取れること:

- 768/1536では光線proxyでも内面の一部がビードで覆われず、最大3.8-3.9 mmの隙間がある。少ないビード数でdirect probeが`useful`になるのは、粗い点状支持を乗り越えるartifactとして扱う。
- 既定3072でray coverageは1.0になるが、局所的には最大2.248 mmの隙間が残る。12288でも最大0.351 mmで、設計プリロード0.1 mmと同じ桁かそれ以上であり、settle penetration 0.478 mmと同じ桁である。したがって連続内面への数値収束は示せていない。
- settle荷重は収束しない。wheel normalは7.011→5.169→5.314→5.389→9.443 N、cap normalは0.000→0.224→0.410→0.692→4.512 Nと変わる。これは物理荷重の実測ではなく、点接触数・接触確立位置・剛体penetrationの変化を含む。cap normalにはbox+円柱の重なりによる二重計上も残る。したがって静止荷重の絶対値は実機なしの数値計算だけでは絞れない。

受動settleでも分割数効果は大きい。零入力・braked wheelで8秒観測したとき、settle直後/最終roll-pitchと最大head lateralは、768個で8.65°/4.80°/133.0 mm、1536個で1.54°/6.31°/143.1 mm、3072個で6.26°/14.25°/9.0 mm、6144個で1.26°/2.67°/1.8 mm、12288個で0.58°/0.89°/1.0 mmだった。少ない分割数でのhead lateralは剥離 threshold を大きく超える一方、3072と6144では初期姿勢が非単調に変わる。Fibonacci配置の位相と点接触確立位置の影響なので、単純な1/N収束として外挿しない。

T4の磁気力込みclosed-loopでは、計算量を抑えるためforward_stopとreverse_stopだけを768/3072/6144で比較した。起動10秒、停止指令12.0 s、実機既定gain0である。

| beads | case | 通常起動の保持 | first detach | x at stop | speed at stop | post-stop path/net | 停止判定 |
|---:|---|---|---:|---:|---:|---:|---|
| 768 | forward_stop | no | 0.315 s | +43.9 mm | 54.5 mm/s | 69.6/7.7 mm | 判定不能(停止前剥離) |
| 768 | reverse_stop | no | 0.320 s | +0.7 mm | 27.0 mm/s | 45.9/13.3 mm | 判定不能(停止前剥離) |
| 3072 | forward_stop | yes | 12.195 s | +25.4 mm | 63.5 mm/s | 290.6/67.0 mm | 評価可能だが停止失敗 |
| 3072 | reverse_stop | yes | 11.830 s | -16.3 mm | 118.2 mm/s | 275.1/41.4 mm | 判定不能(停止前剥離) |
| 6144 | forward_stop | yes | 11.790 s | +15.0 mm | 146.9 mm/s | 341.0/42.2 mm | 判定不能(停止前剥離) |
| 6144 | reverse_stop | no | 7.015 s | -34.2 mm | 223.6 mm/s | 411.3/51.8 mm | 判定不能(停止前剥離) |

この限定的なT4比較では、どの分割数でも頭部保持と停止を同時に成立させられなかったという否定的な大筋は変わらなかった。ただし、起動保持の成否・剥離時刻・停止判定可能性は分割数で変わる。768では両方向とも起動直後0.32 sに剥離し、3072では両方向とも起動を通るが操作/停止で剥離し、6144ではforwardは起動を通りreverseは起動中7.015 sに剥離した。したがって**頭部離脱の定量的な結論はビード近似誤差に支配されており、購入判断に使える収束解ではない**。

数値上の限界と実測でしか絞れない部分は分ける。数値側では、連続内面を tangent beads で近似する限り、低分割数の穴・高分割数でも残る0.1 mm級のray gap・点数増加に伴う多点接触の荷重再配分が残る。12288まででも静止荷重の収束を示せない以上、さらに重いclosed-loop sweepを増やしても購入根拠にはならない。次に必要な最小限の実測は、実内面または同材アクリル球面へ実タイヤを代表プリロードで押し付けたときの**径方向荷重-変位関係と接触斑幅**である。これはタイヤ圧縮・実接触幅・剛体penetration代理の切り分けに直接効く。内面そのものの近似誤差を実機へ写すには、同じ部品で接触帯の半径方向うねり/真円度を測ることが最小追加計測である。摩擦・床転がり・磁石横剛性はその後の独立計測であり、今回のビード誤差だけでは分離できない。

## 磁気力込み閉ループ比較

共通条件: bead数3072、起動10秒、トルクランプ10秒、操作4秒、停止ケースは操作2秒後に停止指令、`encoder_traction_fraction=0`。T4列は `mjx-cuda`、CPU列はMuJoCo CPU。wall timeは並列実行の影響を含む。`tilt_damping_x_gain=0.10`の表はPR #63検証条件を引き継いだ制御感度diagnosticであり、実機既定ではない。実機既定は`0`であり、nominal条件をT4で別途記録した。

### T4: 実機既定`tilt_damping_x_gain=0`のnominal条件

幅3.5 mm、圧縮なし、接触時定数0.02 s、床転がり0.001、車輪摩擦1.0。停止指令時刻は12.0 s、操作開始は10.0 s。`x at 2 s`は操作開始2秒後のx変位、`x at detach`は初回剥離時の操作開始からのx変位である。最終時刻までの変位は剥離後漂流を含むため、ここでは製品走行性能として使わない。

| case | 通常起動の保持 | first detach | 走行・停止の記録 | 停止判定 |
|---|---|---:|---|---|
| hold | yes | 12.175 s | 駆動指令なしでも操作開始2.175 s後に剥離 | n/a |
| forward | yes | 12.500 s | x at 2 s +30.3 mm、x at detach +44.0 mm。4秒持続せず剥離 | n/a |
| reverse | yes | 11.985 s | x at 2 s -13.9 mm、x at detach -13.9 mm。4秒持続せず剥離 | n/a |
| forward_stop | yes | 12.195 s | 停止指令時x +25.4 mm、速度63.5 mm/s。停止指令0.195 s後に剥離し、指令後path 290.6 mm/net 67.0 mm | 失敗 |
| reverse_stop | yes | 11.830 s | 停止指令0.170 s前に剥離 | 判定不能 |

実機既定0ではnominal T4条件の通常起動は通るが、操作後の磁気頭部保持・持続走行・単発停止は同時に成立しない。forward_stopは停止指令時点まで保持したため評価可能だが失敗であり、reverse_stopは停止指令前剥離なので停止性能そのものは判定不能と区別する。

### 実機既定0の接触・床感度

T4では代表条件として狭い接触幅・柔らかい接触・低い床転がりをforwardで確認した。CPUでは同じ実機既定0で広めのone-off感度も記録した。CPU値はbackend差の影響を含む参考値であり、同じ条件にT4値がある場合はT4値を優先する。

| parameter row | backend | first detach | 判定 |
|---|---|---:|---|
| width1.8 mm, comp0, tc0.02, rolling0.001 | mjx-cuda | 1.045 s | 起動中に剥離 |
| width3.5 mm, comp0, tc0.05, rolling0.001 | mjx-cuda | 0.680 s | 起動中に剥離 |
| width3.5 mm, comp0, tc0.02, rolling0.0001 | mjx-cuda | 11.835 s | 起動は保持、操作後剥離 |
| width3.5 mm, comp0.1 mm, tc0.02, rolling0.001 | CPU | 12.115 s | 起動は保持、操作後剥離 |
| width3.5 mm, comp0, tc0.01, rolling0.001 | CPU | 11.830 s | 起動は保持、操作後剥離 |
| width3.5 mm, comp0, tc0.05, rolling0.001 | CPU | 0.655 s | 起動中に剥離 |
| width3.5 mm, comp0, tc0.02, rolling0.0001 | CPU | 5.960 s | 起動中に剥離 |
| width3.5 mm, comp0, tc0.02, rolling0.01 | CPU | 12.100 s | 起動は保持、操作後剥離 |
| width1.8 mm, comp0, tc0.02, rolling0.001 | CPU | 0.640 s | 起動中に剥離 |

狭い接触幅と柔らかい接触ではT4/CPUとも起動中に剥離する。低い床転がりではT4では起動を通り操作後に剥離、CPUでは起動中に剥離と分かれたため、床条件とbackend/接触ソルバー差の結合も購入前に残る不確実性である。各感度条件は少なくともforwardの保持で失敗した。

### CPU: PR #63旧接触モデルとの比較(検証用減衰0.10)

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

### T4再現性チェック(検証用減衰0.10)

| parameters | case | backend | retained | first detach | operation dx | operation max tilt |
|---|---|---|---|---:|---:|---:|
| width3.5 mm, comp0, tc0.02 | forward | mjx-cuda | no | 11.435 s | -34.1 mm | 34.7° |
| width3.5 mm, comp0, tc0.02 | reverse | mjx-cuda | no | 11.455 s | -87.2 mm | 46.9° |
| width3.5 mm, comp0, tc0.02 | forward_stop | mjx-cuda | no | 11.385 s | -3.4 mm | 27.6° |
| width3.5 mm, comp0.1 mm, tc0.02 | forward | mjx-cuda | no | 11.775 s | -19.4 mm | 21.6° |
| width3.5 mm, comp0, tc0.05 | forward | mjx-cuda | no | 0.680 s | +13.7 mm(剥離後を含む) | 44.5° |
| width3.5 mm, comp0, tc0.02, rolling0.0001 | forward | mjx-cuda | no | 12.205 s | -0.7 mm | 19.6° |
| width3.5 mm, comp0, tc0.02, rolling0.01 | forward | mjx-cuda | no | 12.440 s | -7.1 mm | 22.5° |

この表は実機既定ではない検証用減衰0.10のbackend/感度diagnosticである。CPUとT4で絶対値は違うが、修正接触では正転・逆転とも操作開始直後に保持へ失敗する結論は一致した。T4のforward_stopは停止指令時刻12.0 s前の11.385 sに剥離しており、この条件では停止性能の測定にはならない。0.1 mm圧縮では剥離がわずかに遅れるだけで、柔らかい接触時定数0.05 sではsettle中に剥離する。床転がり係数を0.0001/0.01へ変えても剥離は残り、床条件の不確実性だけでは保持失敗を説明できない。これらの運動量・変位は剥離後を含むため、製品走行性能として解釈しない。

## 判断を阻む残りの不確実性

1. **タイヤ接触幅と圧縮**: シリコンタイヤの実接触幅、径方向つぶれ、圧力分布が未計測。剛体円柱の半幅1.8/3.5 mmは感度代理であって実測値ではない
2. **タイヤ/アクリル摩擦とクリープ**: 公表値の範囲は広く、グリップ・クリープ・表面粗さで大きく変わる
3. **床との転がり抵抗**: 転がり抵抗と滑りの分離が不十分で、 swept 結果は単調でない
4. **内面ビード離散化**: 3072個の半径4 mm球で滑らかな内面を近似しており、 penetration・荷重・初期姿勢に強く効く。768/3072/6144のT4では起動保持の成否・剥離時刻・停止判定可能性が変わり、静止荷重は12288個まででも収束を示さなかった。したがって頭部離脱の定量は購入判断に使えず、連続内面接触モデルか、実内面での荷重-変位・接触斑・半径方向うねり計測が必要
5. **マストキャップ接触**: box+円柱の重なりで接触力を二重計上し得る。磁気プリロード込みの実接触開始角・荷重配分が未検証
6. **起動初期条件と制御**: settle開始時の接触確立、実機へ静かに置く操作、LQR/頭部保持制御の再整定が未分離。検証用減衰0.10と実機既定0は分離したが、接触条件との相互作用やCPU/MJX backend差は残る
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

# 修正モデルの磁気力込みCPU比較(検証用減衰0.10)
.venv/bin/python scripts/validate_diff_drive_head_retention.py \
  --output-dir /tmp/cpu_corrected_nominal --bead-count 3072 \
  --rolling-frictions 0.001 --wheel-frictions 1.0 \
  --tire-contact-half-widths 0.0035 --contact-time-constants 0.02 \
  --tire-compressions 0 --magnet-force-scales 1.0 \
  --cases hold forward reverse forward_stop reverse_stop \
  --operation-duration-s 4 --drive-before-stop-s 2 \
  --encoder-traction-fraction 0 --tilt-damping-x-gain 0.10

# T4実機既定0のnominal比較
XLA_PYTHON_CLIENT_MEM_FRACTION=0.20 .venv/bin/python scripts/validate_diff_drive_head_retention.py \
  --output-dir /tmp/t4_default0_nominal --gpu --bead-count 3072 \
  --rolling-frictions 0.001 --wheel-frictions 1.0 \
  --tire-contact-half-widths 0.0035 --contact-time-constants 0.02 \
  --tire-compressions 0 --magnet-force-scales 1.0 \
  --cases hold forward reverse forward_stop reverse_stop \
  --operation-duration-s 4 --drive-before-stop-s 2 \
  --encoder-traction-fraction 0 --tilt-damping-x-gain 0

# T4実機既定0の感度例(狭い接触幅)
XLA_PYTHON_CLIENT_MEM_FRACTION=0.20 .venv/bin/python scripts/validate_diff_drive_head_retention.py \
  --output-dir /tmp/t4_default0_narrow --gpu --bead-count 3072 \
  --rolling-frictions 0.001 --wheel-frictions 1.0 \
  --tire-contact-half-widths 0.0018 --contact-time-constants 0.02 \
  --tire-compressions 0 --magnet-force-scales 1.0 \
  --cases forward --operation-duration-s 4 --drive-before-stop-s 2 \
  --encoder-traction-fraction 0 --tilt-damping-x-gain 0

# T4比較diagnostic(検証用減衰0.10、実機既定ではない)
XLA_PYTHON_CLIENT_MEM_FRACTION=0.20 .venv/bin/python scripts/validate_diff_drive_head_retention.py \
  --output-dir /tmp/t4_nominal --gpu --bead-count 3072 \
  --rolling-frictions 0.001 --wheel-frictions 1.0 \
  --tire-contact-half-widths 0.0035 --contact-time-constants 0.02 \
  --tire-compressions 0 --magnet-force-scales 1.0 \
  --cases forward reverse forward_stop \
  --operation-duration-s 4 --drive-before-stop-s 2 \
  --encoder-traction-fraction 0 --tilt-damping-x-gain 0.10

# ビード分割数の静止荷重・幾何proxy(CPU)
for beads in 768 1536 3072 6144 12288; do
  .venv/bin/python scripts/probe_diff_drive_contact_geometry.py \
    --output-dir /tmp/bead_static_${beads} \
    --tire-contact-half-widths 0.0035 --contact-time-constants 0.02 \
    --tire-compressions 0 --rolling-frictions 0.001 \
    --wheel-frictions 1.0 --duration-s 4 --settle-s 0.8 \
    --bead-count ${beads} --workers 2
done

# ビード分割数の受動settle(CPU)
.venv/bin/python scripts/probe_diff_drive_passive.py \
  --output-dir /tmp/bead_passive --bead-counts 768 1536 3072 6144 12288 \
  --rolling-frictions 0.001 --duration-s 8 --braked

# ビード分割数のT4 closed-loop(実機既定0、限定case)
for beads in 768 3072 6144; do
  for case in forward_stop reverse_stop; do
    XLA_PYTHON_CLIENT_MEM_FRACTION=0.10 .venv/bin/python scripts/validate_diff_drive_head_retention.py \
      --output-dir /tmp/t4_bead_${beads}_${case} --gpu --bead-count ${beads} \
      --rolling-frictions 0.001 --wheel-frictions 1.0 \
      --tire-contact-half-widths 0.0035 --contact-time-constants 0.02 \
      --tire-compressions 0 --magnet-force-scales 1.0 \
      --cases ${case} --operation-duration-s 4 --drive-before-stop-s 2 \
      --encoder-traction-fraction 0 --tilt-damping-x-gain 0
  done
done
```
