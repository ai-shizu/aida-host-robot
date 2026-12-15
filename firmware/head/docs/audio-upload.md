# XIAO microphone audio upload

This document is the reference for the XIAO camera node's direct Wi-Fi microphone upload. The upload does not use the ESP-NOW head/body wire protocol. ESP-NOW remains the control, telemetry, pairing, and camera frame path.

## Path

```text
XIAO PDM microphone -> XIAO chunker -> Wi-Fi access point -> conversation server
```

The body ESP32 is not on the audio path. It does not need an ESP-NOW audio bridge for this pre-purchase test path.

## Chunk request

The client sends one HTTP POST per audio chunk.

```text
POST {AIDA_AUDIO_SERVER_BASE_URL}/v1/sessions/{AIDA_AUDIO_SESSION_ID}/audio/chunks
Authorization: Bearer <AIDA_AUDIO_OPERATOR_TOKEN>
Content-Type: application/octet-stream
```

| Header | Value |
| --- | --- |
| `X-AIDA-Audio-Stream` | ASCII stream id, 1 to 64 characters |
| `X-AIDA-Audio-Sequence` | uint32 decimal, starts at 0 and increases by 1 per chunk |
| `X-AIDA-Audio-Timestamp-Ms` | uint32 decimal device `millis()` for the first sample |
| `X-AIDA-Audio-Format` | `pcm_s16le` |
| `X-AIDA-Audio-Rate` | `16000` |
| `X-AIDA-Audio-Channels` | `1` |
| `X-AIDA-Audio-Final` | optional `1` on the final partial chunk |

The body is signed little-endian 16-bit mono PCM. A normal chunk is 250 ms, which is 8000 bytes at 16 kHz. Every body has an even byte count and is smaller than 16384 bytes. The client treats any 2xx response as success. Any other result is dropped audio.

## Client behavior

- One stream id has the form `xiao-<mac hex>-<boot millis hex>-<stream start count hex>`.
- The sequence starts at 0 when `AUDIOSTART` succeeds or configured auto-start succeeds.
- The timestamp is derived from the device `millis()` value at the end of each I2S read minus the duration of the returned samples.
- The main loop owns I2S reads and chunk assembly. A separate network task owns Wi-Fi and HTTP.
- The queue holds four chunks, about 1 second of audio and about 32 KiB of payload storage. A full queue drops the new chunk and increments the drop counters.
- POST failure increments the error counters. Capture continues.
- `AUDIOSTOP` sends pending samples shorter than 250 ms as one final partial chunk with `X-AIDA-Audio-Final: 1`. A stop exactly on a chunk boundary sends no empty final chunk. Queued chunks have up to 5 seconds to drain after a stop; chunks still queued after that are counted as dropped. Once the queue is empty, the client disconnects from the audio Wi-Fi network and restores the configured ESP-NOW channel.
- Restarting a stream resets the sequence to 0 and creates a new stream id. A chunk already in flight keeps the stream id it had when it entered the queue.

USB serial commands:

| Command | Behavior |
| --- | --- |
| `AUDIOSTART` | Validate config, install the PDM input, reset sequence, and start capture |
| `AUDIOSTOP` | Send any final partial chunk and stop capture |
| `AUDIOSTATUS` | Print state, stream id, Wi-Fi state, sequence, capture, drop, POST error, and read error counters |

`MIC [duration_ms<=500]` still runs the wiring test when audio streaming is stopped. It returns an error while streaming because both paths use the same PDM input.

## Build-time configuration

Add these values to `firmware/head/secrets.env` or set them in the build environment. Environment variables override `secrets.env`. Do not commit `secrets.env`.

```sh
AIDA_AUDIO_WIFI_SSID=
AIDA_AUDIO_WIFI_PASSWORD=
AIDA_AUDIO_SERVER_BASE_URL=
AIDA_AUDIO_SESSION_ID=
AIDA_AUDIO_OPERATOR_TOKEN=
AIDA_AUDIO_AUTOSTART=0
```

`AIDA_AUDIO_WIFI_PASSWORD` may be empty only for an open network. `AIDA_AUDIO_SERVER_BASE_URL` must use the `http://` scheme; this firmware rejects `https://` because certificate validation is not implemented. Streaming stays stopped when `AIDA_AUDIO_AUTOSTART=0`; use `AUDIOSTART` after boot. When `AIDA_AUDIO_AUTOSTART=1`, the build fails if Wi-Fi SSID, server URL, session id, or operator token is missing or the server URL does not use `http://`. Manual `AUDIOSTART` prints the missing variable names without printing secret values.

## Wi-Fi and ESP-NOW coexistence

ESP-NOW uses `AIDA_ESP_NOW_CHANNEL`, default channel 1. A Wi-Fi station follows the access point channel. If the access point uses another channel, the XIAO radio follows the access point and ESP-NOW traffic with a body node still using channel 1 can degrade or stop. For bench tests, use an access point on channel 1 or align `AIDA_ESP_NOW_CHANNEL` on the body and head nodes with the access point channel. Validate this combination on hardware before relying on simultaneous camera, control, and audio traffic.

## Security

The pre-purchase client accepts only a local `http://` LAN endpoint. HTTP sends the bearer token and audio without encryption. Use it only on a trusted test network. Production deployment needs explicit TLS certificate validation or a trusted network design before audio leaves the device.
