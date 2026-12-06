#!/usr/bin/env python3
"""Parametric CAD for AIDA's production Sphero-style two-wheel drive unit.

The cross-omni generator remains the 2026-12-14 first-test design.  This
generator is the production differential-drive redesign.  It keeps the mast,
keel-bolt interface, ToF positions, side-carrier electronics concept and
head interface from the merged PRs, while repackaging the lower chassis so
two direct-drive N20 motors fit under the raised battery box.

Units are millimetres.  Coordinates are sphere-centred, +X forward, +Y left,
+Z upward.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass
from pathlib import Path

import cadquery as cq
import numpy as np
import trimesh
from generate_drive_unit import (
    DriveParams,
    box,
    cq_to_trimesh,
    cyl_x,
    cyl_y,
    cyl_z,
    electronics_layout,
    export_shape,
    layout_box_mesh,
    make_mast,
    render_views,
    union_all,
    validate_interferences,
    validate_meshes,
    write_3dm,
    z_to_vec_transform,
)

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"
RENDERS = ROOT / "renders"
OUT.mkdir(exist_ok=True)
RENDERS.mkdir(exist_ok=True)


@dataclass(frozen=True)
class DiffDriveParams(DriveParams):
    """Parameters for the production two-wheel differential drive."""

    # Pololu Wheel 32 x 7 mm pair (item 1087), silicone tire on 3 mm D shaft.
    wheel_diameter: float = 32.0
    wheel_width: float = 7.0
    contact_half_track: float = 25.0  # 50 mm contact-track width, near the 55 mm simulation value
    wheel_x_offset: float = 6.5  # stagger motor bodies so their rear ends do not overlap
    motor_face_gap: float = 0.8

    # Raise the stock battery box just enough to pass over the low motors.
    # The carriers keep their PR #24 x/z hole pattern; longer standoffs move
    # the thin carrier boards outward clear of the tire envelopes.
    battery_bottom_z: float = -46.6
    electronics_boss_height: float = 4.5
    power_carrier_boss_height: float = 6.5
    fixed_frame_bottom_z: float = -22.18

    @property
    def frame_bottom_z(self) -> float:
        return self.fixed_frame_bottom_z

    @property
    def motor_cross_x(self) -> float:
        # Rotate the gearbox around its output shaft so the 12.2 mm dimension
        # is fore/aft and the smaller 10 mm dimension is vertical.
        return self.motor_body_height

    @property
    def motor_cross_z(self) -> float:
        return self.motor_body_width

    def shell_z_at_xy(self, x: float, y: float) -> float:
        return -math.sqrt(max(0.0, self.inner_radius**2 - x * x - y * y))

    def wheel_center(self, side: int) -> np.ndarray:
        x = side * self.wheel_x_offset
        y = side * self.contact_half_track
        return np.array([x, y, self.shell_z_at_xy(x, y) + self.wheel_radius], dtype=float)

    def motor_body_span_y(self, side: int) -> tuple[float, float]:
        inner_face = side * (self.contact_half_track - self.wheel_width / 2.0)
        face = inner_face - side * self.motor_face_gap
        rear = face - side * self.motor_body_length
        return face, rear


P = DiffDriveParams()


def diff_electronics_layout(p: DiffDriveParams):
    entries = electronics_layout(p)
    for entry in entries:
        if entry["name"] == "icm42688_imu":
            entry["center"] = [20.0, 20.0, -14.7]
        if entry["name"] in {"power_carrier", "drv8833_1", "drv8833_2", "buck_regulator_5v"}:
            entry["center"][1] -= p.power_carrier_boss_height - p.electronics_boss_height
    return entries


def transform_side_cq(part, side: int, p: DiffDriveParams):
    # Local +Y is outward.  A 180 degree Z rotation mirrors the part for the
    # left side without introducing a non-printable handedness change.
    oriented = part if side > 0 else part.rotate((0, 0, 0), (0, 0, 1), 180.0)
    center = p.wheel_center(side)
    return oriented.translate(tuple(float(x) for x in center))


def transform_side_mesh(mesh: trimesh.Trimesh, side: int, p: DiffDriveParams) -> trimesh.Trimesh:
    if side < 0:
        mesh.apply_transform(trimesh.transformations.rotation_matrix(math.pi, [0, 0, 1]))
    mesh.apply_translation(p.wheel_center(side))
    return mesh


def make_diff_upper_frame(p: DiffDriveParams):
    """Mast hub and ToF sensor plate, preserving the PR #24 interfaces."""
    z0 = p.frame_bottom_z
    hub_height = -z0
    hub = cyl_z(16.0, hub_height, (0, 0, z0 + hub_height / 2.0))

    # Compact transverse deck.  It does not carry the motors; the lower
    # chassis does.  The deck ties the mast hub to the sensor shelves and
    # leaves the wheel/motor envelopes completely open.
    deck = box((44.0, 54.0, 2.5), (0, 0, -18.0))
    parts = [hub, deck]

    zc = z0 + p.frame_thickness / 2.0
    for angle in p.tof_angles_deg:
        beam = box((32.0, 5.5, p.frame_thickness), (25.0, 0.0, zc))
        pad = box((18.0, 14.0, p.frame_thickness), (p.tof_radius, 0.0, zc))
        parts.append(union_all([beam, pad]).rotate((0, 0, 0), (0, 0, 1), angle))
    frame = union_all(parts)

    for angle in p.tof_angles_deg:
        for radial in (p.tof_radius - 6.4, p.tof_radius + 6.4):
            hole = cyl_z(p.tof_screw_pilot / 2.0, p.frame_thickness + 1.0, (radial, 3.85, zc))
            frame = frame.cut(hole.rotate((0, 0, 0), (0, 0, 1), angle))

    # Mast socket: 10.2 mm bore, 18 mm deep, plus horizontal M3 cross-pin.
    frame = frame.cut(cyl_z(5.1, 18.2, (0, 0, -9.0)))
    frame = frame.cut(cyl_x(1.7, 40.0, (0, 0, -8.0)))

    # Four vertical M3 clearance holes fastening the lower chassis flange.
    for x in (-12.0, 12.0):
        for y in (-8.0, 8.0):
            frame = frame.cut(cyl_z(p.screw_clearance / 2.0, abs(z0) + 8.0, (x, y, z0 / 2.0)))
    return frame


