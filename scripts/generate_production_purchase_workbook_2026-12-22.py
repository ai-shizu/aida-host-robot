#!/usr/bin/env python3
"""Generate the 2026-12-22 AIDA production purchase-decision workbook."""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "aida-production-purchase-decision-2026-12-22.xlsx"
VALIDATION_JSON = ROOT / "docs" / "aida-production-purchase-decision-2026-12-22-validation.json"
ACCESS = "2026-12-23 00時台 JST"
ORDER_ASSUMPTION = "2026-12-23の当日締切までにクレジットカード等の即時決済で注文"

# supplier, item, model, category, design need, order qty, unit, unit price, stock, cutoff, ship estimate, arrival, risk, decision, url, evidence, checkout action, note
R = [
("Amazon","Seeed Studio XIAO ESP32S3 Sense（ヘッダ未実装）","113991115-FA","頭部制御","1個",1,"個",4980,"在庫あり","Amazon表示の配送便に依存","12/23速達便または12/24通常便","12/23〜12/24","中","発注","https://www.amazon.co.jp/dp/B0C69FFVHH","22時台ページ: ￥4,980、在庫あり、出荷元Amazon、販売元Leverage-。設計資料はこのASINをヘッダ未実装代替品として扱う","カートで12/24以前の便を選び、ピン付きB0DRNW6KMGでないことを確認","カメラ・PDMマイク内蔵。ヘッダ未実装の8.8mm stack前提。ピン付きは0.7mmのXIAO-LiPo隙間へ入るため買わない"),
("Amazon","XTAR PB2SL V2 18650対応USB-C充電器","PB2SL V2","電源","1台",1,"台",3528,"残り16点","Amazon表示の配送便に依存","12/24速達便または12/25通常便","12/24〜12/25","中","発注","https://www.amazon.co.jp/dp/B08TQVMXZH","22時台ページ: ￥3,528、残り16点、出荷元Amazon、販売元XTAR official JP","在庫数を再確認して注文","18650 2本の充電用"),
("Amazon","ZH1.5mm 6P - 2.54mmジャンパ変換ケーブル 300mm","CB-ZH1.5-P300","モーターハーネス","2本",2,"本",390,"在庫あり","出品者発送","12/25〜12/26","12/25〜12/26","中","発注","https://www.amazon.co.jp/CB-ZH1-5-P300/dp/B0H2RVB5Y3","22時台ページ: ￥390、在庫あり、配送料￥260、出荷元/販売元もえちゃん堂","表記価格は1本なので数量2をカートへ入れる","MG12モーターZHコネクタ変換。UL1007/28AWG表示"),
("楽天/ユタカパワーバッテリー","KEEPPOWER P1832J 18650 3200mAh 保護回路付き 2本組","P1832J","本体電池","2本",1,"2本組",2780,"在庫あり","平日15時即日発送。12/22夜は12/23受付","12/23出荷見込み","12/24〜12/25","低","発注","https://item.rakuten.co.jp/yutaka-battery/18650_p1832j_3200mah_2/","商品ページ: ￥2,780、送料無料、全長69mm、Max6.2A、平日15時まで即日発送","数量1（2本組）であることを確認","日本製セル、保護回路付き。未充電で届く"),
("マルツ在庫便","Hitec HS-5065MG デジタルミニサーボ","HS-5065MG","首ヨーサーボ","1個",1,"個",8745,"即納4個（12/23 00:34）","平日16時即日。12/23 16時まで当日受付。12/31〜1/3休業","12/23出荷予定","12/24〜12/26","高","発注","https://www.marutsu.co.jp/pc/i/2330054/","マルツ: 税込￥8,745、即納在庫4個、出荷予定12/23","在庫便として取寄品と分けて注文","在庫が4個だけ。最優先"),
("マルツ在庫便","タカチ PCB32-73 ガラスエポキシユニバーサル基板 32×73mm","PCB32-73","電源キャリア基材","2枚",2,"枚",154,"即納30枚（12/22 04:26）","平日16時即日。12/23 16時まで当日受付。12/31〜1/3休業","12/23出荷見込み","12/24〜12/26","低","発注","https://www.marutsu.co.jp/pc/i/3658042/","マルツ: 税込￥154、即納30枚、16時まで即日","2枚","現行2分割キャリア用"),
("マルツ取寄便","Keystone 1047 18650×2 solder-lugホルダー","1047","電池保持","1個",1,"個",2266,"DigiKey在庫394個・営業所在庫なし（12/23 00:34）","マルツオンライン12/31〜1/3休業。取寄手配は1/4から順次","5営業日程度。年末休業前に間に合うかは未確認","未確認。年末混雑なら1月上旬","高","発注","https://www.marutsu.co.jp/pc/i/10245736/","マルツ: 税込￥2,266、DigiKey在庫394個、5営業日程度、営業所在庫なし","必ず在庫便とは別注文または分割配送にする","solder-lug向きと直列配線は実機確認。1月ズレ込みに備えて最優先で手配"),
("マルツ在庫便","AMASS XT30U-F","XT30U-F","電池コネクタ","1個",1,"個",130,"即納1,743個（12/22 11:03）","平日16時即日。12/23 16時まで当日受付。12/31〜1/3休業","12/23出荷見込み","12/24〜12/26","低","発注","https://www.marutsu.co.jp/pc/i/1359455/","マルツ: 税込￥130、即納1,743個","在庫便に入れる","雌雄割付は未確定。嵌合確認が必要"),
("マルツ在庫便","AMASS XT30U-M","XT30U-M","電池コネクタ","1個",1,"個",130,"即納920個（12/20 17:58）","平日16時即日。12/23 16時まで当日受付。12/31〜1/3休業","12/23出荷見込み","12/24〜12/26","低","発注","https://www.marutsu.co.jp/pc/i/1359456/","マルツ: 税込￥130、即納920個","在庫便に入れる","XT30U-Fと1個ずつ"),
("マルツ在庫便","DATA POWER DTP502035(PHR) 3.7V 300mAh LiPo","DTP502035(PHR)","頭部電池","1個",1,"個",1087,"即納98個（12/22 14:50）","平日16時即日。12/23 16時まで当日受付。12/31〜1/3休業","12/23出荷見込み","12/24〜12/26","低","発注","https://www.marutsu.co.jp/pc/i/1559500/","マルツ: 税込￥1,087、即納98個、PHR-2、37×20×5.6mm","在庫便に入れる","千石より単価は安く即納数が明示される"),
("マルツ取寄便","SparkFun MAX98357A I2S Audio Breakout","SFE-DEV-14809","音声アンプ","1個",1,"個",1691,"DigiKey在庫275個・営業所在庫なし（12/23 00:34）","マルツオンライン12/31〜1/3休業。取寄手配は1/4から順次","5営業日程度。年末休業を挟むため確約なし","未確認。1月上旬の可能性","高","発注","https://www.marutsu.co.jp/pc/i/49285590/","マルツDigiKey: 税抜￥1,537.81（ページ税込表示￥1,691.59）、DigiKey在庫275個、5営業日程度、営業所在庫なし。マルツ消費税規則では1個注文の税込見込み￥1,691","Keystone 1047と同じ取寄便へ入れ、在庫便とは分ける","DigiKey品番1568-14809-NDはSparkFun DEV-14809と同一。千石・スイッチ・共立は欠品、マルツ通常品SFE-DEV-14809は納期問合せ。モノタロウより安く、在庫数が明示される"),
("秋月電子","MG12A06E-060310-50 エンコーダ付きギアモーター 6V 50:1","MG12A06E-060310-50","駆動モーター","2個",2,"個",2300,"通販購入可能数508個","公式Xでは12/30〜1/3休業。12/23注文の通販出荷締切は未確認","出荷日未確認。12/29までの処理も保証なし","未確認。遅れると1/4以降","高","発注","https://akizukidenshi.com/catalog/g/g130984/","秋月: ￥2,300、通販購入可能数508個","12/23早朝に注文し、発送完了メールを確認","駆動2個とも必須。在庫数は十分だが出荷締切は未確認"),
("秋月電子","ロープロファイルピンヘッダー 1×40 8.5mm","2211S-40G-85","ESP32固定ヘッダ","2本",2,"個",40,"通販購入可能数98,384個","公式Xでは12/30〜1/3休業。12/23注文の通販出荷締切は未確認","出荷日未確認。12/29までの処理も保証なし","未確認。遅れると1/4以降","低","発注","https://akizukidenshi.com/catalog/g/g102899/","秋月: ￥40、通販購入可能数98,384個","2本","Waveshare N16R8両側22ピン用。D30/DRV用の通常ヘッダとは分ける"),
("秋月電子","カーボン抵抗 1/4W100kΩ","CF25J100KB","分圧","1袋",1,"袋",200,"在庫あり","公式Xでは12/30〜1/3休業。12/23注文の通販出荷締切は未確認","出荷日未確認。12/29までの処理も保証なし","未確認。遅れると1/4以降","低","発注","https://akizukidenshi.com/catalog/g/g125104","秋月: ￥200、在庫あり","1袋","電池電圧分圧"),
("秋月電子","カーボン抵抗 1/4W33kΩ","CF25J33KB","分圧","1袋",1,"袋",200,"在庫あり","公式Xでは12/30〜1/3休業。12/23注文の通販出荷締切は未確認","出荷日未確認。12/29までの処理も保証なし","未確認。遅れると1/4以降","低","発注","https://akizukidenshi.com/catalog/g/g125333","秋月: ￥200、在庫あり","1袋","電池電圧分圧"),
("秋月電子","カーボン抵抗 1/4W10kΩ","CF25J10KB","信号/調整","1袋",1,"袋",100,"在庫あり","公式Xでは12/30〜1/3休業。12/23注文の通販出荷締切は未確認","出荷日未確認。12/29までの処理も保証なし","未確認。遅れると1/4以降","低","発注","https://akizukidenshi.com/catalog/g/g125103","秋月: ￥100、在庫あり","1袋","100k/33k/10k/220Ωは元表どおり"),
("秋月電子","カーボン抵抗 1/4W220Ω","CF25J220RB","サーボ信号直列","1袋",1,"袋",200,"在庫あり","公式Xでは12/30〜1/3休業。12/23注文の通販出荷締切は未確認","出荷日未確認。12/29までの処理も保証なし","未確認。遅れると1/4以降","低","発注","https://akizukidenshi.com/catalog/g/g125221","秋月: ￥200、在庫あり","1袋","GPIO12-PWM直列"),
("秋月電子","積層セラミックコンデンサー 0.1μF50V X7R 2.54mmピッチ","0.1μF50V","デカップリング","1個",1,"個",10,"通販購入可能数17,939個","公式Xでは12/30〜1/3休業。12/23注文の通販出荷締切は未確認","出荷日未確認。12/29までの処理も保証なし","未確認。遅れると1/4以降","低","発注","https://akizukidenshi.com/catalog/g/g112670","秋月: ￥10、通販購入可能数17,939個","1個","ADCノイズ低減に1個使う"),
("秋月電子","ピンヘッダー 1×40","40P","一般接続","1個",1,"個",35,"通販購入可能数8,000個","公式Xでは12/30〜1/3休業。12/23注文の通販出荷締切は未確認","出荷日未確認。12/29までの処理も保証なし","未確認。遅れると1/4以降","低","発注","https://akizukidenshi.com/catalog/g/g100167","秋月: ￥35、通販購入可能数8,000個","1個","Pololuモジュール用。ESP32固定用低背ヘッダとは別"),
("秋月電子","熱収縮チューブ スミチューブC 黒 Φ3×0.2×1m","Φ3×0.2×1m","接続絶縁","1本",1,"本",60,"在庫あり","公式Xでは12/30〜1/3休業。12/23注文の通販出荷締切は未確認","出荷日未確認。12/29までの処理も保証なし","未確認。遅れると1/4以降","低","発注","https://akizukidenshi.com/catalog/g/g106789","秋月: ￥60、在庫あり","1本","サーボ/電源splice絶縁"),
("オヤイデ","UL1007 AWG18 切売り 赤・黒","UL1007 AWG18","主電源線","赤1m+黒1m",2,"m",143,"在庫あり","15時締切。12/23 15時まで当日受付。年内最終12/26、12/27〜1/4休業","12/23出荷見込み","12/24〜12/25","低","発注","https://shop.oyaide.com/products-ul1007-awg18-cut.html","オヤイデ: ￥143/m、在庫あり、本州送料880円","赤1m・黒1m","XT30/主電源。ヒューズ配線には未確定部分あり"),
("オヤイデ","UL1007 AWG20 切売り 赤・黒","UL1007 AWG20","モーター/配電","赤1m+黒1m",2,"m",99,"在庫あり","15時締切。12/23 15時まで当日受付。年内最終12/26、12/27〜1/4休業","12/23出荷見込み","12/24〜12/25","低","発注","https://shop.oyaide.com/products-ul1007-awg20-cut.html","オヤイデ: ￥99/m、在庫あり","赤1m・黒1m","設計表どおり"),
("オヤイデ","UL1007 AWG22 切売り 赤・黒","UL1007 AWG22","小電力/信号","赤1m+黒1m",2,"m",66,"在庫あり","15時締切。12/23 15時まで当日受付。年内最終12/26、12/27〜1/4休業","12/23出荷見込み","12/24〜12/25","低","発注","https://shop.oyaide.com/products-ul1007-awg22-cut.html","オヤイデ: ￥66/m、在庫あり","赤1m・黒1m","設計表どおり"),
("オヤイデ","UL1007 AWG24 切売り 赤・黒・黄・緑・白・青","UL1007 AWG24","サーボ/信号","6色各1m",6,"m",55,"在庫あり","15時締切。12/23 15時まで当日受付。年内最終12/26、12/27〜1/4休業","12/23出荷見込み","12/24〜12/25","低","発注","https://shop.oyaide.com/products-ul1007-awg24-cut.html","オヤイデ: ￥55/m、在庫あり","6色各1m","5V/6Vレールと信号色分け"),
("スイッチサイエンス","Pololu DRV8833 Dual Motor Driver Carrier","DRV8833 carrier","モータードライバ","1個",1,"個",1999,"在庫数18","営業日14時当日発送。12/22夜は12/23受付。年末最終12/29 12時入金、12/30〜1/3休業","12/23出荷見込み","12/24〜12/25","低","発注","https://www.switch-science.com/products/1636","スイッチサイエンス: ￥1,999、在庫18、当日発送表示","注文","1個のみ"),
("スイッチサイエンス","Pololu VL53L4CD Time-of-Flight距離センサー","VL53L4CD carrier","距離センサー","3個",3,"個",3058,"在庫数44","営業日14時当日発送。12/23 14時まで当日受付。年末最終12/29 12時入金、12/30〜1/3休業","12/23出荷見込み","12/24〜12/25","低","発注","https://www.switch-science.com/products/9913","スイッチサイエンス: ￥3,058、在庫44","3個","テーブル縁検知に3個必要。XSHUTでI2Cアドレスを振り分ける。アクリル透過は実機確認"),
("スイッチサイエンス","Pololu Wheel 32×7mm Pair White","32×7mm pair","駆動輪","2輪",1,"ペア",812,"在庫数11","営業日14時当日発送。12/22夜は12/23受付。年末最終12/29 12時入金、12/30〜1/3休業","12/23出荷見込み","12/24〜12/25","中","発注","https://www.switch-science.com/products/1786","スイッチサイエンス: ￥812、在庫11","1ペア","タイヤ圧縮と実径は実測"),
("千石電商","Waveshare ESP32-S3-DEV-KIT-N16R8（without header）","SKU 28409","本体制御","1個",1,"個",2500,"在庫拠点表示あり","通販当日受付13時。祝日・年末年始除く。通販の年末休業日は未確認","12/23 13時まで当日受付。在庫は注文後確認","未確認。12/24以降","中","発注","https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-6L6R","千石: ￥2,500、ピンソケット別売のwithout header、13時受付案内","欠品表示がないことをカートで確認","without headerがピン数根拠と一致"),
("千石電商","Adafruit JST-PH 2-Pin SMT Right Angle Breakout Board","Adafruit 1862","頭部電池接続","1個",1,"個",300,"欠品表示なし","通販当日受付13時。祝日・年末年始除く。通販の年末休業日は未確認","12/23 13時まで当日受付。在庫は注文後確認","未確認。12/24以降","中","発注","https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-4WYT","千石: ￥300、13時受付案内","欠品表示がないことをカートで確認","JST-PH嵌合は実機確認"),
("Strawberry Linux","ICM-42688-P 6軸センサーモジュール","ICM-42688-P","IMU","1個",1,"個",1320,"注文フォーム表示","12/31〜1/4休業","12/23〜12/30営業日出荷見込み","12/24〜12/31","中","発注","https://strawberry-linux.com/catalog/items?code=42688","公式: 1,320円、送料715円、12/31〜1/4休業","注文フォームで在庫/納期回答を確認","少量在庫は注文後確認になる"),
("共立在庫便","Adafruit Micro Lipo - USB LiIon/LiPoly charger v1","ID:1304","頭部充電","1個",1,"個",2178,"在庫数5","15時締切。12/23 15時まで当日受付。休業カレンダーは12/30〜1/3","12/23受付","12/24〜12/27","高","発注","https://eleshop.jp/shop/g/gE38111/","共立: ￥2,178、在庫数5、ID:1304 v1、年末年始休業","在庫5なので優先注文","100mA既定。500mAジャンパはショートしない"),
("共立店舗取扱便","28mm角メタルコーンスピーカー 8Ω 2W","LF-K2828B112A","スピーカー","1個",1,"個",484,"店舗取扱品・納期最短2〜3日","15時締切。12/23 15時まで当日受付。休業カレンダーは12/30〜1/3","在庫があれば12/25〜12/26出荷見込み","12/26〜12/28","高","発注","https://eleshop.jp/shop/g/gG9H12C/","共立: ￥484、店舗取扱品、納期最短2〜3日、在庫数は問合せ","発注。Micro Lipoとは別注文にし、注文後の納期メールで年内入荷を確認","国内の同一型番は他に確認できず。欠品なら実機音響確認が遅れる"),
("アクリ屋","アクリルドーム 外径150mm・厚さ2.5mm・フランジなし","OAD150","球殻","半球2個",2,"個",2807,"受注品","正式注文後","12/25〜12/28発送予定","12/26〜12/30","高","発注","https://www.acry-ya.com/products/detail/126/","商品ページJS: 基礎税抜2933円、数量2で割引率0.87、丸め後の税込単価2807円/2個合計5614円、150mm厚2.5mm約103g、12/25〜12/28発送予定、送料900円税別","外径150・厚2.5・フランジなし・数量2を選び、合計5614円になることを確認","無孔で初版音響確認。後からB-301穴加工は可能"),
("モノタロウ","NBK SSHS 六角穴付き極低頭ボルト M2×8 10個","SSHS-M2-8","電源キャリア/低頭ねじ","8本使用",1,"10個パック",1055,"当日出荷","年内最終出荷12/28。当日出荷品17時まで、一部15時。12/29〜1/3受付分は1/4出荷","12/23〜12/24出荷見込み","12/24〜12/26","低","発注","https://www.monotaro.com/p/4927/7812/","モノタロウ: ￥1,055、当日出荷、頭部径4mm・高さ1.1mm","1パック","SUNCO CSHELHと呼び・頭部径・頭部高さが同じ。10個入りは最小即納単位で、2個は設計予備ではない"),
("モノタロウ","NTN 6800ZZ 深溝玉軸受 10×19×5mm","6800ZZ","マスト軸受","2個",2,"個",648,"当日出荷","年内最終出荷12/28。当日出荷品17時まで、一部15時。12/29〜1/3受付分は1/4出荷","12/23〜12/24出荷見込み","12/24〜12/26","低","発注","https://www.monotaro.com/p/0032/9831/","モノタロウ: ￥648、当日出荷","2個","上下2個"),
("モノタロウ","M2×10 (+)ナベ頭小ねじ ステンレス 4本パック","M2×10","機構ねじ","4本",1,"4本パック",98,"当日出荷","年内最終出荷12/28。当日出荷品17時まで、一部15時。12/29〜1/3受付分は1/4出荷","12/23〜12/24出荷見込み","12/24〜12/26","低","発注","https://www.monotaro.com/p/1460/3411/","モノタロウ: ￥98、当日出荷","1パック","必要4本と一致"),
("モノタロウ","M2 六角ナット UNT-02 50個","UNT-02","機構ナット","M2ナット",1,"50個パック",1428,"当日出荷","年内最終出荷12/28。当日出荷品17時まで、一部15時。12/29〜1/3受付分は1/4出荷","12/23〜12/24出荷見込み","12/24〜12/26","低","発注","https://www.monotaro.com/p/1148/5784/","モノタロウ: ￥1,428、当日出荷","1パック","50個は最小販売単位"),
("モノタロウ","M3×16 SUS304 (+)ナベ小ねじ 6本パック","M3×16","マスト横ピン","1本使用",1,"6本パック",172,"翌々日出荷","年内最終出荷12/28。当日出荷品17時まで、一部15時。12/29〜1/3受付分は1/4出荷","12/24〜12/25出荷見込み","12/25〜12/28","中","発注","https://www.monotaro.com/p/7977/0287/","モノタロウ: ￥172、翌々日出荷、頭部径5.5mm・高さ2mm","1パック","1本使用。6個入りは最小即納単位"),
("モノタロウ","平行ピン B種h7 S45C 3×18mm 17本パック","3×18mm","カップラー剪断ピン","1本使用",1,"17本パック",593,"当日出荷","年内最終出荷12/28。当日出荷品17時まで、一部15時。12/29〜1/3受付分は1/4出荷","12/23〜12/24出荷見込み","12/24〜12/26","低","発注","https://www.monotaro.com/p/4215/3081/","モノタロウ: ￥593、当日出荷","1パック","1本使用。17本入りは最小販売単位"),
("モノタロウ","M2×6 (+)ナベタッピンねじ 2種溝なしB-0形 ステンレス 50本パック","M2×6タッピン","頭部シェルねじ","頭部外殻ねじ",1,"50本パック",593,"出荷表示を確認","年内最終出荷12/28。当日出荷品17時まで、一部15時。12/29〜1/3受付分は1/4出荷","12/23〜12/25出荷見込み","12/24〜12/28","中","発注","https://www.monotaro.com/p/4172/5196/","モノタロウ: ￥593。12/22静的確認では出荷日表示未取得","カートで年内出荷を確認","CAD下穴φ1.6mm"),
("モノタロウ","M3 六角ナット Y812-0003 50個入り","Y812-0003","機構ナット","M3ナット",1,"50個パック",318,"当日出荷","年内最終出荷12/28。当日出荷品17時まで、一部15時。12/29〜1/3受付分は1/4出荷","12/23〜12/24出荷見込み","12/24〜12/26","低","発注","https://www.monotaro.com/p/2529/0477/","モノタロウ: ￥318、当日出荷","1パック","M3×10とM3×16の受け側"),
("モノタロウ","セメダイン ハイスーパー5 CA-187","CA-187","接着剤","1本",1,"本",439,"当日出荷","年内最終出荷12/28。当日出荷品17時まで、一部15時。12/29〜1/3受付分は1/4出荷","12/23〜12/24出荷見込み","12/24〜12/26","低","発注","https://www.monotaro.com/p/3491/8642/","モノタロウ: ￥439、当日出荷","1本","磁石/樹脂固定候補。実接着強度は実機確認"),
("モノタロウ","泰豊トレーディング 鉛板 0.8×50×300mm","9545","バラスト","1枚",1,"枚",1538,"当日出荷","年内最終出荷12/28。当日出荷品17時まで、一部15時。12/29〜1/3受付分は1/4出荷","12/23〜12/24出荷見込み","12/24〜12/26","低","発注","https://www.monotaro.com/p/6953/3529/","モノタロウ: ￥1,538、0.8×50×300mm、当日出荷","1枚","ねじナビは在庫数非公開のため即納表示のあるモノタロウへ切替"),
("モノタロウ","エスコ M3×10mm 皿頭小ねじ ステンレス 25本","EA949NB-310","フレームねじ","4本使用",1,"25本パック",275,"当日出荷","年内最終出荷12/28。当日出荷品17時まで、一部15時。12/29〜1/3受付分は1/4出荷","12/23〜12/24出荷見込み","12/24〜12/26","低","発注","https://www.monotaro.com/g/02450457/","モノタロウ: ￥275、当日出荷、M3×10皿頭ステンレス25本","1パック","元の4本パックは12/25頃順次出荷。4本使用で、25本は即納最小単位。予備目的の2袋目は入れない"),
("モノタロウ","TRUSCO マジックバンド MKT-1015-BK 10mm×1.5m","MKT-1015-BK","電池/線固定","1巻",1,"巻",417,"在庫あり・当日出荷","年内最終出荷12/28。当日出荷品17時まで、一部15時。12/29〜1/3受付分は1/4出荷","12/23〜12/24出荷見込み","12/24〜12/26","低","発注","https://www.monotaro.com/p/3955/1556/","モノタロウ: ￥417、在庫あり、当日出荷","1巻","ヨドバシは在庫残少のため同一型番をモノタロウへ集約"),
("ヨドバシ","X-raypad Jade Speed Mouse Skates Universal 0.8mm PTFE Dots 40個","xr-mouse-skates-jade-uni-dots-08","PTFE滑走パッド","必要数を切出/貼付",1,"40個パック",1080,"在庫残少","ヨドバシ即時配送表示","即日〜12/23出荷","12/22〜12/24","中","発注","https://www.yodobashi.com/product/100000001009458331/","ヨドバシ: ￥1,080、在庫残少、無料配送、φ6.5mm Pure PTFE 40個","在庫が残っている間に注文","ふもっふは￥980+送料￥880。ヨドバシは速く総額も低い"),
("RobotShop在庫便","Pololu 5V降圧レギュレータ D30V30F5 連続3.4A","D30V30F5 / POLOLU-4892","5V電源","1個",1,"個",5441,"残り2個のみ","翌営業日発送。12/23注文は12/24見込み","12/24発送見込み","12/25〜12/27","最高","発注","https://jp.robotshop.com/products/pololu-5v-step-down-voltage-regulator-d30v30f5-34a-continuous-output","RobotShop: ￥5,441、残り2個のみ、日本倉庫、翌営業日発送","D24V22F6とは別注文にし、在庫品の出荷を止めない","現行5V+6V案の論理5V用。dual-D30案は採用しない"),
("RobotShop取寄便","Pololu 6V降圧レギュレータ D24V22F6 2.5A","D24V22F6 / POLOLU-2859","サーボ6V電源","1個",1,"個",3924,"オンデマンド。日本倉庫通常在庫なし","入荷予定日は商品ページ/注文確認で明示。供給元発注頻度に依存","未確認","未確認。1月以降の可能性","高","発注","https://jp.robotshop.com/products/pololu-6v-25a-step-down-voltage-regulator-d24v22f6","RobotShop: ￥3,924、オンデマンド、通常は在庫なし、不良品以外は返品不可","D30V30F5とは必ず別注文にする。入荷予定日を保存","現行5V+6V案のサーボ電源。TME海外在庫・Pololu直販は代替として二重計上しない"),
("サンギョウサプライ","ネオジム磁石 φ15×3mm（等級未表記）","neo-d15X3","頭部磁石","4個",4,"個",206,"注文受付表示","営業日16時当日発送。年内最終12/25 16時、12/26〜1/3休業","12/23出荷見込み","12/24〜12/26","中","発注","https://www.e-sangyo.jp/neo/r/item/neo-d15X3.html","サンギョウサプライ: 3〜4個単価206円、国内発送のみ、16時以降は翌営業日、表面磁束229mT、φ15±0.1×3±0.1","4個。合計824円と送料区分をカートで確認","マグテック・マグファイン欠品の代替。等級は未表記だが寸法と表面磁束が設計磁石に近い"),
("マリンテック直販","マリンテック ILF-18-5A 平型ヒューズホルダー 5A付き","ILF-18-5A","ヒューズ","1式",1,"式",770,"カート追加可能。在庫数非公開","在庫切れ時は遅延案内。銀行振込は入金確認後2日前後","2日前後出荷表示","12/25〜12/28","高","発注","https://marintec.jp/products/fuses-and-fuse-holders-003","マリンテック直販: 770円、AWG18・0.75sq、全長300mm、5A、最大7.5A、防水型","ケーブルサイズAWG18・ヒューズ容量5Aを選択","現行8×35×11mm空間への適合は未証明。到着後に本体寸法を測り、入らなければ印刷前にヒューズ/XT30配置を変更する"),
]

