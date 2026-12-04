# -*- coding: utf-8 -*-
"""詳細スケッチ提出用PDFを組み立てる: 公式様式2枚に転記 + 部品表(詳細)の添付1枚"""
import pymupdf

SRC = 'jishupro-Scketch2026-ALL.pdf'
OUT = '03260259-石津敦貴.pdf'
REG = '/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf'
BOLD = '/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf'

font = pymupdf.Font(fontfile=REG)
fontb = pymupdf.Font(fontfile=BOLD)

NO_START = set('、。)]}〉》」』・:;!?？！―…ー')  # 行頭禁止(簡易禁則)

def wrap(text, width, fontsize, fnt=font):
    lines, cur = [], ''
    for ch in text:
        if ch == '\n':
            lines.append(cur); cur = ''; continue
        trial = cur + ch
        if cur and fnt.text_length(trial, fontsize) > width and ch not in NO_START:
            lines.append(cur); cur = ch
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines

def write_lines(page, x, y, width, text, fontsize, fnt_name, fnt, line_h=None, hang=False, max_y=None):
    """y は上端。行ごとに insert_text。返り値: 最終行の下端y"""
    line_h = line_h or fontsize * 1.35
    cy = y + fontsize  # baseline of first line
    indent = fontsize if hang else 0
    for para in text.split('\n\n'):
        for i, line in enumerate(wrap(para, width - indent, fontsize, fnt)):
            lx = x + (indent if (hang and i > 0) else 0)
            page.insert_text((lx, cy), line, fontsize=fontsize,
                             fontname=fnt_name, fontfile=(REG if fnt_name == 'noto' else BOLD))
            cy += line_h
        cy += line_h * 0.35  # 段落間
    return cy - line_h * 0.35

def bullets(page, x, y, width, items, fontsize, max_bottom, fnt_name='noto', fnt=font):
    cy = y
    lh = fontsize * 1.38
    for it in items:
        lines = wrap(it, width - fontsize, fontsize, fnt)
        for i, line in enumerate(lines):
            baseline = cy + fontsize
            page.insert_text((x + (fontsize if i else 0), baseline),
                             ('・' if i == 0 else '') + line if i == 0 else line,
                             fontsize=fontsize, fontname=fnt_name, fontfile=REG)
            cy += lh
        cy += lh * 0.12
    overflow = cy > max_bottom
    return cy, overflow

src = pymupdf.open(SRC)
doc = pymupdf.open()
doc.insert_pdf(src, from_page=2, to_page=3)
p1, p2 = doc[0], doc[1]

# ---------- ヘッダ (両ページ) ----------
for pg in (p1, p2):
    pg.insert_text((336, 33), '03260259', fontsize=10, fontname='noto', fontfile=REG)
    pg.insert_text((430, 33), '石津敦貴', fontsize=10, fontname='noto', fontfile=REG)

# ---------- p1 ----------
p1.insert_text((32, 100),
    'AIDA ― 初対面の二人のテーブルの真ん中にいる、転がるホストロボット ―',
    fontsize=10, fontname='notob', fontfile=BOLD)

concept = (
'マッチングアプリで出会った二人の初対面は、会話の途切れ、質問攻めによる面接化、視線の置き場のなさといった困難を抱える。これは人が物理的に集まる場でのみ発生する問題であり、アプリ等の画面越しの支援は、かえって二人を画面に向かわせ、場を弱める。\n\n'
'本作品は、初対面の二人のテーブルにいる第三者としてのホストロボットである。人の相手をするロボットではなく、人と人の「間」に入るロボットを作りたい。ロボットはテーブル中央を転がり、球体の上に磁石で張り付いた頭で二人の間を行き来する。近づくことで場を仕切り、二人の共通点をその場で差し込み、会話が途切れた瞬間に話題を供給する。二人が盛り上がっているときはテーブルの脇に下がり、顔の明かりを落とし、介入を控える。場を読むことと、物理であることによる増幅(体が近づき・向き直り、場に響く声で告げることで、通知ではなく共有される出来事になる)を設計の中心に置く。\n\n'
'設計条件は、静音・暖かく控えめな光・小声・テーブルに馴染む質感。機構・筐体・回路はできる限り自作する。対象は料理ではなく場であり、料理への干渉(配膳・お酌)は失敗の代償が大きく二人の所作も奪うため不採用(2026-11-24決定)。ロボットはテーブルの上の二人の間だけを転がり、テーブル縁への接近はToFセンサーで検知し減速停止する。働きかけるのはテーブルの面と場で、写真を撮る。'
)
end_y = write_lines(p1, 40, 142, 523, concept, 7.5, 'noto', font)
print('concept end y:', end_y, '(limit 273)')

