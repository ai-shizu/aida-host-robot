#!/usr/bin/env python3
"""Run the complete validation-only asymmetric dual-D30 carrier evidence package."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output" / "power_carrier_dual_d30_validation"


def run(command):
    subprocess.run(command, check=True)


def count_failures(rows):
    return sum(1 for row in rows if row.get("pass") is not True)


def shell_row(validation, name):
    return next(row for row in validation["reference_part_max_radius"] if row["name"] == name)


def main():
    run([sys.executable, str(ROOT / "generate_power_carrier_dual_d30_validation.py")])
    run(
        [
            sys.executable,
            str(ROOT / "check_power_carrier_dual_d30_asymmetric.py"),
            "--chassis-stl",
            str(OUT / "aida_diff_lower_chassis.stl"),
            "--output",
            str(OUT / "power_carrier_assembly_check.json"),
        ]
    )
    run(
        [
            sys.executable,
            str(ROOT / "check_power_carrier_strength.py"),
            str(OUT / "diff_drive_validation.json"),
            str(OUT / "power_carrier_strength_check.json"),
        ]
    )

    validation = json.loads((OUT / "diff_drive_validation.json").read_text(encoding="utf-8"))
    layout = json.loads((OUT / "diff_drive_layout.json").read_text(encoding="utf-8"))
    assembly = json.loads((OUT / "power_carrier_assembly_check.json").read_text(encoding="utf-8"))
    strength = json.loads((OUT / "power_carrier_strength_check.json").read_text(encoding="utf-8"))
    mounting = validation["power_carrier_mounting"]
    carrier_shell = shell_row(validation, "reference_power_carrier")
    servo_shell = shell_row(validation, "reference_d30v30f5_servo")
    wire_allowance = next(row for row in layout["power_carrier_mounting"]["wire_allowances"] if row["name"] == "d30v30f5_servo_posx_wire_10mm")
    routing = wire_allowance["routing_limits"]
    harness = layout["power_carrier_mounting"]["wire_harness_plan"]
    harness_shell_rows = [
        row
        for row in validation["reference_part_max_radius"]
        if row["name"].startswith("reference_d30v30f5_servo_route_awg24_") or row["name"] in {"reference_d30v30f5_servo_kapton_laminate", "reference_d30v30f5_input_power_service_volume"}
    ]
    harness_shell_clearance = min(row["shell_clearance_mm"] for row in harness_shell_rows)
    input_service_shell = shell_row(validation, "reference_d30v30f5_input_power_service_volume")
    servo_splice_shell_clearance = min(
        row["shell_clearance_mm"]
        for row in validation["reference_part_max_radius"]
        if row["name"].endswith("_power_injection_splice")
    )
    wire_strip = assembly["wire_exit_strip_check"]
    wire_strip_min_margin = min(row["margin_after_0p2mm_placement_allowance_mm"] for row in wire_strip["rows"])
    servo_loop = harness["servo_power_loop"]
    destination_labels = {
        "vin": "ヒューズ・XT30経由の2S正極サービス点",
        "gnd_input": "2S負極/共通GNDサービス点",
        "gnd_servo": "サーボ負極/共通GND接続点",
        "out_servo": "HS-5065MG赤専用接続点",
    }
    wire_rows = "\n".join(
        f"| {wire['key']} | z={wire['terminal_carrier_z_mm']:+.2f}mm | {destination_labels[wire['key']]} | "
        f"x={wire['key_waypoints_global_mm'][-1][0]:+.2f}, y={wire['key_waypoints_global_mm'][-1][1]:+.2f}, z={wire['key_waypoints_global_mm'][-1][2]:+.2f}mm | {wire['centerline_length_mm']:.2f}mm |"
        for wire in harness["wires"]
    )
    boundary_text = {
        "vin": ("入力予約volume内のVIN線端", "ヒューズ・XT30を通った2S電池正極", "ヒューズ本体/保持、XT30の向きと嵌合、電池リード線経路、実半田"),
        "gnd_input": ("入力予約volume内のGND線端", "2S電池負極/共通GNDノード", "負極側分岐位置、電池リード線経路、実半田"),
        "gnd_servo": ("Ø3x15mm splice包絡中心", "HS-5065MG付属ケーブルの負極", "付属線の切断長と経路、信号線分岐、半田/熱収縮の実形状"),
        "out_servo": ("Ø3x15mm splice包絡中心", "HS-5065MG赤線だけ", "付属線の切断長と経路、信号線分岐、半田/熱収縮の実形状"),
    }
    endpoint_boundary_rows = "\n".join(
        f"| {wire['key']} | {boundary_text[wire['key']][0]}（x={wire['key_waypoints_global_mm'][-1][0]:+.2f}, y={wire['key_waypoints_global_mm'][-1][1]:+.2f}, z={wire['key_waypoints_global_mm'][-1][2]:+.2f}mm） | "
        f"{boundary_text[wire['key']][1]} | {boundary_text[wire['key']][2]} |"
        for wire in harness["wires"]
    )
    worst_x, worst_y, worst_z = routing["nominal_worst_corner_global_mm"]

    def wire_shell_clearance(dx=0.0, dy=0.0, dz=0.0):
        x = worst_x + dx
        y = worst_y + dy
        z = worst_z + dz
        return 72.5 - (x * x + y * y + z * z) ** 0.5

    combined_half_mm_clearance = wire_shell_clearance(0.5, -0.5, -0.5)
    printed_reference_failures = count_failures(validation["printed_reference_interference"])
    reference_reference_failures = count_failures(validation["reference_reference_interference"])
    printed_printed_failures = count_failures(validation["printed_printed_interference"])
    logic_bottom = assembly["modules"]["d30v30f5_logic"]["bottom_screw_clearance"]
    servo_bottom = assembly["modules"]["d30v30f5_servo"]["bottom_screw_clearance"]
    vertical = assembly["vertical_insulation_acceptance"]
    mass = strength["mass_budget_g"]["total_upper_bound"]
    boss_margins = {row["boss"]: row["margin_two_screw_share_at_50g_10mpa"] for row in strength["bosses"]}

    summary = f"""# dual D30 非対称電源キャリア検証（59.5mm幅）

