# AIDA v6 head センサ監査（2026-12-31）

対象ブランチ: `aida/20261231-v6-head-sensors`  
対象コミット: `4d1dfd4`（設計）、`3d88612`（レンダー）、`8246860`（RL同期）  
作成日: 2026-12-31

## 概要

v6 head のセンサ配置変更（カメラ横オフセット、VL53L5CX ToF の内装化、マイク単一音孔化）について、CAD検証JSON、落下FEA、慣性計算、印刷セット照合、レンダー、pytest の状態を監査した。本書は git commit/push を行わない監査記録である。

主要な検証上限は次の通り。

- conservative 質量: 68.5 g 以下
- conservative CoG（球頂点上高さ z）: 14.2 mm 以下
- 非意図的干渉: 0.0 mm³
- カメラFOV: オフセット前 baseline 以上（左右 62.5 deg、down 60.5 deg）

## 設計変更

オーナー決定日: 2026-12-31。

1. **カメラを x=+8.0 mm へ移動**
   - `cad/generate_head_parts.py` の `camera_center_x` は 8.0 mm。
   - ファームウェア定数は `firmware/head/lib/aida_core/include/aida/camera_geometry.h` に追加済み。
   - `kCameraLateralOffsetXmm = 8.0`、`kCameraNominalAzimuthOffsetDeg = 13.627`。
   - 同ヘッダの記載通り、カメラ pipeline はまだ物体方位角を計算していない。将来的に使う場合も、この 13.627 deg はレンズ面位置がヘッド中心線に対して作る nominal mounting offset の記録値であり、距離依存 parallax は横オフセットから別途扱う必要がある。

2. **ToF eye をカメラから離れた位置へ移設（owner decision 13:25）**
   - VL53L5CX / Pololu #3417 は shell 内側、中心 `(-17.93, -31.76, 16.74)` mm。
   - 光軸は下向き 12 deg、左 yaw 22 deg。
   - eye center は概算 `(-21.0, -39.35, 15.0)` mm。検証JSONの厳密値は `(-20.996435882443723, -39.34969513948046, 15.000065147785163)` mm。
   - 外部開口は丸穴で cover なし。外部 bracket は撤去。
   - 保持は core-integrated U-pocket と、背面の圧縮 foam/adhesive pad。PLA の薄い snap-gate tab には依存しない。
   - `cad/generate_head_parts.py` のパラメータ: carrier 17.8 × 12.7 × 3.0 mm envelope、FoV half-angle 22.5 deg、eye radial margin 0.4 mm、pocket clearance 0.2 mm、retention wall 1.3 mm。
   - 開口径は2種類区別する。`v6_head_checks.json` の `eye_diameter_mm` は margin込み FoV cone/frustum 基準の 7.732795463288597 mm。実際の外側丸 bore を作る `tof_eye_geometry()` の `outer_round_diameter_mm` は 13.817047112200767 mmである（`cad/generate_head_parts.py` を `cadopt` venvで評価）。

3. **マイク音孔を単一ポート化**
   - 従来の 7 pinholes は廃止し、ドーム法線方向の単一 Ø3.0 mm port に変更。
   - `microphone_shell_port_diameter = 3.0`。
   - `microphone_hole_pattern()` は shell port center 1点だけを返す。
   - `cad/output/head_validation.json` 上の shell port center は `(3.838362686339967, 6.068762625699677, 50.92980182552583)` mm、normal `(0.08435961947999926, 0.13337939836702586, 0.9874681719895785)`、垂直からの tilt 9.080283975492152 deg。

## 検証結果

数値は `cad/v6_verification/v6_head_checks.json`、`cad/v6_verification/drop_fea_v6.json`、`cad/v6_verification/head_inertia_v6.json` から引用した。値が存在しない項目は「未計測」とする。