overview = [
'転がりによる接近と退避(テーブルの上を近づく・離れるで、場への出入りを全身で示す)',
'磁気結合ヘッドによる向き直りと視線(球が転がっても頭が上に残り、顔で二人の間を行き来する)',
'顔と視線による第三者の存在感(表情、頷き、向き直り)',
'伝言の仲介(相手のほうを向いて小声で伝える)',
'LLMと判断用LLM Jevによる場読み、共通点の差し込み、話題供給(応答2秒以内を目標)',
'盛り上がったらテーブルの脇に下がって顔の明かりを落とす「引く」判断',
]
end_y, ov = bullets(p1, 40, 290, 523, overview, 9.0, 522)
print('overview end y:', end_y, '(limit 522)', 'OVERFLOW' if ov else '')

motion = ('動作設計(BB-8式ボディランゲージで感情を返す):\n'
'頭の向きの舵取り: クロス型駆動で旋回せず任意方向へ転がれるため顔の向きを保ったまま接近・退避できる。頭の回転はその場旋回で磁気結合が頭を連れ回して制御\n'
'動作プリミティブ: 頷く(前後の小揺れ)・否定(頭の左右振り)・喜び(小刻み往復+振動)・催促(相手へ乗り出し)・退避(ゆっくり後退+減光)\n'
'効果音: 言葉(TTS)の他に非言語の短い音(ピピッ系)で感情を即座に返す。既存スピーカーを使用\n'
'受動ヘッドは物理的に「伏せる」ことはできないため、顔液晶に伏せた表情を表示+減光で代替')
mend_y = write_lines(p1, 40, end_y + 6, 523, motion, 8.0, 'noto', font)
print('motion end y:', mend_y, '(limit 522)', 'OVERFLOW' if mend_y > 522 else '')

mech = [
'球体駆動(旗艦機構): BB-8式。直径12〜15cmの球内で直交2対の4輪(クロス型・オムニホイール)を内面に押し当てて駆動し、顔の向きを保ったまま任意方向へ転がる。低重心キールで直立を保つ。球殻は真球度確保のため既製品の分割式透明球(アクリル)を購入、内部ユニット・頭部筐体は3Dプリントで自作',
'駆動トルクの見積り: 球0.8kg・半径0.07mで I≈0.0016kg·m²、0.3m/sまで1秒の加速に必要なトルクはτ≈0.01N·m級。N20級ギアモーター(失速0.1N·m級)で転がり抵抗を入れても余裕十分。設計の山は磁石の保持とキールのバランス(実測で詰める)',
'磁気結合ヘッド: ネオジム磁石で頭を球面に張り付ける。加減速の傾きで外れない保持力と頭部の重量予算(100g級: 顔表示・カメラ・マイクを収める)が設計項目',
'落下防止: テーブル縁への接近はToFセンサーで検知し減速停止(本体側で独立動作)。充電は使用後に手動で行う',
'頭部構成(分割): 丸液晶ボード(Waveshare ESP32-S3-Touch-LCD-1.28)が顔表示・制御、XIAO ESP32S3 Senseはカメラ専用。アンプ・スピーカー・マイク・小型バッテリーを収める',
]
end_y, ov = bullets(p1, 40, 539, 523, mech, 7.4, 653)
print('mech end y:', end_y, '(limit 653)', 'OVERFLOW' if ov else '')