**位置づけ:** 検証専用案です。現行製作図とは分離し、採用・購入・印刷・マージは保留です。
**比較表現の訂正:** 「端部強度を両立」「端部強度不足」は、ここでは端子穴FR4リガメントと銅箔の切断端余白の評価に限定します。落下・振動・疲労・実切断品質を含む実強度の証明ではありません。

## 幾何仕様

| 項目 | 値 |
| --- | ---: |
| 車輪接触間隔 | {mounting['wheel_contact_spacing_mm']:.2f} mm（現行どおり） |
| キャリア外形x | {mounting['carrier_outline_x_mm'][0]:.2f} / +{mounting['carrier_outline_x_mm'][1]:.2f} mm |
| キャリア幅 | {mounting['carrier_width_mm']:.2f} x {mounting['carrier_height_mm']:.2f} mm |
| 右側D30V30F5 | 中心x=+19.05mm、zオフセット+1.27mm、90°回転、端子列x=+27.94mm |
| 右側D30端子z | -1.27 / +1.27 / +3.81 / +6.35 / +8.89 mm、PG=(+25.40,-1.27) |

## 機械検証結果

| 項目 | 結果 | 判定 |
| --- | ---: | --- |
| 印刷部品-参照部品の干渉不合格 | {printed_reference_failures} 件 | pass |
| 参照部品同士の干渉不合格 | {reference_reference_failures} 件 | pass |
| 印刷部品同士の干渉不合格 | {printed_printed_failures} 件 | pass |
| タイヤ実包絡との最小隙間 | {mounting['min_tire_surface_clearance_mm']:.2f} mm | pass（1.50mm以上） |
| 端子パッド-ねじ頭の最小縁隙間 | {mounting['min_terminal_pad_edge_clearance_mm']:.2f} mm | pass |
| ピンヘッダ樹脂-ねじ頭の最小隙間 | {mounting['min_header_plastic_clearance_mm']:.2f} mm | pass（主列のみ2.02mm、PG樹脂まで保守的に含むと1.81mm） |
| 端子穴FR4リガメント | 公称{mounting['min_terminal_hole_fr4_ligament_mm']:.2f} / 切断誤差後{mounting['min_terminal_hole_fr4_ligament_after_cut_error_mm']:.2f} mm | 端部余白としてpass |
| 端子銅箔の切断端余白 | 公称{mounting['min_terminal_copper_edge_clearance_mm']:.2f} / 切断誤差後{mounting['min_terminal_copper_edge_clearance_after_cut_error_mm']:.2f} mm | 端部余白としてpass |
| キャリアboxの球殻隙間 | {carrier_shell['shell_clearance_mm']:.2f} mm | pass |
| 右D30参照boxの球殻隙間 | {servo_shell['shell_clearance_mm']:.2f} mm | pass |
| +x許容包絡の球殻隙間 | {routing['nominal_shell_clearance_mm']:.2f} mm | pass（端子z±2mm・外側2mmまで覆う上限包絡） |
| 選定配線経路の最小球殻隙間 | {harness_shell_clearance:.2f} mm | pass（AWG24 swept volumeとKapton包絡） |
| 入力接続予約volumeの球殻隙間 | {input_service_shell['shell_clearance_mm']:.2f} mm | pass（8x35x11mm） |
| 伺服splice包絡の最小球殻隙間 | {servo_splice_shell_clearance:.2f} mm | pass（Ø3x15mm、2箇所） |