def make_diff_lower_chassis(p: DiffDriveParams):
    """Battery/ballast keel with integrated open-top N20 motor channels.

    The part is one structural lower chassis.  Its side plates preserve the
    PR #24 carrier boss locations, while wheel arches and a raised battery bay
    make room for the differential drive geometry.  Ballast is split into a
    shallow central lower slab plus deeper fore/aft pockets that clear the
    staggered motor bodies.
    """
    frame_top = p.frame_bottom_z
    flange_bottom = frame_top - 3.0
    parts = []

    # PR #24 keel flange and bolt pattern.
    parts.append(box((38.0, 48.0, 3.0), (0, 0, frame_top - 1.5)))

    # Raised battery-cage side plates.  The inner faces keep the same 44 mm
    # nominal bay width as the original tray.  Wheel arches are cut later.
    wall_bottom = -59.0
    wall_top = flange_bottom + 0.5
    wall_h = wall_top - wall_bottom
    wall_z = wall_bottom + wall_h / 2.0
    for y in (-23.5, 23.5):
        parts.append(box((66.0, 3.0, wall_h), (0, y, wall_z)))

    # Battery locating stop at -X; the +X end remains open for horizontal
    # insertion before the lower chassis is bolted to the upper frame.
    bay_half = (p.battery_box_length + p.battery_clearance) / 2.0
    end_thick = 2.5
    end_h = 15.5
    end_z0 = p.battery_bottom_z - 1.0
    parts.append(box((end_thick, 28.0, end_h), (-(bay_half + end_thick / 2.0), 0, end_z0 + end_h / 2.0)))

    # Two narrow bottom ledges support the raised battery box at its edges
    # without covering the motor channels below the centre of the bay.
    for y in (-20.25, 20.25):
        for x in (-30.0, 30.0):
            parts.append(box((28.0, 5.0, 1.6), (x, y, p.battery_bottom_z - 0.8)))

    # Connect the battery end stop back to the fore ballast tub below the
    # raised battery box; without this bottom bridge the stop is a separate solid.
    parts.append(box((17.0, 8.0, 2.0), (-37.0, 0.0, -48.0)))

    # Deep fore/aft ballast tubs.  Their inner x ends start outside the
    # staggered motor envelopes.  A solid circular lower plate joins them;
    # the plate itself is low structural ballast, while the metal weight goes
    # into the two open-top cavities cut below.
    for xsign in (-1, 1):
        parts.append(box((17.0, 31.0, 16.2), (xsign * 22.5, 0, -63.0 + 16.2 / 2.0)))
    parts.append(
        cq.Workplane("XY")
        .cylinder(4.8, 34.5)
        .translate((0, 0, -63.0 + 4.8 / 2.0))
    )

    # Integrated open-top motor cradles.  Each gearbox is rotated so its
    # vertical envelope is 10 mm.  Floor clearance is 0.3 mm and remaining
    # wall clearance is 1.0 mm; validation checks the motor envelopes directly.
    for side in (-1, 1):
        center = p.wheel_center(side)
        face_y, rear_y = p.motor_body_span_y(side)
        y_min = min(face_y, rear_y) - 0.8
        y_max = max(face_y, rear_y) + 0.8
        y_len = y_max - y_min
        y_mid = (y_min + y_max) / 2.0
        x_center = side * p.wheel_x_offset
        body_bottom = center[2] - p.motor_cross_z / 2.0
        floor_top = body_bottom - 0.3
        floor = box((17.0, y_len, 2.0), (x_center, y_mid, floor_top - 1.0))
        parts.append(floor)

        wall_inner = p.motor_cross_x / 2.0 + 1.0
        wall_thick = 2.0
        wall_height = 8.8
        wall_center_z = floor_top + wall_height / 2.0
        # Keep only the x-outer wall.  The two centre-side walls would
        # collide with the opposite staggered motor; the open centre side is
        # closed by the retention strap after the battery is removed.
        for xsign in (side,):
            x = x_center + xsign * (wall_inner + wall_thick / 2.0)
            parts.append(box((wall_thick, y_len, wall_height), (x, y_mid, wall_center_z)))

        # Low rear stop locates the gearbox but leaves the encoder cable exit open.
        rear_h = 5.0
        rear_y_center = rear_y - side * 1.0
        parts.append(box((8.0, 1.8, rear_h), (x_center, rear_y_center, floor_top + rear_h / 2.0)))

        # Side ears tie the cradle into the deep ballast tub/lower slab.
        for xsign in (-1, 1):
            parts.append(box((5.0, 10.0, 3.0), (x_center + xsign * 9.5, y_mid, floor_top - 1.0)))

    chassis = union_all(parts)

    # Open-top fore/aft ballast cavities.  They are loaded before the battery
    # box; the battery then closes the top, matching the PR #27 assembly
    # sequence.  The cuts extend slightly above the tub top so the openings
    # are real rather than sealed by a thin skin.
    for xsign in (-1, 1):
        chassis = chassis.cut(box((13.0, 27.0, 15.0), (xsign * 22.5, 0, -54.0)))

    # Wheel arches in both carrier side plates.  They are cylindrical because
    # the tire envelope is cylindrical; the 1.5 mm radial allowance covers
    # print tolerance and tire-runout without weakening the whole side plate.
    for side in (-1, 1):
        center = p.wheel_center(side)
        chassis = chassis.cut(cyl_y(p.wheel_radius + 1.5, 10.0, tuple(center)))

    # Carrier bosses at the same x/z hole positions as PR #24.  The boss
    # height is 4.5 mm instead of 3.0 mm on the ESP32 side and 6.5 mm on the
    # power side, moving the thin carriers clear of the tire and shaft envelopes.
    boss_r = p.electronics_boss_diameter / 2.0
    boss_h = p.electronics_boss_height
    carrier_specs = [
        (1.0, p.esp32_carrier_center_z, p.esp32_carrier_hole_x, p.esp32_carrier_hole_z),
        (-1.0, p.power_carrier_center_z, p.power_carrier_hole_x, p.power_carrier_hole_z),
    ]
    boss_parts = []
    for side, center_z, hole_x, hole_z in carrier_specs:
        side_boss_h = p.power_carrier_boss_height if side < 0 else boss_h
        # The boss is anchored 0.5 mm into the wall, so its printed length
        # is longer than the exposed standoff height used by the layout model.
        side_boss_total_h = side_boss_h + 0.5
        side_boss_center_y = 24.5 + side_boss_total_h / 2.0
        for x_pos in (-hole_x, hole_x):
            for z_pos in (center_z - hole_z, center_z + hole_z):
                boss_parts.append(cyl_y(boss_r, side_boss_total_h, (x_pos, side * side_boss_center_y, z_pos)))
    chassis = union_all([chassis] + boss_parts)

    # M2 pilots in the carrier bosses.
    for side, center_z, hole_x, hole_z in carrier_specs:
        for x_pos in (-hole_x, hole_x):
            for z_pos in (center_z - hole_z, center_z + hole_z):
                chassis = chassis.cut(cyl_y(p.electronics_screw_pilot / 2.0, 10.0, (x_pos, side * 27.0, z_pos)))

    # Flange M3 clearance holes matching the upper frame hub.
    for x in (-12.0, 12.0):
        for y in (-8.0, 8.0):
            chassis = chassis.cut(cyl_z(p.screw_clearance / 2.0, 5.0, (x, y, frame_top - 1.5)))

    # Battery strap slots in both side plates.
    for x in (-24.0, 24.0):
        for y in (-23.5, 23.5):
            chassis = chassis.cut(box((5.0, 5.0, 4.0), (x, y, -39.5)))
    return chassis


