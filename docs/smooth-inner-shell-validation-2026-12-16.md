# 滑らかな連続球内面との比較検証(2026-12-16)

PR #64 の離散ビード内面で報告された頭部剥離が、内面近似の artifact かを切り分ける記録。シミュレーションだけの比較であり、購入・印刷・実機使用の承認ではない。

## 結論

**無指令holdの剥離はビード離散化のartifactだったが、駆動後の剥離は滑らかな内面でも残った。** 固定3072ビードでは無指令holdが12.175 sに剥離したのに対し、連続球内面では14秒間保持し、操作区間の変位は-1.2 mm、最大head lateralは1.07 mmだった。一方、forward/reverseでは連続球内面でも12.005/11.820 sに剥離し、剥離までの符号付きx変位は+59.9/-46.7 mmだった。したがって「報告された頭部剥離はすべてビード artifact」ではない。

**初回runでforward_stopだけが停止前に早く剥離した差は、計算のばらつきではなくsensor noise seedの不一致だった。** 停止指令前の物理初期状態と指令参照速度は同じで、同seedへ揃えるとbeads/smoothともforward・forward_stop、reverse・reverse_stopの停止前2400 sampleがshell位置・encoder読値・motor duty・head lateralまでbit差0で一致した。したがって停止前の挙動差として解釈できるのは、停止指令後に分岐した部分だけである。

**滑らかな内面では単発停止を評価できるだけ頭部が保持されなかった。** reverse_stopは連続reverseと同じ11.820 s、つまり停止指令前に剥離し、forward_stopも連続forwardと同じ12.005 s、停止指令の0.005 s後に剥離した。物理stepを半分にしてもforward_stopは12.285 sに剥離し、attached観測0.285 sでは停止判定に足りない。beadsのforward_stopは0.575 s保持したが、attached区間の終端速度は0.041 m/sへ増えており停止成功とは言えない。剥離後pathは停止性能から外した。

**この比較は内面 artifact の切り分けには使えるが、購入判断できる実機性能予測ではない。** 滑らかなモデルでもタイヤは剛体円柱であり、正立CAD基準位置で内面へ1.368 mm重なる。実シリコンタイヤの荷重-変位、接触斑、肩の丸み、摩擦/クリープが未計測なので、この重なりとsolver penetrationのどこまでが実変形代理かを分離できない。否定結果は「実機で失敗する証明」ではなく、実測が必要なことを示す。

## 実行前に固定した判定基準

比較の目的は、正確な剥離時刻を当てることではなく、購入判断に効く定性分類がビード離散化で変わるかを見ることにある。定性分類は、10秒の通常起動保持、操作後の剥離有無、剥離までの符号付き方向走行、停止指令時点までの保持、指令後停止である。滑らかな内面でこれらの分類が変われば、その部分はビード artifact を含む。変わらなければ、少なくともこの剛体接触モデル内では剥離はビード離散化だけの artifact ではない。

数値信用性は、同seedの停止前軌道一致、物理stepを1.0 msから0.5 msへ半分にしたforward_stopで定性分類が変わらないこと、制御周期の幾何auditで内面貫通がないこと、解析接触式の単体検定で確認する。接触力学が非線形で初期差が増幅され得るため、剥離時刻や変位の完全一致は収束条件にしない。

## 比較条件

- 内面だけを比較対象とし、CAD寸法・質量・磁気結合・制御パラメータは変えない
- 離散側はPR #64と同じ3072個・半径4 mmの接ビード固定であり、ビード数sweepは行わない
- 滑らか側は半径72.5 mmの連続球内面である
- 共通条件はPR #64 nominal行: 車輪摩擦1.0、床転がり0.001、タイヤ接触半幅3.5 mm、径方向圧縮0、内部接触時定数0.02 s、磁石scale1.0
- ハードウェア制御は既定値のままである。PR #64の純接触評価と同じく、未計測の低次けん引proxyは`traction_effectiveness=0`、車輪速度センサは関節エンコーダ側`encoder_traction_fraction=0`を使う
- 起動10秒、操作4秒、停止caseは操作2秒後の1回だけ零指令を送る

## 停止caseの初期条件と乱数の切り分け

停止caseと連続走行caseでは、停止指令時刻より前の物理初期状態・指令速度・制御周期・物理stepは同じである。乱数が入るのはIMU/encoder観測noiseだけであり、初期位置やタイヤ物性へ乱数は入っていない。初回runではforwardとforward_stop、reverseとreverse_stopに別seedを使っていたため、停止前のsensor noise realization自体が違った。feedbackで増幅され、停止前shell位置はforward系で最大68.7 mm、reverse系で最大26.0 mm、head lateralはそれぞれ最大151.0/140.4 mmまで乖離した。指令参照速度の差は0だった。

