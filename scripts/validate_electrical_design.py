#!/usr/bin/env python3
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PURCHASE = ROOT / "docs" / "purchase-list-2026-12-09.md"
DESIGN = ROOT / "docs" / "electrical-design-2026-12-09.md"
LAYOUT = ROOT / "docs" / "electrical-layout-2026-12-09.json"
HEAD_VALIDATION = ROOT / "cad" / "output" / "head_validation.json"
YEAR_END = ROOT / "docs" / "year-end-purchase-risk-2026-12-17.md"
ORDER_CHECKLIST = ROOT / "docs" / "order-checklist-2026-12-19.md"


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

    all_rows = electrical_rows + mechanical_rows
    hold = sum(yen(cells[5]) for cells in all_rows if cells[8] == "実測用（本番保留）")
    expected_hold = yen(re.search(r"うち実測用（本番保留）6行: \*\*約(¥[\d,]+)\*\*", text).group(1))
    expected_orderable = yen(re.search(r"実測用（本番保留）を除く参考残額: \*\*約(¥[\d,]+)\*\*（発注許可ではない）", text).group(1))
    if hold != expected_hold:
        fail(f"hold subtotal {hold} != documented {expected_hold}")
    if total - hold != expected_orderable:
        fail(f"orderable subtotal {total - hold} != documented {expected_orderable}")

    power_hold = sum(
        yen(cells[4]) * int(re.match(r"(\d+)", cells[2]).group(1))
        for cells in all_rows
        if cells[8] == "購入保留（製作図確認前）"
    )
    if power_hold != 10651:
        fail(f"power purchase hold {power_hold} != 10651")
    magnet_hold = sum(
        yen(cells[4]) * int(re.match(r"(\d+)", cells[2]).group(1))
        for cells in all_rows
        if cells[8] == "購入保留（磁気条件未確定）"
    )
    if magnet_hold != 440:
        fail(f"magnet purchase hold {magnet_hold} != 440")
    battery_hold = sum(
        yen(cells[4]) * int(re.match(r"(\d+)", cells[2]).group(1))
        for cells in all_rows
        if cells[8] == "購入保留（電池側実装未確定）"
    )
    if battery_hold != 1084:
        fail(f"battery-side implementation purchase hold {battery_hold} != 1084")
    for phrase in (
        "電源2行の購入保留（参考）: **約¥10,651**",
        "電源用M2×8 4本の購入保留（参考）: **約¥1,136**",
        "電源関連保留計（参考）: **約¥11,787**",
        "電池側実装購入保留（設計参考）: **約¥1,084**",
        "電源/電池側実装購入保留を除く本番用見積額: **約¥55,082**",
        "電源・電池側実装込み設計参考合計: **約¥77,186 + 送料**",
        "55,082+9,233=64,315",
        "64,315+10,651+1,136+1,084=77,186",
        "価格基準の区別",
        "国内調達先差額 **+¥9,122**",
        "64,315+9,122=73,437",
    ):
        if phrase not in text:
            fail(f"power purchase-hold split missing: {phrase}")

    material_rows = [cells for cells in all_rows if cells[0].startswith("3Dプリント材料")]
    if material_rows:
        fail("3D printer filament rows must stay out of the purchase table")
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
        "2211S-40G-85",
        "D30V30F5",
        "D24V22F6",
        "XT30U",
        "ILF-18-5A",
        "DTP502035(PHR)",
        "Adafruit Micro Lipo",
        "Molex PicoBlade",
        "Adafruit JST-PH 2-Pin",
    ]
    order_rows = purchase_order_rows(text)
    ordered_part_names = "\n".join(row.strip("|").split("|")[1].strip() for row in order_rows)
    order_table = "\n".join(order_rows)
    for part in required:
        if part not in ordered_part_names:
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


def validate_pr65_purchase_gate(purchase_text: str, design_text: str) -> None:
    required = [
        "起動を含む14秒",
        "forwardは12.005秒",
        "reverseは11.820秒",
        "停止指令0.005秒後",
        "0.285秒",
        "両方向とも停止評価不能",
        "離脱後の距離は停止距離とし",
        "実機不適合とは断定し",
        "実機測定が必要な項目",
        "シリコンタイヤの荷重-変位",
        "タイヤ/アクリル摩擦とクリープ",
        "マストキャップ実接触荷重配分",
        "計6品",
        "床転がり抵抗0.01",
        "停止後6秒",
        "0.00004〜0.00033m/s",
        "net約27mm・path約58mm",
        "硬接触や磁石2〜4倍だけでは制御された停止",
        "決定的な未測定量は床転がり抵抗とタイヤ接触",
        "本番採用を保留",
        "実測用1台分として購入する判断を支持",
        "電池バックアップ付き時計（RTC）",
    ]
    forbidden = [
        "停止指令0.195秒後",
        "停止指令0.170秒前",
        "12.175秒",
        "12.500秒",
        "11.985秒",
        "+44.0mm",
        "-13.9mm",
        "forward74.8mm/reverse34.7mm",
        "forward40.0mm/reverse13.8mm",
        "0.029/0.015m/s",
        "0.006/0.002m/s",
    ]
    for text_name, text in (("purchase list", purchase_text), ("electrical design", design_text)):
        for phrase in required:
            if phrase not in text:
                fail(f"PR65 purchase gate missing from {text_name}: {phrase}")
        for phrase in forbidden:
            if phrase in text:
                fail(f"superseded purchase evidence remains in {text_name}: {phrase}")
    passed("PR65 purchase gate")


