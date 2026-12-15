#!/usr/bin/env python3
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PURCHASE = ROOT / "docs" / "purchase-list-2026-12-09.md"
DESIGN = ROOT / "docs" / "electrical-design-2026-12-09.md"
LAYOUT = ROOT / "docs" / "electrical-layout-2026-12-09.json"


def fail(message: str) -> None:
    print(f"FAIL {message}")
    sys.exit(1)


def passed(message: str) -> None:
    print(f"PASS {message}")


def yen(value: str) -> int:
    return int(value.replace("¥", "").replace(",", ""))


def purchase_order_rows(text: str) -> list[str]:
    rows = []
    in_table = False
    for line in text.splitlines():
        if line.startswith("| 区分 |"):
            in_table = True
            continue
        if in_table and line.startswith("|---"):
            continue
        if in_table and line.startswith("|"):
            rows.append(line)
            continue
        if in_table and rows:
            break
    if len(rows) < 30:
        fail(f"purchase table row count is too small: {len(rows)}")
    return rows


def validate_purchase_totals(text: str) -> None:
    rows = purchase_order_rows(text)

    electrical_rows = []
    mechanical_rows = []
    for row in rows:
        cells = [cell.strip() for cell in row.strip("|").split("|")]
        if len(cells) != 9:
            fail(f"malformed purchase row: {row}")
        if cells[0] == "球殻" or mechanical_rows:
            mechanical_rows.append(cells)
        else:
            electrical_rows.append(cells)

    for cells in electrical_rows + mechanical_rows:
        quantity_match = re.match(r"(\d+)", cells[3])
        if quantity_match and cells[4].startswith("¥"):
            quantity = int(quantity_match.group(1))
            expected_row_subtotal = quantity * yen(cells[4])
            actual_row_subtotal = yen(cells[5])
            if actual_row_subtotal != expected_row_subtotal:
                fail(f"row subtotal mismatch for {cells[1]}: {actual_row_subtotal} != {quantity} * {yen(cells[4])}")

    def subtotal_sum(group: list[list[str]]) -> int:
        return sum(yen(cells[5]) for cells in group)

    electrical = subtotal_sum(electrical_rows)
    mechanical = subtotal_sum(mechanical_rows)
    total = electrical + mechanical

    expected_electrical = yen(re.search(r"電装・音声・電源小計: \*\*約(¥[\d,]+)\*\*", text).group(1))
    expected_mechanical = yen(re.search(r"機構小計: \*\*約(¥[\d,]+)\*\*", text).group(1))
    expected_total = yen(re.search(r"合計: \*\*約(¥[\d,]+) \+ 送料\*\*", text).group(1))

    if electrical != expected_electrical:
        fail(f"electrical subtotal {electrical} != documented {expected_electrical}")
    if mechanical != expected_mechanical:
        fail(f"mechanical subtotal {mechanical} != documented {expected_mechanical}")
    if total != expected_total:
        fail(f"total {total} != documented {expected_total}")

    hold = sum(yen(cells[5]) for cells in electrical_rows + mechanical_rows if cells[8] == "保留")
    expected_hold = yen(re.search(r"うち磁石・回転マスト保留候補: \*\*約(¥[\d,]+)\*\*", text).group(1))
    expected_orderable = yen(re.search(r"磁石・回転マスト保留候補を除く発注可能分: \*\*約(¥[\d,]+)\*\*", text).group(1))
    if hold != expected_hold:
        fail(f"hold subtotal {hold} != documented {expected_hold}")
    if total - hold != expected_orderable:
        fail(f"orderable subtotal {total - hold} != documented {expected_orderable}")
    passed(f"purchase totals electrical={electrical} mechanical={mechanical} total={total} hold={hold}")


def validate_required_parts(text: str) -> None:
    required = [
        "ESP32-S3-DEV-KIT-N16R8",
        "MG12A06E-060310-50",
        "DRV8833",
        "ICM-42688-P",
        "VL53L4CD",
        "ESP32-S3-Touch-LCD-1.28",
        "XIAO ESP32S3 Sense",
        "MAX98357A",
        "HS-5065MG",
        "KEEPPOWER P1832J",
        "Keystone 1047",
        "PCB32-73",
        "D24V22F5",
        "D24V22F6",
        "XT30U",
        "ILF-18-5A",
        "DTP502035(PHR)",
        "Adafruit Micro Lipo",
        "Molex PicoBlade",
        "Adafruit JST-PH 2-Pin",
    ]
    order_table = "\n".join(purchase_order_rows(text))
    for part in required:
        if part not in order_table:
            fail(f"missing required part {part}")
    forbidden = ["INMP441", "SN74AHCT125N", "18650用2直列バッテリーボックス", "502030 LiPo 3.7V 200mAh", "Keystone 1049P", "D36V6F3", "S9V11E2F5", "HOBBYWING UBEC"]
    for part in forbidden:
        if part in order_table:
            fail(f"forbidden part still present in order table {part}")
    corrected_geometry = [
        "公差上限32mm、後部円筒Ø12.2mm",
        "検証包絡86×42×20.5mm",
        "`(25,0,-2.75)`",
        "設計包絡38×21×6.2mm",
        "頭部内中心 `(0,-6,7.8)`",
    ]
    for phrase in corrected_geometry:
        if phrase not in order_table:
            fail(f"corrected mechanical geometry missing from order table: {phrase}")
    passed("required and forbidden purchase parts")