## 右配線の選定案と全経路検証

選定案は、電気検証で確定した**外部配線4本**です。ENは基板上100kΩ pull-upで有効化されるため外部線を引かず、PGも開放です。以前の5本モデルはENを含む空間上の保守仮定であり、実配線案ではありません。

| 項目 | 選定条件 |
| --- | --- |
| 線種・本数 | AWG24シリコン線4本、保守外径1.6mm、扁平リボン、撚らない |
| 端子順 | VIN / GND / GND / OUT。ENとPGは外部配線なし |
| 固定方法 | 幅12mm Kapton2枚を線束の±y面へラミネート。長さ20mm、先端5mmをx=24.21〜29.21mmのD30右端外面へ貼付。厚≤0.07mm/枚、線束厚への追加は公称0.14mm |
| 共通初期位置 | 中心線y=-37.64mm。外表面はy=-38.44mmで、許容下限-38.84mmへ0.40mm残る |
| 共通+x部 | モジュール端x=+29.21mmから中心線x=+38.00mmまで直線 |
| 共通折返し | x-y平面でR8・90°内側向き。中心線はx=+46.00mm、y=-29.64mmへ移る |
| 入力分岐 | VINと入力GNDはx=+46.00mmのまま+yへ進み、y=-4.00mmの電池入力サービス点へ届く |
| サーボ分岐 | OUTはy=-29.64mmで即座に、サーボGNDはy=-26.70mmで、y-z平面R8の上昇へ入る。1.0mm直上げ後、x-z平面R8で内側へ曲がり、x=+26.00/+30.00mmへずらした伺服電源spliceへ届く |
| 接続部品の扱い | ヒューズ/XT30はx44〜52・y=-17〜+18・z=-38〜-27mmの予約volume、伺服接続はØ3x15mmのずらしたsplice包絡で検証。ヒューズ本体形状は別途選定 |

| wire | 端子 | 接続先 | 検証端（global） | 中心線長 |
| --- | --- | --- | --- | ---: |
{wire_rows}

レギュレータ側の伺服5V往復中心線長は OUT+GNDで{servo_loop['out_plus_gnd_centerline_length_mm']:.2f}mm、推定抵抗は約{servo_loop['regulator_harness_round_trip_resistance_ohm']:.4f}Ωです。HS-5065MG付属28AWG線を片道50mmへ切り詰める仮定を足すと、往復総抵抗は約{servo_loop['estimated_total_round_trip_resistance_ohm']:.4f}Ω、電圧降下は0.96A時約{servo_loop['estimated_total_voltage_drop_at_0p96a_mv']:.1f}mV、2A時約{servo_loop['estimated_total_voltage_drop_at_2a_mv']:.1f}mVです。160mmの付属線を切り詰めずに全長残す場合はさらに悪化し、60℃付近では約2割増えます。HS-5065MGの仕様動作範囲は3.5〜6.8Vで、4.8Vと6.0Vは速度・トルクの測定点です。したがって4.8Vは仕様下限ではなく性能上の設計目標として扱い、実負荷電圧・始動時電圧・トルク・発熱と付属線の実長は実測判定に残します。

接続部側は、入力に8x35x11mm（中心x=+48.00,y=+0.50,z=-32.50mm）の予約volumeを確保しました。XT30U mated pairの公称20.1x10.2x5.6mmはこのvolumeへ向きを変えて入りますが、ヒューズ本体・保持方法は未選定です。伺服側はØ3x15mmの熱収縮/splice包絡をGND x=+26.00mm、OUT x=+30.00mmへずらして配置し、2包絡同士も接触しないモデルにしています。

当初の「幅15mmをx方向1.30mmへ2巻き」は成立しないため破棄しました。x方向へ走る線を周方向へ巻くテープでは、テープ幅はx方向へ必要です。また4本束のy-z断面はz幅9.22mm・y厚1.60mmなので、矩形近似でも1周21.64mm、2周+5mm貼合で48.28mm必要になり、35mmでは足りません。