def make_diff_reference_meshes(p: DiffDriveParams):
    meshes = []
    for side, label in ((-1, "left"), (1, "right")):
        center = p.wheel_center(side)

        wheel = trimesh.creation.cylinder(radius=p.wheel_radius, height=p.wheel_width, sections=64)
        wheel.apply_transform(z_to_vec_transform([0, 1, 0]))
        wheel.apply_translation(center)
        meshes.append((f"reference_wheel_{label}", wheel))

        face_y, rear_y = p.motor_body_span_y(side)
        body_center_y = (face_y + rear_y) / 2.0
        body = trimesh.creation.box((p.motor_cross_x, p.motor_body_length, p.motor_cross_z))
        body.apply_translation((center[0], body_center_y, center[2]))

        shaft = trimesh.creation.cylinder(
            radius=p.motor_shaft_diameter / 2.0,
            height=p.motor_shaft_length,
            sections=24,
        )
        shaft.apply_transform(z_to_vec_transform([0, 1, 0]))
        shaft_center_y = face_y + side * p.motor_shaft_length / 2.0
        shaft.apply_translation((center[0], shaft_center_y, center[2]))
        motor = trimesh.util.concatenate([body, shaft])
        meshes.append((f"reference_motor_{label}", motor))

    bat_z = p.battery_bottom_z + p.battery_box_height / 2.0
    battery = trimesh.creation.box((p.battery_box_length, p.battery_box_width, p.battery_box_height))
    battery.apply_translation((0, 0, bat_z))
    meshes.append(("reference_battery_box", battery))

    for entry in diff_electronics_layout(p):
        meshes.append((f"reference_{entry['name']}", layout_box_mesh(entry)))

    sphere = trimesh.creation.icosphere(subdivisions=3, radius=p.sphere_outer_diameter / 2.0)
    meshes.append(("reference_shell_outer", sphere))
    return meshes


