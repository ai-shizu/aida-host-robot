# AIDA本体 ESP32制御ファームウェア

BB-8式球体駆動の本体側制御です。対象はESP32-S3-DevKitC-1、クロス型4輪N20エンコーダ付きギアモーター、DRV8833×2、6軸IMU、VL53L4CD ToF×3です。BB-8再現を最優先に、静かで短い身体動作と転がり安定化の制御コアを実装します。コマンド入力はUSBシリアルのbench interfaceに加え、opt-in build flag `AIDA_BODY_WIFI_CONTROL=1` で Wi-Fi UDP（既定47030）も使えます。UDP経路は`docs/body-wifi-control-bridge.md`を参照してください。実機Wi-Fiは未確認です。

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
CrossDriveKinematics ── x輪対・y輪対の目標角速度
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

制御コアは実機なしで検証できます。ホスト検証にはmakeとC++17対応g++、生成定数checkにはPythonのnumpy/scipyが必要です。numpy/scipyが未導入の場合は`python3 -m pip install numpy scipy`で入れられます。

```sh
cd firmware/body
make test
make check-generated
```

`make test`は、g++で`-Wall -Wextra -Werror -pedantic`付きビルドし、LQRゲイン/飽和、クロス駆動配分、IMU重力分離、ToFヒステリシス、無効ToF fail-safe、滑り検知、プリミティブ正味変位、速度PI飽和、エンコーダ換算、統合制御、fault stop、HAL配線、設定反映など35件のtest caseを実行します。CIでは`make test-sanitized`によるAddressSanitizer/UndefinedBehaviorSanitizer付き実行も行います。

ESP32向けビルドはPlatformIOを使います。CIでも同じ`esp32-s3-devkitc-1`環境をコンパイルします。

```sh
cd firmware/body
pio run
pio run -t upload
pio device monitor -b 115200
```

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


## Wi-Fi UDP control（opt-in）

`esp32-s3-wifi-control` env は production no-ToF differential2 layout へ Wi-Fi UDP control を追加します。USB serial は無効化せず、同じコマンド処理を共有します。1 datagram は `[#<seq> ][@<token> ]<command line>` です。token 照合、1500ms 既定の link watchdog、Wi-Fi disconnect 時の安全停止を持ちます。`YAWBENCH` と `WHEELBENCH` は wireless では拒否します。設定、認証、watchdog、operator PC 側の使い方は `docs/body-wifi-control-bridge.md` にまとめています。実機 Wi-Fi と ESP-NOW channel 共存は未確認です。

```sh
cd firmware/body
# secrets.env は gitignore 済み。secrets.env.example をコピーして実値を入れる
set -a; . ./secrets.env; set +a
export PLATFORMIO_BUILD_FLAGS="-DAIDA_BODY_WIFI_SSID=\"$AIDA_BODY_WIFI_SSID\" -DAIDA_BODY_WIFI_PASSWORD=\"$AIDA_BODY_WIFI_PASSWORD\" -DAIDA_BODY_WIFI_CONTROL_TOKEN=\"$AIDA_BODY_WIFI_CONTROL_TOKEN\""
pio run -e esp32-s3-wifi-control -t upload
```

## MJX RL policy bridge（differential2, fail-closed）

`core/rl_policy_bridge` は MJX RL policy の 26 slot onboard observation、local odometry、action decoder、command/sensor watchdog、safe-stop latch を本体ファームへ橋渡しします。observation は IMU gyro/accel、attitude estimator roll/pitch、wheel encoder、controller内部のodometry/model servo stateだけで構成され、shell pose/velocity、head/mast、磁気力などのoracle入力は使いません。IMUとencoderが健全でgoal/speedが設定済みなら実機で `RL on` が有効化できます。trained policy は `firmware/body/rl_policy/aida_policy.hpp` 1ファイル差し替えで入ります。観測表、odometry timing、action mapping、安全停止、`RL` コマンド、trained header のdrop-in手順は [rl_policy/README.md](rl_policy/README.md) を参照してください。

## Head camera×ToF fusion goal input

