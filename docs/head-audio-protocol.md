# XIAO ESP32S3 Sense 頭部 PDM 音声 → operator PC フレーム形式（Sprint 8）

2027-01-12 の audio input integration に向けた、頭部マイク音声を operator PC へ運ぶためのフレーム形式と受信側の仕様です。
本番頭部は丸 LCD を持たない smooth cosmetic shell で、Seeed XIAO ESP32S3 Sense（camera と内蔵 PDM microphone）だけを搭載します。Waveshare 丸 LCD は使いません。

現状、head firmware（`firmware/head/src/camera_node`）にはマイク音声の転送がありません（`firmware/head/README.md` の「マイク音声の無線転送は未実装です」）。
この Sprint では、ESP32-S3 が UDP / TCP / serial のどれでも出しやすい固定長ヘッダーのフレーム形式と、operator PC 側の受信・WAV 書き出し・mock 送信を実装しました。送信側 firmware はまだ書いていません。

## 音声形式

`scripts/aida_audio_pipeline.py` の `WavReplaySource` と同じ 16 kHz / mono / 16-bit signed PCM（little endian）です。
受信側はこの形式以外のフレーム（sample rate、channels、bits が違うもの）を `format_mismatch` として捨てます。

データ量は 16000 × 2 byte = 32 kB/s（256 kbps）です。20 ms ごとのフレームなら 1 フレーム 640 byte、毎秒 50 フレームです。

## フレーム構造

すべて little endian です。ヘッダーは 24 byte 固定で、payload の後ろに CRC32 の trailer を置きます。

| Offset | Size | Field | 値 |
| ---: | ---: | --- | --- |
| 0 | 4 | magic | ASCII `AIDA`（`41 49 44 41`） |
| 4 | 1 | version | `1` |
| 5 | 1 | flags | bit 0 = end of stream（録音の最後のフレーム）。bit 1〜7 は予約（0） |
| 6 | 4 | sequence | uint32。送信開始時に 0 から 1 ずつ増やし、2^32 で折り返す |
| 10 | 4 | timestamp_ms | 送信側の `millis()`（uint32） |
| 14 | 4 | sample_rate | `16000` |
| 18 | 1 | channels | `1` |
| 19 | 1 | bits_per_sample | `16` |
| 20 | 2 | payload_len | payload の byte 数。16-bit mono なので偶数 |
| 22 | 2 | reserved | `0` |
| 24 | n | payload | signed 16-bit little endian PCM |
| 24+n | 4 | CRC32 | IEEE CRC32（`zlib.crc32` と同じ）。offset 0 から 24+n−1 までを対象にする |

CRC32 は head firmware の `firmware/head/lib/aida_core`（`aida::crc32_ieee`）にすでに実装があります。
ESP-NOW の wire protocol v1（magic `0xA1DA`、CRC16、最大 250 byte）とは別の形式です。ESP-NOW の 250 byte 制限には 20 ms 分の音声（640 byte）が入らないため、音声は Wi-Fi の UDP で operator PC へ直接送る想定です。

UDP では 1 datagram = 1 フレームです。TCP と serial では、ヘッダーの `payload_len` を読んで 24 + payload_len + 4 byte ずつ切り出します。magic が合わない byte が来たら 1 byte ずつずらして同期を取り直す想定です（stream 用の切り出し処理は未実装）。

## 受信側の動作（`scripts/aida_head_audio_receiver.py`）

検証の順番は、長さ → magic → version → 長さの一致 → CRC32 → payload の偶数長 → 音声形式です。不正な datagram は理由ごとに数え、処理は止めません。

sequence の扱い（uint32 の折り返しを考慮）:

- 最初に届いた正常なフレームの sequence を起点にします。
- 期待どおりの sequence なら payload を追加します。
- 先の sequence が届いたら、抜けたフレーム数を `frames_dropped` に加えます。抜けが `--max-gap-frames`（既定 50 フレーム = 約 1 秒）以下なら、同じ長さの無音で埋めます。それより大きい抜けは数えるだけで埋めません。偽の sequence で大量の無音を確保しないための上限です。
- 期待より前の sequence は、すでに受け取っていれば `frames_duplicate`、受け取っていなければ `frames_out_of_order`（遅れて届いたフレーム）として捨てます。並べ替え用の buffer は持たないため、遅れて届いたフレームの音声は復元されません。
- 出力全体を `--max-duration`（既定 60 秒、`WavReplaySource` の既定と同じ）で打ち切ります。

停止条件は、end of stream flag、`--idle-timeout` 秒の無受信（既定 2 秒）、`--max-frames`、`--timeout`（全体の上限）、長さの上限のいずれかです。

## CLI

```bash
# 受信して WAV を書く（既定 127.0.0.1:47000/udp）
python scripts/aida_head_audio_receiver.py --port 47000 --output head_capture.wav

# JSON ではなく 1 行の text summary
python scripts/aida_head_audio_receiver.py --output head_capture.wav --text

# mock 送信: 16 kHz mono 16-bit WAV を 20 ms フレームで送る
python scripts/aida_head_audio_receiver.py --send-wav clip.wav --target-port 47000 --realtime

# ローカル loopback の self-test（欠落・重複・順序入れ替わり・CRC 破損を含む）
python scripts/aida_head_audio_receiver.py --self-test

# 書いた WAV を Sprint 7 の音声 pipeline に渡す
python scripts/aida_audio_pipeline.py --wav head_capture.wav --fixture transcripts.json --decide --tts-mode mock
```

summary には `frames_received`、`frames_dropped`、`frames_duplicate`、`frames_out_of_order`、`crc_errors`、`duration_sec`、`wav_path`、`stop_reason` などが入ります。
exit code は 0（正常）、1（正常なフレームを 1 つも受けなかった）、2（引数や入力 WAV が不正、bind 失敗）です。
実際の頭部から受けるときは `--host 0.0.0.0` で待ち受けます。フレームに認証はないので、信頼できるネットワーク内だけで使ってください。

## 確認済み（オフライン）

- フレームの encode / decode の往復、magic・version・CRC32・長さ・奇数 payload・音声形式の不一致の拒否。
- 欠落、重複、順序入れ替わり、sequence の折り返し、無音埋めの上限、出力時間の上限。
- `127.0.0.1` の ephemeral port（`0`）での UDP loopback → WAV 書き出し → `WavReplaySource` による読み込み → VAD で発話区間検出 → `MockAsrAdapter` の文字起こし。
- `--self-test` が exit 0 で終わり、一時ファイルを残さないこと。CLI の mock 送信 → 受信の往復。

## 未検証（実機・ネットワーク）

- XIAO ESP32S3 Sense の実 PDM mic からの I2S 取り込み（PDM → PCM 変換、録音レベル、ノイズ、shell 内での音の通り）。
- head firmware 側の送信実装（このフレーム形式で出すコードはまだない）。
- 実機から Wi-Fi UDP で送ったときの欠落、jitter、遅延。とくに大学ネットワークでの挙動。
- 頭部 battery で mic 取り込みと Wi-Fi 送信を続けたときの消費電流、brownout、発熱。
- TCP / serial で運ぶ場合の切り出し処理。
- 実際の ASR engine との接続（pipeline 側は Mock ASR のみ）。