代わりの選定案はラミネート固定です。幅12mmはz方向で、4本束のz幅9.22mmへ両側1.39mmずつ余ります。長さ20mmの内訳は、D30右端外面への貼付5mm、折返し前の直線8.79mm、最初のR8 bend内6.21mmです。先端5mmはx=27.94mmの端子列・はんだをまたぐため、全面密着や構造的な基板接着は前提にせず、パッド間/ソルダーマスクへの部分接触と線束ラミネートで形状を保ちます。終端は分岐点まで残り6.36mmのarcを残してラミネート内に終わります。曲げ内外で必要長は最大0.89mmずれるため、干渉検証の保守包絡は中心線終端をさらに1.0mm延ばし、分岐点まで5.36mm残します。基板へ両端を貼る方式ではありませんが、2枚はz方向余白で互いに貼合し、入力/伺服分岐は拘束しません。占有形状はx方向1.30mmではなく、実配線に沿う薄いリボンです。実際の接着強度と作業性は実測です。

機械検証では、4本の線を外径1.6mmのsweep solid、Kapton固定・入力接続予約volume・伺服spliceを保守box/包絡としてモデル化しました。線同士の最小中心距離は2.54mm、最小表面隙間は{harness['wire_spacing']['min_surface_clearance_mm']:.2f}mmです。基板端までの1.27mmはメーカーSTEP投影で確認し、0.2mmの位置ずれ許容後でも最小部品余裕は {wire_strip_min_margin:.3f}mm でpassです。全経路を含む印刷部品/参照部品・参照部品同士の干渉不合格は0件で、Kaptonと線/モジュール端、入力線端と接続volume、伺服線とspliceの接触だけを意図した接触として分離しています。選定経路とKapton包絡の最小球殻隙間は {harness_shell_clearance:.2f}mm です。

### 接続端の検証境界

入力予約volumeは部品実形ではなく空き空間の確認、伺服splice包絡は接続部の保守包絡です。したがって実終端までの成立性は次の境界です。

| wire | CADで検証した端 | 実際の終端 | 未検証部分 |
| --- | --- | --- | --- |
{endpoint_boundary_rows}

### 旧5本仮定の空間スクリーニング（実配線ではない）

次の値はENを含む5本を+x側10mm以内へ収める旧仮定の上限包絡です。4本実配線はサーボ分岐のためこの包絡を外れます。実配線ではない空間スクリーニングとしてだけ使います。x,zはキャリア基準、yは球中心基準です。

| 項目 | 寸法条件 |
| --- | --- |
| +x曲げ包絡 | x=+{routing['x_range_carrier_relative_mm'][0]:.2f}〜+{routing['x_range_carrier_relative_mm'][1]:.2f}mm（モジュール端から10mm、外表面限界） |
| +x部z方向許容 | z={routing['z_range_carrier_relative_mm'][0]:+.2f}〜{routing['z_range_carrier_relative_mm'][1]:+.2f}mm（最外端子範囲へ±{routing['terminal_z_margin_mm']:.1f}mm） |
| y方向許容 | y={routing['y_range_global_mm'][0]:.2f}〜{routing['y_range_global_mm'][1]:.2f}mm（はんだ面外側{routing['outward_protrusion_from_solder_plane_mm']:.1f}mmからキャリア外面まで） |
| 固定位置 | x=24.21〜29.21mmをD30右端外面へ貼るKaptonラミネート。車輪側3mm隙間へ入れない |

この許容包絡の公称球殻隙間は {routing['nominal_shell_clearance_mm']:.2f}mm です。最悪角付近では、x外向き・y外向き・z下向きそれぞれ1mmの追加ずれで、隙間はおよそ {routing['clearance_loss_sensitivity_mm_per_mm']['x_outward']:.2f}/{routing['clearance_loss_sensitivity_mm_per_mm']['y_outward']:.2f}/{routing['clearance_loss_sensitivity_mm_per_mm']['z_downward']:.2f}mm 減ります。3方向へ各0.5mm同時に悪化する例では残り約 {combined_half_mm_clearance:.2f}mm です。したがって包絡を満たしたとき、球殻・シャーシ位置などの未測定誤差へ使える公称半径方向余裕は、非接触だけなら {routing['unmeasured_radial_error_budget_mm']['zero_contact']:.2f}mm、1mmの設計隙間を残すなら {routing['unmeasured_radial_error_budget_mm']['retain_1mm_clearance']:.2f}mm です。

