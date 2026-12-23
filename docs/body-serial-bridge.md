# 本体シリアルブリッジ

`scripts/body_serial_bridge.py` は、サーバー判断層の `MotionCommand` 列を本体ファームウェアの USB シリアル bench コマンドへ変換します。対象はデモ運用 PC と本体 ESP32-S3 を USB で結ぶ有線運用です。無線の robot から server への常時リンクはまだ実装していません。

## 使い方

入力は JSON オブジェクト 1 件、JSON 配列、または JSON Lines です。`--input` を省略すると標準入力を読みます。`--port` を省略した場合は常にドライランで、シリアルポートを開きません。

```bash
python scripts/body_serial_bridge.py --input decisions.jsonl
cat decision.json | python scripts/body_serial_bridge.py
```

実機へ送る場合だけポートを指定します。

```bash
python scripts/body_serial_bridge.py --input decisions.jsonl --port /dev/ttyACM0 --baud 115200
```

送信時は最後に `STOP` を送ります。これが既定です。停止コマンドを送らない場合は `--no-stop-at-end` を指定します。`--stop-at-end` を明示しても同じ動作です。

終了コードは次の通りです。

| 終了コード | 意味 |
| ---: | --- |
| 0 | 入力を変換し、ドライランまたは送信を完了した |
| 2 | 入力 JSON、message shape、action、数値が不正だった |
| 3 | シリアルポートを開けなかった、または pyserial がなかった |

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

## `linear_x` と `linear_y` の変換

bench serial の `ACTION` は action、intensity、duration だけを受け取ります。`linear_x`、`linear_y`、`head_yaw_rate_dps` を載せられません。順序を変えても結合できません。`VEL` を先に送ると `ACTION` が manual velocity を消し、`ACTION` を先に送ると `VEL` が motion primitive を止めます。

そこで bridge は次の conservative な変換を使います。

1. `approach`、`retreat`、`turn_to`、`hold`、`prompt` で非零の `linear_x` または `linear_y` がある場合は、`ACTION` ではなく `VEL <x> <y>` を使います。サーバーが指定したテーブル座標の方向を、ファームウェア既定の x 方向へ誤って写し替えないためです。
2. `VEL` は本体ファームウェアの deadman により約 1 秒で停止します。bridge は 800ms ごとに同じ `VEL` を再送して `duration_ms` まで持続させます。
3. 次の `ACTION` は manual velocity を消します。列の最後では既定の `STOP` が manual velocity を止めます。
4. `nod`、`deny`、`joy` では非零の `linear_x` または `linear_y` があっても `ACTION` を使います。定速度 `VEL` へ替えると身振りそのものが消えるためです。この場合、方向整形だけが失われ、dry-run の `note` に記録されます。

この `VEL` 変換は等速度指令です。本体ファームウェアの加速度制限と速度制限は効きますが、`ACTION` の正弦波形とは変位と速度プロファイルが異なります。

## 安全上の制限

- 2027-01-18 のデモ構成では VL53L4CD ToF 縁センサーを使いません。ToF 縁検知はコマンドを override する active safety ではないものとして扱ってください。
- 縁安全の代替は、今後実装するソフトウェア走行範囲制限とオペレータによる卓上監視です。現時点では走行範囲制限は未実装なので、実機を動かす間はオペレータが `ESTOP` を出せる状態にしてください。
- 現在の本体 firmware には ToF 初期化と invalid ToF を縁扱いする fail-safe があります。ToF を外した量産構成では、この部分がそのままでは起動または走行を妨げる可能性があります。firmware 側の構成切り替えは別タスクで必要です。
- `turn_to` の yaw 結合は未実測です。本体 firmware の `yaw_rate_to_wheel_delta` 既定値は 0 なので、現在の設定では `ACTION turn_to` を送っても車輪へ yaw 差は出ません。実測して `esp32/board_config.h` を更新するまでは、頭部の向き合わせは保証できません。
- USB serial は bench interface です。頭部 XIAO、サーバー、本体を結ぶ ESP-NOW または Wi-Fi 経由の常時リンクはまだありません。
