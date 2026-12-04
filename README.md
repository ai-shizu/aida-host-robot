# aida-host-robot
自主プロジェクト演習2026「AIDA」: 初対面の二人のテーブルを転がるBB-8式ホストロボット(クロス型4輪駆動+磁気結合ヘッド)。設計資料・制御コード・実測ログの開発基盤

## AIDA Design Studio

ブラウザで動く3D機構ビューア・3面寸法図・システム構成図・設計レビューです。
既存のPDF生成スクリプトや提出資料は変更しません。制御コードや確定CADでもありません。

### 起動

Node.js 22.12以降（推奨24 LTS）を使用します。

```sh
npm ci
npm run dev -- --port 5173
```

### 操作

- ドラッグで回転、ホイール・ピンチで拡大縮小。方向ボタンでも視点変更可能。
- 外観・透過・断面・分解を切り替え、球径120–150 mmと分解量を調整。
- 部品一覧または3D部品を選ぶと、仕様・未確定事項を右側に表示。
- 詳細設計図は球径と同期。SVG保存・印刷/PDF、構成図SVGと3D PNG保存に対応。
- WebGLを使えない環境でも、設計図・構成図・レビューは利用可能。

### 仕様の読み方

原案は `build_pdf.py` の93・101–105行と部品表、および `make_diagram2.py`。
球径120–150 mm、N20×4、オムニ輪、低重心キール、磁気ヘッド、ESP32・ToF・IMUは原案の構成です。
表示の140 mmは比較用の初期値。頭部φ60×30 mm、殻厚2.5 mm、隙間3 mm、車輪φ24 mm（球径140 mm時）、内部配置・支持ブリッジ・磁石ペアは**仮寸法／追加検討案**です。
原案図中の肉厚3 mm・車輪φ30 mm等を承認済み製作寸法として扱わず、仮寸法を明示しています。
車輪・シャーシは表示球径に追従して縮尺変更しますが、既製部品が伸縮するわけではありません。実部品採寸による置換が必要です。
原案の頭部100 g級と軽量化目標50–60 gは区別し、どちらも実測重量として表示しません。

図面は機構説明・比較用です。予圧機構、配線、公差、部品の実外形は省略し、収納・干渉・強度を保証しません。
ToFの点線は必要な光路の説明で、回転球殻越しの測距成立や全方向安全を保証しません。
重心・磁気保持・頭のyaw伝達・連続運転トルク・制動性能は未検証です。

### 検証と本番ビルド

```sh
npm test
npm run build
npm run preview -- --port 4173
```

テストは球径全域の理想車輪接触位置、停止距離、理想球殻トルク、図面の寸法同期を確認します。
WebGL描画やハードウェア性能の検証を置き換えません。配信物は `dist/`。外部CDN・サーバーAPIへの依存はありません。
## 既存のPDF生成・調達資料

自主プロジェクト演習2026「AIDA」の設計資料、調達資料、BB-8安定化制御シミュレーション、サーバー判断層を管理するリポジトリです。AIDAは、初対面の二人のテーブルを転がるBB-8式ホストロボット(クロス型4輪駆動+磁気結合ヘッド)の企画です。

ドキュメント生成スクリプトとその入力・出力・参考資料、2026年12月の部品表・発注リストに加えて、BB-8式球体駆動の安定化制御シミュレーション、LLMファシリテーター/Jevのサーバー判断層、内部駆動ユニットの検討用CAD、上記のDesign Studioが入っています。実機ファームウェアと実測ログはまだ含まれていません。

## リポジトリ構成

