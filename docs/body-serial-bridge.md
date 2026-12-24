# 本体シリアルブリッジ

`scripts/body_serial_bridge.py` は、サーバー判断層の `MotionCommand` 列を本体ファームウェアの bench コマンドへ変換します。transport は USB serial（既定）と Wi-Fi UDP の 2 種類です。USB serial は机上 bring-up、Wi-Fi UDP は球殻を閉じた本番運用を想定します。無線経路の datagram、watchdog、認証は [`docs/body-wifi-control-bridge.md`](body-wifi-control-bridge.md) にまとめます。実機 Wi-Fi は未確認です。

## 使い方

入力は JSON オブジェクト 1 件、JSON 配列、または JSON Lines です。`--input` を省略すると標準入力を読みます。serial transport で `--port` を省略した場合はドライランで、シリアルポートを開きません。UDP transport では serial の dry-run fallback を使わず、`--body-host`（既定 127.0.0.1）へ送ります。

```bash
python scripts/body_serial_bridge.py --input decisions.jsonl
cat decision.json | python scripts/body_serial_bridge.py
```

USB serial の実機へ送る場合はポートを指定します。

```bash
python scripts/body_serial_bridge.py --input decisions.jsonl --port /dev/ttyACM0 --baud 115200
```

Wi-Fi UDP の body control firmware へ送る場合は、serial port の代わりに `--transport udp` と本体の IP アドレスを指定します。token を使う場合は環境変数 `AIDA_BODY_CONTROL_TOKEN` に置きます。

```bash
export AIDA_BODY_CONTROL_TOKEN=<token>
python scripts/body_serial_bridge.py --input decisions.jsonl --transport udp --body-host <body-ip> --body-port 47030
```

`--transport udp` のとき `--port` は使いません。`--body-port` の既定値は 47030 です。

participant ごとの首振り角度だけを dry-run で確認する場合は、`--gaze-map` を付けます。

```bash
python scripts/body_serial_bridge.py --input decisions.jsonl --gaze-map "a=-35,b=35"
```

送信時は最後に `STOP` を送ります。これが既定です。停止コマンドを送らない場合は `--no-stop-at-end` を指定します。`--stop-at-end` を明示しても同じ動作です。

終了コードは次の通りです。

| 終了コード | 意味 |
| ---: | --- |
| 0 | 入力を変換し、ドライランまたは送信を完了した |
| 2 | 入力 JSON、message shape、action、数値が不正だった |
| 3 | transport を開けなかった、または pyserial がなかった |

`pyserial` がない環境で `--port` を指定すると、dev dependencies を入れるように促すエラーで終了します。

## 入力の取り出し

`extract_motions` は次の形を受け付けます。

| 入力 | 使う配列 |
| --- | --- |
| `MotionCommand` オブジェクト | そのオブジェクト 1 件 |
| `MotionCommand` の配列 | 配列全体 |
| HTTP `POST /v1/sessions/{id}/decision` の `Decision` レスポンス | `motions` |
| WebSocket `decision.reaction` message | `reaction.motions` |
| WebSocket 最終 `decision` message | `decision.remaining_motions`。キーがない場合だけ `decision.motions` |

WebSocket 最終 `decision` で `remaining_motions` を優先するのは、実機クライアントが先行する `decision.reaction` を先に実行するためです。HTTP レスポンスには先行実行がないので、裸の `Decision` オブジェクトでは完全な最終列 `motions` を使います。WebSocket payload だけをファイルへ写す場合は、`{"type":"decision","decision":...}` の wrapper を残してください。

## コマンド対応表

| `MotionCommand` | シリアル出力 | 補足 |
| --- | --- | --- |
| `nod` | `ACTION nod <intensity> <duration_ms>` | 前後揺れプリミティブ |
| `deny` | `ACTION deny <intensity> <duration_ms>` | 左右揺れプリミティブ |
| `joy` | `ACTION joy <intensity> <duration_ms>` | 小刻み往復プリミティブ |
| `prompt` | `ACTION prompt <intensity> <duration_ms>` | 非零 `linear_x` または `linear_y` がある場合は下記の `VEL` 変換 |
| `retreat` | `ACTION retreat <intensity> <duration_ms>` | 非零 `linear_x` または `linear_y` がある場合は下記の `VEL` 変換 |
| `approach` | `ACTION approach <intensity> <duration_ms>` | 非零 `linear_x` または `linear_y` がある場合は下記の `VEL` 変換 |
| `hold` | `ACTION hold <intensity> <duration_ms>` | 非零 `linear_x` または `linear_y` がある場合は下記の `VEL` 変換 |
| `turn_to` | `ACTION turn_to <intensity> <duration_ms>` | 非零 `linear_x` または `linear_y` がある場合は下記の `VEL` 変換。`head_yaw_rate_dps` は送れない |
| `dim_face` | なし | 量産頭部に LCD がないので skip |
| `restore_face` | なし | 量産頭部に LCD がないので skip |

