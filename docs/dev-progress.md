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
| body firmware | 一部実装 | `firmware/body/core/body_controller.cpp`、`firmware/body/core/motion_primitives.cpp`、`firmware/body/tests/test_body_control.cpp`、`firmware/body/esp32/main.cpp` | 制御 core と USB serial bench は host test 済み。Sprint 2 で PR #50/#53 の 2輪差動レイアウト（esp32-s3-devkitc-1-diff）と HS-5065MG 首振りサーボ出力を `firmware/body/esp32/main.cpp` へ移植した。no-ToF build も追加した。既定 env は cross4 prototype のまま。サーボ方向、yaw coupling、実機動作は未検証 |
| head XIAO firmware | 一部実装 | `firmware/head/src/camera_node/main.cpp`、`firmware/head/lib/aida_embedded/src/espnow_link.cpp`、`firmware/head/docs/wire-protocol.md`、`firmware/head/platformio.ini` | XIAO camera node、camera fragmentation、ESP-NOW transport はある。PDM microphone の音声転送はない。実機 camera power、brownout、質量、磁気保持は未検証 |
| server decision layer | 実装済み | `src/aida_server/api.py`、`src/aida_server/facilitator.py`、`src/aida_server/jev.py`、`src/aida_server/models.py`、`tests/test_api.py`、`tests/test_pipeline.py` | HTTP/WebSocket API、2段階 decision stream、fallback、participant memory は実装済み。外部 LLM 接続の実測性能はデモ前に再確認する |
| body から head への ESP-NOW | 一部実装だがエンドツーエンドは未成立 | head 側は `firmware/head/lib/aida_embedded/src/espnow_link.cpp`、body 側に対応実装がないことは `firmware/body/` の `espnow` 検索で確認 | body 側 peer、pairing、camera control、heartbeat 受信、camera frame reassembly がない |
| robot から server への link | 一部実装 | `scripts/body_serial_bridge.py`、`tests/test_body_serial_bridge.py`、`src/aida_server/api.py` | server decision をファイルまたは stdin から body serial へ変換できる。live WebSocket client、認証、再接続、server からの直接受信、robot 側 telemetry upload はない |
| audio path | 未実装 | `src/aida_server/asr.py` は ASR テキストからの keyword 抽出、`src/aida_server/tts.py` は `tts.speak` 計画だけ。`firmware/head/README.md` と `docs/hardware-bringup-2026-12-09.md` は mic 転送未実装と記録 | XIAO PDM mic 取り込み、無線転送、server 音声 ingest、ASR 引擎、TTS 合成、body への転送、MAX98357A 再生がない |
| hardware bring-up | 一部実装 | `firmware/body/esp32/bringup_main.cpp`、`firmware/body/esp32/bringup_config.h`、`docs/hardware-bringup-2026-12-09.md`、`measurements/templates/` | 手順と BRINGUP_RESULT 出力はある。実部品未到着のため配線、方向、電源、磁気保持、走行の実測は未完了。XIAO bring-up firmware に mic 確認 command はない |
| purchase | 一部完了 | `docs/aida-production-purchase-decision-2026-12-22.xlsx`、`docs/aida-purchase-university-handoff-2026-12-22.md`、この文書の 2026-12-23 確定構成 | 2026-12-23 owner decision は確定済み。既存 purchase/electrical 文書の追随、発注、納期確認、受入検査は未完 |

## 重要な gap

### ToF なし構成と現行 body firmware の衝突

`firmware/body/esp32/esp32_board_hal.cpp` では、`Esp32BoardHal::begin()` が `beginTof()` の成功を要求します。`beginTof()` は 1 個でも VL53L4CD の初期化または ranging 設定に失敗すると `false` を返します。`firmware/body/esp32/main.cpp` は `aida body sensor init failed: ...` をシリアルに出力しますが、`loop()` では引き続き `firmware.update()` を呼びます。

`readTof()` は `tof_ready_` が false だと即座に `false` を返します。`firmware/body/core/body_firmware.cpp` はこの場合 `SensorFrame.tof` を default の invalid 配列のままにします。`firmware/body/core/tof_safety.h` の `invalid_triggers_edge` は true が既定です。したがって ToF を外したまま現行 firmware を動かすと、縁検知として braking/hold override が入り、motion command は事実上無効化されると判断できます。1/18 構成で body firmware を使うには、別タスクで no-ToF 構成を明示し、代わりの software travel bounds と運用手順を実装する必要があります。

