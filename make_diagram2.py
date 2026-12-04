# -*- coding: utf-8 -*-
"""AIDA システム構成図 v2 — 外観イラスト+内部断面+アーキテクチャ統合版 (実寸 7.29x4.82in)"""
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, FancyArrowPatch, Circle, Ellipse, Rectangle, Polygon
from matplotlib.font_manager import FontProperties

REG = FontProperties(fname='fonts/NotoSansCJKjp-Regular.otf')
BOLD = FontProperties(fname='fonts/NotoSansCJKjp-Bold.otf')

W, H = 7.29, 4.82
fig = plt.figure(figsize=(W, H), dpi=300)
ax = fig.add_axes([0, 0, 1, 1])
ax.set_xlim(0, W)
ax.set_ylim(0, H)
ax.axis('off')

C_SCENE = '#EAF2FB'
C_HW = '#FDEEE0'
C_SW = '#EDF5EA'
C_EDGE = '#555555'
C_ACC = '#c26a3d'

checks = []

def box(x0, y0, x1, y1, fc, lw=0.9, r=0.07, ec=C_EDGE):
    ax.add_patch(FancyBboxPatch((x0, y0), x1-x0, y1-y0,
                 boxstyle=f"round,pad=0,rounding_size={r}",
                 facecolor=fc, edgecolor=ec, linewidth=lw))
    return (x0, y0, x1, y1)

def text(x, y, s, size=7, bold=False, ha='center', va='center', color='#222222', ls=1.32,
         bounds=None, label='', zorder=10):
    t = ax.text(x, y, s, fontproperties=(BOLD if bold else REG),
                fontsize=size, ha=ha, va=va, color=color, linespacing=ls, zorder=zorder)
    if bounds:
        checks.append((t, bounds, label))
    return t

def leader(x0, y0, x1, y1):
    ax.plot([x0, x1], [y0, y1], color='#888888', linewidth=0.6, zorder=5)

# ============ 左: 使用シーン・外観 ============
b_scene = box(0.08, 0.75, 2.42, 4.45, C_SCENE, lw=1.3)
text(1.25, 4.24, '使用シーン・外観', size=9.5, bold=True)

# テーブル
ax.add_patch(Rectangle((0.22, 2.52), 2.06, 0.055, facecolor='#c9a17a', edgecolor='#8b6f4e', linewidth=0.7, zorder=3))
text(2.12, 2.42, 'テーブル', size=5.5, color='#666666', zorder=10)

# 二人 ( torso + head )
for cx, col in [(0.62, '#7a9cc6'), (1.92, '#c67a8a')]:
    ax.add_patch(FancyBboxPatch((cx-0.15, 2.60), 0.30, 0.30,
                 boxstyle="round,pad=0,rounding_size=0.09",
                 facecolor=col, edgecolor='none', zorder=2))
    ax.add_patch(Circle((cx, 3.12), 0.115, facecolor=col, edgecolor='none', zorder=2))
text(1.27, 3.55, '初対面の二人', size=7, bold=True)

# 球体 + 頭 + 磁石 (テーブル上に直接載る)
ax.add_patch(Circle((1.27, 2.835), 0.26, facecolor='#ffffff', edgecolor=C_EDGE, linewidth=1.1, zorder=6))
ax.add_patch(Circle((1.27, 3.215), 0.135, facecolor='#ffe0c2', edgecolor=C_EDGE, linewidth=1.0, zorder=7))
ax.add_patch(Rectangle((1.245, 3.075), 0.05, 0.035, facecolor='#444444', edgecolor='none', zorder=8))
for ex in (1.228, 1.312):
    ax.add_patch(Circle((ex, 3.23), 0.014, facecolor='#333333', edgecolor='none', zorder=9))
from matplotlib.patches import Arc
ax.add_patch(Arc((1.27, 3.195), 0.075, 0.05, theta1=200, theta2=340, color='#333333', linewidth=0.8, zorder=9))

# 転がりの矢印 (ステージに沿って弧)
ax.add_patch(FancyArrowPatch((0.93, 2.74), (1.61, 2.74), connectionstyle='arc3,rad=-0.28',
             arrowstyle='<|-|>', mutation_scale=9, linewidth=1.2, color=C_ACC, zorder=8))