soft = [
'接近・退避制御: 顔検出とマイクの方向で相手のほうへ転がる。テーブルの脇に下がる動作も含む',
'LLMファシリテーター: 二人の状態(会話の流れ、沈黙、飲量)と食事の進行を管理し、発話と行動(近づく、向き直る、下がる)を決める。沈黙への対応は質問を投げるだけでなく、独り言や光のスポットなど圧をかけない割り方も含む。相槌のタイミングと、二人が両方笑ったときだけ体で笑いに同調する',
'Jevによる高速判断: 小さな判断(分類・選択・スコア)を段階的に組み合わせ、飲み物コーパス、質問コーパス、参加者メモリを実時間で参照。段数はコーパス実測に基づいて決める',
'共通点ハンター: プロフィールと会話から共通点を検出して差し込む',
'音声: キーワード検知に絞ったASRと、TTSによる小声の発話',
'プライバシー: 参加者メモリは同意前提・削除可能、保存範囲を明示',
]
end_y, ov = bullets(p1, 40, 671, 523, soft, 8.0, 836)
print('soft end y:', end_y, '(limit 836)', 'OVERFLOW' if ov else '')

# ---------- p2 ----------
p2.insert_image(pymupdf.Rect(45, 80, 547, 412), filename='png/system_diagram.png')

schedule = [
((429, 463), 'ラフスケッチ提出・計画相談会での面談(11/24)。機構の主役を配膳回転台→Kresling折り紙胴体→BB-8式(球体+磁気ヘッド)へ組み替え、専用ステージは廃止(12/4)。球の駆動トルクの見積り完了(N20級で十分)。部品選定(丸液晶は発注先検討中)'),
((463, 497), '球体駆動の試作を先行し、転がりと磁気ヘッドの保持を実測。縁検知(ToF)の実測。頭部の軽量化と無線接続の実装'),
((497, 531), '判断層(LLM+Jev)の接続とレイテンシ測定。場読みと共通点ハンターの実装'),
((531, 565), '話題供給・共通点ハンターの深化。質問コーパスの拡充と場読みの精度向上'),
((565, 600), '統合。模擬初対面での試行、介入タイミングと静音の調整'),
((600, 634), '最終調整。発表スライドと3分版デモの準備(1/18 発表会)'),
]
for (y0, y1), txt in schedule:
    end_y = write_lines(p2, 118, y0+2, 443, txt, 7.2, 'noto', font)
    print(f'schedule row {y0}: end {end_y:.0f} (limit {y1})', 'OVERFLOW' if end_y > y1 else '')

parts = [
('XIAO ESP32S3 Sense', '頭部(カメラ専用)', '1', '2,700円'),
('丸液晶1.28インチ', '頭部の顔表示・制御(ESP32-S3内蔵)', '1', '3,500円'),
('音声・頭部電源一式', 'アンプ・スピーカー(小型)・頭部用小型バッテリー', '1式', '1,800円'),
('球殻・内部機構一式', '球殻(分割式透明球・既製品購入)・オムニホイール・キール・N20ギアモーター×4', '1式', '7,200円'),
('センサー・磁石一式', '6軸IMU・ToFセンサー(縁検知)・ネオジム磁石・振動モーター', '1式', '2,300円'),
('18650＋電源部品', '球の電源', '1式', '3,500円'),
('筐体材料・小物一式', '構造と外観(プリント材料・仕上げ)', '1式', '2,000円'),
]
rows_y = [661, 679, 696, 713, 731, 748, 765, 783]
cols_x = [52, 137, 470, 505, 565]
fs = 6.5
for i, (name, func, qty, price) in enumerate(parts):
    y0, y1 = rows_y[i], rows_y[i+1]
    baseline = y0 + (y1-y0)/2 + fs/2 - 0.5
    for cx0, cx1, val in [(cols_x[0], cols_x[1], name), (cols_x[1], cols_x[2], func),
                          (cols_x[2], cols_x[3], qty), (cols_x[3], cols_x[4], price)]:
        w = cx1 - cx0 - 4
        line = wrap(val, w, fs)[0]
        if font.text_length(line, fs) > w:
            print(f'PARTS COL OVERFLOW row{i}: {val}')
        page_x = cx0 + 2
        p2.insert_text((page_x, baseline), line, fontsize=fs, fontname='noto', fontfile=REG)
        if len(wrap(val, w, fs)) > 1:
            print(f'PARTS ROW WRAP row{i}: {val} -> {wrap(val, w, fs)}')