def validate_pin_table(text: str) -> None:
    match = re.search(r"## 本体ピン割り当て\n\n(?:.|\n)*?\n(\| 機能 \| ESP32-S3 GPIO \|(?:.|\n)*?)\n\n", text)
    if not match:
        fail("pin table not found")
    rows = [line for line in match.group(1).splitlines() if line.startswith("|") and not line.startswith("|---")]
    pins: list[int] = []
    for row in rows[1:]:
        cells = [cell.strip() for cell in row.strip("|").split("|")]
        if len(cells) < 2:
            continue
        try:
            pins.append(int(cells[1]))
        except ValueError:
            fail(f"non-numeric GPIO in pin table row: {row}")
    duplicates = sorted({pin for pin in pins if pins.count(pin) > 1})
    if duplicates:
        fail(f"duplicate GPIO assignments {duplicates}")
    bootstrap = sorted(set(pins) & {0, 3, 45, 46})
    if bootstrap:
        fail(f"bootstrap pins assigned {bootstrap}")
    expected = {
        1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18,
        21, 39, 40, 41, 42, 47, 48,
    }
    if set(pins) != expected:
        fail(f"pin set differs: missing={sorted(expected - set(pins))} extra={sorted(set(pins) - expected)}")
    passed(f"pin table unique count={len(pins)}")


def validate_power_math(text: str) -> None:
    pack_max_v = 8.4
    max_duty = 0.75
    motor_average_v = pack_max_v * max_duty
    if motor_average_v > 6.5:
        fail(f"motor duty average too high: {motor_average_v}")
    adc_v = pack_max_v * 33.0 / (100.0 + 33.0)
    if adc_v > 3.0:
        fail(f"battery ADC divider too high: {adc_v}")
    if "kMaxDuty = 0.75`を維持" not in text:
        fail("max-duty policy is missing")
    if "カメラ連続配信は行いません" not in text:
        fail("head camera power rule is missing")
    passed(f"power math motor_avg={motor_average_v:.2f}V adc_max={adc_v:.2f}V")


def validate_mechanical_evidence(text: str) -> None:
    required_phrases = [
        "干渉150組でfailureは0",
        "干渉433組でfailureは0",
        "38×21×6.2mm包絡",
        "111.453mm³",
        "267.4mm³",
        "スピーカー/アンプブラケットとマイク音道の幾何確認は済んでいます",
        "モーター後端〜リアストップ隙間は0.50mm",
        "63.4mm保守包絡",
    ]
    for phrase in required_phrases:
        if phrase not in text:
            fail(f"missing mechanical evidence phrase: {phrase}")
    passed("mechanical evidence statements")


def validate_diagram_assets(text: str) -> None:
    assets = [
        "body-power-wiring.svg",
        "body-circuit-schematic.svg",
        "body-signal-wiring.svg",
        "head-power-harness.svg",
    ]
    for asset in assets:
        if f"assets/{asset}" not in text:
            fail(f"design document does not reference {asset}")
        if not (ROOT / "docs" / "assets" / asset).exists():
            fail(f"missing generated diagram {asset}")
    passed("diagram references and assets")


