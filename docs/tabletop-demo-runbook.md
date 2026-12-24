# AIDA 卓上デモ operator runbook（hardware bring-up / 2027-01-18 13:00 JST）

対象は 2027-01-18 13:00 JST の自主プロジェクト演習2026 卓上発表と、その前の hardware bring-up です。構成は 2026-12-23 の owner decision（`docs/dev-progress.md`）に従います。

- 頭部: LCD を持たない平滑な cosmetic shell。XIAO ESP32S3 Sense（camera と内蔵 PDM microphone）を搭載し、MNT0578 ネオジム磁石で保持する。
- 首振り: HS-5065MG（可動範囲 ±60 deg）。
- 本体電源: split-rail。5V logic rail は Pololu D30V30F5（9538）、モーター/サーボ電源は Pololu 4.2-15V 3A adjustable step-down（9642）を 6.0V に調整して使う。
- 主電源: 保護回路付き 18650（KEEPPOWER P1832J）2 直列 7.4V。高電流ラインは 5A ヒューズ（ILF-18-5A）と XT30 で切り離せる。
- 縁安全: 1/18 デモでは ToF を使わない。no-ToF build（USB bench は `esp32-s3-devkitc-1-diff-notof`、Wi-Fi 本番は `esp32-s3-wifi-control`）の software travel bound（guard 原点から 0.15 m、保守的な仮値）とオペレータ監視で代替する。

この runbook の手順のうち、実機での電圧、動作、通信はまだ確認されていません。実機で確認できていない項目は「実機未確認」と書きます。

## 1. 事前準備・プリフライト手順

repo root で実行します。interpreter は `/workspace/aida-venvs/pr76/bin/python`（Python 3.10 以上）です。

### 1.1 operator PC の診断

```sh
# 机上確認（実機なし）
python scripts/aida_preflight.py --mode mock

# 実機 bring-up / デモ当日（USB serial の bench 経路）
export AIDA_API_TOKEN=...   # サーバーの operator token。画面共有やログに値を出さない
python scripts/aida_preflight.py --mode live --serial-port /dev/ttyACM0 \
  --server-url http://127.0.0.1:8000 --ws-url ws://127.0.0.1:8000 --session-id <session_id>

# 球殻を閉じた本番デモ（Wi-Fi UDP 経路、実機未確認）
export AIDA_BODY_CONTROL_TOKEN=...   # body control token。画面共有やログに値を出さない
python scripts/aida_preflight.py --mode live --transport udp --body-host <body-ip> \
  --server-url http://127.0.0.1:8000 --ws-url ws://127.0.0.1:8000 --session-id <session_id>

# machine-readable
python scripts/aida_preflight.py --mode mock --json
```

| check | 内容 |
| --- | --- |
| `python_version` / `python_imports` / `live_dependencies` | Python 3.10 以上、server 依存、`websockets` / `pyserial`（`live` で欠けると FAIL、`mock` では WARN） |
| `repo_sync_body_control_constants` / `repo_validate_electrical_design` | `sync_body_control_constants.py --check` と `validate_electrical_design.py`。`--skip-repo-checks` で省略可 |
| `serial_port` | `--transport serial` のとき。`--serial-port` を開いて閉じるだけ（コマンドは送らない）。未指定なら USB serial 候補を列挙。`live` で見つからなければ FAIL |
| `body_udp_status` | `--transport udp` のとき。`--body-host` と `--body-port` へ 1 回だけ `STATUS` を送り、`tof_en=0`、`servo_ready=1`、`bound=0` を確認。timeout または値不一致なら FAIL |
| `server_health` / `server_token` / `server_auth` / `server_session` | `--server-url` 指定時。`GET /health`、`--token-env`（既定 `AIDA_API_TOKEN`）の有無、operator 認証（`GET /v1/metrics/latency` または `--session-id` の `GET /v1/sessions/<id>`） |
| `websocket` | `--ws-url` 指定時。`/v1/ws/<session_id>` へ Bearer 認証で接続し、受理を確認して正常に閉じる。4401 は認証失敗、4404 は未知 session |

判定基準:

| 結果 | 意味 | operator の対応 |
| --- | --- | --- |
| `PASS` | 条件を満たす | 次へ進む |
| `WARN` | デモは続行できるが確認が必要（例: `live` で `--serial-port` 未指定、未知 session） | 表示された hint を確認してから進む |
| `FAIL` | 条件を満たさない | 直して再実行する。FAIL が残ったまま実機を動かさない |

