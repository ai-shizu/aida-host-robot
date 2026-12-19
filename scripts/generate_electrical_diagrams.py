#!/usr/bin/env python3
from __future__ import annotations

from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import FancyBboxPatch

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "assets"
OUT.mkdir(parents=True, exist_ok=True)

BUNDLED_FONTS = [ROOT / "fonts" / "NotoSansCJKjp-Regular.otf", ROOT / "fonts" / "NotoSansCJKjp-Bold.otf"]
for font_path in BUNDLED_FONTS:
    if font_path.exists():
        font_manager.fontManager.addfont(str(font_path))

JAPANESE_FONTS = ["Noto Sans CJK JP", "IPAGothic", "Source Han Sans JP", "Hiragino Sans", "Yu Gothic"]
for font_name in JAPANESE_FONTS:
    try:
        font_manager.findfont(font_name, fallback_to_default=False)
    except ValueError:
        continue
    plt.rcParams["font.family"] = font_name
    break
else:
    raise RuntimeError("Japanese font not found: install IPA Gothic or Noto Sans CJK JP")
plt.rcParams["svg.fonttype"] = "none"

COLORS = {
    "power": "#d62728",
    "ground": "#222222",
    "signal": "#1f77b4",
    "control": "#9467bd",
    "box": "#f7f7f7",
    "powerbox": "#fff3f0",
    "signalbox": "#eef5ff",
    "warning": "#fff4cc",
}


def new_figure(width: float, height: float):
    fig, ax = plt.subplots(figsize=(width, height))
    ax.set_xlim(0, width)
    ax.set_ylim(0, height)
    ax.axis("off")
    return fig, ax


def box(ax, x, y, w, h, title, lines=(), fc=None, edge="#333333", fontsize=9):
    fc = fc or COLORS["box"]
    patch = FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.03,rounding_size=0.08",
        linewidth=1.2,
        edgecolor=edge,
        facecolor=fc,
    )
    ax.add_patch(patch)
    text = title if not lines else title + "\n" + "\n".join(lines)
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=fontsize, linespacing=1.35)
    return patch


def wire(ax, points, color, label=None, label_pos=0.5, dashed=False, lw=2.0, fontsize=8):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    ax.plot(xs, ys, color=color, linewidth=lw, linestyle="--" if dashed else "-", solid_capstyle="round")
    if label:
        lengths = []
        total = 0.0
        for a, b in zip(points, points[1:], strict=False):
            length = abs(b[0] - a[0]) + abs(b[1] - a[1])
            lengths.append(length)
            total += length
        target = total * label_pos
        x = y = points[0]
        for a, b, length in zip(points, points[1:], lengths, strict=False):
            if target <= length or length == 0:
                ratio = 0 if length == 0 else target / length
                x = a[0] + (b[0] - a[0]) * ratio
                y = a[1] + (b[1] - a[1]) * ratio
                break
            target -= length
        ax.text(x, y + 0.16, label, color=color, fontsize=fontsize, ha="center", va="bottom")


def save(fig, name):
    path = OUT / name
    fig.savefig(path, bbox_inches="tight", pad_inches=0.15)
    fig.savefig(path.with_suffix(".png"), dpi=180, bbox_inches="tight", pad_inches=0.15)
    plt.close(fig)
    print(path)


