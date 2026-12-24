# operator PC → body speaker（MAX98357A）TTS 音声フレーム形式（Sprint 11）

2027-01-13 の audio output integration に向けた、operator PC で用意した TTS 音声を body の MAX98357A → speaker LF-K2828B112A へ UDP で運ぶためのフレーム形式と、body 側再生コアの仕様です。

Sprint 11 では、フレーム形式、Arduino に依存しない body 側 C++17 再生コア、opt-in の ESP32-S3 アダプタ、operator PC 側の `BodySpeakerTtsSink` を実装しました。実機の MAX98357A での再生と音量測定はまだ行っていません。

## 音声形式

頭部音声（`docs/head-audio-protocol.md`）と同じ 16 kHz / mono / 16-bit signed PCM（little endian）です。
body 側は sample rate、channels、bits が違うフレームを `bad_format` として捨てます。

データ量は 32 kB/s です。20 ms ごとの PCM フレームなら 320 sample = 640 byte、毎秒 50 フレームです。
UDP では 1 datagram = 1 フレームです。既定の送信先 port は 47010/udp です（頭部音声受信の 47000 とは別）。

## フレーム構造

すべて little endian です。ヘッダーは 24 byte 固定で、payload の後ろに CRC16 の trailer を置きます。

| Offset | Size | Field | 値 |
| ---: | ---: | --- | --- |
| 0 | 4 | magic | ASCII `ATTS`（`41 54 54 53`） |
| 4 | 1 | version | `1` |
| 5 | 1 | type | `1` START、`2` PCM、`3` END、`4` STOP |
| 6 | 1 | flags | PCM: bit 0 = 発話の最後の PCM フレーム。STOP: bit 0 = barge-in（参考情報）。START と END では `0`。bit 1〜7 は予約（0） |
| 7 | 1 | reserved | `0` |
| 8 | 2 | utterance_id | uint16。発話ごとに 1 増やし、65535 の次は 1 に戻す（0 は使わない） |
| 10 | 2 | seq | uint16。PCM は発話内で 0 から 1 ずつ増やす。END は送った PCM フレーム数。START と STOP は 0 |
| 12 | 4 | timestamp_ms | uint32。送信側の基準時刻からの ms |
| 16 | 4 | sample_rate_hz | `16000` |
| 20 | 1 | channels | `1` |
| 21 | 1 | bits_per_sample | `16` |
| 22 | 2 | payload_len | payload の byte 数。PCM は 2〜640 の偶数、制御フレームは 0 |
| 24 | n | payload | PCM のみ。signed 16-bit little endian |
| 24+n | 2 | CRC16 | CRC-16/CCITT-FALSE（poly 0x1021、init 0xFFFF）。offset 0 から 24+n−1 までを対象にし、little endian で置く |

1 フレームの最大長は 24 + 640 + 2 = 666 byte で、Ethernet MTU に収まります。
頭部音声フレームの magic `AIDA` とは別の magic なので、port を取り違えても互いに誤って解釈しません。
CRC16 は ESP-NOW wire protocol v1 と同じ CRC-16/CCITT-FALSE です（check 値: `"123456789"` → `0x29B1`）。

golden START frame（utterance_id `0x0102`、timestamp `0x0A0B0C0D`）:

```text
41 54 54 53 01 01 00 00 02 01 00 00 0d 0c 0b 0a 80 3e 00 00 01 10 00 00 2c dc
```

## フレームの意味

| type | 送信のタイミング | body 側の動作 |
| --- | --- | --- |
| START | 発話の先頭 | 新しい発話を開始し `BUFFERING` に入る。再生中の別の発話があれば中断として数えて置き換える |
| PCM | 20 ms ごと | jitter buffer に seq 順で格納する |
| END | 最後の PCM の後 | 残りの buffer を再生し終えたら `IDLE` に戻る（正常完了） |
| STOP | barge-in、安全停止、新しい発話による置き換え | ただちに buffer を捨て、最後の出力値から 0 まで直線的に下げて（既定 80 sample = 5 ms）speaker のポップ音を防ぐ |

STOP は UDP の欠落に備えて operator PC 側が 3 回送ります（`--stop-repeats` 相当の設定 `stop_repeats`）。2 回目以降は重複として数えます。

## body 側再生コア（`firmware/body/core/tts_audio_player.{h,cpp}`）

検証の順番は、長さ → magic → version → type → 予約 bit → payload_len の上限と長さの一致 → CRC16 → 音声形式 → payload の規則です。

utterance_id は uint16 の折り返しを考慮して新旧を比べます。

- 現在（または直前）の発話より古い id のフレームは `rejected_stale` として捨てます。
- 終了または STOP 済みの発話の id で届いた PCM / END は、遅れて届いた packet として捨てます。
- START を取りこぼした場合は、より新しい id の PCM で発話を暗黙に開始します。
- まだ始まっていない新しい id への STOP は、現在の発話を止め、その新しい id を取り消し済みとして記録します。

jitter buffer は固定長（既定 8 slot、最大 16）で、再生経路で heap を使いません。

- seq が次に再生する seq より前なら `late`、同じ seq が既にあれば `duplicate` として捨てます。
- 次に再生する seq から slot 数以上先のフレーム、または buffer が満杯のときは `dropped_buffer_full` として捨てます。
- 順不同で届いたフレームは格納し、順番が来たら再生します。

