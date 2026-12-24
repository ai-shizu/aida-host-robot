# 開発進捗トラッカー

目的は 2027-01-18 13:00 JST の卓上デモで、BB-8式ホストロボット AIDA を live で動かすことです。この文書は、実装済み部分と未実装部分を分けて追跡します。状態はコードを読んで確認した内容に限定し、未検証の実機性能は実装済みとは扱いません。

## 基準ブランチと PR stack

基準は `devin/20261223-bb8-head-no-display`、PR #76 です。PR #76 は丸 LCD を持たない量産頭部案で、旧 LCD 面を平滑な cosmetic shell で閉じます。

2026-12-23 に `gh pr list --state open --limit 100` で確認した open PR 数は 29 件です。監査メモの 34 件は現在値と一致しませんでした。

| PR | 関係 | 状態 |
| --- | --- | --- |
| #58 | `main` を base にした `devin/1797140000-final-purchase-integration` | open。PR #75 の祖先 |
| #75 | `devin/1797140000-final-purchase-integration` を base にした purchase decision PR | open。PR #76 の直接 base |
| #76 | `devin/20261222-production-purchase-decision` を base にした LCD-less head PR | open。現在の baseline |
| #68 -> #73 -> #74 | 電源キャリア chain | PR #76 の祖先ではない。PR #74 は ILF-18-5A と XT30 の現行 volume への実装を証明できなかった |
| #50, #53 | neck servo chain | PR #76 の祖先ではない。Sprint 2 で首振りサーボ core と ESP32 出力、2輪差動レイアウトをこの branch へ移植した |
| #52, #54, #55, #57, #59, #62 | audio/network chain | PR #76 の祖先ではない |

したがって baseline には、購入決定と LCD-less head は入っていますが、neck servo 出力、audio/network、電源キャリア検証は入っていません。

## 2026-12-23 に確定したハードウェア構成

owner decision として次の構成を記録します。購入文書、CAD、電装設計ファイルはこのタスクでは変更していません。

| 部位 | 決定 |
| --- | --- |
| 頭部 | PR #76 の LCD-less smooth cosmetic head。XIAO ESP32S3 Sense camera と内蔵 PDM microphone を使う。丸 LCD は搭載しない |
| ToF 縁センサー | 2027-01-18 デモでは VL53L4CD を使わない。縁安全はソフトウェア走行範囲制限とオペレータ監視で代替する。Sprint 2 で no-ToF build（AIDA_DISABLE_TOF_SAFETY）と software travel bound を host test 付きで実装した。実機確認は未実施 |
| 本体電源 | split-rail。Switch Science の Pololu D30V30F5、品番 9538 を 5V logic rail に使う |
| モーター/サーボ電源 | Switch Science の Pololu 4.2-15V 3A adjustable step-down、品番 9642 を 6.0V に調整して使う。負荷を接続する前に実測で 6.0V へ合わせる |
| 音声アンプ | Switch Science の Adafruit MAX98357A、品番 2749 |
| 頭部充電器 | Switch Science の USB-C Li-Ion charger、品番 6006 |
| 頭部保持磁石 | Magtec N35 neodymium φ15×3mm、MNT0578 |

既存の `docs/aida-purchase-university-handoff-2026-12-22.md` と `docs/electrical-design-2026-12-09.md` には、RobotShop 手配や D24V22F6 を前提にした記述が残っています。2026-12-23 の owner decision が優先ですが、文書側は未追随です。

## サブシステム状態

| サブシステム | 状態 | 確認した証跡 | 残件 |
| --- | --- | --- | --- |
| body firmware | 一部実装 | `firmware/body/core/body_controller.cpp`、`firmware/body/core/motion_primitives.cpp`、`firmware/body/tests/test_body_control.cpp`、`firmware/body/esp32/main.cpp` | 制御 core と USB serial bench は host test 済み。Sprint 2 で PR #50/#53 の 2輪差動レイアウト（esp32-s3-devkitc-1-diff）と HS-5065MG 首振りサーボ出力を `firmware/body/esp32/main.cpp` へ移植した。no-ToF build も追加した。Sprint 14 で opt-in Wi-Fi UDP control（`esp32-s3-wifi-control`、host/localhost test 済み）を追加した。既定 env は cross4 prototype のまま。サーボ方向、yaw coupling、実機動作、実機 Wi-Fi は未検証 |
| head XIAO firmware | 一部実装 | `firmware/head/src/camera_node/main.cpp`、`firmware/head/lib/aida_embedded/src/espnow_link.cpp`、`firmware/head/docs/wire-protocol.md`、`firmware/head/platformio.ini` | XIAO camera node、camera fragmentation、ESP-NOW transport はある。PDM microphone の音声転送はない。実機 camera power、brownout、質量、磁気保持は未検証 |
| server decision layer | 実装済み | `src/aida_server/api.py`、`src/aida_server/facilitator.py`、`src/aida_server/jev.py`、`src/aida_server/models.py`、`tests/test_api.py`、`tests/test_pipeline.py` | HTTP/WebSocket API、2段階 decision stream、fallback、participant memory は実装済み。外部 LLM 接続の実測性能はデモ前に再確認する |
| body から head への ESP-NOW | 一部実装だがエンドツーエンドは未成立 | head 側は `firmware/head/lib/aida_embedded/src/espnow_link.cpp`、body 側に対応実装がないことは `firmware/body/` の `espnow` 検索で確認 | body 側 peer、pairing、camera control、heartbeat 受信、camera frame reassembly がない |
| robot から server への link | 一部実装 | `scripts/body_serial_bridge.py`、`scripts/aida_demo_runner.py`、`tests/test_body_serial_bridge.py`、`tests/test_aida_demo_runner.py`、`src/aida_server/api.py` | server decision をファイル、stdin、または in-process demo から body serial / Wi-Fi UDP へ変換できる。Sprint 3 で SERVO、gaze map、telemetry 解釈、mock E2E を追加した。Sprint 14 で operator PC から body への UDP control transport、token、keepalive、preflight STATUS check を追加した。live WebSocket client、認証済み外部 server への再接続、server からの直接受信、robot 側 telemetry upload はない |
| audio path | 未実装 | `src/aida_server/asr.py` は ASR テキストからの keyword 抽出、`src/aida_server/tts.py` は `tts.speak` 計画だけ。`firmware/head/README.md` と `docs/hardware-bringup-2026-12-09.md` は mic 転送未実装と記録 | XIAO PDM mic 取り込み、無線転送、server 音声 ingest、ASR 引擎、TTS 合成、body への転送、MAX98357A 再生がない |
| hardware bring-up | 一部実装 | `firmware/body/esp32/bringup_main.cpp`、`firmware/body/esp32/bringup_config.h`、`docs/hardware-bringup-2026-12-09.md`、`measurements/templates/` | 手順と BRINGUP_RESULT 出力はある。実部品未到着のため配線、方向、電源、磁気保持、走行の実測は未完了。XIAO bring-up firmware に mic 確認 command はない |
| purchase | 一部完了 | `docs/aida-production-purchase-decision-2026-12-22.xlsx`、`docs/aida-purchase-university-handoff-2026-12-22.md`、この文書の 2026-12-23 確定構成 | 2026-12-23 owner decision は確定済み。既存 purchase/electrical 文書の追随、発注、納期確認、受入検査は未完 |

## 重要な gap

### ToF なし構成と body firmware（Sprint 2 で実装、実機確認残）

default env の `firmware/body/esp32/esp32_board_hal.cpp` では、`Esp32BoardHal::begin()` が `beginTof()` の成功を要求します。ToF を外したまま default env を動かすと、invalid ToF fail-safe が braking/hold override を入れ、motion command を事実上無効化する見込みです。

Sprint 2（2026-12-23）で、この衝突を `AIDA_DISABLE_TOF_SAFETY` build flag と no-ToF PlatformIO env で回避できるようにしました。no-ToF build では ToF 初期化を省略し、代わりに software travel bound（0.15m latch）、速度制限、ACTION 時間制限が有効です。host test では latch と `RESET` 解除を確認済みです。残件は、実機 odometry のずれ、卓上寸法に合う半径、operator runbook、`RESET` 後の原点運用の確認です。

### neck servo 出力（Sprint 2 で実装、実機確認残）

`firmware/body/esp32/bringup_main.cpp` と `bringup_config.h` には HS-5065MG 用の `SERVO` 確認経路がありました。Sprint 2（2026-12-23）で、PR #50/#53 の首振りサーボ core、GPIO12 出力、production `SERVO <angle_deg>` command、`ACTION turn_to` / `ACTION deny` の neck controller 連携を production main.cpp へ移植しました。残件は `kNeckServoDirectionSign`、中点パルス、実配線、サーボ電源電圧、yaw coupling の実機確認です。

### LCD-less head に対する server command の非対応

server の `dim_face` と `restore_face` は LCD を前提にした表現です。量産頭部には LCD がないため、`scripts/body_serial_bridge.py` はこれらを serial line へ変換せず skip します。頭部の表情または状態提示が必要なら、別の非可視化手段を決める必要があります。

## Sprint 2（2026-12-23、完了）

branch aida/20261223-sprint2-no-tof-and-neck-servo。Sprint 1 の aida/20261223-progress-and-integration-plan（24ed6b6）から分岐しました。host test と PlatformIO build まで完了し、実機確認だけを残しています。

### no-ToF 1/18 mode

