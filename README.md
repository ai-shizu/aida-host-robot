# aida-host-robot

自主プロジェクト演習2026「AIDA」の設計資料、調達資料、BB-8安定化制御シミュレーション、頭部無線給電シミュレーション、内部駆動ユニット/磁気ヘッドCAD、ESP32本体/頭部ファームウェア、サーバー判断層、AIDA Design Studio/機構解説アニメーションを管理するリポジトリです。AIDAは、初対面の二人のテーブルを転がるBB-8式ホストロボット(クロス型4輪駆動+磁気結合ヘッド)の企画です。

現在のmainには、ドキュメント生成スクリプトとその入力・出力・参考資料、2026年12月の部品表・発注リスト、BB-8式球体駆動の安定化制御シミュレーション、頭部無線給電シミュレーション、ESP32本体ファームウェア、頭部ファームウェアの初期実装、内部駆動ユニットと磁気ヘッドの3DプリントCAD、LLMファシリテーター/Jevのサーバー判断層、ブラウザで動くDesign Studio、実CADを使う機構解説アニメーションのレンダラーが入っています。実測ログはまだ含まれていません。

## リポジトリ構成

| パス | 内容 |
| --- | --- |
| `viewer/`, `index.html`, `package.json`, `package-lock.json` | AIDA Design Studioのソースとnpm/Vite設定。3D機構ビューア、3面寸法図、システム構成図、設計レビューを提供する |
| `explainer.html`, `viewer/explainer.js`, `viewer/explainer.css`, `viewer/assets/` | 実CADのSTLを使う機構解説アニメーションのページ、スクリプト、スタイル、低ポリ化した表示用CADアセット |
| `scripts/render_explainer.py` | CDP接続したChromeで機構解説アニメーションを固定時刻レンダリングし、MP4と代表静止画を生成するスクリプト |
| `docs/head-retention-2026-12-05.md` | 磁気ヘッド保持の再評価。φ15磁石、総ギャップ約18mm、左右同極性、バラスト条件、実機試験で測る値を記載 |
| `src/aida_server/` | LLMファシリテーターと高速判断層Jevのサーバー実装。FastAPI HTTP/WebSocket API、話題供給、共通点ハンター、参加者メモリ、BB-8動作コマンド、ベンチマークを含む |
| `docs/server-decision-layer.md` | 判断層のセットアップ、API、レイテンシ計測、BB-8動作コマンド契約、プライバシー方針 |
| `firmware/head/` | 本番頭部のXIAO ESP32S3 Senseカメラノードと、旧頭部案のWaveshare丸液晶ノードのPlatformIOファームウェア。ESP-NOW protocol、native test、wire format documentを含む |
| `tests/` | 判断層のpytestとBB-8/無線給電シミュレーションのunittestベースのテスト |
| `pyproject.toml`, `setup.py` | サーバー実装の依存関係、CLI entry point、pytest/Ruff設定とeditable install互換shim |
| `.env.example` | サーバー判断層の環境変数例 |
| `.github/workflows/test.yml` | Python 3.10〜3.12でRuff、pytest、ベンチマークsmoke test、viewerのnpm test/build、本体ファームウェアのホストテスト・生成定数チェック・ESP32ビルド、頭部ファームウェアのnative test・2種類のembedded buildを実行するCI |
| `build_pdf.py` | 提出用PDFを組み立てるスクリプト。`jishupro-Scketch2026-ALL.pdf`の3〜4ページ(詳細スケッチ様式)を出力の1〜2ページにコピーして記入し、`png/system_diagram.png`を2ページ目に貼り込み、3ページ目に詳細な部品表を追加する |
| `make_diagram2.py` | 使用シーン、内部構造・ハードウェア、サーバー(判断層)、デモ内容を1枚に描いたシステム構成図を生成するスクリプト |
| `docs/bom-order-2026-12.md` | 2026年12月の本番機構部品表・発注リスト。2輪差速カート、頭部ヨーサーボ、低重心バラスト、車型4輪フォールバック、到着後確認、電源構成、球側/頭部インターフェースのたたき台を記載 |
| `simulate_bb8.py` | BB-8式球体駆動の安定化制御シミュレーションを実行し、時系列図・GIF・メトリクスを生成するスクリプト |
| `simulation/` | 球体転がりモデル、LQRコントローラ、無線給電の磁気/回路モデル、シナリオ、可視化のPythonパッケージ |
| `simulation/results/` | `simulate_bb8.py`と`simulate_wireless_power.py`が生成するシミュレーション例の出力 |
| `tests/test_bb8_simulation.py` | 安定性、ウェイポイント追従、外乱応答、パラメータ誤差、アクチュエータ余裕を確認する自動テスト |
| `simulate_wireless_power.py`, `tests/test_wireless_power.py` | 頭部無線給電のシナリオ評価、レポート/図/メトリクス再生成、ソルバ・電力予算・コイル形状・容量結合の自動テスト |
| `docs/wireless-power-2026-12.md` | `simulate_wireless_power.py`が再生成する頭部無線給電レポート。実現条件、推奨コイル/周波数/電力設計、横ずれ・静磁界・容量結合比較を記載 |
| `firmware/body/` | ESP32-S3本体制御ファームウェア。ホスト検証可能なC++制御コア、LQR定数生成、ToF縁検知、IMU滑り検出、BB-8動作プリミティブ、ESP32 HALを含む |
| `cad/generate_drive_unit.py` | 内部駆動ユニットのパラメトリックCADを生成するCadQueryスクリプト。印刷用STL、部品/組立STEP、Rhino用3DM、検証JSON、レンダリング、`cad/drive_unit_notes.md`を出力する |
| `cad/generate_head_parts.py` | 磁気ヘッドのパラメトリックCADを生成するCadQueryスクリプト。保持試験ダミー頭部、機能インナーコア、交換式コスメティックシェル、検証JSON、レンダリング、`cad/head_notes.md`を出力する |
| `cad/README.md`, `cad/drive_unit_notes.md`, `cad/head_notes.md` | CADの再生成手順、寸法根拠、印刷・組立注意、頭部クリアランスと重量budget |
| `cad/output/`, `cad/renders/` | `generate_drive_unit.py`と`generate_head_parts.py`が生成するCADエクスポートと組立レンダリング |
| `requirements.txt` | ドキュメント生成とシミュレーションに必要なPythonパッケージ |
| `cad/requirements.txt` | CAD生成に必要なPythonパッケージ(バージョン固定) |
| [`docs/architecture.md`](docs/architecture.md) | Mermaidで書いたアーキテクチャ図。資料生成パイプライン、サーバー判断層、制御シミュレーション、AIDAシステム構成、球側/頭部インターフェース、内部駆動ユニットCAD、Design Studio、データフローを示す |
| `jishupro-Scketch2026-ALL.pdf` | 公式様式PDF。1〜2ページはラフスケッチ様式、3〜4ページは詳細スケッチ様式。生成スクリプトが読むのは3〜4ページ |
| `png/system_diagram.png` | `make_diagram2.py`が生成する構成図。`build_pdf.py`の入力でもある |
| `03260259-石津敦貴.pdf` | `build_pdf.py`が生成する提出用PDF(3ページ) |
| `fonts/NotoSansCJKjp-Regular.otf`, `fonts/NotoSansCJKjp-Bold.otf` | `make_diagram2.py`が使うフォント |