| 項目 | 実測/計算値 | 上限・基準 | 判定 |
|---|---:|---:|---|
| 非意図的干渉 | 0 件（105 pair 中、非意図的非ゼロ 0） | 0.0 mm³ | PASS |
| conservative 質量 | 68.15752001941188 g | ≤ 68.5 g | PASS |
| conservative CoG z | 12.884778330072123 mm | ≤ 14.2 mm | PASS |
| nominal 質量 | 67.15752001941188 g | 参考 | PASS |
| nominal CoG z | 12.675915743248025 mm | 参考 | PASS |
| カメラ clear half-angle left | 62.5 deg | baseline 62.5 deg 以上 | PASS |
| カメラ clear half-angle right | 63.0 deg | baseline 62.5 deg 以上 | PASS |
| カメラ clear half-angle up | 63.0 deg | baseline 62.5 deg 以上 | PASS |
| カメラ clear half-angle down | 61.0 deg | baseline down 60.5 deg 以上 | PASS |
| カメラ clear half-angle diag | 63.0 deg | baseline 62.5 deg 以上 | PASS |
| ToF blocked zones | 0 | 0 | PASS |
| ToF lowest row の球縁前方余裕最小値 | 158.02050551395777 mm | 設計意図: 150 mm 以上の前方帯 | PASS |
| ToF eye diameter（FoV frustum基準） | 7.732795463288597 mm | 参考 | PASS |
| ToF outer round bore diameter（実開口） | 13.817047112200767 mm | 参考 | PASS |
| ToF eye axis distance | 8.368624416314999 mm | 参考 | PASS |
| magnet gap（`verify_v6_head.py`） | 18.014239552214455 mm | script check | PASS |
| antenna mast exposed tip | 31.0 mm | script check | PASS |
| forbidden features | core roof window なし、LCD hole なし | 両方禁止 | PASS |
| drop FEA v6 core / SF concrete | 1.535（68.354 g case） | SF>1.0 の参考判定・明示限界なし | PASS |
| drop FEA v6 cosmetic front / SF concrete | 2.486（68.354 g case） | SF>1.0 の参考判定・明示限界なし | PASS |
| head inertia 計算整合 | nominal/conservative mass・com z が `v6_head_checks` と一致、`all_checks_pass=true` | 全 check pass | PASS |

### 質量・重心

`v6_head_checks.json` の method は「v5 delta remainder, STL volume × 1.24 g/cm³, ballast and small parts itemized」。

- printed-only: 59.66562246096193 g、CoG z 13.311480866120101 mm
- nominal: 67.15752001941188 g、CoG z 12.675915743248025 mm
- conservative: 68.15752001941188 g、CoG z 12.884778330072123 mm

`head_inertia_v6.json` の nominal 3次元 CoM は `(0.2396802075166085, -4.047780324291479, 12.675915747755269)` mm、diaginertia は `[3.9601356208334235e-05, 3.642904310132665e-05, 4.6689723070169494e-05]` kg·m²。conservative は質量 68.1575200194118 g、CoM `(0.2284930201997135, -4.215821306273681, 12.884778337177906)` mm、diaginertia `[4.051334395049637e-05, 3.7049376972446474e-05, 4.740318844627308e-05]` kg·m²。`all_checks_pass` は true。

### 干渉

105 pair を検査し、非意図的な非ゼロ干渉は 0 件。唯一の非ゼロ接触は `aida_head_core_m15x3` と `reference_ptfe_contact_pads` の 15.990332 mm³ で、`intentional_contact=true` の意図的接触として扱われている。

### カメラ FOV

x=+8.0 mm 移動後も、left/right/up/down/diag はそれぞれ 62.5/63.0/63.0/61.0/63.0 deg で、全方向 pass。down は baseline 60.5 deg に対し +0.5 deg、その他の左右基準 62.5 deg に対し不足なし。

### ToF

- center: `(-17.93, -31.76, 16.74)` mm
- tilt down: 12.0 deg
- eye center: `(-20.996435882443723, -39.34969513948046, 15.000065147785163)` mm
- eye diameter（FoV frustum基準）: 7.732795463288597 mm
- outer round bore diameter（実開口、`generate_head_parts.py` の `tof_eye_geometry()`）: 13.817047112200767 mm
- blocked_count: 0
- lowest row minimum beyond sphere edge: 158.02050551395777 mm
- `pass_blocked=true`、`pass_lowest_row=true`

### 落下FEA

`drop_fea_v6.json` には v4/v5 reference と v6 case が入っている。v6 conservative相当 68.354 g case では、core が `SF_concrete=1.535`、cosmetic front が `SF_concrete=2.486`。nominal相当 67.354 g case では、core が `SF_concrete=1.558`、cosmetic front が `SF_concrete=2.523`。

### 磁石マージン

`cad/v6_verification/magnet_margin_v6.json` は変更前 09:51 の出力であり、producer script がない。v6.1 変更後に再生成されていないため、ここでは最新設計の定量証拠として扱わない。一方、`verify_v6_head.py` 側の magnet check は gap 18.014239552214455 mm で pass している。

## 印刷セットと照合

対象は `/workspace/aida-print-3mf/v6_print_set_report.md`、`/workspace/aida-print-3mf/v6_3mf_stl_crosscheck.md`、および `/workspace/aida-print-3mf/AIDA_v6_10parts_3mf_20261231.zip`。

- print set は 10 parts: 5 つの不変 v5 body parts + 5 つの printable v6 head parts。
- `aida_head_tof_bracket` は指定通り除外。
- printer/profile: Bambu P1S、0.4 mm nozzle、Generic PLA、BambuStudio 02.09.02.65 CLI。
- orientation: `--orient 0`。自動 print-axis reorientation なし。Bambu arrange による床上 XY rotation/translation はあるが、印刷方向軸は変えていない。
- 3MF archive sha256: `f22f64c24d49fd183cdae41bcdc5a6b1a30614f50a6842476f1a2ae32d26d0cd`。
- STL archive sha256: `fb485633a59d576ca82d2d35d725ce0957ea36272558128ef082ed2becc2d317`。
- archive entry exact 10-entry content check: 3MF/STL とも PASS。
- zip file size: 20,483,503 bytes。

