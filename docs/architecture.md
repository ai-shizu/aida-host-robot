# AIDA アーキテクチャ

この文書は `main` にマージ済みのコードと資料だけを対象にする。現行 `main` にはロボット側通信クライアントはまだないが、球側本体ファームウェア、頭部ファームウェア、サーバー判断層API、BB-8球体駆動の制御シミュレーション、頭部無線給電シミュレーション、内部駆動ユニットCAD生成、AIDA Design Studio、mechanism explainer rendererは実行できるコードとして入っている。アーキテクチャの根拠は次の9種類に分かれる。

1. **実行できる資料生成系**: `make_diagram2.py` と `build_pdf.py`
2. **実行できるサーバー判断層**: `src/aida_server/` のFastAPI HTTP/WebSocket API、Facilitator、Jev、LLM fallback、参加者メモリ、BB-8動作コマンド契約
3. **実行できるシミュレーション**: `simulate_bb8.py`、`simulate_wireless_power.py` と `simulation/`
4. **実行できるCAD生成系**: `cad/generate_drive_unit.py` と `cad/generate_head_parts.py`
5. **実行できる設計ビューアと説明アニメーション**: `viewer/`、`index.html` のAIDA Design Studio、`explainer.html` のmechanism explainer
6. **提出資料に書かれたシステム設計**: BB-8式球体、磁気結合ヘッド、Wi-Fi/BLEリンク
7. **2026-12 部品表のインターフェースたたき台**: 球側 ESP32-S3、DRV8833、エンコーダ、IMU、ToF、ESP-NOW、電源分離
8. **実行できる頭部ファームウェア**: `firmware/head/` のcamera node、wire protocol、ESP-NOW transport。display nodeは旧頭部案の参照実装
9. **実行できる球側本体ファームウェア**: `firmware/body/` の制御コア、ESP32 hardware adapter、安全停止、serial velocity commands