# キャプション
text(1.25, 1.72, '近づくことで場を仕切り、共通点を差し込む。\n盛り上がったら脇に下がって顔の明かりを落とし、\n介入を控える(「引く」判断)',
     size=6.3, bounds=b_scene, label='scene caption')

text(1.25, 2.00, 'テーブルの上を直接転がり、二人の間を行き来する\nToFでテーブル縁を検知し減速停止(落下防止)', size=5.8)

# ============ 中央: 内部構造・ハードウェア ============
b_hw = box(2.72, 0.75, 5.00, 4.45, C_HW, lw=1.3)
text(3.86, 4.28, '内部構造: 断面図(単位mm)／右=頭部拡大', size=8, bold=True)

import math
INK = '#333333'
cx, cy, R = 3.42, 3.38, 0.40
scl = R/70.0                     # 球半径70mm(=Ø140)
def mm(v): return v*scl

# 球殻(2重円・肉厚誇張) + 中心線
ax.add_patch(Circle((cx, cy), R, facecolor='white', edgecolor=INK, linewidth=1.3, zorder=3))
ax.add_patch(Circle((cx, cy), R-mm(3), facecolor='none', edgecolor=INK, linewidth=0.5, zorder=3))
dd = (0, (8, 2, 1.5, 2))
ax.plot([cx-R-0.06, cx+R+0.06], [cy, cy], color=INK, linewidth=0.4, linestyle=dd, zorder=2)
ax.plot([cx, cx], [cy-R-0.06, cy+R+0.06], color=INK, linewidth=0.4, linestyle=dd, zorder=2)

# キール(バラスト・ハッチ)
yk0, yk1 = cy-R+mm(5), cy-0.155
ax.add_patch(Polygon([(cx-mm(23), yk0), (cx+mm(23), yk0), (cx+mm(13), yk1), (cx-mm(13), yk1)],
                     closed=True, facecolor='#cfcfcf', edgecolor=INK, linewidth=0.8, hatch='////', zorder=4))
# 18650 x2 (軸=紙面垂直 -> 断面は円)
for bx in (cx-mm(10), cx+mm(10)):
    ax.add_patch(Circle((bx, cy-0.115), mm(9), facecolor='#eeeeee', edgecolor=INK, linewidth=0.7, zorder=5))
# 駆動輪 + N20モーター
th = math.radians(50)
rr = R - mm(3) - mm(15)
for sgn in (-1, 1):
    wx, wy = cx + sgn*math.sin(th)*rr, cy - math.cos(th)*rr
    ax.add_patch(Circle((wx, wy), mm(15), facecolor='none', edgecolor=INK, linewidth=2.2, zorder=5))
    ax.add_patch(Circle((wx, wy), mm(15)-0.02, facecolor='#f6f6f6', edgecolor=INK, linewidth=0.5, zorder=5))
    ax.add_patch(Circle((wx, wy), mm(2.5), facecolor=INK, edgecolor='none', zorder=6))
    mx = wx - sgn*mm(15)
    ax.add_patch(Rectangle((mx-mm(6), wy-mm(5)), mm(12), mm(10), facecolor='#e2e2e2', edgecolor=INK, linewidth=0.7, zorder=4))
    ax.plot([wx-sgn*mm(2), mx+sgn*mm(6)], [wy, wy], color=INK, linewidth=1.1, zorder=4)