SHIPPING = {
"Amazon": (260,"ZHケーブル出品者配送料。他3品は無料配送表示"),
"楽天/ユタカパワーバッテリー": (0,"送料無料表示"),
"マルツ在庫便": (0,"税別3,000円以上のため宅急便無料。必ず取寄便と分ける"),
"マルツ取寄便": (0,"Keystone 1047とMAX98357Aの税別合計が3,000円以上のため宅急便無料見込み。必ず在庫便と分ける"),
"秋月電子": (550,"佐川急便550円見込み。税込11,000円未満"),
"オヤイデ": (880,"本州880円。税込9,900円未満"),
"スイッチサイエンス": (0,"VL53L4CDを3個へ修正したため商品代金8,000円以上。宅急便送料は店側負担"),
"千石電商": (660,"全国一律660円目安。チェックアウトで確認"),
"Strawberry Linux": (1100,"全国一律送料715円+即時発送向け代引手数料385円。銀行振込なら手数料なしだが入金確認後発送"),
"共立在庫便": (550,"本州宅配550円。7,500円未満。Micro Lipoを店舗取扱品から分離"),
"共立店舗取扱便": (550,"本州宅配550円。7,500円未満。スピーカー納期でMicro Lipoを遅らせないため分離"),
"アクリ屋": (990,"梱包送料900円税別。1万円税別未満"),
"モノタロウ": (0,"注文合計が税別3,500円以上のため通常送料無料"),
"ヨドバシ": (0,"無料配送表示"),
"RobotShop在庫便": (550,"税別10,000円未満のため全国一律500円税別。D30V30F5 1個だけの即納注文"),
"RobotShop取寄便": (550,"税別10,000円未満のため全国一律500円税別。D24V22F6オンデマンドを別注文にするため送料は2回計上"),
"サンギョウサプライ": (515,"現在の送料一覧では東京・関東515円。3,240円未満"),
"マリンテック直販": (1650,"関東1,650円。商品合計10,000円未満"),
}