### パート別印刷メトリクス

| Part | 印刷時間（plate estimate） | Filament | 状態 |
|---|---:|---:|---|
| `aida_diff_lower_chassis` | 2h 57m 19s | 58.33 g / 19.56 m | copied v5 3MF、rc 0、warning empty |
| `aida_diff_upper_frame` | 1h 32m 12s | 29.20 g / 9.79 m | copied v5 3MF、rc 0、warning empty |
| `aida_diff_mast_cap_m15x3` | 28m 07s | 6.33 g / 2.12 m | copied v5 3MF、rc 0、warning empty |
| `aida_diff_mast_servo_shaft` | 27m 32s | 2.58 g / 0.86 m | copied v5 3MF、rc 0、warning empty |
| `aida_diff_mast_horn_coupler` | 12m 14s | 2.56 g / 0.86 m | copied v5 3MF、rc 0、warning empty |
| `aida_head_core_m15x3` | 2h 17m 08s | 32.31 g / 10.83 m | newly sliced、rc 0、warning empty |
| `aida_head_core_rear_cover` | 23m 03s | 1.51 g / 0.50 m | newly sliced、rc 0、warning empty |
| `aida_head_cosmetic_front` | 1h 51m 35s | 17.85 g / 5.99 m | newly sliced、rc 0、warning empty |
| `aida_head_cosmetic_rear` | 1h 38m 16s | 16.16 g / 5.42 m | newly sliced、rc 0、warning empty |
| `aida_head_antenna_mast` | 6m 16s | 0.42 g / 0.14 m | newly sliced、rc 0、warning empty |

新規 head slice log にあるのは headless 環境の GLFW/Wayland diagnostics のみで、 slicing/export を妨げていない。5つの新規 head part はいずれも exit 0、`warning_message` は空。

### 3MF/STL crosscheck

crosscheck の PASS threshold は、build item 1つ・printable mesh object 1つ、bounding-box 最大差 ≤0.01 mm、volume差 ≤0.5%。結果は全 10 part で Overall PASS。

| 区分 | 結果 |
|---|---|
| v5 body 5 parts | object count / bbox / volume / embedded-v5 settings copy とも PASS。hash-identical copy として copy verification PASS |
| v6 head 5 parts | object count / bbox / volume / cfg_v6 settings とも PASS |
| 最大 bbox差 | 表内最大でも 0.000008 mm（threshold 0.01 mm） |
| volume差 | いずれも 0.000004%以下（threshold 0.5%） |

注意点として、copied body parts は cfg_v6 へ再スライスしたものではなく、authorized final v5 3MF の hash-identical copyである。crosscheck はこれを PASS としつつ、legacy input provenance の variance を別途開示している。特に `aida_diff_mast_cap_m15x3` は cfg_v6 との variance count 4で、critical settings表でも support/brim 系に mismatch 表示があるが、これは copy error ではなく embedded v5 settings の差として記録されている。BambuStudio が serialize しなかった5キー（`adaptive_layer_height`、`layer_time_smoothing`、`layer_time_smoothing_threshold`、`only_one_wall_top`、`wall_infill_order`）は全ファイル共通の制限として開示されている。

## レンダー

![v6 front](assets/v6/v6_front.png)

![v6 iso](assets/v6/v6_iso.png)

![v6 bottom](assets/v6/v6_bottom.png)

![v6 top](assets/v6/v6_top.png)

![v6 front closeup](assets/v6/v6_front_closeup.png)

![v6 mic closeup](assets/v6/v6_mic_closeup.png)

## テスト

2026-12-31 にこの作業ツリーで実行した full pytest（`PYTHONPATH=src /workspace/aida-venvs/mjx/bin/pytest -o addopts='' -q`）の結果は **7 failed, 456 passed, 15 skipped, 1 warning, 4 subtests passed**、exit 1、389.68 sだった。failure 名は次の7件で、RL test ではない。

1. `tests/test_aida_preflight.py::test_mock_mode_all_pass_with_real_repo_checks`
2. `tests/test_aida_preflight.py::test_mock_mode_json_output`
3. `tests/test_aida_preflight.py::test_server_health_and_token_present`
4. `tests/test_aida_preflight.py::test_server_session_ok_and_unknown`
5. `tests/test_aida_preflight.py::test_real_aida_server_health_auth_and_session`
6. `tests/test_aida_preflight.py::test_ws_handshake_ok_with_token`
7. `tests/test_body_udp_transport.py::test_preflight_live_udp_passes_with_production_status`