`intensity` は小数 3 桁で出します。`duration_ms` が 0 または欠けている場合は、サーバーモデルの既定と同じ 700ms を使います。`duration_ms` は 1 から 5000ms へ、`intensity` は 0 から 1 へ clamp します。unknown action はエラーにし、シリアルへ何も送りません。

skip した `dim_face` と `restore_face` は時間を消費しません。後続コマンドは、直前に実行した body motion の終了時刻へ進みます。


## 首振りサーボ `SERVO` の変換

Sprint 2 の本体 firmware は `SERVO <angle_deg>` を受け付けます。bridge は body motion の `ACTION` または `VEL` より先に、同じ `start_ms` で `SERVO` event を出せます。dry-run と `send_plan` は同じ event 列を使うため、出力順は変わりません。

角度の決め方は次の順です。

1. hand-written JSON の motion に `neck_angle_deg` がある場合はその値を使います。別名 `servo_angle_deg` と `gaze_angle_deg` も同じ意味で受け付けます。複数キーに異なる値を書いた場合は入力エラーにします。同じ値なら 1 つの指定として扱います。
2. 明示角度がなく、`target_participant_id` が `--gaze-map` にある場合は、その参加者へ対応する角度を使います。CLI 形式は `--gaze-map "a=-35,b=35"` です。`plan_sequence(..., gaze_map={...})` や `convert_motion(..., gaze_map={...})` へ辞書を渡すこともできます。
3. どちらもない場合は `SERVO` を出しません。neck field も gaze map もない入力では、Sprint 1 と同じ serial output になります。

角度は HS-5065MG の firmware 上限に合わせて -60.0 から +60.0 deg へ clamp します。clamp した場合は dry-run の `note` に記録します。serial 上の数値は常に小数 1 桁（例: `SERVO -35.0`、`SERVO 0.0`）で出します。

`SERVO` は各 motion の最初に 1 回だけ出ます。`VEL` の 800ms keepalive では再送しません。`dim_face` と `restore_face` は量産頭部に LCD がないため skip しますが、skip する motion からは明示角度または gaze map があっても `SERVO` を出しません。

`ACTION turn_to` と `ACTION deny` では、本体 firmware の neck servo controller もサーボを駆動します。したがって同じ motion の直前に出した `SERVO` は、firmware 側の首振り制御で上書きされることがあります。固定の注視角度を優先したい場合は `turn_to` や `deny` 以外の motion と組み合わせるか、firmware 側の動作仕様を確認してください。

## `linear_x` と `linear_y` の変換

bench serial の `ACTION` は action、intensity、duration だけを受け取ります。`linear_x`、`linear_y`、`head_yaw_rate_dps` を載せられません。順序を変えても結合できません。`VEL` を先に送ると `ACTION` が manual velocity を消し、`ACTION` を先に送ると `VEL` が motion primitive を止めます。

そこで bridge は次の conservative な変換を使います。

1. `approach`、`retreat`、`turn_to`、`hold`、`prompt` で非零の `linear_x` または `linear_y` がある場合は、`ACTION` ではなく `VEL <x> <y>` を使います。サーバーが指定したテーブル座標の方向を、ファームウェア既定の x 方向へ誤って写し替えないためです。
2. `VEL` は本体ファームウェアの deadman により約 1 秒で停止します。bridge は 800ms ごとに同じ `VEL` を再送して `duration_ms` まで持続させます。
3. 次の `ACTION` は manual velocity を消します。列の最後では既定の `STOP` が manual velocity を止めます。
4. `nod`、`deny`、`joy` では非零の `linear_x` または `linear_y` があっても `ACTION` を使います。定速度 `VEL` へ替えると身振りそのものが消えるためです。この場合、方向整形だけが失われ、dry-run の `note` に記録されます。

この `VEL` 変換は等速度指令です。本体ファームウェアの加速度制限と速度制限は効きますが、`ACTION` の正弦波形とは変位と速度プロファイルが異なります。


## telemetry とエラーの解釈

`parse_body_status(line)` は、本体 firmware の `STATUS` 応答と周期 telemetry の key-value 行を `BodyStatus` へ変換します。`time_ms` と `state` を持たない行、`ok ...`、`error ...`、起動メッセージは status ではないので `None` を返します。

| field | 型 | Sprint 1 firmware で欠けた場合 |
| --- | --- | --- |
| `time_ms` | `int` | 解析できない場合は `None` |
| `state` | `str` | なし |
| `brake` | `bool` | `None` |
| `tof_enabled` (`tof_en`) | `bool` | `None` |
| `bound_latched` (`bound`) | `bool` | `None` |
| `servo_ready` | `bool` | `None` |
| `servo_target_deg` (`servo_deg` の 1 つ目) | `float` | `None` |
| `servo_commanded_deg` (`servo_deg` の 2 つ目) | `float` | `None` |

