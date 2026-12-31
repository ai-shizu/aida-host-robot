# AIDA v6.1 頭部クラウド引き継ぎ（2027-01-01）

対象リポジトリ: `ai-shizu/aida-host-robot`
CADブランチ: `aida/20261231-v6-head-sensors`
融合ファームブランチ: `aida/20261231-head-fusion`（2027-01-01時点では remote に無い。必要なら CAD ブランチから作成する）

この文書は、オーナーが別アカウントの Devin Cloud セッションへ移るための引き継ぎである。ローカル Devin Desktop で確認した実測値と、未完了の実験内容だけを記録する。推測値を実測値として扱わないこと。

## 最優先ルール

- 干渉 0.0 mm³。`reference_ptfe_contact_pads` を intentional contact として除外する現行検証には、監査レビューで「字義どおりの 0.0 mm³ ではない」という指摘がある。クラウド側で必ず扱いを確認すること。
- conservative 質量 ≤ 68.5 g、conservative CoG z ≤ 14.2 mm。
- 落下・磁石余裕を維持する。
- 頭部コアの屋根窓と LCD 穴は禁止。現行 `verify_v6_head.py` の forbidden-feature 判定は一部 hard-code なので、できれば実メッシュ検査へ強化する。
- 購入部品の寸法は固定。印刷部品側で合わせる。
- main へ push しない、merge しない、force-push しない、履歴を書き換えない。
- `cad/v6_verification` の検証が全部合格したときだけ CAD ブランチへコミットして push する。
- 数値は実際に実行したコマンド出力だけを報告する。

## まず読むべきファイル

1. `docs/handover-2026-12-31.md`
2. `docs/v6_head_sensors_audit_2026-12-31.md`
3. `tools/devin-autopilot/README.md`
4. `tools/devin-autopilot/COMMON.md`
5. `tools/devin-autopilot/STATE_v6_briefs.md`
6. `tools/devin-autopilot/queue/10_camera_tof.md` 〜 `50_fusion.md`

Cloud 側では `/workspace/...` のパスが使える可能性が高い。README の注意通り、環境が違う場合はローカル相当パスへ置き換える。

## 既存の重要ブランチ

### `origin/aida/20261231-v6-head-sensors`

2027-01-01 時点の先端は `7d751ee`（`docs: fusion firmware brief + F1 progress for local Devin`）。これが正式な開始点。

ローカル Mac でこのブランチ内容をそのまま再生成・検証した実測値:

- 非意図的干渉: 0 pairs
- conservative 質量: 68.15752001941188 g
- conservative CoG z: 12.884778330072123 mm
- カメラ FOV half-angle: left 62.5 / right 63.0 / up 63.0 / down 61.0 / diag 63.0 deg
- ToF blocked zones: 0
- ToF lowest-row minimum beyond sphere edge: 158.02050551395777 mm
- magnet gap: 18.014239552214455 mm

使用したローカル環境: repo 内 `.venv`、Python 3.13.5、`cad/requirements.txt` 通り。Mac では `rtree` を追加しないと trimesh ray 検査で `ModuleNotFoundError` になった。Cloud では不要かもしれないが、同じエラーなら入れる。

### `origin/wip/20261231-camera-hole`

commit `e4735dc`。未検証全体として扱うこと。ただし camera-hole 実験 H0b〜H0df と `cad/v6_verification/magnet_margin_v6.py` が入っている。

このブランチの `cad/v6_verification/v6_head_checks.json` に記録されている実測値:

- 非意図的干渉: 0 pairs
- conservative 質量: 67.59863999047884 g
- conservative CoG z: 12.79743716104237 mm
- カメラ FOV half-angle: left/right/up/down/diag すべて 63.0 deg
- ToF blocked zones: 0
- ToF lowest-row minimum beyond sphere edge: 158.02050551395777 mm

ただし、このブランチの形状がユーザ要求「すき間均一0.3〜0.5 mm」「正面からコアが見えない」を満たすかは未検証。レンダーでは大きな三日月は消えているが、中央開口内には core 色が見える。採用前に専用の開口寸法・front-visibility 検査を書くこと。

参照方法:

```bash
git fetch origin wip/20261231-camera-hole
git show origin/wip/20261231-camera-hole:cad/generate_head_parts.py | sed -n '1080,1225p'
git show origin/wip/20261231-camera-hole:cad/v6_verification/magnet_margin_v6.py | sed -n '1,320p'
```

## ローカルで試したカメラ前進・段付き穴実験（未採用）

正式ブランチには入っていない。ローカル patch と検証 JSON は Mac 側に退避済み:

- `/Users/atsu/Devin/tickets/handoffs/aida-v6-camera-forward-experiment-20270101.patch`
- `/Users/atsu/Devin/tickets/handoffs/aida-v6-camera-forward-experiment-v6_head_checks.json`