上記1–6は、いずれも `repo_validate_electrical_design` が `FAIL head mass metadata does not match generated CAD validation` を返したことが直接原因。単体実行でも `python3 scripts/validate_electrical_design.py` は exit 1で、最終行は同じ `FAIL head mass metadata does not match generated CAD validation` だった。現在の metadata は `docs/electrical-layout-2026-12-09.json` で `head_total_mass_estimate_g=46.16`、一方 `cad/output/head_validation.json` は `total_mass_estimate_g=47.6` である。

7件目は、この `mjx` venv に `pyserial` がないため `live_dependencies` が FAIL になったもので、head mass metadata mismatch ではない。`pr76` venvに `pyserial` があり、`PYTHONPATH=src:/workspace/aida-venvs/mjx/lib/python3.13/site-packages` で jax 側も見える組合せにすると、同じ7件の targeted run は **6 failed, 1 passed** となり、UDP test は pass、残る6件だけが head mass metadata mismatch だった。したがって「7 failed」は実行環境依存の1件を含むが、いずれも v6.1 のRL/CAD変更 failure ではない。

引き継ぎ上は、baseline `cbc765e` でも同一7件が fail する pre-existing failure とされている。本監査で確認した file evidence も少なくとも同根因が pre-existing であることを示す: `tests/test_aida_preflight.py`、`tests/test_body_udp_transport.py`、`scripts/aida_preflight.py`、`scripts/validate_electrical_design.py`、`docs/electrical-layout-2026-12-09.json`、`docs/electrical-design-2026-12-09.md` に `cbc765e..HEAD` の差分はなく、baseline `cbc765e` 時点の `cad/output/head_validation.json` でも `total_mass_estimate_g=47.4` で metadata の 46.16 と既に不一致だった。したがって head mass metadata mismatch は v6.1 以前からの pre-existing failure であり、v6.1 が原因ではない。baseline での full pytest 再実行自体は未実施。

RL test files（`tests/test_mjx_rl_env.py`、`tests/test_mjx_rl_evaluation.py`、`tests/test_mjx_rl_export.py`、`tests/test_mjx_rl_training.py`）は full pytest の failure list になく、skip marker もないため、この run では pass している。

## 未解決・オーナー判断事項

- **カメラ bezel 下に core の orange crescent が見える**: cosmetic 表示上の未解決事項。geometry 上の不整合とは確認されていない。修正済みとは記録しない。
- **ToF eye 内部が black ではなく orange に見える**: bore 越しに core が見えるため。オーナーは core color（例: black core print または black shroud）を判断中。geometry への影響はない。
- `cad/output/aida_head_tof_bracket.*` は removed part の stale output として残置されている。印刷セットからは除外済みだが、output ファイル自体は残っている（監査時点: `.step` 76,285 bytes、`.stl` 1,147,184 bytes）。
- electrical-design metadata の head mass 46.16 g と generated `head_validation.json` 47.6 g の不一致は未解決。v6.1 起因ではないが、repo validation は FAIL のまま。
- 実機印刷・組立後のセンサ応答、カメラ画像、ToF 実距離、マイク音質、実落下強度: 未計測。

## 独立レビュー

別の新規 Devin CLI 実行（read-only、HEAD `8246860`）で独立レビューを行った。指摘は15件（DEFECT 2、MINOR 5、NOTE 8）。

| # | 重大度 | 指摘 | 判断・対応 |
|---|---|---|---|
| 1 | DEFECT | core と `reference_ptfe_contact_pads` の重なり 15.990332 mm³ を意図的接触として除外しており、字義どおりの「干渉 0.0 mm³」ではない | v6.1 以前（`cbc765e`）から同値で、設計上の PTFE 接触パッド。今回の変更による回帰ではない。除外の扱いはオーナー確認事項として記録し、形状は変更しない |
| 2 | DEFECT | 禁止形状（core 屋根窓・LCD 穴）の判定が `verify_v6_head.py` でハードコード | レビュアーも現行 CAD に禁止形状は見つからないと報告。検証の弱さであり形状欠陥ではない。未修正 |
| 3 | MINOR | カメラ FOV の pass 閾値が全方向 60.0 deg で、baseline（62.5 / down 60.5）より弱い | 実測 62.5/63.0/63.0/61.0/63.0 deg は baseline 以上。未修正 |
| 4 | MINOR | ToF の遮蔽検査は各ゾーン中心の 1 光線のみ（48 table + 16 none、部品・球への hit 0） | 中心光線では 64/64 非遮蔽。ゾーン角は未サンプル。未修正 |
| 5 | NOTE | 外側 ToF eye は法線方向の円筒 cutter で、外表面の開口は円（Ø13.817 mm） | 問題なし |
| 6 | NOTE | ファーム定数 13.627 deg は atan2(8, 33) = 13.627 deg と一致 | 問題なし |
| 7 | NOTE | マイク単一 Ø3.0 mm ポート、ドーム法線方向 | 問題なし |
| 8 | NOTE | 監査 doc の主要数値は JSON/report と一致 | 問題なし |
| 9 | MINOR | nominal 質量は STL 体積 × 1.24 g/cm³ のモデル値 | 実印刷後の計量で更新すべき |
| 10 | MINOR | `magnet_margin_v6.json` は v6.1 前の出力で producer script がない | 旧ケース（67.354 / 68.354 g）は現行（67.158 / 68.158 g）より重く、gap 18.014 mm は不変。ただし水平 CoM が変わっており、横ずれ復元比の厳密な再計算はできていない。未解決 |
| 11 | NOTE | 落下 FEA のケース質量は現行より約 0.197 g 重く保守側 | 問題なし |
| 12 | NOTE | 印刷セットの head STL は現行 `cad/output` と hash 一致、10 部品 | 問題なし |
| 13 | NOTE | レンダーでオフセットカメラ、丸い ToF eye、単一マイクポートを確認。既知のオレンジの三日月と ToF eye 内のオレンジも見える | 外観はオーナー判断待ち |
| 14 | MINOR | 撤去済み `aida_head_tof_bracket` の stale output が残る | 削除はオーナー承認が必要なため残置。印刷セットには含まれない |
| 15 | NOTE | MJCF 同期と RL テストは現行値と一致（レビュー時 2 passed） | 問題なし |