# シャーシ板 + 制御ボード + IMU
ax.add_patch(Rectangle((cx-mm(30), cy-mm(6)), mm(60), mm(3), facecolor='#e8e8e8', edgecolor=INK, linewidth=0.7, zorder=4))
ax.add_patch(Rectangle((cx-mm(21), cy-mm(2)), mm(42), mm(5), facecolor='#f0f0f0', edgecolor=INK, linewidth=0.7, zorder=4))
ax.add_patch(Rectangle((cx+mm(10), cy-mm(1)), mm(6), mm(3), facecolor='white', edgecolor=INK, linewidth=0.5, zorder=5))
# マスト + 磁石
ax.add_patch(Rectangle((cx-mm(1.5), cy+mm(3)), mm(3), R-mm(7), facecolor='#dcdcdc', edgecolor=INK, linewidth=0.5, zorder=4))
ax.add_patch(Rectangle((cx-mm(4), cy+R-mm(3)-mm(4)), mm(8), mm(4), facecolor='#bbbbbb', edgecolor=INK, linewidth=0.7, hatch='xx', zorder=5))
# 重心マーカー
gy = cy - 0.09
ax.add_patch(Circle((cx, gy), 0.024, facecolor='white', edgecolor=INK, linewidth=0.7, zorder=6))
ax.plot([cx-0.024, cx+0.024], [gy, gy], color=INK, linewidth=0.7, zorder=6)
ax.plot([cx, cx], [gy-0.024, gy+0.024], color=INK, linewidth=0.7, zorder=6)

# 頭部(組付位置・簡略) + 拡大図への破線
ax.add_patch(Circle((cx, cy+R+0.09), 0.10, facecolor='white', edgecolor=INK, linewidth=1.0, zorder=6))
ax.plot([cx+0.11, 4.24], [cy+R+0.09, 3.62], color='#888888', linewidth=0.7, linestyle='--', zorder=5)
ax.text(3.93, cy+R+0.17, '頭部拡大→', fontproperties=REG, fontsize=4.8, ha='center', color='#555555', zorder=6)

# 部品番号タグ (小円+引出し線のみ。注記文は下部凡例)
def tag(x, y, s):
    ax.text(x, y, s, fontproperties=REG, fontsize=5, ha='center', va='center', color=INK, zorder=8,
            bbox=dict(boxstyle='circle,pad=0.12', fc='white', ec=INK, lw=0.5))
tag(cx-0.10, cy+0.13, '\u2460'); leader(cx-0.10, cy+0.09, cx-0.10, cy+mm(3))
tag(cx+0.16, cy+0.22, '\u2464'); leader(cx+0.13, cy+0.20, cx+mm(4), cy+R-mm(5))
tag(2.94, 3.28, '\u2461'); leader(2.99, 3.28, 3.245, cy-0.18)
tag(2.94, 3.02, '\u2462'); leader(2.99, 3.02, 3.33, yk0+0.05)
tag(2.94, 2.80, '\u2463'); leader(2.99, 2.80, 3.345, cy-0.135)

# 寸法線 球 Ø140 (下部)
dy1 = cy-R-0.12
ax.annotate('', xy=(cx+R, dy1), xytext=(cx-R, dy1), arrowprops=dict(arrowstyle='<->', color=INK, lw=0.7), zorder=6)
for xx in (cx-R, cx+R):
    ax.plot([xx, xx], [dy1-0.025, dy1+0.025], color=INK, linewidth=0.7, zorder=6)
ax.text(cx, dy1-0.07, '\u00d8140\u76ee\u5b89', fontproperties=REG, fontsize=5.5, ha='center', va='center', color=INK, zorder=6)

# 平面図インセット(クロス配置・オムニホイール直交2対)
px, py, pr = 2.92, 4.02, 0.15
ax.add_patch(Circle((px, py), pr, facecolor='white', edgecolor=INK, linewidth=0.7, zorder=7))
for dx_, dy_, horiz in ((0.09, 0, True), (-0.09, 0, True), (0, 0.09, False), (0, -0.09, False)):
    w_, h_ = (0.06, 0.026) if horiz else (0.026, 0.06)
    ax.add_patch(Rectangle((px+dx_-w_/2, py+dy_-h_/2), w_, h_, facecolor='#e2e2e2', edgecolor=INK, linewidth=0.5, zorder=8))
ax.add_patch(Circle((px, py), 0.012, facecolor=INK, edgecolor='none', zorder=8))
ax.text(px, py-pr-0.035, '\u5e73\u9762\u56f3', fontproperties=REG, fontsize=4.8, ha='center', va='center', color=INK, zorder=8)