HOLDS = [
("不採用","モノタロウ経由 ILF-18-5A 平型ヒューズホルダー5A付き","ILF-18-5A","ヒューズ",824,"https://www.monotaro.com/p/6239/1808/","入荷遅れで1月12日までを目安に順次出荷。実測と配置設計を早めるため直販を選ぶ","マリンテック直販品を使う"),
("不採用","Pololu D30V30F5の2個目","D30V30F5","dual-D30サーボ5V",5441,"https://jp.robotshop.com/products/pololu-5v-step-down-voltage-regulator-d30v30f5-34a-continuous-output","ユーザー指示で現行5V+6V案へ戻す。dual-D30検証案は採用しない","発注しない。HS-5065MGは6Vで実機確認する"),
("不採用","Waveshare ESP32-S3-Touch-LCD-1.28","ESP32-S3-Touch-LCD-1.28","頭部表示",8255,"https://www.amazon.co.jp/waveshare/dp/B0CM68M8LR","BB-8外観へ寄せるユーザー指示で頭部ディスプレイを削除。顔表示・頭部IMU・内蔵電圧ADCも失われる","PR #76の平滑シェル頭部CADを使い、カメラ配置、XIAO単独ESP-NOW、頭部重量と電池監視を実機確認する"),
("不採用","Molex PicoBlade 1.25mmピッチ 2ピンコネクタ付きハーネス","PicoBlade 2pin","Waveshare電池ハーネス",275,"https://www.switch-science.com/products/3881","Waveshare削除に伴いMX1.25入力が不要。XIAOはJST-PH breakoutからBATパッドへ直接配線する","頭部電源ハーネス図をXIAO単独構成へ更新する"),
("不採用","Pololu D24V22F5 5V 2.5A降圧レギュレータ","D24V22F5","参考5V",4415,"https://jp.robotshop.com/products/pololu-5v-25a-step-down-voltage-regulator-d24v22f5","既に廃番/参考扱い。D30V30F5が電流能力と保護機能で上位","発注しない"),
("不採用","マグテック ネオジム磁石 N35 φ15×3mm","MNT0578","頭部磁石",110,"https://www.magtec.co.jp/shop/products/detail/12754","12/22時点で在庫なし。入荷時期は問合せ","サンギョウサプライ品を使い、寸法と磁力を実測する"),
("条件付き代替候補","マグファイン ネオジム磁石 N35 φ15×3mm","ND0037","頭部磁石",121,"https://www.magfine.com/products/detail/4671","直販サイトは12/23 00時台にメンテナンス中で注文できない。一覧情報ではN35・表面磁束214.4mT・在庫3,002個だが、注文経路が使えない。ミスミは30個入り税込7,971円・5日目で1台4個要件に不適","今夜はサンギョウ品を使う。マグファインの注文画面が復旧したら、寸法公差と入荷日を再確認して切替を検討"),
("不採用","ミスミ SUNCO 極薄NSローヘッド M2×8","CSHELH-SUS-M2-8","低頭ねじ",284,"https://jp.misumi-ec.com/vona2/detail/221303783818/?HissuCode=CSHELH-SUS-M2-8","8個で￥2,272、3,000円税別未満のため送料も必要。同寸法のNBK SSHS-M2-8がモノタロウ即納","NBK品の頭部径4mm・高さ1.1mmを実測する"),
("不採用","ねじナビ 鉛板 0.8×50×300mm","鉛板0.8mm","バラスト",988,"https://neji-navi.com/products/list?category_id=230701","価格は低いが在庫数非公開。モノタロウは当日出荷表示","モノタロウ品を使う"),
("不採用","OHSATO M3×10皿頭小ねじ 4本パック","M3×10 4本","フレームねじ",98,"https://www.monotaro.com/p/1460/2711/","12/25頃順次出荷表示。元表の2袋目は予備であり除外条件に抵触","エスコ25本即納品1パックへ切替。4本だけ使う"),
("不採用","ふもっふのおみせ X-raypad Jade PTFE Dots","xr-mouse-skates-jade-uni-dots-08","PTFE",980,"https://www.fumoshop.com/products/x-raypad-mouse-skates-jade-uni-dots-08","在庫ありだが送料880円。ヨドバシ同一品が無料配送で速い","ヨドバシ品を使う"),
("不採用","千石 DTP502035(PHR) 3.7V 300mAh LiPo","DTP502035(PHR)","頭部電池",1210,"https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-5GHG","マルツが同型番を安く即納数付きで販売","マルツ品を使う"),
("不採用","千石 MAX98357A I2Sオーディオモジュール","SFE-DEV-14809","音声アンプ",1400,"https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-5BNZ","12/23 00時台も欠品中","マルツDigiKey取寄品を使う"),
("不採用","マルツ通常品 MAX98357A I2Sオーディオモジュール","SFE-DEV-14809","音声アンプ",1628,"https://www.marutsu.co.jp/pc/i/3622062/","国内営業所に在庫がなくメーカー取寄。納期は問合せで、DigiKey在庫275個・5営業日表示のマルツDigiKey品より不確実","マルツDigiKey取寄品を使う"),
("不採用","モノタロウ MAX98357A I2Sオーディオモジュール","SFE-DEV-14809","音声アンプ",2308,"https://www.monotaro.com/g/08654677/","5日以内出荷表示だが返品不可で税込2,308円。マルツDigiKey品は同一メーカー品でDigiKey在庫275個・5営業日程度・1個税込見込み1,691円","マルツDigiKey取寄品を使う"),

("不採用","Seeed XIAO ESP32S3 Sense ピンヘッダ実装済み","B0DRNW6KMG","頭部制御",5980,"https://www.amazon.co.jp/dp/B0DRNW6KMG","ピンが0.7mmのXIAO-LiPo隙間へ入り、現行頭部にそのまま使えない","ヘッダ未実装のB0C69FFVHHを使う"),
("不採用","tesa カプトンテープ 51408 12mm×33m 厚0.07mm","51408","dual-D30配線固定",7258,"https://www.monotaro.com/","dual-D30検証案を採用しないため不要。現行5V+6V案の配線固定は別途実装する","発注しない"),
]