### 参考資料

`自主プロ.zip` 由来の参考PDFです。`jishupro-Scketch2026-ALL.pdf`は上表の通り`build_pdf.py`の入力で、次のファイルはどの生成スクリプトからも直接参照されません。

- `2026-12-04_詳細スケッチ_提出案.pdf`: 詳細スケッチ提出案
- `2026自主プロガイダンス資料20260930verFIX.pdf`: 自主プロガイダンス資料
- `ラフスケッチ最終版.pdf`: ラフスケッチ最終版
- `ラフスケッチ.pdf`: zip収録時のファイル名で保管したラフスケッチ(`ラフスケッチ最終版.pdf`と同一内容)
- `演習日程表2026-1006.pdf`: 演習日程表

## AIDA Design Studio

トップページは、15cm球内の2輪差速台車と追加機構、オムニボール、4輪クロスを比較する **AIDA Mechanism Lab** です。回転・視点切替・球殻透視・動作デモ・画像保存を利用できます。追加機構は概念案であり、収納と安定性は未検証です。寸法の根拠と実行方法は[機構比較ビューアー](viewer/MECHANISMS.md)を参照してください。従来のDesign Studioは `/studio.html` に残しています。

`viewer/`はブラウザで動く設計検討アプリです。3D機構ビューア、球径と同期する3面寸法図、システム構成図、設計レビューを提供します。製造用CADや動力学シミュレーションではなく、内部配置・頭部寸法・車輪径などには仮寸法/検討案が含まれます。WebGLを使えない環境でも、設計図・構成図・レビューを利用できます。