レビュー総合判定: 条件付き PASS。設計形状に、印刷・組立を止める欠陥は見つからなかった。ただし #1 の PTFE 接触の扱い、#2 の禁止形状チェック、#10 の磁石マージン再計算は、リリース証跡として残る。

レビュー指摘による形状・コードの修正は行っていない（実欠陥と判断したものはなく、#1 は既存の意図的接触、#2〜#4 は検証スクリプトの強化候補）。

### レビュー全文

# AIDA v6 head 独立レビュー G（2026-12-31）

対象: `/workspace/aida-v4-audit`, branch `aida/20261231-v6-head-sensors`, HEAD `8246860`。レビューは read-only。リポジトリ内ファイルは変更していない。なお作業ツリーは完全な HEAD 状態ではなく、`cad/output/aida_head_tof_bracket.step` が modified、`docs/v6_head_sensors_audit_2026-12-31.md` と `result.json` が untracked だった。

### レビュー指摘（全文）

1. **DEFECT: 「interference 0.0 mm³」を厳密には満たしていない。**
   - 証拠: `v6_head_checks.json` では非意図的干渉は 0 件だが、`aida_head_core_m15x3` と `reference_ptfe_contact_pads` の交差体積は **15.990332 mm³**。`verify_v6_head.py:61-69` は PTFE pad を含む pair を一律 `intentional_contact=True` とし、50 mm³ 未満なら pass にする。
   - 評価: 意図的接触の設計意図は分かるが、固体同士の体積干渉は接触とは別問題であり、オーナールールの字面「0.0 mm³」では fail。監査 doc の「非意図的干渉 0」という表現は正確だが、「interference 0.0 mm³」そのものではない。
   - 提案: PTFE pad の nominal モデルを printed land と体積干渉しない位置に直すか、圧縮量を明示した contact model に分離する。少なくとも owner rule の例外として明示承認し、50 mm³という任意閾値を撤廃する。

2. **DEFECT: roof window / LCD hole の検証は実メッシュを見ていない。**
   - 証拠: `verify_v6_head.py:308-320` で `core_roof_window: False` と `lcd_hole: False` が hard-code されている。pass は side slot top 30.3 mm < tray roof inner 30.8 mm の数値比較だけ。
   - 評価: CAD生成コード上は、cosmetic shell は camera/mic/ToF/antenna用の切断だけで LCD cutter は見当たらず、core harness entry も側面スロットなので、現設計が禁止形状を持つ証拠は見つからなかった。ただし `forbidden_features_pass=true` は独立検証ではない。
   - 提案: core/cosmetic STL または生成 solid に対し、roof 領域の開口面積・貫通経路・旧LCD開口の有無を測る実チェックを追加する。

3. **MINOR: camera FOV pass 閾値は audit が述べる baseline より弱い。**
   - 証拠: `verify_v6_head.py:276` は全方向 `angle >= 60.0` で pass。audit の基準は left/right/up/diag 62.5 deg、down 60.5 deg。現 JSON の実測は left/right/up/down/diag = 62.5/63.0/63.0/61.0/63.0 deg で、stricter baseline も現時点では満たす。
   - 影響: 将来 left が 61 deg へ退化しても script summary は pass になる。
   - 提案: baseline を directional threshold として JSONかコードに明示し、62.5/62.5/62.5/60.5/62.5 deg以上を直接 assert する。