# ===== 頭部拡大断面 =====
hcx, hcy, HR = 4.62, 3.35, 0.33
ax.add_patch(Circle((hcx, hcy), HR, facecolor='white', edgecolor=INK, linewidth=1.3, zorder=3))
ax.add_patch(Circle((hcx, hcy), HR-0.03, facecolor='none', edgecolor=INK, linewidth=0.5, zorder=3))
ax.add_patch(Circle((hcx, hcy+0.06), 0.115, facecolor='#eef4ff', edgecolor=INK, linewidth=0.8, zorder=5))      # 丸液晶(顔)
ax.add_patch(Rectangle((hcx-0.025, hcy+0.20), 0.05, 0.045, facecolor='#e2e2e2', edgecolor=INK, linewidth=0.6, zorder=5))  # カメラ(XIAO)
ax.add_patch(Rectangle((hcx+0.06, hcy-0.11), 0.09, 0.055, facecolor='#e8e8e8', edgecolor=INK, linewidth=0.6, zorder=5))   # スピーカー
ax.add_patch(Rectangle((hcx-0.14, hcy-0.115), 0.05, 0.035, facecolor='#e8e8e8', edgecolor=INK, linewidth=0.6, zorder=5))  # マイク
ax.add_patch(Circle((hcx-0.045, hcy-0.095), 0.032, facecolor='#f0f0f0', edgecolor=INK, linewidth=0.6, zorder=5))          # 振動モーター
ax.add_patch(Rectangle((hcx-0.085, hcy-0.21), 0.17, 0.055, facecolor='#eeeeee', edgecolor=INK, linewidth=0.7, zorder=5))  # バッテリー
ax.add_patch(Rectangle((hcx-0.05, hcy-HR+0.035), 0.10, 0.045, facecolor='#bbbbbb', edgecolor=INK, linewidth=0.7, hatch='xx', zorder=5))  # 頭側磁石

tag(3.92, 3.62, '\u2466'); leader(3.97, 3.62, hcx-0.02, hcy+0.195)
tag(3.92, 3.44, '\u2465'); leader(3.97, 3.44, hcx-0.093, hcy+0.06)
tag(3.92, 3.26, '\u2467'); leader(3.97, 3.26, hcx-0.12, hcy-0.10)
tag(3.92, 3.10, '\u2468'); leader(3.97, 3.10, hcx-0.085, hcy-0.18)
tag(3.92, 2.94, '\u2469'); leader(3.97, 2.94, hcx-0.05, hcy-HR+0.055)

# 寸法線 頭 Ø50目安 (球と同じ高さ)
ax.annotate('', xy=(hcx+HR, dy1), xytext=(hcx-HR, dy1), arrowprops=dict(arrowstyle='<->', color=INK, lw=0.7), zorder=6)
for xx in (hcx-HR, hcx+HR):
    ax.plot([xx, xx], [dy1-0.025, dy1+0.025], color=INK, linewidth=0.7, zorder=6)
ax.text(hcx, dy1-0.07, '\u00d850\u76ee\u5b89', fontproperties=REG, fontsize=5.5, ha='center', va='center', color=INK, zorder=6)

# スペック・部品注記 (凡例)
b_spec = box(2.80, 0.78, 4.96, 2.60, 'white', lw=0.7, r=0.05)
spec = ('\u2460制御ボード+6軸IMU(球の姿勢検知)\n'
        '\u2461駆動部: N20ギアモーター\u00d74(失速0.1N\u30fbm\u7d1a)\nオムニホイール直交2対(クロス型)を\n内面に押し当て摩擦駆動。顔向きを保ち任意方向へ\n'
        '\u2462キール(バラスト): 重心を球心より下に保持\n'
        '\u2463 18650\u00d72 (球電源)\n'
        '\u2464マスト+ネオジム磁石: 球殻(t=3)越しに頭を磁気結合\n'
        '\u2465丸液晶ボード(顔表示・制御・ESP32-S3内蔵)\n'
        '\u2466XIAO ESP32S3 Sense(カメラ専用)\n'
        '\u2467スピーカー・マイク・振動モーター\n(効果音・振動で感情即応)\n'
        '\u2468頭部バッテリー(頭部の独立電源) \u2469頭側磁石\n(\u2464と対で頭部を保持。頭部計\u2248100g・本体と無線)\n'
        '必要トルク\u03c4\u22480.01N\u30fbm\u7d1a\u2192N20\u7d1aで余裕十分\n'
        '頭の向きはその場旋回で磁気結合ごと舵取りし、\n転がり方向と独立に制御\n'
        'テーブル縁はToFで検知し減速停止\n(落下防止・本体側で独立動作)')
