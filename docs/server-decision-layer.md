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

`AIDA_API_TOKEN`を設定しないか空にすると、起動ごとにランダムなoperator tokenを生成してコンソールへ表示します。固定が必要な場合だけ、環境変数に十分長い乱数を設定してください。

平文のHTTP/wsはloopback開発専用です。本体音声受信、およびLANへ公開するoperator token利用では、uvicorn TLSまたはTLS終端reverse proxyによるHTTPS/wssを必須にします。uvicornでTLS終端する場合はcertificateとprivate keyを両方指定します。片方だけの指定は起動エラーです。

```bash
aida-server --ssl-certfile /path/to/aida.crt --ssl-keyfile /path/to/aida.key
# または環境変数
AIDA_SSL_CERTFILE=/path/to/aida.crt AIDA_SSL_KEYFILE=/path/to/aida.key aida-server
```

本体向けendpointはIP literalではなく、DNSまたはmDNSのhostnameを使ってください。certificateのDNS SAN/CNは、本体がwss接続に使う正確なhostnameと一致させる必要があります。現在のpinned Arduino/ESP32 mbedTLSはdNSName SANだけを検証し、IP SANを検証できないため、IPアドレスとIP SANの組み合わせでは本体のhostname検証を通せません。本体が`aida.local`へ接続するならcertificateにも`aida.local`が必要です。本体がCA検証できるcertificate chainを使ってください。TLS終端reverse proxyを使う場合も、proxy公開側の証明書と本体の接続hostnameを一致させます。

現行の本体TLS検証ではcertificateのnotBefore/notAfterをまだ強制していません。厳密な期限・時刻検証はshowcase hardeningとして後続対応です。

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

### 本体スピーカー音声転送

サーバー合成済みの通常声量音声は、専用WebSocket `/v1/body/{session_id}` で本体側receiverへ送ります。会話操作用の `/v1/ws/{session_id}` とは分離し、どちらも `Authorization: Bearer <token>` を使います。body receiverにはoperator tokenが必要です。1セッションでactiveなbody receiverは1つだけで、新しい接続は古い接続をclose code 1012で置き換えます。

音声形式は次の通りです。

| 項目 | 値 |
| --- | --- |
| sample format | mono PCM signed 16-bit little-endian (`pcm_s16le`) |
| sample rate | 16000 Hz |
| channels | 1 |
| 最小長 | 1 frame、2 bytes |
| 最大長 | 20秒、320000 frames、640000 bytes |
| `pcm_base64`最大長 | 853336文字 |
| chunk | 1024 frames、2048 bytes。最終chunkは残り bytes |
| CRC32 | 連結したmono PCM bytesのIEEE CRC32。小文字8桁hex |

`POST /v1/sessions/{session_id}/audio/output` はoperator tokenで音声を投入します。

```json
{
  "audio_id": "optional-id",
  "sample_rate_hz": 16000,
  "channels": 1,
  "sample_format": "pcm_s16le",
  "pcm_base64": "base64-encoded-pcm",
  "gain": 0.8
}
```

`audio_id`と`gain`は省略できます。`audio_id`を省略するかnullにするとサーバーがIDを生成します。指定する`audio_id`は1〜64文字のASCII英数字・hyphen・underscoreだけに制限されます。`gain`の既定値は0.8で、範囲は0から1です。成功時は202で `audio_id`・`frame_count`・`byte_count`・`chunk_count`・`chunk_frames`・`crc32` を返します。unknown sessionは404、不正なtokenは401、participant tokenは403、base64・PCM形式・`audio_id`・サイズ範囲の違反は422、body receiver未接続は503です。

receiver接続後、サーバーは各音声について次の順序で送ります。同じsessionの並行転送は直列化され、binary frameが混ざりません。音声用の各WebSocket writeが5秒を超えたときは送信失敗としてそのreceiverを外し、接続をclose code 1011で閉じて、転送要求は503を返します。これにより、Wi-Fi断で応答のない古い接続が新しいreceiver接続を止め続けることを防ぎます。

1. text JSON `{"type":"audio.start","audio_id":"...","sample_rate_hz":16000,"channels":1,"sample_format":"pcm_s16le","frame_count":10,"chunk_count":1,"chunk_frames":1024,"gain":0.8,"crc32":"14693f5c"}`
2. `chunk_count`個のbinary WebSocket message。各messageはmono PCM bytesだけを持ち、順序は入力PCMの順序です。
3. text JSON `{"type":"audio.end","audio_id":"...","frame_count":10,"chunk_count":1,"crc32":"14693f5c"}`

body receiverはtext JSONで `{"type":"audio.accepted","audio_id":"..."}`、`{"type":"audio.completed","audio_id":"..."}`、`{"type":"audio.error","audio_id":"..."}` を返せます。追加fieldもstatusとして保持されます。`audio_id`制約を満たさないstatusは無視します。同じ`audio_id`で新しい転送を始めると、以前のstatusは消えます。サーバーは転送完了を再生完了へ依存させません。最新20件のstatusは `GET /v1/sessions/{session_id}/audio/output/status` でoperatorが確認できます。

ファームウェア側テストと共用するgolden vectorです。

| 項目 | 値 |
| --- | --- |
| samples | `[0,1000,-1000,32767,-32768,12345,-12345,1,-1,0]` |
| PCM hex | `0000e80318fcff7f00803930c7cf0100ffff0000` |
| base64 | `AADoAxj8/38AgDkwx88BAP//AAA=` |
| frame / byte count | 10 frames / 20 bytes |
| CRC32 | `14693f5c` |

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