4. **MINOR: ToF 64/64 zone occlusion は center-ray 検査であり、全ゾーン立体角の検査ではない。**
   - 証拠: `verify_v6_head.py:188-224` は各 8×8 zone の中心角 1 ray だけを撃つ。`blocked_count` は table 以外への hit 数。現 JSONの hit class は **48 table + 16 none** で、部品・球への hit は 0。`none` も obstruction なしとして扱われる。
   - 評価: 「center ray が 64/64 遮られない」は正しい。一方、zone corner、sensor aperture、retention lip の局所エッジは未サンプル。生成側は `generate_head_parts.py:397-451` で margin 付き square pyramid と round bore を切っているため設計意図は妥当だが、検証は網羅的ではない。
   - 提案: 各 zone の center+corner、少なくとも全 FoV pyramid の corner ray/断面を追加する。`none` は上向き視野として期待値なのかを JSON に明記する。

5. **NOTE: ToF outer eye の丸さと寸法は CAD 構造上は成立している。**
   - 証拠: `tof_eye_geometry()` は local shell normal を使い、`outer_round_diameter_mm` を返す（`generate_head_parts.py:339-393`）。`tof_round_eye_cutter()` はその normal に沿う cylinder cutter（同:433-451）。cadopt venvでの独立評価は eye center `(-20.99643588, -39.34969514, 15.00006515)` mm、FoV/frustum diameter **7.732795463288597 mm**、outer round bore **13.817047112200767 mm**、axis distance **8.368624416314999 mm**。axisは球中心を通る normal なので、外表面での開口は幾何学的に円。
   - 提案: 形状変更は不要。`outer_round_diameter_mm` と roundness regression を verify JSON に直接入れるとよい。

6. **NOTE: camera firmware constant は CAD 値と一致する。**
   - 証拠: CAD `camera_center_x=8.0`, `camera_pod_front_y=-33.0`（`generate_head_parts.py:84-88`）。独立計算 `atan2(8,33)=13.62699485989154 deg`。firmware は `kCameraLateralOffsetXmm=8.0F`, `kCameraNominalAzimuthOffsetDeg=13.627F`（`camera_geometry.h:8-14`）。`main.cpp:9` で include 済み。secretらしき token/password/API key文字列は見つからなかった。
   - 注意: 定数は現状参照されていない。コメント通り、将来の object bearing で距離依存 parallax を無視してはいけない。
   - 提案: 角度の符号規約を bearing実装時にテストする。今のヘッダ自体は妥当。

7. **NOTE: mic port は単一 Ø3.0 mmで、dome normalに切られている。**
   - 証拠: `microphone_shell_port_diameter=3.0`（`generate_head_parts.py:105`）、`microphone_hole_pattern()` は1点だけ返す（同:657-659）、cuttingは shell normal方向 cylinder（同:1181-1198）。独立評価は center `(3.838362686339967, 6.068762625699677, 50.92980182552583)` mm、normal `(0.08435961947999926, 0.13337939836702586, 0.9874681719895785)`、tilt 9.080283975492152 deg、diameter 3.0 mm。
   - 提案: 現状不要。レンダーでも単一ポートが見える。

8. **NOTE: audit docの主要数値は JSON/report と一致した。**
   - 照合済み: conservative mass **68.15752001941188 g** ≤68.5 g、conservative CoG z **12.884778330072123 mm** ≤14.2 mm、nominal **67.15752001941188 g / 12.675915743248025 mm**、ToF blocked 0、lowest-row minimum 158.02050551395777 mm、magnet gap 18.014239552214455 mm、drop FEA SF 1.535/2.486、print archive hash `f22f64c2...d0cd`。主要表記で数値の転記誤りは見つからなかった。
   - 例外的注意: 「interference 0」は上記1の通り「non-intentionalのみ 0」という意味で読む必要がある。

9. **MINOR: nominal mass は実測 nominal ではなく、solid STL densityベースのモデル値である。**
   - 証拠: `verify_v6_head.py:155` と `compute_head_inertia_v6.py:32` は printed part を `STL volume x 1.24 g/cm3` で計算する。一方 `generate_head_parts.py:1810-1815` は別の effective-fill estimate を使い、同じ `head_validation.json` では core 14.1 g、cosmetic front 4.8 g などと表示される。印刷 report の filament は support/brimを含むため最終質量ではない。
   - 評価: conservative上限としては solid volumeベースが安全側になり得るが、`nominal 67.157520 g` を実機 nominal と呼ぶ根拠は弱い。RL domainは 49.4-68.5 g / 10.4-14.2 mm をカバーするため致命的ではない。
   - 提案: 実印刷後に5部品を計量し、nominal/conservativeを measured massに更新する。少なくとも `nominal` を `solid-model estimate` と明記する。