- build flag AIDA_DISABLE_TOF_SAFETY を追加しました。PlatformIO env は esp32-s3-devkitc-1-diff-notof（本番2輪差動 + no-ToF）と esp32-s3-devkitc-1-notof（cross4 確認用）です。default_envs = esp32-s3-devkitc-1 は変えていません。
- flag がない build では TofSafetyConfig.enabled は true のままで、従来の fail-safe（invalid ToF を縁として扱う）は変わりません。
- flag がある build では次のように動きます。
  - Esp32BoardHal::begin() は beginTof() を呼ばず、ToF の I2C と XSHUT を初期化しません。起動成否は motor、encoder、IMU だけで決まります。readTof() は false を返します。
  - main.cpp は config.tof.enabled = false を設定します。TofSafety は sample に関係なく Clear を返し、missing ToF による強制ブレーキは起きません。
  - 起動時に tof safety disabled (1/18 no-ToF mode) を出力します。telemetry 末尾に tof_en= と bound= を追加しました。
- 代わりの software safety guard（NoTofGuardConfig、ToF 無効時のみ有効）:
  - 速度制限: 並進指令と車輪 yaw 指令を 0.5 倍にします。
  - 走行範囲制限: encoder odometry の推定位置が guard 原点から 0.15 m を超えると、motion を止めて hold し、brake を要求します。latch は RESET（clearLatchedFaults()）だけで解除し、解除時は現在位置を新しい原点にします。latch 中は ACTION（hold 以外）、YAWBENCH、WHEELBENCH を拒否します。
  - 時間制限: ACTION の duration を最大 3000 ms に切り詰めます（通常は最大 5000 ms）。bench 指令は最大 2000 ms です。
  - 手動 VEL の deadman（1000 ms で指令が途切れたら停止）は維持しています。
- 制限値 0.5 倍、0.15 m、3000 ms、2000 ms は保守的な仮値です。卓の大きさと実機速度を見て operator runbook で確定する必要があります。
- host test を 8 件追加し、既定 ToF 有効時の invalid ToF ブレーキ維持、ToF 無効時の missing ToF での走行、速度制限、走行範囲 latch と RESET 解除、ACTION 時間制限を確認しました。

### 首振りサーボ HS-5065MG 統合

- PR #50/#53（origin/devin/1797086497-neck-servo-esp32-output）から neck_servo_controller、drive_kinematics（2輪差動レイアウト）、production_peripherals、ESP32 側の変更を移植しました。旧 cross_drive_kinematics は文書リンクのため残しています。
- ピンは docs/electrical-design-2026-12-09.md の本番2輪割り当てに合わせ、サーボ信号は GPIO12、LEDC 50 Hz、中点 1500 us、10 us/deg、可動範囲 ±60 deg です。サーボ電源は 6.0V rail（9642 を調整）です。GPIO12 は cross4 prototype ではエンコーダ入力なので、首振りサーボと production peripherals は AIDA_DRIVE_LAYOUT_DIFFERENTIAL2 の build だけで有効です。
- serial command SERVO <angle_deg> を追加しました。ACTION turn_to と ACTION deny は首振りへ割り当てられ、サーボ有効時は turn_to の yaw を車輪へ出しません。安全停止、縁停止、no-ToF 走行範囲 latch、emergency stop 中は現在角度を保持します。起動時は中点（0 deg）です。
- 同じ移植で DRV8833 nFAULT（GPIO17）とパック電圧 ADC（GPIO1）の監視、配線確認用 TONE も入りました。
- host test で首振り角度の clamp、reset 後の中点、安全停止と emergency stop 時の保持を確認しました。サーボ方向 kNeckServoDirectionSign と yaw coupling は実機未確認です。

### 検証

- host test（make -C firmware/body test と test-sanitized）は 64 件 PASS です。
- PlatformIO で esp32-s3-devkitc-1、esp32-s3-bringup、esp32-s3-devkitc-1-diff、esp32-s3-devkitc-1-diff-notof、esp32-s3-devkitc-1-notof の 5 env が build 成功しました。


## Sprint 3（2026-12-24）

branch aida/20261224-sprint3-bridge-servo-and-e2e-demo。Sprint 2 の de3db90 から分岐しました。main への変更、PR 作成はしていません。

### serial bridge の Sprint 2 対応

- `neck_angle_deg`、別名 `servo_angle_deg` / `gaze_angle_deg` を bridge 側拡張として受け付け、`SERVO <angle>` を同じ `start_ms` の `ACTION` / `VEL` より先へ出します。server `MotionCommand` schema は変えていません。
- `--gaze-map "a=-35,b=35"` と programmatic な `gaze_map` で `target_participant_id` を首振り角度へ変換します。角度は HS-5065MG firmware 上限の ±60deg へ clamp し、小数 1 桁で出力します。skip される `dim_face` / `restore_face` からは SERVO を出しません。
- `parse_body_status` と `BodyStatusTracker` を追加しました。`tof_en`、`bound`、`servo_ready`、`servo_deg=<target>,<commanded>`、`state`、`brake`を読み、Sprint 1 telemetry で欠けている field は `None` にします。`error ...` 行も tracking します。
- `bound=1` の新規 latch で recovery command `RESET` を生成します。既定では送らず、`--auto-reset-bound` 指定時だけログ付きで送信します。
- neck field と gaze map を使わない入力では、Sprint 1 と同じ dry-run output を維持します。

### host-to-body E2E demo runner

- `scripts/aida_demo_runner.py` を追加しました。既定シナリオ `scripts/demo/first_meeting_scenario.json` は二人の初対面会話で、挨拶、沈黙からの話題供給、共通の笑い、追加の沈黙 trigger を含みます。
- 既定 decision source は in-process FastAPI `TestClient` で、内部生成した random operator token を使って session、utterance、event、decision を実行します。token は出力しません。`--decisions-json` で HTTP decision または WebSocket message 列を replay できます。
- `--mode dry-run` は serial を開かず simulated reply を使い、`--mode mock` は Sprint 2 no-ToF body を模して `tof_en=0`、`bound`、latch、`RESET` 解除を返します。`--mode live --port /dev/ttyACM0` は bridge の `open_serial_port` を使います。
- dry-run と mock は virtual clock で実時間 sleep しません。timeline log、JSON Lines log、summary、bridge と同じ終了コード 0/2/3 を持ちます。

### 検証

2026-12-24 にこの working tree で実行した結果です。

- `/workspace/aida-venvs/pr76/bin/ruff check src tests scripts`: `All checks passed!`
- `/workspace/aida-venvs/pr76/bin/pytest -o addopts='' -q`: `177 passed, 1 skipped, 1 warning, 4 subtests passed`
- `/workspace/aida-venvs/pr76/bin/python scripts/validate_electrical_design.py`: `PASS electrical design validation`
- `/workspace/aida-venvs/pr76/bin/python scripts/sync_body_control_constants.py --check`: `control_constants.h is current`
- `make -C firmware/body test`: 全件 PASS
- `make -C firmware/body test-sanitized`: 全件 PASS
- `npm test`: `pass 19`
- `npm run build`: `✓ built`
- dry-run demo は exit code 0、summary `turns=8 decisions=4 commands=20 status_queries=4 errors=0 bound_latches=0 resets=0` です。
- mock demo（`--auto-reset-bound`）は exit code 0、`bound latch detected`、`> RESET`、`recovery confirmed` を出し、summary `turns=8 decisions=4 commands=22 status_queries=4 errors=0 bound_latches=1 resets=1` です。

## Sprint 4（2026-12-24）

branch aida/20261224-sprint4-hardware-bringup-and-polish。Sprint 3 branch の 39b6825 から分岐しました。main への変更と PR 作成はしていません。

### offline bring-up preflight tooling

- `scripts/bringup_preflight.py` を追加し、`analyze`、`servo-trim`、`checklist`、`capture` の 4 コマンドを実装しました。本体は standard library only で、`capture` だけ optional pyserial を使います。
- `analyze` は serial monitor の timestamp/prefix、CRLF、junk line を許容し、`BRINGUP_RESULT`、`BRINGUP_CAL`、`BRINGUP_SAMPLE`、`BRINGUP_PIN`、production `STATUS`、`error` / `warning` を解析します。body motor/encoder/IMU/neck servo、head camera/ESP-NOW、production `tof_en=0` / `servo_ready=1` / `bound=0` を `PASS` / `FAIL` / `OBSERVE` / `MISSING` / `NOT_APPLICABLE` へ分類します。ToF と LCD/display は 1/18 構成では failure ではなく `NOT_APPLICABLE` です。
- 同じ check が複数ある場合は最新行を判定に使い、すべての `direction=mismatch` を calibration key と suggested value 付きで一覧します。`BRINGUP_CAL` は採用済みではなく candidate として出します。
- `servo-trim` は `pulse = center + offset + sign * angle * us_per_degree` の符号規約に合わせ、SERVO 0 の直接観測から zero offset、正負角度の least-squares slope から us/deg、逆方向なら direction sign flip を計算します。±60deg の pulse が 500..2400us へ収まるかも確認します。出力は候補値で、採用済み値ではありません。
- `checklist` は部品受入、9538 5V、負荷接続前の 9642 6.0V 調整、共通 GND、逆接続保護、fuse、bring-up/production flash、SERVO、YAWBENCH、0.15m bound、live demo を manual operator step として出します。印刷だけでは実施済みになりません。
- `capture` は既定で read-only です。`--send` を明示した場合だけ serial command を送ります。
- synthetic sample として `scripts/bringup/sample_body_bringup.log`、`sample_head_bringup.log`、`sample_body_status.log`、`servo_trim_sample.json` を追加しました。いずれも実測ではありません。format は firmware source と host test の期待文字列に合わせています。
- `tests/test_bringup_preflight.py` に 25 件の test を追加し、prefix/CRLF/junk parsing、分類、ToF/LCD `NOT_APPLICABLE`、mismatch、exit code、strict mode、JSON、servo trim math、checklist、capture の read-only 動作と引数検証を確認しました。
- 使い方は `docs/bringup-preflight.md` に記録し、`docs/hardware-bringup-2026-12-09.md` から参照を追加しました。