def body_power():
    fig, ax = new_figure(18, 10)
    ax.text(9, 9.65, "AIDA本体電源配線図", ha="center", va="center", fontsize=16, weight="bold")

    box(ax, 0.4, 5.0, 3.1, 3.5, "", [], COLORS["powerbox"])
    ax.text(1.95, 8.25, "Keystone 1047 solder-lug", ha="center", va="top", fontsize=10, weight="bold")
    ax.text(1.95, 7.95, "ラグ上で2直列配線", ha="center", va="top", fontsize=8)
    box(ax, 0.75, 6.55, 2.4, 0.75, "18650 cell 1", ["保護回路付き"], "#ffffff", fontsize=8)
    box(ax, 0.75, 5.45, 2.4, 0.75, "18650 cell 2", ["保護回路付き"], "#ffffff", fontsize=8)
    wire(ax, [(1.95, 6.55), (1.95, 6.2)], COLORS["power"], "直列リンク", fontsize=7)
    ax.text(1.7, 6.36, "cell1−", ha="right", va="center", fontsize=7)
    ax.text(2.2, 6.36, "cell2+", ha="left", va="center", fontsize=7)
    ax.text(1.95, 5.12, "cell1+→PACK+ / cell1−→cell2+ / cell2−→PACK−", ha="center", va="top", fontsize=6.5)

    box(ax, 4.3, 6.45, 1.7, 0.9, "5Aヒューズ", ["ILF-18-5A"], COLORS["warning"], fontsize=9)
    box(ax, 6.8, 6.45, 1.6, 0.9, "XT30", ["着脱点"], "#ffffff", fontsize=9)
    box(ax, 9.2, 5.1, 2.0, 2.8, "電源キャリア", ["PCB32-73 58×24", "module実装コンデンサ"], COLORS["powerbox"], fontsize=10)

    wire(ax, [(3.5, 7.2), (4.3, 7.2), (4.3, 6.9)], COLORS["power"], "PACK+ AWG18", fontsize=7)
    wire(ax, [(6.0, 6.9), (6.8, 6.9)], COLORS["power"], "fused +", fontsize=7)
    wire(ax, [(8.4, 6.9), (9.2, 6.9)], COLORS["power"], "2S+", fontsize=7)
    wire(ax, [(3.5, 5.45), (3.9, 5.45), (3.9, 4.4), (9.2, 4.4), (9.2, 5.1)], COLORS["ground"], "PACK- AWG18", label_pos=0.3, fontsize=7)

    bus_x = 12.0
    wire(ax, [(11.2, 6.9), (bus_x, 6.9)], COLORS["power"], "2S bus", fontsize=8)
    ax.plot([bus_x, bus_x], [4.6, 8.55], color=COLORS["power"], linewidth=3)

    rows = [
        (8.55, "DRV8833", "VIN / GND", "MG12×2", "AOUT/BOUT drive, hall GND", "VM AWG20"),
        (6.8, "D30V30F5", "5V logic rail", "ESP32 + MAX98357A", "5V input", "2S input"),
        (5.05, "D24V22F6", "6V servo rail", "HS-5065MG", "servo power", "2S input"),
    ]
    for y, reg_title, reg_sub, load_title, load_sub, label in rows:
        box(ax, 12.8, y - 0.45, 2.35, 0.9, reg_title, [reg_sub], "#ffffff", fontsize=9)
        box(ax, 15.6, y - 0.45, 2.1, 0.9, load_title, [load_sub], "#ffffff", fontsize=9)
        wire(ax, [(bus_x, y), (12.8, y)], COLORS["power"], label, fontsize=7)
        if y == 8.55:
            out_label, out_color = "AOUT/BOUT 4 wires", COLORS["control"]
        else:
            out_label, out_color = ("5V" if y == 6.8 else "6V"), COLORS["power"]
        wire(ax, [(15.15, y), (15.6, y)], out_color, out_label, fontsize=7)

    def ground_symbol(x, y):
        ax.plot([x, x], [y, y - 0.18], color=COLORS["ground"], linewidth=1.2)
        for i, width in enumerate([0.28, 0.19, 0.1]):
            yy = y - 0.18 - i * 0.07
            ax.plot([x - width / 2, x + width / 2], [yy, yy], color=COLORS["ground"], linewidth=1.2)

    ax.text(1.2, 1.0, "全モジュールのGNDは太い共通GNDへ接続", fontsize=9, ha="left")
    for x, y in [(13.95, 8.1), (16.65, 8.1), (13.95, 6.35), (16.65, 6.35), (13.95, 4.6), (16.65, 4.6), (10.2, 5.1)]:
        ground_symbol(x, y)

    ax.text(9, 0.15, "ヒューズはパック正極。XT30は正負を同時に切り離す。IMU/ToF/ENCはDevKitの3V3出力から供給。", ha="center", fontsize=9)
    save(fig, "body-power-wiring.svg")