exit code は 0（FAIL なし。WARN のみを含む）、1（FAIL あり）、2（CLI 引数不正）です。token の値は text / `--json` のどちらにも出しません。

### 1.2 オフライン通し確認

```sh
python scripts/aida_demo_runner.py --mode dry-run
python scripts/aida_mock_ws_server.py --replay scripts/demo/recorded_ws_decisions.json --port 8765
python scripts/aida_demo_runner.py --ws-url ws://127.0.0.1:8765 --session-id demo --mode mock
```

### 1.2.1 音声・会話スタックのオフライン E2E 確認（Sprint 12）

実機・外部ネットワークなしで、頭部音声 UDP → VAD → HTTP ASR → host の判断 → VOICEVOX 合成 → body speaker 向け `ATTS` UDP → C++ decoder 再生、および 2 ターン目の barge-in（STOP 送信と発話取り消し）を localhost だけで確認します。mock ASR / mock VOICEVOX は `127.0.0.1` の空きポートで起動します。

```sh
python scripts/aida_demo_e2e_harness.py            # JSON summary を 1 行出力。ok: true かつ exit 0 で成功
python scripts/aida_demo_e2e_harness.py --pretty --require-cpp   # C++ decoder が無い場合も失敗扱いにする
```

C++ decoder（`firmware/body/build/tts_audio_decode`）が無ければ `make -C firmware/body tts-tool` で build します。summary の `cpp_decoder` に `prebuilt` / `built` / `unavailable` が出ます。

実際の ASR / TTS engine を使う場合（`scripts/aida_audio_pipeline.py`）:

| 用途 | 設定 |
| --- | --- |
| ローカル HTTP ASR（faster-whisper / whisper.cpp server など、`{"text": ...}` を返す） | `--asr-mode http --asr-url http://127.0.0.1:<port>/inference`（`--asr-http-upload raw` で WAV 本体を POST） |
| OpenAI ASR | `--asr-mode openai [--asr-model gpt-4o-mini-transcribe または whisper-1] [--asr-language ja] [--asr-timeout-s 30]`。API key は環境変数 `OPENAI_API_KEY` から読み、ログやエラーに値を出しません |
| VOICEVOX 合成（body speaker 向け） | `--tts-mode body-udp --body-tts-engine voicevox [--voicevox-url http://127.0.0.1:50021] [--voicevox-speaker 3]` |
| OpenAI TTS 合成（body speaker 向け） | `--tts-mode body-udp --body-tts-engine openai [--openai-tts-model gpt-4o-mini-tts] [--openai-tts-voice alloy]`。`OPENAI_API_KEY` を使います |

```sh
python scripts/aida_audio_pipeline.py --wav input.wav --asr-mode http --asr-url http://127.0.0.1:8080/inference \
  --decide --tts-mode body-udp --body-tts-engine voicevox
```

`--asr-mode mock`（既定）と `--body-tts-engine fallback`（既定。WAV directory → 合成 command → tone fallback）は従来どおりです。合成 engine が失敗した場合は tone fallback に切り替わり、sink の `synthesizer_errors` に数えます。VOICEVOX / OpenAI の実 engine との接続、実機 speaker での再生は未確認です。

### 1.3 bring-up log の確認

保存した serial log は `scripts/bringup_preflight.py analyze ... --strict` で確認します（`docs/bringup-preflight.md`）。production `STATUS` は `tof_en=0`、`servo_ready=1`、`bound=0` を期待します。

## 2. 電源・充電・バッテリー交換と ESTOP / 安全停止

### 2.1 電源投入前

1. 9642 は負荷（サーボ、モーター）を接続する前に出力を実測し、6.0V に合わせる。
2. 9538 の 5V rail、共通 GND、逆接続保護、5A ヒューズを確認する（実機未確認）。
3. 18650 は保護回路付き（KEEPPOWER P1832J、69 mm）だけを使う。膨らみ、傷、発熱がある cell は使わない。

### 2.2 充電と交換