実験意図: 深いトンネルを大きく開ける代わりに、カメラ pod をドーム開口側へ前進させ、レンズ縁半径3.0 mmに対する外装穴半径3.5 mm（径方向すき間0.5 mm）の同心円にする。

試した主な変更:

- `camera_pod_front_y`: -33.0 → -40.2 mm
- `camera_bezel_outer_radius`: 16.5 → 10.0 mm
- `camera_bezel_inner_radius`: 4.8 → 3.5 mm
- 外装穴: 前方は半径3.5 mmの円筒、レンズ後方では四角いカメラモジュール角を避ける半径6.2 mmの段付き relief
- `camera_bridge`: `(14,16,12)` at y=-17,z=24 → `(12,18,10)` at y=-19,z=23

実測結果（この時点では `camera_bezel_depth` はまだ 11.0）:

- 非意図的干渉: 0 pairs
- conservative 質量: 69.2732350964626 g（FAIL、上限超過 +0.7732350964626 g）
- conservative CoG z: 12.968967239991356 mm（PASS）
- 現行 verify の pod-front 原点カメラ FOV: left/right/up/diag 56.5 deg、down 51.0 deg（FAIL）
- ToF: 変更なし、blocked 0、lowest-row minimum 158.02050551395777 mm

重要な追加観測（公式 verify JSON ではなく ad-hoc ray スクリプト）:

- 同じ STL で ray 原点をレンズ前端 `y=-41.2 mm` にすると、left/right/up/diag 69.5 deg、down 62.5 deg となった。
- 現行 `verify_v6_head.py` は printed pod front を FOV 原点に使っている。前進カメラ案を評価するなら、購入カメラ参照メッシュの lens-front bounds から原点を求める検証へ直すのが合理的。ただし検証変更をごまかしに使わず、両方の原点値を JSONへ出すこと。

初期実験では四角いカメラモジュール角が曲面シェルへ `4.424603 mm³` 干渉した。半径6.2 mmの後方 relief を入れた後は非意図的干渉 0 pairs になった。

ローカル worktree はこの後 `camera_bezel_depth` だけ 0.8 に変更したが、その状態は未検証。commit していない。再開する場合は最初から批判的にやり直すこと。

## ユーザ指定の残タスク（順番に1つずつ）

### 1. cosmetic_front のカメラ穴

要求:

- カメラの縁（x=+8 mm）と同心
- すき間は均一に 0.3〜0.5 mm
- 正面からコアが見えない
- カメラ視野は left 62.5 / right 63 / up 63 / down 60.5 deg 以上

必要な検証強化:

- 開口中心 x,z、半径、レンズ縁との radial clearance を JSON に出す。
- front parallel-ray visibility test を書く。購入カメラ参照メッシュを occlusion へ入れないと、実際はカメラが塞ぐ穴でも core が見える判定になるので注意。
- 現行 FOV pass 閾値は全方向 60.0 deg で弱い。left/right/up/down/diag の directional threshold を明確化する。

### 2. ToF を正面中心へ向ける

現状（正式ブランチ）:

- center: `(-17.93, -31.76, 16.74)` mm
- tilt down: 12.0 deg
- yaw left: 22.0 deg
- FoV: 45 x 45 deg
- 現状は左へ振っていて front-right を外す

要求:

- FoV を正面中心へ向け直す（`|yaw|` をできるだけ小さく）
- eye はカメラから離した丸い開口、cover なし
- 64ゾーン全部が遮られない
- 最下段は球前端から約158 mmでテーブルに当たる

最初に試す最小変更は `tof_yaw_left_deg = 0.0` だが、センサが曲面へ斜めに向くため pocket、eye cutter、harness、干渉を必ず検証する。現行の 64-zone 検査は center-ray のみ。ユーザ要求に合わせて zone corner ray も追加するのが望ましい。

### 3. 黒コア、旧 bracket 削除、磁石比率、スライス照合

- head_core は黒 PLA 前提。黒コアの render を作る。
- `cad/output/aida_head_tof_bracket.*` の削除はオーナー承認済み。
- `magnet_margin_v6.py` は wip branch `e4735dc` にある。正式ブランチへ取り込み、最終 mass/CoM で再計算する。
- 変更部品を Bambu P1S / 0.4 mm nozzle / PLA で再スライスし、3MF と STL を照合する。
- 旧 Linux 環境では `/workspace/aida-slicer-verify/slice.sh` と `/workspace/aida-v6-briefs/v6_work/run_v6_head_slice.sh` が使われた。Cloud 側で存在を確認する。

### 4. アンテナ柱3案比較

設計本体は変えない。比較だけ。

- A: 現行の白 printed mast + 31 mm lambda/4 wire
- B: 同形状を silver PLA 色で render
- C: 直径1.0 mm真ちゅう棒を露出（必要なら1.5 mmも参考比較）、31 mm electrical length、 shortened printed mast base + strengthened root

