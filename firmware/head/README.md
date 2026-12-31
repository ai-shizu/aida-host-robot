# AIDA head firmware

BB-8式ヘッド側のファームウェアです。2026-12-23の本番頭部は丸型LCDを持たず、Seeed XIAO ESP32S3 Senseだけを搭載します。したがって本番ファームウェアはXIAOカメラノードだけです。Waveshare ESP32-S3-Touch-LCD-1.28用のdisplay nodeは、旧頭部案の参照実装として残していますが、本番頭部では使いません。

## Architecture

```text
lib/aida_core       ESP32に依存しないwire protocol、camera fragmentation、face model、camera×ToF fusion math
lib/aida_embedded   ESP-NOW transportとXIAO/Waveshareのpin profile
lib/aida_display    旧頭部案のGC9A01A rendererとQMI8658 reader
src/camera_node     本番XIAOカメラ/マイクノード
src/display_node    旧Waveshare顔表示ノード。本番では不使用
test/test_protocol  native unit tests
test/test_head_audio  頭部音声フレーム encoder と streaming 状態機械の host unit tests
test/test_fusion     camera×ToF fusion math と fusion wire payload の host unit tests
tools/              host 用 UDP emitter（Python decoder との相互運用 test 用）
docs/               wire protocol reference
```

`aida_core`はArduinoやESP-IDFに依存しません。wire formatとcamera chunk再構成をhost上のtestで確認できます。pin assignmentとsensor driver呼び出しは`aida_embedded`と`aida_display`に閉じ込めています。

丸型LCDを外した本番頭部では、顔表示、QMI8658による頭部IMU、Waveshare内蔵分圧による電池電圧計測を使えません。`FaceCommand`と`MotionCue`はwire protocol v1との互換性のため残っていますが、XIAOカメラノードはunsupported acknowledgementを返します。対話反応は本体の動きと音声で返します。

## Build and test

PlatformIO Core 6.2以降を使います。

```sh
python3 -m venv ~/.platformio-venv
~/.platformio-venv/bin/pip install platformio

~/.platformio-venv/bin/pio test -d firmware/head -e native

# embedded buildの前に、下記のESP-NOW keysを設定してください
~/.platformio-venv/bin/pio run -d firmware/head -e xiao_camera
```

Flashするときは、XIAOを接続してupload portを指定します。

```sh
~/.platformio-venv/bin/pio run -d firmware/head -e xiao_camera -t upload --upload-port /dev/ttyACM0
~/.platformio-venv/bin/pio device monitor -d firmware/head -e xiao_camera --port /dev/ttyACM0
```

Port名は環境に合わせます。

旧Waveshare display nodeを検証するときだけ、`waveshare_display`と`waveshare_display_bringup`を使います。これらは本番頭部のbuild手順ではありません。

## Hardware bring-up

本番頭部では`xiao_camera_bringup`を使います。配線・方向・符号は`BRINGUP_RESULT`形式で出ます。手順とキャリブレーションへの写し方は[ハードウェアbring-up手順](../../docs/hardware-bringup-2026-12-09.md)を参照してください。

```sh
pio run -e xiao_camera_bringup -t upload
```

## ESP-NOW keys

ESP-NOWのunicast peer encryptionには16 byteのPMKとLMKが必要です。embedded buildで`AIDA_ESP_NOW_PMK`と`AIDA_ESP_NOW_LMK`が必要で、値は32桁のhex文字列です。`firmware/head/secrets.env`はgitignore済みで、commitしないでください。

```sh
cp firmware/head/secrets.env.example firmware/head/secrets.env
openssl rand -hex 16
```

`secrets.env`へ2つの値を設定します。build environmentに同名の環境変数があるときは、環境変数が`secrets.env`より優先されます。body側にも同じPMK/LMKが必要です。broadcast pairing packetは暗号化できないため、実機では`AIDA_BODY_MAC`を固定することを推奨します。

## ESP-NOW pairing and configuration

Defaultでは`AIDA_BODY_MAC`は空です。head nodeは2秒ごとに`PairingAnnounce`をbroadcastし続けます。これは小さなpacketで、bodyの起動順やpacket lossに対して再発見できるようにするためです。bodyからversion 1のvalid packetが届くと、送信元MACをbody peerとして登録し、以後のheartbeat、ack、camera frameを暗号化unicastで送ります。登録後のbody peerは再起動まで上書きしません。body側もheadの`PairingAnnounce`かheartbeatの送信元MACをlatchできます。

