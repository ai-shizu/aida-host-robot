# operator PC 音声入力 → ASR → 判断 → TTS 再生パイプライン（Sprint 7）

2027-01-12（音声入力統合）と 2027-01-13（音声出力統合）に向けた operator PC 側の土台です。
有料 API キーは不要で、すべてオフラインで動きます。

## 構成

```text
XIAO ESP32S3 Sense 内蔵 PDM mic（16 kHz / 16-bit / mono）
  └─（無線転送は未実装。現状は録音済み WAV を operator PC で再生）
operator PC: scripts/aida_audio_pipeline.py
  WAV / scripted turn → VAD（RMS） → ASR adapter → utterance
  └─ HTTP POST /v1/sessions/{session_id}/utterances または WS {"type":"utterance"}
AIDA server（判断層）
  └─ 最終 decision の tts（tts.speak）/ speech
operator PC: TTS sink（none / mock / command）
  └─ 将来: body 側 MAX98357A → speaker LF-K2828B112A、または operator PC の音声出力
```

サーバーには音声そのものを受け取る endpoint はありません。`src/aida_server/api.py` が受け取るのは
文字起こし済みの utterance（`Utterance`: `speaker_id`, `text`, `confidence`, `is_final`）だけです。
そのため ASR は operator PC 側の adapter として切り出しています。

## 部品

| 区分 | 実装 | 役割 |
| --- | --- | --- |
| 入力 | `WavReplaySource` | PCM WAV を読み、16 kHz / mono / 16-bit 以外、壊れたファイル、長さ 0、`--max-duration`（既定 60 秒）超過をエラーにする |
| 入力 | `ScriptedTurnSource` | speaker と text が決まった turn を順に流す |
| 入力 | `MockAudioSource` | 無音とトーンを合成した clip を作る（テスト用） |
| 解析 | `analyze_clip` | RMS、peak、20 ms ごとの frame RMS、エネルギー VAD による発話区間 |
| ASR | `MockAsrAdapter` | fixture JSON（WAV ファイル名または stem → `{speaker_id, text}`）から決まった文字起こしを返す |
| 送信 | `HttpUtteranceIngest` | 上記 HTTP endpoint へ Bearer 認証で送る。token は環境変数（既定 `AIDA_API_TOKEN`）から読み、出力しない |
| 送信 | `InProcessUtteranceIngest` | in-process の AIDA server（TestClient）へ送る |
| TTS | `NullTtsSink`（`none`） | 何もしない |
| TTS | `MockTtsSink`（`mock`） | 発話 text、言語、推定時間、完了、cancel を記録する |
| TTS | `CommandTtsSink`（`command`） | `espeak-ng` などのローカルコマンドを引数リストで起動する（`shell=True` は使わない）。cancel でプロセスを終了する |

発話時間は日本語で毎秒約 6 文字として見積もった値で、実測ではありません。

## CLI

```bash
# WAV 再生 → Mock ASR → in-process server で判断 → mock TTS
python scripts/aida_audio_pipeline.py --wav clip_a.wav --wav clip_b.wav --fixture transcripts.json --decide --tts-mode mock

# scripted turn だけ
python scripts/aida_audio_pipeline.py --turn "a:写真が好きです" --decide

# 起動中の server へ utterance を送る（判断と TTS はしない）
AIDA_API_TOKEN=... python scripts/aida_audio_pipeline.py --wav clip_a.wav --fixture transcripts.json \
  --server-url http://127.0.0.1:8000 --session-id <session>

# ローカル TTS コマンドで再生
python scripts/aida_audio_pipeline.py --turn "a:こんにちは" --decide --tts-mode command --tts-command espeak-ng -v ja
```

fixture の例:

```json
{"transcripts": {"clip_a.wav": {"speaker_id": "a", "text": "写真が好きです"}}}
```

exit code は 0（正常）、2（入力不正）、3（utterance 送信失敗）です。
VAD で発話が見つからない WAV は既定で飛ばします（`--keep-silence` で無効化）。

## aida_demo_runner.py との統合

`scripts/aida_demo_runner.py` に次の任意 option を追加しました。

- `--tts-mode {none,mock}`（既定 `none`）: 最終 decision の `tts.speak` / `speech` を mock TTS へ渡し、`tts speak` / `tts cancel` と `tts summary` をログに出します。
- `--wav-input <wav>`（繰り返し可）と `--audio-fixture <json>`: WAV を先頭の turn から順に割り当て、Mock ASR の文字起こしをその turn の utterance として送ります。残りの turn は scenario の text を使います。

```bash
python scripts/aida_demo_runner.py --mode dry-run --tts-mode mock
python scripts/aida_demo_runner.py --mode mock --tts-mode mock
python scripts/aida_demo_runner.py --ws-url ws://127.0.0.1:8765 --session-id demo-session --tts-mode mock
python scripts/aida_demo_runner.py --mode dry-run --tts-mode mock --wav-input clip_a.wav --audio-fixture transcripts.json
```

新しい option を付けなければ、dry-run / mock の出力は Sprint 6 と同じです（比較して確認済み）。

## 割り込みと安全停止

`TtsController` が次の規則で再生を止めます。

- 新しい `decision.reaction` が別の decision のものなら、再生中の発話を cancel します（同じ decision の reaction では止めません）。dry-run / mock の runner では reaction stream がないため、次の decision の発話が前の発話を置き換えるときに cancel を記録します。
- 安全 STOP（WS 切断、timeout、不正 message、server error）では再生中の発話を cancel します。
- `bound=1` latch を観測したら再生中の発話を cancel し、`bound=0` を観測するまで新しい発話を出しません（`tts suppressed`）。
- WS 経路では scenario 終了時の STOP でも再生を止めます。

止まった robot や latch 中の robot の上で AIDA が話し続けないための処理です。

## 未検証の範囲

- XIAO ESP32S3 Sense の実 PDM mic 録音、録音レベル、無線転送（head firmware の mic 転送は未実装）。
- 実際の ASR engine。現状は fixture による Mock ASR だけです。
- 実際の音声合成、operator PC の音声出力、MAX98357A と LF-K2828B112A の増幅・音量。
- 実機 body の `bound=1` と TTS 停止の組み合わせ。確認したのは mock body と mock WS server までです。
