# オペレータ PC 向け live WebSocket クライアント

`scripts/aida_ws_client.py` は、判断層サーバーの WebSocket `/v1/ws/{session_id}` に接続し、流れてくる判断を `scripts/body_serial_bridge.py` 経由で本体シリアルコマンドへ変換します。2027-01-11 マイルストーン「server-body live integration」向けです。

## 使い方

`--ws-url` を付けると WebSocket を判断ソースにします。`--mode` は従来どおり本体側 transport（`dry-run` / `mock` / `live`）を選びます。`--ws-url` なしの既存動作は変わりません。

```bash
# トークンは環境変数から読みます（既定 AIDA_API_TOKEN）。ログや URL には出しません。
export AIDA_API_TOKEN=...   # サーバーの operator token

# サーバーが無ければ、記録済み判断を再生するローカル mock サーバーを使えます。
python scripts/aida_mock_ws_server.py --replay scripts/demo/recorded_ws_decisions.json --port 8765

python scripts/aida_demo_runner.py --ws-url ws://127.0.0.1:8765 --session-id demo --mode mock
python scripts/aida_demo_runner.py --ws-url ws://127.0.0.1:8000 --mode live --port /dev/ttyACM0
python scripts/aida_ws_client.py --ws-url ws://127.0.0.1:8000 --mode dry-run
```

| オプション | 意味 |
| --- | --- |
| `--ws-url` | `ws://host:port` または `ws://host:port/v1/ws/<session_id>` |
| `--session-id` | 既存セッション。省略時は `POST /v1/sessions` でシナリオの参加者から作成 |
| `--ws-token-env` | トークンを入れた環境変数名（既定 `AIDA_API_TOKEN`） |
| `--decision-timeout` | 判断要求後、または `decision.reaction` 後に最終 `decision` を待つ秒数（既定 5.0） |
| `--ws-backoff-initial` / `--ws-backoff-max` / `--ws-max-reconnects` | 再接続の指数バックオフ |
| `--auto-reset-bound` | 既存どおり、指定時だけ `bound=1` latch に `RESET` を送る |

## プロトコル

サーバーは要求応答型で、クライアントが `{"type":"decision","payload":{...}}` を送ったときだけ `{"type":"decision.reaction","reaction":...}` と `{"type":"decision","decision":...}` を返します。認証は `Authorization: Bearer <token>` ヘッダーです。不正トークンは close code 4401、未知セッションは 4404 で閉じられます。

クライアントはシナリオの各ターンについて `utterance`、`event` を送り、判断ターンでは `decision` を送ります。

## 動作の実行順

1. `decision.reaction` を受けたら `reaction.motions` をすぐ実行します。
2. 同じ `decision_id` の最終 `decision` を受けたら、`decision.remaining_motions` を reaction の終了後に順番に実行します（`remaining_motions` キーがない場合だけ `decision.motions`）。
3. reaction を受けていない最終判断、または `decision_id` が一致しない最終判断では、完全な列 `decision.motions` を実行します。
4. 動作中に新しい `decision.reaction` が届いたら、残りのイベントを捨てて `STOP` を送り、新しい reaction を始めます。新しい判断に置き換えられた古い判断の最終 `decision` は無視します。
5. 送信は asyncio のスケジューラで行い、手動 `VEL` の keepalive を含めて bridge の `plan_sequence` と同じ時刻で送ります。受信はブロックしません。

## 安全動作

次の場合、予定していたイベントを破棄して本体へ `STOP` を送り、理由をログに出します。

- WebSocket 切断（その後、指数バックオフで再接続）
- 判断要求への応答待ち、または reaction 後の最終判断待ちのタイムアウト
- 判断待ち中の不正 JSON、不正な message shape、`MotionInputError`
- 判断要求へのサーバー `error` 応答

`bound=1` latch は自動では解除しません。`RESET` は既存どおり `--auto-reset-bound` を指定したときだけ送ります。4401/4403/4404 で閉じられた場合は再接続せず終了コード 3 で終わります。

終了コードは 0 成功、2 入力不正または判断の失敗（タイムアウト、不正 message、切断による中断）、3 接続・認証・transport の失敗です。

## オフライン確認

`scripts/aida_mock_ws_server.py` は 127.0.0.1 だけで待ち受け、`scripts/demo/recorded_ws_decisions.json`（in-process サーバーの WebSocket から記録した判断。実機記録ではありません）を再生します。`--drop-on-decision N`、`--final-delay S`、`--malformed-on-decision N`、`--expect-token-env` で切断、遅延、不正 message、認証を再現できます。`tests/test_aida_ws_client.py` がこれらを使います。

## 制限

- 実際の外部サーバー、実機本体、実シリアルとの疎通は未確認です。確認済みなのはローカル mock サーバーと、ローカルで起動した実 AIDA サーバー（uvicorn）＋ mock 本体までです。
- 切断で中断した判断は、reaction をまだ受けていなければ 1 回だけ再送し、reaction 後なら再送しません。
- `tts` / `speech` の音声再生はまだ接続していません。