def validate_xiao_year_end_constraints(purchase_text: str, year_end_text: str) -> None:
    purchase_required = [
        "Amazon代替（ヘッダ未実装）](https://www.amazon.co.jp/dp/B0C69FFVHH)",
        "ヘッダ未実装の8.8mm stack前提",
        "差額+¥1,956は年末資料だけで扱う",
        "ヘッダ付きB0DRNW6KMGはピンが0.7mmのXIAO-LiPo隙間へ入る",
        "個体の技適表示は受入時確認",
        "センサーPIDと最初のJPEG、カメラ外形、マイク位置を確認",
    ]
    year_end_required = [
        "B0C69FFVHH](https://www.amazon.co.jp/dp/B0C69FFVHH)（¥4,980、在庫表示）",
        "B0DRNW6KMG](https://www.amazon.co.jp/dp/B0DRNW6KMG)（¥5,980）はピン突出",
        "表価格¥3,024とAmazon代替価格¥4,980は混ぜない",
        "差額+¥1,956はXIAO節だけに記し",
        "公称隙間は0.7mmしかない",
        "ヘッダなしstackの最大高さは約8.75mm",
        "現行頭部にそのまま使う候補から除外",
        "技適217-230892",
        "正規品と個体の技適表示を確認する",
        "OV2640/OV3660/OV5640",
        "sensor PIDと最初のJPEG",
    ]
    for phrase in purchase_required:
        if phrase not in purchase_text:
            fail(f"XIAO purchase constraint missing: {phrase}")
    for phrase in year_end_required:
        if phrase not in year_end_text:
            fail(f"XIAO year-end constraint missing: {phrase}")
    for text_name, text in (("purchase list", purchase_text), ("year-end", year_end_text)):
        for phrase in (
            "%E3%81%AF%E3%82%93%E3%81%A0",
            "bian-huanmojuru",
            "yusounohouhoutokosuto",
            "robotto-gong-xuetorc",
        ):
            if phrase in text:
                fail(f"encoded or romanized URL fragment remains in {text_name}: {phrase}")
    passed("XIAO year-end procurement constraints")


def validate_year_end_reclassification(purchase_text: str, year_end_text: str) -> None:
    purchase_required = [
        "手持ち品による購入表の削減額は現時点で¥0",
        "黒い帯電防止袋の中身は写真だけでは特定できない",
        "小物一式¥1,751は残す",
        "先行9品+実測追加購入7品¥21,239",
        "追加本番用20行¥43,076",
        "電源購入保留2行¥10,651",
        "プリンタ本体もPETG/LW-PLAも購入表へ入れない",
        "PR #66",
        "PR #72",
        "本番発注と印刷は保留",
    ]
    year_end_required = [
        "先行9品+実測追加購入7品 | **¥21,239**",
        "追加本番用20行 | **¥43,076**",
        "参考: 本番用見積額 | **¥55,082**",
        "参考: 電源購入保留 | **¥10,651**",
        "設計参考の電源関連保留計は¥11,787",
        "参考: 実測関連計 | **¥9,233**",
        "発注見積（設計表価格・電源/磁石/電池側実装保留除外） | **¥64,315**",
        "国内調達候補（電源/磁石/電池側実装保留除外） | **¥73,437**",
        "電源・電池側実装込み設計参考合計 | **¥77,186**",
        "34行¥48,568+送料",
        "残り12行¥24,869",
        "48,568+9,035+15,834=73,437",
        "T4最終結果",
        "PR #66",
        "PR #72",
        "磁石は購入保留",
        "MNT0578",
        "stock_find=false",
        "本番発注と印刷は保留",
        "φ2.4mmのM2穴が4か所すべてφ1mm格子穴と0.724mm重なり",
        "0.976mmで必要な1.32mm未満",
        "10mm配線はx=9.5〜21mmで、はんだ面から外側2mm以内またはキャリア側へ寄せた扁平束に限定",
        "外側2点(±25.40,-6.35)mm、内側2点(±10.16,+8.89)mm",
        "最寄りの実装端子穴まで中心間5.08mm（2ピッチ）",
        "水平0.137mmは参考値",
        "上下隙間G−Pだけで0.500mm以上",
        "公称0.89mmから許容できる低下は0.390mm",
        "5ピンヘッダ樹脂と右下M2ねじ頭が0.204mm干渉",
        "切断誤差込み最小0.06mm",
        "代替購入候補から外す",
        "円建てで計算できる差額の合計は **+¥9,122**",
        "発注許可ではない",
    ]

    def section(markdown: str, heading: str) -> str:
        if heading not in markdown:
            fail(f"year-end section missing: {heading}")
        remainder = markdown.split(heading, 1)[1]
        return re.split(r"\n### |\n## ", remainder, maxsplit=1)[0]

    def table_rows(markdown: str, first_header: str) -> list[list[str]]:
        def split_row(line: str) -> list[str] | None:
            stripped = line.strip()
            if "|" not in stripped:
                return None
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            return cells if len(cells) >= 2 else None

        lines = markdown.splitlines()
        for index, line in enumerate(lines[:-1]):
            header = split_row(line)
            if header is None or header[0] != first_header:
                continue
            delimiter = split_row(lines[index + 1])
            if delimiter is None or len(delimiter) != len(header):
                continue
            if not all(re.fullmatch(r":?-{3,}:?", cell.replace(" ", "")) for cell in delimiter):
                continue
            rows = []
            for row_line in lines[index + 2 :]:
                cells = split_row(row_line)
                if cells is None:
                    break
                if len(cells) != len(header):
                    fail(f"malformed markdown table row: expected {len(header)} columns, got {len(cells)}")
                rows.append(cells)
            return rows
        return []

    def first_yen(value: str) -> int:
        match = re.search(r"¥([\d,]+)", value)
        if match is None:
            fail(f"year-end amount missing: {value}")
        return int(match.group(1).replace(",", ""))

    def signed_yen(value: str) -> int | None:
        match = re.search(r"([+-]?)¥([\d,]+)", value)
        if not match:
            return None
        amount = int(match.group(2).replace(",", ""))
        return -amount if match.group(1) == "-" else amount

    detail_expectations = {
        "### 追加本番用20行の現時点の購入先": (20, 43076),
        "### 静的実測購入2品と磁石保留の現時点の購入先": (3, 1792),
        "### 実寸走行・停止実測用5品の現時点の購入先": (5, 7441),
    }
    detail_totals = []
    for heading, (expected_count, expected_sum) in detail_expectations.items():
        rows = table_rows(section(year_end_text, heading), "品目")
        amounts = []
        for cells in rows:
            if len(cells) != 4:
                fail(f"malformed year-end detail row in {heading}: {cells}")
            amounts.append(first_yen(cells[2]))
        if len(rows) != expected_count or sum(amounts) != expected_sum:
            fail(f"year-end detail mismatch in {heading}: rows {len(rows)}/{sum(amounts)} != {expected_count}/{expected_sum}")
        if heading == "### 静的実測購入2品と磁石保留の現時点の購入先":
            magnet_rows = [cells for cells in rows if "MNT0578" in cells[0]]
            if len(magnet_rows) != 1 or magnet_rows[0][1] != "0":
                fail(f"year-end magnet purchase-hold quantity mismatch: {magnet_rows}")
        detail_totals.append(sum(amounts))

    route_rows = table_rows(section(year_end_text, "### 年内優先の経路判断"), "部品")
    if len(route_rows) != 5:
        fail(f"year-end route row count mismatch: {len(route_rows)} != 5")
    route_delta = 0
    for cells in route_rows:
        amount = signed_yen(cells[2]) if len(cells) == 4 else None
        if amount is not None:
            route_delta += amount

    power_rows = table_rows(section(year_end_text, "### 電源購入保留2行"), "品目")
    if len(power_rows) != 2:
        fail(f"year-end power-hold row count mismatch: {len(power_rows)} != 2")
    power_reference_total = 0
    for cells in power_rows:
        if len(cells) != 4 or cells[1] != "0":
            fail(f"year-end power-hold row is not zero-order: {cells}")
        power_reference_total += yen(cells[2])
    if power_reference_total != 10651:
        fail(f"year-end power-hold reference total mismatch: {power_reference_total} != 10651")

    advance = 12006
    production_additional = detail_totals[0]
    measurement_total = detail_totals[1] + detail_totals[2]
    production_total = advance + production_additional
    order_estimate = production_total + measurement_total
    power_related_hold = 11787
    if advance + measurement_total != 21239:
        fail("year-end advance/measurement arithmetic mismatch")
    battery_hold = 1084
    if production_total != 55082 or order_estimate != 64315:
        fail("year-end production/order arithmetic mismatch")
    if order_estimate + power_related_hold + battery_hold != 77186:
        fail("year-end power/battery-inclusive reference arithmetic mismatch")
    battery_rows = table_rows(section(year_end_text, "### 電池側実装購入保留2行"), "品目")
    if len(battery_rows) != 2 or sum(yen(cells[2]) for cells in battery_rows) != battery_hold or any(cells[1] != "0" for cells in battery_rows):
        fail(f"year-end battery-side hold mismatch: {battery_rows}")
    if detail_totals != [43076, 1792, 7441] or route_delta != 9122:
        fail(f"year-end detail/route totals mismatch: {detail_totals}, route {route_delta}")
    for phrase in purchase_required:
        if phrase not in purchase_text:
            fail(f"year-end classification missing from purchase list: {phrase}")
    for phrase in year_end_required:
        if phrase not in year_end_text:
            fail(f"year-end classification missing: {phrase}")
    passed("year-end purchase reclassification")