Body MACが固定なら、`platformio.ini`のembedded environmentで次のbuild flagを変更します。

```ini
-DAIDA_BODY_MAC=\"24:6f:28:00:00:00\"
```

ESP-NOW channelはdefaultで1です。変えるときは`-DAIDA_ESP_NOW_CHANNEL=<channel>`をembedded environmentに追加します。bodyとhead nodeで同じchannelが必要です。`0xFF:FF:FF:FF:FF:FF`はpairing用broadcast peerで、unicast peerが未登録でもcommand responseとerror reportを届けられるようにしています。

Camera defaultはQVGA JPEG、quality 12、3 fps、chunk data最大200 byteです。起動時はstreaming停止で、`Start`は10秒で自動停止します。通常経路は`CaptureOnce`です。`CameraControl` commandでframe size、JPEG quality、frame rate、chunk sizeを変更できます。ESP-NOWはmodem sleepを無効化し、近距離用にdefaultで11 Mbps long preambleを使います。`-DAIDA_ESP_NOW_PHY_RATE=WIFI_PHY_RATE_1M_L`で従来の1 Mbpsに戻せます。chunk送信は1 ms間隔で1 packetずつ進めるstate machineで、capture loopを長時間止めません。body peerが未登録の間はcamera frameを送らず、pairingとheartbeatだけを送ります。

## Production function and limits

XIAOカメラノードはcamera capture、PDMマイク搭載ハードウェア、ESP-NOW heartbeatを担当します。マイク音声の無線転送は、opt-in の `xiao_camera_audio` environment で実装しています（既定の `xiao_camera` には入りません）。詳細は[頭部音声フレーム形式](../../docs/head-audio-protocol.md)を参照してください。カメラ連続配信は300mAh頭部バッテリーの連続放電上限を超える可能性があるため、要求時撮影または短時間配信に制限します。

VL53L5CX multi-zone ToFはXIAO D4とD5（GPIO5とGPIO6）を使います。busはArduino `Wire1`で、default I2C addressは`0x29`です。camera SCCB（GPIO40とGPIO39）とは別busです。DTP502035 300mAh batteryには300mAの連続放電上限があります。`lib/aida_core/include/aida/power_schedule.h`の`PowerPeakArbiter`はcamera capture windowとToF ranging windowの同時開始を拒否し、切替え時にminimum 20msのguard gapを要求します。開始できないrequestはqueueせず`kDeferred`として返します。VL53L5CX driver自体はまだ導入していません。v6.1の取り付け位置・rollを反映したcamera×ToF fusion math、obstacle/table-edge summary、fusion target wire payloadは`lib/aida_core`にあり、host testできます。顔検出とVL53L5CX実測入力の接続は未実装です。仕様は[fusion仕様](../../docs/head-camera-tof-fusion.md)を参照してください。

XIAOにはWaveshare丸LCD基板が持っていた電池分圧がありません。現在のheartbeatの`battery_mv=0`は計測故障ではなく、電圧計測回路がないことを示します。頭部IMUもないため、頭部姿勢は本体側のサーボ指令と外部観測から扱います。

## Hardware isolation

XIAO pin profileは`lib/aida_embedded/include/aida_embedded/board_xiao.h`です。OV camera、status LED、PDM microphone、VL53L5CX I2Cを定義しています。Waveshare pin profileと`lib/aida_display`は旧頭部案の参照実装です。

## Unverified on hardware

この実装はcompileとnative testで確認しています。実機では次が未確認です。

- XIAO camera detection、PSRAM frame buffer、JPEG frame size
- ESP-NOWの実効throughput、packet loss、body側pairing実装との相互運用
- VGAや高fps設定での無線帯域と遅延
- 要求時撮影に制限した場合の頭部バッテリー電圧低下、brownout、発熱
- VL53L5CXのWire1接続、ranging current peak、camera captureとのpower arbitration

Wire formatの詳細は[docs/wire-protocol.md](docs/wire-protocol.md)を参照してください。