Sprint 2（2026-12-23）で、この衝突を build flag で切り替える no-ToF mode を追加しました。詳細は下の「Sprint 2」を参照してください。

### neck servo 出力の欠落

`firmware/body/esp32/bringup_main.cpp` と `bringup_config.h` には HS-5065MG 用の `SERVO` 確認経路があります。一方、production 側の `firmware/body/esp32/main.cpp` には servo、neck、HS-5065MG に対応する出力がありません。`turn_to` または `head_yaw_rate_dps` を首振りへ分配する実装は、この branch にはまだありません。

Sprint 2（2026-12-23）で、PR #50/#53 の首振りサーボ core と GPIO12 出力を production main.cpp へ移植しました。

### LCD-less head に対する server command の非対応

server の `dim_face` と `restore_face` は LCD を前提にした表現です。量産頭部には LCD がないため、`scripts/body_serial_bridge.py` はこれらを serial line へ変換せず skip します。頭部の表情または状態提示が必要なら、別の非可視化手段を決める必要があります。

## Sprint 2（2026-12-23）

branch aida/20261223-sprint2-no-tof-and-neck-servo。Sprint 1 の aida/20261223-progress-and-integration-plan（24ed6b6）から分岐しました。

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
| 2027-01-11 | server-body live integration（提案） | operator PC が WebSocket decision stream を受け、`decision.reaction` と `remaining_motions` を正しい順で body へ送る |
| 2027-01-12 | audio input integration（提案） | XIAO mic 音声が server へ届き、ASR 結果が utterance として Facilitator に入る |
| 2027-01-13 | audio output integration（提案） | server の `tts.speak` から合成音声を作り、MAX98357A と speaker で通常声量再生する |
| 2027-01-14 | motion-audio 結合試験（提案） | decision、身体動作、頭部方向、発話が同一シナリオで連続動作する |
| 2027-01-15 | end-to-end rehearsal 1（提案） | 15分連続運用し、落下、brownout、熱、通信断、音声遅延を記録する |
| 2027-01-16 | 修正と rehearsal 2（提案） | rehearsal 1 の重大不良を修正し、30分連続運用する |
| 2027-01-17 | final rehearsal と freeze（提案） | デモ手順どおりに通し、充電、予備 cable、ESTOP 役割、復旧手順を確定する |
| 2027-01-18 13:00 | demo | 卓上で live demo を実施する |

## ログ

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

1. 2026-12-23 確定構成へ purchase/electrical 文書を追随させる。特に D24V22F6 と RobotShop 前提の記述を、9642 adjustable 6.0V と Switch Science 前提へ更新する。
2. Sprint 3 候補: audio MAX98357A 再生経路（現状の TONE は配線確認用）、live WebSocket client から scripts/body_serial_bridge.py への接続、2026-12-23 確定構成への電装・BOM 文書の追随。no-ToF 走行範囲制限値の実機調整と operator runbook も残る。Sprint 2 で no-ToF configuration、software travel bound、2輪差動 output、neck servo 出力は host test と PlatformIO build まで実施済み。
3. yaw coupling を `YAWBENCH` で実測し、`yaw_rate_to_wheel_delta` を設定する。未測定のまま `turn_to` の頭部方向制御を成功扱いにしない。
4. operator PC 向け live WebSocket client を作り、`decision.reaction` の即時実行と最終 `decision.remaining_motions` の続行を自動化する。
5. body 側 ESP-NOW peer を実装し、XIAO camera node と pairing、heartbeat、camera frame 受信を確認する。
6. XIAO PDM mic の録音レベル確認、無線転送、server audio ingest、ASR 引擎接続を実装する。
7. TTS 合成と body/speaker 側再生経路を実装し、MAX98357A で通常声量を実測する。
8. head 実重量、camera 消費電流、brownout、頭部 battery runtime、MNT0578 の保持力と横力を実測する。
9. 電源 6.0V rail の調整手順と受入検査 record を作り、9642 を負荷接続前に 6.0V へ合わせる。
10. 卓上 demo の operator runbook を作り、ESTOP、充電、通信切断時の復旧、software travel bounds の設定値を明記する。
