# bring-up preflight ツール

対象は 2027-01-18 demo 構成です。2輪差動 body、HS-5065MG neck servo、XIAO ESP32S3 Sense head を使います。ToF sensor と LCD display は搭載しません。

`scripts/bringup_preflight.py` は hardware が届く前に使える offline tool です。保存済み serial log の解析、neck servo trim 計算、operator checklist の印刷、必要な場合の serial capture を行います。この tool は実測が済んだことを主張しません。`BRINGUP_CAL` と servo trim の出力は候補値であり、firmware へ採用済みの値ではありません。

## 前提

repo root で実行します。Python 依存は standard library だけです。`capture` だけ pyserial を使います。この sprint の検証環境では次の interpreter を使います。

```sh
PYTHON=/workspace/aida-venvs/pr76/bin/python
```

venv を有効化済みなら `PYTHON=python` でも同じコマンドを実行できます。

## checklist を印刷する

```sh
/workspace/aida-venvs/pr76/bin/python scripts/bringup_preflight.py checklist
/workspace/aida-venvs/pr76/bin/python scripts/bringup_preflight.py checklist --markdown measurements/preflight-checklist.md
```

各項目は `MANUAL` です。checklist を印刷したことは、電源測定、flash、実機確認の完了を意味しません。9538 の 5V rail、負荷接続前の 9642 6.0V 調整、共通 GND、逆接続保護、fuse、保護回路付き 18650 cell、`esp32-s3-bringup`、production `esp32-s3-devkitc-1-diff-notof`、`SERVO`、`YAWBENCH`、0.15 m software travel bound、live demo の順に確認します。

## serial log を capture する

`capture` の既定は read-only です。firmware へコマンドを送りません。

```sh
/workspace/aida-venvs/pr76/bin/python scripts/bringup_preflight.py capture \
  --port /dev/ttyACM0 \
  --output measurements/body-bringup.log \
  --duration-s 30
```

コマンドを送る場合だけ `--send` を明示します。次の例は開始時に `PINS` を 1 回送ります。

```sh
/workspace/aida-venvs/pr76/bin/python scripts/bringup_preflight.py capture \
  --port /dev/ttyACM0 \
  --output measurements/body-pins.log \
  --duration-s 5 \
  --send PINS
```

`--send` は繰り返せます。motor を動かすコマンドの安全性は operator が確認してください。tool が暗黙に `STOP` を送ることはありません。

## serial log を解析する

sample log で output を確認できます。sample は合成データで、実測ではありません。

```sh
/workspace/aida-venvs/pr76/bin/python scripts/bringup_preflight.py analyze \
  scripts/bringup/sample_body_bringup.log \
  scripts/bringup/sample_head_bringup.log \
  scripts/bringup/sample_body_status.log
```

実機 log では body、head、production status の file をまとめて渡せます。

```sh
/workspace/aida-venvs/pr76/bin/python scripts/bringup_preflight.py analyze \
  measurements/body-bringup.log \
  measurements/head-bringup.log \
  measurements/body-status.log \
  --strict \
  --markdown measurements/preflight-report.md
```

machine-readable output が必要なら `--json` を付けます。

```sh
/workspace/aida-venvs/pr76/bin/python scripts/bringup_preflight.py analyze \
  measurements/body-bringup.log \
  --json
```

parser は serial monitor が付ける timestamp、行頭 prefix、CRLF、関係ない行を許容します。`BRINGUP_RESULT`、`BRINGUP_CAL`、`BRINGUP_SAMPLE`、`BRINGUP_PIN`、production `STATUS`、`error` / `warning` 行を読みます。複数 file はコマンド行の順に読み、同じ check が複数ある場合は最後の `BRINGUP_RESULT` を check 判定に使います。すべての `direction=mismatch` は履歴として別に一覧します。

### status の意味

| status | 意味 |
| --- | --- |
| `PASS` | 最新の証拠行が firmware 側の合格条件を満たす。 |
| `FAIL` | `wiring=fail`、`direction=mismatch`、または production `STATUS` の期待値違反がある。 |
| `OBSERVE` | firmware が `observe` を返し、肉眼確認が必要である。neck servo は常にこの扱いになる。 |
| `MISSING` | 対応する測定行がない。未測定を `PASS` にしない。 |
| `NOT_APPLICABLE` | 1/18 構成に搭載しない。ToF と LCD/display の結果は failure にしない。 |