10. **MINOR: magnet margin file は正式な現行証拠にできない。再計算が必要。**
    - 証拠: `magnet_margin_v6.json` は 09:51、case名は `v6_nominal_67.354` / `v6_conservative_68.354`、producer scriptなし。現行は nominal 67.157520 g、conservative 68.157520 g。gapは旧 `cbc765e` でも現行でも **18.014239552214455 mm** で不変。CoM zは旧 13.714732/14.168580 mm から現行 12.675916/12.884778 mmへ低下した。一方、3次元CoM x,yも旧 `(0.220123,-4.149810)` / `(0.294140,-4.309970)` から現行 `(0.239680,-4.047780)` / `(0.228493,-4.215821)` へ変わっている。
    - 評価: 質量と高さだけなら旧caseは現行より重く高いので概ね保守側。ただし lateral restore は水平CoM位置にも依存し得るのに、producerと式がないため厳密な bounding 証明はできない。gap変更が理由ではなく、再現性と横方向CoMのために再計算が必要。
    - 提案: producer scriptを残し、現行 nominal/conservativeの3次元CoMと同じ magnet gapで hold/weight・lateral restore ratiosを再出力する。

11. **NOTE: drop FEA数値は faithfulで、質量差はわずかに保守側。**
    - 証拠: `drop_fea_v6.py:48-50` は現行 `cad/output` STLを使うが mass caseは 67.354/68.354 g。現行は 67.157520/68.157520 g。auditの `SF_concrete=1.558/2.523` と `1.535/2.486` は JSON と一致。
    - 評価: 旧caseの方が約0.197 g重いので、線形応力モデルでは現行質量だけを理由に再計算する必要はない。幾何は15:02出力で14:57生成STL後である。
    - 提案: 次回再実行時にcase名と質量を現行値へ更新する。

12. **NOTE: print setは現行 generated geometryと一致し、10-part内容も正しい。**
    - 証拠: zip実測 sha256 `f22f64c24d49fd183cdae41bcdc5a6b1a30614f50a6842476f1a2ae32d26d0cd`、10 entries。STL zip内の5個の head STL hashを展開せずに照合し、いずれも `cad/output` の現行STLと一致した。例: core `31782754...49c3`, cosmetic front `97664909...d63a`, antenna mast `f2f2394b...13e1`。`aida_head_tof_bracket` は含まれない。
    - 設定: newly sliced head partは cfg_v6 PASS。v5 body copyの variance（特に mast cap support/brim）はcrosscheckで embedded-v5 provenanceとして開示されており、隠れた不整合ではない。
    - 提案: 印刷セット自体の幾何照合は合格。将来は varianceを解消するか、v5 copy採用の approval記録へのリンクを添えるとよい。

13. **NOTE: renderでは要求形状が見える。既知のcosmetic issueも実際に見える。**
    - 観察: `v6_front.png` / `v6_front_closeup.png` で大きな camera bezelが片側に寄り、反対側に小さな round ToF eyeがある。`v6_mic_closeup.png` / `v6_top.png` では単一mic portが見える。camera bezel下の orange crescent と ToF eye越しの orange interior は画像上も確認できた。これらは owner判断中の既知事項なので、ここでは geometry redesignを提案しない。
    - cosmetic NOTE: ToF eye縁はレンダーの tessellationで多少ギザついて見えるが、CAD cutterは円筒なので mesh表示精度の範囲と判断した。

14. **MINOR: removed ToF bracketの stale outputと dirty worktreeが証跡を濁らせている。**
    - 証拠: `cad/output/aida_head_tof_bracket.stl` は 10:49のまま残り、`.step` は worktreeで modified。print setからは除外済み。audit doc自体も untracked。
    - 影響: 現行 STL/print zipには混入していないが、後続作業者が removed partを誤用する余地がある。
    - 提案: owner側で stale outputを削除するcleanup commitを作り、audit docを正式な記録として配置するか、検証用一次ファイルと明確に分ける。

15. **NOTE: MJCF同期と targeted RL testは現行値に一致する。**
    - 証拠: `simulation/rl/mjcf.py:31-36` は 0.06715752 kg、0.012675915747755269 m、diaginertia `(3.960136e-5, 3.642904e-5, 4.668972e-5)`。domain rangeは `:109-114` で 49.4-68.5 g、10.4-14.2 mm。`tests/test_mjx_rl_env.py::test_run15_head_mass_and_com_domain_randomization` と `tests/test_mjx_rl_evaluation.py::test_head_mass_suite_cases_and_nominal_v6_pla_head` を今回実行し、**2 passed**。
    - 提案: 現状不要。ただし finding 9の実測質量が入れば nominal値を再同期する。

### レビュー総合判定

**条件付きPASS相当。設計幾何そのものには、camera +8 mm、内装ToF、丸い外側eye、単一Ø3 mic port、質量/CoG上限に反する決定的証拠は見つからなかった。ただし検証証跡は完全ではない。特に literalな `interference 0.0 mm³` は PTFE padとの15.990332 mm³ overlapにより現状failであり、roof/LCD禁止チェックはhard-code、camera baselineとToF全立体角は弱いgateである。**