VERIFIED = [
("電源キャリア幾何","現行5V+6Vの非共締め4点固定案で、印刷部品/参照部品180組、参照部品同士628組、印刷部品同士10組の干渉failureは0。タイヤ実包絡との最小隙間2.12mm","計算/機械検証で確認","PR #68は未マージ。印刷公差・実ピン尾部・半田は実機確認"),
("端子・ねじ","端子パッド-ねじ頭の最小縁隙間2.18mm、ピンヘッダ樹脂-ねじ頭1.81mm","計算/機械検証で確認","実ピン長・はんだ・個体差は未測定"),
("基板端部","端子穴FR4リガメント公称2.06mm/切断誤差後1.56mm、端子銅箔の切断端余白公称1.66mm/誤差後1.16mm","計算で確認","落下・振動・疲労・実切断品質を含む強度証明ではない"),
("配線包絡","D30配線は+z、D24配線は-z。D24の10mm余裕はx=9.5〜21mm・はんだ面から外側2mm以内またはキャリア側へ寄せた扁平束に限定","CAD製作図で確認","実線径、束径、球殻実内径、真球度、接着段差は実測"),
("電源レール","D30V30F5を論理5V、D24V22F6をサーボ6Vへ使う現行電源ツリー。EN/PGは未接続で回路として成立","回路確認で確認","D30とD24はピン順が違う。実装経路・はんだ・固定は未完了"),
("サーボ6V電源","D24V22F6は6V出力、連続2.5A級、逆電圧保護付き。HS-5065MGの6V動作は製造元仕様の通常範囲","販売元/製造元仕様で確認","実負荷電圧、始動電圧、トルク、発熱、供給到着日は実測/調達確認"),
("電装設計検証","validate_electrical_design.py PASS。購入合計、必須/禁止部品、ピン24件、motor_avg=6.30V、adc_max=2.08V、機械根拠文、図参照、年末分類、元発注表を検査","機械検証で確認","ファームウェアGPIO15と設計GPIO12の不一致は未解決"),
("ESP32キャリア","validate_electrical_design.pyでmargins=7.33/1.57mm、screw_clearance=1.44mm、installed_wheel_clearance=0.50mm等がPASS","機械検証で確認","印刷公差・実ピン尾部・半田は実機確認"),
("入力volume","PR #73系の8×35×11mm入力予約volumeは公称CADで非干渉でも、PR #74はILF-18/XT30実装可能と証明できず不合格と判定","機械検証で確認","PR #73/74は現行5V+6V案へ未採用。現行案でのヒューズ/XT30実装空間は未確定"),
("磁石保持設計仮定","N35 φ15×3mm、中心間隔16.5mm、総ギャップ18mm、同極性で中心吸引力1.01N。横ずれ5/10/15/20mmで復元力0.19/0.30/0.34/0.36N","Magpylib計算で確認","計算は設計仮定磁石。購入するサンギョウ品は等級未表記であり、実磁力は未測定"),
("磁石代替証拠","サンギョウneo-d15X3は寸法φ15±0.1×3±0.1、表面磁束229mT。マグテックMNT0578の表面磁束220mTと近い","販売ページで確認","等級・測定条件・個体差は未確認。実機保持力で最終判断"),
("静的頭部保持","PR #28条件変更後、受動整定後の頭部横ずれは約6〜7mmへ改善。静的磁気保持は成立","シミュレーションで確認","走行中/制御開始後の動的離脱は解消していない"),
("安定化6策","低重心・キャスター・プリロード・S字・IMU減衰・頭部ヨーサーボの低次数モデルで、90°ヨー後直進の離脱0/5、最大実効ずれ1.05mm","シミュレーションで確認","90°ヨー残余横復元力0%のworst-case。実磁石特性が bottleneck"),
("キャリア強度","50g保守計算で質量上限16.08g、ボス曲げ余裕下2.39倍/上4.74倍、ねじ山摩擦クランプ余裕10.89倍","計算スクリーニングで確認","タップ加工トルク、割れ、振動、落下は未検証"),
]