def validate_layout() -> None:
    layout = json.loads(LAYOUT.read_text(encoding="utf-8"))
    if layout["units"] != "mm":
        fail("layout units must be mm")
    if layout["power_carrier"]["size"] != [58.0, 1.2, 24.0]:
        fail("power carrier size mismatch")
    if layout["power_carrier"]["center"] != [0.0, -32.1, -38.5]:
        fail("power carrier center mismatch")
    expected_centers = {
        "d24v22f5_logic": [-19.0, -39.2, -38.5],
        "d24v22f6_servo": [19.0, -39.2, -38.5],
        "drv8833": [0.0, -37.7, -38.5],
    }
    names = [module["name"] for module in layout["modules"]]
    if names != ["d24v22f5_logic", "d24v22f6_servo", "drv8833"]:
        fail(f"layout module set mismatch: {names}")

    for module in layout["modules"]:
        if module["center"] != expected_centers[module["name"]]:
            fail(f"module center mismatch: {module['name']}")
    speaker = layout.get("speaker_reference")
    if speaker is None or speaker["size"] != [11.2, 28.0, 28.0] or speaker["center"] != [25.0, 0.0, -2.75]:
        fail("speaker reference mismatch")
    breakout = layout.get("head_battery_breakout_reference")
    if breakout is None or breakout["size"] != [13.5, 10.5, 8.0] or breakout["center"] != [3.0, -3.0, 26.0]:
        fail("head battery breakout reference mismatch")
    amplifier = layout.get("audio_amp_reference")
    if amplifier is None or amplifier["size"] != [20.4, 4.0, 21.0] or amplifier["center"] != [0.0, -20.0, -6.25]:
        fail("audio amp reference mismatch")
    if layout["mounting"]["module_gap_mm"] != 2.54:
        fail("module mounting gap mismatch")
    if "mount empty carrier" not in layout["mounting"]["assembly_order"]:
        fail("carrier assembly order missing")

    motor = layout.get("motor_reference")
    if motor is None or "32.0 mm" not in motor["validation_envelope"] or "12.2 mm" not in motor["validation_envelope"]:
        fail("maximum-tolerance MG12 envelope missing")
    fasteners = layout.get("frame_fastener_interface")
    if fasteners is None or fasteners["m3_hole_centers"] != "x +/-13 mm, y +/-12 mm" or "M3x10" not in fasteners["screw"]:
        fail("frame fastener interface mismatch")

    head = layout.get("head_layout")
    if head is None:
        fail("head layout missing")
    if head["battery"]["size"] != [38.0, 21.0, 6.2] or head["battery"]["center"] != [0.0, -6.0, 7.8]:
        fail("head battery layout mismatch")
    if head["xiao_sense_stack"]["size"] != [22.5, 19.0, 8.8] or head["xiao_sense_stack"]["center"] != [3.0, -0.5, 16.0]:
        fail("XIAO layout mismatch")
    if head["display"]["center_x"] != -9.0 or head["display"]["center_z"] != 24.0 or head["display"]["pocket_diameter"] != 39.41:
        fail("head display layout mismatch")
    if head["microphone_port"]["center"] != [3.7, 5.85, 20.4] or head["microphone_port"]["duct_inner_diameter"] != 3.6:
        fail("microphone port layout mismatch")
    validation_result = layout["validation_result"]
    if validation_result.get("head_total_mass_estimate_g") != 59.13 or validation_result.get("microphone_bore_blocked_volume_mm3") != 0.0:
        fail("head validation metadata mismatch")

    carrier_center_x, _, carrier_center_z = layout["power_carrier"]["center"]

    def span_xz(module: dict) -> tuple[tuple[float, float], tuple[float, float]]:
        x, _, z = module["center"]
        sx, _, sz = module["size"]
        x -= carrier_center_x
        z -= carrier_center_z
        return (x - sx / 2, x + sx / 2), (z - sz / 2, z + sz / 2)

    carrier_width = layout["power_carrier"]["size"][0]
    carrier_height = layout["power_carrier"]["size"][2]
    for module in layout["modules"]:
        (x0, x1), (z0, z1) = span_xz(module)
        if x0 < -carrier_width / 2 or x1 > carrier_width / 2 or z0 < -carrier_height / 2 or z1 > carrier_height / 2:
            fail(f"module outside carrier: {module['name']}")
    for index, first in enumerate(layout["modules"]):
        ax, az = span_xz(first)
        for second in layout["modules"][index + 1 :]:
            bx, bz = span_xz(second)
            overlap_x = min(ax[1], bx[1]) - max(ax[0], bx[0])
            overlap_z = min(az[1], bz[1]) - max(az[0], bz[0])
            if overlap_x > 0 and overlap_z > 0:
                fail(f"module footprint overlap: {first['name']} / {second['name']}")

    result = layout["validation_result"]
    if result["printed_reference_interference_pairs"] != 150 or result["printed_reference_interference_failures"] != 0:
        fail("printed/reference interference result mismatch")
    if result["reference_reference_interference_pairs"] != 433 or result["reference_reference_interference_failures"] != 0:
        fail("reference/reference interference result mismatch")
    passed("electrical layout metadata")


def main() -> None:
    purchase_text = PURCHASE.read_text(encoding="utf-8")
    design_text = DESIGN.read_text(encoding="utf-8")
    validate_purchase_totals(purchase_text)
    validate_required_parts(purchase_text)
    validate_pin_table(design_text)
    validate_power_math(design_text)
    validate_mechanical_evidence(design_text)
    validate_diagram_assets(design_text)
    validate_layout()
    print("PASS electrical design validation")


if __name__ == "__main__":
    main()