Node.js 22.12以降(推奨24 LTS)を使い、リポジトリのルートで実行します。

```sh
npm ci
npm run dev -- --port 5173
```

`npm run dev`と`npm run preview`はViteのローカル開発/確認用サーバーで、既定ではloopback(この環境では127.0.0.1)にbindされます。外部CDNやサーバーAPIには依存しません。検証と本番ビルドは次です。

```sh
npm test
npm run build
npm run preview -- --port 4173
```

`npm test`は球径全域の理想車輪接触位置、停止距離、図面の寸法同期を確認します。配信物は`dist/`に出力されます。

## 機構解説アニメーション

`explainer.html`は、球体内部の4輪オムニ駆動、低重心キール、2点磁気カップリングで頭部が追従する仕組みを30秒で説明するレンダリング用ページです。実CADのSTLと`cad/output/drive_layout.json`の配置情報を使いますが、挙動は機構説明用のキーフレームアニメーションで、動力学シミュレーションではありません。

MP4と代表静止画は`scripts/render_explainer.py`で再生成できます。npm依存関係と`pip install -e '.[dev]'`で入るPython依存関係が必要です。ffmpegはsystem installを優先し、なければdev依存の`imageio-ffmpeg`に同梱されたバイナリを使います。Chromeは既存のCDP endpointを優先し、なければレンダラーがheadless Chromeを自動起動します。Vite dev serverも起動していなければport 5173で自動起動します。

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
npm ci
python3 scripts/render_explainer.py --deterministic --outdir artifacts/explainer
```

既定ではCDPを`http://localhost:29229`に接続し、接続できなければ同じportでheadless Chromeを起動します。別のChromeを使う場合は`--cdp`で指定するか、`CDP_URL`を設定します。既定のVite port 5173を別のアプリが使っているときは、`--port 5174`など空いているportを指定してください。`--deterministic`は後方互換のために受け付けるだけで、現在は常に全フレームを固定時刻で取得します。出力は`artifacts/explainer/aida_mechanism_explainer.mp4`と`aida_still_*.png`です。`artifacts/`はgit管理外です。

## サーバー判断層

`src/aida_server/`には、LLMファシリテーターと高速判断層Jevの初期実装があります。

- 話題供給、共通点ハンター、盛り上がり時の「引く」判断
- 応答2秒以内を目標にしたレイテンシ計測とベンチマーク
- ASRキーワード検知入力、通常声量TTS向け発話計画と`tts.speak`コマンド出力
- 発話生成と並列に300ms以内を目標として返す先行非言語反応ストリーム
- 顔の向きを保った接近・退避、その場旋回による頭の舵取りを表すBB-8動作コマンド
- 同意前提・削除可能で、operator/participant tokenで認可された参加者メモリ

セットアップはPython 3.10以降で、リポジトリのルートから実行します。

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
```

起動とベンチマーク:

```bash
aida-server --host 127.0.0.1 --port 8000
# または
python3 -m aida_server --host 127.0.0.1 --port 8000