したがって、**印刷や組立を即停止する製品幾何の blocker は確認できないが、release evidence としては1・2を修正またはowner例外承認し、磁気マージンを現行CoMで再計算するまでは完全な独立PASSとは言えない**。

---

## 2027-01-01 v6.1 更新（camera aperture / forward ToF / black-core print set）

この節は 2027-01-01 にクラウド環境で再実行した結果だけを記録する。元の監査時点の数値とは幾何が異なる。

### 実測検証値

- `verify_v6_head.py`: 全 PASS。nonzero interference pairs **0**、nonzero non-intentional pairs **0**。PTFE pad を含む literal な体積干渉も **0 mm³**。
- 質量/重心: nominal **66.58660342191476 g / z 12.530420816584853 mm**、conservative **67.58660342191475 g / z 12.750257363909071 mm**。
- カメラ開口: 実メッシュ半径 **3.392720587181452..3.3999996185302734 mm**、レンズ縁半径3.0 mmに対する径方向すき間 **0.3927205871814521..0.39999961853027344 mm**、中心ずれ **0.0006954551523727482 mm**。正面平行光線 visibility **64/64**。
- カメラFOV: レンズ前端基準 left/right/up/down/diag = **80/80/80/70/80 deg**。旧pod-front基準でも **67.5/67.5/67.5/64/67.5 deg**。
- ToF pose: center `(-10.0, -34.9762, 16.709)` mm、tilt down **14.4761 deg**、yaw left **0.0 deg**、roll **20.0 deg**。rollはzone gridへ明示的に入っている。
- ToF実測azimuth coverage: **-27.593132970273658..+31.13065532598997 deg**、center offset **+1.7687611778581562 deg**、optical axis azimuth **0 deg**。
- ToF eye: outer round diameter **14.981843119834302 mm**、camera bossとのedge clearance **3.0125883223218963 mm**、coverなし。
- ToF zone検査: center+4 corners per zone、blocked **0/64**。最下段 table hitは球前端から minimum **157.99975754120493 mm**、maximum **277.70218140799676 mm**（roll 20 degのためrow内に勾配がある。pass判定は従来どおりminimum基準）。
- magnet gap: **18.014 mm**。
- `compute_head_inertia_v6.py`: checks against `v6_head_checks.json` all PASS。diag inertia conservative `(4.108529828720419e-05, 3.6146116422151375e-05, 4.749320828780622e-05) kg m²`。
- `drop_fea_v6.py`: conservative case core **SF_concrete 1.55**、cosmetic front **2.847**、両case全 PASS。
- `magnet_margin_v6.py`: reproduction check PASS、現行nominal/conservative両case PASS。conservative pull/weight **1.570**（N35 1.0408 N）、**1.517**（Br1.17 sweep）、20 mm lateral margins x **2.099** / y **1.877**。

### 黒コアと印刷セット

- head core/rear coverは黒PLA `#151515`、cosmetic shell/antenna mastは白PLA `#E8E5DC` の profile を `cad/printing/profiles/` に追加した。
- 黒コアレンダー: `docs/assets/v6/v6_black_front.png`、`v6_black_front_closeup.png`、`v6_black_iso.png`。
- stale output `cad/output/aida_head_tof_bracket.step/.stl` は削除した。
- BambuStudio 02.09.02.65、Bambu Lab P1S、0.4 mm nozzle、PLAで5 head partsを再スライスした。`v6_slice_crosscheck.json` の geometry/settings/slice checks は5/5 PASS。最大双方向vertex errorは core **2.19342433821117e-06 mm**、cover **5.272059466466301e-07 mm**、cosmetic front **2.628576169422779e-06 mm**、cosmetic rear **1.7728231381314556e-06 mm**、antenna mast **5.0176151521808854e-08 mm**。
- スライス時間/重量（サポート・ブリムを含むG-code重量。最終頭部質量ではない）: core **2h 9m 7s / 31.93 g**、rear cover **3m 42s / 1.43 g**、cosmetic front **1h 23m 3s / 14.60 g**、cosmetic rear **1h 18m 26s / 13.76 g**、antenna mast **7m 2s / 0.39 g**。
- print bundleは `/tmp/aida_v6_1_print/AIDA_v6_1_head_5parts_print_20270101.zip` に生成し、sha256 **`18454310694ba656173415a70a59b3aa4ef93b3abf76156554fbbdd51f2d303f`**、13,449,994 bytes。リポジトリには再現スクリプトとcrosscheck JSONを置く。

### 残る注意

- ToFはyaw 0 degで正面中心化したが、固定サイズのPololu carrierを曲面内へ収めるため光軸まわりに20 deg rollしている。fusion firmwareはこのrollを含むzone mappingを使う必要がある。
- roof window / LCD hole禁止の検証は生成形状上の該当featureがないことを確認しているが、verify scriptの一部は従来どおり構造パラメータに基づく。