p2.insert_text((52, 797), '合計 約23,000円',
               fontsize=7, fontname='noto', fontfile=REG)
p2.insert_text((52, 808), '※ 部品の詳細は添付の部品表(3枚目)参照',
               fontsize=7, fontname='noto', fontfile=REG)

# ---------- p3: 部品表(詳細) ----------
p3 = doc.new_page(width=595.32, height=841.92)
p3.insert_text((50, 60), '添付: 部品表(詳細)　―　学籍番号 03260259　石津敦貴　(AIDA)',
               fontsize=11, fontname='notob', fontfile=BOLD)

detail = [
('部品名', '機能', '個数', '予定金額'),
('XIAO ESP32S3 Sense', '頭部(カメラ専用)', '1', '2,700円'),
('丸液晶 1.28インチ\n(ESP32-S3-Touch-LCD-1.28)', '頭部の顔表示・制御(ESP32-S3内蔵)', '1', '3,500円'),
('アンプ・スピーカー(小型)', '頭部の音声', '1式', '1,000円'),
('頭部用小型バッテリー', '頭部電源', '1', '800円'),
('球殻(分割式透明球・アクリル既製品)', '球体ボディ', '1式', '2,000円'),
('N20ギアモーター', '球の内部駆動(クロス型4輪)', '4', '3,200円'),
('オムニホイール・キール', '球の内部機構', '1式', '2,000円'),
('6軸IMU', '球の姿勢・回転検知', '1', '500円'),
('ネオジム磁石', 'ヘッドの磁気結合', '1式', '500円'),
('ToFセンサー', 'テーブル縁の接近検知', '1', '1,000円'),
('振動モーター', '合図・表現', '1', '300円'),
('バッテリー(18650)＋電源部品', '球の電源', '1式', '3,500円'),
('筐体材料・小物', '構造と外観', '1式', '2,000円'),
('合計', '約23,000円', '', ''),
]
tx = [50, 230, 400, 450, 545]
ty0, rh = 80, 30
fs3 = 9
for ri, row in enumerate(detail):
    yy = ty0 + ri * rh
    p3.draw_line((tx[0], yy), (tx[4], yy))
    for ci, val in enumerate(row):
        if not val:
            continue
        w = tx[ci+1] - tx[ci] - 6
        lines = wrap(val, w, fs3)
        if len(lines) == 1:
            p3.insert_text((tx[ci]+3, yy + rh/2 + fs3/2 - 1.5), lines[0],
                           fontsize=fs3, fontname='noto', fontfile=REG)
        else:
            for li, ln in enumerate(lines[:2]):
                p3.insert_text((tx[ci]+3, yy + 6 + fs3 + li*fs3*1.32), ln,
                               fontsize=fs3, fontname='noto', fontfile=REG)
            if len(lines) > 2:
                print(f'P3 CELL OVERFLOW row{ri} col{ci}: {val}')
ty_end = ty0 + len(detail) * rh
p3.draw_line((tx[0], ty_end), (tx[4], ty_end))
for xv in tx:
    p3.draw_line((xv, ty0), (xv, ty_end))

notes = [
'※ 丸液晶ボードは発注先検討中(海外発注は12月上旬までに済ませる)。頭部は分割構成: 顔表示・制御は丸液晶ボード(Waveshare)側、',
'　XIAOはカメラ専用。',
]
for ni, note in enumerate(notes):
    p3.insert_text((50, ty_end + 26 + ni*13), note, fontsize=8.5, fontname='noto', fontfile=REG)

doc.subset_fonts(verbose=False)
doc.save(OUT, deflate=True, garbage=4)
print('saved', OUT)