### Sprint 4 / hardware bring-up の具体例

1. 2026-12-23 確定構成へ purchase/electrical 文書と BOM を追随させ、発注・納期・代替品を確定する。
2. 部品受入時に 9538 の 5V rail、9642 の 6.0V rail、GND 共通、逆接続保護、ヒューズを無負荷と軽負荷で実測する。9642 は負荷接続前に 6.0V へ調整する。
3. `esp32-s3-devkitc-1-diff-notof` を実機へ書き込み、ToF なしで起動すること、`STATUS` の `tof_en=0` / `bound` / `servo_ready` / `servo_deg` を確認する。
4. BRINGUP firmware で motor、encoder、IMU、GPIO12 neck servo、DRV8833 nFAULT、pack voltage ADC の `BRINGUP_RESULT` を取り、方向と符号を記録する。
5. `SERVO 0`、±20deg、±60deg で HS-5065MG の中点、方向、電源降下、異音を確認し、必要なら `kNeckServoDirectionSign` と pulse offset を実測値へ合わせる。
6. `YAWBENCH` で yaw coupling を実測し、`yaw_rate_to_wheel_delta` を設定する。設定後は `sync_body_control_constants.py --check` と host test を再実行する。
7. 卓上で software travel bound の原点、0.15m latch、`RESET` 後の再原点化を確認し、卓サイズに合う半径と operator の `ESTOP` / `RESET` 手順を runbook へ書く。
8. `scripts/aida_demo_runner.py --mode live --port /dev/ttyACM0 --baud 115200` を実機で実行し、dry-run/mock と同じコマンド順、telemetry、latch recovery を確認する。
9. 並行して、server 常時 WebSocket client、body-head ESP-NOW、XIAO PDM mic、TTS と MAX98357A 再生経路を進める。

### 検証

2026-12-24 にこの working tree で実行した結果です。

- `/workspace/aida-venvs/pr76/bin/ruff check src tests scripts`: `All checks passed!`
- `/workspace/aida-venvs/pr76/bin/pytest -o addopts='' -q`: `202 passed, 1 skipped, 1 warning, 4 subtests passed`
- `/workspace/aida-venvs/pr76/bin/python scripts/validate_electrical_design.py`: `PASS electrical design validation`
- `/workspace/aida-venvs/pr76/bin/python scripts/sync_body_control_constants.py --check`: `control_constants.h is current`
- `make -C firmware/body test`: 全件 PASS
- `make -C firmware/body test-sanitized`: 全件 PASS
- `npm test`: `pass 19`
- `npm run build`: `✓ built`
- synthetic sample 3 file に対する `bringup_preflight.py analyze --strict --markdown /tmp/preflight-sample-final.md`: exit code 0、summary `PASS=10 FAIL=0 OBSERVE=1 MISSING=0 NOT_APPLICABLE=2`。neck servo は `OBSERVE`、ToF は `NOT_APPLICABLE` です。sample 内の旧 mismatch は履歴として出ますが、最新の synthetic retest が match です。
- `bringup_preflight.py servo-trim scripts/bringup/servo_trim_sample.json`: exit code 0、synthetic data 上の候補は `kNeckServoDirectionSign=+1`、`kNeckServoZeroOffsetPulseUs=-26`、`kNeckServoPulseUsPerDegree=10.204`、±60deg pulse は 862/1474/2086us で range ok です。実測値ではありません。
- `bringup_preflight.py checklist --markdown /tmp/preflight-checklist-final.md`: exit code 0。
- `capture` は pseudo-terminal 上で read-only capture を確認し、exit code 0、205 bytes、no commands sent でした。実機 serial は未接続です。
- `scripts/aida_demo_runner.py --mode dry-run`: exit code 0、summary `turns=8 decisions=4 commands=20 status_queries=4 errors=0 bound_latches=0 resets=0` です。stderr には既存の StarletteDeprecationWarning が出ます。

### 実機 hardware bring-up に残るもの

- purchase/electrical 文書と BOM の追随、発注、納期、代替品確定は未完了です。
- 9538 の 5V rail、9642 の 6.0V rail、共通 GND、逆接続保護、fuse、保護回路付き 18650 cell の実測は未実施です。
- `esp32-s3-bringup` と `esp32-s3-devkitc-1-diff-notof` の実機 flash、motor/encoder/IMU/neck servo の `BRINGUP_RESULT`、head camera/ESP-NOW、production `STATUS` の取得は未実施です。
- servo の中点、方向、電源降下、異音、horn 干渉は肉眼と耳で未確認です。`servo-trim` の出力を firmware へ採用するかは実測後に判断します。
- `YAWBENCH` からの `yaw_rate_to_wheel_delta`、0.15m software travel bound、卓上 ESTOP/RESET 手順、live demo runner の実機確認は未実施です。
- body 側 ESP-NOW peer、XIAO PDM mic、TTS/MAX98357A、常時 WebSocket client は並行開発項目として残っています。

### 次のステップ

1. 部品到着時に `bringup_preflight.py checklist` を印刷し、電源と安全項目を先に実測する。
2. body/head/production serial log を保存し、`bringup_preflight.py analyze ... --strict --markdown ...` で pre-flight report を作る。
3. `SERVO 0`、±20deg、±60deg の measured angle から `servo-trim` を実行し、候補値の採否を記録する。採用した場合だけ定数を更新し、sync script、host test、demo dry-run を再実行する。
4. `YAWBENCH`、0.15m latch/RESET、live demo runner を卓上で確認し、operator runbook へ反映する。

## Sprint 5（2026-12-24）

branch aida/20261224-sprint5-live-ws-client。Sprint 4 branch の 9c19904 から分岐しました。main への変更と PR 作成はしていません。

### operator PC live WebSocket client

- `scripts/aida_ws_client.py` を追加しました。判断層の `/v1/ws/{session_id}` へ `Authorization: Bearer` ヘッダーで接続し、トークンは環境変数（既定 `AIDA_API_TOKEN`）から読み、ログや URL には出しません。`--session-id` がなければ `POST /v1/sessions` でシナリオの参加者から session を作ります。
- シナリオの turn ごとに `utterance` / `event` を送り、判断 turn で `{"type":"decision","payload":...}` を送ります。サーバーは要求応答型で、判断要求への返答として `decision.reaction` と最終 `decision` を返します。
- `decision.reaction` の `reaction.motions` を即時実行し、同じ `decision_id` の最終 `decision` の `decision.remaining_motions` を reaction 終了後に順に実行します。reaction がない、または `decision_id` が一致しない最終判断では `decision.motions` を使います。
- 送信は asyncio scheduler で行い、bridge の `plan_sequence`（手動 VEL keepalive を含む）と同じ時刻で送り、受信をブロックしません。動作中に新しい `decision.reaction` が来たら残りを捨てて `STOP` を送り、新しい reaction を始めます。置き換えられた古い判断の最終 `decision` は無視します。
- 切断時は指数バックオフで再接続します。切断、判断待ちタイムアウト、不正 JSON / shape、サーバー `error` 応答では本体へ `STOP` を送ります。`bound=1` latch は自動解除せず、`RESET` は既存の `--auto-reset-bound` 指定時だけ送ります。4401/4403/4404 close は再接続せず終了コード 3 です。
- `scripts/aida_demo_runner.py` に `--ws-url`、`--session-id`、`--ws-token-env`、`--decision-timeout`、`--ws-backoff-initial`、`--ws-backoff-max`、`--ws-max-reconnects` を追加しました。`--ws-url` 指定時は `--mode` が本体 transport を選びます。`--ws-url` なしの既存 mode は変えていません。
- `scripts/aida_mock_ws_server.py`（127.0.0.1 のみ、記録済み判断の再生、切断・遅延・不正 message・認証の再現）と、in-process サーバーの WebSocket から記録した `scripts/demo/recorded_ws_decisions.json` を追加しました。実機記録ではありません。
- `tests/test_aida_ws_client.py` に 15 件の offline test を追加しました。
- 使い方は `docs/operator-ws-client.md` に記録しました。

### 検証

2026-12-24 にこの working tree で実行した結果です。

- `/workspace/aida-venvs/pr76/bin/ruff check src tests scripts`: `All checks passed!`
- `/workspace/aida-venvs/pr76/bin/pytest -o addopts='' -q`: `217 passed, 1 skipped, 1 warning, 4 subtests passed`
- `/workspace/aida-venvs/pr76/bin/python scripts/validate_electrical_design.py`: `PASS electrical design validation`
- `/workspace/aida-venvs/pr76/bin/python scripts/sync_body_control_constants.py --check`: `control_constants.h is current`
- `make -C firmware/body test`: 全件 PASS
- `make -C firmware/body test-sanitized`: 全件 PASS
- `npm test`: `pass 19`
- `npm run build`: `✓ built`
- `scripts/aida_demo_runner.py --mode dry-run`: exit code 0、summary `turns=8 decisions=4 commands=20 status_queries=4 errors=0 bound_latches=0 resets=0` です。
- mock server + mock body の `--ws-url ws://127.0.0.1:18765 --session-id demo-session --mode mock`: exit code 0、summary `turns=8 decisions=4 reactions=4 commands=28 safety_stops=0 reconnects=0 preempts=0 malformed=0 timeouts=0 decision_failures=0 errors=7 bound_latches=1 resets=0`。bound latch は報告のみで RESET は送っていません。
- ローカル uvicorn の実 AIDA サーバー + mock body（`--auto-reset-bound`）: exit code 0、`created session`、summary `turns=8 decisions=4 reactions=4 commands=30 ... bound_latches=2 resets=2`。
- `--drop-on-decision 2` の mock server + 単体 `aida_ws_client.py --mode dry-run`: exit code 0、`safety stop: websocket disconnected` の後に再接続し、summary `reconnects=1`。