def validate_reference_interferences(reference):
    purchased = [(name, mesh) for name, mesh in reference if name != "reference_shell_outer"]
    checks = []
    for index, (name_a, mesh_a) in enumerate(purchased):
        mesh_a = mesh_a.copy()
        mesh_a.process()
        for name_b, mesh_b in purchased[index + 1 :]:
            type_a = name_a.replace("reference_", "").rsplit("_", 1)[0]
            type_b = name_b.replace("reference_", "").rsplit("_", 1)[0]
            side_a = name_a.rsplit("_", 1)[-1]
            side_b = name_b.rsplit("_", 1)[-1]
            if {type_a, type_b} == {"wheel", "motor"} and side_a == side_b:
                continue
            try:
                intersection = mesh_a.intersection(mesh_b, engine="manifold")
                volume = 0.0 if intersection is None or intersection.bounds is None else max(0.0, float(intersection.volume))
            except Exception:
                volume = None
            checks.append(
                {
                    "reference_a": name_a,
                    "reference_b": name_b,
                    "intersection_volume_mm3": None if volume is None else round(volume, 3),
                    "pass": None if volume is None else volume < 0.5,
                }
            )
    return checks


def write_diff_notes(p: DiffDriveParams, validation, mast15):
    shell_clearance = {row["name"]: row["shell_clearance_mm"] for row in validation["printed_part_max_radius"]}
    interference = validation["printed_reference_interference"]
    reference_interference = validation.get("reference_reference_interference", [])
    interference_failures = sum(1 for row in interference if row["pass"] is not True)
    reference_interference_failures = sum(1 for row in reference_interference if row["pass"] is not True)
    right = p.wheel_center(1)
    content = f"""# AIDA 2輪差速ドライブユニット CADメモ（2026-12-06）

コード: `cad/generate_diff_drive_unit.py`（CadQuery）。単位はすべてmm。座標は球心を原点、+Xを前、+Zを上とする。本ファイルは本番候補のSphero型2輪差速台車用であり、12/14初回転がし用の購入済み4輪クロスオムニCAD `generate_drive_unit.py` は残す。

## 既定の基準部品

- 球殻: アクリ屋 外径150・厚さ2.5（内径145、内半径72.5）
- 駆動輪: Pololu Wheel 32×7mm pair（item 1087、黒、シリコンタイヤ、3mm D軸プレスフィット）
- モーター: 秋月 MG12A06E-060310-50、本体長22±1（設計23.0）、断面10×12.2、D軸φ3×10、左右2個
- 電池・電装: PR #24の2S 18650ボックス、ESP32-S3キャリア、DRV8833/5Vキャリア、VL53L4CD×3を維持。ICM-42688は中央下面では電池と僅かに干渉するため、例外的に上部デッキ上のx=20,y=20へ移した
- マスト/頭部: PR #27のφ15×3磁石2個・中心間隔16.5mm・追加沈み代12.0、低位置バラスト、PR #25概念A頭部インターフェースを維持

## 2輪差速の主要寸法

| 項目 | 値 |
|---|---:|
| 球内半径 | {p.inner_radius:.2f} |
| 接触トレッド幅 | {2.0 * p.contact_half_track:.2f} |
| ホイール中心（右） | x={right[0]:.2f}、y={right[1]:.2f}、z={right[2]:.2f} |
| モーター本体長 / ホイール径×幅 | {p.motor_body_length:.1f} / {p.wheel_diameter:.1f}×{p.wheel_width:.1f} |
| モーター stagger | x=±{p.wheel_x_offset:.1f}（後端同士の重なり回避） |
| 電池ボックス底面 | z={p.battery_bottom_z:.1f}（従来-50.0から3.4mm上げ、モーター上を通す） |
| キャリアボス高さ | ESP32側{p.electronics_boss_height:.1f}、電源側{p.power_carrier_boss_height:.1f}（従来3.0。タイヤとD軸端を避ける） |
| バラスト | 円形下板は構造錘、金属錘は開口済み前後ポケットへ装入。PR #27の低重心バラスト機能を維持 |
| φ15磁石マスト | 間隔{mast15['spacing']:.1f}、キャップ{mast15['cap_length']:.1f}×{mast15['cap_width']:.1f}、磁石位置での総隙間{mast15['magnet_total_magnetic_gap']:.2f} |
| 印刷部品の球内クリアランス | フレーム{shell_clearance['frame']:.2f}、下部シャーシ{shell_clearance['lower_chassis']:.2f}、マスト{shell_clearance['mast']:.2f} |
| 印刷部品と購入部品の交差 | {len(interference)}項目中{interference_failures}件が閾値超過 |
| 購入部品同士の交差 | {len(reference_interference)}項目中{reference_interference_failures}件が閾値超過 |

差速化で中央へ入るモーター後端を避けるため、左右輪をx方向へ±{p.wheel_x_offset:.1f}mmずらした。ずれはトレッド幅{2.0 * p.contact_half_track:.1f}mmに対し小さいが、ヨー応答は実機でキャリブレーションする。横方向曲率のため剛体円筒モデルのタイヤ端は球面へ僅かに入る。シリコンタイヤの変形で吸収する前提であり、実機で接触痕と転がり抵抗を測り、`contact_half_track`・`wheel_width`・タイヤ硬度を見直す。

## 印刷・組立注意

- 印刷するのは `aida_diff_upper_frame` ×1、`aida_diff_lower_chassis` ×1、`aida_diff_mast_m15x3` ×1。下部シャーシはモータークレードル・電池ケージ・分割バラストポケット一体品。
- 推奨材料はPETG。下部シャーシは60%以上、マストは40%以上。ホイールアーチ下面とバラストポケット上部には必要に応じて細めのサポートを入れる。
- モーターは電池ボックスを入れる前に上からクレードルへ落とし、D軸を外側へ向ける。結束バンドまたは薄いベルクロで床面へ固定し、その後に32mmホイールを圧入する。
- 電池ボックスは+X端開口から入れ、薄いフォームまたはベルクロで上下・前後の遊びを止める。モーター上面との公称隙間は約0.14mmしかないため、実測で擦らないことを確認し、必要ならフォーム厚・`battery_bottom_z`・モーター固定向きを調整する。
- ESP32/電源キャリアはPR #24のx/z穴位置を使うが、ボス高はESP32側4.5mm・電源側6.5mmに変更した。IMUは上部デッキ上面（x=20,y=20）へフォーム固定し、配線をデッキ端から下へ回す。キャリア板を取り付けた後、タイヤ側面との隙間を左右とも実測する。
- キールバラストは電池ボックスを入れる前に上から前後ポケットへ入れ、錘が遊ばないよう固定する。円形下板自体も低位置の構造錘として残す。
- 2輪化後はDRV8833が1枚で足りる。キャリア上の2枚目位置は実験用予備として残してある。

## 検証結果

`cad/output/diff_drive_validation.json` にSTL watertight判定、単一solid、印刷部品の球内クリアランス、購入部品参照形状との交差体積を出力した。交差体積0.5mm³未満を合格とする。参照形状は簡略形状であり、Pololuホイールのタイヤ変形、D軸ハブ詳細、モーター配線の反りは含まない。`reference_wheel_*` は球面へ押し付ける部品なので、単純な最大半径評価では僅かに球内半径を超える場合がある。印刷部品がホイール・モーター・電池・電装へ干渉しないことを交差体積で確認する。
"""
    (ROOT / "diff_drive_unit_notes.md").write_text(content, encoding="utf-8")


