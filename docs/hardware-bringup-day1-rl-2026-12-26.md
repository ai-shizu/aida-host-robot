# AIDA 実機 Day-1 ブリングアップ手順（RL ポリシー版・2026-12-26）

部品到着直後に、迷わず上から順に確認するための手順です。対象部品:

- Waveshare ESP32-S3 開発ボード（本体）
- ICM-42688 IMU
- MG12A06E-060310-50 エンコーダ付きギアモーター ×2
- HS-5065MG マスト（首振り）サーボ
- KYOKEI φ15×3 mm N35 磁石（頭部保持）
- Pololu 32×7 mm シリコンタイヤ

既存の単体確認手順は [hardware-bringup-2026-12-09.md](hardware-bringup-2026-12-09.md)、ログ解析は [bringup-preflight.md](bringup-preflight.md)、RL コマンド仕様は [firmware/body/rl_policy/README.md](../firmware/body/rl_policy/README.md) を参照してください。

## 安全

1. 最初は球殻を外し、駆動輪を浮かせた状態で行う。
2. 手元に USB ケーブルを抜ける状態を保つ。ソフト停止は `RL off` → `STOP`、非常停止は `ESTOP`（復帰は `RESET`）。
3. RL は起動時 manual が既定。`RL on` を明示的に送るまでポリシーは動かない。
4. RL の指令ウォッチドッグは 2 秒。`RL goal` / `RL speed` / `RL head` / `RL on` が 2 秒途切れると安全停止がラッチされる。ホスト側ツールは 0.7 秒ごとに `RL speed` を送って維持する（`RL goal` を再送するとオドメトリ原点がリセットされるため使わない）。
5. 学習ポリシーはまだ Run #10 の学習前（Run #4〜#9 は成功 1/14）。`RL on` しても「ほぼ動かない」「目標で止まらない」場合はハード故障ではなくポリシー側の課題の可能性がある。

## Run #10 仕様（26 次元・2026-12-27 同期）

- 観測は **26 次元**（スロット 23・24 = 相対頭部ヨー指令の sin/cos、スロット 25 = マスト追従誤差 / π）。すべて ESP32 上で測れる信号のみ。
- `RL head <yaw_rad>`: RL 有効化時（または直近の RL goal 時）のオドメトリ座標系での頭部ヨー指令を設定する。角度は ±π に折り返され、オドメトリ原点はリセットしない。非有限値は `error rl head invalid`（RL 中なら安全停止をラッチ）。
- 車輪目標速度の上限は **14.0 rad/s**（車輪半径 16 mm で約 0.224 m/s）。Run #10 で 25 rad/s から下げ、`rl_policy_bridge.h` の `kMotorMaxSpeedRadS = 14.0f` と学習側で一致させている。さらに車輪加速度 30 rad/s² の制限が入る。
- 左右車輪の配置（左 = +y、右 = −y）とギア反射慣性の修正が Run #10 に入っている。ベンチで前進時の左右エンコーダ符号が揃っているかを必ず確認する。

## 0. 到着前の自己診断（ハード不要）

```sh
cd /workspace/aida-bringup-26dim   # ブランチ aida/20261227-bringup-26dim-sync の作業ディレクトリ
PY=/workspace/aida-mjx-rl/.venv/bin/python
$PY scripts/aida_rl_bringup_check.py --dry-run    # 送る予定のコマンド列を表示
$PY scripts/aida_rl_bringup_check.py --loopback   # C++ 本体エミュレータ相手に serial / UDP 両方を自己診断
```

`--loopback` は `g++` で `firmware/body/build/rl_command_body_emu` をビルドし、起動時 manual、RL 開始、`RL head +0.5 / 0.0 rad`、キープアライブ、`RL off`/`STOP` 復帰、2 秒ウォッチドッグ、`ESTOP` 中の `RL on` 拒否を確認します。

## 1. firmware/body の書き込みと疎通

