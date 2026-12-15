# AIDA本体 ESP32制御ファームウェア

BB-8式球体駆動の本体側制御です。対象はESP32-S3-DevKitC-1、N20エンコーダ付きギアモーター、DRV8833、6軸IMU、VL53L4CD ToF×3です。駆動レイアウトはビルド時に選択でき、現行プロトタイプのクロス型4輪(`cross4`)と、量産候補の2輪差動台車(`differential2`、PR #34形状: 32mm車輪・50mmトレッド)を同じ制御コアでビルドできます。BB-8再現を最優先に、静かで短い身体動作と転がり安定化の制御コアを実装します。現状のコマンド入力はUSBシリアルのbench interfaceで、サーバー判断層や頭部ファームウェアとの無線統合はまだ含まれていません。

## 構成

制御アルゴリズムはArduino依存を持たないC++17コア(`core/`)に置き、ESP32、モータードライバ、エンコーダ、IMU、ToFへの依存は`BoardHal`実装(`esp32/`)へ閉じ込めています。BOMやピン配置が変わっても制御アルゴリズムは書き換えません。

```text
MotionCommand / manual velocity
        │
MotionPrimitiveSequencer ── nod / deny / joy / prompt / retreat / approach / hold / turn_to
        │
acceleration-limited reference ── x/y position+velocity reference
        │
Decoupled LQR ── simulationと同じ state order / gain / sign / torque saturation
        │
torque-to-velocity actuator map ── 速度制御カスケード用の補正速度
        │
DriveKinematics ── cross4: x/y輪対、differential2: 左右輪の目標角速度(横移動は配分しない)
        │
WheelVelocityController×4 ── feedforward+PI、量子化を抑えたencoder速度filter、slew制限、75%初期PWM上限
        │
BoardHal ── ESP32 PWM / encoder / IMU / ToF
```

安全系はこの順で優先します。

1. IMUまたはエンコーダ喪失が続いた場合は`FaultStopped`でduty 0+brake
2. ToF縁検知中はサーバー・プリミティブ・手動速度をすべて無視して減速停止し、コマンドが一度ゼロになるまで再開をラッチで抑止する
3. IMU加速度とエンコーダ加速度の残差が大きい滑り状態ではトルクと加速度上限を下げる
4. 通常の速度コマンドと動作プリミティブ

ToFセンサー値が無効な場合も縁検知として扱います。テーブル上で停止した初号機が、配線不良のまま走り出すことを防ぐためです。縁をいったん検知すると、センサーが安全側へ戻っても前進コマンドが残っている限り再開しません。高水準コマンドをゼロへ戻した状態が0.3秒続いた時だけラッチを解除するため、縁の手前で停止→再加速を繰り返す振動を防げます。

## LQRシミュレーションとの整合

`scripts/sync_body_control_constants.py`が`simulation/model.py`と`simulation/controller.py`から`core/control_constants.h`を生成します。手で編集しないでください。現在のゲインは150mm球・鉛バラスト込み0.637kg内部質量のPython連続時間LQRと同じく、状態`[position, velocity, tilt, tilt_rate]`に対する`[5.47722558, 2.37486647, 1.60605841, 0.149755328]`です。トルク上限も30mN·mで一致しています。


起動直後の磁気ヘッド保持のため、BodyControllerにはhead retention modeがあります。既定では最初10秒は入力を止めてトルク権限を10秒かけて0からランプし、平面加速度0.002m/s²・速度0.01m/s・等価トルク上限0.5mN·mへ抑えます。位置/速度LQRゲインは0、傾き/傾き速度ゲインは5%へ落とし、静止時と起動時には傾き比例の低速センタリング速度を加えます。起動後は3秒かけてLQRゲインを全量へ戻し、走行上限は加速度0.06m/s²・速度0.055m/s・等価トルク5mN·mへ解放します。この走行上限はPR #33のhead-safe 3秒参照（最大約0.072m/s²）より保守側です。x軸センタリングはx移動中にも使い、純粋なy移動では切ります。参照加速度と速度は平面ノルムで制限します。これらは磁力とPTFE摩擦の実測前の保守値で、`esp32/board_config.h`の`kHeadRetention*`定数として12/21実測後に調整できます。時間や上限を0にすると対応する制限を無効化できます。2026-12-04の3Dシミュレーションでは入力停止2秒ではy/斜め移動で剥離したため、10秒を既定にしています。鉛バラストなしの軽いchassisでは制御だけでは保持できません。

実機には電流センサーがないため、LQRトルクを直接電流制御へ渡せません。そのため速度制御カスケードへ変換します。`kTranslationalInputCoefficient`と`actuator_time_constant_s`からトルク要求を補正速度へ換算し、4輪速度PIが追従します。この時間定数、実効トルク、摩擦、車輪滑りは12月の実測で同定して更新する必要があります。符号だけはシミュレーションと合わせ、前進方向の球殻トルクに対して内部機体が前向きへ傾くモデルを前提にしています。

## 動作プリミティブ

| action | 本体動作 |
| --- | --- |
| `nod` | 前後方向の正弦速度2周期。正味変位はほぼ0 |
| `deny` | 左右方向の正弦速度2周期。正味変位はほぼ0 |
| `joy` | 小刻みな前後往復へ高調波を重畳。正味変位はほぼ0 |
| `prompt` | 相手側へ滑らかに加速・減速する短い乗り出し |
| `retreat` | 顔の向き維持コマンドを壊さず、後ろへ滑らかに退避 |

`approach`と`hold`もサーバー契約との互換のために入っています。`turn_to`はコマンドを受け付けますが、クロス駆動のyaw結合は未実測なので`yaw_rate_to_wheel_delta`既定値は0です。実機で車輪配置の回転効果を測り、`esp32/board_config.h`の`kYawRateToWheelDelta`へ入れてから有効化してください。頭部の向き保持や表情制御は頭部ファーム側の責務です。

## ビルドとホスト検証

制御コアは実機なしで検証できます。ホスト検証にはmakeとC++17対応g++、生成定数checkにはPythonのnumpy/scipyが必要です。numpy/scipyが未導入の場合は`python3 -m pip install numpy scipy`で入れられます。network parserのhost testではArduinoJson headerも使うため、最初に`python3 -m platformio pkg install --project-dir . --environment esp32-s3-devkitc-1-diff`を`firmware/body`で実行します。

```sh
cd firmware/body
make test
make check-generated
```

`make test`は、g++で`-Wall -Wextra -Werror -pedantic`付きビルドし、LQRゲイン/飽和、クロス駆動配分、IMU重力分離、ToFヒステリシス、無効ToF fail-safe、滑り検知、プリミティブ正味変位、速度PI飽和、エンコーダ換算、統合制御、fault stop、HAL配線、設定反映、音声stream/contract parserのtest caseを実行します。CIでは`make test-sanitized`によるAddressSanitizer/UndefinedBehaviorSanitizer付き実行も行います。

ESP32向けビルドはPlatformIOを使います。CIでも同じ`esp32-s3-devkitc-1`環境をコンパイルします。

```sh
cd firmware/body
pio run                                  # cross4 (現行プロトタイプ)
pio run -e esp32-s3-devkitc-1-diff       # differential2 (量産候補2輪台車)
pio run -t upload
pio device monitor -b 115200
```

`differential2`では車輪スロット0/1が左(+y)/右(-y)輪で、スロット2/3のモーター・エンコーダは初期化も駆動もしません。固定輪なので横方向(y)速度は配分できず、x前後進とyawだけを制御します。横へ動かす高水準振る舞いが必要な場合は、yawしてから前進する系列を上位層で組み立ててください。2輪ビルドでもテレメトリABIは4スロット固定で、未実装スロットは常に0です。

USBシリアルのbenchコマンドは次の通りです。`VEL`の速度は-1〜1正規化、`YAWBENCH`と`WHEELBENCH`の速度はwheel rad/sです。ToF安全停止とfault stopはコマンドより優先されます。`VEL`はdeadman扱いで、1秒以内に同じ速度コマンドを再送しない限り自動停止します。エンコーダstallでfault stopした場合は、点検後の`RESET`でのみ明示リセットできます。`STOP`は走行を止め、`ESTOP`は車輪指令とモーターdutyをゼロへ落として`RESET`まで新しい走行コマンドを無効化します。どちらもstall latchは解除しません。

```text
VEL <x> <y>
ACTION <nod|deny|joy|prompt|retreat|approach|hold|turn_to> [intensity] [duration_ms]
YAWBENCH <wheel_delta_rad_s> <duration_ms>
WHEELBENCH <wheel_index> <speed_rad_s> <duration_ms>
STOP
ESTOP
RESET
STATUS
```

状態テレメトリは100ms周期で出ます。`target_w`は4輪の目標速度、`meas_w`はエンコーダ由来の実測速度です。run log用に、高水準コマンド`cmd_v`/`cmd_yaw`、生IMU`imu_a`/`imu_g`、生ToF距離`tof_mm`、head retention状態`hr`（startup、centering、torque scale、torque limit[mN m]、加速度上限、速度上限）も同じ行へ出します。`scripts/parse_body_telemetry.py`がserial logをflat CSVへ変換し、`scripts/replay_run_log.py`がそのlogをmerged 3D simulatorへ再生して実機/シミュレーションの速度・傾き・車輪速度・頭部横ずれのdivergence reportを出します。`YAWBENCH`はhead retention startup終了後だけ使える差速車輪probeで、x/y両方の輪対へ `{+delta,-delta}` を指定時間だけ出します。yaw制御完成コマンドではなく、車輪速度差が実際にどれだけ機体yawへ結合するかを測るbenchコマンドです。`WHEELBENCH`もhead retention startup終了後だけ使え、指定した1輪だけを速度制御で指定時間回し、他輪は0へ保ちます。wheel indexは0=x-positive、1=x-negative、2=y-positive、3=y-negativeです。速度は`max_wheel_bench_speed_rad_s`の既定5rad/sへclampされます。初回配線では、まず`WHEELBENCH 0 0.8 500`のように低速・短時間で1輪ずつ試し、車輪の回転符号、`meas_w`の符号、エンコーダ配線を確認してください。benchは`STOP`、縁検知、またはsensor faultで終了し、fault回復後に自動再開しません。

```sh
python3 scripts/parse_body_telemetry.py body-serial.log body.csv
python3 scripts/replay_run_log.py body.csv --output-json replay-report.json --timeseries-csv replay-series.csv
# CUDA/MJXが入っているhostでは --gpu を足す
```

## 2輪台車+首振りサーボ bring-up

Hard Botの現在構成は2輪差速台車と首振りサーボです。上記の制御コアはクロス型4輪の実装を残していますが、初回配線確認は専用の`esp32-s3-bringup`環境を使います。モーター左右、エンコーダ、IMU、ToF、首振りサーボを1つずつ確認し、配線・方向・符号を`BRINGUP_RESULT`形式で出します。手順とキャリブレーションへの写し方は[ハードウェアbring-up手順](../../docs/hardware-bringup-2026-12-09.md)を参照してください。

```sh
cd firmware/body
pio run -e esp32-s3-bringup -t upload
pio device monitor -e esp32-s3-bringup -b 115200
```

## ピンと調整箇所

ピン割り当ては`esp32/board_config.h`に集約します。`esp32-s3-devkitc-1-diff`は本番2輪配線、`esp32-s3-devkitc-1`はcross4 prototype配線です。IMUだけは2系統でpin競合が違うため、drive layout macroで切り替えます。

本番2輪配線:

- DRV8833 IN1/IN2: 左GPIO4/5、右GPIO6/7
- エンコーダA/B: 左GPIO8/9、右GPIO10/11
- HS-5065MG servo signal: GPIO12
- MAX98357A I2S: BCLK GPIO13、LRC GPIO14、DIN GPIO15
- ICM-42688 SPI: SCK GPIO16、MOSI GPIO18、MISO GPIO21、CS GPIO2、INT GPIO39
- DRV8833 nFAULT: GPIO17、10kΩ pull-up
- pack voltage ADC: GPIO1、100kΩ/33kΩ divider
- VL53L4CD I2C: SDA GPIO47、SCL GPIO48、XSHUT GPIO40〜42。アドレスは0x30〜0x32へ順に振り替える
- motor PWM: 25kHz、10bit、duty上限75%

cross4 prototypeではM3/M4にGPIO15〜18とencoder GPIO12〜14/21を使うため、IMUは旧prototype harnessのSCK GPIO35、MISO GPIO37、MOSI GPIO36、CS GPIO38、INT GPIO39のままです。`esp32-s3-bringup`は本番2輪配線で、servo GPIO12とIMU GPIO16/18/21/2/39を使います。

本番2輪buildではUSB serial command`SERVO <angle_deg>`で首振りサーボ、`TONE <freq_hz> <duration_ms>`でMAX98357Aの単音出力を確認できます。nFAULT lowとpack voltage 6.4V以下はemergency stopへ入り、6.8V以下はwarningを出します。

音声再生はmono PCM signed 16-bit little-endian・16000Hz・最大20秒(320000 frames / 640000 bytes)・gain 0.0〜1.0を対象にします。complete streamのframe/chunk/CRC32検証が通ってから再生queueへ入れ、monoをstereoへ複製してgainを掛け、96 frameずつtimeout 0でI2Sへ書きます。partial write分だけcoreの再生位置を進めるため、DMA fullでもsamplesを取りこぼしません。

- `esp32-s3-devkitc-1-diff`と`esp32-s3-bringup`はN8R8向けに`board_build.arduino.memory_type = qio_opi`を設定し、640000 bytesのspeech bufferをoctal PSRAMから確保する
- speech bufferを確保できない場合はI2Sと単音確認だけを残し、speech streamは`storage`エラーで拒否する
- 有効な新規`audio.start`は再生中のstreamを直ちに置き換える。後続chunkやCRCが不正なら新規streamはerrorになり、旧streamは再開しない
- 単音は配線確認用でspeechより低優先。stream受信・queue・再生中は新規toneを拒否し、検証済みspeechがqueueされた時点で再生中のtoneを止める

network受信は本番2輪buildで動きます。bodyは`wss://<AIDA_SERVER_HOST>:<AIDA_SERVER_PORT>/v1/body/<AIDA_BODY_SESSION_ID>`へ`AIDA_SERVER_CA_CERT`でserver certificate chainとhostnameを検証しながらBearer token付きで接続します。`pcm_s16le`の`audio.start`、順序どおりのbinary PCM chunk、`audio.end`を受け付け、検証完了時は`audio.accepted`、再生完了時は`audio.completed`、validation/CRC/storage失敗時は`audio.error`を返します。`audio.error`は有効な`audio_id`を特定できる場合だけ返します。WebSocket接続・再接続は専用taskへ隔離し、motor control loop側は1回のserviceで最大1件の受信eventだけを処理します。

- 設定は`esp32/local_config.example.h`を`esp32/local_config.h`へコピーして編集する。`local_config.h`はgit無視対象。Wi-Fi SSID、server hostname、session id、token、CA certificate、trusted NTP serverのどれかが空ならnetworkだけ無効のまま残りのfirmwareは動く。server hostがIPv4 literalでもnetworkだけ無効になる。tokenはfirmware imageに残るが、送信はTLS内だけ
- local/dummy環境ではlocal CAとそのCAで署名したserver certificateを使う。CA:TRUEでないordinary self-signed leafは`AIDA_SERVER_CA_CERT`にしない
- `AIDA_SERVER_HOST`はIPv4 literalではなくDNSまたはmDNS hostnameを使い、server certificateにはそのhostnameと完全一致するDNS SANを持たせる。SANがないcertificateではCN fallbackが使える場合がある。現行のArduino/ESP32 mbedTLSはSANの`dNSName`だけを照合し、IP SANを検証しないため
- serverはuvicorn TLSで直接公開するか、TLS終端reverse proxy経由で公開できる
- `AIDA_TRUSTED_NTP_SERVER`にはoperatorが管理するNTP serverを指定する。bodyはその時計同期が取れるまでWebSocket接続を始めず、TLS handshake完了後かつBearer token送信前にserverが提示したcertificate chainの`notBefore`/`notAfter`をtrusted UTCと照合する。CA chainとDNS hostname検証は引き続きmbedTLS側で必須。時計未同期、期限外、またはcertificate parse失敗では接続を閉じる
- Wi-FiとWebSocketは指数backoffで再接続する。平文wsや証明書検証なしのfallbackはない
- body/head ESP-NOWは既定channel 1なので、robot APもchannel 1を使う。別channelにする場合はESP-NOW channelを全体で一致させる
- 切断時は未完streamを破棄する。fragmented WebSocket messageと2048 bytesを超えるbinary chunkはmalformedとして扱う

## 実機初回持込み項目

測定値の置き場所とCSV templateは[measurements/README.md](../../measurements/README.md)、ヨー固有の詳細手順は[ヨー実測ブリングアップ手順](../../docs/yaw-bringup-measurements-2026-12-05.md)を使います。


1. モーター1個ずつ正転方向を確認し、`direction_sign`を決める
2. エンコーダ1revあたりカウントを実測し、仕様上の1400counts/revとの差を記録する。低速時の量子化が大きい場合は`velocity_filter_time_s`を実測応答と一緒に調整する
3. IMUをx前・y左・z上へ変換し、静止時のroll/pitchが0近傍になることを確認する。シミュレーションの+x前方傾きは内部重心が前方へ出る座標なので、姿勢推定のpitch/rollとはx符号が逆になる既定値(`x_tilt_sign=-1`)を変えない。MG12EのC1/C2出力回路が未確定なので、プルアップ要不要も実測で確認する
4. ToFのテーブル上距離と縁距離を測り、`edge_trigger_mm`/`clear_mm`を決める。ESP32-S3のPCNTユニットは4基なので、他のPCNT利用を足さない
5. 0.05m/s、0.1m/s、0.2m/sで滑り残差を記録し、`residual_trigger_m_s2`を調整する
6. 磁気ヘッド装着時の加減速で横滑りしないことを確認してから速度上限を上げる