PHYSICAL = [
("最優先","D30/D24電源実装","D30V30F5とD24V22F6のピン順、出力電圧、実線径、端子まわりのはんだ形状、車輪1回転での最小隙間、切断端寸法とバリを測る"),
("最優先","D30/D24裏面絶縁","D30V30F5とD24V22F6で実測Gと最悪導電部突出Pを測り、測定誤差込みでG-P≥0.500mmを確認する"),
("最優先","ヒューズ/XT30/電池","ILF-18本体外形、AWG18実外径、最小曲げ半径、はんだ重なり、熱収縮長、XT30嵌合向き、雌雄割付、Keystone1047のラグ向きと電池出口、直列配線、振動保持、接触抵抗を測る"),
("最優先","ヒューズ定格","モーター・サーボ・論理・音声を合わせた始動/ストール電流を測り、5Aヒューズの時間-電流特性と比較する"),
("最優先","サーボ配線","HS-5065MG付属コネクタを残すか切断するか、切断位置、赤/GND/PWM分岐、GPIO12への物理端末、220Ω実装位置、はんだ/熱収縮/固定、最小曲げ半径を決めて実機で通す"),
("最優先","GPIO不一致","電装設計はGPIO12、bringup firmwareはGPIO15。配線前にGPIO12へ統一し、実PWM波形を確認する"),
("最優先","サーボ6V性能","6Vでの実負荷電圧、始動時電圧、トルク、速度、発熱、付属線実長を測る"),
("高","磁石・頭部脱落","サンギョウ品の表面磁束と実寸、同極性/逆極性、磁石列方向と直交方向、ヨーずれ0/45/90°での横復元力と垂直吸引力、PTFE実効ヨー摩擦半径、滑り開始トルク、停止/段差/走行時の頭部ずれを測る"),
("高","球殻","実内径、真球度、半球シーム、接着段差、150mmドーム2個の突合せ、ToF透過、無孔音響、マイク音質を測る"),
("高","駆動系","タイヤ実径、圧縮、振れ、モーター回転方向、エンコーダ出力形式、High電圧、車輪スリップを測る"),
("高","熱","15分連続走行でDRV8833、D30V30F5、D24V22F6、モーター、電池ホルダー温度を測る"),
("中","ボス/タップ","M2タップ挿入/ストリップトルク、ボス割れ、白化、層間剥離、振動・落下を確認する"),
("最優先","頭部平滑シェルの実機確認","旧LCD位置に開口・ベゼル・挿入部がないことを印刷物で確認し、XIAOカメラ位置、頭部重量・重心、電池電圧監視の要否、display_nodeなしのESP-NOW構成を実機確認する"),
("中","頭部重量/電池","LCD削除後の頭部実重量、300mAh LiPoの充電/放電、Micro Lipo設定、カメラduty cycleを確認する"),
]