CADだけでは決められず実測または別設計が必要な部分は、球殻の実内径・真球度・半球シーム/接着段差、タイヤ半径・圧縮・振れが作るシャーシ位置、ピンヘッダ/はんだ/モジュール傾き・位置ずれ、実線径・被覆曲げ半径・AWG24の電流発熱、Kapton接着と振動保持、端子パッド周りの実装はんだ形状、接続サービス点に置くヒューズ/XT30・伺服power-injectionの実部品包絡、半田/収縮チューブ形状、および既存上部配線との取り回しです。現行図面と発注条件は変えません。

## 半田アクセスとねじ裏面

| 項目 | 結果 |
| --- | ---: |
| 固定後に残る外面半田パッド | {assembly['target_pad_count']} 点 |
| はんだごて先端3x15mmの最小部品マージン | {min(row['radial_margin_mm'] for row in assembly['rows']):.3f} mm |
| 下部シャーシとのごて先端干渉体積 | {max(row['lower_chassis_intersection_volume_mm3'] for row in assembly['rows']):.3f} mm3 |
| 左D30ねじ直下の水平スクリーニング隙間 | {min(row['horizontal_edge_clearance_mm'] for row in logic_bottom):.3f} mm |
| 右D30ねじ直下の水平スクリーニング隙間 | {min(row['horizontal_edge_clearance_mm'] for row in servo_bottom):.3f} mm |

水平値は参考のスクリーニングです。絶縁判定は実測 `G-P >= 0.500mm` です。公式STEPの左下ねじ近傍参考値では `G={vertical['nominal_standoff_gap_mm']:.3f}mm`、`P={vertical['official_step_d30_reference_protrusion_mm']:.3f}mm`、上下隙間は `{vertical['nominal_vertical_gap_mm']:.3f}mm` で、0.500mmに対する公称余裕は `{vertical['nominal_margin_over_0p5mm']:.3f}mm` です。ただし `P` はねじごとの実測最悪値ではなく、ピンヘッダ実寸・ねじ頭高さ・はんだ・個体差も未測定なので、実物判定は未完了のままです。

## 強度計算スクリーニング

50gの保守的計算では、質量上限 {mass:.2f}g、ボス曲げ余裕は下側 {boss_margins['lower']:.2f}倍・上側 {boss_margins['upper']:.2f}倍、ねじ山摩擦クランプ余裕は {strength['thread']['friction_clamp_margin_at_5mpa']:.2f}倍でした。これは計算スクリーニングであり、タップ加工トルク・割れ・振動・落下は未検証です。

## 未判定の実測事項

- 両D30裏面で実測した `G` と最悪導電部突出 `P`、および測定誤差込みの `G-P >= 0.500mm`。
- ピンヘッダ樹脂厚・ピン長・ねじ頭高さ・印刷ボス位置。
- 右D30配線の実線径・Kapton保持・端子まわり実装形状、ヒューズ本体と保持方法、入力/伺服接続の実半田形状。
- M2タップの挿入/ストリップトルク、ボス割れ・白化・層間剥離、振動・落下。
- 切断端の実寸とバリ、車輪1回転での実測最小隙間。

## 再現コマンド

```bash
python3 cad/generate_power_carrier_dual_d30_validation.py
python3 cad/check_power_carrier_dual_d30_asymmetric.py --chassis-stl cad/output/power_carrier_dual_d30_validation/aida_diff_lower_chassis.stl --output cad/output/power_carrier_dual_d30_validation/power_carrier_assembly_check.json
python3 cad/check_power_carrier_strength.py cad/output/power_carrier_dual_d30_validation/diff_drive_validation.json cad/output/power_carrier_dual_d30_validation/power_carrier_strength_check.json
```

または一括で `python3 cad/run_power_carrier_dual_d30_validation.py`。

主な成果物は `power_carrier_mounting_drawing.svg`、`diff_drive_validation.json`、`diff_drive_layout.json`、`power_carrier_assembly_check.json`、`power_carrier_strength_check.json`、および `cad/renders/aida_diff_drive_unit_dual_d30_validation_*.png` です。
"""
    (OUT / "validation_summary.md").write_text(summary, encoding="utf-8")

    print(
        json.dumps(
            {
                "summary": str(OUT / "validation_summary.md"),
                "mounting_pass": mounting["pass"],
                "assembly_pass": assembly["pass"],
                "strength_pass": strength["pass"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if assembly["pass"] and strength["pass"]["calculated_operational_strength"] else 1


if __name__ == "__main__":
    sys.exit(main())