production `STATUS` では最新行を使い、`tof_en=0`、`servo_ready=1`、`bound=0` を期待します。起動行 `tof safety disabled (1/18 no-ToF mode)` は補助情報として扱い、`STATUS` の代わりにはしません。

`error` 行と `warning` 行は report に列挙します。usage error は hardware failure と区別するため、これだけでは `FAIL` にしません。実機 log では operator が内容を確認してください。

### exit code

| exit code | 条件 |
| ---: | --- |
| 0 | `FAIL` がない。`--strict` なしでは `MISSING` だけでは失敗にしない。 |
| 1 | `FAIL` がある。または `--strict` で `MISSING` がある。 |
| 2 | input file、JSON、CSV、または CLI 引数が不正である。 |

## neck servo trim を計算する

まず `SERVO 0`、正角度、負角度で、firmware が指令した角度と実際の頭部角度を記録します。`measured_deg` の符号は、上から見て反時計回りの positive robot yaw を正とします。顔の正面中心を 0 deg とします。

JSON input は list または object にできます。object なら測定時の constants を入れられます。省略時は `firmware/body/esp32/board_config.h` の現行値、center 1500 us、offset 0 us、10 us/deg、direction +1、pulse range 500..2400 us、angle range ±60 deg を使います。

```json
{
  "constants": {
    "kNeckServoCenterPulseUs": 1500,
    "kNeckServoZeroOffsetPulseUs": 0,
    "kNeckServoPulseUsPerDegree": 10.0,
    "kNeckServoDirectionSign": 1
  },
  "observations": [
    {"commanded_deg": 0, "measured_deg": 2.5},
    {"commanded_deg": 25, "measured_deg": 27.0},
    {"commanded_deg": -25, "measured_deg": -22.0}
  ]
}
```

CSV では `commanded_deg` と `measured_deg` 列が必要です。任意列 `center_pulse_us`、`zero_offset_pulse_us`、`pulse_us_per_degree`、`direction_sign`、`min_pulse_us`、`max_pulse_us`、`min_angle_deg`、`max_angle_deg` を全行で同じ値で入れられます。

計算を実行します。

```sh
/workspace/aida-venvs/pr76/bin/python scripts/bringup_preflight.py servo-trim \
  scripts/bringup/servo_trim_sample.json
```

JSON output は次で出ます。

```sh
/workspace/aida-venvs/pr76/bin/python scripts/bringup_preflight.py servo-trim \
  scripts/bringup/servo_trim_sample.json \
  --json
```

firmware の pulse 式は次です。

```text
pulse = center + offset + sign * angle * us_per_degree
```

tool はこの符号規約を `firmware/common/bringup_report.h` と `production_peripherals.cpp` に合わせます。`SERVO 0` の直接観測から center error を取り、最終 direction sign と us/deg を使って `kNeckServoZeroOffsetPulseUs` の絶対値を計算します。正と負の両方の角度観測がある場合は、least-squares slope から `kNeckServoPulseUsPerDegree` を推定します。測定角度が指令と逆へ動く場合は `kNeckServoDirectionSign` の反転を提案します。±60 deg の suggested pulse が 500..2400 us を外れる場合は warning を出します。

出力の residual は least-squares 直線からのずれです。既定では 3 deg を超える観測を inconsistent として示します。閾値は `--residual-warn-deg` で変えられます。`SERVO 0` がない input は exit code 2 です。角度データが足りない場合は scale を変えず、assumption を表示して exit code 0 で終わります。

## synthetic sample files

次の file は parser と計算の例です。すべて合成データで、hardware measurement ではありません。

- `scripts/bringup/sample_body_bringup.log`
- `scripts/bringup/sample_head_bringup.log`
- `scripts/bringup/sample_body_status.log`
- `scripts/bringup/servo_trim_sample.json`

body/head log の format は `firmware/common/bringup_report.h`、各 bring-up firmware、`firmware/body/tests/test_body_control.cpp`、`firmware/head/test/test_protocol/test_core.cpp` の期待文字列に合わせています。

## 実機へ残る確認

この tool は log の解釈と計算を offline で確認できます。9538/9642 の実電圧、保護回路付き 18650 cell の状態、motor と encoder の物理方向、IMU 軸、servo の中心と異音、camera 画像、ESP-NOW link、yaw coupling、0.15 m travel bound、USB cable 配置、ESTOP 運用は実機で確認してください。