RISKS = [
("最高","RobotShop D30V30F5","残り2個で必要数1個。論理5V用として即納注文。D24V22F6とは別注文にし、在庫品出荷を止めない"),
("最高","RobotShop D24V22F6","日本倉庫オンデマンドで入荷予定未確認。6V案の必要部品。D30を巻き込まないよう必ず別注文。遅延なら高額海外便を再検討"),
("高","マルツ HS-5065MG","即納4個。必要1個。12/23 16時までの在庫便へ入れ、Keystone取寄品と分ける"),
("高","秋月 MG12モーター","公開商品ページに12/23の出荷締切なし。12/23早朝に注文し発送完了を確認。休業は12/30〜1/3。遅れると1/4以降"),
("高","頭部LCD削除後の実機確認","顔表示・頭部IMU・内蔵電圧ADCを失う。XIAOのカメラ/マイク/ESP-NOWは残る。平滑シェル頭部CADはPR #76で検証済みだが、印刷fitと実重量は未確認"),
("高","MAX98357A","国内即納なし。マルツDigiKey品14809/DEV-14809は在庫275個・5営業日程度。Keystoneと同じ取寄便へ入れ、在庫便と分ける"),
("高","Keystone 1047","マルツ国内在庫なし。DigiKey在庫394個・5営業日程度で、年末休業を挟むと1月リスク"),
("高","アクリルドーム","12/25〜12/28発送予定。正式注文後の目安で確約ではない"),
("高","共立スピーカー","購入承認済み。店舗取扱品で在庫数非公開、最短2〜3日。Micro Lipoとは別注文にし、納期メールで年内入荷を確認"),
("高","マリンテックILF-18","在庫数非公開だが直販でカート追加可能。AWG18・5Aを間違えずに選択。到着後すぐ実測"),
("高","共立Micro Lipo","ID:1304 v1は在庫5。100mA既定品なのでv2や500mA品へ代替しない。スピーカーとは別注文にして即納を守る"),
("中","千石ESP32/JST、Strawberry IMU","在庫数が不明確。千石は12/23 13時まで、Strawberryは12/30までの営業日処理。Strawberryは即時発送なら代引手数料385円"),
("中","サンギョウ磁石","代替品のため磁力実測が必要。12/23 16時までの注文なら年内最終12/25 16時より前"),
("低","モノタロウ/スイッチ/オヤイデ等","年内最終出荷前に処理可能。注文時の出荷日表示を保存"),
]

SOURCES = [
("Amazon XIAO","https://www.amazon.co.jp/dp/B0C69FFVHH","2026-12-22 22時台","￥4,980、在庫あり、出荷元Amazon、販売元Leverage-、12/24または12/23配送表示。設計資料はヘッダ未実装代替品として扱い、ピン付きB0DRNW6KMGを除外"),
("Amazon XTAR","https://www.amazon.co.jp/dp/B08TQVMXZH","2026-12-22 22時台","￥3,528、残り16、出荷元Amazon、12/25または12/24配送表示"),
("Amazon丸型LCD（不採用）","https://www.amazon.co.jp/waveshare/dp/B0CM68M8LR","2026-12-22 22時台","￥8,255、残り20、Eliz Trade発送、1/1-4配送表示。BB-8外観優先のユーザー指示で発注対象外"),
("Amazon ZH","https://www.amazon.co.jp/CB-ZH1-5-P300/dp/B0H2RVB5Y3","2026-12-22 22時台","￥390、在庫あり、配送料￥260、12/25-26配送表示"),
("マルツHS-5065MG","https://www.marutsu.co.jp/pc/i/2330054/","2026-12-23 00:34表示","税込￥8,745、即納4個、出荷予定12/23"),
("マルツPCB32-73","https://www.marutsu.co.jp/pc/i/3658042/","2026-12-22 04:26表示","税込￥154、即納30枚"),
("マルツKeystone1047","https://www.marutsu.co.jp/pc/i/10245736/","2026-12-23 00:34表示","税込￥2,266、DigiKey在庫394個、5営業日程度、営業所在庫なし"),
("マルツXT30U-F","https://www.marutsu.co.jp/pc/i/1359455/","2026-12-22 11:03表示","税込￥130、即納1,743個"),
("マルツXT30U-M","https://www.marutsu.co.jp/pc/i/1359456/","2026-12-20 17:58表示","税込￥130、即納920個"),
("マルツDTP502035","https://www.marutsu.co.jp/pc/i/1559500/","2026-12-22 14:50表示","税込￥1,087、即納98個"),
("マルツMAX98357A","https://www.marutsu.co.jp/pc/i/3622062/","2026-12-23 00時台","税込￥1,628、メーカー取寄、営業所在庫なし、納期問合せ。発注経路から除外"),
("マルツDigiKey MAX98357A","https://www.marutsu.co.jp/pc/i/49285590/","2026-12-23 00:34表示","税抜￥1,537.81（ページ税込表示￥1,691.59）、DigiKey在庫275個、5営業日程度、DigiKey品番1568-14809-ND。SparkFun公式/資料ではDEV-14809。発注経路"),
("モノタロウMAX98357A","https://www.monotaro.com/g/08654677/","2026-12-23 00時台","税込￥2,308、5日以内出荷、返品不可。発注経路から除外"),
("千石MAX98357A","https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-5BNZ","2026-12-23 00時台","税込￥1,400だが欠品中。発注経路から除外"),
("RobotShop D30V30F5","https://jp.robotshop.com/products/pololu-5v-step-down-voltage-regulator-d30v30f5-34a-continuous-output","2026-12-23 09時台","￥5,441、残り2個のみ。配送ポリシーでは日本向け出荷元は日本倉庫、在庫品は翌営業日発送"),
("RobotShop D24V22F6","https://jp.robotshop.com/products/pololu-6v-25a-step-down-voltage-regulator-d24v22f6","2026-12-23 09時台","￥3,924、オンデマンド、日本倉庫通常在庫なし。供給元への次回発注分として手配"),
("RobotShop出荷規約","https://jp.robotshop.com/en/policies/terms-of-service","2026-12-23 09時台","取寄品を含む注文は全品そろってから出荷。在庫品を先に受け取るには別注文が必要"),
("TME D24V22F6","https://www.tme.com/jp/ja/details/pololu-2859/bian-huanmojuru/pololu/d24v22f6/","2026-12-23 09時台","2個在庫表示だが海外発送で1個37.35USD。国内即納ではないため代替候補どまり"),
("アクリ屋ドーム","https://www.acry-ya.com/products/detail/126/","2026-12-22","商品JSでOAD150基礎税抜2,933円、数量2割引0.87、税込単価2,807円/合計5,614円、厚2.5mm約103g、12/25〜12/28発送予定、送料900円税別"),
("共立スピーカー","https://eleshop.jp/shop/g/gG9H12C/","2026-12-22","￥484、店舗取扱品、最短2〜3日、在庫数は問合せ"),
("モノタロウNBK低頭ねじ","https://www.monotaro.com/p/4927/7812/","2026-12-22","￥1,055、当日出荷、頭部径4mm、頭部高1.1mm"),
("ヨドバシPTFE","https://www.yodobashi.com/product/100000001009458331/","2026-12-22","￥1,080、在庫残少、無料配送"),
("サンギョウ磁石","https://www.e-sangyo.jp/neo/r/item/neo-d15X3.html","2026-12-22 22時台","数量価格帯は1〜2個210円、3〜4個206円、表面磁束229mT、営業日16時まで当日発送、翌営業日対応、国内のみ"),
("マリンテックILF-18","https://marintec.jp/products/fuses-and-fuse-holders-003","2026-12-22 22時台","ILF-18-5A 770円、AWG18・0.75sq、全長300mm、カート追加可能、2日前後出荷、関東送料1,650円"),
("マルツ送料","https://www.marutsu.co.jp/pc/static/guide/delivery","2026-12-22","16時まで即日、税別3,000円以上送料無料、分割配送可"),
("マルツ年末","https://www.marutsu.co.jp/select/list/detail.php?id=2336","2026-12-23 00時台","オンライン休業12/31〜1/3。取寄手配と問合せ回答は1/4から順次"),
("マルツ消費税","https://www.marutsu.co.jp/Include.jsp?page=contact%2Ffaq","2026-12-23 00時台","消費税は明細行の単価×数量（端数切上）の小計へ税率を掛け端数切捨て。MAX98357A 1個の税込見込みは1,691円"),
("秋月MG12","https://akizukidenshi.com/catalog/g/g130984/","2026-12-23 00時台","￥2,300、在庫あり、通販購入可能数508個、型番MG12A06E-060310-50"),
("秋月年末","https://x.com/akizuki_akiba","2026-12-23 00時台","公式Xの11/24投稿をミラー表示で確認。年末年始休業は12/30〜1/3、新年1/4 11時から営業"),
("秋月店舗受取","https://www.teapawt.org/akizuki_akiba","2026-12-23 00時台","公式X投稿のミラー。年内最終営業日12/29、12/30〜1/3は受取不可。通販出荷締切の明記なし"),
("スイッチ送料","https://www.switch-science.com/policies/shipping-policy","2026-12-23 00時台","商品代金8,000円以上は宅急便送料を店側負担"),
("スイッチ年末","https://www.switch-science.com/","2026-12-23 00時台","休業12/30〜1/3。年内最終出荷は12/29 12時入金まで"),
("オヤイデ年末","https://shop.oyaide.com/news/index/detail/?id=345","2026-12-23 00時台","年内最終営業日12/26。12/27〜1/4休業。12/26 14時以降の注文は1/5から順次発送"),
("千石通販案内","https://www.sengoku.co.jp/guide.html","2026-12-23 00時台","通販営業10:30〜17:00、月〜土、祝日・年末年始除く。当日注文受付13時。掲載在庫は実在庫と連動せず注文タイミングで欠品あり"),
("サンギョウ年末","https://www.e-sangyo.jp/","2026-12-23 00時台","休業12/26〜1/3。年内最終出荷は12/25 16時まで。通常は営業日16時まで当日発送"),
("Strawberry送料/代引","https://strawberry-linux.com/support","2026-12-23 00時台","送料全国一律715円、代引手数料385円。カードは佐川急便eコレクトでの対面決済。銀行振込は入金確認後発送"),
("サンギョウ送料","https://www.e-sangyo.jp/smp/shoppinguide.php","2026-12-23 00時台","東京・関東515円。商品代金3,240円以上で送料無料"),
("共立Micro Lipo","https://eleshop.jp/shop/g/gE38111/","2026-12-23 00時台","ID:1304 v1、税込￥2,178、在庫5"),
("共立年末カレンダー","https://eleshop.jp/AD/cal/minicalwin.html","2026-12-23 00時台","休業カレンダーは赤字が休業日。12/30・12/31・1/1が平日休業で、週末を含め12/30〜1/3は休業、1/4は営業日"),
("共立分納規約","https://eleshop.jp/shop/pages/index-Total.aspx","2026-12-23 09時台","在庫僅少/欠品/再入荷待ち時の先行出荷は指示制で、出荷ごとに送料算出。実店舗取扱商品・取寄品を含む注文は配送日数目安が変わる"),
("モノタロウ年末","https://www.monotaro.com/main/news/n/3226/","2026-12-23 00時台","年内最終出荷日12/28。当日出荷商品は17時まで、一部15時まで。12/29〜1/3の注文は1/4出荷。出荷予定は注文内容確認書が優先"),
]