def main():
    p = P
    frame = make_diff_upper_frame(p)
    lower = make_diff_lower_chassis(p)
    mast15, mast15d = make_mast(p, 15.0, 3.0)

    shapes = {
        "aida_diff_upper_frame": export_shape(frame, "aida_diff_upper_frame"),
        "aida_diff_lower_chassis": export_shape(lower, "aida_diff_lower_chassis"),
        "aida_diff_mast_m15x3": export_shape(mast15, "aida_diff_mast_m15x3"),
    }

    assembly = cq.Assembly(name="aida_two_wheel_differential_drive_unit")
    assembly.add(frame.val(), name="upper_frame_mast_sensor_hub")
    assembly.add(lower.val(), name="lower_chassis_battery_ballast_motor_cradles")
    assembly.add(mast15.val(), name="mast_two_magnet_m15x3_pr27")
    assembly.save(str(OUT / "aida_diff_drive_unit_assembly.step"), "STEP")

    mesh_items = [
        ("frame", cq_to_trimesh(frame.val())),
        ("lower_chassis", cq_to_trimesh(lower.val())),
        ("mast", cq_to_trimesh(mast15.val())),
    ]
    write_3dm(mesh_items, OUT / "aida_diff_drive_unit_assembly.3dm")

    stl_validation = {}
    for stem in shapes:
        mesh = trimesh.load_mesh(OUT / f"{stem}.stl", process=True)
        stl_validation[stem] = {
            "watertight": bool(mesh.is_watertight),
            "solid_count": len(shapes[stem].Solids()),
            "volume_mm3": round(float(mesh.volume), 1) if mesh.is_watertight else None,
            "bounds_mm": {
                "x": [round(float(mesh.bounds[0, 0]), 2), round(float(mesh.bounds[1, 0]), 2)],
                "y": [round(float(mesh.bounds[0, 1]), 2), round(float(mesh.bounds[1, 1]), 2)],
                "z": [round(float(mesh.bounds[0, 2]), 2), round(float(mesh.bounds[1, 2]), 2)],
            },
        }

    reference = make_diff_reference_meshes(p)
    reference_validation = validate_meshes(reference, p)
    printed_validation = validate_meshes(mesh_items, p)
    interference_validation = validate_interferences(mesh_items, reference)
    reference_interference_validation = validate_reference_interferences(reference)

    validation = {
        "params": asdict(p),
        "derived": {
            "inner_radius": p.inner_radius,
            "contact_tread_width": 2.0 * p.contact_half_track,
            "wheel_center_left": [float(x) for x in p.wheel_center(-1)],
            "wheel_center_right": [float(x) for x in p.wheel_center(1)],
            "battery_bottom_z": p.battery_bottom_z,
            "frame_bottom_z": p.frame_bottom_z,
        },
        "mast_m15x3": mast15d,
        "interface_preserved": {
            "pr24_electronics_components_and_xz_hole_positions": True,
            "pr24_carrier_boss_height_delta_mm": p.electronics_boss_height - 3.0,
            "pr25_head_a": True,
            "pr27_magnet_mast_and_low_ballast": True,
            "drv8833_second_position": "reserved_unpopulated",
        },
        "printed_stl": stl_validation,
        "printed_part_max_radius": printed_validation,
        "reference_part_max_radius": reference_validation,
        "printed_reference_interference": interference_validation,
        "reference_reference_interference": reference_interference_validation,
    }
    (OUT / "diff_drive_validation.json").write_text(json.dumps(validation, indent=2, ensure_ascii=False), encoding="utf-8")

    layout = {
        "units": "mm",
        "coordinate_system": "cad_z_up_x_forward",
        "drive_architecture": "sphero_two_wheel_differential",
        "wheel_centers": [
            {"side": "left", "point": [float(x) for x in p.wheel_center(-1)]},
            {"side": "right", "point": [float(x) for x in p.wheel_center(1)]},
        ],
        "electronics": diff_electronics_layout(p),
    }
    (OUT / "diff_drive_layout.json").write_text(json.dumps(layout, indent=2, ensure_ascii=False), encoding="utf-8")

    render_items = []
    for name, mesh in mesh_items:
        render_items.append((name if name != "lower_chassis" else "keel", mesh))
    for name, mesh in reference:
        if name == "reference_shell_outer":
            render_items.append(("shell", mesh))
        elif name == "reference_battery_box":
            render_items.append(("battery", mesh))
        elif name.startswith("reference_motor"):
            render_items.append(("motor", mesh))
        elif name.startswith("reference_wheel"):
            render_items.append(("wheel", mesh))
        elif "carrier" in name:
            render_items.append(("carrier", mesh))
        elif any(key in name for key in ("vl53l4cd", "icm42688")):
            render_items.append(("sensor", mesh))
        elif any(key in name for key in ("esp32", "drv8833", "buck_regulator")):
            render_items.append(("electronics", mesh))
    render_paths = render_views(render_items, "aida_diff_drive_unit")

    write_diff_notes(p, validation, mast15d)
    print(
        json.dumps(
            {
                "outputs": [
                    "aida_diff_drive_unit_assembly.step",
                    "aida_diff_drive_unit_assembly.3dm",
                    "diff_drive_validation.json",
                    "diff_drive_layout.json",
                ],
                "renders": [str(x) for x in render_paths],
                "watertight": {k: v["watertight"] for k, v in stl_validation.items()},
                "printed_reference_interference_failures": sum(
                    1 for row in interference_validation if row["pass"] is not True
                ),
                "reference_reference_interference_failures": sum(
                    1 for row in reference_interference_validation if row["pass"] is not True
                ),
            },
            indent=2,
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