def body_signals():
    fig, ax = new_figure(18, 10)
    ax.text(9, 9.65, "AIDA本体信号配線図", ha="center", va="center", fontsize=16, weight="bold")

    box(ax, 7.1, 2.4, 3.8, 5.7, "Waveshare\nESP32-S3 N16R8", ["USB/UART", "5V input", "GPIOは3.3V"], COLORS["signalbox"], fontsize=11)

    box(ax, 0.5, 7.45, 3.0, 1.0, "左MG12エンコーダ", ["VCC=DevKit3V3"], "#ffffff")
    box(ax, 0.5, 5.9, 3.0, 1.0, "右MG12エンコーダ", ["VCC=DevKit3V3"], "#ffffff")
    box(ax, 0.5, 4.1, 3.0, 1.0, "ICM-42688", ["SPI mode 3"], "#ffffff")
    box(ax, 0.5, 2.3, 3.0, 1.0, "VL53L4CD ×3", ["I2C 400kHz"], "#ffffff")
    box(ax, 0.5, 0.6, 3.0, 1.0, "2S分圧", ["100kΩ / 33kΩ", "中点0.1uF"], "#ffffff")

    wire(ax, [(3.5, 7.95), (7.1, 7.95)], COLORS["signal"], "GPIO8/9 A/B")
    wire(ax, [(3.5, 6.4), (7.1, 6.4)], COLORS["signal"], "GPIO10/11 A/B")
    wire(ax, [(3.5, 4.6), (7.1, 4.6)], COLORS["signal"], "SCK16 MOSI18 MISO21 CS2 INT39", fontsize=7)
    wire(ax, [(3.5, 2.8), (7.1, 2.8)], COLORS["signal"], "SDA47 SCL48 XSHUT40/41/42", fontsize=7)
    wire(ax, [(3.5, 1.1), (7.1, 1.1)], COLORS["signal"], "GPIO1 ADC")

    box(ax, 13.4, 7.6, 3.4, 1.0, "DRV8833", ["AIN/BIN PWM", "nFAULT open-drain"], "#ffffff")
    box(ax, 13.4, 5.85, 3.4, 1.0, "HS-5065MG", ["6V power", "3.3V PWM direct"], "#ffffff")
    box(ax, 13.4, 2.35, 3.4, 1.0, "MAX98357A", ["SD未接続 mono既定", "center (0,-20,-6.25)"], "#ffffff", fontsize=8)
    box(ax, 13.4, 0.65, 3.4, 1.0, "LF-K2828B112A", ["8Ω speaker (25,0,-2.75)", "BTL OUT+/OUT-"], "#ffffff", fontsize=8)

    wire(ax, [(10.9, 8.05), (13.4, 8.05)], COLORS["control"], "GPIO4/5左 GPIO6/7右 GPIO17 nFAULT", fontsize=7)
    wire(ax, [(10.9, 6.35), (13.4, 6.35)], COLORS["control"], "GPIO12 PWM 220Ω")
    wire(ax, [(10.9, 2.85), (13.4, 2.85)], COLORS["control"], "BCLK13 LRC14 DIN15", fontsize=7)
    wire(ax, [(15.1, 2.35), (15.1, 1.65)], COLORS["control"], "BTL OUT+/OUT-")

    ax.text(9, 0.15, "センサー電源はDevKitの3V3。サーボ信号は3.3V。音声と制御線はモーター線から離す。", ha="center", fontsize=9)
    save(fig, "body-signal-wiring.svg")