head camera nodeからの `fusion target` packet（type `0x0B`）は `HeadLinkReceiver` がdecodeし、`core/fusion_goal_bridge` がbody座標のm/radへ変換します。goal validならESP32 loopが `RlPolicyController::setGoal(x_m, y_m, yaw_rad, now_ms)` へ渡します。table edgeがgoal方向にあるpacketはgoalより優先して emergency stop します。変換と停止条件はhost test `tests/test_fusion_goal_bridge.cpp`、packet decodeは `tests/test_head_link_receiver.cpp` で確認しています。

## 2輪台車+首振りサーボ bring-up

Hard Botの現在構成は2輪差速台車と首振りサーボです。上記の制御コアはクロス型4輪の実装を残していますが、初回配線確認は専用の`esp32-s3-bringup`環境を使います。モーター左右、エンコーダ、IMU、ToF、首振りサーボを1つずつ確認し、配線・方向・符号を`BRINGUP_RESULT`形式で出します。手順とキャリブレーションへの写し方は[ハードウェアbring-up手順](../../docs/hardware-bringup-2026-12-09.md)を参照してください。

```sh
cd firmware/body
pio run -e esp32-s3-bringup -t upload
pio device monitor -e esp32-s3-bringup -b 115200
```

## ピンと調整箇所

初期ピンは`docs/bom-order-2026-12.md`のたたき台です。実機配線に合わせる場所は`esp32/board_config.h`に集約します。

- DRV8833 IN1/IN2: M1 GPIO4/5、M2 GPIO6/7、M3 GPIO15/16、M4 GPIO17/18
- エンコーダA/B: M1 GPIO8/9、M2 GPIO10/11、M3 GPIO12/13、M4 GPIO14/21
- ICM-42688 SPI: SCK GPIO35、MISO GPIO37、MOSI GPIO36、CS GPIO38、INT GPIO39
- VL53L4CD I2C: SDA GPIO47、SCL GPIO48、XSHUT GPIO40〜42。アドレスは0x30〜0x32へ順に振り替える
- PWM: 25kHz、10bit想定、初期duty上限75%

ESP32-S3-DevKitCの版によってGPIO35以降の露出やstrapping pinが変わる可能性があります。Hard Botの最終BOM確定後は、このファイルのピン表、モーター回転符号、IMU軸変換、ToF取付方向だけを更新する形にしてください。

## 実機初回持込み項目

測定値の置き場所とCSV templateは[measurements/README.md](../../measurements/README.md)、ヨー固有の詳細手順は[ヨー実測ブリングアップ手順](../../docs/yaw-bringup-measurements-2026-12-05.md)を使います。


1. モーター1個ずつ正転方向を確認し、`direction_sign`を決める
2. エンコーダ1revあたりカウントを実測し、仕様上の1400counts/revとの差を記録する。低速時の量子化が大きい場合は`velocity_filter_time_s`を実測応答と一緒に調整する
3. IMUをx前・y左・z上へ変換し、静止時のroll/pitchが0近傍になることを確認する。シミュレーションの+x前方傾きは内部重心が前方へ出る座標なので、姿勢推定のpitch/rollとはx符号が逆になる既定値(`x_tilt_sign=-1`)を変えない。MG12EのC1/C2出力回路が未確定なので、プルアップ要不要も実測で確認する
4. ToFのテーブル上距離と縁距離を測り、`edge_trigger_mm`/`clear_mm`を決める。ESP32-S3のPCNTユニットは4基なので、他のPCNT利用を足さない
5. 0.05m/s、0.1m/s、0.2m/sで滑り残差を記録し、`residual_trigger_m_s2`を調整する
6. 磁気ヘッド装着時の加減速で横滑りしないことを確認してから速度上限を上げる

## 頭部 ESP-NOW peer（Sprint 10）

`core/head_link_receiver.{h,cpp}` は Arduino に依存しない body 側 ESP-NOW peer です。wire protocol v1（`firmware/head/docs/wire-protocol.md`）の decode、CRC 検証、camera chunk 再構成は、head firmware 自身の `firmware/head/lib/aida_core`（`protocol.cpp`、`crc.cpp`、`camera_stream.cpp`）をそのまま compile して使います。