def validate_order_checklist(text: str) -> None:
    required = [
        "設計表価格の発注見積: **¥64,315 + 送料**",
        "国内調達先差額 **+¥9,122** を含まない設計参考",
        "電源・電池側実装込み設計参考合計は **¥77,186 + 送料**",
        "64,315+9,122=73,437",
        "国内発送候補の円建て分（海外発送TMEと電源/磁石/電池側実装保留を除く）: **¥73,437 + 各店送料**",
        "確実に購入できる範囲と判断した分: **¥48,568 + 各店送料**（34行）",
        "残り12行¥24,869",
        "48,568+9,035+15,834=73,437",
        "SUNCO 極薄NSローヘッド ステンレス M2×8 | 4個 | ¥1,136",
        "現在価格は1個¥284・通常出荷1日目・バラ最小1個",
        "設計参考はESP32用4本+電源用4本の計8本",
        "φ1.6mm下穴へM2×0.4ハンドタップ",
        "M2×10は不要",
        "D30V30F5¥6,727とD24V22F6¥3,924は品質・電気仕様の候補だが、製作図確認前で購入保留2行¥10,651とし、¥73,437へ入れない",
        "PR #66により本番発注と印刷は保留",
        "PR #72未判定と欠品",
        "水平0.137mmは参考値",
        "上下隙間G−Pだけで0.500mm以上",
        "5ピンヘッダ樹脂と右下M2ねじ頭が0.204mm干渉",
        "代替購入候補から外す",
        "φ2.4mmのM2穴が4か所すべてφ1mm格子穴と0.724mm重なり",
        "0.976mmで必要な1.32mm未満",
        "10mm配線はx=9.5〜21mmで、はんだ面から外側2mm以内またはキャリア側へ寄せた扁平束に限定",
        "実測用（本番保留）は磁石を除く6行¥8,253",
        "実測追加購入7品¥9,233に入るPTFEドットは静的実測にも使う本番品",
        "丸型表示はRobotShopが再入荷待ち/オンデマンド",
        "確実な年内入手経路はない",
        "手持ち品による削減額は¥0",
        "写真や個人情報は含めない",
        "材料とプリンタ本体は購入しない",
        "ピン付きB0DRNW6KMGは買わない",
        "RobotShopと二重購入しない",
        "モノタロウと二重購入しない",
    ]
    for phrase in required:
        if phrase not in text:
            fail(f"order checklist missing: {phrase}")

    rows = []
    for line in text.splitlines():
        if not re.match(r"^\| \[[ xX]\] \|", line):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) != 7:
            fail(f"malformed order checklist row: expected 7 columns, got {len(cells)}")
        rows.append(cells)
    if len(rows) != 46:
        fail(f"order checklist row count {len(rows)} != 46")
    measurement_rows = [cells for cells in rows if cells[4] == "実測用（本番保留）"]
    if len(measurement_rows) != 6:
        fail(f"order checklist measurement row count {len(measurement_rows)} != 6")

    def row_yen(cells: list[str]) -> int | None:
        match = re.search(r"¥([\d,]+)", cells[3])
        return int(match.group(1).replace(",", "")) if match else None

    yen_rows = [amount for cells in rows if (amount := row_yen(cells)) is not None]
    if sum(yen_rows) != 73437:
        fail(f"order checklist yen subtotal {sum(yen_rows)} != 73437")
    shipping_expectations = {
        "在庫/国内発送確認": (34, 48568),
        "取寄/発送未確認": (9, 15638),
        "発送元不明": (2, 9035),
        "入荷遅れ/年内未確定": (1, 196),
    }
    for status, (expected_count, expected_yen) in shipping_expectations.items():
        matching = [cells for cells in rows if cells[5] == status]
        amounts = [row_yen(cells) or 0 for cells in matching]
        if len(matching) != expected_count or sum(amounts) != expected_yen:
            fail(f"order checklist {status} rows {len(matching)}/{sum(amounts)} != {expected_count}/{expected_yen}")
    measurement_total = sum(amount for cells in measurement_rows if (amount := row_yen(cells)) is not None)
    if measurement_total != 8253:
        fail(f"order checklist measurement subtotal {measurement_total} != 8253")

    vendor = ""
    vendor_totals: dict[str, int] = {}
    for line in text.splitlines():
        if line.startswith("## ") and "—" in line:
            vendor = line[3:].split("—")[0].strip()
        if not re.match(r"^\| \[[ xX]\] \|", line):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        vendor_totals[vendor] = vendor_totals.get(vendor, 0) + (row_yen(cells) or 0)
    expected_vendor_totals = {
        "Amazon": 17543,
        "マルツ": 11319,
        "千石電商": 5410,
        "秋月電子": 5485,
        "オヤイデ": 946,
        "スイッチサイエンス": 12260,
        "Strawberry Linux": 1320,
        "共立エレショップ": 2662,
        "楽天/ユタカパワーバッテリー": 2780,
        "ミスミ": 1136,
        "アクリ屋": 5170,
        "ねじナビ": 988,
        "ふもっふのおみせ": 980,
        "モノタロウ": 5133,
        "ヨドバシ": 305,
    }
    if vendor_totals != expected_vendor_totals:
        fail(f"order checklist vendor totals mismatch: {vendor_totals}")
    if sum(vendor_totals.values()) != 73437:
        fail("order checklist vendor totals do not sum to domestic candidate total")
    held_rows = []
    for line in text.splitlines():
        if not line.startswith("| — |"):
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if len(cells) == 7 and any(part in cells[1] for part in ("D30V30F5", "D24V22F6", "D24V22F5", "MNT0578", "XT30U", "ILF-18-5A")):
            if cells[2] != "0" or yen(cells[3]) != 0 or "参考単価" not in cells[6]:
                fail(f"held/reference row is not zero-order with reference unit price: {cells[1]}")
            held_rows.append(cells)
    battery_rows = [cells for cells in held_rows if "XT30U" in cells[1] or "ILF-18-5A" in cells[1]]
    if len(battery_rows) != 2:
        fail(f"battery-side implementation hold rows missing: {battery_rows}")
    battery_reference_total = 0
    for cells in battery_rows:
        match = re.search(r"参考単価\s*¥([\d,]+)", cells[6])
        if match is None:
            fail(f"battery-side hold reference price missing: {cells[1]}")
        battery_reference_total += int(match.group(1).replace(",", ""))
    if battery_reference_total != 1084:
        fail(f"battery-side implementation hold reference total {battery_reference_total} != 1084")
    if not any("設計必要数1組" in cells[6] for cells in battery_rows if "XT30U" in cells[1]):
        fail("XT30U design quantity is missing from battery-side hold row")
    if not any("設計必要数1個" in cells[6] for cells in battery_rows if "ILF-18-5A" in cells[1]):
        fail("ILF-18-5A design quantity is missing from battery-side hold row")
    passed(f"order checklist rows={len(rows)} yen={sum(yen_rows)} measurement={measurement_total}")