aida-jev-benchmark --iterations 30
```

HTTP APIはセッション作成、utterance/event入力、decision取得、参加者メモリのexport/delete、latency metricsを提供します。`/health`以外はBearer token認証で、operator tokenは`AIDA_API_TOKEN`で設定します。WebSocket endpointは`/v1/ws/{session_id}`です。API例、参加者token、動作コマンド契約、プライバシー方針は[docs/server-decision-layer.md](docs/server-decision-layer.md)を参照してください。

`.env.example`には`AIDA_API_TOKEN`、`AIDA_LLM_API_KEY`、`AIDA_LLM_BASE_URL`、`AIDA_LLM_MODEL`、`AIDA_LLM_ORGANIZATION`、`AIDA_HOST`、`AIDA_PORT`、`AIDA_MEMORY_PATH`の例があります。サーバーはプロセスの環境変数を読みますが、`.env`ファイルを自動読込しません。APIキーがなくてもdeterministic fallbackで起動し、`OPENAI_API_KEY`もfallbackとして読みます。参加者メモリは`--memory-path`または`AIDA_MEMORY_PATH`を指定した場合だけファイルへ永続化します。

## 設計資料の必要環境

- Python 3.10以降
- Pythonパッケージ: PyMuPDF, matplotlib, numpy, scipy, Pillow(`pip install -e '.[dev]'`にも含まれます。単独では`requirements.txt`)
- CAD生成用のPythonパッケージ: `cad/requirements.txt`(CadQuery, trimesh, manifold3d, rhino3dm, gmshなど)
- `build_pdf.py`用のIPA Gothicフォント: `/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf`

Debian/Ubuntuでは次で設計資料用の依存関係を入れられます。

```sh
python3 -m pip install -r requirements.txt
sudo apt-get update
sudo apt-get install -y fonts-ipafont-gothic ffmpeg
```

`build_pdf.py`はIPA Gothicのパスを`/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf`に固定して参照します。`make_diagram2.py`はリポジトリ内のNoto Sans CJK JPフォントを使います。

## 提出用PDFと構成図の生成

リポジトリのルートで実行します。

```sh
python3 make_diagram2.py
python3 build_pdf.py
```

`build_pdf.py`は`make_diagram2.py`を自動実行しません。構成図を変更したときは、先に`make_diagram2.py`を実行して`png/system_diagram.png`を更新してから`build_pdf.py`を実行してください。どちらのスクリプトも既存の出力ファイルを上書きします。

## BB-8安定化制御シミュレーション

`simulate_bb8.py`は、球殻と重心を下げた内部駆動ユニットからなる転がり球を、x方向とy方向の2つの直交平面に分解して積分します。各平面では、球殻の並進・回転、内部機体の非線形振子運動、転がり抵抗、トルク飽和を入れ、同じ連続時間LQRゲインで位置と姿勢を閉ループ制御します。前進方向の球殻トルクに対する反作用で内部機体が前方向へ傾く符号を入れています。クロス型4輪は、x/yそれぞれの駆動軸を担当する車輪対へトルクを等分配する近似です。

ウェイポイント移動には端点の速度・加速度が0になる3.5s minimum-jerk参照を使います。2026-12-23に46.16g頭部へ更新した生成例では、目標`(x,y)=(8,-4)cm`に対して最終位置誤差0.05mm、内部機体の最大傾き0.82°、オーバーシュート3.30mmです。最大速度0.0528m/s、最大加速度0.0520m/s²で、head retentionの暫定上限0.055m/sと0.06m/s²を両方満たします。球中心換算トルクは最大約3.71mN·mで、上限30mN·mに対して大きな余裕があります。車輪1個あたりに換算した最大トルクは約0.47mN·mで、BOM候補モーターMG12A06E-060310-50の定格34.3mN·mの約1.4%です。パラメータロバスト性は13/13条件を通過しています。

実行すると`simulation/results/`に次を保存します。

- `bb8_waypoint_timeseries.png`: 位置、速度、傾き、トルク、加速度の時系列
- `bb8_waypoint_animation.gif`: 上面図とx-z/y-z側面図のアニメーション
- `bb8_disturbance_timeseries.png`: 初期傾き外乱からの回復
- `bb8_parameter_robustness.png`: 質量・重心・慣性・減衰誤差を入れた固定ゲインのロバスト性
- `bb8_metrics.json`: 数値メトリクス、モデルパラメータ、LQRゲイン

```sh
python3 simulate_bb8.py
python3 -m unittest tests.test_bb8_simulation -v
```

GIFとロバスト性スイープを省略した確認用の高速実行は次です。

```sh
python3 simulate_bb8.py --skip-animation --skip-robustness
```

このモデルは実機の確定仕様ではなく、12月の転がり実測前に制御方針の成立性を確認するための近似です。x/y間の力学結合、駆動輪の接触位置による力の分布、オムニホイールの滑り、球殻変形、モーター電気特性、磁気ヘッドの滑り・剥離は入っていません。磁気ヘッドは46.16gの並進ペイロードとして扱い、必要せん断力の目安だけを出力します。実機への反映前に、重心位置・内部慣性・摩擦・モーター応答を実測してパラメータを更新してください。

## 駆動方式比較と差速ヨー感度

`compare_drive_architectures.py`は、150mm球と同じ質量条件で4輪クロスオムニ、Sphero型2輪差速、2軸振り子を比較します。詳細は[docs/drive-architecture-comparison-2026-12-05.md](docs/drive-architecture-comparison-2026-12-05.md)を参照してください。

`compare_diff_drive_stability.py`は、2輪差速台車の低重心化、パッシブキャスター、車輪プリロード、S字加速度、IMUスウェー減衰、マスト頭部ヨーサーボを単独と組合せで比較します。結果と前提は[docs/diff-drive-stability-2026-12-08.md](docs/diff-drive-stability-2026-12-08.md)を参照してください。

`compare_drive_layouts.py`は、2輪差速、車型4輪、十字/X型4輪オムニ、X型のタイヤ方向違い、X配置へ2輪向きを重ねた構成を同じ外乱条件で再比較します。`optimize_drive_mechanism.py`は、球面接触、オムニ車軸の傾き、製造ばらつき、接触仰角、プリロード、固定輪寸法を sweep して最適機構候補を評価します。結果と前提は[docs/drive-layout-resimulation-2026-12-09.md](docs/drive-layout-resimulation-2026-12-09.md)を参照してください。

`simulate_yaw_coupling.py`は、2輪差速のその場ヨーについて、シャーシ、球殻、車輪、モーター速度、地面接触を連成させた感度解析を行います。90°ヨーは中央条件で0.408s、感度幅で0.304〜0.517sと出ますが、これは実機予測値ではありません。球殻滑りを避ける初期profileは0.9s側を使います。仮定、実測項目、設計への反映は[docs/yaw-coupling-sensitivity-2026-12-05.md](docs/yaw-coupling-sensitivity-2026-12-05.md)を参照してください。

```sh
python3 compare_drive_architectures.py
python3 compare_diff_drive_stability.py
python3 compare_drive_layouts.py
python3 optimize_drive_mechanism.py
python3 simulate_yaw_coupling.py
python3 -m pytest tests/test_drive_architectures.py tests/test_diff_drive_stability.py tests/test_drive_layouts.py tests/test_yaw_coupling.py -q
```

初回走行試験前の実測手順とCSV templateは[ヨー実測ブリングアップ手順](docs/yaw-bringup-measurements-2026-12-05.md)にまとめています。

## BB-8駆動の3D物理シミュレーション

`simulate_drive3d.py`は、従来検討の4輪クロスオムニを対象に、150mm球殻、内部キール、4個のオムニホイール、磁気ヘッドをMuJoCoの3D接触モデルとして積分し、ホスト側にコンパイルした`firmware/body/core`のC++制御器を200Hzで閉ループ接続します。平面近似にはなかったx/y結合、接触力分布、モーター応答遅れ、IMU・エンコーダノイズ、磁気ヘッドの横滑り・剥離をメトリクス化します。`--gpu`を付けるとMJX CUDA backendでNVIDIA GPU上の物理ステップを使います。GPU依存関係の`jax[cuda12]`はPython 3.12以降が必要です。

```sh
pip install -e '.[dev,drive3d]'
python3 simulate_drive3d.py --fast
python3 simulate_drive3d.py --gpu --duration 12.0 --velocity-x 0.5
python3 simulate_drive3d.py --gpu --magnet-option a20x5 --controller-acceleration 0.03 --duration 12.0
python3 simulate_drive3d.py --gpu --sweep
python3 -m pytest tests/test_drive3d_simulation.py -q
```

出力は`simulation/results/drive3d/`に保存されます。`baseline_trajectory.npz`は制御周期ごとの一般化座標を含み、`baseline_timeseries.png`は位置・傾き・車輪速度・duty・磁気ヘッド偏移を表示します。`--sweep`ではモーター遅れ、磁石吸引力、IMUノイズ、オムニホイール軸方向摩擦、磁気せん断上限、PTFE摩擦、鋼/鉛キールバラストと指令加速度、エンコーダ stall 保護の条件をまとめて`sweep/sweep_summary.json`へ書きます。sweep既定時間は起動入力停止時間+解放時間+2秒なので、各走行ケースにhead retention解放後の指令区間が入ります。`--fast`は起動中だけを見る短いsmoke用です。

球殻内面は球殻全体へFibonacci配置した768個の球要素で近似し、オムニホイールは接触幅を絞った3つの円筒ストリップで表します。磁気マストはφ20×5とφ15×3の2案を`MagnetSpec` registryとして持ち、CADのキャップ寸法・磁石面の沈み代・中心間隔・樹脂/球殻を含む総磁気ギャップ・カタログ零ギャップ保持力を入れてあります。実効吸力はHard Bot更新値の同極性φ15ペア・18.01mm実効ギャップ・中心1.01Nを既定にし、横方向復元力は0/5/10/15/20mmで0/0.19/0.30/0.34/0.36Nの補間表を使います。法線力のギャップ指数と横力スケールは12/21の滑り・剥離力実測で置き換えられるようパラメータ化してあります。頭部は46.16gの平滑シェル頭部質量、3箇所の1mm厚PTFEパッド、PTFE/アクリル摩擦0.15を既定にします。GPU backendとの一致を優先してパッド接触は小さい点接触球で近似し、平らなパッドの回転抵抗を入れない保守側モデルです。鋼122g/鉛177gのキールバラストは総質量だけでなく、低いキャビティ位置によるchassis重心下移動と慣性変化として入れてあります。磁気反力はballast込み重心まわりのトルクとしてchassisへ加え、駆動モーター反トルクはMuJoCoのjoint actuatorが両側へ掛けるため追加しません。MuJoCo/MJXの接触摩擦は等方性なので、ストリップ摩擦はローラーの軸方向損失として扱い、駆動方向のけん引は車輪モーター応答から換算した低次トルクを球殻へ与えて近似します。エンコーダも同じ rolling 制約近似から球体速度へ換算して合成します。`traction_effectiveness`、磁気吸力-ずれ特性、PTFE摩擦、キール質量/プリロード、head retention制御の上限/ランプ/センタリングゲインは実機校正が必要な主要パラメータです。内面をbeadで近似しているため、平滑なマストキャップ/球殻接触の粗さも長時間の保持予測に効く保守側近似です。

head retention制御は、起動後10秒の入力停止と10秒のトルクランプでは平面加速度0.002m/s²・速度0.01m/s・等価トルク0.5mN·mへ抑え、位置/速度LQRゲインを0、傾きゲインを5%へ落とします。起動後は3秒かけてLQRゲインを全量へ戻し、走行上限を加速度0.06m/s²・速度0.055m/s・等価トルク5mN·mへ解放します。静止時と起動時には傾きを頭部ずれの間接観測として使う低速センタリング速度を加えます。x軸センタリングはx移動中だけ継続し、純粋なy移動では横方向へ余分な速度を出さないように止めます。参照加速度と速度は成分ごとではなく平面ノルムで制限します。2026-12-06のT4/MJX検証では、鉛バラスト177g条件でx・y・斜め指令を15秒実行し、3/3で剥離0、最大横ずれ6.53mm、最大傾き16.53°、最大実速度20.4mm/sでした。入力停止を2秒へ短くするとy/斜めで剥離したため10秒を既定にしています。バラストなし400gでは静止20秒で4/5 seedが剥離し、この制御だけでは不足です。上限・解放時間・ゲインは12/21実測後に`--head-retention-*`とファームウェア設定で再校正してください。

## 頭部無線給電シミュレーション

`simulate_wireless_power.py`は、アクリル球殻を挟んで磁気結合ヘッドへバッテリーなしで給電する方式を評価します。軸対称磁気準静解析、コイル相互インダクタンス、磁石渦電流損、直列–直列共振回路、横ずれ、容量結合との比較を計算し、`docs/wireless-power-2026-12.md`、`simulation/results/wireless_power/`の図、`wireless_power_metrics.json`を再生成します。現在のレポートでは、曲面追従コイル・フェライト裏打ち・110kHz級・頭部平均0.5〜1W/短時間2Wという条件付きで実現可能としています。

```sh
python3 simulate_wireless_power.py
python3 -m unittest tests.test_wireless_power -v
```

既定ではレポートと`simulation/results/wireless_power/`を上書きします。検証だけなら出力先を分けられます。

```sh
python3 simulate_wireless_power.py --outdir /tmp/wireless_power_check --report /tmp/wireless-power-check.md
```

モデル仮定、推奨寸法、測定項目、容量結合を採用しない理由は[docs/wireless-power-2026-12.md](docs/wireless-power-2026-12.md)を参照してください。

## ESP32本体ファームウェア

`firmware/body/`には、クロス型4輪N20速度制御、6軸IMUを使った滑り検知と姿勢フィードバック、本体側で独立動作するToF縁検知減速停止、頷く/否定/喜び/催促/退避のBB-8動作プリミティブを実装しています。制御ロジックはArduino非依存のC++17コアで、LQRゲインと物理定数は`simulation/`から`scripts/sync_body_control_constants.py`で生成します。ESP32-S3/DRV8833/ICM-42688/VL53L4CDへの依存はHALとピン設定へ分離し、Hard Bot側の最終BOM確定後に差し替えられます。サーバー判断層や頭部ファームウェアとの無線統合はまだなく、現在のコマンド入力はUSBシリアルのbench interfaceです。

ホスト検証はリポジトリルートから次で実行できます。

```sh
python3 scripts/sync_body_control_constants.py --check
make -C firmware/body test
```

実機向けPlatformIOビルド、flash、USBシリアルのbenchコマンド、ピン割当、初回実測手順は[firmware/body/README.md](firmware/body/README.md)を参照してください。

## 頭部ファームウェア

`firmware/head/`には、本番頭部で使うSeeed XIAO ESP32S3 Senseのカメラノードと、旧頭部案のWaveshare ESP32-S3-Touch-LCD-1.28顔表示ノードがあります。2026-12-23の本番頭部は丸型LCDを持たないため、顔表示、頭部IMU、Waveshare内蔵分圧による電池計測は使いません。ESP-NOW wire protocol、暗号化pairing、カメラframe分割、native unit testを含みます。本体側モーター制御は`firmware/body/`に分かれています。

PlatformIO Core 6.2以降でnative testを実行できます。embedded buildには`AIDA_ESP_NOW_PMK`と`AIDA_ESP_NOW_LMK`が必要です。

```sh
python3 -m venv ~/.platformio-venv
~/.platformio-venv/bin/pip install platformio
~/.platformio-venv/bin/pio test -d firmware/head -e native
```

ESP-NOW key設定、XIAO向けbuild・flash・monitorコマンド、pairing、camera設定、旧Waveshareノードの扱い、未検証事項、wire formatは[firmware/head/README.md](firmware/head/README.md)と[firmware/head/docs/wire-protocol.md](firmware/head/docs/wire-protocol.md)を参照してください。

## 内部駆動ユニットと磁気ヘッドCAD

`cad/generate_drive_unit.py`は、ESP32/電源・ドライバキャリア用M2ボス、IMUリム、VL53L4CD×3棚を持つモーターフレーム、4個印刷するモーターポッド、18650電池ボックス用のキール/トレイ、φ20×5/φ15×3磁石用マストをCadQueryで生成します。キールには内寸52.0×24.0×11.0mmのバラストキャビティがあり、内部ユニット(ホイール除く)を約400g級へ調整します。既定はアクリ屋の150mm球(厚さ2.5mm)です。NUOLUX球に合わせるときは`sphere_outer_diameter` / `shell_thickness`を変更して再生成します。

`cad/generate_head_parts.py`は、12/21保持試験用のφ20×5/φ15×3ダミー頭部とバラスト室、φ15×3磁石を使う量産機能インナーコア、XIAO Sense・502030 LiPoの収納、旧LCD位置を平滑に閉じた交換式BB-8風コスメティックシェルを生成します。丸型LCD、そのポケット、旧表示面の大型挿入部は廃止しました。頭部の主なクリアランスは、コア底面の一般クリアランス1.50mm、磁石内側縁クリアランス0.35mm、コア/外装ドーム間0.50mmです。磁石は左右同極性で、マスト側の追加沈み代12.0mmを含めた総磁石面間ギャップを約18mmに設定し、吸引力を1N級へ抑えます。印刷目安はコア/ダミーがPETGで3 walls・15〜20% infill、外装がLW-PLAで2〜3 walls・infill 0%です。磁石ポケット内はエポキシ接着、コア底面3箇所には約1mm厚のPTFEパッドを貼ります。詳細な寸法、重量budget、組立手順は`cad/head_notes.md`、磁気保持の再評価は[docs/head-retention-2026-12-05.md](docs/head-retention-2026-12-05.md)を参照してください。

再生成はリポジトリのルートで実行します。

```sh
# Debian/Ubuntuではgmshのために先に `sudo apt-get install -y libglu1-mesa`
python3 -m venv .venv-cad
. .venv-cad/bin/activate
pip install -r cad/requirements.txt
python3 cad/generate_drive_unit.py
python3 cad/generate_head_parts.py
```

生成物は`cad/output/`のSTL・STEP・3DM・`validation.json`・`head_validation.json`・`drive_layout.json`、`cad/renders/`のPNG、`cad/drive_unit_notes.md`、`cad/head_notes.md`です。寸法根拠、印刷向き、組立注意はそれぞれのnotesを参照してください。両方のnotesもスクリプトが上書き生成するため、内容を変えるときは生成スクリプト側を編集します。

## 出力と確認

`make_diagram2.py`は`png/system_diagram.png`を保存します。スクリプト内で収まり具合を検査しているテキストがすべて枠内に収まったときは`all fit`を表示します。収まらなかった場合は`OVERFLOW [...]`と`has overflow`を表示しますが、それでもPNGは保存されます。

`build_pdf.py`は`03260259-石津敦貴.pdf`を保存します。実行中は各文章ブロックや表の終端位置を表示します。`OVERFLOW`を含む行が出た場合は様式や表からはみ出しているのでPDFを確認してください。警告が出てもスクリプトは最後まで実行され、PDFは保存されます。

判断層とシミュレーションには`pytest`から実行できる自動テストとGitHub ActionsのCIがあります。CIはPython 3.10〜3.12で`ruff check src tests scripts`、`pytest -q`、`aida-jev-benchmark --iterations 3 --mock-llm-latency-ms 1`を実行し、viewerでは`npm ci`後に`npm test`と`npm run build`を実行します。本体ファームウェアでは生成定数check、host test、sanitized host test、ESP32 buildを実行し、頭部ファームウェアではnative testと2種類のembedded buildを実行します。再生成後は次を確認してください。

1. `ruff check src tests scripts`と`pytest -q`が成功すること
2. `npm test`と`npm run build`が成功すること
3. `python3 scripts/sync_body_control_constants.py --check`と`make -C firmware/body test`が成功すること(本体ファームウェアを変更した場合は`make -C firmware/body test-sanitized`も)
4. `~/.platformio-venv/bin/pio test -d firmware/head -e native`が成功すること(頭部ファームウェアを変更した場合は2種類のembedded buildも)
5. `make_diagram2.py`が`all fit`を表示したこと
6. `build_pdf.py`の出力に`OVERFLOW`がないこと
7. `png/system_diagram.png`と`03260259-石津敦貴.pdf`を開き、表示崩れがないこと
8. 無線給電シミュレーションを再生成した場合は、`docs/wireless-power-2026-12.md`の表と`simulation/results/wireless_power/`の図が同じ実行で更新されていること
9. CADを再生成した場合は、`cad/output/validation.json`で`printed_stl`の`watertight`がすべてtrueかつ`solid_count`がすべて1、`printed_reference_interference`の`pass`がすべてtrue、`cad/output/head_validation.json`でも`printed_stl`の`watertight`/`solid_count`と`component_interference`・`printed_part_interference`の`pass`が同様に成功していること、`cad/renders/`の組立図に欠けた部品や意図しない重なりが見えないこと

## 編集時の注意

提出文、スケジュール、部品表は`build_pdf.py`内の文字列と配列に直接書かれています。構成図の図形、ラベル、注記は`make_diagram2.py`に書かれています。PDFやPNGを手で編集するのではなく、スクリプトを編集して再生成します。CADの形状・寸法は`cad/generate_drive_unit.py`と`cad/generate_head_parts.py`、無線給電レポートと図は`simulate_wireless_power.py`に書かれています。

`png/system_diagram.png`、`03260259-石津敦貴.pdf`、`docs/wireless-power-2026-12.md`、`simulation/results/`、`cad/output/`、`cad/renders/`、`cad/drive_unit_notes.md`、`cad/head_notes.md`は生成物ですがgit管理下にあります。PDFは内容が同じでも再生成のたびにバイト列が変わり、git上で差分として出ることがあります。CADのSTEP/3DMも再生成でバイト列が変わることがあります。

## 調達・実測準備

- [2026-12 本番機構部品表・発注リスト](docs/bom-order-2026-12.md): 2輪差速カート、頭部ヨーサーボ、低重心バラスト、車型4輪フォールバックの購入品。電源構成と球側/頭部インターフェースのたたき台も含む
- [頭部無線給電シミュレーション](docs/wireless-power-2026-12.md): 頭部バッテリーレス化の成立条件、推奨コイル/周波数/電力設計、12/21保持試験と同時に測る項目を含む
- [磁気ヘッド保持の再評価](docs/head-retention-2026-12-05.md): φ15磁石・総ギャップ約18mm・左右同極性の根拠、バラスト条件、12/21保持試験で測る値を含む