| パス | 内容 |
| --- | --- |
| `src/aida_server/` | LLMファシリテーターと高速判断LLM Jevのサーバー実装 |
| `docs/server-decision-layer.md` | 判断層のセットアップ、API、レイテンシ計測、BB-8動作コマンド契約、プライバシー方針 |
| `tests/` | 判断層のpytest。HTTP/WebSocket API、共通点ハンター、話題供給、「引く」判断、メモリ削除、LLM timeout fallbackをカバー |
| `pyproject.toml` | サーバー実装の依存関係、CLI entry point、pytest/Ruff設定 |
| `build_pdf.py` | 提出用PDFを組み立てるスクリプト。`jishupro-Scketch2026-ALL.pdf`の3〜4ページ(詳細スケッチ様式)を出力の1〜2ページにコピーして記入し、`png/system_diagram.png`を2ページ目に貼り込み、3ページ目に詳細な部品表を追加する |
| `make_diagram2.py` | 使用シーン、内部構造・ハードウェア、サーバー(判断層)、デモ内容を1枚に描いたシステム構成図を生成するスクリプト |
| `docs/bom-order-2026-12.md` | 2026年12月の部品表・発注リスト。12/14の転がり実測と12/21の頭部保持実測に向けた購入方針、候補部品、納期リスク、到着後確認、電源構成、球側/頭部インターフェースのたたき台を記載 |
| `simulate_bb8.py` | BB-8式球体駆動の安定化制御シミュレーションを実行し、時系列図・GIF・メトリクスを生成するスクリプト |
| `simulation/` | 球体転がりモデル、LQRコントローラ、シナリオ、可視化のPythonパッケージ |
| `simulation/results/` | `simulate_bb8.py`が生成するシミュレーション例の出力 |
| `tests/test_bb8_simulation.py` | 安定性、ウェイポイント追従、外乱応答、パラメータ誤差、アクチュエータ余裕を確認する自動テスト |
| `jishupro-Scketch2026-ALL.pdf` | 公式様式PDF。1〜2ページはラフスケッチ様式、3〜4ページは詳細スケッチ様式。生成スクリプトが読むのは3〜4ページ |
| `png/system_diagram.png` | `make_diagram2.py`が生成する構成図。`build_pdf.py`の入力でもある |
| `03260259-石津敦貴.pdf` | `build_pdf.py`が生成する提出用PDF(3ページ) |
| `fonts/NotoSansCJKjp-Regular.otf`, `fonts/NotoSansCJKjp-Bold.otf` | `make_diagram2.py`が使うフォント |

`自主プロ.zip` 由来の資料のうち、次のPDFは生成スクリプトから直接参照されず参考資料として保存されています(`jishupro-Scketch2026-ALL.pdf`は上表の通り生成スクリプトの入力です)。

- `2026-12-04_詳細スケッチ_提出案.pdf`: 詳細スケッチ提出案
- `2026自主プロガイダンス資料20260930verFIX.pdf`: 自主プロガイダンス資料
- `ラフスケッチ最終版.pdf`: ラフスケッチ最終版
- `ラフスケッチ.pdf`: zip収録時のファイル名で保管したラフスケッチ(`ラフスケッチ最終版.pdf`と同一内容)
- `演習日程表2026-1006.pdf`: 演習日程表

## サーバー判断層

`src/aida_server/` に LLMファシリテーターと高速判断LLM Jev の初期実装があります。

- 話題供給、共通点ハンター、盛り上がり時の「引く」判断
- 応答2秒以内を目標にしたレイテンシ計測とベンチマーク
- ASRキーワード検知入力、小声TTS向け発話計画
- 顔の向きを保った接近・退避、その場旋回による頭の舵取りを表すBB-8動作コマンド
- 同意前提・削除可能な参加者メモリ