- 本体 18650 は XTAR PB2SL V2（2 スロット独立、USB-C）で 1 本ずつ充電する。交換は XT30 を外してから行う。予備 cell を充電済みで用意する。
- 頭部 battery は DTP502035(PHR) 300 mAh。`docs/dev-progress.md` の 2026-12-23 決定では頭部充電器は Switch Science の USB-C Li-Ion charger（品番 6006）です。`docs/electrical-design-2026-12-09.md` には Adafruit Micro Lipo charger（100 mA モード）の記述が残っており、文書は未追随です。頭部 battery は取り外して充電します。

### 2.3 停止コマンド

| コマンド | 動作（`firmware/body/README.md`、`firmware/body/esp32/main.cpp`） |
| --- | --- |
| `STOP` | 走行を止める。stall latch は解除しない |
| `ESTOP` | 車輪指令とモーター duty をゼロにし、`RESET` まで新しい走行コマンドを無効化する。stall latch は解除しない |
| `RESET` | `stopMotion`、速度指令クリア、latch した fault の解除を行う。no-ToF 走行範囲 latch（`bound=1`）も解除し、現在位置を新しい原点にする |

- `VEL` は deadman 扱いで、1 秒以内に再送しないと自動停止します。
- 異常時は、まず `STOP` または `ESTOP` を送ります。止まらなければ XT30 を外します。USB bench では cable を抜く方法も使えますが、球殻を閉じた本番デモでは XT30 を優先します。
- 実機を動かす間は software bound に依存せず、オペレータが卓上を監視し、いつでも停止できるようにします。
- bridge / runner は最後に `STOP` を送るのが既定です。

## 3. 卓上デモ時の配線・設置・可動域確認

制御 transport は用途で分けます。

| 運用 | body control transport |
| --- | --- |
| 机上 bring-up、配線確認、bench | USB serial（115200 baud、例 `/dev/ttyACM0`） |
| 球殻を閉じた本番デモ | Wi-Fi UDP control bridge（既定 port 47030、実機未確認） |

手順:

1. 机上 bring-up では本体と operator PC を USB serial でつなぐ。USB cable が本体を引っ張らないよう、余裕を持たせて固定する。本体が動く範囲で cable が張らないか、開始前に手で動かして確かめる。
2. 本番デモでは球殻を閉じる前に body control firmware へ Wi-Fi 設定を書き込み、operator PC から `python scripts/aida_preflight.py --mode live --transport udp --body-host <body-ip>` で `STATUS` を確認する。Wi-Fi と ESP-NOW channel 共存は実機未確認なので、先に rehearsal で確認する。
3. 頭部は磁石で保持する。開始前に頭部が正しい向きで載っているか、首振りで干渉や異音がないか目と耳で確認する（実機未確認）。
4. 首振りは ±60 deg に clamp される。`SERVO 0`、`SERVO +25`、`SERVO -25` で中心と方向を確認する（`docs/hardware-bringup-2026-12-09.md`）。
5. 走行範囲は卓の縁までの距離より software travel bound（0.15 m、仮値）が小さくなるよう、開始位置を卓の中央付近に置く。半径は実機の卓上寸法で未調整です。
6. 開始位置で `STATUS` を送り、`tof_en=0`、`servo_ready=1`、`bound=0` を確認する。本番デモでは同じ確認を UDP 経由で行う。

## 4. 通信断・タイムアウト・サーバーエラー時の復旧手順

`scripts/aida_ws_client.py`（runner の `--ws-url`）の動作（`docs/operator-ws-client.md`）:

- WebSocket 切断、判断待ちタイムアウト（既定 `--decision-timeout 5.0` 秒）、不正 JSON / message shape、サーバーの `error` 応答では、予定していたイベントを捨てて本体へ `STOP` を送る。
- 切断後は指数バックオフ（`--ws-backoff-initial` / `--ws-backoff-max` / `--ws-max-reconnects`）で再接続する。
- 4401 / 4403 / 4404 で閉じられた場合は再接続せず、終了コード 3 で終わる。
- 終了コードは 0 成功、2 入力不正または判断の失敗、3 接続・認証・transport の失敗。

復旧手順:

