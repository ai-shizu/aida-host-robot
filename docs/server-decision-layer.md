# AIDA サーバー判断層: LLMファシリテーター + Jev

## 目的

初対面の二人の会話を必要な瞬間に通常声量で支えるためのサーバー側判断層です。実装の中心は次の4つです。

- **LLMファシリテーター**: 発話・沈黙・笑い・飲量・食事進行を状態として保持し、介入/退避を判断する
- **Jev**: 信号評価、介入モード選択、話題選択、発話生成の小さな判断を段階的に組み合わせる高速判断層
- **共通点ハンター / 話題供給**: プロフィール、ASRキーワード、同意済み参加者メモリを参照する
- **BB-8式動作コマンド**: 顔の向きを保った接近・退避、その場旋回での頭の舵取り、頷き・喜び・減光などへ落とす

ゲーム要素は実装しません。2026-12-04の全廃止決定を前提にしています。

## 構成

```text
ASR部分結果/確定結果 ─┐
顔検出・飲量・食事進行 ─┼─> Facilitator ─> Jev ─┬─> decision.reaction: 先行する非言語反応
参加者プロフィール ────┘      │             └─> Decision
                              │                    ├─ speech: 通常声量TTS発話計画
                              │                    ├─ tts: 頭部/本体へ送るtts.speakコマンド
                              │                    └─ motions: BB-8動作コマンド列
                              │             ├─ TopicEngine (話題コーパス)
                              │             ├─ CommonGroundHunter
                              │             └─ LLM client (OpenAI互換API)
                              └─ ParticipantMemoryStore (同意前提・削除可能)
```

JevはLLMが使えない環境でも停止しないように、ローカル信号評価とスコアリングを先に行い、LLMには短いJSONによる介入モード分類と発話文生成を委譲します。LLM出力は安全ガードを通し、応答が遅い・失敗する・形式が不正な場合は deterministic fallback を使って判断自体は返します。

発話生成を待つと身体反応が遅れるため、WebSocketの判断ストリームはまず deterministic な介入判断から低振幅な `decision.reaction` を返し、その間にLLM判断と発話生成を続けます。`decision.reaction` は provisional な先行反応で、最終的な `Decision.mode` / `Decision.motions` が後続の `decision` メッセージに入ります。実機クライアントは先行反応を即時実行し、最終Decision到着後は `remaining_motions` だけを実行してください。`motions` はHTTPクライアント向けの完全な最終コマンド列、`remaining_motions` は先行反応と重複しない残りのコマンド列です。

## レイテンシ設計

- 目標: 判断API全体で **2秒以内**、WebSocketの先行非言語反応は **300ms以内**
- 内部予算: ロボット側通信の余裕を残して **1.8秒**
- `Decision.trace` に stage 別時間、LLM時間、timeout/fallback 有無、`reaction_ready_ms` を返す
- `/v1/metrics/latency` で直近512件の mean/p50/p95/max と2秒以内率に加え、先行反応の300ms以内率を `reaction_ready` として返す

ベンチマーク:

```bash
PYTHONPATH=src python3 -m aida_server.benchmark --iterations 30
# またはインストール後
aida-jev-benchmark --iterations 30
```

外部APIで実測する場合:

```bash
export AIDA_LLM_API_KEY=...
export AIDA_LLM_MODEL=gpt-4o-mini
aida-jev-benchmark --iterations 30 --live-llm
```

## セットアップ

Python 3.10以上。

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
```

サーバー起動:

```bash
aida-server --host 0.0.0.0 --port 8000
# または
python3 -m aida_server --port 8000
```

`AIDA_API_TOKEN`を設定しないか空にすると、起動ごとにランダムなoperator tokenを生成してコンソールへ表示します。固定が必要な場合だけ、環境変数に十分長い乱数を設定してください。HTTPとWebSocketは平文なので、信頼できるローカルネットワークだけで公開してください。

参加者メモリをファイルに残す場合だけ指定します。未指定時はインメモリで、プロセス終了時に消えます。

```bash
aida-server --memory-path var/participant-memory.json
```

## LLM接続

OpenAI互換 `/chat/completions` に接続できます。

| 環境変数 | 既定 | 用途 |
| --- | --- | --- |
| `AIDA_LLM_API_KEY` | なし | APIキー。`OPENAI_API_KEY` も fallback として読む |
| `AIDA_LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI互換エンドポイント |
| `AIDA_LLM_MODEL` | `gpt-4o-mini` | モデル名 |
| `AIDA_LLM_ORGANIZATION` | なし | OpenAI organization |