def head_power():
    fig, ax = new_figure(14, 8)
    ax.text(7, 7.65, "AIDA頭部電源ハーネス", ha="center", va="center", fontsize=16, weight="bold")

    box(ax, 0.5, 3.5, 2.5, 1.2, "DTP502035(PHR)", ["38×21×6.2 (0,-6,7.8)", "3.7V 300mAh"], COLORS["powerbox"], fontsize=8)
    box(ax, 3.8, 3.6, 1.6, 1.0, "JST-PH", ["Adafruit 1862", "脱着点"], "#ffffff", fontsize=9)
    box(ax, 6.2, 3.4, 2.0, 1.4, "分岐アダプタ", ["PH分岐", "+ / -"], COLORS["warning"], fontsize=9)
    box(ax, 10.0, 5.2, 3.0, 1.2, "Waveshare display", ["center X-9/Z24", "MX1.25 +を導通確認", "BAT_ADC GPIO1"], COLORS["signalbox"], fontsize=8)
    box(ax, 10.0, 1.6, 3.0, 1.2, "XIAO ESP32S3 Sense", ["stack (3,-0.5,16)", "BAT+はUSB遠側 / BAT-はUSB近側"], COLORS["signalbox"], fontsize=8)

    wire(ax, [(3.0, 4.28), (3.8, 4.28)], COLORS["power"], "BAT+")
    wire(ax, [(3.0, 3.98), (3.8, 3.98)], COLORS["ground"], "BAT−")
    wire(ax, [(5.4, 4.28), (6.2, 4.28)], COLORS["power"], "+")
    wire(ax, [(5.4, 3.98), (6.2, 3.98)], COLORS["ground"], "−")
    wire(ax, [(8.2, 4.62), (8.8, 4.62), (8.8, 5.98), (10.0, 5.98)], COLORS["power"], "+")
    wire(ax, [(8.2, 4.42), (8.65, 4.42), (8.65, 5.78), (10.0, 5.78)], COLORS["ground"], "−")
    wire(ax, [(8.2, 3.72), (8.8, 3.72), (8.8, 2.38), (10.0, 2.38)], COLORS["power"], "+")
    wire(ax, [(8.2, 3.52), (8.65, 3.52), (8.65, 2.18), (10.0, 2.18)], COLORS["ground"], "−")

    box(ax, 3.4, 0.4, 3.0, 1.0, "Adafruit Micro Lipo", ["100mA only", "500mA jumper禁止"], "#ffffff", fontsize=9)
    wire(ax, [(4.9, 1.4), (4.9, 3.6)], COLORS["control"], "charging only", dashed=True)

    box(ax, 8.9, 0.35, 4.3, 0.9, "禁止事項", ["バッテリー接続中はWaveshare/XIAOのUSB-Cへ接続しない"], COLORS["warning"], fontsize=9)
    ax.text(7, 0.05, "カメラ連続配信はしない。要求時撮影または短時間配信に制限する。", ha="center", fontsize=9)
    save(fig, "head-power-harness.svg")


def resistor(ax, x1, y1, x2, y2, label):
    ax.plot([x1, x2], [y1, y2], color=COLORS["control"], linewidth=2)
    ax.text((x1 + x2) / 2, (y1 + y2) / 2 + 0.28, label, color=COLORS["control"], fontsize=8, ha="center")


def capacitor(ax, x, y, label):
    ax.plot([x - 0.32, x + 0.32], [y, y], color=COLORS["power"], linewidth=2)
    ax.plot([x - 0.32, x + 0.32], [y - 0.14, y - 0.14], color=COLORS["power"], linewidth=2)
    ax.text(x + 0.48, y - 0.05, label, color=COLORS["power"], fontsize=8, va="center")


