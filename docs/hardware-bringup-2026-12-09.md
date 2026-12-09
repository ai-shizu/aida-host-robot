# ハードウェア bring-up 手順（2026-12-09）

対象は2輪差速台車+首振りサーボの本体、Waveshare丸LCDヘッド、XIAO ESP32S3 Senseカメラヘッドです。各項目を1つずつ確認し、シリアルに出る `BRINGUP_RESULT` と `BRINGUP_CAL` を記録します。`BRINGUP_RESULT` は配線 (`wiring`)、方向 (`direction`)、符号 (`measured_sign` / `configured_sign`)、対応するキャリブレーションキーを機械可読な1行で出します。

## 安全

1. 初回は球殻を外し、駆動輪を浮かせるか前方へ進めない状態で行う。
2. モーター確認は必ず `MOTOR left` → `MOTOR right` の順に1輪ずつ行う。両輪同時には回さない。
3. 異常時はUSBを抜く。シリアルからは `STOP` でモーター停止とサーボセンター復帰を指示できる。

## 本体 firmware

```sh
cd firmware/body
pio run -e esp32-s3-bringup -t upload --upload-port /dev/ttyACM0
pio device monitor -e esp32-s3-bringup --port /dev/ttyACM0 -b 115200
```

ピンと現在値は `PINS` で確認できます。暫定ピンは `firmware/body/esp32/bringup_config.h` に集約しています。Hard Botの最終配線が確定したら、このファイルのピン、符号、サーボパルス値を更新します。

### 1. モーター+エンコーダ

```text
MOTOR left 0.20 800
MOTOR right 0.20 800
```

見るもの:

- `wiring=ok` ならエンコーダが閾値以上にカウントされ、モーターとエンコーダ配線は通っています。`wiring=fail` ならモーター電源、DRV8833入力、エンコーダA/B、GNDを確認します。
- 実際の車輪が「正方向」へ回ったかを肉眼で記録します。逆なら `kMotorDirectionSign[index]` を反転します。
- `encoder_delta` の符号が `kEncoderDirectionSign[index]` と一致するかを記録します。`direction=mismatch` なら `calibration_value` に出た符号へ更新します。
- 1回転のカウントを実測し、`kEncoderCountsPerOutputRevolution`（初期値1400）を更新します。

補助確認として、車輪を手で正方向へ回しながら次も使えます。

```text
ENCODER left 2000
ENCODER right 2000
```

### 2. IMU

```text
IMU 1500
```

最初は本体を水平に置きます。`BRINGUP_SAMPLE` の `accel_raw_g` と `gyro_peak_dps`、および `BRINGUP_CAL` を記録します。

- `whoami=0x47` と約1000mgの重力が出ればSPI配線は通っています。
- 水平時の重力 dominant axis が `kImuAccelAxisZ`、符号が `kImuAccelSignZ` と一致するか確認します。違えば `BRINGUP_CAL` の値で更新します。
- 前方向・左方向へ傾けて再実行し、`kImuAccelAxisX/Y` と符号を決めます。
- 正ヨーへ回しながら再実行し、gyro peakの軸と符号から `kImuGyroAxisZ` / `kImuGyroSignZ` を決めます。x/yも同様に回します。

### 3. ToF

```text
TOF all
TOF 0
```

- 各センサーで `wiring=ok` かつ `range_status=0` ならI2C配線とアドレス設定は通っています。
- `range_mm` が指や机面へ追従することを確認します。反応しないセンサーだけXSHUT、SDA/SCL、電源を確認します。
- テーブル上距離と縁距離を記録し、`edge_trigger_mm` / `clear_mm` の根拠にします。`front/left/right` のラベルと実取付位置が違えば `kTofLabels` とアドレス順を直します。

### 4. 首振りサーボ

```text
SERVO 0 700
SERVO +25 700
SERVO -25 700
```

- `SERVO 0` で顔の正面中心とずれたパルス量を `kNeckServoZeroOffsetPulseUs` に入れます。
- `+25` が正方向なら `kNeckServoDirectionSign=+1`、逆なら `-1` にします。
- `+25/-25` の実角度から `kNeckServoPulseUsPerDegree` を更新します。初期値は10us/deg、範囲は±60degです。
- サーボには位置フィードバックがないため、firmwareは `wiring=observe` / `direction=observe` を出します。配線と方向は肉眼確認が必須です。

## ヘッド firmware

ESP-NOW鍵を設定してからビルドします。`secrets.env` はcommitしません。

```sh
cp firmware/head/secrets.env.example firmware/head/secrets.env
# PMK/LMKを32桁hexへ設定
cd firmware/head
pio run -e waveshare_display_bringup -t upload --upload-port /dev/ttyACM0
pio run -e xiao_camera_bringup -t upload --upload-port /dev/ttyACM1
pio device monitor -e waveshare_display_bringup --port /dev/ttyACM0 -b 115200
pio device monitor -e xiao_camera_bringup --port /dev/ttyACM1 -b 115200
```

### 5. 丸LCD display

Waveshareノードで実行します。

```text
DISPLAY 3000
```

neutral → happy → concerned の順に顔が変わることを確認します。

- 何も出なければLCD SPI、CS/DC/RST、backlight、電源を確認します。
- 顔が回転していれば `cfg.offset_rotation`、色が反転していれば `cfg.invert`、RGB/BGRが違えば `cfg.rgb_order` を記録して更新します。
- firmwareは描画可否を外部取得できないため `wiring=observe` / `direction=observe` です。

### 6. Camera

XIAOノードで実行します。

```text
CAMERA
```

- `wiring=ok` ならOVカメラ検出とQVGA JPEG captureが成功しています。`sensor_pid`、幅、高さ、JPEG byte数を記録します。
- `init_failed` ならFPCの向き、SCCB/データピン、PSRAM有効化を確認します。`capture_failed` ならXCLK/VSYNC/HREF/PCLKを確認します。
- 画像が上下左右逆なら `vflip_hmirror` の設定候補を記録します。露出が合わなければ `jpeg_quality` と露出設定の根拠にします。

### 7. ESP-NOW

displayノードとcameraノードの両方を起動し、片方ずつ次を実行します。現状のbody制御にはESP-NOW responderがないため、2台のヘッドノード同士で無線リンクを確認します。

```text
ESPNOW 4000
```

- `tx_accepted>0` はESP-NOW送信初期化が通ったこと、`rx_valid>0` はもう1台のvalid packetを受信したことを意味します。`wiring=ok` は無線リンク確認を表し、配線確認ではありません。
- `first_peer` と双方の `own_mac` を記録します。body MACを固定する場合は `AIDA_BODY_MAC`、channelは `AIDA_ESP_NOW_CHANNEL` に入れます。
- `rx_valid=0` なら両ノードのPMK/LMK、channel、USBシリアル選択、アンテナ/距離を確認します。broadcast pairing packet自体は暗号化されませんが、unicast peerには同じPMK/LMKが必要です。

## 記録フォーマット

各試験後に次をメモへ残します。

```text
date, board serial, test, BRINGUP_RESULT line, observed motion/image, adopted calibration key=value
```

特に `kMotorDirectionSign`、`kEncoderDirectionSign`、IMU axis/sign、ToF address/order、サーボzero/direction/us-per-degree、display rotation/invert、camera orientation、ESP-NOW MAC/channelは、後続の制御firmwareへそのまま入れる値です。