したがって図も「実装済み」「設計」「たたき台」を分けて示す。部品表のほうが提出資料より具体的な部品を示す箇所では部品表を優先する。ピン割当はたたき台であり、ファームウェア実装時に変わり得る。未マージの実装予定や、根拠のない配線・プロトコルは図に含めない。各ノードと矢印の根拠は末尾の[トレーサビリティ](#トレーサビリティ)に対応づけている。

## 1. 資料生成アーキテクチャ（実装済み）

`make_diagram2.py` がシステム構成図 PNG を生成し、`build_pdf.py` が公式様式 PDF・その PNG・フォントを使って提出用 PDF を組み立てる。

```mermaid
flowchart LR
  subgraph INPUTS["入力"]
    TEMPLATE["TEMPLATE: jishupro-Scketch2026-ALL.pdf<br/>公式様式"]
    PJPFONTS["PJPFONTS: fonts/NotoSansCJKjp-*.otf<br/>PNG描画用フォント"]
    IPAFONT["IPAFONT: /usr/share/fonts/opentype/ipafont-gothic/ipag.ttf<br/>PDF埋め込みフォント"]
  end

  subgraph GENERATORS["生成スクリプト"]
    DIAGRAM["DIAGRAM: make_diagram2.py<br/>構成図の描画と収まり検証"]
    PDFBUILD["PDFBUILD: build_pdf.py<br/>様式への転記と部品表生成"]
  end

  subgraph OUTPUTS["出力"]
    PNG["PNG: png/system_diagram.png<br/>AIDAシステム構成図"]
    PDF["PDF: 03260259-石津敦貴.pdf<br/>提出用PDF"]
  end

  PJPFONTS -->|FontProperties| DIAGRAM
  DIAGRAM -->|plt.savefig| PNG
  TEMPLATE -->|insert_pdf| PDFBUILD
  IPAFONT -->|insert_text用フォント| PDFBUILD
  PNG -->|insert_image| PDFBUILD
  PDFBUILD -->|doc.save| PDF
```

## 2. 制御・給電シミュレーション（実装済み）

### 2.1 BB-8制御シミュレーション

`simulate_bb8.py` は、BOM由来の物理パラメータと連続時間LQRコントローラを使い、x/yの2平面に分解した転がり球モデルを積分する。結果はメトリクスJSON・時系列PNG・アニメーションGIF・ロバスト性PNGとして出力し、`tests/test_bb8_simulation.py` が安定性・追従・外乱応答・パラメータ誤差・アクチュエータ余裕を検証する。

```mermaid
flowchart LR
  CLI["CLI: simulate_bb8.py<br/>シナリオ実行と結果出力"]
  PARAMS["PARAMS: PhysicalParameters<br/>質量・寸法・減衰・トルク上限"]
  CTRL["CTRL: DecoupledLQRController<br/>連続時間LQR + トルク飽和"]
  REF["REF: MinimumJerk / Static<br/>位置・速度参照"]
  SCEN["SCEN: simulate_closed_loop<br/>x/y平面をDOP853で積分"]
  DYN["DYN: planar_dynamics<br/>球殻並進 + 内部振子"]
  RESULT["RESULT: SimulationResult<br/>状態・参照・トルク時系列"]
  MET["MET: evaluate_result / metrics_pass<br/>誤差・整定・傾き・トルク"]
  VIZ["VIZ: visualize.py<br/>時系列・ロバスト性・アニメーション"]
  OUT["OUT: simulation/results<br/>PNG / GIF / JSON"]
  TEST["TEST: tests/test_bb8_simulation.py<br/>安定性・追従・外乱・ロバスト性"]

  CLI --> PARAMS
  CLI --> CTRL
  CLI --> SCEN
  PARAMS --> CTRL
  PARAMS --> DYN
  REF --> SCEN
  CTRL -->|ControlCommand: axis/motor torque| SCEN
  SCEN <-->|solve_ivpが状態と微分を反復評価| DYN
  SCEN --> RESULT
  RESULT --> MET
  RESULT --> VIZ
  MET -->|bb8_metrics.json| OUT
  VIZ -->|PNG/GIF| OUT
  TEST -.->|検証| PARAMS
  TEST -.->|検証| CTRL
  TEST -.->|検証| SCEN
```


### 2.2 頭部無線給電シミュレーション

`simulate_wireless_power.py` は、球側マストから磁気結合ヘッドへバッテリーなしで給電する方式を評価する。`simulation/wireless_power.py` のシナリオモデル、軸対称磁気準静解析、フィラメント相互インダクタンス、直列–直列共振回路を使い、磁石径・コイル形状・フェライト有無、周波数、負荷、横ずれ、容量結合代替案を比較する。出力は`simulation/results/wireless_power/`のPNG・metrics JSONと、`docs/wireless-power-2026-12.md`のレポートである。

```mermaid
flowchart LR
  WCLI["WCLI: simulate_wireless_power.py<br/>scenario評価・plot・report生成"]
  WSCEN["WSCEN: make_scenarios<br/>shell/magnet/coil/ferrite 4案"]
  WPHYS["WPHYS: AxisymmetricSolver + filament inductance<br/>磁気準静解析・相互/自己インダクタンス"]
  WCIR["WCIR: simulate_series_series_link<br/>共振link・rectifier/load"]
  SWEEP["SWEEP: frequency / load / misalignment<br/>capacitive alternative"]
  WSTATIC["WSTATIC: magnet static field<br/>フェライト磁界・形状プロット"]
  WOUT["WOUT: wireless_power metrics + PNG<br/>scenario/frequency/misalignment等"]
  WREPORT["WREPORT: wireless-power-2026-12.md<br/>結論と成立条件"]
  WTEST["WTEST: test_wireless_power.py<br/>solver・結合・シナリオ検証"]

  WCLI --> WSCEN
  WSCEN --> WPHYS
  WPHYS --> WCIR
  WCIR --> SWEEP
  WSCEN --> WSTATIC
  SWEEP --> WOUT
  WSTATIC --> WOUT
  WOUT --> WREPORT
  WCLI -->|write_report| WREPORT
  WTEST -.->|解析解との inductance 比較| WPHYS
  WTEST -.->|曲面/平面と磁石径の結合を検証| WSCEN
```

レポートの結論は条件付きで実現可能という解析結果であり、無線給電ハードウェアが実装済みという意味ではない。推奨案はφ15磁石・球面追従コイル・フェライト裏打ち・110kHz級で、5V/2W出力時の計算値は入力2.85W、効率70%、磁石渦電流損0.43Wである。実機採用には平均0.5〜1W・短時間2W級への頭部電力削減、コイル実装、発熱と効率の実測が必要である。


## 3. サーバー判断層アーキテクチャ（実装済み）

`src/aida_server/` は、ASR部分結果/確定結果・イベント・参加者プロフィールをHTTP/WebSocketで受け取り、Facilitatorが会話状態を更新し、Jevが介入/退避・発話・BB-8動作コマンドを返す判断層である。WebSocketの`decision`は2段階ストリームで、発話生成を待たないprovisionalな`decision.reaction`を先に返し、同じ`decision_id`の最終`decision`で`speech`・`tts.speak`・`motions`・`remaining_motions`・`trace`を返す。HTTP `/decision`は従来どおり最終`Decision`だけを返す。サーバー合成済み音声は`POST /v1/sessions/{session_id}/audio/output`で受け取り、専用WebSocket `/v1/body/{session_id}` からmono PCM 16kHzのchunkとして本体receiverへ転送する。LLMはOpenAI互換APIへ接続し、未設定・失敗・遅延・不正形式ではdeterministic fallbackへ縮退する。参加者メモリは同意前提で、export/delete APIはセッション参加者に限定され、任意のファイル永続化を持つ。

```mermaid
flowchart LR
  ENTRY["ENTRY: __main__.py / benchmark.py<br/>server起動・latency benchmark"]
  CLIENT["CLIENT: HTTP/WebSocketクライアント<br/>ロボット側クライアントは未実装"]
  API["API: FastAPI create_app<br/>sessions / utterances / events / decision<br/>memory / metrics / ws"]
  FSVC["FSVC: FacilitatorService<br/>セッション・ロック・共有リソース"]
  FAC["FAC: Facilitator<br/>ConversationState・transcript・events"]
  JEV["JEV: JevDecisionEngine<br/>signals → retrieve → reaction → mode/speech/motion"]
  SPOT["SPOT: KeywordSpotter<br/>ASRキーワード正規化・文脈判定"]
  TOPIC["TOPIC: TopicEngine + topics.json<br/>話題コーパス"]
  CG["CG: CommonGroundHunter<br/>共通点候補"]
  MEM["MEM: ParticipantMemoryStore<br/>同意・削除・任意永続化"]
  LLM["LLM: OpenAICompatible / Mock / Disabled<br/>timeout/error時はfallback"]
  TTS["TTS: TTSPlanner<br/>tts.speak normalコマンド"]
  MOTION["MOTION: MotionPlanner<br/>immediate / final / remaining motions"]
  REACT["REACT: NonverbalReaction<br/>provisional低振幅motion<br/>300ms目標"]
  DEC["DEC: Decision<br/>speech + tts + motions<br/>remaining_motions + trace"]
  LAT["LAT: LatencyTracker<br/>total + reaction_ready metrics"]

  ENTRY -->|uvicorn起動| API
  ENTRY -->|latency benchmark| JEV
  CLIENT -->|HTTP/WS request JSON| API
  API --> FSVC
  FSVC --> FAC
  FAC --> SPOT
  FAC -->|utterance/event更新後にstream_decide| JEV
  JEV --> TOPIC
  JEV --> CG
  FSVC --> MEM
  CG --> MEM
  JEV -->|短いJSONでmode/発話生成| LLM
  LLM -->|mode/発話JSON または timeout/error| JEV
  JEV --> TTS
  JEV --> MOTION
  JEV -->|heuristic modeで先行yield| REACT
  REACT -->|WS decision.reaction| API
  JEV -->|最終yield| DEC
  DEC -->|WS decision / HTTP response| API
  API -->|decision.reaction → decision / HTTP最終Decision| CLIENT
  FSVC -->|total/reaction_ready traceを記録| LAT
  API -->|GET/DELETE memory（参加者限定）| MEM
```

`decision`応答の`motions[]`は位置制御ではなく、`approach` / `retreat` / `turn_to` / `nod` / `deny` / `joy` / `prompt` / `dim_face` / `restore_face`の高水準プリミティブである。WebSocketでは最初の`decision.reaction`が最大300ms・低振幅の先行コマンドを運び、最終`decision`の`remaining_motions`が先行分を差し引いた残りを示す。`linear_x` / `linear_y`は頭の向きと独立したテーブル座標の正規化速度、`head_yaw_rate_dps`は頭の舵取り速度であり、実機側ではToF縁検知と安全上限を常に優先する。


## 4. AIDA システム構成（ロボット設計 + 実装済みサーバー）

この図は、提出資料と部品表に定義されたロボット側設計と、実装済みサーバー判断層の関係である。部品表で具体化された球側制御・センサー・駆動・頭部音声は部品表の名称を使う。ロボット側ファームウェアと通信クライアントは未実装なので、ロボットとサーバーのリンクは設計上の終端関係として示す。

```mermaid
flowchart LR
  ENV["ENV: 初対面の二人とテーブル環境"]

  subgraph ROBOT["AIDAロボット"]
    direction LR
    BALL["BALL: 球体ユニット<br/>ESP32-S3-DevKitC-1<br/>DRV8833×2 + エンコーダ付きモーター×4<br/>ICM-42688-P / VL53L4CD×3<br/>2S 18650 + 5Vレギュレータ<br/>CAD: frame / pod×4 / keel / mast"]
    HEAD["HEAD: LCDなし頭部ユニット<br/>XIAO ESP32S3 Sense<br/>PDMマイク<br/>頭部LiPo"]

    BALL <-->|ESP-NOW wire protocol（頭部側実装、球側未実装）| HEAD
    BALL ---|球殻越しの磁気結合| HEAD
  end

  SERVER["SERVER: 判断層API（実装済み）<br/>FastAPI HTTP/WebSocket<br/>Facilitator / Jev<br/>LLM fallback / participant memory<br/>Decision stream: reaction + speech/tts/motions"]

  ENV <-->|観測・発話・表情・物理的接近/退避| ROBOT
  ROBOT <-->|Wi-Fi/BLE設計: 音声・状態 ↔ reaction/Decision| SERVER
```

読み方:

- `ESP-NOW wire protocol` は部品表の内部無線案を頭部ファームウェアが実装したものである。pairing announceはbroadcast、pairing後のheartbeat・telemetry・ack・camera frameは暗号化unicastである。球側body制御は実装済みだが、ESP-NOW peer側はまだない。
- `Wi-Fi/BLE設計` は提出用システム構成図が描くロボット全体とサーバー間のリンクである。どちら側のESP32が終端になるかは未確定なので、この図ではロボット全体を終端にする。
- サーバー内部は実装済みで、詳細は[サーバー判断層アーキテクチャ](#3-サーバー判断層アーキテクチャ実装済み)に示す。未実装なのはロボット側のHTTP/WebSocketクライアントと、body firmwareをserver/headへ接続する通信bridgeである。

### 設計ソース間の差異

- 提出資料は「N20ギアモーター」「6軸IMU」「ToFセンサー」と一般名で書く。2026-12部品表は、エンコーダ付きモーター、DRV8833、ICM-42688-P、VL53L4CD×3へ具体化しているため、図では部品表の本線部品を使う。
- 提出資料には振動モーターがあるが、2026-12部品表には発注品もピン割当もない。現時点で配線できる確定要素ではないため、ハードウェア構成図には描かない。
- 提出資料のWi-Fi/BLEはロボット全体とサーバー間の設計リンク、部品表のESP-NOWは頭部と球体間の内部無線案として扱う。

## 5. 球側インターフェースと電源（たたき台）

### 5.1 電源

```mermaid
flowchart LR
  BATT["BATT: 2S 18650<br/>7.4V公称"]
  SW["SW: スイッチ"]
  MOTORPWR["MOTORPWR: DRV8833 VM×2"]
  REG["REG: Pololu S9V11E2F5<br/>5V昇降圧"]
  LOGIC["LOGIC: ESP32-S3 / IMU / ToF"]

  BATT -->|直接| SW
  SW -->|モーター電源| MOTORPWR
  BATT -->|入力| REG
  REG -->|5Vロジック電源| LOGIC
```

6V定格モーターに対しては、初期PWM上限70〜80%、大容量電解コンデンサ、S字ランプ加速が部品表で指示されている。18650セルは取り出して1本ずつ充電する運用で、直列パックのまま充電しない。

### 5.2 制御・センサー配線

```mermaid
flowchart TB
  ESP32["ESP32: ESP32-S3-DevKitC-1"]
  HEADWAV["HEADWAV: 頭部Waveshare ESP32-S3"]
  DRV1["DRV1: DRV8833 #1"]
  DRV2["DRV2: DRV8833 #2"]
  M12["M12: モーター1/2<br/>エンコーダ付き"]
  M34["M34: モーター3/4<br/>エンコーダ付き"]
  IMU42688["IMU42688: ICM-42688-P"]
  TOF3["TOF3: VL53L4CD×3"]
  USB["USB: USB-UARTデバッグ"]

  ESP32 <-->|ESP-NOW優先| HEADWAV
  ESP32 -->|M1: GPIO4/5, M2: GPIO6/7 PWM| DRV1
  ESP32 -->|M3: GPIO15/16, M4: GPIO17/18 PWM| DRV2
  DRV1 --> M12
  DRV2 --> M34
  M12 -->|M1: GPIO8/9, M2: GPIO10/11| ESP32
  M34 -->|M3: GPIO12/13, M4: GPIO14/21| ESP32
  IMU42688 <-->|SPI: SCK35 MISO37 MOSI36 CS38 INT39| ESP32
  TOF3 <-->|I2C: SDA47 SCL48; XSHUT/INT GPIO40-45| ESP32
  ESP32 ---|USB-UART| USB
```

注意:

- DRV8833のPWMは20kHz以上で静音化しやすく、初期値25〜30kHzが提案されている。
- IMUは高レート・低遅延のためSPI優先。I2Cでも動くが制御ループではSPIを使う案である。
- VL53L4CDは3個とも既定I2Cアドレスが同じなので、XSHUTで1個ずつ起動してアドレスを振り直す。
- 上記GPIOはたたき台であり、DevKitCの実ピン配置とstrapping pin、特にGPIO35以降の実装可否を確認して確定する。

## 6. メカニカルCAD（実装済み）

### 6.1 内部駆動ユニットCAD

`cad/generate_drive_unit.py` はCadQueryで内部駆動ユニットをパラメトリック生成する。モーターフレーム、4個のモーターポッド、電池トレイと低重心バラストキャビティ、磁石を追加12mm沈めたφ20/φ15マスト、側面キャリア上のESP32/DRV8833/5Vレギュレータ、中央IMU、3個のToF参照配置をSTL/STEPまたは`drive_layout.json`へ出力し、組立STEP/3DM、レンダリング、watertight・球内クリアランス・参照部品干渉の`validation.json`を生成する。

```mermaid
flowchart TB
  DP["DP: DriveParams<br/>球殻・ホイール・モーター・電池・磁石寸法"]
  FRAME["FRAME: make_motor_frame"]
  POD["POD: make_motor_pod ×4<br/>ストラップスロット + ±2mm調整"]
  KEEL["KEEL: make_keel_battery_tray<br/>2S電池ボックス + ballast cavity"]
  MAST["MAST: make_mast<br/>2磁石マスト + 12mm追加recess"]
  ELEC["ELEC: electronics_layout<br/>ESP32/DRV8833/5V/IMU/ToF reference volumes"]
  LAYOUT["LAYOUT: drive_layout.json<br/>viewer共用のCAD座標"]
  EXPORT["EXPORT: export_shape<br/>個別STL/STEP"]
  ASM["ASM: assembly<br/>frame + pod×4 + keel + mast20"]
  VALID["VALID: validate_meshes / validate_interferences<br/>watertight・クリアランス・干渉"]
  RENDER["RENDER: render_views"]
  CADOUT["CADOUT: cad/output<br/>STL / STEP / 3DM / validation + layout JSON"]
  CADPNG["CADPNG: cad/renders<br/>組立PNG"]

  DP --> FRAME
  DP --> POD
  DP --> KEEL
  DP --> MAST
  DP --> ELEC
  ELEC --> VALID
  ELEC --> RENDER
  ELEC --> LAYOUT
  LAYOUT --> CADOUT
  FRAME --> EXPORT
  POD --> EXPORT
  KEEL --> EXPORT
  MAST --> EXPORT
  FRAME --> ASM
  POD -->|4回転配置| ASM
  KEEL --> ASM
  MAST --> ASM
  EXPORT --> CADOUT
  ASM --> CADOUT
  ASM --> VALID
  VALID -->|validation.json| CADOUT
  ASM --> RENDER
  RENDER --> CADPNG
```


### 6.2 磁気ヘッドシェルCAD

`cad/generate_head_parts.py` は、磁気ヘッドの印刷部品をCadQueryで生成する。φ20×5/φ15×3ダミー頭部とバラスト室、量産機能インナーコア、リアカバー、旧LCD位置を平滑に閉じた交換式BB-8風front/rearコスメティックシェルを出力し、総磁石面間ギャップ約18mmの保持条件に合わせ、XIAO Sense・502030 LiPo・電池breakoutの簡略envelopeと球殻参照に対して干渉を検証する。

```mermaid
flowchart TB
  HP["HP: HeadParams<br/>磁石・球・core/shell・電装envelope寸法"]
  DUMMY["DUMMY: make_dummy_head<br/>m20/m15保持試験頭部 + ballast lid"]
  CORECAD["CORECAD: make_core_front + rear_cover<br/>機能インナーコア"]
  SHELLCAD["SHELLCAD: cosmetic shell front/rear<br/>交換式BB-8風外装"]
  REFCAD["REFCAD: reference meshes + sphere<br/>XIAO/LiPo/breakout/球殻"]
  HEXPORT["HEXPORT: export_shape<br/>STL/STEP/3DM"]
  HVALID["HVALID: validate_stls + interference<br/>watertight・交差体積・重量概算"]
  HRENDER["HRENDER: render_views"]
  HOUT["HOUT: cad/output<br/>head STL/STEP/3DM/head_validation.json"]
  HPNG["HPNG: cad/renders<br/>head assembly PNG"]
  HNOTES["HNOTES: cad/head_notes.md<br/>寸法・重量budget・組立注意"]

  HP --> DUMMY
  HP --> CORECAD
  HP --> SHELLCAD
  HP --> REFCAD
  DUMMY --> HEXPORT
  CORECAD --> HEXPORT
  SHELLCAD --> HEXPORT
  DUMMY --> HVALID
  CORECAD --> HVALID
  SHELLCAD --> HVALID
  REFCAD --> HVALID
  HEXPORT --> HOUT
  HVALID -->|head_validation.json| HOUT
  CORECAD --> HRENDER
  SHELLCAD --> HRENDER
  HRENDER --> HPNG
  HVALID --> HNOTES
```



## 7. Web可視化（実装済み）

### 7.1 AIDA Design Studio

`viewer/` と `index.html` は、ブラウザだけで動く3D機構ビューア・3面寸法図・システム構成図・設計レビューである。確定CADや制御コードではなく、原案寸法と仮寸法を明示しながら設計検討を見るための静的Webアプリであり、外部CDNやサーバーAPIへ依存しない。

```mermaid
flowchart LR
  USER["USER: 設計レビュー利用者"]
  HTML["HTML: index.html<br/>Viteエントリ"]
  MAINJS["MAINJS: viewer/main.js<br/>タブ・操作・選択・保存UI"]
  MODELJS["MODELJS: viewer/model.js<br/>寸法・部品・レビュー・計算"]
  SCENEJS["SCENEJS: viewer/scene.js<br/>Three.js 3D機構ビューア"]
  DRAWJS["DRAWJS: viewer/drawings.js<br/>mechanicalDrawing / architectureDrawing"]
  CANVAS["CANVAS: 3D表示<br/>外観/透過/断面/分解"]
  SVGOUT["SVGOUT: 寸法図SVG・構成図SVG<br/>保存/印刷/PDF"]
  TESTJS["TESTJS: viewer/model.test.js<br/>node --test"]
  BUILD["BUILD: npm run build<br/>Vite静的配信物dist/"]

  USER --> HTML
  HTML --> MAINJS
  MAINJS --> MODELJS
  MAINJS --> SCENEJS
  MAINJS --> DRAWJS
  MODELJS --> SCENEJS
  MODELJS --> DRAWJS
  SCENEJS --> CANVAS
  DRAWJS --> SVGOUT
  MAINJS -->|SVG/PNG保存| USER
  TESTJS -.->|寸法・停止距離・図面同期を検証| MODELJS
  TESTJS -.->|図面ラベルと安全停止を検証| DRAWJS
  MAINJS --> BUILD
```



### 7.2 mechanism explainer renderer

`explainer.html` と `viewer/explainer.js` は、CadQuery出力STL、低ポリ化した頭部shell、`drive_layout.json`の電装配置を使う30秒のThree.js説明アニメーションである。ESP32/DRV8833/IMU/ToFの参照部品、配線overlay、part labelを同じCAD座標で表示する。`scripts/render_explainer.py` はVite dev serverを起動または再利用し、Chrome DevTools Protocol経由で`window.__setFrame`を決定的に進め、JPEG frameをsystem ffmpegまたは`imageio-ffmpeg`同梱バイナリでMP4へ、代表frameをPNG stillsへ出力する。CDP endpointがなければheadless Chromeを自動起動する。

```mermaid
flowchart LR
  EXHTML["EXHTML: explainer.html<br/>Vite explainer entry"]
  EXJS["EXJS: viewer/explainer.js<br/>Three.js scene / wiring overlay / keyframes"]
  CADASSET["CADASSET: CadQuery STL + drive_layout.json<br/>frame/pod/keel/mast/shell/electronics"]
  VITE["VITE: vite.config.js<br/>index + explainer multi-entry"]
  RENDER["RENDER: scripts/render_explainer.py<br/>server起動・CDP capture"]
  CDP["CDP: Chrome DevTools Protocol<br/>__sceneReady / __setFrame / screenshot"]
  FF["FF: system/imageio ffmpeg<br/>JPEG frame sequence → MP4"]
  ART["ART: artifacts/explainer<br/>MP4 + representative PNG stills"]
  USER["USER: viewer / reviewer"]

  CADASSET -->|STL/layout import| EXJS
  EXHTML --> EXJS
  VITE --> EXHTML
  RENDER -->|起動または再利用| VITE
  RENDER --> CDP
  CDP -->|deterministic frame指定| EXJS
  EXJS -->|scene screenshot| CDP
  CDP -->|JPEG/PNG frames| RENDER
  RENDER --> FF
  FF --> ART
  USER --> EXHTML
```


## 8. 頭部ファームウェアとインターフェース

2026-12-23の本番頭部は丸型LCDを持たない。本番で使うhead firmwareはXIAO camera nodeだけである。Waveshare display node、GC9A01A renderer、QMI8658 readerは旧頭部案の参照実装として残る。この節とトレーサビリティで`DISPAPP`、`WAVE`、`LCD`、`IMU`、顔表示を指す部分は、本番構成ではなくその参照実装を示す。`FaceCommand`、`MotionCue`、`dim_face`のserver contractはまだ本番頭部へ合わせて整理していない。現行XIAO nodeは顔命令を受けてもunsupported acknowledgementを返す。

### 8.1 頭部ファームウェア（実装済み）

`firmware/head/` は、XIAO camera nodeと旧Waveshare display nodeを1つのPlatformIO projectでビルドする。ESP32非依存のwire protocolとcamera fragmentation、face modelを`aida_core`へ置き、ESP-NOW transportとboard pin profileを`aida_embedded`、旧display/IMU driverを`aida_display`へ分ける。球側body制御は実装済みだがESP-NOW peerは未実装である。head nodeはbody peerをpairingし、暗号化unicastでheartbeat・ack・telemetry・camera frameを送る設計である。

```mermaid
flowchart LR
  BODY["BODY: 球側制御 + 通信bridge<br/>body制御は実装済み、通信peerは未実装"]
  CAMAPP["CAMAPP: camera_node<br/>capture/control/heartbeat"]
  DISPAPP["DISPAPP: display_node<br/>face/IMU/heartbeat"]
  CORE["CORE: aida_core<br/>wire protocol / fragmentation / face model"]
  LINK["LINK: EspNowLink<br/>pairing + encrypted unicast"]
  CAM["CAM: XIAO OV camera"]
  LCD["LCD: GC9A01A face renderer"]
  IMU["IMU: QMI8658 reader"]
  FWTEST["FWTEST: test_protocol<br/>native unit tests"]

  CAM --> CAMAPP
  CAMAPP --> CORE
  DISPAPP --> CORE
  CAMAPP --> LINK
  DISPAPP --> LINK
  LINK <-->|PairingAnnounce broadcast<br/>encrypted unicast heartbeat/ack/telemetry/camera| BODY
  DISPAPP --> LCD
  DISPAPP --> IMU
  FWTEST -.->|wire format・fragmentation・face modelを検証| CORE
```

実機未検証の項目は`firmware/head/README.md`に明示されている。したがってこの図はcompileとnative testで確認済みのコード構造を示し、実機の電気的・無線性能が確認済みという意味ではない。

### 8.2 頭部インターフェース配線（たたき台）

```mermaid
flowchart LR
  XIAO["XIAO: XIAO ESP32S3 Sense<br/>camera + PDM microphone node<br/>画像はbody peerへESP-NOW送信"]
  BODY["BODY: 球側ESP32-S3<br/>ESP-NOW peerは未実装"]
  LIPO["LIPO: DTP502035 300mAh<br/>頭部独立電源"]
  PH["PH: Adafruit JST-PH breakout<br/>充電・脱着インターフェース"]
  MIC["MIC: XIAO内蔵PDMマイク<br/>音声転送は未実装"]
  CAM["CAM: XIAO Sense OV camera"]

  LIPO --> PH
  PH -->|BAT padsへ直接配線| XIAO
  CAM --> XIAO
  MIC --> XIAO
  XIAO <-.->|ESP-NOW heartbeat/camera frame<br/>body peer未実装| BODY
```

頭部インターフェースでは、XIAOは画像取得・圧縮・送信に集中させ、実装済みcamera nodeがbody peerへESP-NOWでJPEG frameを送る。camera nodeは起動時streaming停止で、`Start`は10秒で自動停止し、通常は`CaptureOnce`を使う。本番頭部にWaveshare丸LCD、頭部IMU、INMP441はない。音声出力のMAX98357Aとスピーカーは球体側へ置く。XIAO内蔵PDMマイクの音声転送と、頭部バッテリー電圧計測は未実装である。

頭部無線給電シミュレーションは、このLiPo候補とは別に、球側マストからバッテリーなしで給電する解析案を示す。ただしコイル、インバータ、整流、発熱、効率は未実測なので、現時点では配線たたき台のLiPo候補を置き換えない。

## 9. 球体本体ファームウェア（実装済み）

`firmware/body/` は、BB-8式球体駆動の本体側制御である。Arduino非依存のC++17制御コアと、ESP32・DRV8833・エンコーダ・IMU・ToFへ接続する`BoardHal`実装を分ける。サーバー契約の高水準`MotionCommand`とUSB serialの`VEL`/`ACTION`を、加速度制限付き参照、simulationと同期したLQR、クロス駆動 kinematics、4輪速度PIへ変換する。ToF縁検知、IMU/encoder fault、滑り検知はコマンドより優先する。

```mermaid
flowchart LR
  CMD["CMD: MotionCommand<br/>サーバー高水準動作契約"]
  SERIAL["SERIAL: USB bench commands<br/>VEL / ACTION / STOP / RESET / STATUS"]
  PRIM["PRIM: MotionPrimitiveSequencer<br/>nod/deny/joy/prompt/retreat等"]
  REF["REF: acceleration-limited reference<br/>x/y position+velocity"]
  LQR["LQR: LqrStabilizer<br/>simulation同期gain + torque saturation"]
  MAP["MAP: torque-to-velocity map<br/>速度制御カスケード"]
  KIN["KIN: CrossDriveKinematics<br/>x輪対/y輪対へ配分"]
  WHEEL["WHEEL: WheelVelocityController×4<br/>feedforward+PI + slew/初期PWM上限"]
  HAL["HAL: BoardHal / ESP32 adapter<br/>PWM / encoder / IMU / ToF"]
  SAFE["SAFE: TofSafety / fault / slip<br/>edge/fault stopを最優先"]
  SYNC["SYNC: sync_body_control_constants.py<br/>simulation定数を生成"]
  BTEST["BTEST: test_body_control<br/>host C++ tests"]

  CMD -->|action| PRIM
  CMD -->|manual velocity| REF
  SERIAL --> CMD
  PRIM --> REF
  REF --> LQR
  LQR --> MAP
  MAP --> KIN
  KIN --> WHEEL
  WHEEL --> HAL
  HAL -->|encoder/IMU/ToF feedback| WHEEL
  HAL -->|attitude/odometry feedback| LQR
  SAFE -->|edge/fault/slipで減速・brake・latch| WHEEL
  HAL --> SAFE
  SYNC -->|control_constants.h生成| LQR
  BTEST -.->|LQR/kinematics/safety/primitives/HAL配線を検証| WHEEL
```

実機調整が必要なピン、符号、ToF閾値、滑り残差、yaw結合は`firmware/body/README.md`の初回持込み項目に残る。したがって制御構造は実装済みだが、実機パラメータは未同定である。

## 10. AIDA データフロー（実装済みAPI契約 + ロボット側設計）

観測から判断、先行する非言語反応、発話・身体動作への流れを示す。サーバー側の入力・判断・2段階応答モデルは実装済みAPI契約に合わせ、頭部内のcamera・face・ESP-NOWは実装済みファームウェアに合わせる。ロボットとサーバーをつなぐbody側bridgeとクライアントは未実装なので、`R -> S` / `S -> R` は実装済みのネットワークトラフィックではなく、実機が使う予定のAPI契約を表す。

```mermaid
sequenceDiagram
  autonumber
  participant P as 初対面の二人
  participant R as AIDAロボット(頭部+球体)
  participant S as サーバー判断層

  P->>R: 発話・表情・位置などを観測される
  R->>R: 頭部と球体が状態・観測データをESP-NOWで共有(たたき台)
  R->>S: HTTP/WSでutterance/eventを送信するAPI契約
  S->>S: FacilitatorがConversationStateを更新
  S->>S: Jevが信号・話題・共通点・参加者メモリを評価
  S-->>R: decision.reaction（provisional低振幅motion、300ms目標）
  S->>S: LLM判断/発話生成、失敗時はdeterministic fallback

  alt 介入が必要
    S-->>R: 最終decision応答 speech + tts.speak + remaining_motions
    R->>R: TTS計画とapproach/turn_to/nod等を頭部と球体へ配分
    R->>P: 通常声量TTSと頭部/球体の動作を提示
    R->>P: テーブル上の接近や退避を提示
  else 盛り上がっている
    S-->>R: retreatを含む最終decision応答
    R->>P: テーブルの脇へ退避する
  end

  R->>R: ToFが縁接近を検知したら本体側で減速停止
```

## トレーサビリティ

### 資料生成アーキテクチャ

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `INPUTS` / `GENERATORS` / `OUTPUTS` | 入力・生成スクリプト・出力を視覚的にまとめるグループ。個々の実体はこの表の下にある |
| `TEMPLATE` | [`SRC = 'jishupro-Scketch2026-ALL.pdf'`](../build_pdf.py#L5) |
| `PJPFONTS` | [`fonts/NotoSansCJKjp-Regular.otf` と `fonts/NotoSansCJKjp-Bold.otf` の読み込み](../make_diagram2.py#L9-L10) |
| `IPAFONT` | [`REG` / `BOLD` の IPA Gothic パス](../build_pdf.py#L7-L8) |
| `DIAGRAM` | [`make_diagram2.py` の描画処理](../make_diagram2.py#L1-L24) |
| `PDFBUILD` | [`build_pdf.py` の PDF 組立処理](../build_pdf.py#L1-L12) |
| `PNG` | [`png/system_diagram.png` への保存](../make_diagram2.py#L243-L244) |
| `PDF` | [`OUT = '03260259-石津敦貴.pdf'`](../build_pdf.py#L6) と [`doc.save`](../build_pdf.py#L221-L223) |
| `PJPFONTS --> DIAGRAM` | [`FontProperties` へのフォントファイル指定](../make_diagram2.py#L9-L10) |
| `DIAGRAM --> PNG` | [`plt.savefig('png/system_diagram.png')`](../make_diagram2.py#L243) |
| `TEMPLATE --> PDFBUILD` | [`doc.insert_pdf(src, from_page=2, to_page=3)`](../build_pdf.py#L58-L62) |
| `IPAFONT --> PDFBUILD` | [`insert_text` へのフォント指定](../build_pdf.py#L37-L52) |
| `PNG --> PDFBUILD` | [`p2.insert_image(..., filename='png/system_diagram.png')`](../build_pdf.py#L122) |
| `PDFBUILD --> PDF` | [`doc.save(OUT, deflate=True, garbage=4)`](../build_pdf.py#L221-L223) |

### BB-8制御シミュレーション

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `CLI` | [`simulate_bb8.py main()`](../simulate_bb8.py#L43-L127) |
| `PARAMS` | [`PhysicalParameters`](../simulation/model.py#L30-L113) |
| `CTRL` | [`DecoupledLQRController`](../simulation/controller.py#L88-L155) |
| `REF` | [`MinimumJerkReference2D`](../simulation/controller.py#L21-L60)、[`StaticReference2D`](../simulation/controller.py#L62-L79) |
| `SCEN` / `RESULT` | [`simulate_closed_loop`](../simulation/scenarios.py#L49-L113) と [`SimulationResult`](../simulation/scenarios.py#L15-L31) |
| `DYN` | [`planar_dynamics`](../simulation/model.py#L116-L143) |
| `MET` | [`evaluate_result`](../simulation/scenarios.py#L116-L171) と [`metrics_pass`](../simulation/scenarios.py#L279-L286) |
| `VIZ` | [`plot_timeseries`](../simulation/visualize.py#L60)、[`plot_robustness`](../simulation/visualize.py#L149)、[`make_animation`](../simulation/visualize.py#L185) |
| `OUT` | [`simulation/results` へのPNG/GIF/JSON出力](../simulate_bb8.py#L60-L110) |
| `TEST` | [`BB8SimulationTest`](../tests/test_bb8_simulation.py#L18-L172) |
| `CLI --> PARAMS/CTRL/SCEN` | [`PhysicalParameters()`・`DecoupledLQRController`・各シナリオ呼び出し](../simulate_bb8.py#L54-L83) |
| `PARAMS --> CTRL/DYN` | [`linearized_plant(params)`](../simulation/model.py#L146-L177) と [`planar_dynamics(..., params)`](../simulation/scenarios.py#L66-L71) |
| `REF --> SCEN` | [`reference.at(time_s)`](../simulation/scenarios.py#L68-L94) |
| `CTRL --> SCEN` | [`controller.command` が `ControlCommand` を返す](../simulation/controller.py#L143-L155) |
| `SCEN <--> DYN` | [`solve_ivp` の `rhs` と結果再計算](../simulation/scenarios.py#L67-L101) |
| `SCEN --> RESULT` | [`SimulationResult` 生成](../simulation/scenarios.py#L102-L113) |
| `RESULT --> MET/VIZ` | [`evaluate_result`・`plot_timeseries`・`make_animation`呼び出し](../simulate_bb8.py#L60-L83) |
| `MET/VIZ --> OUT` | [`bb8_metrics.json`・PNG/GIF出力](../simulate_bb8.py#L85-L110) |
| `TEST -.-> PARAMS/CTRL/SCEN` | [`tests/test_bb8_simulation.py` の各検証](../tests/test_bb8_simulation.py#L18-L172) |


### 頭部無線給電シミュレーション

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `WCLI` | [`simulate_wireless_power.py main()`](../simulate_wireless_power.py#L652-L801) |
| `WSCEN` | [`make_scenarios`](../simulation/wireless_power.py#L908-L971) と [`LinkScenario`](../simulation/wireless_power.py#L163-L172) |
| `WPHYS` | [`AxisymmetricSolver`](../simulation/wireless_power.py#L464-L512)、[`evaluate_link_impedance`](../simulation/wireless_power.py#L593-L688)、フィラメント相互インダクタンス（[`wireless_power.py`](../simulation/wireless_power.py#L213-L294)） |
| `WCIR` | [`simulate_series_series_link`](../simulation/wireless_power.py#L711-L793) |
| `SWEEP` | [`misalignment_sweep`](../simulate_wireless_power.py#L274-L310)、[`frequency_sweep`](../simulate_wireless_power.py#L360-L379)、[`load_sweep`](../simulate_wireless_power.py#L469-L481)、[`plot_capacitive_alternative`](../simulate_wireless_power.py#L426-L467) |
| `WSTATIC` | [`combined_magnet_field`](../simulation/wireless_power.py#L853-L872) と [`plot_geometry_static_field`](../simulate_wireless_power.py#L64-L180) |
| `WOUT` | [`wireless_power_metrics.json`](../simulation/results/wireless_power/wireless_power_metrics.json) と [`PNG出力`](../simulate_wireless_power.py#L704-L770) |
| `WREPORT` | [`write_report`](../simulate_wireless_power.py#L483-L649) と生成済みの[`wireless-power-2026-12.md`](wireless-power-2026-12.md) |
| `WTEST` | [`WirelessPowerTest`](../tests/test_wireless_power.py#L21-L127) |
| `WCLI --> WSCEN/WPHYS/WREPORT` | [`main()` の評価・出力シーケンス](../simulate_wireless_power.py#L652-L801) |
| `WSCEN --> WPHYS` | シナリオのshell/magnet/coil/ferriteを`evaluate_link_impedance`へ渡す処理（[`simulate_wireless_power.py`](../simulate_wireless_power.py#L212-L228)） |
| `WPHYS --> WCIR` | link impedanceをseries-series回路計算へ渡す処理（[`simulate_wireless_power.py`](../simulate_wireless_power.py#L212-L228)） |
| `WCIR --> SWEEP` | frequency/load/misalignmentで回路結果を再評価する処理（[`simulate_wireless_power.py`](../simulate_wireless_power.py#L274-L310)、[`simulate_wireless_power.py`](../simulate_wireless_power.py#L360-L379)、[`simulate_wireless_power.py`](../simulate_wireless_power.py#L469-L481)） |
| `WSCEN --> WSTATIC` | 各シナリオの磁石配置を静磁界計算とgeometry plotへ渡す処理（[`combined_magnet_field`](../simulation/wireless_power.py#L853-L872)、[`plot_geometry_static_field`](../simulate_wireless_power.py#L64-L180)） |
| `SWEEP/WSTATIC --> WOUT` | scenario・frequency・misalignment・geometry・capacitive PNGとmetrics JSONの出力（[`simulate_wireless_power.py`](../simulate_wireless_power.py#L683-L770)） |
| `WOUT/WCLI --> WREPORT` | artifact linkと表を`write_report`へ渡す処理（[`simulate_wireless_power.py`](../simulate_wireless_power.py#L483-L649)） |
| `WTEST -.-> WPHYS/WSCEN` | [`WirelessPowerTest`](../tests/test_wireless_power.py#L21-L127) |

### サーバー判断層

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `ENTRY` | [`__main__.py`](../src/aida_server/__main__.py#L11-L35) と [`benchmark.py`](../src/aida_server/benchmark.py#L28-L106) |
| `CLIENT` / `API` | [`create_app`](../src/aida_server/api.py#L26-L169) と [`API仕様`](../docs/server-decision-layer.md#L89-L165) |
| `FSVC` | [`FacilitatorService`](../src/aida_server/facilitator.py#L174-L272) |
| `FAC` | [`Facilitator`](../src/aida_server/facilitator.py#L43-L168) |
| `JEV` | [`JevDecisionEngine.stream_decide`](../src/aida_server/jev.py#L63-L225) |
| `SPOT` | [`KeywordSpotter`](../src/aida_server/asr.py#L80-L143) |
| `TOPIC` | [`TopicEngine`](../src/aida_server/topics.py#L39-L113) と [`topics.json`](../src/aida_server/data/topics.json) |
| `CG` | [`CommonGroundHunter`](../src/aida_server/common_ground.py#L10-L58) |
| `MEM` | [`ParticipantMemoryStore`](../src/aida_server/memory.py#L20-L137) と [`プライバシー`](../docs/server-decision-layer.md#L183-L189) |
| `LLM` | [`OpenAICompatibleClient`](../src/aida_server/llm.py#L47-L148)、[`MockLLMClient`](../src/aida_server/llm.py#L150-L218)、[`DisabledLLMClient`](../src/aida_server/llm.py#L220-L243) |
| `TTS` | [`TTSPlanner.to_command`](../src/aida_server/tts.py#L25-L32) と [`TTSCommand`](../src/aida_server/models.py#L154-L163) |
| `MOTION` | [`MotionPlanner.immediate_reaction`](../src/aida_server/motion.py#L15-L35) と [`remaining_after_immediate`](../src/aida_server/motion.py#L37-L55) |
| `REACT` | [`NonverbalReaction`](../src/aida_server/models.py#L191-L201) と先行`yield`（[`jev.py`](../src/aida_server/jev.py#L107-L123)） |
| `DEC` | [`Decision`](../src/aida_server/models.py#L204-L219) と最終`yield`（[`jev.py`](../src/aida_server/jev.py#L198-L221)） |
| `LAT` | [`LatencyTracker`](../src/aida_server/latency.py#L54-L110) の `reaction_ready` 集計 |
| `CLIENT --> API` | HTTPエンドポイントとWebSocket受付（[`api.py`](../src/aida_server/api.py#L44-L164)） |
| `API --> FSVC` | 各エンドポイントの `get_service()` 呼び出し（[`api.py`](../src/aida_server/api.py#L47-L164)） |
| `FSVC --> FAC` | セッションごとの `Facilitator` 生成と利用（[`facilitator.py`](../src/aida_server/facilitator.py#L197-L253)） |
| `FAC --> SPOT` | [`keyword_spotter.spot`](../src/aida_server/facilitator.py#L69-L90) |
| `FAC --> JEV` | [`Facilitator.stream_decide`](../src/aida_server/facilitator.py#L123-L141) |
| `JEV --> TOPIC/CG/LLM/TTS/MOTION` | [`JevDecisionEngine` の依存と `stream_decide` ステージ](../src/aida_server/jev.py#L44-L225) |
| `FSVC/CG --> MEM` | [`ParticipantMemoryStore` 注入](../src/aida_server/facilitator.py#L181-L190) と [`CommonGroundHunter`](../src/aida_server/common_ground.py#L10-L58) |
| `JEV --> REACT` | [`immediate_reaction`・`NonverbalReaction`生成・先行`yield`](../src/aida_server/jev.py#L107-L123) |
| `JEV --> DEC` | [`tts`・`motions`・`remaining_motions`・`trace`を持つ最終`Decision`生成](../src/aida_server/jev.py#L189-L221) |
| `REACT/DEC --> API --> CLIENT` | WebSocketが`decision.reaction`→`decision`を送信（[`api.py`](../src/aida_server/api.py#L150-L158)）。HTTPは[`decide`](../src/aida_server/facilitator.py#L255-L262)が最終`Decision`だけを返す |
| `FSVC --> LAT` | [`latency_tracker.record`](../src/aida_server/facilitator.py#L241-L253) |
| `API --> MEM` | [`GET/DELETE memory`](../src/aida_server/api.py#L94-L115) は `session_has_participant` でセッション参加者へ限定する |

### AIDA システム構成

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `ENV` | [`使用シーン・外観` の描画](../make_diagram2.py#L44-L77) |
| `HEAD` | [`頭部構成(分割)`](../build_pdf.py#L105)、[`統合・頭部・音声の発注品`](../docs/bom-order-2026-12.md#L65-L75)、[`頭部インターフェース`](../docs/bom-order-2026-12.md#L112-L118) |
| `BALL` | [`球体駆動`](../build_pdf.py#L101-L104)、[`12/14転がり実測の発注品`](../docs/bom-order-2026-12.md#L25-L45)、[`球側インターフェース`](../docs/bom-order-2026-12.md#L86-L110) |
| `ROBOT` | [`頭←→球間も無線`](../make_diagram2.py#L221-L224) |
| `SERVER` | [`FastAPI判断層API`](../src/aida_server/api.py#L26-L169)、[`FacilitatorService`](../src/aida_server/facilitator.py#L174-L272)、[`JevDecisionEngine`](../src/aida_server/jev.py#L44-L574)、[`server-decision-layer`](../docs/server-decision-layer.md#L14-L27) |
| `BALL <--> HEAD`（ESP-NOW） | [`無線 ESP-NOW` と `頭部ESP32-S3/丸液晶側とペアリング`](../docs/bom-order-2026-12.md#L102) |
| `BALL --- HEAD`（磁気結合） | [`球殻(t=3)越しに頭を磁気結合`](../make_diagram2.py#L188) |
| `ENV <--> ROBOT` | [`顔検出とマイクの方向`](../build_pdf.py#L111)、[`音声`](../build_pdf.py#L115)、[`接近・退避制御`](../build_pdf.py#L111) |
| `ROBOT <--> SERVER` | [`Wi-Fi/BLE` の設計リンク](../make_diagram2.py#L221-L224) と実装済みの [`HTTP/WebSocket API契約`](../docs/server-decision-layer.md#L89-L149)。ロボット側クライアントは未実装 |

### 球側インターフェースと電源

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `BATT` / `SW` / `MOTORPWR` | [`モーター系`](../docs/bom-order-2026-12.md#L81) |
| `REG` / `LOGIC` | [`ロジック系`](../docs/bom-order-2026-12.md#L82) |
| `BATT --> SW --> MOTORPWR` | [`2S 18650 → スイッチ → DRV8833 VM`](../docs/bom-order-2026-12.md#L81) |
| `BATT --> REG --> LOGIC` | [`2S 18650 → Pololu S9V11E2F5 → 5V`](../docs/bom-order-2026-12.md#L82) |
| `ESP32 <--> HEADWAV` | [`ESP-NOW`](../docs/bom-order-2026-12.md#L102) |
| `ESP32 --> DRV1` / `ESP32 --> DRV2` | [`モーター1〜4` のGPIO割当](../docs/bom-order-2026-12.md#L92-L95) |
| `DRV1 --> M12` / `DRV2 --> M34` | [`DRV8833` 2枚で4ch](../docs/bom-order-2026-12.md#L37) |
| `M12 --> ESP32` / `M34 --> ESP32` | [`エンコーダM1〜M4` のGPIO割当](../docs/bom-order-2026-12.md#L96-L99) |
| `IMU42688 <--> ESP32` | [`ICM-42688-P` のSPI割当](../docs/bom-order-2026-12.md#L100) |
| `TOF3 <--> ESP32` | [`VL53L4CD ×3` のI2C割当](../docs/bom-order-2026-12.md#L101) |
| `ESP32 --- USB` | [`デバッグ USB-UART`](../docs/bom-order-2026-12.md#L103) |

### 内部駆動ユニットCAD

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `DP` | [`DriveParams`](../cad/generate_drive_unit.py#L37-L138) |
| `FRAME` | [`make_motor_frame`](../cad/generate_drive_unit.py#L200-L261) |
| `POD` | [`make_motor_pod`](../cad/generate_drive_unit.py#L264-L331) |
| `KEEL` | [`make_keel_battery_tray`](../cad/generate_drive_unit.py#L334-L450) |
| `MAST` | [`make_mast`](../cad/generate_drive_unit.py#L492-L518) |
| `ELEC` | [`electronics_layout`](../cad/generate_drive_unit.py#L549-L624) |
| `LAYOUT` | [`drive_layout.json`](../cad/output/drive_layout.json) と書き出し処理（[`generate_drive_unit.py`](../cad/generate_drive_unit.py#L998-L1003)） |
| `EXPORT` | [`export_shape`](../cad/generate_drive_unit.py#L521-L525) |
| `ASM` | [`main()` のassembly構築](../cad/generate_drive_unit.py#L921-L1033) |
| `VALID` | [`validate_meshes`](../cad/generate_drive_unit.py#L690-L704) と [`validate_interferences`](../cad/generate_drive_unit.py#L717-L734) |
| `RENDER` | [`render_views`](../cad/generate_drive_unit.py#L805-L845) |
| `CADOUT` | [`cad/output` へのSTL/STEP/3DM/validation/layout出力](../cad/generate_drive_unit.py#L921-L1033) |
| `CADPNG` | [`renders/aida_drive_unit_*.png`](../cad/README.md#L5-L22) |
| `DP --> FRAME/POD/KEEL/MAST/ELEC` | 各生成関数とlayout関数が `DriveParams` を受け取る定義（[`frame`](../cad/generate_drive_unit.py#L200)、[`pod`](../cad/generate_drive_unit.py#L264)、[`keel`](../cad/generate_drive_unit.py#L334)、[`mast`](../cad/generate_drive_unit.py#L492)、[`electronics`](../cad/generate_drive_unit.py#L549)） |
| `FRAME/POD/KEEL/MAST --> EXPORT/ASM` | [`main()` のshape生成・export・assembly構築](../cad/generate_drive_unit.py#L921-L1033) |
| `ELEC --> VALID/RENDER` | 電装reference volumeをvalidation meshとrender itemへ追加する処理（[`generate_drive_unit.py`](../cad/generate_drive_unit.py#L674-L677)、[`generate_drive_unit.py`](../cad/generate_drive_unit.py#L1022-L1024)） |
| `ELEC --> LAYOUT --> CADOUT` | [`drive_layout.json` 書き出し](../cad/generate_drive_unit.py#L998-L1003) |
| `ASM --> VALID/RENDER` | [`main()` のvalidation/renderシーケンス](../cad/generate_drive_unit.py#L921-L1033) |
| `VALID --> CADOUT` / `RENDER --> CADPNG` | [`validation.json` とrender出力](../cad/generate_drive_unit.py#L921-L1033) |


### 磁気ヘッドシェルCAD

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `HP` | [`HeadParams`](../cad/generate_head_parts.py#L60-L128) |
| `DUMMY` | [`make_dummy_head`](../cad/generate_head_parts.py#L297-L338) |
| `CORECAD` | [`make_core_front`](../cad/generate_head_parts.py#L341-L498) と [`make_rear_cover`](../cad/generate_head_parts.py#L501-L513) |
| `SHELLCAD` | [`make_cosmetic_shell_whole`](../cad/generate_head_parts.py#L522-L634) と [`split_cosmetic_shell`](../cad/generate_head_parts.py#L637-L643) |
| `REFCAD` | [`make_reference_meshes`](../cad/generate_head_parts.py#L646-L692) と [`make_sphere_reference`](../cad/generate_head_parts.py#L695-L698) |
| `HEXPORT` / `HOUT` | [`export_shape`](../cad/generate_head_parts.py#L288-L294) と [`cad/output`](../cad/README.md#L17-L22) |
| `HVALID` | [`validate_stls`](../cad/generate_head_parts.py#L701-L715)、[`interference_checks`](../cad/generate_head_parts.py#L718-L736)、[`head_validation.json`](../cad/output/head_validation.json) |
| `HRENDER` / `HPNG` | [`render_views`](../cad/generate_head_parts.py#L763-L803) |
| `HNOTES` | [`write_notes`](../cad/generate_head_parts.py#L816-L885) と [`head_notes.md`](../cad/head_notes.md) |
| `HP --> DUMMY/CORECAD/SHELLCAD/REFCAD` | 共通寸法を使う部品生成（[`generate_head_parts.py`](../cad/generate_head_parts.py#L60-L128)） |
| `DUMMY/CORECAD/SHELLCAD --> HEXPORT/HVALID` | [`main()` の生成・export・validationシーケンス](../cad/generate_head_parts.py#L888-L1050) |
| `REFCAD --> HVALID` | 参照部品との交差体積検査（[`interference_checks`](../cad/generate_head_parts.py#L718-L736)） |
| `CORECAD/SHELLCAD --> HRENDER` | production head render生成（[`render_views`](../cad/generate_head_parts.py#L763-L803)） |
| `HVALID --> HNOTES` | 検証値を含むnotes再生成（[`write_notes`](../cad/generate_head_parts.py#L816-L885)） |

### AIDA Design Studio

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `HTML` | [`index.html`](../index.html#L1-L12) |
| `MAINJS` | [`viewer/main.js`](../viewer/main.js#L1-L96) |
| `MODELJS` | [`dimensions` / `parts` / `reviews`](../viewer/model.js#L2-L33) |
| `SCENEJS` | [`AidaScene`](../viewer/scene.js#L5-L181) |
| `DRAWJS` | [`mechanicalDrawing`](../viewer/drawings.js#L10-L69) と [`architectureDrawing`](../viewer/drawings.js#L70-L90) |
| `CANVAS` / `SVGOUT` | [`操作と保存`](../README.md#L18-L24) |
| `TESTJS` | [`viewer/model.test.js`](../viewer/model.test.js#L1-L40) |
| `BUILD` | [`package.json` scripts](../package.json#L5-L10) と [`dist/`](../README.md#L39-L48) |
| `USER --> HTML --> MAINJS` | [`index.html`の`#app`と`viewer/main.js`読み込み](../index.html#L1-L12) |
| `MAINJS --> MODELJS/SCENEJS/DRAWJS` | [`viewer/main.js`のimport](../viewer/main.js#L1-L4) |
| `MODELJS --> SCENEJS/DRAWJS` | [`scene.js`](../viewer/scene.js#L3) と [`drawings.js`](../viewer/drawings.js#L1) の `dimensions` / `parts` import |
| `SCENEJS --> CANVAS` | [`AidaScene`](../viewer/scene.js#L5-L181) |
| `DRAWJS --> SVGOUT` | SVG文字列を返す [`mechanicalDrawing` / `architectureDrawing`](../viewer/drawings.js#L10-L90) |
| `MAINJS --> USER` | [`download` / `toast`](../viewer/main.js#L72-L86) |
| `TESTJS -.-> MODELJS/DRAWJS` | [`node:test` の検証](../viewer/model.test.js#L6-L40) |
| `MAINJS --> BUILD` | [`vite build`](../package.json#L5-L10) |


### mechanism explainer renderer

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `EXHTML` | [`explainer.html`](../explainer.html) |
| `EXJS` | [`viewer/explainer.js`](../viewer/explainer.js)、[`shots`](../viewer/explainer.js#L65-L150)、electronics/wiring overlay（[`explainer.js`](../viewer/explainer.js#L307-L391)）、[`window.__setFrame`](../viewer/explainer.js#L697-L704) |
| `CADASSET` | [`viewer/explainer.js`のSTL/drive_layout import](../viewer/explainer.js#L4-L10)、[`viewer/assets`](../viewer/assets)、[`drive_layout.json`](../cad/output/drive_layout.json) |
| `VITE` | [`vite.config.js`](../vite.config.js) |
| `RENDER` | [`main`](../scripts/render_explainer.py#L295-L326)、[`start_vite`](../scripts/render_explainer.py#L123-L145) |
| `CDP` | [`CdpClient`](../scripts/render_explainer.py#L158-L181)、[`render_frames`](../scripts/render_explainer.py#L188-L244) |
| `FF` | [`encode_video`](../scripts/render_explainer.py#L247-L278) |
| `ART` | [`STILLS`](../scripts/render_explainer.py#L33-L39) と [`artifacts/explainer`出力](../scripts/render_explainer.py#L295-L326) |
| `CADASSET --> EXJS` | STL URLと`drive_layout.json` import（[`explainer.js`](../viewer/explainer.js#L4-L10)） |
| `EXHTML/VITE --> EXJS` | [`explainer.html`](../explainer.html) のscript読み込みと [`vite.config.js`](../vite.config.js) のmulti-entry input |
| `RENDER --> VITE/CDP` | Vite起動・再利用とCDP target作成（[`render_explainer.py`](../scripts/render_explainer.py#L123-L244)） |
| `CDP <--> EXJS` | `__sceneReady`待機、`__setFrame`実行、screenshot capture（[`render_explainer.py`](../scripts/render_explainer.py#L188-L244)、[`explainer.js`](../viewer/explainer.js#L696-L704)） |
| `RENDER --> FF --> ART` | frame列のffmpeg encodeとMP4/still出力（[`encode_video`](../scripts/render_explainer.py#L247-L278)、[`main`](../scripts/render_explainer.py#L295-L326)） |

### 球体本体ファームウェア

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `CMD` | [`MotionCommand`](../firmware/body/core/types.h#L82-L90) |
| `SERIAL` | [`handleSerialLine`](../firmware/body/esp32/main.cpp#L119-L213) |
| `PRIM` | [`MotionPrimitiveSequencer`](../firmware/body/core/motion_primitives.h#L11-L32) と実装（[`motion_primitives.cpp`](../firmware/body/core/motion_primitives.cpp#L17-L75)） |
| `REF` | [`BodyController::advanceReference`](../firmware/body/core/body_controller.cpp#L109-L155) |
| `LQR` | [`LqrStabilizer`](../firmware/body/core/lqr_stabilizer.h#L20-L34) |
| `MAP` / `KIN` | [`CrossDriveKinematics`](../firmware/body/core/cross_drive_kinematics.h#L8-L25) と制御出力生成（[`body_controller.cpp`](../firmware/body/core/body_controller.cpp#L157-L322)） |
| `WHEEL` | [`WheelVelocityController`](../firmware/body/core/wheel_velocity_controller.h#L7-L34) |
| `HAL` | [`BoardHal`](../firmware/body/core/board_hal.h#L9-L22) と[`esp32_board_hal.cpp`](../firmware/body/esp32/esp32_board_hal.cpp) |
| `SAFE` | [`TofSafety`](../firmware/body/core/tof_safety.h#L7-L31)、[`SlipMonitor`](../firmware/body/core/slip_monitor.h#L7-L43)、fault処理（[`body_controller.cpp`](../firmware/body/core/body_controller.cpp#L76-L107)） |
| `SYNC` | [`sync_body_control_constants.py`](../scripts/sync_body_control_constants.py#L1-L83) |
| `BTEST` | [`test_body_control.cpp`](../firmware/body/tests/test_body_control.cpp#L1-L540) |
| `CMD/SERIAL --> PRIM/REF` | manual velocityとaction分岐（[`body_controller.cpp`](../firmware/body/core/body_controller.cpp#L52-L75)、[`main.cpp`](../firmware/body/esp32/main.cpp#L119-L213)） |
| `REF --> LQR --> MAP --> KIN --> WHEEL` | 制御カスケードの説明と実装（[`firmware/body/README.md`](../firmware/body/README.md#L13-L31)、[`body_controller.cpp`](../firmware/body/core/body_controller.cpp#L157-L322)） |
| `HAL --> WHEEL/LQR/SAFE` | sensor frame入力（[`body_firmware.cpp`](../firmware/body/core/body_firmware.cpp#L1-L55)） |
| `SAFE --> WHEEL` | 安全優先順位（[`firmware/body/README.md`](../firmware/body/README.md#L24-L36)） |

### 頭部ファームウェア

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `BODY` | 球側body制御は実装済みだがESP-NOW peerは未実装。外部終端としての役割はwire protocolの[`Roles and message types`](../firmware/head/docs/wire-protocol.md#L23-L47) |
| `CAMAPP` | [`camera_node/main.cpp`](../firmware/head/src/camera_node/main.cpp#L1-L394) |
| `DISPAPP` | [`display_node/main.cpp`](../firmware/head/src/display_node/main.cpp#L1-L217) |
| `CORE` | [`protocol.h`](../firmware/head/lib/aida_core/include/aida/protocol.h#L18-L257) と [`camera_stream.h`](../firmware/head/lib/aida_core/include/aida/camera_stream.h#L1-L132) |
| `LINK` | [`EspNowLink`](../firmware/head/lib/aida_embedded/include/aida_embedded/espnow_link.h#L1-L74) と実装（[`espnow_link.cpp`](../firmware/head/lib/aida_embedded/src/espnow_link.cpp#L1-L302)） |
| `CAM` | XIAO camera nodeのcapture/control処理（[`camera_node/main.cpp`](../firmware/head/src/camera_node/main.cpp#L180-L394)） |
| `LCD` | [`FaceRenderer`](../firmware/head/lib/aida_display/src/face_renderer.cpp#L1-L44) |
| `IMU` | [`QMI8658 reader`](../firmware/head/lib/aida_display/src/qmi8658.cpp#L1-L130) |
| `FWTEST` | [`test_protocol`](../firmware/head/test/test_protocol/test_core.cpp#L1-L572) |
| `CAMAPP/DISPAPP --> CORE` | 両nodeがwire payloadをencode/decodeする処理（[`camera_node`](../firmware/head/src/camera_node/main.cpp#L77-L252)、[`display_node`](../firmware/head/src/display_node/main.cpp#L49-L126)） |
| `CAMAPP/DISPAPP --> LINK` | 両nodeの`EspNowLink`生成とsend/receive loop（[`camera_node`](../firmware/head/src/camera_node/main.cpp#L42-L385)、[`display_node`](../firmware/head/src/display_node/main.cpp#L32-L212)） |
| `LINK <--> BODY` | pairingとencrypted unicastの規約（[`wire-protocol.md`](../firmware/head/docs/wire-protocol.md#L172-L185)）。body側実装は未マージ |
| `DISPAPP --> LCD/IMU` | display nodeのrenderer/IMU利用（[`display_node/main.cpp`](../firmware/head/src/display_node/main.cpp#L16-L217)） |
| `FWTEST -.-> CORE` | native test対象（[`firmware/head/README.md`](../firmware/head/README.md#L11-L32)） |

### 頭部インターフェース

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `XIAO` | [`カメラ専用。画像取得/圧縮/送信に集中`](../docs/bom-order-2026-12.md#L114) |
| `WAVE` | [`顔表示・頭部制御・IMU。I2S音声もこちらへ寄せる候補`](../docs/bom-order-2026-12.md#L115) |
| `MIC` | [`I2Sマイク`](../docs/bom-order-2026-12.md#L116) |
| `AMP` | [`I2Sアンプ`](../docs/bom-order-2026-12.md#L117) |
| `SPK` | [`スピーカーは球側へ退避する案を残す`](../docs/bom-order-2026-12.md#L118) |
| `LIPO` | [`頭部独立電源候補`](../docs/bom-order-2026-12.md#L71) |
| `MIC -.-> WAVE` / `WAVE -.-> AMP` | [`I2Sマイク` / `I2Sアンプ`](../docs/bom-order-2026-12.md#L115-L117)。点線は候補・未確定であることを示す |
| `AMP --> SPK` | [`音声出力`](../docs/bom-order-2026-12.md#L73) |
| `LIPO -.-> WAVE` | [`LiPo充電回路内蔵`](../docs/bom-order-2026-12.md#L70) と [`頭部独立電源候補`](../docs/bom-order-2026-12.md#L71)。点線は候補であることを示す |

### AIDA データフロー

| 図の要素 | `main` 上の根拠 |
| --- | --- |
| `P` / `R` / `S` | [`使用シーン・外観`](../make_diagram2.py#L44-L77)、[`頭←→球間も無線`](../make_diagram2.py#L221-L224)、[`サーバー(判断層)`](../make_diagram2.py#L199-L210) |
| 観測 `P -> R` | [`顔検出とマイクの方向`](../build_pdf.py#L111) |
| 頭部と球体の共有 | [`ESP-NOW`](../docs/bom-order-2026-12.md#L102) と [`頭←→球間も無線`](../make_diagram2.py#L221-L224) |
| 無線送信 `R -> S` | [`Wi-Fi/BLE` の設計リンク](../make_diagram2.py#L221-L224) と実装済みの [`utterance/event API`](../src/aida_server/api.py#L71-L85)。ロボット側クライアントは未実装 |
| 会話状態の管理 | [`Facilitator`](../src/aida_server/facilitator.py#L43-L168) と [`ConversationState`](../src/aida_server/models.py#L93-L119) |
| Jev の参照と高速判断 | [`JevDecisionEngine.stream_decide`](../src/aida_server/jev.py#L63-L225) |
| 先行反応 `S -->> R` | [`NonverbalReaction`](../src/aida_server/models.py#L191-L201) とWebSocketの[`decision.reaction`](../src/aida_server/api.py#L150-L156) |
| 介入時の発話・表情・動作 | [`発話と行動(近づく、向き直る、下がる)を決める`](../build_pdf.py#L112) と [`動作プリミティブ`](../build_pdf.py#L92-L98) |
| 退避時の減光 | [`盛り上がったらテーブルの脇に下がって顔の明かりを落とす`](../build_pdf.py#L87) |
| 最終decision応答 `S -->> R` | [`Decision`](../src/aida_server/models.py#L204-L219) の `speech` / `tts` / `remaining_motions`、WebSocketの[`decision`](../src/aida_server/api.py#L157-L158)、HTTP [`POST /decision`](../src/aida_server/api.py#L87-L93) |
| ToF 安全経路 | [`本体側で独立動作`](../build_pdf.py#L104) と [`VL53L4CD ×3`](../docs/bom-order-2026-12.md#L41) |
