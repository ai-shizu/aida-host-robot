# 本体 Wi-Fi 制御ブリッジ

Sprint 14 の本体 Wi-Fi 制御ブリッジは、operator PC から本体 ESP32-S3 へ UDP で bench コマンドを送る経路です。USB serial は机上 bring-up 用として残し、コマンド解釈と応答文は両方の経路で共有します。球殻を閉じた 2027-01-18 デモでは Wi-Fi 経路を使います。

実機の Wi-Fi リンクは未確認です。確認済みの範囲は host test、localhost UDP、PlatformIO compile です。

## 使い分け

| 用途 | transport | コマンド例 |
| --- | --- | --- |
| 机上 bring-up、配線確認、bench | USB serial | `python scripts/body_serial_bridge.py --input decisions.jsonl --port /dev/ttyACM0` |
| 球殻を閉じた本番デモ | Wi-Fi UDP | `python scripts/body_serial_bridge.py --input decisions.jsonl --transport udp --body-host <body-ip> --body-port 47030` |

UDP を選んでも USB serial の監視出力は残ります。周期 telemetry は USB serial にだけ出ます。UDP では `STATUS` などへ応答するときだけ行を返します。

## データグラム形式

1 個の UDP データグラムには 1 行のコマンドを入れます。形式は次の通りです。

```text
[#<seq> ][@<token> ]<command line>
```

例:

```text
#42 @replace-with-token STATUS
#43 @replace-with-token VEL 0.200 0.000
```

- `#<seq>` は任意です。0 から 4294967295 までの 10 進数です。PC 側 `UdpBodyTransport` は毎回付けます。
- `@<token>` は本体に token が設定されているとき必須です。空白を含められません。
- `<command line>` は USB serial と同じ `VEL`、`ACTION`、`SERVO`、`STOP`、`ESTOP`、`RESET`、`STATUS` です。
- データグラムの上限は 192 byte です。超過分は応答なしで捨てます。
- 改行、NUL、ASCII 以外の byte、空行は malformed です。応答は `error malformed datagram` です。
- token 不備または不一致の応答は `error unauthorized` です。本体はコマンドを実行せず、拒否数を数えます。token 自体は応答へ出しません。

応答は送信元の IP アドレスとポートへ返します。要求に `#<seq>` があった場合、各行へ `#<seq> ` を付けます。1 個の応答データグラムに複数行を入れることがあります。

```text
#42 time_ms=12345 state=ready ... tof_en=0 bound=0 ... servo_ready=1 ...
#43 ok vel
```

## 認証と運用上の限界

token は平文 UDP に乗る共有秘密です。暗号化ではありません。デモ会場の分離した Wi-Fi ネットワークで使い、token は `AIDA_BODY_WIFI_CONTROL_TOKEN` build flag と PC 側環境変数 `AIDA_BODY_CONTROL_TOKEN` にだけ置きます。git へ入れないでください。

token が一致した datagram だけが watchdog を更新します。間違った token、malformed な datagram、第三者からの datagram は通信維持に使えません。

## link watchdog と停止動作

本体は最後に受理した datagram の時刻を追跡します。既定では 1500 ms 間、受理がないと link loss です。Wi-Fi association が切れた場合も link loss です。link loss を検出したとき、本体は 1 回だけ次を実行します。

1. `controller.stopMotion()` で動作プリミティブを止める。
2. `setVelocityCommand({})` で manual velocity を消す。
3. `manual_velocity_active` を false にする。

link loss の後は、新しい有効な datagram が session を再開します。動きは自動再開しません。`VEL` で動かすには operator PC が再度 `VEL` を送る必要があります。`STOP` と `ESTOP` は link loss 前後の状態に関係なく、有効な datagram として届けば常に受理します。token が違う datagram は `STOP` と `ESTOP` でも実行しません。

`VEL` には UDP 経由でも USB serial と同じ 1 秒 deadman があります。PC 側 `UdpBodyTransport` は既定 300 ms ごとに `STATUS` を送り、link watchdog が健康な通信中に発火しないようにします。`STATUS` は `VEL` deadman を更新しません。`VEL` の継続には従来どおり `VEL` の再送が必要です。

## 無線で禁止するコマンド

`YAWBENCH` と `WHEELBENCH` は床置き bench 用です。球殻内や無線運用での誤送信を避けるため、UDP 経路では常に `error bench commands disabled on wifi` を返し、実行しません。USB serial では従来どおり使えます。

## PlatformIO 環境と設定

既定の制御用 env は `esp32-s3-wifi-control` です。`esp32-s3-devkitc-1-diff-notof` を継承し、production 1/18 構成の differential2、no-ToF を使います。