1. 本体が止まっていることを目で確認する。動いていれば `STOP`、止まらなければ `ESTOP`、XT30 を外す。
2. 終了コード 3 の場合は、使っている transport を指定した `aida_preflight.py --mode live [--transport udp --body-host <body-ip>] --server-url ... --ws-url ... --session-id ...` で body link、`server_health`、`server_token`、`websocket` を確認する。4401/4403 は `AIDA_API_TOKEN` がサーバーの operator token と一致するか、4404 は session id を確認する。サーバーは `AIDA_API_TOKEN` 未設定だと起動ごとにランダムな token を作るので、デモでは固定しておく。
3. 終了コード 2 の場合はログの `safety stop` 理由（timeout、malformed、server error）を確認し、サーバーのログを見る。
4. `STATUS` で `bound=0` を確認し、本体を開始位置へ戻してから再開する。
5. サーバーが復旧しない場合は、記録済み判断の再生（`--decisions-json`）または `--mode mock` に切り替えるかは発表責任者が判断する。

## 5. `bound=1` ラッチ発生時の確認と `RESET` 手順

- no-ToF build では、encoder odometry の推定位置が guard 原点から 0.15 m を超えると motion を止め、`bound=1` latch と brake が入ります。
- **`bound=1` latch は自動では解除しません。** `RESET` は `--auto-reset-bound` を指定したときだけ送られます。デモ本番では `--auto-reset-bound` を付けない運用を推奨します。自動 reset は位置ずれを隠すことがあるためです。
- runner / client は bound latch を報告するだけで、summary の `bound_latches` に数えます。

手順:

1. runner を止め、本体が停止していることを確認する。
2. 本体の位置、卓の縁までの距離、頭部の保持、使っている transport（USB cable の張りまたは Wi-Fi link state）を目で確認する。原因（原点からの移動、odometry のずれ）をメモする。
3. 本体を安全な開始位置（卓の中央付近）へ手で戻す。
4. `RESET` を送る。`RESET` は現在位置を新しい原点にするので、戻した後に送る。
5. `STATUS` を送り、`bound=0` を確認する。`bound=1` のままなら再開しない。
6. encoder stall による fault stop も点検後の `RESET` でだけ解除される。`STOP` / `ESTOP` では解除されない。

## 6. 発表前日・当日チェックリスト

### 前日（2027-01-17 final rehearsal と freeze）

- [ ] `python scripts/aida_preflight.py --mode mock` が exit 0
- [ ] `python scripts/aida_demo_runner.py --mode dry-run` が exit 0
- [ ] mock WS server と `--ws-url ... --mode mock` の通し確認が exit 0
- [ ] デモ手順どおりの通し rehearsal を行い、`--auto-reset-bound` を付けない運用を確認
- [ ] 本体 18650（予備含む）と頭部 battery を充電
- [ ] 予備 USB cable を用意
- [ ] Wi-Fi rehearsal で UDP `STATUS`、`VEL` 往復、link watchdog stop、ESP-NOW head link を確認（実機未確認）
- [ ] ESTOP を担当する人と、停止手段（`STOP` / `ESTOP` / XT30）を決める
- [ ] コードと firmware を freeze し、branch と commit を記録

### 当日（2027-01-18 13:00 JST）

- [ ] 9642 の 6.0V rail と 9538 の 5V rail を実測（負荷接続前に 6.0V）
- [ ] 充電済み cell を装着し、XT30 を接続
- [ ] USB bench では `python scripts/aida_preflight.py --mode live --serial-port /dev/ttyACM0 --server-url <server> --ws-url <ws> [--session-id <id>]` で FAIL なし
- [ ] 本番デモでは `python scripts/aida_preflight.py --mode live --transport udp --body-host <body-ip> --server-url <server> --ws-url <ws> [--session-id <id>]` で FAIL なし（実機未確認）
- [ ] 頭部の保持、首振りの干渉なしを確認。USB bench では cable の余裕も確認
- [ ] 使う transport で `STATUS` を送り、`tof_en=0`、`servo_ready=1`、`bound=0`
- [ ] 開始位置が卓の中央付近で、縁まで 0.15 m 以上ある
- [ ] 停止担当者が `STOP` / `ESTOP` をすぐ送れる位置にいる
- [ ] 終了後に `STOP` を送り、XT30 を外す

## 関連文書

- `docs/operator-ws-client.md`: live WebSocket client
- `docs/body-serial-bridge.md`: serial / UDP bridge、bound latch、`RESET`
- `docs/body-wifi-control-bridge.md`: Wi-Fi UDP control bridge の形式、認証、watchdog、build
- `docs/bringup-preflight.md`: bring-up log 解析と servo trim
- `docs/hardware-bringup-2026-12-09.md`: hardware bring-up 手順