def validate_included_header_alternative(purchase_text: str, design_text: str) -> None:
    for text_name, text in (("purchase list", purchase_text), ("electrical design", design_text)):
        if "4本" not in text or "20+2ピン" not in text or "22連続ピン" not in text:
            fail(f"included-header pin count rationale missing from {text_name}")
    passed("included-header pin count rationale")


def validate_esp32_carrier_geometry() -> None:
    pitch = 2.54
    pin_rows = 22
    carrier_length = 68.0
    carrier_width = 26.0
    carrier_thickness = 1.2
    header_housing = 2.54
    header_pin_end = 3.05
    screw_head_height = 1.1
    boss_gap = 4.5
    row_spacing = 9 * pitch
    pin_span = (pin_rows - 1) * pitch
    length_margin = (carrier_length - pin_span) / 2
    width_margin = (carrier_width - row_spacing) / 2
    screw_clearance = header_housing - screw_head_height
    untrimmed_pin_tail = header_pin_end - carrier_thickness
    installed_pin_tail_max = 0.5
    wall_outer_y = 25.0
    wheel_contact_half_track = 25.0
    wheel_width = 7.0
    carrier_back_y = wall_outer_y + boss_gap
    wheel_side_face_y = wheel_contact_half_track + wheel_width / 2
    carrier_back_wheel_gap = carrier_back_y - wheel_side_face_y
    shell_inner_radius = 72.5
    wheel_radius = 16.0
    wheel_center_x = 6.5
    wheel_center_z = -math.sqrt(shell_inner_radius**2 - wheel_center_x**2 - wheel_contact_half_track**2) + wheel_radius
    controller_center_z = -36.5
    lower_pin_row_z = controller_center_z - row_spacing / 2
    nearest_pin_wheel_radius = min(
        math.hypot((-pin_span / 2 + index * pitch) - wheel_center_x, lower_pin_row_z - wheel_center_z)
        for index in range(pin_rows)
    )
    untrimmed_wheel_overlap = untrimmed_pin_tail - carrier_back_wheel_gap
    installed_wheel_clearance = carrier_back_wheel_gap - installed_pin_tail_max
    hole_spacing_x = 63.3 - 2 * 1.8
    hole_spacing_z = 21.8
    hole_x = hole_spacing_x / 2
    hole_z = hole_spacing_z / 2
    boss_distance = math.hypot(30.0 - hole_x, 8.0 - hole_z)
    boss_hole_overlap = 2.5 + 1.0 - boss_distance
    carrier_model_thickness = 1.6
    controller_size = [63.4, 8.0, 25.4]
    controller_center_y = wall_outer_y + boss_gap + carrier_model_thickness + header_housing + controller_size[1] / 2
    controller_max_radius = max(
        math.sqrt(
            (controller_size[0] / 2) ** 2
            + (controller_center_y + y_sign * controller_size[1] / 2) ** 2
            + (controller_center_z + z_sign * controller_size[2] / 2) ** 2
        )
        for y_sign in (-1.0, 1.0)
        for z_sign in (-1.0, 1.0)
    )
    shell_clearance = shell_inner_radius - controller_max_radius
    if abs(controller_center_y - 37.64) > 0.001:
        fail(f"mounted ESP32 envelope center mismatch: {controller_center_y}")
    if shell_clearance < 0.5:
        fail(f"mounted ESP32 conservative shell clearance too small: {shell_clearance:.2f}")
    if abs(row_spacing - 22.86) > 0.001:
        fail(f"ESP32 header row spacing mismatch: {row_spacing}")
    if length_margin < 5.0 or width_margin < 1.0:
        fail(f"ESP32 carrier hole margins too small: x={length_margin:.2f} z={width_margin:.2f}")
    if screw_clearance < 1.0:
        fail(f"ESP32 carrier screw-head clearance too small: {screw_clearance:.2f}")
    if untrimmed_pin_tail <= 0.5 or untrimmed_pin_tail >= boss_gap:
        fail(f"ESP32 carrier untrimmed pin tail outside soldering range: {untrimmed_pin_tail:.2f}")
    if nearest_pin_wheel_radius >= wheel_radius:
        fail(f"ESP32 carrier pins unexpectedly miss the wheel rotation cylinder: radius={nearest_pin_wheel_radius:.2f}")
    if untrimmed_wheel_overlap <= 0:
        fail("untrimmed ESP32 carrier pins unexpectedly clear the wheel envelope; trimming requirement is stale")
    if installed_wheel_clearance < 0.5:
        fail(f"ESP32 carrier installed pin wheel clearance too small: {installed_wheel_clearance:.2f}")
    if boss_hole_overlap <= 0:
        fail("Waveshare corner holes unexpectedly clear the M2 bosses; direct mounting should be reconsidered")
    passed(
        "ESP32 carrier geometry "
        f"margins={length_margin:.2f}/{width_margin:.2f}mm screw_clearance={screw_clearance:.2f}mm "
        f"untrimmed_pin_tail={untrimmed_pin_tail:.2f}mm wheel_overlap={untrimmed_wheel_overlap:.2f}mm "
        f"pin_wheel_radius={nearest_pin_wheel_radius:.2f}mm "
        f"installed_wheel_clearance={installed_wheel_clearance:.2f}mm boss_overlap={boss_hole_overlap:.2f}mm "
        f"shell_clearance={shell_clearance:.2f}mm"
    )