APIキーがなくてもサーバーは起動し、fallback発話で縮退運転します。

## API

### 呼び出し元認証

`/health`以外のHTTP APIとWebSocketはBearer tokenで認証します。ローカルネットワークのデモ用に、権限は2種類だけです。

- **operator token**: サーバー運用者・ロボット制御クライアント用。`AIDA_API_TOKEN`で設定します。未設定なら起動時にランダムtokenを生成してコンソールへ表示するので、固定が必要なデモでは環境変数に設定してください。セッション作成、decision、latency metricsを含む全APIを呼べます。
- **participant token**: `POST /v1/sessions`のレスポンスに`participant_tokens`として一度だけ返る、セッション参加者ごとのtokenです。operatorが参加者側クライアントへ配ります。自分のutterance、自分の笑い/飲量/顔方向イベント、自分の参加者メモリexport/delete、セッション状態の取得だけに使えます。

HTTPでは`Authorization: Bearer <token>`を送ります。WebSocketでも同じヘッダーを使ってください。トークンをURL queryへ入れないでください。アクセスログに残ります。

参加者メモリのexport/deleteは、operator tokenまたはURLの`participant_id`と一致するparticipant tokenだけが呼べます。participant tokenはセッションに結び付くため、別セッションのtokenではアクセスできません。

### セッション作成

```bash
curl -s -X POST http://localhost:8000/v1/sessions \
  -H "Authorization: Bearer $AIDA_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{
    "participants": [
      {"participant_id":"p1","display_name":"Aさん","consent_to_memory":true,"interests":["コーヒー","旅行"]},
      {"participant_id":"p2","display_name":"Bさん","consent_to_memory":true,"interests":["コーヒー","写真"]}
    ]
  }'
```

### ASR確定/部分テキスト入力

```bash
curl -s -X POST http://localhost:8000/v1/sessions/$SESSION/utterances \
  -H "Authorization: Bearer $AIDA_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"speaker_id":"p1","text":"コーヒーが好きです","is_final":true}'
```

キーワード検知は `src/aida_server/data/topics.json` の語彙と参加者プロフィールに対して行います。生の音声や全文ログは永続化しません。

### 音声chunk ingress(pre-ASR)

頭部マイクからの無線転送を、音声認識モデルや実機マイクがなくても検証するための入力境界です。HTTP transportは購入前のLAN実装です。音声認識モデルには接続しておらず、既存のutterance入力とdecision動作は変わりません。

`POST /v1/sessions/{session_id}/audio/chunks` はoperator tokenだけを受け付けます。`Content-Type` は `application/octet-stream` です。

| header | 値 |
| --- | --- |
| `X-AIDA-Audio-Stream` | 1〜64文字のASCII stream id |
| `X-AIDA-Audio-Sequence` | 0始まりでchunkごとに1増えるuint32 decimal |
| `X-AIDA-Audio-Timestamp-Ms` | uint32 decimalの送信時刻ms |
| `X-AIDA-Audio-Format` | `pcm_s16le` |
| `X-AIDA-Audio-Rate` | `16000` |
| `X-AIDA-Audio-Channels` | `1` |
| `X-AIDA-Audio-Final` | 最終chunkだけ `1`。省略時は非最終 |

bodyはsigned little-endian 16-bit mono PCMで、偶数バイトかつ2〜16384バイトです。16kHz monoでは1chunk最大512msです。サーバーはstreamごとの最初のsequenceをbaselineとして扱います。欠けたsequenceは `gaps` に数え、重複または過去へ戻るsequenceは409で拒否します。`X-AIDA-Audio-Final: 1` を受け入れたstreamは閉じます。

成功応答と `GET /v1/sessions/{session_id}/audio/streams/{stream_id}` のsummaryには、streamの累計byte数、chunk数、gap数、受け入れたpayloadをsequence順に連結したSHA-256、final状態が入ります。テストクライアントは生音声を残さずに、サーバーへ届いたbyte列を検証できます。

起動中のサーバーへ合成テスト音声を送るには、別terminalで次を実行します。録音は使いません。

```bash
export AIDA_API_TOKEN=<operator token>
python3 scripts/send_test_audio.py \
  --server-url http://127.0.0.1:8000 \
  --duration-ms 1000 \
  --chunk-ms 100
```

`--session-id` を省略するとscriptはテストsessionを作成します。既存sessionへ送る場合は `--session-id "$SESSION" --stream-id manual-test` を指定します。`--skip-sequence 2` を繰り返し指定すると、欠損したsequenceのgap accountingを検証できます。scriptはlocal計算したSHA-256とgap数をserver summaryと比較し、一致しなければ非ゼロで終了します。