RL ブリッジは 2 輪差動（differential2）専用です。cross4 ビルドでは `RL on` が `cross4_layout` で拒否されます。

```sh
cd firmware/body
PIO=/workspace/aida-venvs/pr76/bin/pio
# 単体 bring-up 用（PINS / MOTOR / ENCODER / IMU / SERVO）
$PIO run -e esp32-s3-bringup -t upload --upload-port /dev/ttyACM0
# 本番 2 輪差動（USB シリアル）
$PIO run -e esp32-s3-devkitc-1-diff-notof -t upload --upload-port /dev/ttyACM0
# Wi-Fi UDP 制御を使う場合（SSID/パスワード/任意トークンは環境変数 PLATFORMIO_BUILD_FLAGS で渡す。リポジトリに書かない）
$PIO run -e esp32-s3-wifi-control -t upload --upload-port /dev/ttyACM0
$PIO device monitor --port /dev/ttyACM0 -b 115200
```

確認:

- シリアルで `HELP` → 一覧に `RL <on|off|goal|speed|head|status>` が出る。
- `RL status` → `rl mode=manual active=0 safe_stop=0 ...` が返る（起動時 manual）。
- Wi-Fi の場合、PC から UDP ping 相当として `STATUS` を送る:

```sh
$PY scripts/body_udp_transport.py --body-host <ESP32のIP> STATUS
$PY scripts/aida_rl_bringup_check.py --udp <ESP32のIP>      # STATUS と RL status のみ。RL は有効化しない
$PY scripts/aida_rl_bringup_check.py --serial /dev/ttyACM0  # USB シリアル版
```

## 2. ベンチでのセンサ確認（球殻なし・車輪を浮かせる）

bring-up 用 firmware（`esp32-s3-bringup`）で行います。

| 項目 | コマンド | 合格の目安 | 記録 |
| --- | --- | --- | --- |
| IMU 認識 | `IMU 1500` | `whoami=0x47`、水平で重力 約1000 mg | `BRINGUP_SAMPLE` / `BRINGUP_CAL` |
| IMU 向き | 水平 → 前傾 → 左傾 | 重力の支配軸と符号が `kImuAccelAxis*` / `kImuAccelSign*` と一致 | 軸・符号 |
| ジャイロ符号 | 正ヨー（上から見て反時計回り）に回す | `gyro_peak_dps` の軸・符号が `kImuGyroAxisZ` / `kImuGyroSignZ` と一致 | 軸・符号 |
| 左エンコーダ | `MOTOR left 0.20 800`、手回し `ENCODER left 2000` | `wiring=ok`、正転で前進方向、`encoder_delta` の符号が設定と一致 | 符号、1 回転カウント |
| 右エンコーダ | `MOTOR right 0.20 800`、手回し `ENCODER right 2000` | 同上。左右で前進時の符号が揃う | 符号、1 回転カウント |
| サーボ | `SERVO 0 700` → `SERVO +25 700` → `SERVO -25 700` → `SERVO 60` / `SERVO -60` | 中心が正面、+が正方向、±60° でマスト・配線・球殻内壁に干渉しない | 中心ずれ、干渉有無 |

左右どちらかの符号が逆なら、RL 観測の車輪速度とオドメトリの向きが反転するので、本番 firmware へ進む前に直します。ログは `scripts/bringup_preflight.py` で解析できます。

## 3. 磁気ヘッド保持とギャップ確認

1. KYOKEI φ15×3 mm N35 から、欠け・メッキ剥がれ・厚みばらつきのないものを選び、頭部とマスト側に使う組み合わせを決める（頭部側・マスト側で計 4 個を使う構成の場合は 4 個とも確認）。
2. 極性（吸着する向き）を確認してから固定する。
3. ノギスで磁石面間の総ギャップを測る。設計公称値は **18.01 mm**。大きく外れる場合はスペーサー・組付けを見直す。
4. 球殻に頭部を載せ、手でゆっくり傾ける。頭部がずれても戻ること、滑って落ちないことを確認する。
5. 手で球殻をゆっくり転がし、頭部が外れない・引きずられないことを確認する。PTFE パッドが球殻に貼り付くようなら当たりと汚れを確認する。
6. 横ずれ量と外れた角度を記録する（シミュレーションの捕捉限界は横ずれ約 20.6 mm）。