### 残っているもの

- 外部サーバー、実機本体、実シリアルでの live WS 疎通は未確認です。
- `tts` / `speech` の音声再生経路は未接続です。

## Sprint 6（2026-12-24）

branch aida/20261224-sprint6-preflight-and-runbook。Sprint 5 branch の 88e945e から分岐しました。main への変更と PR 作成はしていません。

### operator PC preflight 診断と卓上 demo runbook

- `scripts/aida_preflight.py` を追加しました。`--mode mock|live`（既定 mock）、`--json`、`--skip-repo-checks`、`--serial-port`、`--server-url`、`--ws-url`、`--session-id`、`--token-env`（既定 `AIDA_API_TOKEN`）、`--timeout` を受け付けます。
- check は Python version と依存 import、`sync_body_control_constants.py --check` と `validate_electrical_design.py`、serial port の検証または USB serial 候補の列挙、`--server-url` 指定時の `GET /health`・token 環境変数・operator 認証・session、`--ws-url` 指定時の WebSocket handshake（接続、認証、正常 close）です。各 check は PASS / WARN / FAIL と次の手順を出します。serial には何も書き込みません。
- exit code は 0（FAIL なし）、1（FAIL あり）、2（CLI 引数不正）です。token の値は出力に含めません。
- `tests/test_aida_preflight.py` を追加しました。mock HTTP server、ローカル uvicorn の実 AIDA server、`scripts/aida_mock_ws_server.py` を使い、token が stdout/stderr/`--json` に出ないことも確認します。
- `docs/tabletop-demo-runbook.md` に、事前準備と preflight、電源・充電・停止手順、USB 配線と設置、通信断からの復旧、`bound=1` latch と `RESET`（自動解除しない方針）、前日・当日 checklist を日本語でまとめました。

### 残っているもの

- preflight の live serial、実サーバー、実機での確認は未実施です。確認済みなのはこの環境の mock、ローカル mock HTTP server、ローカル uvicorn、mock WS server までです。
- runbook の実機手順（電圧、停止、USB 配置、bound latch）は実機で未確認です。

## Sprint 7（2026-12-24）

branch aida/20261224-sprint7-audio-tts-pipeline。Sprint 6 branch の a304c7f から分岐しました。main への変更と PR 作成はしていません。

### operator PC 音声入力 → ASR → 判断 → TTS パイプラインの土台

- `scripts/aida_audio_pipeline.py` を追加しました。`WavReplaySource`（16 kHz / mono / 16-bit PCM WAV の検証、RMS と簡易エネルギー VAD）、`ScriptedTurnSource`、`MockAudioSource`、fixture による `MockAsrAdapter`、`HttpUtteranceIngest`（`POST /v1/sessions/{session_id}/utterances`、token は環境変数から読み出力しない）、`InProcessUtteranceIngest`、TTS sink（`none` / `mock` / `command`）を持ちます。server に音声 ingest endpoint はないため、ASR は operator PC 側の adapter として分けています。
- `TtsController` は、別 decision の `decision.reaction` による割り込み、安全 STOP、`bound=1` latch で再生中の TTS を cancel し、latch 中は新しい発話を出しません。
- `scripts/aida_demo_runner.py` に `--tts-mode {none,mock}`、`--wav-input`、`--audio-fixture` を追加しました。付けなければ dry-run / mock の出力は Sprint 6 と同一です。`scripts/aida_ws_client.py` は任意の `tts` hook を受け取り、reaction、最終 decision、安全 STOP、bound latch を controller に伝えます。
- `tests/test_aida_audio_pipeline.py` を追加しました。WAV は標準ライブラリで一時生成し、binary asset は commit していません。
- `docs/operator-audio-pipeline.md` に構成、CLI、割り込みと安全停止、未検証範囲をまとめました。

### 残っているもの

- 実 XIAO PDM mic の録音と無線転送、実 ASR engine、実音声合成、MAX98357A / LF-K2828B112A での再生は未実装・未検証です。

## Sprint 8（2026-12-24）

branch aida/20261224-sprint8-head-audio-ingest-and-pr-checklist。Sprint 7 branch の 344615c から分岐しました。main への変更と PR 作成はしていません。

### 頭部 PDM 音声フレーム形式と operator PC 受信

- `scripts/aida_head_audio_receiver.py` を追加しました。XIAO ESP32S3 Sense の PDM mic（16 kHz / mono / 16-bit PCM）向けに、24 byte ヘッダー（magic `AIDA`、version、flags、sequence、timestamp、sample rate、channels、bits、payload 長）と CRC32 trailer からなるフレーム形式を定義しています。
- `HeadAudioReceiver` は magic、version、CRC32、payload の偶数長、音声形式を検証し、sequence から欠落・重複・順序入れ替わりを数えます。小さい抜けは `--max-gap-frames` 以下のときだけ無音で埋め、出力は `--max-duration` で打ち切ります。結果は `WavReplaySource` がそのまま読める WAV に書き、JSON または text の summary を出します。
- CLI は UDP 受信、mock 送信（`--send-wav`）、loopback self-test（`--self-test`）を持ちます。
- `tests/test_aida_head_audio_receiver.py` を追加しました。`127.0.0.1` の ephemeral port で mock 送信し、受信した WAV を `aida_audio_pipeline.py` の `WavReplaySource`、VAD、`MockAsrAdapter` に通すところまで確認しています。WAV は一時生成で、binary asset は commit していません。
- `docs/head-audio-protocol.md` にフレーム構造、受信側の動作、CLI、未検証の実機項目をまとめました。
- `docs/pr-review-checklist-20261224.md` に branch stack、`main` との関係、検証状況、PR 分割案をまとめました。

### 検証

- `ruff check src tests scripts`: PASS
- `pytest -o addopts='' -q`: 297 passed, 1 skipped（新規 28 件を含む）
- `scripts/validate_electrical_design.py`: PASS
- `scripts/sync_body_control_constants.py --check`: PASS
- `make -C firmware/body test` / `test-sanitized`: 各 64 件 PASS
- `npm test`: 19 passed、`npm run build`: 成功
- `scripts/aida_head_audio_receiver.py --self-test`: PASS、exit 0
- `scripts/aida_preflight.py --mode mock`、`scripts/aida_demo_runner.py --mode dry-run --tts-mode mock`: exit 0

### 残っているもの

- head firmware 側の送信実装、実 XIAO PDM mic の録音、Wi-Fi UDP の欠落と jitter、実 ASR engine は未実装・未検証です。

### 朝の handoff

- 夜間 sprint は Sprint 8 で終了です。Sprint 1〜8 の branch はすべて push 済みで、PR は作成しておらず merge もしていません。`main` は `2e8158c` のままです。
- レビューは `docs/pr-review-checklist-20261224.md` から始めてください。

## Sprint 9（2026-12-24）

branch aida/20261224-sprint9-head-pdm-audio-sender。Sprint 8 branch の 24b7951 から分岐しました。この時点で PR #58、#75、#76 は `main` に merge 済みで、Sprint 1〜8 をまとめた PR #78 が open です。この Sprint では `main` への変更、PR 作成、merge はしていません。

### XIAO 頭部 PDM 音声の UDP 送信 firmware

- `firmware/head/lib/aida_core/include/aida/head_audio_protocol.h` と `src/head_audio_protocol.cpp` を追加しました。Arduino に依存しない C++ で、`docs/head-audio-protocol.md` のフレーム（magic `AIDA`、version 1、flags、sequence、timestamp、sample rate、channels、bits、payload 長、reserved、PCM、CRC32 trailer、little endian）を encode します。あわせて、起動時停止・明示 start/stop・安全 timeout・停止時の end of stream 1 回送信を持つ `StreamController`、固定長フレームへ sample をまとめる `FrameAssembler`、serial command（`audio start` / `audio stop` / `audio status`）の解釈を入れました。CRC32 は既存の `aida::crc32_ieee` を使います。
- `firmware/head/lib/aida_embedded/include/aida_embedded/head_audio_sender.h` と `src/head_audio_sender.cpp` を追加しました。XIAO ESP32S3 Sense の PDM mic（I2S0 PDM RX、CLK GPIO42 / DATA GPIO41）を 16 kHz / 16-bit mono で読み、20 ms（320 sample）ごとに Wi-Fi UDP で operator PC へ送ります。`ARDUINO` かつ `AIDA_HEAD_AUDIO_SENDER` のときだけ compile されます。
- `firmware/head/src/camera_node/main.cpp` は `AIDA_HEAD_AUDIO_SENDER` が定義されたときだけ sender を呼びます。`firmware/head/platformio.ini` に opt-in の `xiao_camera_audio`（`xiao_camera` を extends）を追加しました。既存 environment の build 内容は変わりません。PDM pin は `board_xiao.h` に追加しました。
- 頭部 battery（DTP502035、連続放電上限 300 mA）への配慮として、起動時は streaming 停止、開始は明示 command のみ、`AIDA_HEAD_AUDIO_MAX_STREAM_MS`（既定 10000 ms、camera の連続配信上限と同じ）で自動停止します。
- Wi-Fi SSID、password、送信先 host は build flag で渡し、既定は空の placeholder です。SSID か送信先が空なら start を拒否します。秘密情報は commit していません。
- `firmware/head/test/test_head_audio/test_head_audio.cpp` と `firmware/head/Makefile` を追加しました。header の byte 配置、flags、sequence と timestamp の最大値、最大 sample 数とその超過の拒否、buffer 不足・null の拒否、CRC 破損などの decode 拒否、起動時停止、明示停止、安全 timeout（millis 折り返しを含む）、sequence 折り返し、`FrameAssembler`、serial command 解釈を確認します。
- `firmware/head/tools/head_audio_emit.cpp`（host 用 UDP emitter）と `tests/test_head_audio_firmware_interop.py` を追加しました。firmware と同じ C++ encoder と状態機械で作った実 UDP datagram を、`scripts/aida_head_audio_receiver.py` の decoder と `HeadAudioReceiver` で受け、sequence、timestamp、sample rate、PCM payload、統計、WAV が一致することを確認します。C++ 出力が Python の `encode_frame` と byte 単位で同一であることも確認します。g++ がない環境では skip します。
- `docs/head-audio-protocol.md` に送信側 firmware のファイル、動作、build flag を追記し、`firmware/head/README.md` の「マイク音声の無線転送は未実装」を更新しました。