今回の比較ではforward/forward_stopをseed 1、reverse/reverse_stopをseed 2に固定した。停止時刻ちょうどのsampleではruntimeが既に零指令を適用したcontroller出力を記録するため、一致確認は指令時刻より前のsampleだけに限る。その結果、beads/smoothの両pairで停止前2400 sampleの時刻、参照速度、encoder読値、motor duty、shell位置、head lateralの最大差はすべて0だった。さらにseedを変えていないhold/forward/reverseを独立したT4 processで再実行した際も、qposを含む記録配列の差は0だった。したがって少なくともこのT4/MJX/software stackでは、初回runの差は計算のばらつきではなくseed差である。

このseed合わせはstop指令の因果効果を同条件比較するためのもので、noise realization全体の分布を推定しない。したがって剥離・停止の確率や中央値は出せない。別seedでも定性が保たれるかは、今回のboundedな比較ではなく別の統計検証である。

停止性能は剥離後のpathと分ける。停止指令後の`attached post-stop path`だけを停止性能とし、剥離後に進んだpathは`detached post-stop path`として別欄に記録する。速度は最初に剥離が観測されたsampleを除き、pathは剥離境界までの上限として計算する。停止前に剥離したcase、または停止後のattached観測が0.5秒未満のcaseは、停止性能を評価不能とする。

## 滑らかな内面の実装

MuJoCo XMLでは`mujoco.sdf.bowl`を`height == radius`として全球殻を作り、geom typeだけはSDFにする。ただしMJX 3.17はprimitive-SDF接触を実装していないため、GPU側では円柱/boxと内球面の接触を解析的に登録する。半径方向に最も外側へ出る剛体支持点を求め、内面半径との差をsigned clearanceとする。円柱では軸方向成分と軸直交成分が独立なので、端面側と半径方向を選ぶ式は近似ではなく厳密である。boxでは半径二乗が凸関数なので最大は必ず頂点にあり、8頂点評価も厳密である。

この接触は1 collider pairにつきactive support pointを1点だけ返す。分布した接触斑、転がり抵抗、タイヤ面の丸みや変形は表さない。したがってビード格子・三角分割の誤差は除けるが、実タイヤの接触力学を表すモデルではない。

CPU fallbackは意図的に拒否する。MuJoCo CPUのSDF点サンプリングは、このほぼ閉じた球内面では内側 containment を安定して見つけられなかった。解析auditでは正立初期配置の車輪剛体包絡が1.368 mm重なるのに、CPU SDFは200 initial pointsでも初期 penetration を約0.01 mmまでしか見つけず、forward試行では車体が内面を貫通した。このためCPU値はcross-checkに使えず、`inner_surface_model="smooth"`は`--gpu`必須にしてある。

## 剛体重なりと実タイヤ未知量の分離

正立したCAD基準位置で、半径16 mm・接触半幅3.5 mmの剛体円柱タイヤは連続球内面へ1.368 mm重なる。実機ではシリコンタイヤのつぶれ・肩の丸み・接触斑がこの重なりを吸収するはずだが、荷重-変位関係は未計測である。したがってシミュレーションのpenetrationをそのまま数値誤差とは呼べない。一部は`solref`の柔らかい拘束が意図的に許す剛体接触の変形代理であり、残りがsolver誤差である。現行データだけではこの内訳を分離できない。

今回ビード離散化という数値近似は除去した。残る実機未知量は、タイヤ荷重-変位・実接触幅・タイヤ/アクリル摩擦とクリープ・床転がり抵抗・磁石横剛性である。これらは滑らかな内面へ変えても未知数のままなので、購入判断には実測が必要である。

## T4結果: 保持と方向走行

backendはすべて`mjx-cuda`、物理stepは1.0 ms、固定3072ビードと滑らかな連続内面を同じPR #64 nominal条件で比較した。`directed dx`は操作開始から初回剥離までのx変位で、剥離しなかったholdのみ最終時までである。

| surface | case | 通常起動 | first detach | directed dx |
|---|---|---|---:|---:|
| beads3072 | hold | yes | 12.175 s | +11.4 mm |
| smooth | hold | yes | なし | -1.2 mm(最終) |
| beads3072 | forward | yes | 12.500 s | +44.0 mm |
| smooth | forward | yes | 12.005 s | +59.9 mm |
| beads3072 | reverse | yes | 11.985 s | -13.9 mm |
| smooth | reverse | yes | 11.820 s | -46.7 mm |

読み取れること:

- holdだけは定性が変わり、ビードの無指令剥離は内面離散化のartifactだった
- forward/reverseでは両surfaceとも通常起動は通るが、操作開始後約2秒で剥離する。符号は両surfaceで正しく、滑らか側では剥離までの距離が大きい
- bead結果はPR #64の既報値を再現した。内面表現は定量へ強く効くが、駆動後剥離の大筋は残る

## T4結果: 同seed停止前一致