HEADERS = ["購入済","優先","判断","年末リスク","供給元","商品","型番","区分","設計必要数","発注数量","商品単位","単価税込","小計税込","在庫/供給表示","出荷締切/休業","12/23注文の出荷見込み","到着見込み","URL","証跡","発注前確認","備考"]
WIDTHS = [9,8,12,10,18,44,20,14,14,10,12,11,11,22,28,24,18,44,52,32,48]

def yen(v):
    return int(round(v))

def rows():
    out=[]
    for idx,x in enumerate(R,1):
        supplier,item,model,cat,need,qty,unit,price,stock,cutoff,ship,arrival,risk,decision,url,evidence,checkout,note=x
        out.append({
            "id":f"P{idx:02d}","done":"未発注","priority":"高" if risk in ("最高","高") else "中" if risk=="中" else "低",
            "decision":decision,"risk":risk,"supplier":supplier,"item":item,"model":model,"category":cat,"need":need,
            "qty":qty,"unit":unit,"price":price,"subtotal":qty*price,"stock":stock,"cutoff":cutoff,"ship":ship,
            "arrival":arrival,"url":url,"evidence":evidence,"checkout":checkout,"note":note,
        })
    return out

def style_sheet(ws, freeze="A2", filter_on=True):
    header_fill=PatternFill("solid", fgColor="1F4E78")
    thin=Side(style="thin", color="D9E2F3")
    for c in ws[1]:
        c.font=Font(bold=True,color="FFFFFF")
        c.fill=header_fill
        c.alignment=Alignment(horizontal="center",vertical="center",wrap_text=True)
        c.border=Border(bottom=thin)
    ws.freeze_panes=freeze
    if filter_on:
        ws.auto_filter.ref=ws.dimensions
    for row in ws.iter_rows(min_row=2):
        for c in row:
            c.alignment=Alignment(vertical="top",wrap_text=True)

def set_widths(ws,widths):
    for i,w in enumerate(widths,1):
        ws.column_dimensions[get_column_letter(i)].width=w