### 検証

- `ruff check src tests scripts`: PASS
- `pytest -o addopts='' -q`: 305 passed, 1 skipped（新規の相互運用 test 8 件を含む。skip は既存の opt-in GPU compile test）
- `scripts/validate_electrical_design.py`: PASS
- `scripts/sync_body_control_constants.py --check`: PASS
- `make -C firmware/body test` / `test-sanitized`: 各 64 件 PASS
- `make -C firmware/head test` / `test-sanitized`: 各 17/17 件 PASS（158 checks）
- `pio test -d firmware/head -e native`: 40 test cases succeeded（既存 23 件 + 新規 17 件）
- `pio run -d firmware/head` の `waveshare_display`、`xiao_camera`、`waveshare_display_bringup`、`xiao_camera_bringup`、新規 `xiao_camera_audio`: すべて SUCCESS
- `pio run --project-dir firmware/body -e esp32-s3-devkitc-1 -e esp32-s3-bringup`: SUCCESS
- `scripts/aida_head_audio_receiver.py --self-test`: PASS、exit 0
- `scripts/aida_preflight.py --mode mock`: PASS、exit 0
- `scripts/aida_demo_runner.py --mode dry-run --tts-mode mock`: exit 0
- `npm test`: 19 passed、`npm run build`: 成功

### 残っているもの

- XIAO 実機への書き込み、実 PDM mic の録音（legacy I2S PDM RX で 16 kHz / 16-bit が期待どおり取れるか、録音レベル、ノイズ）、実 Wi-Fi UDP 送信は未実施です。
- Wi-Fi STA 接続と ESP-NOW（起動時に channel 固定）の共存、serial による start/stop、安全 timeout の実機動作は未確認です。
- mic 取り込みと Wi-Fi 送信を続けたときの頭部 battery の消費電流、brownout、発熱は未計測です。
- 開始・停止の制御は USB serial のみです。ESP-NOW や operator PC からの遠隔 start/stop はありません。
- 実 ASR engine との接続は未実施です。

## Sprint 10（2026-12-24）

branch aida/20261224-sprint10-body-espnow-peer。PR #79 merge 後の `main`（93511c6）から分岐しました。

### body 側 ESP-NOW peer

- `firmware/body/core/head_link_receiver.h` と `head_link_receiver.cpp` を追加しました。Arduino に依存しない C++17 で、wire protocol v1 の decode と検証、pairing 状態機械、heartbeat と link health、camera metadata と chunk の受信・再構成、body からの送信用 queue を持ちます。decode、CRC16-CCITT、camera chunk 再構成は head firmware 自身の `firmware/head/lib/aida_core`（`protocol.cpp`、`crc.cpp`、`camera_stream.cpp`）を compile して使うため、両側で wire format がずれません。
- 確認した wire format: magic `0xA1DA`（`DA A1`）、version 1、14 byte header、payload 最大 234 byte、packet 最大 250 byte、CRC16-CCITT（poly 0x1021、init 0xFFFF、little endian）。pairing announce は 15 byte、heartbeat は 10 byte、camera metadata は 23 byte、camera chunk は 20 byte header と最大 214 byte の JPEG data です。camera node は metadata を先に送り、続けて chunk を送ります。再構成は chunk だけで行えます。
- pairing: head の broadcast pairing announce を受け、announce の role が envelope の sender role と一致し、announce 内 MAC が送信元 MAC と一致し、head role（camera、または display）である場合だけ latch します。`pinned_head_mac` を設定するとその MAC だけを受け付けます。pairing 前の head data、別 MAC、body role の送信元は拒否します。link が生きている間は別の head に latch を奪われません。
- 状態: `UNPAIRED` → `PAIRED`（latch 済み、heartbeat 未受信）→ `ACTIVE` → `STALE`（既定 2500 ms heartbeat なし）→ `TIMEOUT`（既定 6000 ms）。timeout 後、同じ head の heartbeat で `ACTIVE` に戻り、別の head の announce なら latch を置き換えます。時間差は unsigned 減算なので millis の折り返しでも正しく動きます。
- sequence: 重複、順不同、欠落（gap）を数え、uint16 の折り返しを扱います。順不同の camera chunk も再構成します。
- 送信: latch 後、body role の heartbeat を 1 秒周期で head へ送ります。head は body role の正しい version 1 packet を受けた送信元を暗号化 unicast peer として latch するため、これが pairing 応答になります。`queue_camera_control` で camera control も送れます。
- `firmware/body/esp32/esp32_head_link.{h,cpp}` と `esp32/head_link_sources.cpp` を追加し、`main.cpp` と `bringup_main.cpp` から `begin()` と `service()` を呼びます。既定では無効（`AIDA_BODY_HEAD_LINK` 未定義）なので、既存の motor、IMU、servo、serial telemetry の動作は変わりません。opt-in env `esp32-s3-head-link` で有効になり、PMK/LMK は build 環境変数 `AIDA_ESP_NOW_PMK` / `AIDA_ESP_NOW_LMK` から読みます（head と同じ provisioning script）。channel は `AIDA_ESP_NOW_CHANNEL`（既定 1）、head 固定は `AIDA_HEAD_MAC` です。鍵は commit していません。
- `firmware/body/tests/test_head_link_receiver.cpp` を追加し、`firmware/body/Makefile` から head codec と一緒に build します。golden byte（header 配置、CRC little endian、CRC-16/CCITT-FALSE の check 値 0x29B1）、head encoder で作った packet の decode、body 送信 packet が head decoder で body role として読めること、pairing → heartbeat → camera frame の end-to-end、順不同 chunk、重複 chunk と sequence、sequence gap と折り返し、CRC 破損、magic 違い、version 違い、切り詰め、payload 不正、pairing 前、別 peer、announce 偽装、MAC 固定、stale → timeout → 復帰、millis 折り返し、frame CRC32 不一致、未完成 frame の期限切れを確認します。
- `firmware/body/README.md` に頭部 ESP-NOW peer の節を追加しました。

### CI（別パッチ待機）

- `make -C firmware/head test` / `test-sanitized` と `pio run -d firmware/head -e xiao_camera_audio` の `.github/workflows/test.yml` 追記はローカル検証済みですが、push 用トークンに `workflow` scope がないため本ブランチから分離しました。

### 検証

2026-12-24 にこの working tree で実行した結果です。

- `make -C firmware/body test`: 制御 test 64 件 PASS、head link test 17/17 PASS（168 checks）。warning なし
- `make -C firmware/body test-sanitized`: 同じく全件 PASS。ASan / UBSan の報告なし
- `make -C firmware/head test` / `test-sanitized`: 各 17 Tests 0 Failures
- `pio test -d firmware/head -e native`: 40 test cases succeeded
- `pio run --project-dir firmware/body -e esp32-s3-devkitc-1 -e esp32-s3-bringup`: SUCCESS、warning なし
- `pio run --project-dir firmware/body -e esp32-s3-head-link`（実行ごとに生成した dummy 鍵）: SUCCESS
- `pio run -d firmware/head -e xiao_camera_audio`: SUCCESS
- `python3 scripts/sync_body_control_constants.py --check`: `control_constants.h is current`

### 残っているもの

- body と XIAO camera node の実機での pairing、heartbeat、camera frame 受信、暗号化 unicast、channel 一致は未確認です。
- 受信した camera frame を USB serial や operator PC へ渡す経路、受信 frame に応じた body の動作はまだありません。
- body が Wi-Fi STA を使う場合（将来の network 機能）と ESP-NOW の channel 共存は未検討です。

## Sprint 11（2026-12-24）

branch aida/20261224-sprint11-body-max98357a-tts-path。PR #80 merge 後の `main`（02c88f7）から分岐しました。

### body 側 MAX98357A TTS 再生経路と operator PC BodySpeakerTtsSink