## 4. 台上での RL 動作確認（テザー・低速）

本番 2 輪差動 firmware を書き込み、USB をつないだまま行います。最初は車輪を浮かせ、次に球殻を付けて台上で行います。

```sh
# 1) 状態確認（動かない）
$PY scripts/aida_rl_bringup_check.py --serial /dev/ttyACM0

# 2) 短い RL 走行（明示オプトイン）。0.15 m/s、前方 0.25 m のゴール、3 秒で自動停止
$PY scripts/aida_rl_bringup_check.py --serial /dev/ttyACM0 --run-rl --speed 0.15 --goal 0.25 0 0 --duration 3

# Wi-Fi の場合
$PY scripts/aida_rl_bringup_check.py --udp <ESP32のIP> --run-rl --speed 0.15 --goal 0.25 0 0 --duration 3
```

手動で 1 行ずつ送る場合（シリアルモニタ）:

```text
RL status
RL speed 0.15
RL goal 0.25 0 0
RL on
RL status        # rl mode=rl active=1 を確認
RL head 0.5      # 頭部ヨー指令を +0.5 rad（約 +28.6°）へ。マストサーボが追従するか見る
STATUS           # servo_deg を記録
RL head 0        # 正面へ戻す
... 2 秒以内の間隔で RL speed 0.15 を送り続ける ...
RL off           # 通常停止
STOP
ESTOP            # 非常停止。復帰は RESET
```

判断層からの動作を RL に流す場合は `scripts/body_rl_commands.py` の `decision_to_rl_commands(motions, enable_rl=True)` を使います。`enable_rl=False`（既定）では `None` を返し、既存の手動ブリッジ（`ACTION` / `VEL`）のままです。

`aida_rl_bringup_check.py --run-rl` は RL が active になった直後に `RL head 0.5` → `STATUS` → `RL head 0` → `STATUS` を自動で送り、`ok rl head` が返るかを判定します（マストの追従は目視と `servo_deg` で確認）。

見るもの:

- `RL on` が `error rl unavailable reason=...` なら、`missing_inputs`（`goal_not_set`、`missing_inputs`=IMU/エンコーダ無効、`cross4_layout`）を確認。
- 走行中に `safe_stop=1 reason=command_timeout` ならホストのキープアライブが届いていない。
- 頭部の横ずれ、外れ、車輪の空転、進行方向。
- `RL head 0.5` でマスト（頭部）が指令方向へ回り、`RL head 0` で正面へ戻ること。向きが逆・動かない場合はサーボ配線と符号を確認。
- 停止操作（`RL off` / `STOP` / `ESTOP`）で即座に車輪が止まること。

## 5. 実機パラメータ記録テンプレート（sim-to-real 照合用）

| 日付 | 床材 | 総質量 g | バラスト g | 転がし始めに必要な傾き角 deg（転がり抵抗の目安） | 惰行距離 mm（既知速度から） | タイヤ滑り（指令距離 vs 実移動距離） | 0.15 m/s 到達可否 | 停止距離 mm | 頭部最大横ずれ mm | 頭部外れ | メモ |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
|  |  |  |  |  |  |  |  |  |  |  |  |

- 転がり抵抗: 板を少しずつ傾け、球殻が転がり始める角度を 3 回測って平均する。
- タイヤのトラクション: 車輪を浮かせた状態と床上で同じ指令を出し、床上で移動距離が短くなる割合を滑りとして記録する。
- 記録は `measurements/` に保存し、MJX 側の床摩擦・転がり抵抗のランダム化範囲と照合する。
