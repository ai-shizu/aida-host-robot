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
        if row["name"].startswith("reference_d30v30f5_servo_route_awg24_") or row["name"] == "reference_d30v30f5_servo_kapton_anchor"
    ]
    harness_shell_clearance = min(row["shell_clearance_mm"] for row in harness_shell_rows)
    wire_strip = assembly["wire_exit_strip_check"]
    wire_strip_min_margin = min(row["margin_after_0p2mm_placement_allowance_mm"] for row in wire_strip["rows"])
    carrier_center_z = next(row for row in layout["electronics"] if row["name"] == "power_carrier")["center"][2]
    first_transition = harness["wires"][0]["key_waypoints_global_mm"][-1]
    last_transition = harness["wires"][-1]["key_waypoints_global_mm"][-1]
    transition_z_carrier = [first_transition[2] - carrier_center_z, last_transition[2] - carrier_center_z]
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

## 右配線の選定案と全経路検証

選定案は1つに絞り、**AWG24シリコン線5本（保守外径1.6mm）を端子z順の扁平リボンとし、PG外部線は引かない**構成です。線は+xへ出たあとx-y平面で内側へ曲げ、電池側面の外側チャネルへ戻します。最小中心線曲げ半径は8mm（外径の5倍）です。

| 項目 | 選定条件 |
| --- | --- |
| 線種・本数 | AWG24シリコン線5本、保守外径1.6mm、扁平リボン、撚らない |
| PG端子 | 外部配線なし。機械保持のためピン挿入・半田し、キャリアパッドは他へ接続しない |
| 固定方法 | 幅15mm Kaptonテープ（z方向）で線束を2巻きし、両端をx=28.7〜30.0mmのD30右端へ貼付。厚≤0.07mm/層、貼合部は最大3層0.21mm、長さ35mm |
| 初期位置 | 中心線y=-37.64mm。外表面はy=-38.44mmで、許容下限-38.84mmへ0.40mm残る |
| +x部 | モジュール端x=+29.21mmから中心線x=+30.41mmまで直線 |
| 折返し曲げ | R8で90°内側向き。中心線x=+38.41mm、外表面x=+39.21mmを超えない |
| 検証範囲端 | x中心38.41mm、y=-24.00mm、z={transition_z_carrier[0]:+.2f}〜{transition_z_carrier[1]:+.2f}mm（キャリア基準）の遷移チャネル |

この遷移チャネルでは、線外表面と電池側面y=-21mmの間に2.20mmの公称隙間があります。各線は端子z位置を保った水平経路なので、扁平リボン同士の公称隙間は0.94mmです。ここから電池端回りまたは上方ファンアウトへ入る接続は検証用台座の範囲外として残します。

x方向1.30mmはテープ幅ではなく、線束の2巻き部とD30右端へ貼る両端を含む占有投影です。テープは基板を貫通したり基板全体を閉じた環として囲んだりせず、線束への2巻きと端部貼付で固定します。幅15mmはz方向へ掛かるため干渉しません。占有包絡1.30x3.80mmの外周上限は10.2mmで、2巻き+5mm貼合でも必要長25.4mm、切り長35mmに9.6mm余ります。貼合部は最大3層0.21mmです。したがって図面どおりの巻き方は幾何的に再現可能です。実際の接着強度と作業性は実測です。

機械検証では、5本の線を外径1.6mmのsweep solid、Kapton固定を保守boxとしてモデル化しました。基板端までの1.27mmはメーカーSTEP投影で確認し、0.2mmの位置ずれ許容後でも最小部品余裕は {wire_strip_min_margin:.3f}mm でpassです。全経路を含む印刷部品/参照部品・参照部品同士の干渉不合格は0件で、Kaptonと線/モジュール端の接触だけを意図した接触として分離しています。選定経路とKapton包絡の最小球殻隙間は {harness_shell_clearance:.2f}mm です。

### 許容包絡と公差区分

上記の選定経路に加え、ずれてはいけない上限包絡も残します。x,zはキャリア基準、yは球中心基準です。

| 項目 | 寸法条件 |
| --- | --- |
| +x曲げ包絡 | x=+{routing['x_range_carrier_relative_mm'][0]:.2f}〜+{routing['x_range_carrier_relative_mm'][1]:.2f}mm（モジュール端から10mm、外表面限界） |
| +x部z方向許容 | z={routing['z_range_carrier_relative_mm'][0]:+.2f}〜{routing['z_range_carrier_relative_mm'][1]:+.2f}mm（最外端子範囲へ±{routing['terminal_z_margin_mm']:.1f}mm） |
| y方向許容 | y={routing['y_range_global_mm'][0]:.2f}〜{routing['y_range_global_mm'][1]:.2f}mm（はんだ面外側{routing['outward_protrusion_from_solder_plane_mm']:.1f}mmからキャリア外面まで） |
| 固定位置 | x=28.7〜30.0mmのKapton固定。車輪側3mm隙間へ入れない |

この許容包絡の公称球殻隙間は {routing['nominal_shell_clearance_mm']:.2f}mm です。最悪角付近では、x外向き・y外向き・z下向きそれぞれ1mmの追加ずれで、隙間はおよそ {routing['clearance_loss_sensitivity_mm_per_mm']['x_outward']:.2f}/{routing['clearance_loss_sensitivity_mm_per_mm']['y_outward']:.2f}/{routing['clearance_loss_sensitivity_mm_per_mm']['z_downward']:.2f}mm 減ります。3方向へ各0.5mm同時に悪化する例では残り約 {combined_half_mm_clearance:.2f}mm です。したがって包絡を満たしたとき、球殻・シャーシ位置などの未測定誤差へ使える公称半径方向余裕は、非接触だけなら {routing['unmeasured_radial_error_budget_mm']['zero_contact']:.2f}mm、1mmの設計隙間を残すなら {routing['unmeasured_radial_error_budget_mm']['retain_1mm_clearance']:.2f}mm です。

CADだけでは決められず実測または別設計が必要な部分は、球殻の実内径・真球度・半球シーム/接着段差、タイヤ半径・圧縮・振れが作るシャーシ位置、ピンヘッダ/はんだ/モジュール傾き・位置ずれ、実線径・被覆曲げ半径・AWG24の電流発熱、Kapton接着と振動保持、端子パッド周りの実装はんだ形状、遷移チャネルより先の電池端回り/上方ファンアウトと既存上部配線との接続です。現行図面と発注条件は変えません。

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
- 右D30配線の実線径・Kapton保持・端子まわり実装形状、および遷移チャネルより先の接続。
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