- `docs/body-tts-audio-protocol.md` を追加しました。operator PC → body の UDP フレーム（magic `ATTS`、version 1、24 byte header、utterance_id、seq、timestamp、sample_rate、channels、bits、payload_len、CRC16-CCITT-FALSE little endian）と、START / PCM / END / STOP の意味、body 側の状態遷移を定義しています。音声は 16 kHz / mono / 16-bit、20 ms = 320 sample = 640 byte です。
- `firmware/body/core/tts_audio_player.{h,cpp}` を追加しました。Arduino に依存しない C++17 で、decoder と検証、固定長 jitter buffer（heap 不使用）、発話の状態遷移、barge-in STOP での buffer flush と 5 ms ramp down、取り消し済み発話の遅延 packet の拒否、gain と int16 飽和、`I2S_CHANNEL_FMT_RIGHT_LEFT` 向け mono → stereo 変換、underrun 検出と無音埋め、telemetry counter を持ちます。
- `firmware/body/tests/test_tts_audio_player.cpp`（23 件）と、相互運用 test 用の host decoder CLI `firmware/body/tools/tts_audio_decode.cpp` を追加し、`firmware/body/Makefile` の `test` / `test-sanitized` に組み込みました。
- `firmware/body/esp32/esp32_tts_audio.{h,cpp}` と `esp32/tts_audio_sources.cpp` を追加しました。opt-in env `esp32-s3-tts-audio`（`esp32-s3-devkitc-1-diff` を extends、`-DAIDA_BODY_TTS_AUDIO=1`）でのみ build されます。I2S は `production_peripherals.cpp` と同じ I2S_NUM_0、16 kHz、16-bit、`I2S_CHANNEL_FMT_RIGHT_LEFT`、BCLK GPIO13 / LRC GPIO14 / DIN GPIO15（`board_config.h`）を使い、driver を二重に install しません。`main.cpp` への組み込みは `#if defined(AIDA_BODY_TTS_AUDIO)` で囲んだので、既存 env の build は変わりません。UDP 受信は `-DAIDA_BODY_TTS_UDP=1` のときだけで、SSID/password は build 環境から渡します。
- `simulation/drive3d/firmware.py` の `excluded` に `tts_audio_player.cpp` を追加しました。
- `scripts/aida_body_speaker_sink.py` を追加しました。wire format の encoder / decoder、Sprint 7 の `TtsSink` を実装する `BodySpeakerTtsSink`（WAV directory、合成 command、tone fallback、先行送信付きの pacing、barge-in STOP の 3 回送信）、loopback self-test CLI を持ちます。
- `scripts/aida_audio_pipeline.py` に `--tts-mode body-udp` と `--body-tts-host` / `--body-tts-port` / `--body-tts-wav-dir` / `--body-tts-synth-command` を追加しました。既存の `mock` / `command` / `none` は変わりません。
- `tests/test_aida_body_speaker_sink.py`（30 件）を追加しました。codec の往復と golden byte、WAV 送信と pacing、完了、barge-in、合成 command、Python → C++ decoder の相互運用（再生 sample の一致、拒否理由の一致、STOP、順不同と gain）、pipeline 統合を確認します。
- `firmware/body/README.md` に body speaker TTS 再生の節を追加しました。

### 検証

2026-12-24 にこの working tree で実行した結果です。

- `make -C firmware/body test`: 制御 test 64 件 PASS、head link test 17/17 PASS（168 checks）、TTS audio test 23/23 PASS（890 checks）。warning なし
- `make -C firmware/body test-sanitized`: 同じく全件 PASS。ASan / UBSan の報告なし
- `pio run --project-dir firmware/body -e esp32-s3-devkitc-1 -e esp32-s3-bringup -e esp32-s3-tts-audio`: 3 env とも SUCCESS、warning なし。`PLATFORMIO_BUILD_FLAGS="-DAIDA_BODY_TTS_UDP=1"` でも `esp32-s3-tts-audio` は SUCCESS
- `python3 scripts/sync_body_control_constants.py --check`: `control_constants.h is current`
- `ruff check scripts/ tests/ simulation/`: All checks passed
- `pytest -q`: 335 passed、1 skipped（drive3d の GPU compile test、opt-in）。`tests/test_drive3d_simulation.py` は 11 passed
- `python scripts/aida_body_speaker_sink.py --self-test`: `ok: true`

### 残っているもの

- 実機 body での UDP 受信、MAX98357A と LF-K2828B112A での再生、通常声量の測定（hardware 待ち）。
- 実機での Wi-Fi STA と ESP-NOW の channel 共存。
- 実際の TTS 合成 engine との接続。

## Sprint 12（2026-12-24）

branch aida/20261224-sprint12-asr-tts-adapters-and-e2e-harness。PR #81 merge 後の `main`（ade657b）から分岐しました。

### 差し替え可能な ASR / 日本語 TTS 合成 adapter と localhost E2E harness

- `scripts/aida_asr_adapters.py` を追加しました。`OpenAiWhisperAsrEngine`（16 kHz mono 16-bit WAV の multipart upload、`language=ja`、key は `OPENAI_API_KEY` 環境変数のみ）と `HttpJsonAsrEngine`（ローカル / 任意の HTTP ASR server へ multipart または raw WAV を POST し `{"text": ...}` を読む）を持ちます。どちらも Sprint 7 の `transcribe(item) -> Transcript` を実装し、標準 library だけで動きます。
- `scripts/aida_tts_synthesizers.py` を追加しました。`VoicevoxTtsSynthesizer`（`/audio_query` → `/synthesis`、既定 speaker 3）と `OpenAiTtsSynthesizer`（`/v1/audio/speech`、`wav` / `pcm`）が 16 kHz mono 16-bit PCM を返します。24 kHz や stereo の WAV は downmix と線形 resample で変換します。
- `scripts/aida_body_speaker_sink.py` の `BodySpeakerTtsSink` に任意の `synthesizer` を追加しました。音声の選択順は WAV directory → 合成 command → synthesizer → tone fallback で、synthesizer なしの既定動作は変わりません。
- `scripts/aida_audio_pipeline.py` に `--asr-mode mock|openai|http`、`--asr-url`、`--asr-model`、`--asr-language`、`--asr-timeout-s`、`--asr-http-upload`、`--body-tts-engine fallback|voicevox|openai`、`--voicevox-url`、`--voicevox-speaker`、`--openai-tts-url`、`--openai-tts-model`、`--openai-tts-voice`、`--openai-tts-format`、`--tts-timeout-s` を追加しました。既定値では従来の動作のままです。
- `scripts/aida_demo_e2e_harness.py` を追加しました。localhost の mock ASR / mock VOICEVOX、頭部音声 UDP、VAD、HTTP ASR、in-process の判断 server、VOICEVOX 合成、`BodySpeakerTtsSink`、`ATTS` 受信、C++ `tts_audio_decode` による再生確認、2 ターン目の barge-in を通し、JSON summary を出します。
- `tests/test_aida_asr_tts_adapters.py` と `tests/test_aida_demo_e2e_harness.py` を追加し、`docs/tabletop-demo-runbook.md` に実行方法と設定を書きました。

### 検証

2026-12-24 にこの working tree で実行した結果です。

- `ruff check scripts/ tests/ simulation/`: All checks passed
- `pytest -q`: 382 passed、1 skipped（新規 47 件: adapter 41 件、E2E harness 6 件）
- `python scripts/aida_demo_e2e_harness.py`: exit 0、`ok: true`、`barge_in_verified: true`、`cpp_decoder: prebuilt`。1 ターン目は ATTS 272 frame（START 1 / PCM 270 / END 1）で C++ 再生 sample が送信 PCM と一致、2 ターン目は PCM 7 frame の後に STOP 3 frame、C++ 側 `utterances_interrupted: 1`
- `make -C firmware/body test` / `test-sanitized`: TTS audio test 23/23 PASS（890 checks）、head link test 17/17 PASS（168 checks）、制御 test も PASS。firmware は変更していません

### 残っているもの

- 実際の VOICEVOX engine、OpenAI API、ローカル ASR server との接続確認（mock server のみで検証）。
- 実機の MAX98357A / speaker での再生と通常声量の測定。
- pipeline CLI は終了時に sink を閉じるため、再生中の body-udp 発話には STOP が送られます（Sprint 11 からの動作）。

## Sprint 13（2026-12-24）

branch aida/20261224-sprint13-camera-bridge-and-unified-demo。PR #82 merge 後の main（a62a32b）から分岐しました。

### body → operator PC カメラ映像ブリッジ（ACAM）

- firmware/body/core/camera_bridge_packetizer.{h,cpp} を追加しました。Sprint 10 の head link が再構成した JPEG フレームを、40 byte ヘッダー + payload + CRC16 trailer の UDP chunk（magic ACAM、既定 port 47020、既定 payload 1200 byte、フレーム上限 96 KiB）に分けます。各 chunk はフレーム全体の CRC32 と frame id、offset を持つので、欠落、順序入れ替わり、重複があっても受信側で再構成できます。Arduino に依存しない C++17 です。
- firmware/body/tests/test_camera_bridge_packetizer.cpp（golden byte 列、複数 chunk の往復、上限、拒否、送信失敗時の連番、decode 拒否）と、host 用送出 tool firmware/body/tools/camera_bridge_emit.cpp（決定的な mock フレーム、欠落・重複・破損・順序入れ替えの注入、--udp 送信）を追加しました。
- opt-in の ESP32-S3 adapter firmware/body/esp32/esp32_camera_bridge.{h,cpp} と camera_bridge_sources.cpp を追加し、PlatformIO env esp32-s3-camera-bridge（esp32-s3-head-link を extends）を追加しました。UDP 送信は -DAIDA_BODY_CAMERA_BRIDGE_UDP=1 と build 環境の Wi-Fi SSID / password、operator PC の IPv4 で有効になり、値は commit していません。default_envs は変えていません。
- scripts/aida_camera_receiver.py を追加しました。ACAM の encode / decode、フレーム再構成（CRC16 と CRC32 の検証、timeout）、mock sender、--listen / --send-mock / --self-test の CLI を持ちます。tests/test_aida_camera_receiver.py は 34 件です。
- simulation/drive3d/firmware.py の host 共有 library build から camera_bridge_packetizer.cpp を除外しました（head link、TTS と同じ扱い）。
- 仕様は docs/camera-bridge-protocol.md に書きました。

### 動作・音声・カメラの統合 E2E demo