停止指令より前の2400 sampleについて、連続走行caseと停止caseの差はすべて0だった。したがって停止前の初期条件・指令・noise realizationは同じであり、停止後の差だけを停止指令の効果として比較できる。

| surface | pair | seeds | samples | 最大参照速度差 | 最大encoder差 | 最大shell位置差 | 最大head lateral差 |
|---|---|---:|---:|---:|---:|---:|---:|
| beads3072 | forward/forward_stop | 1/1 | 2400 | 0 | 0 | 0 mm | 0 mm |
| beads3072 | reverse/reverse_stop | 2/2 | 2400 | 0 | 0 | 0 mm | 0 mm |
| smooth | forward/forward_stop | 1/1 | 2400 | 0 | 0 | 0 mm | 0 mm |
| smooth | reverse/reverse_stop | 2/2 | 2400 | 0 | 0 | 0 mm | 0 mm |

## T4結果: 単発停止

`x at stop`は停止指令時の操作開始からのx変位である。停止前に剥離したcaseでは、指令時刻の位置は剥離後漂流を含むため停止性能として解釈しない。`detached post-stop path`は剥離後の移動であり、停止性能ではない。

| surface | case | first detach | x at stop | attached観測 | attached post-stop path | attached終端速度 | detached post-stop path | 停止判定 |
|---|---|---:|---:|---:|---:|---:|---:|---|
| beads3072 | forward_stop | 12.575 s | +30.3 mm | 0.575 s | 10.1 mm | 0.041 m/s | 183.8 mm | 速度が増え停止成功とは言えない |
| beads3072 | reverse_stop | 11.985 s | -13.9 mm | 0 s | n/a | n/a | 231.2 mm | 停止前剥離で評価不能 |
| smooth | forward_stop | 12.005 s | +59.4 mm | 0.005 s | 0.5 mm | 0.103 m/s | 409.2 mm | attached観測不足で評価不能 |
| smooth | reverse_stop | 11.820 s | -39.3 mm | 0 s | n/a | n/a | 449.9 mm | 停止前剥離で評価不能 |

beadsのforward_stopだけは0.5秒の評価可能判定を満たしたが、停止指令時0.0098 m/sだった速度がattached終端0.0413 m/sまで増えた。したがって単発停止成功の証拠ではない。smoothではforward/reverseとも停止性能を評価できるだけ頭部が保持されず、単発停止の成立・不成立をこのrunからは判定できない。言えるのは、保持が先に失敗するため停止評価へ進めないことである。

## 時間刻み確認と幾何audit

smooth forward_stopを物理step 1.0 msと0.5 msで比較した。停止後まもなく剥離し、attached観測が0.5秒未満で停止性能を評価不能という定性分類は変わらなかった。剥離時刻は12.005 sから12.285 sへ0.280 s変わるため、時刻の絶対値は数値的に敏感である。

| surface | dt | case | 通常起動 | first detach | attached観測 | 判定 | 剥離前最大penetration |
|---|---:|---|---|---:|---:|---|---:|
| smooth | 1.0 ms | forward_stop | yes | 12.005 s | 0.005 s | 停止評価不能 | 1.392 mm |
| smooth | 0.5 ms | forward_stop | yes | 12.285 s | 0.285 s | 停止評価不能 | 1.437 mm |

制御周期での厳密幾何auditでは、settle後初期の最小clearanceは-0.605 mmだった。剥離前の最大penetrationはhold 0.623 mm、forward/forward_stop 1.392 mm、reverse/reverse_stop 1.260 mm、dt半分forward_stop 1.437 mmで、貫通や桁違いのsolver破綻はなかった。holdでは初期値からの増分が約0.018 mmにとどまる。駆動caseの増分は実タイヤ変形代理とsolver誤差の混合なので、これだけでは物理変形量として解釈しない。

円柱/box支持点の解析式は単体testでNumPyの厳密clearanceと一致させ、MJXで使う関数そのものも検定した。それでも接触は1 pair 1点、剛体 sharp-edge 円柱、分布接触斑なしの近似である。したがって信用できるのは定性分類の比較であり、剥離時刻・荷重・変位の実機定量予測ではない。

## 再現コマンド

```bash
# 固定3072ビード vs 滑らかな内面、T4、PR64 nominal行、時間刻み確認まで
XLA_PYTHON_CLIENT_MEM_FRACTION=0.20 .venv/bin/python scripts/compare_smooth_inner_shell.py \
  --output-dir /tmp/smooth_inner_shell_comparison
```

個別に再実行する場合の共通引数は `scripts/compare_smooth_inner_shell.py` の `validation_command` を参照する。出力にはcaseごとのtrajectory npz、生成XML、時系列plot、metrics JSON、`smooth_inner_shell_comparison.json/md`が残る。今回のrunのcompactな数値は `docs/smooth-inner-shell-validation-2026-12-16.json` に保存した。
