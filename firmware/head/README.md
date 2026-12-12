# AIDA head firmware

BB-8式ヘッド側のファームウェアです。Waveshare ESP32-S3-Touch-LCD-1.28の顔表示ノードと、Seeed XIAO ESP32S3 Senseのカメラノードを1つのPlatformIOプロジェクトでビルドします。本体ESP32のモーター制御とサーバー判断層はこのディレクトリに含めません。

## Architecture

```text
lib/aida_core       ESP32に依存しないwire protocol、camera fragmentation、face model
lib/aida_embedded   ESP-NOW transportとXIAO/Waveshareのpin profile
lib/aida_display    GC9A01A rendererとQMI8658 reader
src/display_node    Waveshare顔表示ノード
src/camera_node     XIAOカメラノード
test/test_protocol  native unit tests
docs/               wire protocol reference
```

`aida_core`はArduinoやESP-IDFに依存しません。wire format、camera chunk再構成、顔の状態遷移をhost上のtestで確認できます。pin assignmentとsensor driver呼び出しは`aida_embedded`と`aida_display`に閉じ込めているので、最終BOMでpinが変わった場合はboard profileと初期化部だけを変更します。

## Build and test

PlatformIO Core 6.2以降を使います。

```sh
python3 -m venv ~/.platformio-venv
~/.platformio-venv/bin/pip install platformio

~/.platformio-venv/bin/pio test -d firmware/head -e native

# embedded buildの前に、下記のESP-NOW keysを設定してください
~/.platformio-venv/bin/pio run -d firmware/head -e waveshare_display
~/.platformio-venv/bin/pio run -d firmware/head -e xiao_camera
```

Flashするときは、ボードを接続してupload portを指定します。

```sh
~/.platformio-venv/bin/pio run -d firmware/head -e waveshare_display -t upload --upload-port /dev/ttyACM0
~/.platformio-venv/bin/pio run -d firmware/head -e xiao_camera -t upload --upload-port /dev/ttyACM1
~/.platformio-venv/bin/pio device monitor -d firmware/head -e waveshare_display --port /dev/ttyACM0
```

Port名は環境に合わせます。

## Hardware bring-up

display、camera、ESP-NOWを1つずつ確認する専用environmentとして`waveshare_display_bringup`と`xiao_camera_bringup`があります。配線・方向・符号は`BRINGUP_RESULT`形式で出ます。手順とキャリブレーションへの写し方は[ハードウェアbring-up手順](../../docs/hardware-bringup-2026-12-09.md)を参照してください。

```sh
pio run -e waveshare_display_bringup -t upload
pio run -e xiao_camera_bringup -t upload
```

## ESP-NOW keys

ESP-NOWのunicast peer encryptionには16 byteのPMKとLMKが必要です。両方のembedded buildで`AIDA_ESP_NOW_PMK`と`AIDA_ESP_NOW_LMK`が必要で、値は32桁のhex文字列です。`firmware/head/secrets.env`はgitignore済みで、commitしないでください。

```sh
cp firmware/head/secrets.env.example firmware/head/secrets.env
openssl rand -hex 16
```

`secrets.env`へ2つの値を設定します。build environmentに同名の環境変数があるときは、環境変数が`secrets.env`より優先されます。body側にも同じPMK/LMKが必要です。broadcast pairing packetは暗号化できないため、実機では`AIDA_BODY_MAC`を固定することを推奨します。

## ESP-NOW pairing and configuration

Defaultでは`AIDA_BODY_MAC`は空です。各head nodeは2秒ごとに`PairingAnnounce`をbroadcastし続けます。これは小さなpacketで、bodyの起動順やpacket lossに対して再発見できるようにするためです。bodyからversion 1のvalid packetが届くと、送信元MACをbody peerとして登録し、以後のheartbeat、telemetry、ack、camera frameを暗号化unicastで送ります。登録後のbody peerは再起動まで上書きしません。body側もheadの`PairingAnnounce`かheartbeatの送信元MACをlatchできます。

Body MACが固定なら、`platformio.ini`の両方のembedded environmentで次のbuild flagを変更します。

```ini
-DAIDA_BODY_MAC=\"24:6f:28:00:00:00\"
```

ESP-NOW channelはdefaultで1です。変えるときは`-DAIDA_ESP_NOW_CHANNEL=<channel>`を両方のembedded environmentに追加します。bodyと全head nodeで同じchannelが必要です。`0xFF:FF:FF:FF:FF:FF`はpairing用broadcast peerで、unicast peerが未登録でもcommand responseとerror reportを届けられるようにしています。

Camera defaultはQVGA JPEG、quality 12、3 fps、chunk data最大200 byteです。起動時は停止し、`CaptureOnce`または10秒上限つきの`Start`でだけ撮影します。`CameraControl` commandでframe size、JPEG quality、frame rate、chunk sizeを変更できます。ESP-NOWはmodem sleepを無効化し、近距離用にdefaultで11 Mbps long preambleを使います。`-DAIDA_ESP_NOW_PHY_RATE=WIFI_PHY_RATE_1M_L`で従来の1 Mbpsに戻せます。chunk送信は1 ms間隔で1 packetずつ進めるstate machineで、capture loopを長時間止めません。body peerが未登録の間はcamera frameを送らず、pairingとheartbeatだけを送ります。

## Face display

顔はneutral、happy、attentive、concerned、sleepyの5状態です。`FaceCommand`はtarget state、intensity、brightness、blink、duration、transition時間を指定します。durationが0以外のときは、期限後に250 msかけてneutralへ戻ります。`MotionCue`はbodyの動作プリミティブに合わせる顔へ写像されます。

- nodとjoyはhappy
- promptはattentive
- denyとretreatはconcerned

RendererはGC9A01AにLovyanGFXを使い、240x240 spriteへ2 pixel styleのcyan faceを描きます。blinkはdeterministicな4.2秒周期です。sleepyは表情だけでなくbacklight brightnessも55%にします。

## Hardware isolation

Waveshare pin profileは`lib/aida_embedded/include/aida_embedded/board_waveshare.h`、XIAO pin profileは`board_xiao.h`です。Waveshare側ではLCD、I2C、battery ADC、SH1.0 expansion pinを定義しています。XIAO側ではOV camera、status LED、内蔵PDM microphoneのGPIO41 data/GPIO42 clockを定義しています。USB serial command`MIC [duration_ms<=500]`は録音ピンの配線確認用にsample数、peak、RMSを返します。音声無線転送はまだありません。

QMI8658 readerは0x6Bと0x6Aをprobeし、±8g、±512 dps、accelerometerとgyroscope有効で初期化します。I2C failureや連続したread failureはdisplay loopを止めません。nodeはheartbeatを`Degraded`にします。

## Unverified on hardware

この実装はcompileとnative testで確認しています。実機では次が未確認です。

- Waveshare generic board設定でのboot、flash mode、PSRAM無効設定の挙動
- GC9A01Aの色反転、描画角度、backlight PWM、sprite描画速度
- QMI8658の実アドレス、軸方向、温度値、battery ADCの較正
- XIAO camera detection、PSRAM frame buffer、JPEG frame size、PDM microphoneの左右slotと実音声レベル
- ESP-NOWの実効throughput、packet loss、body側pairing実装との相互運用
- VGAや高fps設定での無線帯域と遅延

Wire formatの詳細は[docs/wire-protocol.md](docs/wire-protocol.md)を参照してください。