- pairing: head の broadcast pairing announce（2 秒周期）を受け、announce 内の role と MAC が送信元と一致する場合だけ head peer として latch します。`AIDA_HEAD_MAC` を指定するとその MAC だけを受け付けます。
- 状態: `UNPAIRED` → `PAIRED`（latch 済み、heartbeat 未受信）→ `ACTIVE` → `STALE`（既定 2.5 秒 heartbeat なし）→ `TIMEOUT`（既定 6 秒）。timeout 後に同じ head の heartbeat が届けば `ACTIVE` に戻り、別の head の announce なら latch を置き換えます。
- 受信: heartbeat、camera metadata、camera chunk（順不同・重複を許容し、CRC32 一致で frame 完成）、ack、error/event、IMU telemetry。pairing 前のデータ、別 MAC、body role の送信元、壊れた packet は拒否して counter に数えます。
- 送信: latch 後、body role の heartbeat を 1 秒周期で head へ unicast します。head は body role の正しい version 1 packet を受けた送信元を暗号化 unicast peer として latch します。`queue_camera_control` で camera control も送れます。
- ESP32 側は `esp32/esp32_head_link.{h,cpp}` です。既定では無効で、opt-in env `esp32-s3-head-link` で有効になります。

```bash
make -C firmware/body test            # 制御 test と head link test
make -C firmware/body test-sanitized  # ASan + UBSan

# 鍵は head と同じ PMK/LMK（32 hex 文字）を build 環境変数で渡します。commit しません。
AIDA_ESP_NOW_PMK=<32 hex> AIDA_ESP_NOW_LMK=<32 hex> \
  pio run --project-dir firmware/body -e esp32-s3-head-link -t upload
```

channel は `AIDA_ESP_NOW_CHANNEL`（既定 1）、状態行 `HEADLINK ...` の出力周期は `AIDA_HEAD_LINK_STATUS_PERIOD_MS`（既定 1000）です。実機での pairing、heartbeat、camera frame 受信はまだ確認していません。

## body speaker TTS 再生（Sprint 11）

operator PC から UDP で届く TTS 音声を MAX98357A で再生するための経路です。フレーム形式は `docs/body-tts-audio-protocol.md` を参照してください。

- `core/tts_audio_player.{h,cpp}`: Arduino に依存しない C++17 の decoder と再生コアです。CRC16-CCITT-FALSE の検証、固定長 jitter buffer、発話の状態遷移（`IDLE` → `BUFFERING` → `PLAYING` → `DRAINING` → `IDLE`、barge-in では `STOPPING`）、STOP 時の ramp down、gain と飽和、mono → stereo（`I2S_CHANNEL_FMT_RIGHT_LEFT`）変換、underrun 検出と telemetry を持ちます。
- `tests/test_tts_audio_player.cpp`: host unit test。`tools/tts_audio_decode.cpp`: Python との相互運用 test 用の host decoder CLI。
- `esp32/esp32_tts_audio.{h,cpp}`: opt-in の ESP32-S3 アダプタ。`production_peripherals.cpp` が初期化する I2S_NUM_0（BCLK GPIO13 / LRC GPIO14 / DIN GPIO15、16 kHz、`I2S_CHANNEL_FMT_RIGHT_LEFT`）へ書きます。production の differential2 layout でのみ開始します。

```bash
make -C firmware/body test            # 制御 test、head link test、TTS audio test
make -C firmware/body test-sanitized  # ASan + UBSan

pio run --project-dir firmware/body -e esp32-s3-tts-audio
# UDP 受信を使う場合（SSID/password は build 環境から渡し、commit しません）
PLATFORMIO_BUILD_FLAGS="-DAIDA_BODY_TTS_UDP=1" pio run --project-dir firmware/body -e esp32-s3-tts-audio
```

実機での UDP 受信と MAX98357A / LF-K2828B112A の再生、音量測定はまだ行っていません。