音声privacyの境界は次の通りです。

- 生PCMは検証とSHA-256更新の間だけ使い、stream状態やファイルへ残しません
- API responseには音声payloadを含めず、counterとhashだけを返します
- テスト音声はscriptが生成する合成toneで、録音データを使いません
- stream状態はserver processのメモリにだけ残り、再起動で消えます
- HTTPは平文です。購入前の検証では信頼できるLANだけで公開してください

### 判断取得

```bash
curl -s -X POST http://localhost:8000/v1/sessions/$SESSION/decision \
  -H "Authorization: Bearer $AIDA_API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"trigger":"silence","silence_seconds":8}'
```

返り値の例:

```json
{
  "mode": "common_ground",
  "should_intervene": true,
  "speech": {
    "text": "ふたりともコーヒーが好きみたいです。いちばん好きなところは何ですか？",
    "volume": "normal",
    "rate": 1.0
  },
  "tts": {
    "type": "tts.speak",
    "text": "ふたりともコーヒーが好きみたいです。いちばん好きなところは何ですか？",
    "voice": {"volume":"normal","gain":0.8,"rate":1.0,"tone":"warm"}
  },
  "motions": [
    {"action":"turn_to","head_yaw_rate_dps":55.0},
    {"action":"approach","linear_x":0.18,"linear_y":0.0,"keep_face_direction":true},
    {"action":"nod"}
  ],
  "trace": {"total_ms": 42.0, "reaction_ready_ms": 3.8, "llm_used": true}
}
```

### WebSocket

`/v1/ws/{session_id}` は次のメッセージを受け付けます。

- `{"type":"utterance","payload":{...}}`
- `{"type":"event","payload":{...}}`
- `{"type":"decision","payload":{"trigger":"silence","silence_seconds":8}}`

`decision` への返答は2メッセージです。最初の `decision.reaction` は300ms以内を目標に送られる provisional な非言語反応で、`reaction.motions` は短く低振幅な先行コマンドです。続く `decision` が最終判断で、`speech` / `tts` / `motions` / `remaining_motions` / `trace` を持ちます。両方のメッセージは同じ `decision_id` で対応付きます。

```json
{"type":"decision.reaction","reaction":{"decision_id":"...","mode":"topic_supply","ready_ms":3.8,"provisional":true,"motions":[{"action":"approach","duration_ms":300}]}}
{"type":"decision","decision":{"decision_id":"...","mode":"topic_supply","speech":{"volume":"normal"},"tts":{"type":"tts.speak"}}}
```

## BB-8動作コマンド契約

`motions[]` は実機側が解釈する高水準コマンドです。位置制御ではなく、静かな短いプリミティブを返します。

| action | 意味 | BB-8制御との対応 |
| --- | --- | --- |
| `approach` | 二人または一方へ静かに近づく | 顔の向きを保ったまま並進 |
| `retreat` | テーブル脇へゆっくり下がる | 顔の向きを保ったまま後退 |
| `turn_to` | 相手へ向き直る | その場旋回で磁気結合ヘッドを舵取り |
| `nod` | 頷く | 前後の小揺れ |
| `deny` | 否定 | 頭の左右振り |
| `joy` | 喜び・笑いへの同調 | 小刻み往復+振動 |
| `prompt` | 催促 | 相手へ短く乗り出す |
| `dim_face` / `restore_face` | 顔の減光/復帰 | 受動ヘッドの「伏せる」を表情と光で代替 |

`linear_x` / `linear_y` は頭の向きと独立したテーブル座標の正規化速度(-1..1)、 `head_yaw_rate_dps` は頭の舵取り速度です。実機側ではToF縁検知による減速停止と安全上限を常に優先してください。

## プライバシー

- 参加者メモリは `consent_to_memory=true` の参加者だけに保存する
- 保存するのは興味語の集計と飲み物嗜好で、生の会話全文は保存しない
- メモリのexport/delete APIはセッション参加者に限定され、URLの`session_id`に属さない`participant_id`は404になる
- メモリのexport/deleteはoperator tokenまたは一致するparticipant tokenを要求する
- `DELETE /v1/sessions/{session_id}/memory/{participant_id}` で削除できる
- 同意がfalseに更新された場合、既存メモリも削除する
- 永続化は `--memory-path` を指定した場合だけ行う

## テスト

```bash
PYTHONPATH=src pytest -q
```

または editable install 後に `pytest -q`。