text(3.88, 2.50, 'スペック・部品注記', size=6.5, bold=True)
text(3.88, 1.63, spec, size=5.6, ls=1.18, bounds=b_spec, label='spec')

# ============ 右: サーバー(判断層) ============
b_sw = box(5.40, 0.75, 7.21, 4.45, C_SW, lw=1.3)
text(6.30, 4.24, 'サーバー(判断層)', size=9.5, bold=True)

sv = [
    (5.48, 3.06, 7.13, 3.98, 'LLMファシリテーター',
     '二人の状態(会話の流れ・沈黙・\n飲量)と食事の進行を管理し、\n発話と行動(近づく・向き直る・\n下がる)と介入/退避を判断'),
    (5.48, 2.02, 7.13, 2.94, 'Jev(高速判断LLM)',
     '分類・選択・スコアの小さな判断を\n段階的に組合せ、応答2秒以内を\n目標。共通点ハンターと話題供給\nの判断を駆動'),
    (5.48, 0.88, 7.13, 1.90, 'コーパス / 音声',
     '飲み物・質問コーパスと参加者メ\nモリ(同意前提・削除可能)を実時\n間参照。ASRはキーワード検知中心\n、TTSで小声の発話'),
]
for x0, y0, x1, y1, title, body in sv:
    b = box(x0, y0, x1, y1, 'white', lw=0.7, r=0.05)
    text((x0+x1)/2, y1-0.13, title, size=7, bold=True, bounds=b, label=f't:{title}')
    text((x0+x1)/2, (y0+y1)/2-0.15, body, size=6.4, bounds=b, label=f'b:{title}')

# ============ 矢印 ============
ax.add_patch(FancyArrowPatch((2.47, 3.1), (2.67, 3.1), arrowstyle='-|>',
             mutation_scale=8, linewidth=1.0, color=C_EDGE, linestyle='--'))
text(2.57, 3.3, '拡大', size=5.5, color='#666666')

ax.add_patch(FancyArrowPatch((5.05, 2.45), (5.35, 2.45), arrowstyle='<|-|>',
             mutation_scale=10, linewidth=1.1, color=C_EDGE))
text(5.20, 2.72, 'Wi-Fi/BLE', size=6)
text(5.20, 2.02, '音声・状態\n←→発話・指示\n(頭←→球間も無線)', size=5)

# ============ デモ ============
b_demo = box(0.08, 0.06, 7.21, 0.62, '#F7F7F7', lw=0.7, r=0.04)
text(3.645, 0.45, 'デモ(模擬初対面): ①沈黙時に話題供給 ②共通点の差し込み ③伝言の仲介と写真撮影', size=6.8, bounds=b_demo, label='demo1')
text(3.645, 0.20, '④盛り上がったら脇に退避して介入を控える ― までを一連の流れで実演する', size=6.8, bounds=b_demo, label='demo2')

# ============ 検証 ============
fig.canvas.draw()
r = fig.canvas.get_renderer()
dpi = 300
ok = True
for t, (x0, y0, x1, y1), label in checks:
    bb = t.get_window_extent(renderer=r)
    if bb.x0/dpi < x0-0.02 or bb.x1/dpi > x1+0.02 or bb.y0/dpi < y0-0.02 or bb.y1/dpi > y1+0.02:
        ok = False
        print(f'OVERFLOW [{label}]: x {bb.x0/dpi:.2f}-{bb.x1/dpi:.2f} y {bb.y0/dpi:.2f}-{bb.y1/dpi:.2f} vs box {x0:.2f}-{x1:.2f}/{y0:.2f}-{y1:.2f}')
print('all fit' if ok else 'has overflow')

plt.savefig('png/system_diagram.png', facecolor='white')
print('saved')
