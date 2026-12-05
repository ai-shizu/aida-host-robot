# ヨー実測ブリングアップ手順

2026-12-05時点。`docs/yaw-coupling-sensitivity-2026-12-05.md` の低次数モデルが依存する不確実な値を、12/14の初回走行試験までに実測へ置き換えるための手順です。目的は正確な製品仕様を作ることではなく、0.4〜1.0sのヨーprofileを選べるだけの誤差削減です。

記録は `measurements/templates/` のCSVをコピーして行います。ファイル名は `measurements/yyyymmdd_<項目>_<機体または治具>.csv` を推奨します。単位は列名どおりです。角度はdeg、角速度はdps、モーター速度だけrad/sです。

## 0. 共通ルール

- 各条件は最低3回、step応答は各profile時間で5回測ります。中央値を使い、外れ値は削除せずnotesへ残します。
- バッテリー電圧、タイヤ/ライナー状態、床面、球殻の傷、頭部搭載有無を記録します。
- 測定値はモデルへ入れる前に生データを残します。スプレッドシート上だけの補正値を正本にしません。
- 実機が未完成の間は、駆動ユニットだけを固定した治具と球殻単体で分けて測ります。

## 1. シャーシ yaw 慣性

優先度は最高です。現在の `internal_inertia_kgm2` はpitch/roll用近似であり、yaw慣性ではありません。

### bifilar suspension

1. 駆動ユニットを水平に保ち、上下で同じ間隔 `wire_spacing_m` の2本のワイヤーで吊ります。
2. ワイヤー長 `wire_length_m`、駆動ユニット質量 `mass_kg` を記録します。
3. 5〜10°だけyaw方向へねじり、手を放します。横揺れを抑えます。
4. 10〜20周期の合計時間を `total_time_s`、周期数を `oscillation_count` に記録します。
5. 周期 `T = total_time_s / oscillation_count` から次で計算します。

```text
I_yaw = mass_kg * 9.81 * wire_spacing_m^2 * T^2 / (16 * pi^2 * wire_length_m)
```

ワイヤー間隔は吊り下げ点と機体取付点で同じにします。違う場合はこの式を使わず、幾何を記録して別計算にします。

## 2. 車輪荷重と摩擦

1. 駆動ユニットを実際のプリロードで組み、左右輪それぞれの荷重をスケールで測ります。直接載せられない場合は、荷重を受ける治具ごと測って差し引きます。
2. `wheel_load_friction.csv` に左右を分けて記録します。左右差はヨー応答の片寄りになるため、平均だけにしません。
3. 摩擦は球殻ライナーと同じ材料面で測ります。小型の荷重台に車輪を押し付け、接線方向へ引く力をフォースゲージで読みます。
4. 静止breakaway力と一定速度時の力を記録します。係数へ換算する場合は `mu = force_n / normal_load_n` ですが、モデルへ入れる前に力と荷重の生値を残します。

## 3. モーター torque-speed curve

実測ではdatasheetの6V条件を信用しません。実電源、実ドライバ、実PWM上限で測ります。

1. モーター出力軸に半径 `lever_radius_m` の腕または滑車を付け、フォースゲージで接線力 `force_n` を読みます。
2. 速度 `motor_speed_rad_s`、電流、電源電圧、PWMを同時に記録します。
3. トルクは `torque_nm = lever_radius_m * force_n` です。
4. stall付近は発熱とDRV8833の電流制限が危険なので、1秒未満の短時間測定にします。連続運転条件と短時間バースト条件を分けます。
5. 最低でも無負荷、中負荷、高負荷の3点を測ります。可能なら5点以上にします。

## 4. 球殻と地面の yaw 摩擦トルク

この値は接触半径ではなく、トルクとして直接測ります。

1. 球殻へ実機相当の質量を載せ、実際に使う床面へ置きます。
2. 球殻中心が並進しないように低摩擦の中心治具で支え、yaw回転は妨げないようにします。半径 `force_radius_m` の位置で接線方向にフォースゲージを引きます。
3. 静止から動き出す直前の力を `static_breakaway_force_n`、ゆっくり一定速度で回している間の力を `dynamic_force_n` に記録します。
4. トルクは `torque_nm = force_radius_m * force_n` です。
5. 床面ごとに行います。少なくとも発表予定の床と、実験室の床の2種類を記録します。

## 5. 90° step応答

0.4s、0.6s、0.9sのminimum-jerk profileで測ります。最初は頭部なし、その後に頭部ありです。

1. 真上カメラを固定し、シャーシ、球殻、頭部へ異なる色のmarkerを付けます。120fpsを推奨します。
2. `yaw_step_response.csv` に10ms以下の間隔で角度を記録します。動画解析前でも、エンコーダとIMUの生値を残します。
3. 90°到達時間、overshoot、settle時間、球殻逆回転角、頭部ずれ角を読みます。
4. 0.4sで球殻が大きく逆回転し、0.9sでほぼ止まるなら低次数モデルと同じ傾向です。逆ならモデル前提を疑います。
5. 測定後に `simulate_yaw_coupling.py` のparameterを実測値へ更新し、全caseを再実行します。

## 合格判定ではなく次に見る数値

この測定はpass/fail試験ではありません。まず次の差を見ます。

- `I_yaw` の実測値とCAD質量特性の差
- 左右車輪荷重の差
- 実測モータートルクとdatasheet換算の差
- 実測地面yaw摩擦トルクとモデルの14.4mN·mの差
- 0.4s/0.9sで球殻逆回転が単調に減るか

## CSV template一覧

- `measurements/templates/yaw_inertia_pendulum.csv`
- `measurements/templates/wheel_load_friction.csv`
- `measurements/templates/motor_torque_speed.csv`
- `measurements/templates/shell_ground_yaw_friction.csv`
- `measurements/templates/yaw_step_response.csv`