状態遷移:

```text
IDLE → BUFFERING → PLAYING → DRAINING → IDLE
          │            │          │
          └────────────┴──────────┴── STOP → STOPPING（ramp down）→ IDLE
```

- `BUFFERING`: 既定 3 フレームたまるまで無音を出し、たまったら `PLAYING` に移ります。END を受けていれば、たまっていなくても再生を始めます。
- `PLAYING`: 次の seq が無く、後の seq が buffer にあれば、その seq は失われたとみなして 1 フレーム分の無音で埋め（concealment）、次へ進みます。何も無ければ underrun を 1 回数え、既定では `BUFFERING` に戻って溜め直します。
- `DRAINING`: END を受けた後の再生です。最後の sample を出し終えたら `IDLE` に戻り、`utterances_completed` を増やします。
- `STOPPING`: ramp を出し終えたら `IDLE` に戻り、`utterances_interrupted` を増やします。
- END が届かないまま有効なフレームが既定 1000 ms 途絶えたら、END と同じ扱いで残りを再生して終えます。発話開始から既定 60 秒を過ぎて届いた PCM は捨てます。

出力は gain（Q15、32768 = 等倍）を掛け、int16 の範囲に飽和させます。MAX98357A は `production_peripherals.cpp` と同じ `I2S_CHANNEL_FMT_RIGHT_LEFT` で動かすため、`render_stereo` は mono sample を左右両方の slot に入れた interleaved int16 を書きます。

telemetry counter: `frames_received`、`frames_accepted`、`frames_dropped`、`decode_errors`、`crc_errors`、`pcm_frames_played`、`pcm_frames_concealed`、`duplicates`、`out_of_order`、`late_frames`、`stale_frames`、`buffer_overflows`、`underruns`、`rebuffers`、`utterances_started`、`utterances_completed`、`utterances_interrupted`、`receive_timeouts`。

## ESP32-S3 アダプタ（opt-in）

`firmware/body/esp32/esp32_tts_audio.{h,cpp}` は opt-in の PlatformIO environment `esp32-s3-tts-audio` にだけ入ります。この env は production の `esp32-s3-devkitc-1-diff` を extends します。

- I2S は `production_peripherals.cpp` が初期化した I2S_NUM_0（16 kHz、16-bit、`I2S_CHANNEL_FMT_RIGHT_LEFT`、BCLK `board::kI2sBclkPin` = GPIO13、LRC `board::kI2sLrcPin` = GPIO14、DIN `board::kI2sDinPin` = GPIO15）へ書きます。driver を二重に install しません。
- cross4 prototype では GPIO13/14/15 が motor と encoder に使われ、production peripherals も無効なので、アダプタは開始せず error を報告します。
- 発話が無い間は I2S に書かないので、serial の `TONE` command の再生を邪魔しません。
- UDP 受信は `-DAIDA_BODY_TTS_UDP=1` のときだけ有効です。SSID と password は build 環境変数 `AIDA_BODY_TTS_WIFI_SSID` / `AIDA_BODY_TTS_WIFI_PASSWORD` から渡し、commit しません。

## operator PC 側（`scripts/aida_body_speaker_sink.py`）

- `encode_frame` / `decode_frame` は上記の wire format を C++ と byte 単位で一致させています。
- `BodySpeakerTtsSink` は Sprint 7 の `TtsSink`（`speak` / `is_active` / `cancel` / `poll` / `close`）を実装します。`stop()` は `cancel()` の別名です。
- 音声の選び方: `wav_dir/<decision_id>.wav` または `wav_dir/<n>.wav` → 合成 command（引数 list で起動し、`{output}` に 16 kHz mono 16-bit WAV を書く。placeholder が無ければ stdout）→ 推定発話時間の決定的な tone。
- 送信は background thread で行い、最初の `lead_frames`（既定 3）を先行して送ってから 20 ms 間隔で送ります。END の後も再生時間の終わりまで active のままなので、再生中の barge-in でも STOP を送ります。
- `scripts/aida_audio_pipeline.py --tts-mode body-udp` で使えます。`--body-tts-host`、`--body-tts-port`、`--body-tts-wav-dir`、`--body-tts-synth-command` を追加しました。既存の `mock` / `command` / `none` の動作は変わりません。

```bash
python scripts/aida_body_speaker_sink.py --self-test
python scripts/aida_body_speaker_sink.py --send-wav reply.wav --host <body-ip> --port 47010
python scripts/aida_audio_pipeline.py --turn "a:こんにちは" --decide --tts-mode body-udp --body-tts-host <body-ip>

make -C firmware/body test
make -C firmware/body tts-tool     # firmware/body/build/tts_audio_decode（相互運用 test 用）
pio run --project-dir firmware/body -e esp32-s3-tts-audio
```

フレームに認証はないので、信頼できるネットワーク内だけで使ってください。

## 未検証の範囲

- 実機 body での UDP 受信、Wi-Fi 接続、MAX98357A と LF-K2828B112A からの再生、通常声量の測定。
- 実機での Wi-Fi STA と ESP-NOW（channel 固定）の共存。
- 実際の TTS 合成 engine。現状は WAV directory、合成 command、tone fallback です。
- 実ネットワークでの欠落、jitter、遅延。