def main():
    data=rows()
    wb=Workbook()
    ws=wb.active
    ws.title="発注実行"
    ws.append(["供給元","今夜の操作","商品小計税込","送料/手数料見込税込","合計見込税込","最遅リスク","備考"])
    by={}
    for r in data:
        by.setdefault(r["supplier"],[]).append(r)
    order=list(dict.fromkeys(r["supplier"] for r in data))
    for s in order:
        subtotal=sum(r["subtotal"] for r in by[s])
        ship,note=SHIPPING[s]
        if s=="RobotShop在庫便":
            action="D30V30F5だけを最優先で注文。D24V22F6を混ぜない"
        elif s=="RobotShop取寄便":
            action="D24V22F6だけを別注文にし、入荷予定日を保存。D30V30F5を混ぜない"
        elif s=="マルツ在庫便":
            action="在庫品だけを1注文にする。Keystone 1047とMAX98357Aを混ぜない"
        elif s=="マルツ取寄便":
            action="Keystone 1047とMAX98357Aだけを同じ取寄注文にし、在庫品と混ぜない"
        elif s=="Amazon":
            action="3品を注文。ZHは配送料260円。丸型LCDは入れない"
        elif s=="共立在庫便":
            action="Micro Lipoだけを注文。スピーカーを混ぜない"
        elif s=="共立店舗取扱便":
            action="スピーカーだけを別注文にし、納期メールを確認。Micro Lipoを混ぜない"
        elif s=="秋月電子":
            action="今夜注文。出荷完了メールを確認。締切未確認のため朝一で処理"
        else:
            action="今夜注文し、注文確認画面の出荷日/到着日を保存"
        risks="、".join(sorted(set(r["risk"] for r in by[s]), key=["低","中","高","最高"].index))
        ws.append([s,action,subtotal,ship,subtotal+ship,risks,note])
    ws.append(["合計","",sum(r["subtotal"] for r in data),sum(v[0] for v in SHIPPING.values()),sum(r["subtotal"] for r in data)+sum(v[0] for v in SHIPPING.values()),"",ORDER_ASSUMPTION + "。送料は見込みを含む"])
    style_sheet(ws)
    set_widths(ws,[22,48,14,14,14,14,70])
    for row in ws.iter_rows(min_row=2,min_col=3,max_col=5):
        for c in row:
            c.number_format='¥#,##0'
    ws.row_dimensions[ws.max_row].height=32

    ws=wb.create_sheet("購入表明細")
    ws.append(HEADERS)
    for r in data:
        ws.append([r["done"],r["priority"],r["decision"],r["risk"],r["supplier"],r["item"],r["model"],r["category"],r["need"],r["qty"],r["unit"],r["price"],r["subtotal"],r["stock"],r["cutoff"],r["ship"],r["arrival"],r["url"],r["evidence"],r["checkout"],r["note"]])
    style_sheet(ws)
    set_widths(ws,WIDTHS)
    fills={"最高":"C00000","高":"FFC7CE","中":"FFEB9C","低":"C6EFCE"}
    for row in ws.iter_rows(min_row=2):
        risk=row[3].value
        row[3].fill=PatternFill("solid",fgColor=fills.get(risk,"FFFFFF"))
        if risk=="最高":
            row[3].font=Font(color="FFFFFF",bold=True)
        row[11].number_format='¥#,##0'
        row[12].number_format='¥#,##0'

    ws=wb.create_sheet("年末リスク")
    ws.append(["順位","対象","判断と今夜の操作"])
    for x in RISKS:
        ws.append(list(x))
    style_sheet(ws)
    set_widths(ws,[10,32,100])

    ws=wb.create_sheet("保留・不採用")
    ws.append(["判断","商品","型番","区分","参考単価税込","URL","理由","次に必要な確認"])
    for x in HOLDS:
        ws.append(list(x))
    style_sheet(ws)
    set_widths(ws,[16,42,20,18,14,48,70,80])
    for row in ws.iter_rows(min_row=2,min_col=5,max_col=5):
        for c in row:
            c.number_format='¥#,##0'

    ws=wb.create_sheet("検証済み")
    ws.append(["領域","確認できたこと","確認方法","残る限界"])
    for x in VERIFIED:
        ws.append(list(x))
    style_sheet(ws)
    set_widths(ws,[22,82,26,70])

    ws=wb.create_sheet("実機確認待ち")
    ws.append(["優先","領域","実機で確認すること"])
    for x in PHYSICAL:
        ws.append(list(x))
    style_sheet(ws)
    set_widths(ws,[12,28,110])

    ws=wb.create_sheet("証跡")
    ws.append(["対象","URL","確認時点","取得できた事実"])
    for x in SOURCES:
        ws.append(list(x))
    style_sheet(ws)
    set_widths(ws,[28,54,22,100])

    ws=wb.create_sheet("前提")
    ws.append(["項目","内容"])
    assumptions=[
        ("発注前提",ORDER_ASSUMPTION),
        ("範囲","本番1台分。予備、3Dプリンタ本体、造形材料は発注対象外。最小販売単位で余る部品は設計予備と区別"),
        ("税・送料","商品単価と小計は税込。送料/手数料は供給元ごとの見込み税込で、チェックアウト表示が優先。Strawberryは即時発送向け代引手数料を含む"),
        ("国内条件","国内在庫・国内発送を優先。D24V22F6は国内店舗のオンデマンド取寄で入荷予定未確認。TME/Pololu直販の海外便は代替候補どまり"),
        ("除外変更","M3×10の2袋目は予備なので削除。M2×8低頭ねじは同寸法NBK即納品へ変更。鉛板・PTFE・マジックバンドは年内確実性と総額を優先して供給元変更。BB-8外観優先の指示で丸型LCDとPicoBladeハーネスを削除"),
        ("最大の実装未決","ILF-18ヒューズは購入して実測するが、現行空間への実装は未証明。入らなければ印刷前にヒューズ/XT30配置を変更する"),
        ("設計境界","ユーザー指示で現行5V+6V案へ戻す。D30V30F5×1とD24V22F6×1を使い、dual-D30案は採用しない。PR #68の電源キャリアCADは未マージで、印刷・設計採用・マージは別承認"),
        ("頭部設計境界","丸型LCD削除は外観優先の設計変更。顔表示・頭部IMU・内蔵電圧ADCを失う。PR #76では旧LCD位置を開口・ベゼル・挿入部なしの平滑シェルで閉じ、XIAOのカメラ/マイク/ESP-NOWを残す"),
        ("生成時刻",datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
    ]
    for x in assumptions:
        ws.append(list(x))
    style_sheet(ws,filter_on=False)
    set_widths(ws,[22,120])

    # Machine validation of the workbook data itself.
    errors=[]
    ids=[r["id"] for r in data]
    if len(ids)!=len(set(ids)):
        errors.append("duplicate item ids")
    for r in data:
        if r["subtotal"]!=r["qty"]*r["price"]:
            errors.append(f"subtotal mismatch {r['id']}")
        if r["qty"]<=0 or r["price"]<=0:
            errors.append(f"nonpositive qty/price {r['id']}")
        if not r["url"].startswith("https://"):
            errors.append(f"bad url {r['id']}")
        if r["supplier"] not in SHIPPING:
            errors.append(f"missing shipping supplier {r['supplier']}")
    for s in order:
        if sum(r["subtotal"] for r in by[s])<=0:
            errors.append(f"supplier subtotal invalid {s}")
    required_models=["113991115-FA","PB2SL V2","CB-ZH1.5-P300","P1832J","HS-5065MG","PCB32-73","1047","XT30U-F","XT30U-M","DTP502035(PHR)","SFE-DEV-14809","MG12A06E-060310-50","DRV8833 carrier","VL53L4CD carrier","32×7mm pair","SKU 28409","ICM-42688-P","ID:1304","LF-K2828B112A","OAD150","SSHS-M2-8","6800ZZ","9545","EA949NB-310","xr-mouse-skates-jade-uni-dots-08","D30V30F5 / POLOLU-4892","D24V22F6 / POLOLU-2859","neo-d15X3","ILF-18-5A"]
    models=[r["model"] for r in data]
    missing=[m for m in required_models if m not in models]
    if missing:
        errors.append("missing required models: "+",".join(missing))
    if sum(r["qty"] for r in data if r["model"]=="D30V30F5 / POLOLU-4892")!=1:
        errors.append("D30V30F5 quantity is not 1")
    if sum(r["qty"] for r in data if r["model"]=="D24V22F6 / POLOLU-2859")!=1:
        errors.append("D24V22F6 quantity is not 1")
    expected_quantities={"VL53L4CD carrier":3,"2211S-40G-85":2,"0.1μF50V":1,"40P":1,"Φ3×0.2×1m":1}
    for model,expected in expected_quantities.items():
        actual=sum(r["qty"] for r in data if r["model"]==model)
        if actual!=expected:
            errors.append(f"{model} quantity expected {expected} got {actual}")
    expected_prices={"1047":2266,"SFE-DEV-14809":1691,"ID:1304":2178}
    for model,expected in expected_prices.items():
        row=next((r for r in data if r["model"]==model),None)
        if row is None or row["price"]!=expected:
            errors.append(f"{model} price expected {expected}")
    acrylic=next((r for r in data if r["model"]=="OAD150"),None)
    if acrylic is None or acrylic["price"]!=2807 or acrylic["subtotal"]!=5614:
        errors.append("OAD150 quantity-discount price is not 2807/5614")
    magnet=next((r for r in data if r["model"]=="neo-d15X3"),None)
    if magnet is None or magnet["price"]!=206 or magnet["subtotal"]!=824:
        errors.append("neo-d15X3 tier price is not 206/824")
    if magnet is not None and "N35" in magnet["item"]:
        errors.append("neo-d15X3 incorrectly labeled N35")
    item_total=sum(r["subtotal"] for r in data)
    shipping_total=sum(v[0] for v in SHIPPING.values())
    landed_total=item_total+shipping_total
    expected_item_total=77498
    expected_shipping_total=8805
    expected_landed_total=86303
    expected_row_count=50
    if item_total!=expected_item_total:
        errors.append(f"item total expected {expected_item_total} got {item_total}")
    if shipping_total!=expected_shipping_total:
        errors.append(f"shipping total expected {expected_shipping_total} got {shipping_total}")
    if landed_total!=expected_landed_total:
        errors.append(f"landed total expected {expected_landed_total} got {landed_total}")
    if len(data)!=expected_row_count:
        errors.append(f"row count expected {expected_row_count} got {len(data)}")
    source_text="\n".join("\t".join(map(str,x)) for x in SOURCES)
    row_text="\n".join("\t".join(str(v) for v in x) for x in R)
    forbidden_evidence=["akitzuki.co.jp","12/18受注分まで12/24出荷予定"]
    for phrase in forbidden_evidence:
        if phrase in source_text+row_text:
            errors.append(f"wrong-supplier evidence remains: {phrase}")
    required_source_facts=[("秋月年末","12/30〜1/3"),("スイッチ年末","12/29 12時"),("オヤイデ年末","12/27〜1/4"),("サンギョウ年末","12/25 16時"),("千石通販案内","13時"),("共立年末カレンダー","12/30〜1/3"),("モノタロウ年末","1/4出荷")]
    for label,fact in required_source_facts:
        row=next((x for x in SOURCES if x[0]==label),None)
        if row is None or fact not in row[3]:
            errors.append(f"missing corrected holiday evidence: {label}")
    if any(r["supplier"].startswith("共立") and "12/27〜1/4" in r["cutoff"] for r in data):
        errors.append("Oyaide holiday dates copied into Kyoritsu rows")

    ws=wb.create_sheet("機械検証")
    ws.append(["検査","結果","詳細"])
    checks=[
        ("発注明細行数","PASS" if len(data)==expected_row_count else "FAIL",len(data)),
        ("商品小計税込","PASS" if item_total==expected_item_total else "FAIL",item_total),
        ("送料/手数料見込税込","PASS" if shipping_total==expected_shipping_total else "FAIL",shipping_total),
        ("総合計見込税込","PASS" if landed_total==expected_landed_total else "FAIL",landed_total),
        ("D30V30F5数量","PASS","1個"),
        ("D24V22F6数量","PASS","1個"),
        ("必須型番","PASS" if not missing else "FAIL","missing="+",".join(missing)),
        ("URL形式","PASS" if all(r["url"].startswith("https://") for r in data) else "FAIL","全発注行https"),
        ("年末証跡訂正","PASS" if not any("wrong-supplier evidence remains" in e or "missing corrected holiday evidence" in e for e in errors) else "FAIL","akitzuki混入なし。秋月/スイッチ/オヤイデ/サンギョウ/千石/共立/モノタロウの証跡を確認"),
        ("集計矛盾","PASS" if not errors else "FAIL","; ".join(errors)),
    ]
    for x in checks:
        ws.append(list(x))
    style_sheet(ws)
    set_widths(ws,[32,12,100])
    for row in ws.iter_rows(min_row=2):
        row[1].fill=PatternFill("solid",fgColor="C6EFCE" if row[1].value=="PASS" else "FFC7CE")

    ws=wb.create_sheet("発注チェック")
    ws.append(["完了","順序","供給元","商品","数量","メモ"])
    for i,r in enumerate(sorted(data,key=lambda x:{"最高":0,"高":1,"中":2,"低":3}[x["risk"]]),1):
        ws.append(["☐",i,r["supplier"],r["item"],f'{r["qty"]} × {r["unit"]}',r["checkout"]])
    style_sheet(ws)
    set_widths(ws,[8,8,22,55,14,70])

    wb.save(OUT)
    result={"ok":not errors,"errors":errors,"item_rows":len(data),"item_total_jpy":item_total,"shipping_estimate_jpy":shipping_total,"landed_total_estimate_jpy":landed_total,"output":str(OUT),"generated_at":datetime.now().isoformat(timespec="seconds")}
    VALIDATION_JSON.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if errors:
        raise SystemExit(1)

if __name__=="__main__":
    main()