セットアップとAPIは [docs/server-decision-layer.md](docs/server-decision-layer.md) を参照してください。

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
pytest -q
aida-server --port 8000
aida-jev-benchmark --iterations 30
```

## 設計資料の必要環境

- Python 3.10以降
- Pythonパッケージ: PyMuPDF, matplotlib, numpy, scipy, Pillow
- `build_pdf.py`用のIPA Gothicフォント: `/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf`

Debian/Ubuntuでは次で依存関係を入れられます。

```sh
python3 -m pip install -r requirements.txt
sudo apt-get update
sudo apt-get install -y fonts-ipafont-gothic
```

`build_pdf.py`はIPA Gothicのパスを`/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf`に固定して参照します。`make_diagram2.py`はリポジトリ内のNoto Sans CJK JPフォントを使います。

## 設計資料の生成方法

リポジトリのルートで実行します。

```sh
python3 make_diagram2.py
python3 build_pdf.py
```

`build_pdf.py`は`make_diagram2.py`を自動実行しません。構成図を変更したときは、先に`make_diagram2.py`を実行して`png/system_diagram.png`を更新してから`build_pdf.py`を実行してください。どちらのスクリプトも既存の出力ファイルを上書きします。

## BB-8安定化制御シミュレーション

`simulate_bb8.py`は、球殻と重心を下げた内部駆動ユニットからなる転がり球を、x方向とy方向の2つの直交平面に分解して積分します。各平面では、球殻の並進・回転、内部機体の非線形振子運動、転がり抵抗、トルク飽和を入れ、同じ連続時間LQRゲインで位置と姿勢を閉ループ制御します。前進方向の球殻トルクに対する反作用で内部機体が前方向へ傾く符号を入れています。クロス型4輪は、x/yそれぞれの駆動軸を担当する車輪対へトルクを等分配する近似です。

ウェイポイント移動には端点の速度・加速度が0になるminimum-jerk参照を使います。付属の生成例では、目標`(x,y)=(8,-4)cm`に対して最終位置誤差0.07mm、参照終了後の整定時間0.16s、内部機体の最大傾き1.9°、オーバーシュート6.6mmです。球中心換算トルクは最大約4.0mN·mで、上限30mN·mに対して大きな余裕があります。車輪1個あたりに換算した最大トルクは約0.54mN·mで、BOM候補モーターMG12A06E-060310-50の定格34.3mN·mの約2%です。

実行すると`simulation/results/`に次を保存します。

- `bb8_waypoint_timeseries.png`: 位置、速度、傾き、トルク、加速度の時系列
- `bb8_waypoint_animation.gif`: 上面図とx-z/y-z側面図のアニメーション
- `bb8_disturbance_timeseries.png`: 初期傾き外乱からの回復
- `bb8_parameter_robustness.png`: 質量・重心・慣性・減衰誤差を入れた固定ゲインのロバスト性
- `bb8_metrics.json`: 数値メトリクス、モデルパラメータ、LQRゲイン

```sh
python3 simulate_bb8.py
python3 -m unittest discover -s tests -v
```

GIFとロバスト性スイープを省略した確認用の高速実行は次です。

```sh
python3 simulate_bb8.py --skip-animation --skip-robustness
```

このモデルは実機の確定仕様ではなく、12月の転がり実測前に制御方針の成立性を確認するための近似です。x/y間の力学結合、駆動輪の接触位置による力の分布、オムニホイールの滑り、球殻変形、モーター電気特性、磁気ヘッドの滑り・剥離は入っていません。磁気ヘッドは60gの並進ペイロードとして扱い、必要せん断力の目安だけを出力します。実機への反映前に、重心位置・内部慣性・摩擦・モーター応答を実測してパラメータを更新してください。

## 出力と確認

`make_diagram2.py`は`png/system_diagram.png`を保存します。スクリプト内で収まり具合を検査しているテキストがすべて枠内に収まったときは`all fit`を表示します。収まらなかった場合は`OVERFLOW [...]`と`has overflow`を表示しますが、それでもPNGは保存されます。

`build_pdf.py`は`03260259-石津敦貴.pdf`を保存します。実行中は各文章ブロックや表の終端位置を表示します。`OVERFLOW`を含む行が出た場合は様式や表からはみ出しているのでPDFを確認してください。警告が出てもスクリプトは最後まで実行され、PDFは保存されます。

判断層とシミュレーションにはpytestから実行できる自動テストとCIがあり、ビューアには`npm test`の自動テストがあります（ビューアの検証手順は上記参照）。設計資料を変更した場合は、それらに加えて次を確認してください。

1. `python3 -m unittest discover -s tests -v`が成功すること
2. `make_diagram2.py`が`all fit`を表示したこと
3. `build_pdf.py`の出力に`OVERFLOW`がないこと
4. `png/system_diagram.png`と`03260259-石津敦貴.pdf`を開き、表示崩れがないこと

## 編集時の注意

提出文、スケジュール、部品表は`build_pdf.py`内の文字列と配列に直接書かれています。構成図の図形、ラベル、注記は`make_diagram2.py`に書かれています。PDFやPNGを手で編集するのではなく、スクリプトを編集して再生成します。

`png/system_diagram.png`と`03260259-石津敦貴.pdf`は生成物ですがgit管理下にあります。PDFは内容が同じでも再生成のたびにバイト列が変わり、git上で差分として出ることがあります。

## 調達・実測準備

- [2026-12 部品表・発注リスト](docs/bom-order-2026-12.md): 12/14転がり実測、12/21頭部保持実測に向けた購入方針・候補部品・納期リスク。電源構成と球側/頭部インターフェースのたたき台も含む
