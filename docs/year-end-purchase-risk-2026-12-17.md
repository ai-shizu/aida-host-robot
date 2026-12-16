# 年末年始の購入リスク確認（2026-12-17）

日本時間2026年12月17日00:19-00:56に確認した購入判断資料である。発注・予約・店への連絡・印刷・マージの承認ではなく、保留6品の解除でもない。前年の年末年始案内は発注根拠に使わず、2026/2027年の案内が見つからない店は「未確認」とする。商品ページの在庫・配送表示は確認時点のもので、確約ではない。

## 先に結論

1. 設計変更でも使える可能性が高い先行購入候補は、現在の表価格で **¥69,648**。ただし発注許可ではない。
2. サーボ、モーターハーネス、PTFEドット、サーボ固定ねじ/ナットは、マスト/カップラー設計へ依存する条件付き候補で **¥9,248**。
3. 保留6品 **¥7,913** は本番用確定と別に扱う。実測用候補として検討する場合も、本番承認・印刷承認・機構確定を意味しない。
4. 年末年始より前に問題なのは休業日だけではなく、XIAO ESP32S3 Sense、丸型表示基板、Pololu降圧レギュレータ、頭部LiPo、ヒューズホルダーの在庫/納期である。
5. XIAOはAmazonのヘッダ未実装 [B0C69FFVHH](https://www.amazon.co.jp/dp/B0C69FFVHH)（¥4,980、在庫表示）が現行設計に合う年内候補。ヘッダ付き [B0DRNW6KMG](https://www.amazon.co.jp/dp/B0DRNW6KMG)（¥5,980）はピン突出で現行頭部にそのまま使えず除外する。
6. XIAOの表価格¥3,024とAmazon代替価格¥4,980は混ぜない。代替時の差額+¥1,956はXIAO節だけに記し、先行候補¥69,648や合計¥86,809へは反映しない。
7. 代替経路を実際に選ぶ場合は合計を再計算する。この資料の分類金額は現行表価格のままで、調達経路の決定ではない。
8. SK本舗PETGは12/24 9:00入金確認が年内発送の境界、colorFabb LW-PLAの販売店は12/25が年内最終出荷、アクリル球は12/21-12/22発送予定表示である。遅らせるほど年始化する。

## 設計変更耐性による切り分け

| 区分 | 現在表価格 | 対象 | 扱い |
|---|---:|---|---|
| 先行購入候補 | ¥69,648 | Waveshare本体基板、DRV8833、IMU、ToF、丸型表示、XIAO、音声アンプ/スピーカー、本体/頭部電池、充電器、電源レギュレータ、基板・ヘッダ・コネクタ・ヒューズ・小物、アクリル球、鉛板、頭部シェル/フレームねじ、結束テープ、接着剤、PETG、LW-PLA | マスト/キャップの設計が変わっても部品自体は使える可能性が高い。ただし確定発注ではない。 |
| 条件付き候補 | ¥9,248 | HS-5065MG、ZH1.5モーターハーネス、PTFEドット、M2サーボねじ、M2ナット | サーボパッケージ、モーター型番、滑りキャップ方式が変わると適合しない。設計確定後が安全。 |
| 実測用候補（本番確定ではない） | ¥7,913 | MG12×2、Pololu 32mm駆動輪、N35 φ15×3磁石、6800ZZ軸受、M3×16マスト横ピン、φ3×18剪断ピン | 保留6品。実機測定には実物が必要だが、買っても本番採用・印刷・マージの承認にならない。 |

## 在庫・納期で注意する部品

| 部品 | 12/17確認 | 購入判断への影響 |
|---|---|---|
| XIAO ESP32S3 Sense | [Seeed日本公式](https://jp.seeedstudio.com/XIAO-ESP32S3-Sense-p-5639.html)は中国/米国/ドイツ倉庫ともOUT_OF_STOCK、[スイッチサイエンス](https://www.switch-science.com/products/8969)は在庫0、[千石](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-65UX)は欠品中、[マルツ](https://www.marutsu.co.jp/pc/i/43694169/)はDigiKey在庫0・4週間、[RobotShop](https://jp.robotshop.com/products/seeedstudio-xiao-esp32s3-sense-w-wifi-ble-ov2640-mic-8mb-iot-embedded-ml)は在庫なし。[Amazonヘッダ未実装 B0C69FFVHH](https://www.amazon.co.jp/dp/B0C69FFVHH)は在庫あり、¥4,980、Amazon発送/Leverage-販売、通常12/19・最速当日表示。[Amazonヘッダ付き B0DRNW6KMG](https://www.amazon.co.jp/dp/B0DRNW6KMG)は残り6、¥5,980だったが、下記の適合判断で除外する。 | 現行頭部に合うことが確認できた年内候補はB0C69FFVHH。表価格¥3,024とAmazon代替¥4,980を混ぜず、差額+¥1,956は代替経路を選ぶ場合だけ使う。技適・カメラ・出品者差の確認条件は下記のとおり。 |
| 丸型表示基板 | [RobotShop](https://jp.robotshop.com/products/waveshare-esp32-s3-development-board-w-128-round-touch-lcd-compact-size-accelerometer-gyroscope)は近日再入荷予定。[Amazon](https://www.amazon.co.jp/waveshare/dp/B0CM68M8LR)は残り20、¥8,255、12/26-12/29配送表示。[Waveshare直販](https://www.waveshare.com/esp32-s3-touch-lcd-1.28.htm)は$20.99表示だが国際配送の年内到着は未確認。 | RobotShop前提¥3,995では年内調達できない可能性が高い。代替経路は価格差と到着不确定性が大きい。 |
| D24V22F5/F6 | RobotShopの[D24V22F5](https://jp.robotshop.com/products/pololu-5v-25a-step-down-voltage-regulator-d24v22f5)は近日再入荷予定、[D24V22F6](https://jp.robotshop.com/products/pololu-6v-25a-step-down-voltage-regulator-d24v22f6)はオンデマンド。TMEは[D24V22F5 83個](https://www.tme.com/jp/ja/details/pololu-2858/bian-huanmojuru/pololu/d24v22f5/)、[D24V22F6 2個](https://www.tme.com/jp/ja/details/pololu-2859/bian-huanmojuru/pololu/d24v22f6/)。TME配送は2-4営業日目安、3kgまで$19.90+関税。 | F6はTMEでも2個だけ。国際配送・関税・年末遅延を含むため、国内在庫が戻るのを待つかTMEを使うかの判断が必要。 |
| HS-5065MG | [マルツ](https://www.marutsu.co.jp/pc/i/2330054/)は即納4個、12/17出荷表示。[RC Japan](https://www.rcjapan.net/index.php?cPath=251_364_700&main_page=product_info&products_id=19853)は5-7 business days。 | 緊急時はマルツ経路が有力。ただし条件付き候補なので確定発注ではない。 |
| 頭部LiPo DTP502035 | [マルツ](https://www.marutsu.co.jp/pc/i/1559500/)は即納0、営業所5箇所に各2個、納期問合せ。[千石](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-5GHG)は在庫拠点 秋葉原/大阪表示、¥1,210。 | マルツ即納ではない。千石は checkout で実在庫と発送可否を確認する必要がある。 |
| MAX98357A | [マルツ](https://www.marutsu.co.jp/pc/i/3622062/)は取寄先在庫6（2026/11/05 9:00表示）、4営業日程度。[千石](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-5BNZ)は在庫拠点 秋葉原、¥1,400。 | 千石が実在庫ならマルツより安く早い可能性がある。checkout確認が必要。 |
| Keystone 1047 | [マルツ](https://www.marutsu.co.jp/pc/i/10245736/)はDigiKey在庫396、5営業日程度。 | 5営業日なら年末直前になる。代替の国内即納は見つからなかった。 |
| JST-PH breakout | [マルツ](https://www.marutsu.co.jp/pc/i/25641686/)はDigiKey在庫58、5営業日程度。 | 小物だが海外取寄せ。年始化しやすい。 |
| ILF-18-5A | [モノタロウ](https://www.monotaro.com/p/6239/1808/)は入荷遅れで12/28までを目安に順次出荷。[マリンテック直販](https://marintec.jp/products/fuses-and-fuse-holders-003)はILF-18-5Aを¥770で表示。 | モノタロウの12/28は年内最終出荷日と同じで遅延余地がない。直販はcheckoutで在庫と発送日を確認する。 |
| アクリルドーム | [アクリ屋](https://www.acry-ya.com/products/detail/126/)は12/21-12/22発送予定表示。発送予定日は確約ではない。 | 寸法が変わらない球殻だが、正式注文後の製作/発送なので早い判断が必要。 |
| PETG | [SK本舗](https://skhonpo.com/products/polymaker-petg-1kg)は在庫あり・1-2営業日発送。[年末案内](https://skhonpo.com/blogs/news/2027info)では12/24 9:00入金確認までが年内発送、12/25以降の通常注文は2027/1/18以降順次発送。 | 材料を年内に受け取るなら12/24 9:00が硬い境界。 |
| LW-PLA | [filament3d.jp](https://filament3d.jp/store/products/colorfabb-lw-pla)は在庫あり。[年末案内](https://filament3d.jp/blogs/news/year-end-schedule-2026)では12/24 23:59までの決済完了分が12/25出荷（年内最終）、12/25-1/3注文は1/4以降順次発送。 | PETGより年始再開は早いが、12/24が実質境界。 |
| スピーカー | [共立](https://eleshop.jp/shop/g/gG9H12C/)は店舗取扱品、納期最短2-3日、在庫数は問合せ。 | 安いが個数未確認。問合せはしないので、購入時に在庫確認が必要。 |
| IMU | [Strawberry Linux](https://strawberry-linux.com/catalog/items?code=42688)は12/17現在の注文フォーム表示。在庫数は非公開。年末年始日程は未確認。 | 在庫切れ表示ではないが確証は弱い。 |
| ZHモーターハーネス | [Amazon](https://www.amazon.co.jp/CB-ZH1-5-P300/dp/B0H2RVB5Y3)は残り3、12/20-12/21配送表示。 | 2本必要なので残り3は薄い。MG12が変われば不要になる条件付き部品。 |
| XTAR充電器 | [Amazon](https://www.amazon.co.jp/dp/B08TQVMXZH)は残り17、12/19配送表示（最速同日表示あり）。 | 現時点では比較的入手しやすい。 |

## XIAO ESP32S3 Senseの適合判断

[現行頭部CAD](../cad/generate_head_parts.py)は、XIAO本体+拡張基板を22.5×19.0×8.8mm、中心z=16.0のenvelopeで扱い、カメラだけをFPCで前面へ出す。XIAO下端はz=11.6、DTP502035 LiPo envelopeの上面はz=10.9で、公称隙間は0.7mmしかない。Seeed公式3Dモデルを計測すると、カメラを外したヘッダなしstackの最大高さは約8.75mmで、この8.8mm envelopeと一致する。一方、[標準的な2.54mmピンヘッダ](https://xemstudio.com/objects/pin-headers-2.54mm/)は短いはんだ側でも約3mm基板下面へ出る。AmazonのB0DRNW6KMG商品写真でも2列のピンが基板下面へ数mm出ている。商品固有のピン突出量は公開されていないが、0.7mm未満である根拠はない。したがって、ピン付き個体はLiPo envelopeへ侵入すると判断し、露出ピンによる短絡リスクもある。

| 候補 | 判定 | 公開情報の根拠 | 受入確認 |
|---|---|---|---|
| [Amazon B0C69FFVHH](https://www.amazon.co.jp/dp/B0C69FFVHH)（113991115-FA、ヘッダ未実装） | 現行頭部に合う年内候補 | AmazonはMfr P/N 113991115-FAで、商品写真はカスタネーション穴のみでピンなし。12/17確認では在庫あり、¥4,980、Amazon発送/Leverage-販売、通常12/19・最速当日表示。[DigiKeyの113991115](https://www.digikey.jp/ja/products/detail/seeed-technology-co-ltd/113991115/18724504)もヘッダ未実装の同系統型番で、ヘッダなしが標準形であることを裏付ける。[技適217-230892](http://giteki.lang-ship.com/detail.php?typeName=Seeed+Studio+XIAO+ESP32S3%2C+Seeed+Studio+XIAO+ESP32S3+Sense%3BXIAO-ESP32-S3%2C+XIAO-ESP32-S3-Sense)は型式へ`XIAO-ESP32-S3-Sense`を含む。 | 出品者はSeeed公式ではないため、正規品と個体の技適表示を確認する。OV2640/OV3660/OV5640のどれが届いても、初回起動でsensor PIDと最初のJPEGを確認し、カメラ外形とマイク位置をCAD前提へ照合する。 |
| [Amazon B0DRNW6KMG](https://www.amazon.co.jp/dp/B0DRNW6KMG)（102010635-FA、pre-soldered） | 現行頭部にそのまま使う候補から除外 | pre-solderedで、写真のピン突出と標準ヘッダ寸法から0.7mm隙間へ入らない。¥5,980・残り6の表示があっても適合しない。 | 使わない。ピン除去や絶縁は加工/設計変更であり、この資料の候補にしない。 |
| [Seeed日本公式](https://jp.seeedstudio.com/XIAO-ESP32S3-Sense-p-5639.html) / 国内販売店 | 型番としては適合だが年内入手経路を確認できない | 公式は全倉庫OUT_OF_STOCK。DigiKeyは0で2027/2/12入荷予定表示、スイッチサイエンス/千石/RobotShopは在庫なし、マルツ即納0。 | 年内の確実な在庫は確認できなかった。 |

価格の扱い: 表価格¥3,024は購入表の分類合計用で変えない。B0C69FFVHHを使う場合の代替価格は¥4,980、差額は+¥1,956である。この差額は代替経路の判断だけに使い、先行購入候補¥69,648や合計¥86,809へは反映しない。B0DRNW6KMGの¥5,980は適合しないため差額計算に使わない。

カメラ仕様はAmazonのOV2640文言だけでは確定しない。[Seeed公式pre-solderedページ](https://jp.seeedstudio.com/Seeed-Studio-XIAO-ESP32S3-Sense-Pre-Soldered-p-6335.html)はOV2640/OV3660移行、[Seeed Wiki](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/)はOV5640/OV3660移行を示す。現行ファームと設計は3種を除外せず、sensor PIDと最初のJPEGを初回起動で確認する方針なので、カメラロット差は受入確認項目であり、ピン付き除外の主理由ではない。

## 店別の年末年始情報

| 店 | 2026/2027年の確認結果 | 対象部品の状態 |
|---|---|---|
| モノタロウ | [2026/12/15案内](https://www.monotaro.com/main/news/n/3226/): 年内最終出荷12/28。12/28 17時以降と12/29-1/3注文は1/4出荷。当日出荷以外・メーカー直送は1/4または1/5以降順次。 | 6800ZZ当日、M2×10当日、M3×10当日、M3ナット当日、接着剤当日・残97、M3×16翌々日、M2×6翌々日。ヒューズは12/28目安で危険。 |
| マグテック | [冬季休業](https://www.magtec.co.jp/news/20261203-01/): 12/25午後-1/4休業、年内最終出荷12/24、1/5通常再開。[12/18午後臨時休業](https://www.magtec.co.jp/news/20261204-01/)で終日出荷停止。 | N35磁石は当日/翌日出荷表示だが保留品。実測用にする場合も12/18午後は出荷停止。 |
| SK本舗 | [年末案内](https://skhonpo.com/blogs/news/2027info): 12/24 9:00入金確認まで年内発送。12/25以降の通常注文は2027/1/18以降順次発送。 | PETGは在庫あり・1-2営業日。 |
| filament3d.jp | [年末案内](https://filament3d.jp/blogs/news/year-end-schedule-2026): 12/24 23:59決済完了分まで12/25出荷（年内最終）、12/25-1/3注文は1/4以降順次発送。 | LW-PLAは在庫あり。 |
| 秋月電子 | 公式Xの引用検索では12/30-1/3休業、1/4 11:00通常営業。八潮店は12/28-1/5休業、1/6営業。直販サイト上の同一案内は検索できなかったため、checkout/店頭表示で再確認する。 | MG12は通販購入可能数520、低背ヘッダは在庫あり（秋葉原6、八潮4）。MG12は保留品。 |
| 共立エレショップ | [休業カレンダー](https://eleshop.jp/AD/cal/eleshop.html)は12/30と12/31を赤字、1/4以降は通常日表示。土日祝も赤字。 | スピーカーは店舗取扱・最短2-3日、在庫数問合せ。Micro Lipo chargerは在庫5。 |
| アクリ屋 | 商品ページは12/21-12/22発送予定。[配送案内](https://www.acry-ya.com/guide/delivery/)は正式注文後1-2週間が目安で確約ではない。年末年始の明示日程は確認できなかった。 | ドーム2個。発送予定は動的表示なので注文時に再確認。 |
| スイッチサイエンス | 2026/2027年末年始案内は見つからなかった。[通常配送](https://www.switch-science.com/policies/shipping-policy)は営業日14時まで当日発送を努める。 | DRV8833在庫24、VL53L4CD在庫48、Pololu白ホイール在庫12、PicoBladeハーネス100+。ホイールは保留品。 |
| マルツ | 2026/2027年末年始案内は見つからなかった。2025/2026案内は使わない。商品ページの現在表示だけを使う。 | HS-5065MG即納4。PCB32-73即納30。XT30U-M 920、XT30U-F 1743。1047とJST breakoutは5営業日。頭部LiPo即納0。 |
| 千石電商 | [通販案内](https://www.sengoku.co.jp/mod/sgk_cart/cart.php)は年末年始を除く、当日注文13時まで。2026/2027の正確な休業日程は未確認。 | 本体Waveshareは在庫拠点秋葉原。MAX98357Aと頭部LiPoも在庫拠点表示。XIAOは欠品中。 |
| Amazon | 店舗全体の年末保証はない。商品ページの配送日表示だけを使う。 | XIAOピンなしB0C69FFVHHは在庫表示、ピン付きB0DRNW6KMGは残6だが候補外。表示基板残20、XTAR残17、ZHハーネス残3。 |
| ヨドバシ | [配達案内](https://www.yodobashi.com/ec/support/beginner/delivery/)は商品ページ表示優先、混雑で遅れる場合あり。 | 結束テープは在庫あり、12/18配達表示。 |
| 楽天/ユタカパワーバッテリー | 商品ページは1-2日以内発送予定（店舗休業日を除く）、平日15時まで即日発送。年末年始の個別日程は未確認。 | KEEPPOWER 18650は在庫表示。 |
| ふもっふのおみせ | [ガイド](https://www.fumoshop.com/pages/shopping-guide)は土日祝・年末年始は発送停止、正確な2026/2027日程は未確認。 | PTFEドット在庫あり。条件付き候補。 |
| ねじナビ | [納期案内](https://www.neji-navi.com/contents/guide)は在庫品14時まで当日出荷、正確な2026/2027年末日程は未確認。 | 0.8mm鉛板¥988はカート投入表示。在庫数は非公開。 |
| Strawberry Linux | [FAQ](https://strawberry-linux.com/faq-ans?id=1798955)は通常2-3日内に出荷できない場合は連絡、年末年始はページ上部掲載。2026/2027日程は未確認。 | IMUは注文フォーム表示。 |
| Seeed | [FAQ](https://support.seeed.cc/portal/en/kb/articles/how-long-does-it-take-for-orders-to-get-sent)は在庫品1-3営業日。休暇時は個別通知。2026/2027年末の具体日程は未確認。 | XIAOは全倉庫OUT_OF_STOCK。 |
| RobotShop Japan | [配送ポリシー](https://jp.robotshop.com/policies/shipping-policy)は通常24営業時間以内処理、在庫なしは商品ページ表示。年末日程は未確認。 | 表示基板とD24V22F5は再入荷待ち、D24V22F6はオンデマンド。 |
| RC Japan | 公開カレンダーに2026/2027年末の休業イベントは見つからなかった。未確認として扱う。 | HS-5065MGは5-7 business days。 |
| TME | [配送案内](https://www.tme.com/jp/ja/how-to-buy/7155/yusounohouhoutokosuto/)は標準2-4営業日、3kgまで$19.90+関税。年末年始の確約はない。 | D24V22F5は83、D24V22F6は2。 |
| ミスミ | [営業日案内](https://jp.misumi-ec.com/userguide/ec/calender/)は年末年始は通常より出荷に日数がかかる場合ありとだけ確認。商品ページは在庫品1日目当日出荷可能。 | M2×8キャリアねじ。正確な年末日程は未確認。 |

## 使い方

1. 保留6品を解除しないまま年内調達リスクを下げるなら、まずXIAO、丸型表示、D24V22F5/F6、頭部LiPo、ヒューズの調達経路を決める。
2. PETG、LW-PLA、アクリル球は設計変更耐性が高い一方、12/24前後が実質境界なので保留6品とは独立に判断できる。
3. モノタロウの当日出荷品は12/28まで待てるように見えるが、ヒューズや翌々日品は年末へずれ込むため、買うなら早い方がよい。
4. 実測用の保留6品は同じ年内に買える状態でも、本番採用ではない。実測には少なくともタイヤ接触・摩擦・磁石力・マストキャップ荷重を測る治具/印刷部品が必要で、印刷承認は別である。
