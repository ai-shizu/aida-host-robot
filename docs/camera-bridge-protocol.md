# body → operator PC カメラ映像ブリッジ（ACAM、Sprint 13）

XIAO ESP32S3 Sense 頭部カメラの JPEG フレームを、body ESP32-S3 から operator PC へ UDP で転送するためのフレーム形式と、body 側 packetizer、operator PC 側 receiver の仕様です。

頭部カメラのフレームは Sprint 10 の body ESP-NOW head link（head_link_receiver）で再構成され、CRC32 で検証されます。カメラブリッジはその完成フレームを受け取り、自己記述的な UDP chunk に分けて送ります。operator PC 側は chunk の欠落、順序入れ替わり、重複があってもフレームを再構成し、フレーム全体の CRC32 を確認します。

Sprint 13 では、wire format、Arduino に依存しない C++17 packetizer、host test、host 用の送出 tool、opt-in の ESP32-S3 adapter、Python receiver を実装しました。実機の Wi-Fi 経由の転送と、Wi-Fi STA と ESP-NOW の channel 共存はまだ確認していません。

## 経路

XIAO camera → ESP-NOW（Sprint 10 head link）→ body head_link_receiver → camera bridge packetizer → UDP（ACAM）→ operator PC の aida_camera_receiver

## 転送形式

- UDP で、1 datagram = 1 chunk です。
- 既定の送信先 port は 47020/udp です（頭部音声 47000、ATTS 47010 とは別）。
- 1 chunk の payload は 64〜1400 byte、既定 1200 byte です。既定では datagram は 40 + 1200 + 2 = 1242 byte で、Ethernet MTU より小さくなります。
- 1 フレームの上限は 96 KiB です（head link の再構成上限と同じ）。
- 形式は JPEG のみです。

## chunk 構造

すべて little endian です。ヘッダーは 40 byte 固定で、payload の後ろに CRC16 の trailer を置きます。

| Offset | Size | Field | 値 |
| ---: | ---: | --- | --- |
| 0 | 4 | magic | ASCII ACAM（41 43 41 4D） |
| 4 | 1 | version | 1 |
| 5 | 1 | type | 1 = FRAME_CHUNK |
| 6 | 1 | flags | bit 0 = 先頭 chunk、bit 1 = 末尾 chunk。bit 2〜7 は予約（0） |
| 7 | 1 | format | 1 = JPEG |
| 8 | 2 | frame_id | uint16。頭部カメラの frame id（折り返す） |
| 10 | 2 | chunk_index | uint16。0 から始まる |
| 12 | 2 | chunk_count | uint16。フレームの chunk 数 |
| 14 | 2 | payload_len | uint16。この chunk の payload byte 数 |
| 16 | 4 | chunk_offset | uint32。フレーム先頭からの byte offset |
| 20 | 4 | frame_size | uint32。フレーム全体の byte 数 |
| 24 | 4 | frame_crc32 | uint32。フレーム全体の IEEE CRC32（zlib 互換） |
| 28 | 4 | capture_timestamp_ms | uint32。頭部の撮影時刻、不明なら body 時刻 |
| 32 | 2 | width | uint16。0 = 不明 |
| 34 | 2 | height | uint16。0 = 不明 |
| 36 | 4 | packet_seq | uint32。全フレームを通した datagram 連番（送信失敗時も進むので、欠落は連番の飛びとして見える） |
| 40 | payload_len | payload | フレームの一部 |
| 40 + payload_len | 2 | crc16 | CRC-16/CCITT-FALSE（poly 0x1021、init 0xFFFF）。ヘッダーと payload に対して計算 |

検査値: CRC16 は "123456789" で 0x29B1、CRC32 は "123456789" で 0xCBF43926 です。

受信側は次の datagram を捨て、理由を数えます: too_short、bad_magic、bad_version、bad_type、reserved_bits、length_mismatch（datagram 長が 40 + payload_len + 2 と一致しない）、crc_mismatch、bad_format、bad_geometry（chunk_index / offset / flags の整合が取れない）。

## 実装

| 役割 | ファイル |
| --- | --- |
| C++ packetizer / decoder（Arduino 非依存） | firmware/body/core/camera_bridge_packetizer.{h,cpp} |
| host test | firmware/body/tests/test_camera_bridge_packetizer.cpp |
| host 送出 tool（決定的な mock フレーム、欠落・重複・破損・順序入れ替えの注入） | firmware/body/tools/camera_bridge_emit.cpp |
| ESP32-S3 adapter（opt-in） | firmware/body/esp32/esp32_camera_bridge.{h,cpp}、firmware/body/esp32/camera_bridge_sources.cpp |
| Python receiver / mock sender | scripts/aida_camera_receiver.py |

## ESP32-S3 の opt-in env

PlatformIO env esp32-s3-camera-bridge を追加しました。esp32-s3-head-link を extends し、-DAIDA_BODY_CAMERA_BRIDGE=1 を付けます。default_envs は変えていません。

    pio run --project-dir firmware/body -e esp32-s3-camera-bridge

UDP 送信には body を Wi-Fi station として接続する必要があります。次の値は build 環境（PLATFORMIO_BUILD_FLAGS）から渡し、repository には commit しません。

| build flag | 意味 |
| --- | --- |
| AIDA_BODY_CAMERA_BRIDGE_UDP=1 | Wi-Fi に接続して UDP 送信する |
| AIDA_BODY_CAMERA_WIFI_SSID / AIDA_BODY_CAMERA_WIFI_PASSWORD | Wi-Fi の SSID と password |
| AIDA_BODY_CAMERA_PC_HOST | operator PC の IPv4 address |
| AIDA_BODY_CAMERA_PC_PORT | UDP port（既定 47020） |
| AIDA_BODY_CAMERA_CHUNK_PAYLOAD | 1 datagram の payload byte 数（既定 1200） |
| AIDA_BODY_CAMERA_STATUS_PERIOD_MS | CAMBRIDGE ... の serial 状態行の周期（0 で無効） |

UDP を有効にしない場合も、adapter は完成フレームを取り出して数えますが送信はしません。adapter は HeadLinkReceiver::take_frame() でフレームを取り出すため、同じフレームを読む他の利用者がいない構成でだけ有効にします。

## Python receiver CLI

    python scripts/aida_camera_receiver.py --listen --port 47020 --dump-dir frames/
    python scripts/aida_camera_receiver.py --send-mock --host 127.0.0.1 --frames 5
    python scripts/aida_camera_receiver.py --self-test

- --listen は受信して再構成し、JSON summary（frames_completed、decode_errors、frames_incomplete、frames_crc_failed など）を出します。1 フレーム以上完成すれば exit 0 です。
- --dump-dir を指定すると、完成フレームを JPEG として書き出します。
- --self-test は localhost で mock sender から送り、1 chunk を落とした状態でも残りが再構成されることを確認します。

C++ 側との相互運用は次のように確認できます。

    make -C firmware/body camera-tool
    firmware/body/build/camera_bridge_emit --frames 3 --udp 127.0.0.1:47020

scripts/aida_unified_demo.py は、この C++ tool から localhost へ送った ACAM フレームを receiver で再構成し、元のフレームと byte 単位で一致することを確認します。