`BodyStatusTracker` は受信行を `observe(line)` で順に見て、最新 status、`bound` latch、そして `error servo unavailable` のような `error ...` 行を保持します。`bound=0` または未知から `bound=1` へ変わった最初の観測で `recovery_command` として `RESET` を返します。latch が続く間は繰り返し返しません。`bound=0` を確認した後に再び `bound=1` になれば、再度 `RESET` を返します。

tracker は recovery command を生成するだけで、既定では送信しません。bridge CLI で `--auto-reset-bound` を指定した場合だけ、受信 telemetry が新しい `bound=1` を示した時点で `RESET` を送り、`> RESET (auto-reset after bound latch)` をログへ出します。`RESET` は no-ToF 走行範囲 latch を解除し、現在位置を新しい原点にするので、実機ではオペレータが卓上位置を確認してから使ってください。


## E2E デモランナー

`scripts/aida_demo_runner.py` は、二人の初対面会話シナリオを server decision layer へ入力し、返ってきた motion をこの bridge の planner で body serial コマンドへ変換します。既定シナリオは `scripts/demo/first_meeting_scenario.json` です。participant、`gaze_map`、発話 turn、`events`、`decision` trigger（`startup`、`silence`、`laughter` など）を JSON で記述します。

dry-run は transport を開かず、simulated body reply を使います。mock は Sprint 2 no-ToF body を模した in-memory peer で、`STATUS` が `tof_en=0` と `bound` を返します。live は `--transport serial` なら実機の USB serial を開き、`--transport udp` なら Wi-Fi UDP endpoint へ送ります。

```bash
python scripts/aida_demo_runner.py --mode dry-run
python scripts/aida_demo_runner.py --mode mock --auto-reset-bound
python scripts/aida_demo_runner.py --mode mock --mock-latch-after 4 --log-json /tmp/aida-demo.jsonl
python scripts/aida_demo_runner.py --mode dry-run --decisions-json recorded_decisions.json
python scripts/aida_demo_runner.py --mode live --port /dev/ttyACM0 --baud 115200
python scripts/aida_demo_runner.py --mode live --transport udp --body-host <body-ip> --body-port 47030
```

既定では in-process の FastAPI app を `TestClient` で起動し、内部生成した random operator token で session 作成、utterance ingest、decision request を行います。token はログへ出しません。fastapi または httpx がない環境では `--decisions-json` を使うように促すエラーで終了します。

`--decisions-json` には HTTP decision response の JSON 配列または JSON Lines を渡せます。配列の 1 要素を WebSocket message のリストにすると、`decision.reaction` の `reaction.motions` を先に実行し、最終 `decision` の `decision.remaining_motions` を続けて実行します。裸の HTTP `Decision` object は `motions` を使います。

ログは turn、decision mode、speech、送信 `>`、受信 `<`、解析した status、bound latch、RESET recovery、最後の summary を時系列で出します。`--log-json <path>` を付けると同じイベントを JSON Lines でも書きます。dry-run と mock は virtual clock を使うため実時間では待ちません。live は実時間で motion を送出します。

終了コードは bridge と同じで、正常終了が 0、scenario や decision JSON などの入力不正が 2、transport open または transport I/O 失敗が 3 です。

## 安全上の制限

- 2027-01-18 のデモ構成では VL53L4CD ToF 縁センサーを使いません。ToF 縁検知はコマンドを override する active safety ではないものとして扱ってください。
- Sprint 2 の no-ToF build では、代替として software travel bound が有効です。encoder odometry の推定位置が guard 原点から 0.15m を超えると motion を止め、`bound=1` latch と brake を入れます。0.15m は保守的な仮値で host test 済みですが、実機の卓上寸法と速度では未調整です。
- `bound=1` の解除コマンドは `RESET` です。解除すると現在位置が新しい原点になります。自動 reset は便利ですが位置ずれを隠すことがあるため、既定は report-only とし、実機ではオペレータが周囲を確認してから使ってください。
- no-ToF build は `AIDA_DISABLE_TOF_SAFETY` を持つ PlatformIO env です。ToF を外した量産構成で default env を使うと、invalid ToF fail-safe が起動または走行を妨げる可能性があります。
- 実機を動かす間は、software bound に依存せずオペレータが卓上を監視し、いつでも `ESTOP` を出せる状態にしてください。USB bring-up では cable が本体を引っ張らない配置も必要です。
- `turn_to` の yaw 結合は未実測です。本体 firmware の `yaw_rate_to_wheel_delta` 既定値は 0 なので、現在の設定では `ACTION turn_to` を送っても車輪へ yaw 差は出ません。実測して `esp32/board_config.h` を更新するまでは、車輪を使った頭部方向制御は保証できません。neck servo 自体は `SERVO` と firmware neck controller で動きます。
- USB serial は bench interface として残します。Sprint 14 の Wi-Fi UDP control bridge は opt-in で、認証 token、link watchdog、localhost test を持ちますが、実機 Wi-Fi、ESP-NOW channel 共存、実車輪での link-loss 停止距離は未確認です。
