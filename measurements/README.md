# 実測ログ運用

初回持込みでは、生ログをこのディレクトリへ日付付きで置きます。templateの列だけを正本にし、計算済み値は解析scriptまたはレポートへ分けます。

推奨ファイル名です。

```text
measurements/yyyymmdd_<項目>_<機体または治具>.csv
```

対応関係です。

| firmware持込み項目 | 使うtemplateまたはログ |
| --- | --- |
| モーター回転符号、速度応答 | `templates/motor_step_response.csv` |
| エンコーダ分解能、低速量子化 | `templates/motor_step_response.csv` |
| 滑り残差 | firmware telemetryを保存したCSV |
| yaw結合 | `templates/yaw_step_response.csv` とfirmware telemetry |
| シャーシ慣性 | `templates/yaw_inertia_pendulum.csv` |
| 車輪荷重と摩擦 | `templates/wheel_load_friction.csv` |
| モーター特性 | `templates/motor_torque_speed.csv` |
| 球殻と地面の摩擦 | `templates/shell_ground_yaw_friction.csv` |

`scripts/analyze_measurements.py`は、慣性、モーター特性、球殻摩擦、モーターstep応答のCSVをJSON summaryへ変換します。例: `python3 scripts/analyze_measurements.py --yaw-inertia measurements/20261214_inertia.csv`。

firmware telemetryは人間可読な1行形式です。解析へ使う場合は、シリアルログをそのまま `.log` として保存し、別途CSVへ変換します。`YAWBENCH`の反復取得は`python3 scripts/capture_yaw_bench.py --port /dev/cu.usbserial-XXXX --output measurements/yyyymmdd_yawbench.log --wheel-delta-rad-s 0.3,-0.3,0.6,-0.6 --duration-ms 1000 --repetitions 12`を使えます。変換後も生ログを消さないでください。telemetry CSVへは`python3 scripts/parse_body_telemetry.py body.log body.csv`で変換し、`python3 scripts/analyze_measurements.py --telemetry body.csv`で`YAWBENCH`のwheel deltaとyaw rateを要約し、既定ではbench終了後1秒のsettle区間も積分して、`estimated_yaw_rate_to_wheel_delta`を出します。複数回を1つのCSVへ入れる場合は`yaw_bench`状態の連続区間ごとにepisodeへ分け、signed commanded deltaごとの`conditions`と全体中央値を見ます。`late_plateau_ratio`が1から離れている、または`regression_to_final_coefficient_ratio`が1から離れている場合は、bench時間を延ばして取り直します。plateauが確認できたら`final_yaw_rate_to_wheel_delta`の中央値を使い、`firmware/body/esp32/board_config.h`の`kYawRateToWheelDelta`へ反映します。1回の値をそのまま制御へ使わないでください。 `wheel_bench`状態もepisodeごとに`wheel_episodes`へ出ます。`final_to_target_speed_ratio`は終端measured speed/target speed、`estimated_time_constant_s`は終端速度の63.2%へ初めて達した時間、`steady_state_error_rad_s`はtarget-finalです。wheel indexとsigned targetごとの中央値は`wheel_conditions`に入ります。