- scripts/aida_unified_demo.py を追加しました。scripts/demo/first_meeting_scenario.json の初対面シナリオ 8 ターンを、外部 network と hardware なしで通します。
  - 各ターン: 模擬頭部音声（AIDA）を localhost UDP で送り、Sprint 8 receiver → energy VAD → localhost mock HTTP ASR → in-process の Facilitator 判断 server へ入れます。シナリオの silence / laughter event も入れます。
  - 判断点（ターン 1、4、6、8）: 判断を両方の出力へ渡します。動作と首振りは serial bridge の plan_sequence / send_plan で、メモリ内の Sprint 2 no-ToF body（tof_en=0、software travel bound latch、bound= telemetry、RESET 解除）へ送ります。日本語の返答は mock VOICEVOX → BodySpeakerTtsSink で ATTS UDP frame にし、localhost で受信して Python で framing を確認し、C++ tts_audio_decode で再生結果を照合します。
  - ターン 4 の返答中に参加者が話し始めた状況を作り、STOP（barge-in flag）送出、END なし、STOP 後の PCM なし、C++ 側の utterances_interrupted を確認します。
  - 同じ実行中に、C++ camera_bridge_emit が localhost へ送る ACAM mock フレーム 3 枚を aida_camera_receiver で再構成し、元のフレームと byte 単位で一致することを確認します。
  - JSON summary を出し、成功なら exit 0 です。
- tests/test_aida_unified_demo.py（9 件）を追加しました。

### 検証

2026-12-24 にこの working tree で実行した結果です。

- ruff check scripts/ tests/ simulation/: All checks passed
- pytest: 425 passed、1 skipped（drive3d の GPU compile test、opt-in）。Sprint 12 時点の 416 passed から 9 件増え、camera receiver の 34 件と unified demo の 9 件を含みます
- make -C firmware/body test: body 制御 64 件 PASS、camera bridge 8/8 PASS（188 checks）、TTS audio 23/23 PASS（890 checks）、head link 17/17 PASS（168 checks）
- make -C firmware/body test-sanitized: 同じ結果で PASS、ASan / UBSan の報告なし
- python scripts/aida_unified_demo.py: exit 0、ok: true、motion_commands_executed: true、audio_turns_verified: true、barge_in_verified: true、camera_frames_verified: true、bound_reset_verified: true。8 ターンすべてで頭部音声 frame の欠落なし、VAD 1 segment、mock ASR の書き起こしがシナリオ文と一致。判断 4 件で motion command 8 件、SERVO 4 件を送り、body error なし。ターン 4 で bound=1（state=fault、brake=1）を検出し、RESET 後に bound=0 を確認。ターン 1 の返答は ATTS 242 frame（START 1 / PCM 240 / END 1）で C++ 再生 sample が送信 PCM と一致、ターン 4 の barge-in は PCM 7 frame の後に STOP 3 frame、C++ 側 utterances_interrupted: 1。カメラは cpp:camera_bridge_emit から 15 datagram を受け、3/3 フレームが完成し byte 一致
- python scripts/aida_camera_receiver.py --self-test: ok: true、frames_completed: 3（1 chunk 欠落のフレーム 1 枚は frames_incomplete: 1）
- pio run --project-dir firmware/body -e esp32-s3-devkitc-1: SUCCESS。-e esp32-s3-camera-bridge（実行ごとに生成した dummy の ESP-NOW 鍵）: SUCCESS。PLATFORMIO_BUILD_FLAGS で UDP 送信を有効にした場合も SUCCESS
- python scripts/sync_body_control_constants.py --check: control_constants.h is current

### 残っているもの

- 実機 body から operator PC への ACAM 転送、Wi-Fi STA と ESP-NOW の channel 共存、実カメラ JPEG での確認（hardware 待ち）。
- 統合 demo の body はメモリ内 mock で、実機 serial と実機 speaker は未接続。
- CI workflow への camera bridge test の追記は、workflow scope の制約のため行っていません。

## Sprint 14（2026-12-24）

branch aida/20261224-sprint14-wifi-control-bridge。Sprint 13 を含む main（2664728）から分岐しました。

### operator PC → body Wi-Fi UDP control bridge

- `firmware/body/core/wifi_control_bridge.{h,cpp}` を追加しました。Arduino に依存しない C++17 core が datagram framing、sequence 番号、任意 token、malformed/oversize 入力、link watchdog、Wi-Fi disconnect を扱います。形式は `[#<seq> ][@<token> ]<command line>` で、1 datagram に 1 command、上限 192 byte です。応答行には request に sequence があれば `#<seq> ` を付けます。
- token は定時間比較し、不一致または欠落では command を実行せず `error unauthorized` を返します。token 自体は応答へ出しません。既定 1500 ms の watchdog または Wi-Fi disconnect で 1 回だけ link loss を出し、caller が `controller.stopMotion()`、manual velocity clear、`manual_velocity_active=false` を実行します。有効な datagram が session を再開しますが、動きは自動再開しません。
- `firmware/body/esp32/main.cpp` の command handler を `handleCommandLine(char*, Print&)` へ分離し、USB serial と UDP が同じ解釈と応答を使うようにしました。周期 telemetry は従来どおり USB serial にだけ出します。UDP 経路では `YAWBENCH` と `WHEELBENCH` を `error bench commands disabled on wifi` で拒否します。
- opt-in PlatformIO env `esp32-s3-wifi-control` を追加しました。production 1/18 layout（differential2、no-ToF）を継承し、port 47030 を使います。SSID、password、token は `PLATFORMIO_BUILD_FLAGS` の build 環境だけから渡します。`firmware/body/secrets.env.example` を追加し、`firmware/body/secrets.env` を gitignore へ入れました。
- TTS UDP、camera UDP、ESP-NOW head link、body control を 1 つに入れる coexistence compile env `esp32-s3-wireless-demo` も追加しました。optional adapter は `esp32_wifi_station.h` の one-shot Wi-Fi STA starter を共有します。ESP-NOW channel と infrastructure Wi-Fi channel の衝突は compile では解決できないため、実機確認項目です。
- host test `firmware/body/tests/test_wifi_control_bridge.cpp` と、同じ core を使う UDP emulator `firmware/body/tools/wifi_control_body_emu.cpp` を `firmware/body/Makefile` の `test` / `test-sanitized` / `wifi-control-tool` へ組み込みました。

### operator PC transport、mock、preflight

- `scripts/body_udp_transport.py` を追加しました。`write(bytes)`、`read(n)`、`in_waiting`、`close()` の pyserial 型 interface、sequence 番号、300 ms `STATUS` keepalive、受信 buffer、link state、idempotent query の timeout/retry、単発 command CLI を持ちます。token は `AIDA_BODY_CONTROL_TOKEN` 環境変数から読み、ログへ出しません。
- `scripts/aida_mock_udp_body.py` を追加しました。localhost の mock body が production `STATUS`（`tof_en=0 servo_ready=1 bound=0`）、`VEL` 1 秒 deadman、link-loss stop、token reject、packet loss、silent mode を再現します。
- `scripts/body_serial_bridge.py`、`scripts/aida_demo_runner.py`、`scripts/aida_preflight.py` に `--transport serial|udp`、`--body-host`、`--body-port`（既定 47030）を追加しました。serial の既定動作は変えていません。preflight の live UDP check は 1 回の `STATUS` で `tof_en=0`、`servo_ready=1`、`bound=0` を確認し、timeout または値不一致を FAIL にします。
- `tests/test_body_udp_transport.py` を追加しました。`VEL` / `SERVO` / `STOP` / `ESTOP` / `STATUS` round trip、token reject、deadman、PC silence による link-loss stop と再接続、packet loss retry、bridge CLI、runner live UDP、preflight PASS/FAIL、C++ emulator interop を localhost で確認します。

### docs

- `docs/body-wifi-control-bridge.md` を追加し、datagram、port、認証、watchdog、build/flash、PC usage、ESP-NOW 共存リスク、実機未確認項目を書きました。
- `docs/tabletop-demo-runbook.md` を 2 mode 運用へ更新しました。机上 bring-up は USB serial、球殻を閉じた本番デモは Wi-Fi UDP です。
- `docs/body-serial-bridge.md` と `firmware/body/README.md` に UDP transport への案内を追加しました。

### 検証

2026-12-24 にこの working tree で実行した結果です。

- `ruff check src tests scripts`: `All checks passed!`
- `pytest -o addopts='' -q`: 441 passed、1 skipped、1 warning、4 subtests passed。新規 UDP test 16 件を含む
- `make -C firmware/body test`: body 制御 64 件 PASS、Wi-Fi control 9/9 PASS（52 checks）、camera bridge 8/8 PASS（188 checks）、TTS audio 23/23 PASS（890 checks）、head link 17/17 PASS（168 checks）
- `make -C firmware/body test-sanitized`: 同じく全件 PASS。ASan / UBSan の報告なし
- `cd firmware/body && pio run -e esp32-s3-wifi-control -e esp32-s3-devkitc-1-diff-notof -e esp32-s3-camera-bridge -e esp32-s3-tts-audio -e esp32-s3-wireless-demo`: 5 succeeded。credential は shell 環境の dummy 値だけを使い、file へ書いていない。`esp32-s3-wifi-control` は RAM 15.0%（49036 / 327680 byte）、Flash 24.6%（823041 / 3342336 byte）。`esp32-s3-wireless-demo` は RAM 18.8%、Flash 25.0%
- `npm test`: tests 19、pass 19、fail 0

### 残っているもの

- 実 AP への接続、RSSI、UDP 往復遅延、packet loss、球殻内アンテナ影響は未確認です。
- infrastructure Wi-Fi と ESP-NOW head link の channel 共存は未確認です。AP channel 固定または head link 側の追随が必要になる可能性があります。
- token 有り firmware の実機起動時間、reconnect 時間、link loss での実車輪停止距離は未確認です。
- TTS、camera、body control を同時に流した場合の実機 CPU 負荷と UDP drop は未確認です。
- robot から server への telemetry upload はまだありません。