def body_schematic():
    fig, ax = new_figure(20, 12)
    ax.text(10, 11.65, "AIDA本体回路図", ha="center", va="center", fontsize=16, weight="bold")
    ax.text(10, 11.25, "同じ名前のNetは接続されている。長い線を引かずNet名で示す。全GND共通。", ha="center", fontsize=9)

    def net(x, y, name, color, width=1.45):
        box(ax, x, y, width, 0.45, name, [], color, edge=color, fontsize=8)

    ax.text(0.6, 10.75, "1. 電池入力と保護", fontsize=10, weight="bold", ha="left")
    box(ax, 0.6, 9.55, 2.7, 1.0, "2S 18650", ["Keystone 1047", "cell1+ / cell2−"], COLORS["powerbox"], fontsize=8)
    box(ax, 4.0, 9.55, 1.5, 1.0, "5A fuse", ["ILF-18-5A"], COLORS["warning"], fontsize=8)
    box(ax, 6.2, 9.55, 1.6, 1.0, "XT30", ["insert/remove"], "#ffffff", fontsize=8)
    net(8.5, 9.8, "VBAT2S+", COLORS["powerbox"])
    net(8.5, 9.25, "GND", COLORS["box"])
    wire(ax, [(3.3, 10.05), (4.0, 10.05)], COLORS["power"], "PACK+")
    wire(ax, [(5.5, 10.05), (6.2, 10.05)], COLORS["power"], "fused+")
    wire(ax, [(7.8, 10.05), (8.5, 10.05)], COLORS["power"], "+")
    wire(ax, [(3.3, 9.72), (3.55, 9.72), (3.55, 9.35), (6.45, 9.35), (6.45, 9.72)], COLORS["ground"], "PACK−", label_pos=0.35, fontsize=7)
    wire(ax, [(7.8, 9.72), (8.5, 9.72)], COLORS["ground"], "−")
    box(ax, 11.0, 9.45, 4.8, 1.15, "入力コンデンサ", ["D30V30F5/D24V22F6とDRV8833は基板実装済み", "外部の大容量電解コンデンサは追加しない"], "#ffffff", fontsize=8)

    ax.text(0.6, 8.75, "2. レギュレータ", fontsize=10, weight="bold", ha="left")
    box(ax, 0.8, 7.65, 3.3, 0.9, "D30V30F5", ["VIN←VBAT2S+ / GND", "EN/PG未接続"], "#ffffff", fontsize=8)
    net(4.7, 7.9, "5V", COLORS["powerbox"], width=1.0)
    net(5.9, 7.9, "GND", COLORS["box"], width=1.0)
    wire(ax, [(4.1, 8.1), (4.7, 8.1)], COLORS["power"], "VOUT")
    box(ax, 7.6, 7.65, 3.3, 0.9, "D24V22F6", ["VIN←VBAT2S+ / GND", "EN/PG未接続"], "#ffffff", fontsize=8)
    net(11.5, 7.9, "6V", COLORS["powerbox"], width=1.0)
    net(12.7, 7.9, "GND", COLORS["box"], width=1.0)
    wire(ax, [(10.9, 8.1), (11.5, 8.1)], COLORS["power"], "VOUT")
    box(ax, 14.4, 7.65, 4.7, 0.9, "出力コンデンサ", ["D30V30F5/D24V22F6へ基板実装済み", "5V/6Vは出力電圧を測って識別"], "#ffffff", fontsize=8)

    ax.text(0.6, 6.75, "3. モーター駆動", fontsize=10, weight="bold", ha="left")
    box(ax, 0.8, 5.55, 3.5, 1.05, "DRV8833", ["VIN←VBAT2S+ GND共通", "nSLEEP/VMM未接続", "nFAULT=open-drain"], "#ffffff", fontsize=8)
    box(ax, 5.3, 5.55, 3.4, 1.05, "左MG12", ["AOUT1→M1+", "AOUT2→M2−", "ZH pin順は本文参照"], "#ffffff", fontsize=8)
    box(ax, 9.4, 5.55, 3.4, 1.05, "右MG12", ["BOUT1→M1+", "BOUT2→M2−", "ZH pin順は本文参照"], "#ffffff", fontsize=8)
    wire(ax, [(4.3, 6.18), (5.3, 6.18)], COLORS["power"], "AOUT1")
    wire(ax, [(4.3, 6.02), (5.3, 6.02)], COLORS["power"], "AOUT2")
    wire(ax, [(4.0, 5.82), (4.0, 5.28), (9.75, 5.28), (9.75, 5.55)], COLORS["power"], "BOUT1", label_pos=0.35)
    wire(ax, [(3.85, 5.70), (3.85, 5.12), (10.05, 5.12), (10.05, 5.55)], COLORS["power"], "BOUT2", label_pos=0.42)
    box(ax, 13.7, 5.55, 5.2, 1.05, "エンコーダ", ["Hall VCC←DevKit3V3、GND共通", "左A/B→GPIO8/9、右A/B→GPIO10/11", "内蔵pull-up整形出力"], "#ffffff", fontsize=8)

    ax.text(0.6, 4.65, "4. ESP32、サーボ、音声", fontsize=10, weight="bold", ha="left")
    box(ax, 0.8, 3.35, 4.1, 1.2, "Waveshare ESP32-S3-DEV-KIT-N16R8", ["5V pin←5V、GND共通", "3V3 pin→IMU/ToF/Hall VCC", "GPIOは3.3V"], COLORS["signalbox"], fontsize=8)
    box(ax, 5.8, 3.35, 3.2, 1.2, "HS-5065MG", ["赤←6V、黒←GND", "信号←220Ω←GPIO12"], "#ffffff", fontsize=8)
    wire(ax, [(4.9, 4.05), (5.8, 4.05)], COLORS["control"], "GPIO12→220Ω")
    box(ax, 10.0, 3.35, 3.4, 1.2, "MAX98357A", ["VDD←5V、GND共通", "SD未接続 mono既定", "OUT+/OUT-→8Ω speaker"], "#ffffff", fontsize=8)
    wire(ax, [(4.75, 3.65), (5.1, 3.65), (5.1, 3.05), (11.7, 3.05), (11.7, 3.35)], COLORS["control"], "BCLK13/LRC14/DIN15", label_pos=0.45, fontsize=7)
    box(ax, 14.5, 3.35, 4.2, 1.2, "nFAULT監視", ["DRV nFAULT→GPIO17", "nFAULT−3V3へ10kΩ pull-up"], "#ffffff", fontsize=8)

    ax.text(0.6, 2.55, "5. 電圧監視とデジタルセンサー", fontsize=10, weight="bold", ha="left")
    box(ax, 0.8, 1.35, 4.8, 1.0, "パック電圧分圧", ["VBAT2S+→100kΩ→GPIO1", "GPIO1→33kΩ→GND", "GPIO1−GNDへ0.1uF"], "#ffffff", fontsize=8)
    box(ax, 6.5, 1.35, 5.5, 1.0, "ICM-42688", ["VDD/VDDIO←DevKit3V3、GND共通", "SCK16 MOSI18 MISO21 CS2 INT39"], "#ffffff", fontsize=8)
    box(ax, 12.9, 1.35, 6.0, 1.0, "VL53L4CD×3", ["VIN←DevKit3V3、GND共通、VDD出力は未使用", "SDA47 SCL48 XSHUT40/41/42"], "#ffffff", fontsize=8)

    ax.text(10, 0.35, "故障時の既定状態: XT30を抜くと全レール停止。DRV入力は内部pull-down。EN/PG/VMM/nSLEEP/SDは未接続。", ha="center", fontsize=8)
    save(fig, "body-circuit-schematic.svg")


def main():
    body_power()
    body_schematic()
    body_signals()
    head_power()


if __name__ == "__main__":
    main()