| build flag | 意味 | 既定 |
| --- | --- | --- |
| `AIDA_BODY_WIFI_CONTROL` | UDP 制御を有効化 | env では `1` |
| `AIDA_BODY_WIFI_SSID` | Wi-Fi SSID。build 環境だけで渡す | なし |
| `AIDA_BODY_WIFI_PASSWORD` | Wi-Fi password。build 環境だけで渡す | なし |
| `AIDA_BODY_WIFI_CONTROL_PORT` | 受信 UDP port | `47030` |
| `AIDA_BODY_WIFI_CONTROL_TOKEN` | 任意の共有 token | なし |
| `AIDA_BODY_WIFI_LINK_TIMEOUT_MS` | link watchdog | `1500` |

`firmware/body/secrets.env.example` を `firmware/body/secrets.env` へコピーし、placeholder を実値へ置き換えます。`secrets.env` は gitignore 済みです。値に空白、quote、backslash を含めないでください。

```sh
cd firmware/body
set -a
. ./secrets.env
set +a
export PLATFORMIO_BUILD_FLAGS="-DAIDA_BODY_WIFI_SSID=\"$AIDA_BODY_WIFI_SSID\" -DAIDA_BODY_WIFI_PASSWORD=\"$AIDA_BODY_WIFI_PASSWORD\" -DAIDA_BODY_WIFI_CONTROL_TOKEN=\"$AIDA_BODY_WIFI_CONTROL_TOKEN\""
pio run -e esp32-s3-wifi-control -t upload
```

token を使わない bench ネットワークでは、`AIDA_BODY_WIFI_CONTROL_TOKEN` の項を外します。本番デモでは token を推奨します。

## TTS、camera、head link との共存

`esp32-s3-wireless-demo` は次を 1 つの firmware に入れる coexistence compile env です。

- UDP 制御受信 47030
- TTS audio UDP 受信 47010
- camera frame UDP 送信先 47020
- head link ESP-NOW

optional adapter は `esp32_wifi_station.h` の one-shot Wi-Fi STA starter を共有し、setup 中に `WiFi.begin()` を繰り返しません。TTS と camera が `AIDA_BODY_WIFI_SSID` / `AIDA_BODY_WIFI_PASSWORD` を使えるように fallback もあります。

```sh
cd firmware/body
set -a
. ./secrets.env
set +a
export PLATFORMIO_BUILD_FLAGS="-DAIDA_BODY_WIFI_SSID=\"$AIDA_BODY_WIFI_SSID\" -DAIDA_BODY_WIFI_PASSWORD=\"$AIDA_BODY_WIFI_PASSWORD\" -DAIDA_BODY_WIFI_CONTROL_TOKEN=\"$AIDA_BODY_WIFI_CONTROL_TOKEN\" -DAIDA_BODY_CAMERA_PC_HOST=\"$AIDA_BODY_CAMERA_PC_HOST\""
pio run -e esp32-s3-wireless-demo -t upload
```

ESP-NOW は固定 channel を使います。本体が infrastructure Wi-Fi の AP へ join すると、radio は AP の channel へ移ります。head link の ESP-NOW peer が同じ channel にいない場合、head link が落ちる可能性があります。この共存は compile 済みですが、実機未確認です。AP channel を ESP-NOW channel に固定するか、実機で throughput と packet loss を測ってから採用してください。

## operator PC 側

`UdpBodyTransport` は `write(bytes)`、`read(n)`、`in_waiting`、`close()` を持つ pyserial 互換の小さな interface です。内部では sequence 番号、300 ms keepalive、受信 buffer、link state、idempotent query の timeout/retry を持ちます。token は環境変数 `AIDA_BODY_CONTROL_TOKEN` から読み、ログへ出しません。

単発コマンド:

```sh
export AIDA_BODY_CONTROL_TOKEN=<token>
python scripts/body_udp_transport.py --body-host <body-ip> --body-port 47030 STATUS
python scripts/body_udp_transport.py --body-host <body-ip> --body-port 47030 STOP
```

runner:

```sh
python scripts/aida_demo_runner.py --mode live --transport udp \
  --body-host <body-ip> --body-port 47030 --scenario scripts/demo/first_meeting_scenario.json
```

preflight:

```sh
python scripts/aida_preflight.py --mode live --transport udp \
  --body-host <body-ip> --body-port 47030
```

preflight は UDP で `STATUS` を送り、`tof_en=0`、`servo_ready=1`、`bound=0` を確認します。timeout、応答欠落、値不一致は `FAIL` です。

## offline 検証

Python mock body:

```sh
python scripts/aida_mock_udp_body.py --host 127.0.0.1 --port 47030
```

C++ emulator は firmware と同じ framing/auth/watchdog core を使います。

```sh
make -C firmware/body wifi-control-tool
./firmware/body/build/wifi_control_body_emu --host 127.0.0.1 --port 47030
```

host test と Python test は Sprint 14 セクションの `docs/dev-progress.md` に記録します。

## 実機未確認

- 実 AP への接続、RSSI、UDP 往復遅延、packet loss、球殻内アンテナ影響。
- infrastructure Wi-Fi と ESP-NOW head link の channel 共存。
- token 有り firmware を実機へ書いた場合の起動時間と reconnect 時間。
- link loss での実車輪停止距離。
- TTS、camera、制御を同時に流した場合の CPU 負荷と UDP drop。