## マイルストーン

日付はすべて JST です。根拠となる実測がまだないため、各日付は提案です。

| 目標日 | マイルストーン | 合格条件 |
| --- | --- | --- |
| 2026-12-24 | 発注確定（提案） | 2026-12-23 確定構成どおりに発注され、納期と代替品有無を記録する |
| 2027-01-05 | 部品受入（提案） | 9538、9642、2749、6006、MNT0578、XIAO 周辺、機構部品を受領し、外観と型番を確認する |
| 2027-01-06 | 電源初回検査（提案） | 無負荷と軽負荷で 5V rail、6.0V rail、GND 共通、逆接続保護、ヒューズを確認する。9642 は負荷接続前に 6.0V 実測を合格する |
| 2027-01-07 | body bring-up（提案） | motor、encoder、IMU、neck servo の BRINGUP_RESULT を取得し、方向と符号を記録する |
| 2027-01-08 | no-ToF body 統合（提案） | ToF なしで起動できる production firmware、software travel bounds、operator ESTOP 手順を host test と実機で確認する |
| 2027-01-09 | head XIAO bring-up（提案） | camera capture、ESP-NOW pairing、PDM mic level、battery runtime、brownout 有無を確認する |
| 2027-01-10 | body-head 内部無線（提案） | body peer が heartbeat と camera frame を受信し、head command の ack を確認する |
| 2027-01-11 | server-body live integration（提案） | operator PC が WebSocket decision stream を受け、`decision.reaction` と `remaining_motions` を正しい順で body へ送る。Wi-Fi UDP control の実機往復、watchdog stop、ESP-NOW channel 共存も確認する |
| 2027-01-12 | audio input integration（提案） | XIAO mic 音声が server へ届き、ASR 結果が utterance として Facilitator に入る |
| 2027-01-13 | audio output integration（提案） | server の `tts.speak` から合成音声を作り、MAX98357A と speaker で通常声量再生する |
| 2027-01-14 | motion-audio 結合試験（提案） | decision、身体動作、頭部方向、発話が同一シナリオで連続動作する |
| 2027-01-15 | end-to-end rehearsal 1（提案） | 15分連続運用し、落下、brownout、熱、通信断、音声遅延を記録する |
| 2027-01-16 | 修正と rehearsal 2（提案） | rehearsal 1 の重大不良を修正し、30分連続運用する |
| 2027-01-17 | final rehearsal と freeze（提案） | デモ手順どおりに通し、充電、予備 cable、ESTOP 役割、復旧手順を確定する |
| 2027-01-18 13:00 | demo | 卓上で live demo を実施する |

## ログ

### 2026-12-24

- Sprint 14: operator PC → body Wi-Fi UDP control bridge、Python transport/mock/preflight、C++ emulator interop、2 mode runbook を追加した。
- Sprint 13: body → operator PC カメラ映像ブリッジ（ACAM protocol、C++ packetizer、opt-in ESP32-S3 adapter、Python receiver）と、動作・音声・カメラを通す統合 E2E demo `scripts/aida_unified_demo.py` を追加した。
- Sprint 11: body 側 MAX98357A TTS 再生経路（protocol、C++ core、opt-in ESP32-S3 adapter）と operator PC `BodySpeakerTtsSink`、`--tts-mode body-udp` を host test 付きで追加した。PR は作成していない。
- Sprint 10: body 側 ESP-NOW peer（pairing、heartbeat、camera frame 受信）とホストテスト・ESP32-S3 アダプタを追加した（CI workflow 追記は `workflow` scope 制約のため分離）。
- Sprint 9: head firmware の音声フレーム encoder と streaming 状態機械、XIAO PDM mic の UDP sender（opt-in `xiao_camera_audio`）、host test、Python decoder との相互運用 test を追加した。PR は作成していない。
- Sprint 8: `scripts/aida_head_audio_receiver.py`、`tests/test_aida_head_audio_receiver.py`、`docs/head-audio-protocol.md`、`docs/pr-review-checklist-20261224.md` を追加した。PR は作成していない。
- Sprint 7: `scripts/aida_audio_pipeline.py`、`tests/test_aida_audio_pipeline.py`、`docs/operator-audio-pipeline.md` を追加し、runner に `--tts-mode` / `--wav-input` / `--audio-fixture` を追加した。PR は作成していない。
- Sprint 6: `scripts/aida_preflight.py`、`tests/test_aida_preflight.py`、`docs/tabletop-demo-runbook.md` を追加した。PR は作成していない。
- Sprint 5: `scripts/aida_ws_client.py`、`scripts/aida_mock_ws_server.py`、runner の `--ws-url`、15 件の test、`docs/operator-ws-client.md` を追加した。PR は作成していない。
- Sprint 4: `scripts/bringup_preflight.py`、synthetic bring-up log、servo trim sample、25件の test、`docs/bringup-preflight.md` を追加した。PR は作成していない。
- Sprint 3: bridge に `SERVO` 出力、neck angle aliases、gaze map、±60deg clamp、telemetry parser、bound latch tracker、opt-in auto reset を追加した。
- `scripts/aida_demo_runner.py` と `scripts/demo/first_meeting_scenario.json` を追加し、in-process server decision、decision replay、dry-run、mock、live transport、JSON Lines log を実装した。
- `tests/test_body_serial_bridge.py` を拡張し、`tests/test_aida_demo_runner.py` を追加した。bound latch から `RESET` recovery への mock E2E を確認した。
- `docs/body-serial-bridge.md` を Sprint 2/3 仕様へ更新し、software travel bound が未実装という古い記述を修正した。

### 2026-12-23

- baseline を PR #76 `devin/20261223-bb8-head-no-display` に置いた。
- open PR 数を監査値 34 件から実測値 29 件へ修正した。`gh pr list --state open --limit 100` で確認した。
- PR #75 と PR #58 は PR #76 の祖先、power carrier chain #68 -> #73 -> #74、neck servo PR #50/#53、audio/network PR #52/#54/#55/#57/#59/#62 は祖先でないことを `git merge-base --is-ancestor` で確認した。
- PR #74 が ILF-18-5A と XT30 の現行 volume への実装を証明できなかったことを PR 本文で確認した。
- owner decision として、LCD-less head、ToF なし、Switch Science の split-rail 電源、MAX98357A、USB-C Li-Ion charger、MNT0578 を記録した。
- server decision を body USB serial へ変換する `scripts/body_serial_bridge.py` を追加した。dry-run、JSON/JSON Lines input、manual velocity keepalive、skip 報告、serial 送信を持つ。
- `tests/test_body_serial_bridge.py` を追加し、22 件の unit test と CLI test を通した。
- `docs/body-serial-bridge.md` を追加し、mapping、HTTP/WebSocket extraction、安全制限を記録した。
- ToF なし構成では現行 body firmware が invalid ToF を縁検知として扱い、motion を override する見込みであることをコードで確認した。
- production `firmware/body/esp32/main.cpp` に neck servo 出力がないことを確認した。
- Sprint 2: no-ToF build flag AIDA_DISABLE_TOF_SAFETY、software safety guard（速度 0.5 倍、走行範囲 0.15 m latch、ACTION 3000 ms 上限）、PR #50/#53 の首振りサーボと2輪差動レイアウトの移植を行った。

## 次のタスク

1. Sprint 4 / hardware bring-up の具体例に挙げた、purchase/electrical 文書追随、部品受入、6.0V rail 調整、no-ToF firmware 実機起動、BRINGUP_RESULT 取得を行う。
2. 実機 log を `bringup_preflight.py analyze --strict` で確認し、`SERVO` と `YAWBENCH` の実測値から neck servo direction/pulse offset、`yaw_rate_to_wheel_delta`、software travel bound の半径を確定する。
3. （Sprint 5 で host/mock 実装済み。実サーバー・実機での確認が残る）operator PC 向け live WebSocket client を作り、外部 server への認証、再接続、`decision.reaction` 即時実行、最終 `decision.remaining_motions` 続行を自動化する。Sprint 3 の runner は in-process HTTP decision と replay までをカバーしている。
4. （Sprint 6 で作成済み。実機での手順確認が残る）卓上 demo の operator runbook（`docs/tabletop-demo-runbook.md`）と operator PC preflight（`scripts/aida_preflight.py`）を実機 bring-up と rehearsal で使い、結果を runbook へ反映する。
5. （Sprint 10 で body 側 ESP-NOW peer を host test 付きで実装済み。実機確認が残る）`esp32-s3-head-link` を body に書き込み、XIAO camera node と pairing、heartbeat、camera frame 受信を確認する。続けて、受信した camera frame を operator PC へ渡す経路を検討する。
6. （Sprint 7 で operator PC 側の WAV 再生、Mock ASR、utterance 送信、TTS sink と割り込み停止の土台を実装済み。Sprint 8 で頭部音声フレーム形式と operator PC 受信・mock 送信を実装済み。Sprint 9 で head firmware 側の送信実装を host test 付きで追加済み）次は XIAO 実機での PDM mic 録音と UDP 送信の確認、録音レベル確認、実 ASR エンジン接続を行う（2027-01-12 milestone）。
7. （Sprint 11 で body 側 TTS 再生コア、opt-in ESP32-S3 adapter、operator PC `BodySpeakerTtsSink` と `--tts-mode body-udp` を host/offline で実装・検証済み。実機確認が残る）（2027-01-13 milestone）実際の TTS 合成 engine を接続し、実機の MAX98357A と LF-K2828B112A speaker で通常声量を実測する。Sprint 7 の `CommandTtsSink` / `MockTtsSink` を接続先の差し替え点として使う。
8. head 実重量、camera 消費電流、brownout、頭部 battery runtime、MNT0578 の保持力と横力を実測する。