出力:

- `docs/assets/v6/antenna_{A,B,C}_iso.png` と `_closeup.png`
- conservative mass/CoG
- 落下時の簡易曲がりやすさ
- `docs/antenna_variants_2026-12-31.md` に表

RFについては確実な事実だけ書く。金属管で wire を囲えば遮蔽される、exposed rod は radiator になる、程度に留める。

### 5. camera x ToF fusion firmware

- `origin/aida/20261231-head-fusion` は 2027-01-01 時点で存在しない。CADブランチの最終状態から作る。
- `tools/devin-autopilot/fusion/F1.md` と `F1_progress.md` を読む。F1 は未実装の計画だけで、実装済みコードは無い。
- pure C++17/host-testable fusion lib を `firmware/head/lib/aida_core` に作る。
- face bbox → bearing、bearing → ToF zones、距離 median、out-of-FoV、obstacle sectors、table-edge flags、ESP-NOW head→body message、body decode → `RlPolicyController::setGoal`、テーブル端方向への進行制止。
- ToF pose constants は1つの header に集約し、最終 `cad/v6_verification/v6_head_checks.json` と同期する。
- host unit tests を書き、`make -C firmware/head test` / `test-fusion` / 可能なら `pio test -e native` を実行する。

## 検証コマンド

Cloud/Linux の引き継ぎ環境では:

```bash
LD_LIBRARY_PATH=/workspace/ros-hw/env/lib /workspace/aida-venvs/cadopt/bin/python3 cad/generate_head_parts.py
LD_LIBRARY_PATH=/workspace/ros-hw/env/lib /workspace/aida-venvs/cadopt/bin/python3 cad/v6_verification/verify_v6_head.py
LD_LIBRARY_PATH=/workspace/ros-hw/env/lib /workspace/aida-venvs/cadopt/bin/python3 cad/v6_verification/drop_fea_v6.py
LD_LIBRARY_PATH=/workspace/ros-hw/env/lib /workspace/aida-venvs/cadopt/bin/python3 cad/v6_verification/compute_head_inertia_v6.py
LD_LIBRARY_PATH=/workspace/ros-hw/env/lib /workspace/aida-venvs/cadopt/bin/python3 cad/v6_verification/magnet_margin_v6.py
```

ローカル Mac での参考:

```bash
.venv/bin/python cad/generate_head_parts.py
.venv/bin/python cad/v6_verification/verify_v6_head.py
```

## Cloud セッションへ貼る文章

```text
ai-shizu/aida-host-robot のブランチ aida/20261231-v6-head-sensors をチェックアウトして、AIDA v6.1 頭部の続きをやって。まず docs/handover-2027-01-01-cloud-v6-head.md、docs/handover-2026-12-31.md、docs/v6_head_sensors_audit_2026-12-31.md、tools/devin-autopilot/README.md、COMMON.md、STATE_v6_briefs.md、queue/10〜50 を読んで。

ルール：干渉 0.0 mm³、保守値で質量 ≤68.5 g・重心 ≤14.2 mm、落下と磁石の余裕を保つ、頭部コアの屋根窓と LCD 穴は禁止、購入部品の寸法は固定で印刷部品の側で合わせる。cad/v6_verification の検証が全部合格したときだけ、このブランチにコミットして push。main への push、マージ、force-push はしない。数値は実際の実行結果だけを書く。wip/20261231-camera-hole は参考ブランチで、未検証実験をそのまま信用しない。

やること（順番に、1つずつ）：
1. 外装（cosmetic_front）のカメラ穴を、カメラの縁（x=+8 mm）と同心にする。すき間は均一に 0.3〜0.5 mm。正面からコアが見えないこと。カメラ視野は左62.5/右63/上63/下60.5°以上を保つ。
2. ToF（VL53L5CX）がいま左へ22°振っていて右前が見えない。視野を正面中心に向け直す。目はカメラから離した丸い開口でカバーなし。64ゾーン全部が遮られず、最下段は球の前端から約158 mmでテーブルに当たること。
3. コアは黒PLAで印刷する前提にして、黒コアのレンダーを作る。古い cad/output/aida_head_tof_bracket.* を削除する。磁石の比率を再計算する。変更した部品をスライスし直し（Bambu P1S、0.4 mm、PLA）、3mf と STL を照合する。
4. アンテナ柱を3案で比較する（A：今のまま白、B：シルバーPLA、C：直径1 mmの真ちゅう棒を露出）。レンダー、質量と重心、落下時の曲がりやすさを表にする。設計本体は変えない。
5. ブランチ aida/20261231-head-fusion で、カメラ×ToFの融合ファームを作る（顔の方向から ToF のゾーンで距離を出し、ESP-NOW で本体の setGoal へ。障害物とテーブル端の検知も入れる）。ホストで単体テストを書いて回す。
```