def validate_layout() -> None:
    layout = json.loads(LAYOUT.read_text(encoding="utf-8"))
    if layout["units"] != "mm":
        fail("layout units must be mm")
    if layout["power_carrier"]["size"] != [58.0, 1.2, 24.0]:
        fail("power carrier size mismatch")
    if layout["power_carrier"]["center"] != [0.0, -32.1, -38.5]:
        fail("power carrier center mismatch")
    expected_centers = {
        "d30v30f5_logic": [-17.78, -39.7, -38.5],
        "d24v22f6_servo": [17.78, -39.2, -37.23],
        "drv8833": [0.0, -37.7, -38.5],
    }
    names = [module["name"] for module in layout["modules"]]
    if names != ["d30v30f5_logic", "d24v22f6_servo", "drv8833"]:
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
    assembly_steps = (
        "complete carrier-backside wiring",
        "press-fit the wheels",
        "fix the module-free carrier",
        "solder only the 27 outer-surface joints",
    )

    def assembly_positions(text: str) -> list[int]:
        positions = []
        for step in assembly_steps:
            position = text.find(step)
            if position < 0:
                fail(f"carrier assembly step missing: {step}")
            positions.append(position)
        return positions

    if assembly_positions(layout["mounting"]["assembly_order"]) != sorted(assembly_positions(layout["mounting"]["assembly_order"])):
        fail("carrier assembly order mismatch")

    implementation_status = layout["mounting"].get("implementation_status", "")
    for phrase in (
        "current four-point mounting is incompatible",
        "0.724 mm",
        "0.976 mm",
        "1.32 mm",
        "withdrawn shared-fastening design is not used",
        "PR #68 carrier-only fastening candidate",
        "both regulators and the four power-carrier screws remain purchase-held",
    ):
        if phrase not in implementation_status:
            fail(f"power-carrier fixed-hole incompatibility metadata missing: {phrase}")
    candidate = layout["mounting"].get("carrier_fastening_candidate")
    if candidate is None:
        fail("carrier-fastening candidate metadata missing")
    expected_holes = {
        "outer": [[-25.4, -6.35], [25.4, -6.35]],
        "inner": [[-10.16, 8.89], [10.16, 8.89]],
    }
    if candidate.get("hole_centers_mm") != expected_holes:
        fail("carrier-fastening hole centers mismatch")
    numeric_expectations = {
        "through_hole_diameter_min_mm": 2.5,
        "through_hole_diameter_max_mm": 2.6,
        "nearest_terminal_hole_center_distance_mm": 5.08,
        "header_resin_clearance_mm": 1.81,
        "tire_clearance_min_mm": 2.12,
        "tire_nominal_margin_over_required_mm": 0.62,
        "tire_tolerance_budget_mm": 0.62,
        "lower_boss_diameter_mm": 4.0,
        "lower_boss_wall_thickness_nominal_mm": 1.2,
        "wheel_outer_to_carrier_inner_clearance_mm": 3.0,
        "axle_end_to_carrier_inner_clearance_mm": 0.8,
        "edge_center_distance_min_with_cut_error_mm": 2.61,
        "hole_edge_to_board_edge_min_mm": 1.31,
        "screw_head_height_mm": 1.1,
        "screw_head_diameter_mm": 4.0,
        "insulation_edge_clearance_min_mm": 0.5,
        "insulation_check_radius_mm": 2.5,
        "max_conductive_feature_radius_mm": 2.58,
        "assumed_conductive_feature_radius_mm": 0.9,
        "nominal_screw_head_conductive_clearance_mm": 2.18,
        "second_gnd_terminal_row_distance_mm": 10.668,
        "second_gnd_grid_deviation_mm": 0.508,
        "second_gnd_nearest_screw_center_distance_mm": 4.57,
        "module_underside_clearance_nominal_mm": 1.44,
    }
    for key, expected in numeric_expectations.items():
        if candidate.get(key) != expected:
            fail(f"carrier-fastening numeric metadata mismatch: {key}")
    screw_candidate = candidate.get("screw_candidate", "")
    if "M2x8" not in screw_candidate or "power-side order quantity remains zero" not in screw_candidate:
        fail("carrier-fastening screw metadata mismatch")
    if "M2x10 screws are not needed" not in candidate.get("withdrawn", "") or "2.54 mm gap" not in candidate.get("withdrawn", ""):
        fail("withdrawn shared-fastening metadata mismatch")
    electrical_requirements = candidate.get("electrical_requirements", "")
    for phrase in ("2.0 mm screw-head projection", "0.5 mm", "2.5 mm insulation-check radius", "0.9 mm assumed conductive-feature radius", "2.18 mm nominal screw-head clearance", "no continuity", "no 5V/6V output-to-ground short", "clear of screw heads"):
        if phrase not in electrical_requirements:
            fail(f"carrier-fastening electrical requirement missing: {phrase}")
    for phrase in ("6V backside solder buildup", "second-GND land outer diameter", "header dimensions", "screw-head height", "printed boss position", "vibration/drop durability", "real soldering work", "fastening strength", "1.2 mm nominal thin boss wall"):
        if phrase not in candidate.get("unverified", ""):
            fail(f"carrier-fastening unverified metadata missing: {phrase}")

    d30 = next(module for module in layout["modules"] if module["name"] == "d30v30f5_logic")
    f6 = next(module for module in layout["modules"] if module["name"] == "d24v22f6_servo")
    drv = next(module for module in layout["modules"] if module["name"] == "drv8833")
    if "at most 3 mm thick" in f6["mounting_face"]:
        fail("stale 6V thickness-only wiring constraint remains")
    for phrase in ("within 2 mm outward", "flat bundle biased toward the carrier side", "left-right reversal prohibited"):
        if phrase not in f6["mounting_face"]:
            fail(f"6V wiring constraint metadata missing: {phrase}")
    if "left-right reversal prohibited" not in d30["mounting_face"]:
        fail("5V reversal prohibition metadata missing")
    pitch = 2.54
    carrier_center_x, _, carrier_center_z = layout["power_carrier"]["center"]

    def grid_residual(value: float, half_grid: bool = False) -> float:
        scaled = value / pitch
        if half_grid:
            scaled -= 0.5
        return abs(scaled - round(scaled))

    for module in (d30, f6, drv):
        x_rel = module["center"][0] - carrier_center_x
        if grid_residual(x_rel) > 1e-6:
            fail(f"module center is off the carrier x grid: {module['name']}")

    d30_pin_row_z = d30["center"][2] - carrier_center_z + 3.5 * pitch
    f6_pin_row_z = f6["center"][2] - carrier_center_z - 3.0 * pitch
    if grid_residual(d30_pin_row_z, half_grid=True) > 1e-6:
        fail("D30V30F5 pin row is off the carrier z grid")
    if grid_residual(f6_pin_row_z, half_grid=True) > 1e-6:
        fail("D24V22F6 pin row is off the carrier z grid")
    for index in range(8):
        drv_hole_z = drv["center"][2] - carrier_center_z + (index - 3.5) * pitch
        if grid_residual(drv_hole_z, half_grid=True) > 1e-6:
            fail("DRV8833 pin holes are off the carrier z grid")

    terminal_holes = []
    d30_x = d30["center"][0] - carrier_center_x
    f6_x = f6["center"][0] - carrier_center_x
    for dx_index in range(-3, 2):
        terminal_holes.append((d30_x + dx_index * pitch, 3.5 * pitch))
        terminal_holes.append((f6_x + dx_index * pitch, -2.5 * pitch))
    for x_index in (-2, 2):
        for z_index in range(-3, 5):
            terminal_holes.append((x_index * pitch, (z_index - 0.5) * pitch))
    screw_points = [point for points in candidate["hole_centers_mm"].values() for point in points]
    nearest_terminal_distance = min(
        math.hypot(screw_x - terminal_x, screw_z - terminal_z)
        for screw_x, screw_z in screw_points
        for terminal_x, terminal_z in terminal_holes
    )
    if abs(nearest_terminal_distance - 2 * pitch) > 1e-6:
        fail(f"carrier screw nearest terminal distance is not two grid pitches: {nearest_terminal_distance:.3f}")
    conductive_radius_limit = nearest_terminal_distance - candidate["screw_head_diameter_mm"] / 2 - candidate["insulation_edge_clearance_min_mm"]
    if abs(conductive_radius_limit - candidate["max_conductive_feature_radius_mm"]) > 1e-6:
        fail(f"conductive feature radius limit mismatch: {conductive_radius_limit:.3f}")
    nominal_conductive_clearance = nearest_terminal_distance - candidate["screw_head_diameter_mm"] / 2 - candidate["assumed_conductive_feature_radius_mm"]
    if abs(nominal_conductive_clearance - candidate["nominal_screw_head_conductive_clearance_mm"]) > 1e-6:
        fail(f"nominal conductive clearance mismatch: {nominal_conductive_clearance:.3f}")
    resin_clearance = nearest_terminal_distance - candidate["screw_head_diameter_mm"] / 2 - 1.27
    if abs(resin_clearance - candidate["header_resin_clearance_mm"]) > 1e-6:
        fail(f"header resin clearance mismatch: {resin_clearance:.3f}")

    second_gnd_x = f6_x - 3 * pitch
    second_gnd_z = -2.5 * pitch + 4.2 * pitch
    row_distance = 4.2 * pitch
    if abs(row_distance - candidate["second_gnd_terminal_row_distance_mm"]) > 1e-6:
        fail(f"second GND row distance mismatch: {row_distance:.3f}")
    scaled_second_gnd_z = second_gnd_z / pitch
    nearest_half_grid = round(scaled_second_gnd_z - 0.5) + 0.5
    second_gnd_deviation = abs(scaled_second_gnd_z - nearest_half_grid) * pitch
    if abs(second_gnd_deviation - candidate["second_gnd_grid_deviation_mm"]) > 1e-6:
        fail(f"second GND grid deviation mismatch: {second_gnd_deviation:.3f}")
    inner_right_screw = candidate["hole_centers_mm"]["inner"][1]
    second_gnd_screw_distance = math.hypot(inner_right_screw[0] - second_gnd_x, inner_right_screw[1] - second_gnd_z)
    if abs(round(second_gnd_screw_distance, 2) - candidate["second_gnd_nearest_screw_center_distance_mm"]) > 1e-6:
        fail(f"second GND screw distance mismatch: {second_gnd_screw_distance:.3f}")
    if "pin insertion and solder forbidden" not in candidate["second_gnd_instruction"] or "separately" not in candidate["second_gnd_instruction"]:
        fail("second GND unpopulated/insulation instruction missing")
    if "pre-tolerance" not in candidate["conductive_radius_limit_basis"]:
        fail("conductive radius pre-tolerance basis missing")
    if "under review" not in candidate["through_hole_status"] or "not a purchase or printing release" not in candidate["through_hole_status"]:
        fail("through-hole review status missing")
    if assembly_positions(candidate["assembly"]) != sorted(assembly_positions(candidate["assembly"])):
        fail("carrier-fastening assembly order mismatch")
    if "phi3 x 15 mm" not in candidate["soldering_access"] or "no lower-chassis intersection" not in candidate["soldering_access"]:
        fail("soldering access metadata missing")
    if "wheel outer surface to carrier inner surface is 3.0 mm" not in candidate["cad_interference_check"] or "axle end to carrier inner surface is 0.8 mm" not in candidate["cad_interference_check"]:
        fail("wheel/axle carrier clearance metadata missing")
    if "0.15 + 0.10 + 0.25 mm example" not in candidate["tire_tolerance_budget_basis"] or "not a manufacturing guarantee" not in candidate["tire_tolerance_budget_basis"]:
        fail("tire tolerance budget basis missing")
    if "rotate each wheel one full turn" not in candidate["tire_full_rotation_check"] or "1.5 mm" not in candidate["tire_full_rotation_check"]:
        fail("tire full-rotation inspection missing")
    interference_failures = re.search(r"\b(\d+) failures\b", candidate["cad_interference_check"])
    if "818 component-pair" not in candidate["cad_interference_check"] or interference_failures is None or int(interference_failures.group(1)) != 0:
        fail("818-pair interference metadata missing")

    drv_gap = (drv["center"][0] - drv["size"][0] / 2) - (d30["center"][0] + d30["size"][0] / 2)
    worst_x = d30["center"][0] + math.copysign(d30["size"][0] / 2, d30["center"][0])
    worst_y = d30["center"][1] + math.copysign(d30["size"][1] / 2, d30["center"][1])
    worst_z = d30["center"][2] + math.copysign(d30["size"][2] / 2, d30["center"][2])
    shell_clearance = 72.5 - math.sqrt(worst_x**2 + worst_y**2 + worst_z**2)
    if drv_gap < 2.5:
        fail(f"D30V30F5/DRV8833 gap too small: {drv_gap:.2f}")
    if shell_clearance < 1.0:
        fail(f"D30V30F5 rectangular shell clearance too small: {shell_clearance:.2f}")
    hole_spec = layout["mounting"]["carrier_holes"]
    hole_match = re.fullmatch(r"x \+/-([0-9.]+) mm and z \+/-([0-9.]+) mm relative to carrier center, matching Hard Bot bosses", hole_spec)
    if hole_match is None:
        fail(f"power-carrier fixed-hole specification format changed: {hole_spec}")
    fixed_hole_x = float(hole_match.group(1))
    fixed_hole_z = float(hole_match.group(2))
    pin_edge_inset = 1.27
    vout_x = d30["center"][0] - carrier_center_x - (d30["size"][0] / 2 - pin_edge_inset)
    vout_z = d30["center"][2] - carrier_center_z + (d30["size"][2] / 2 - pin_edge_inset)
    fixed_vout_center_distance = math.hypot(-fixed_hole_x - vout_x, fixed_hole_z - vout_z)
    fixed_hole_grid_overlap = (2.4 + 1.0) / 2 - fixed_vout_center_distance
    if abs(fixed_vout_center_distance - 0.976) > 0.001:
        fail(f"fixed-hole/VOUT center distance changed: {fixed_vout_center_distance:.3f}")
    if abs(fixed_hole_grid_overlap - 0.724) > 0.001:
        fail(f"fixed-hole/grid-hole overlap changed: {fixed_hole_grid_overlap:.3f}")
    if fixed_vout_center_distance >= 1.32:
        fail("fixed-hole incompatibility distance is stale")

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
    if "fixed_eye_insert" in head or head.get("former_lcd_face_area", {}).get("finish") != "continuous smooth cosmetic shell; no aperture, bezel, insert, or display":
        fail("former LCD face area is not completely closed")
    if head["microphone_port"]["center"] != [3.7, 5.85, 20.4] or head["microphone_port"]["duct_inner_diameter"] != 3.6:
        fail("microphone port layout mismatch")
    validation_result = layout["validation_result"]
    if validation_result.get("head_total_mass_estimate_g") != 46.16 or validation_result.get("microphone_bore_blocked_volume_mm3") != 0.0:
        fail("head validation metadata mismatch")
    head_validation = json.loads(HEAD_VALIDATION.read_text(encoding="utf-8"))
    if any("fixed_eye" in name for name in head_validation["printed_stl"]):
        fail("fixed-eye STL remains in generated head validation")
    if head_validation.get("total_mass_estimate_g") != validation_result["head_total_mass_estimate_g"]:
        fail("head mass metadata does not match generated CAD validation")
    if head_validation["microphone_bore"]["blocked_volume_mm3"] != validation_result["microphone_bore_blocked_volume_mm3"]:
        fail("microphone bore metadata does not match generated CAD validation")
    actual_counts = {
        "head_component_interference_pairs": len(head_validation["component_interference"]),
        "head_reference_interference_pairs": len(head_validation["reference_part_interference"]),
        "head_printed_interference_pairs": len(head_validation["printed_part_interference"]),
    }
    for key, count in actual_counts.items():
        if validation_result.get(key) != count:
            fail(f"{key} metadata does not match generated CAD validation")

    esp32_carrier = layout.get("esp32_carrier")
    if esp32_carrier is None:
        fail("ESP32 carrier layout missing")
    if esp32_carrier["size"] != [68.0, 1.6, 26.0] or esp32_carrier["center"] != [0.0, 30.3, -36.5]:
        fail("ESP32 carrier layout mismatch")
    controller_mounting = esp32_carrier.get("controller_mounting", "")
    if (
        "2211S-40G-85" not in controller_mounting
        or "44 pins" not in controller_mounting
        or "0.85 mm" not in controller_mounting
        or "within 0.5 mm" not in controller_mounting
    ):
        fail("ESP32 carrier mounting metadata mismatch")
    controller_note = layout["body_controller_reference"].get("mounting_note", "")
    if "R1.0" not in controller_note or "59.7 x 21.8" not in controller_note:
        fail("Waveshare mounting-hole metadata mismatch")
    if layout["body_controller_reference"].get("mounted_envelope_center") != [0.0, 37.64, -36.5]:
        fail("mounted ESP32 envelope center metadata mismatch")
    if layout["body_controller_reference"].get("mounted_shell_clearance_mm") != 0.67:
        fail("mounted ESP32 shell-clearance metadata mismatch")
    if "center y=37.64" not in layout["body_controller_reference"].get("cad_validation", ""):
        fail("mounted ESP32 CAD validation metadata mismatch")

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
    if "analysis-only" not in result.get("power_grid_candidate_note", "") or "original fixed-hole mounting is incompatible" not in result.get("power_grid_candidate_note", "") or "PR #68" not in result.get("power_grid_candidate_note", ""):
        fail("grid-candidate validation scope note missing")
    design_text = DESIGN.read_text(encoding="utf-8")
    for phrase in (
        "x=-17.78mm",
        "F6だけ中心をキャリア相対+1.27mm",
        "基板端すき間は公称2.54mm",
        "φ2.4mmのM2穴が4か所すべてφ1mm格子穴と0.724mm重なり",
        "0.976mmで、必要な1.32mm未満",
        "0.724mm重なり",
        "球殻まで1.44mm残ります",
        "10mm配線はx=9.5〜21mmで、はんだ面から外側2mm以内またはキャリア側へ寄せた扁平束に限定",
        "外側2点(±25.40,-6.35)mm",
        "内側2点(±10.16,+8.89)mm",
        "通し穴はφ2.50〜2.60mm",
        "タイヤ最小隙間は公称2.12mm",
        "0.62mm以下",
        "φ3×15mmのこて先モデル",
        "外面27か所",
        "部品間818組",
        "車輪圧入、モジュール未装着のキャリア固定",
        "車輪外面とキャリア内面は3.0mm",
        "軸端とキャリア内面は0.8mm",
        "全周で実測最小隙間1.5mm以上",
        "下穴周囲の肉厚は公称1.2mm",
        "最寄りの実装端子穴まで中心間5.08mm（2ピッチ）",
        "撤回し、M2×10は不要です",
        "半径2.5mmを導電部外縁禁止の絶縁確認円",
        "外縁まで0.5mm以上",
        "5V-GNDと6V-GNDの非短絡",
        "5V/6V/GND/信号の非導通",
        "電源用M2×8 4本は発注数0",
        "導電部半径0.9mm",
        "公称隙間は2.18mm",
        "空けたままピンもはんだも禁止",
        "5V・6Vとも左右反転を禁止",
        "前の厚さ3mm以下条件だけでは不足",
        "x=10.16,12.70,15.24,17.78,20.32mm、z=-6.35mm",
        "第2GND穴はキャリア相対x=10.16mm,z=+4.318mm",
        "キャリア格子から0.508mmずれるため空けたままピンもはんだも禁止",
        "公差適用前の公称上限",
        "端子穴座標、キャリア裏面作業→車輪圧入→モジュール未装着キャリア固定→外面27か所のはんだ付け順序",
    ):
        if phrase not in design_text:
            fail(f"D30V30F5 screw-avoidance geometry missing: {phrase}")
    passed("electrical layout metadata")


def main() -> None:
    purchase_text = PURCHASE.read_text(encoding="utf-8")
    design_text = DESIGN.read_text(encoding="utf-8")
    year_end_text = YEAR_END.read_text(encoding="utf-8")
    order_checklist_text = ORDER_CHECKLIST.read_text(encoding="utf-8")
    validate_purchase_totals(purchase_text)
    validate_required_parts(purchase_text)
    validate_pin_table(design_text)
    validate_power_math(design_text)
    validate_mechanical_evidence(design_text)
    validate_diagram_assets(design_text)
    validate_pr65_purchase_gate(purchase_text, design_text)
    validate_xiao_year_end_constraints(purchase_text, year_end_text)
    validate_year_end_reclassification(purchase_text, year_end_text)
    validate_order_checklist(order_checklist_text)
    validate_included_header_alternative(purchase_text, design_text)
    validate_esp32_carrier_geometry()
    validate_layout()
    print("PASS electrical design validation")


if __name__ == "__main__":
    main()
