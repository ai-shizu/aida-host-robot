# 年末年始の購入リスク確認（2026-12-17）

日本時間2026年12月17日00:19-00:56に確認し、12月19日22:40-22:55に重点品を再確認し、12月19日にT4最終結果を反映した購入判断資料である。発注・予約・店への連絡・印刷・マージの承認ではなく、駆動/マスト候補の本番採用確定でもない。前年の年末年始案内は発注根拠に使わず、2026/2027年の案内が見つからない店は「未確認」とする。商品ページの在庫・配送表示は確認時点のもので、確約ではない。

## 先に結論

1. 先行9品 **¥12,238** と実測追加8品 **¥9,673**（静的実測3品¥2,232+実寸走行・停止実測用5品¥7,441）の合計は **¥21,911** である。研究室の3Dプリンタと材料を使う前提で、プリンタ本体もPETG/LW-PLAも購入表へ入れない。
2. PETG/LW-PLAは印刷設計条件として変更しないが、購入対象外なので本資料の金額へ含めない。43品目から材料2巻を外した重複なしの購入表とする。
3. 追加本番用24行は **¥53,099** で、本番用計は **¥65,337**。ただし発注許可ではない。
4. [T4最終結果](https://github.com/ai-shizu/aida-host-robot/blob/7ad49f34017f5d83817acf23e6ee374a4bb08290/docs/smooth-inner-shell-purchase-sensitivity-2026-12-19.md)では、床転がり抵抗0.01の条件で正逆とも剥離なし、停止指令まで符号の正しい走行、停止後6秒で終端速度0.00004〜0.00033m/sに達した。成功領域はあるが、停止後net約27mm・path約58mmで短距離停止の証拠ではなく、最終性能承認はできない。
5. 実寸での走行・停止実測に必要な追加は、MG12、適合モーターハーネス、6800ZZ軸受、M3×16マスト横ピン、φ3×18剪断ピンの5品 **¥7,441** である。T4最終結果が実測用に購入可とするPololu駆動輪とN35磁石 **¥1,252** は静的実測3品へ計上済みで、ここへ二重加算しない。
6. この5品だけでは走らない。N16R8本体基板、DRV8833、IMU、D24V22F5/F6、18650電源、配線、首振りサーボ、研究室プリンタで印刷したマスト/頭部構造材など、追加本番用と先行9品を前提とする。
7. 「本番保留」は購入禁止ではなく、本番採用と最終機構承認を保留する意味である。T4最終結果は現行候補を実測用1台分として購入する判断を支持する。強い磁石、N52、追加ローラー、予備部品は含めない。
8. XIAOはAmazonのヘッダ未実装 [B0C69FFVHH](https://www.amazon.co.jp/dp/B0C69FFVHH)（¥4,980、在庫表示）が現行設計に合う年内候補。ヘッダ付き [B0DRNW6KMG](https://www.amazon.co.jp/dp/B0DRNW6KMG)（¥5,980）はピン突出で現行頭部にそのまま使えず除外する。
9. XIAOの表価格¥3,024とAmazon代替価格¥4,980は混ぜない。代替時の差額+¥1,956はXIAO節だけに記し、本番用計¥65,337や合計¥75,010へは反映しない。
10. 代替経路を実際に選ぶ場合は合計を再計算する。この資料の分類金額は現行表価格のままで、調達経路の決定ではない。
11. アクリル球は12/24-12/25発送予定表示（12/19再確認）である。材料2巻は購入対象外なので、材料店の発送期限は購入判断に使わない。
12. D24V22F5/F6は現行CAD適合品で、問題は機械適合ではなく国内発送の調達である。RobotShop Japanは[配送ポリシー](https://jp.robotshop.com/policies/shipping-policy)で日本倉庫発送・国内配送関税なしと明示する。F6¥3,924はオンデマンドで注文できる国内事業者取り寄せ候補だが確約在庫ではない。F5¥5,805は近日再入荷予定で注文できず、国内発送未確認である。TMEは海外発送なので国内発注条件では使わない。
13. マルツ取り寄せのD30V30F5（17.8×20.3×9mm、5V 3.4A、逆電圧保護、6,727円）は品質と電気仕様を満たす国内事業者取り寄せ候補だが、ピン配置・実装穴・端子/配線の曲げ余裕を含む機械適合が未検証なので代替保留である。確認できるまで購入行へ入れない。
14. 大型のD24V90F5（40.6×20.3mm）とD24V150F6（43.2×31.8mm）は現行枠へ取り付けられず、再設計が必要である。PR #48のCADでは現行品の球殻余裕2.56mmに対し、同位置置換では5Vが3.40mm、6Vが8.78mm球殻を超え、両方がDRV8833、6VはVL53L4CDにも干渉する。90度回転しDRV8833を移した配置例では基板同士は収まるが、58×24mm支持板を53.6×71.4mm部品配置に合わせた切り欠き付きまたは分割式へ変える必要があり、電源2枚とDRVの合成重心は18.8mm上がる。付属端子なしの[5V公式寸法](https://www.pololu.com/product/2866?print=1)と[6V公式寸法](https://www.pololu.com/product/2882?print=1)では再配置例の6V基板と球殻のすき間が3.32mmだが、端子と配線の曲げ余裕は未確認である。したがって大型2枚は推奨せず、17.8mm角級の国内調達を優先する。
15. 国内発送候補の円建て分はTMEを除き¥74,349だが、そのうち在庫と国内発送元を確認できた分は¥48,189だけである。取り寄せ・発送可否未確認分は¥17,125、Amazonで出品者発送かつ発送元不明な分は¥9,035で、未確認分は国内確定小計へ含めない。

## 案内済み・本番用・実寸実測用の重複なし分類（12/19 T4最終反映）

前提は予備なし1台分、品質優先。「本番用」は現行の2輪差動+マスト首振り+磁気頭で必要な型番という意味で、発注許可ではない。実測用は本番で使える同じ実物を1回だけ数え、二重加算しない。

| 区分 | 金額 | 内容 | 判断 |
|---|---:|---|---|
| 先行9品+実測追加8品 | **¥21,911** | 先行9品¥12,238（球殻、N16R8、IMU、PCB32-73、低背ヘッダ、アンプ、スピーカー、固定バンド、接着剤）+静的実測3品¥2,232（Pololu駆動輪、N35磁石、PTFEドット）+実寸走行・停止実測用5品¥7,441 | 案内済み/実測用のまとめ。3Dプリンタ材料とプリンタ本体は購入対象外。 |
| 追加本番用24行 | **¥53,099** | 駆動/センサー/頭部電子、首振りサーボ、電池、充電、電源、コネクタ、小物、バラスト、通用ねじ | 実寸走行・停止実測の前提となる本体電装と頭部/電源系。調達経路が未決のものは下表で現時点の購入先を示す。 |
| 参考: 本番用計 | **¥65,337** | 先行9品¥12,238+追加本番用¥53,099 | 実測用を含まない。発注許可ではない。 |
| 参考: 実測関連計 | **¥9,673** | 静的実測3品¥2,232+実寸走行・停止実測用5品¥7,441 | 実測用1台分。本番採用と最終機構承認は保留する。 |
| 総計 | **¥75,010** | 21,911+53,099。別集計では65,337+9,673 | 購入表の現行合計と一致。送料と調達経路差額は含まない。 |

T4最終結果が実測用に購入可とする6品のうち、駆動輪+磁石¥1,252は静的実測3品へ計上済みである。したがって新たに別枠で必要なのは残り5品¥7,441だけである。PTFEドット¥980はT4の6品に入らないが、マストキャップ/頭部滑りの静的実測に使う。実測関連の重複なし金額は静的3品¥2,232+動的追加5品¥7,441=¥9,673である。このうちT4が列挙する6品は駆動輪+磁石¥1,252とMG12・軸受・両ピン¥6,661で¥7,913、MG12適合ハーネス¥780を含む実寸動作に必要な現行候補の合計は¥8,693である。

首振りサーボとそのM2固定ねじ/ナットは本番用に入れる。頭部保持シミュレーションは駆動輪・磁石・回転マストの成立条件を変えても、2輪差動+首振りサーボという構成前提とHS-5065MGの必要性は変えないためである。実寸走行・停止実測用5品はMG12と回転マストの実物応答を測るためのもので、これらだけでは完走しない。本体電装、電源、首振りサーボ、構造材が揃うことを前提にする。

### 追加本番用24行の現時点の購入先

| 品目 | 発注数 | 表小計 | 現時点の購入先と在庫/納期 |
|---|---:|---:|---|
| Pololu DRV8833 Dual Motor Driver Carrier | 1 | ¥1,999 | [スイッチサイエンス](https://www.switch-science.com/products/1636)。スイッチサイエンス在庫24（12/17確認）。2輪差動を変えない限り必要。 |
| Pololu VL53L4CD ToF距離センサー | 3 | ¥9,174 | [スイッチサイエンス](https://www.switch-science.com/products/9913)。スイッチサイエンス在庫48（12/17確認）。3個必要。 |
| Waveshare ESP32-S3-Touch-LCD-1.28 | 1 | ¥3,995 | [RobotShop Japan](https://jp.robotshop.com/products/waveshare-esp32-s3-development-board-w-128-round-touch-lcd-compact-size-accelerometer-gyroscope) / [Amazon代替](https://www.amazon.co.jp/waveshare/dp/B0CM68M8LR)。年内ならAmazon代替¥8,255・残20・12/30-1/2配送表示（12/19確認）。RobotShopは近日再入荷予定。表価格との差額は+¥4,260で合計へ反映しない。 |
| Seeed Studio XIAO ESP32S3 Sense | 1 | ¥3,024 | [Seeed日本公式](https://jp.seeedstudio.com/XIAO-ESP32S3-Sense-p-5639.html) / [Amazon代替（ヘッダ未実装）](https://www.amazon.co.jp/dp/B0C69FFVHH)。年内ならAmazonヘッダ未実装B0C69FFVHH ¥4,980、在庫あり、通常12/21・最速12/20表示（12/19確認）。表価格との差額は+¥1,956で合計へ反映しない。 |
| Hitec HS-5065MG デジタルミニサーボ | 1 | ¥5,962 | [RC Japan](https://www.rcjapan.net/index.php?cPath=251_364_700&main_page=product_info&products_id=19853) / [即納時はマルツ](https://www.marutsu.co.jp/pc/i/2330054/)。2輪差動+首振りサーボの構成前提で必要。頭部保持シミュレーションの成否でサーボ自体は変わらない。マルツ即納4だが¥8,745、RC Japanは表価格¥5,962で5-7営業日（12/19確認）。 |
| KEEPPOWER P1832J 18650 3200mAh 保護回路付き 2本組 | 1組=2本 | ¥2,780 | [楽天/ユタカパワーバッテリー](https://item.rakuten.co.jp/yutaka-battery/18650_p1832j_3200mah_2/)。楽天店舗は1-2日発送表示だが年末日程は未確認。 |
| Keystone 1047 18650×2 solder-lugホルダー | 1 | ¥2,222 | [マルツ](https://www.marutsu.co.jp/pc/i/10245736/)。マルツはDigiKey在庫396、5営業日程度（12/17確認）。 |
| AMASS XT30U-M + XT30U-F | 1組 | ¥260 | [XT30U-M/マルツ](https://www.marutsu.co.jp/pc/i/1359456/) / [XT30U-F/マルツ](https://www.marutsu.co.jp/pc/i/1359455/)。マルツ在庫表示。 |
| マリンテック ILF-18-5A 平型ヒューズホルダー 5A付き | 1 | ¥824 | [モノタロウ](https://www.monotaro.com/p/6239/1808/) / [マリンテック直販](https://marintec.jp/products/fuses-and-fuse-holders-003)。モノタロウは1/12までを目安に順次出荷へ悪化（12/19確認）。年内に必要なら直販¥770を使うが、checkoutで在庫/発送日は未確認。 |
| XTAR PB2SL V2 18650対応USB-C充電器 | 1 | ¥3,528 | [Amazon](https://www.amazon.co.jp/dp/B08TQVMXZH)。Amazon残17、通常12/21配送表示（12/19確認）。 |
| Pololu D24V22F5 5V 2.5A降圧レギュレータ | 1 | ¥5,805 | [RobotShop Japan](https://jp.robotshop.com/products/pololu-5v-25a-step-down-voltage-regulator-d24v22f5) / [TME](https://www.tme.com/jp/ja/details/pololu-2858/)。現行CAD適合。RobotShopは近日再入荷予定で注文できず、国内発送未確認。TMEは82個だが海外発送なので国内発注条件では使わない。 |
| Pololu D24V22F6 6V 2.5A降圧レギュレータ | 1 | ¥3,924 | [RobotShop Japan](https://jp.robotshop.com/products/pololu-6v-25a-step-down-voltage-regulator-d24v22f6) / [TME](https://www.tme.com/jp/ja/details/pololu-2859/)。現行CAD適合。RobotShopはオンデマンドで注文できる国内事業者取り寄せ候補（日本倉庫発送・国内配送関税なし）だが確約在庫ではない。TMEは2個だが海外発送なので国内発注条件では使わない。 |
| DATA POWER DTP502035(PHR) 3.7V 300mAh LiPo | 1 | ¥1,087 | [マルツ](https://www.marutsu.co.jp/pc/i/1559500/) / [千石](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-5GHG) / [仕様PDF](https://www.marutsu.co.jp/contents/shop/marutsu/datasheet/spe-01-DTP502035%28PHR%29-300mah-3.7v-en-1.0ver-1.pdf)。マルツ即納0・営業所4箇所（12/19確認）。年内なら千石¥1,210の在庫拠点秋葉原/大阪を優先確認。表価格との差額は+¥123。 |
| Adafruit Micro Lipo - USB LiIon/LiPoly charger v1 ID:1304 | 1 | ¥1,683 | [共立エレショップ](https://eleshop.jp/shop/g/gE38111/)。共立は在庫5（12/17確認）。 |
| Adafruit JST-PH 2-Pin SMT Right Angle Breakout Board 1862 | 1 | ¥393 | [マルツ](https://www.marutsu.co.jp/pc/i/25641686/) / [Adafruit](https://www.adafruit.com/product/1862)。マルツはDigiKey在庫58、5営業日程度（12/17確認）。 |
| Molex PicoBlade 1.25mmピッチ 2ピンコネクタ付きハーネス | 1 | ¥275 | [スイッチサイエンス](https://www.switch-science.com/products/3881)。スイッチサイエンス在庫100+（12/17確認）。 |
| SUNCO 極薄NSローヘッド ステンレス M2×8 | 8個 | ¥792 | [ミスミ](https://jp.misumi-ec.com/vona2/detail/221303783818/)。ミスミ在庫品だが年末出荷日程は未確認。 |
| 100kΩ/33kΩ/10kΩ/220Ω抵抗、0.1µFセラミックコンデンサ、ピンヘッダ、AWG18-24配線、熱収縮チューブ | 1式 | ¥1,751 | 秋月・オヤイデで揃う。具体品番は [order-checklist-2026-12-19.md](order-checklist-2026-12-19.md) の小物明細に固定。 |
| 鉛板 0.8×50×300mm | 1 | ¥988 | [ねじナビ](https://neji-navi.com/products/list?category_id=230701)。ねじナビ在庫品は14時まで当日出荷案内。年末日程は未確認。 |
| M2×10 (+)ナベ頭小ねじ ステンレス 4本パック | 1パック | ¥98 | [モノタロウ](https://www.monotaro.com/p/1460/3411/)。HS-5065MGを本番用とするための固定小物。ブラケット形状が変わってもM2固定ねじは使う。 |
| M2 六角ナット UNT-02 50個 | 1袋 | ¥1,428 | [モノタロウ](https://www.monotaro.com/p/1148/5784/)。HS-5065MGを本番用とするための固定小物。薄型寸法を確認済みのものを使う。 |
| M2×6 (+)ナベタッピンねじ 2種溝なしB-0形 ステンレス 50本パック | 1パック | ¥593 | [モノタロウ](https://www.monotaro.com/p/4172/5196/)。モノタロウ翌々日（12/17確認）。 |
| M3×10 皿頭小ねじ SUS 4本入り | 2袋=8本 | ¥196 | [モノタロウ](https://www.monotaro.com/p/1460/2711/)。モノタロウ当日（12/17確認）。 |
| M3 六角ナット Y812-0003 50個入り | 1袋 | ¥318 | [モノタロウ](https://www.monotaro.com/p/2529/0477/)。モノタロウ当日（12/17確認）。 |

5V代替の検証候補: [Pololu D30V30F5 / POLOLU-4892](https://www.marutsu.co.jp/pc/i/3589428/)（[Pololu公式](https://www.pololu.com/product/4892)）はマルツ取り寄せ先在庫25・4営業日程度（2026-12-18 9:00表示）、6,727円、17.8×20.3×9mm、5V 3.4A、逆電圧保護である。品質と電気仕様は要件を満たすが、ピン配置・実装穴・端子/配線の曲げ余裕を含む機械適合が未検証なので代替保留であり、確認できるまで購入行に入れない。同じ中心で17.8mmをx、20.3mmをzへ置いた単純な角部包絡では球殻余裕が現行2.56mmから約1.09mmへ減る。x+1.0mm、z+0.5mmへ寄せる例では約1.82mmと計算できるが、DRV隙間・キャリア端・配線を含む正式確認が必要である。

### 静的実測3品の現時点の購入先

| 品目 | 発注数 | 表小計 | 現時点の購入先と在庫/納期 |
|---|---:|---:|---|
| Pololu Wheel 32×7mm Pair White | 1組=2個 | ¥812 | [スイッチサイエンス](https://www.switch-science.com/products/1786)。タイヤ荷重-変位、接触斑、タイヤ/アクリル摩擦、床転がり抵抗の実測に使う。スイッチサイエンス在庫12（12/17確認）。 |
| ネオジム磁石 N35 φ15×3mm MNT0578 | 4 | ¥440 | [マグテック](https://www.magtec.co.jp/shop/products/detail/12754)。法線力、横剛性、角度依存性の実測に使う。マグテックは12/24が年内最終出荷。 |
| X-raypad Jade Speed Mouse Skates Universal 0.8mm PTFE Dots φ6.5mm 40個入 | 1 | ¥980 | [fumoshop](https://www.fumoshop.com/products/x-raypad-mouse-skates-jade-uni-dots-08)。マストキャップ実接触荷重配分と頭部滑り摩擦の実測に使う。fumoshop在庫あり（12/17確認）。 |

### 年内優先の経路判断

価格より年内入手を優先する場合の現時点の判断は次の通り。いずれも同じ型番か現行設計に合うものを選び、発注許可ではない。

| 部品 | 年内優先の経路 | 表価格との差額 | 理由 |
|---|---|---:|---|
| XIAO ESP32S3 Sense | [Amazon B0C69FFVHH](https://www.amazon.co.jp/dp/B0C69FFVHH) ¥4,980 | +¥1,956 | 現行頭部に合うヘッダ未実装品で、在庫と12/20-12/21配送表示がある唯一の確認済み経路。 |
| 丸型表示基板 | [Amazon](https://www.amazon.co.jp/waveshare/dp/B0CM68M8LR) ¥8,255 | +¥4,260 | RobotShopは再入荷待ち。Amazonは残20で12/30-1/2配送表示。 |
| D24V22F5/F6 | F6はRobotShopオンデマンド、F5は再入荷待ち | F6は3,924円、F5参考5,805円 | 両方とも現行CAD適合。RobotShop Japanは[配送ポリシー](https://jp.robotshop.com/policies/shipping-policy)で日本倉庫発送・国内配送関税なしと明示するので、F6は確約在庫と分けた国内事業者取り寄せ候補。F5は注文できず国内発送未確認。TMEは海外発送なので使わない。D30V30F5は機械検証待ち、大型代替は再設計必要で推奨しない。 |
| 頭部LiPo | [千石](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-5GHG) ¥1,210 | +¥123 | マルツ即納0。千石は秋葉原/大阪の在庫拠点表示。checkoutで発送可否を確認する。 |
| 首振りサーボ | [マルツ](https://www.marutsu.co.jp/pc/i/2330054/) ¥8,745 | +¥2,783 | RC Japanは¥5,962だが5-7営業日で年始化しやすい。マルツは12/21出荷予定、即納4。同じHS-5065MGなので品質差はない。 |
| ヒューズホルダー | [マリンテック直販](https://marintec.jp/products/fuses-and-fuse-holders-003) ¥770 | -¥54 | モノタロウは1/12までを目安に順次出荷。直販はcheckoutで在庫/発送日を確認できた場合だけ使う。 |

上記経路をすべて選んだ場合、円建てで計算できる差額の合計は **+¥9,068** である。これは表価格へ混ぜず、TMEの為替・国際配送・関税、各店送料、直販の送料を含まない。価格優先なら丸型表示・レギュレータ・サーボは年始の国内在庫を待つ選択肢がある。

### 実寸走行・停止実測用5品の現時点の購入先

| 品目 | 発注数 | 表小計 | 現時点の購入先と在庫/納期 |
|---|---:|---:|---|
| 秋月 MG12A06E-060310-50 エンコーダ付きギアモーター 6V 50:1 | 2 | ¥4,600 | [秋月電子](https://akizukidenshi.com/catalog/g/g130984/) / [仕様PDF](https://akizukidenshi.com/goodsaffix/MG12A06E-060310-50_2504.pdf)。実モーターの駆動・停止応答が必要。4輪fallbackでも同じモーターを使う。秋月購入可能数520（12/17確認）。 |
| ZH1.5mm 6P - 2.54mmジャンパ変換ケーブル 300mm CB-ZH1.5-P300 | 2 | ¥780 | [Amazon](https://www.amazon.co.jp/CB-ZH1-5-P300/dp/B0H2RVB5Y3)。MG12へ適合する実測用ハーネス。Amazon残3、12/24-12/25配送表示（12/19確認）。 |
| NTN 6800ZZ 深溝玉軸受 10×19×5mm | 2 | ¥1,296 | [モノタロウ](https://www.monotaro.com/p/0032/9831/)。実寸mast回転系での結合・ヨー抵抗・駆動試験に必要。 |
| M3×16 SUS304 (+)ナベ小ねじ 6本パック | 1パック | ¥172 | [モノタロウ](https://www.monotaro.com/p/7977/0287/)。mast固定の実測治具に必要。 |
| 平行ピン B種h7 S45C 3×18mm 17本パック | 1パック | ¥593 | [モノタロウ](https://www.monotaro.com/p/4215/3081/)。実寸モーター結合と駆動試験に必要。 |

この5品は実測用1台分で、本番採用と最終機構承認を確定する意味ではない。Pololu駆動輪とN35磁石は静的実測3品へ計上済みなので、この表へ重複して入れない。実寸で走らせるには追加本番用のDRV8833、N16R8本体基板、IMU、電源、配線、首振りサーボと、先行9品および研究室プリンタで印刷した構造材が必要である。

## 在庫・納期で注意する部品

| 部品 | 確認状況 | 購入判断への影響 |
|---|---|---|
| XIAO ESP32S3 Sense | [Seeed日本公式](https://jp.seeedstudio.com/XIAO-ESP32S3-Sense-p-5639.html)は中国/米国/ドイツ倉庫ともOUT_OF_STOCK、[スイッチサイエンス](https://www.switch-science.com/products/8969)は在庫0、[千石](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-65UX)は欠品中、[マルツ](https://www.marutsu.co.jp/pc/i/43694169/)はDigiKey在庫0・4週間、[RobotShop](https://jp.robotshop.com/products/seeedstudio-xiao-esp32s3-sense-w-wifi-ble-ov2640-mic-8mb-iot-embedded-ml)は在庫なし。[Amazonヘッダ未実装 B0C69FFVHH](https://www.amazon.co.jp/dp/B0C69FFVHH)は在庫あり、¥4,980、Amazon発送/Leverage-販売、通常12/21・最速12/20表示（12/19再確認）。[Amazonヘッダ付き B0DRNW6KMG](https://www.amazon.co.jp/dp/B0DRNW6KMG)は¥5,980だったが、下記の適合判断で除外する。 | 現行頭部に合うことが確認できた年内候補はB0C69FFVHH。表価格¥3,024とAmazon代替¥4,980を混ぜず、差額+¥1,956は代替経路を選ぶ場合だけ使う。技適・カメラ・出品者差の確認条件は下記のとおり。 |
| 丸型表示基板 | [RobotShop](https://jp.robotshop.com/products/waveshare-esp32-s3-development-board-w-128-round-touch-lcd-compact-size-accelerometer-gyroscope)は近日再入荷予定。[Amazon](https://www.amazon.co.jp/waveshare/dp/B0CM68M8LR)は残り20、¥8,255、12/30-1/2配送表示（12/19再確認）。[Waveshare直販](https://www.waveshare.com/esp32-s3-touch-lcd-1.28.htm)は$20.99表示だが国際配送の年内到着は未確認。 | RobotShop前提¥3,995では年内調達できない可能性が高い。代替経路は価格差と到着不确定性が大きい。 |
| D24V22F5/F6 | RobotShopの[D24V22F5](https://jp.robotshop.com/products/pololu-5v-25a-step-down-voltage-regulator-d24v22f5)は近日再入荷予定、[D24V22F6](https://jp.robotshop.com/products/pololu-6v-25a-step-down-voltage-regulator-d24v22f6)はオンデマンド。TMEは[D24V22F5 82個](https://www.tme.com/jp/ja/details/pololu-2858/)、[D24V22F6 2個](https://www.tme.com/jp/ja/details/pololu-2859/)。TME配送は2-4営業日目安、3kgまで$19.90+関税。 | F6は国内事業者取り寄せ候補、F5は国内発送未確認。大型代替は現行枠不適合で再設計が必要。 |
| HS-5065MG | [マルツ](https://www.marutsu.co.jp/pc/i/2330054/)は12/19時点で即納4個。[RC Japan](https://www.rcjapan.net/index.php?cPath=251_364_700&main_page=product_info&products_id=19853)は5-7 business days。 | 年内優先ならマルツ¥8,745・+¥2,783、価格優先ならRC Japan¥5,962だが5-7営業日で年始化しやすい。 |
| 頭部LiPo DTP502035 | [マルツ](https://www.marutsu.co.jp/pc/i/1559500/)は即納0、営業所4箇所（12/19再確認）、納期問合せ。[千石](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-5GHG)は在庫拠点 秋葉原/大阪表示、¥1,210。 | マルツ即納ではない。千石は checkout で実在庫と発送可否を確認する必要がある。 |
| MAX98357A | [マルツ](https://www.marutsu.co.jp/pc/i/3622062/)は取寄先在庫6（2026/11/05 9:00表示）、4営業日程度。[千石](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-5BNZ)は在庫拠点 秋葉原、¥1,400。 | 千石が実在庫ならマルツより安く早い可能性がある。checkout確認が必要。 |
| Keystone 1047 | [マルツ](https://www.marutsu.co.jp/pc/i/10245736/)はDigiKey在庫396、5営業日程度。 | 5営業日なら年末直前になる。代替の国内即納は見つからなかった。 |
| JST-PH breakout | [マルツ](https://www.marutsu.co.jp/pc/i/25641686/)はDigiKey在庫58、5営業日程度。 | 小物だが海外取寄せ。年始化しやすい。 |
| ILF-18-5A | [モノタロウ](https://www.monotaro.com/p/6239/1808/)は入荷遅れで1月12日までを目安に順次出荷（12/19再確認）。[マリンテック直販](https://marintec.jp/products/fuses-and-fuse-holders-003)はILF-18-5Aを¥770で表示。 | モノタロウは1/12で年内調達できない。直販はcheckoutで在庫と発送日を確認する。 |
| アクリルドーム | [アクリ屋](https://www.acry-ya.com/products/detail/126/)は12/24-12/25発送予定表示（12/19再確認）。発送予定日は確約ではない。 | 寸法が変わらない球殻だが、正式注文後の製作/発送なので早い判断が必要。 |
| スピーカー | [共立](https://eleshop.jp/shop/g/gG9H12C/)は店舗取扱品、納期最短2-3日、在庫数は問合せ。 | 安いが個数未確認。問合せはしないので、購入時に在庫確認が必要。 |
| IMU | [Strawberry Linux](https://strawberry-linux.com/catalog/items?code=42688)は12/17現在の注文フォーム表示。在庫数は非公開。年末年始日程は未確認。 | 在庫切れ表示ではないが確証は弱い。 |
| ZHモーターハーネス | [Amazon](https://www.amazon.co.jp/CB-ZH1-5-P300/dp/B0H2RVB5Y3)は残り3、12/24-12/25配送表示（12/19再確認）。 | 2本必要なので残り3は薄い。MG12の実寸走行・停止実測に必要な適合ハーネス。 |
| XTAR充電器 | [Amazon](https://www.amazon.co.jp/dp/B08TQVMXZH)は残り17、通常12/21配送表示（12/19再確認）。 | 現時点では比較的入手しやすい。 |

## XIAO ESP32S3 Senseの適合判断

[現行頭部CAD](../cad/generate_head_parts.py)は、XIAO本体+拡張基板を22.5×19.0×8.8mm、中心z=16.0のenvelopeで扱い、カメラだけをFPCで前面へ出す。XIAO下端はz=11.6、DTP502035 LiPo envelopeの上面はz=10.9で、公称隙間は0.7mmしかない。Seeed公式3Dモデルを計測すると、カメラを外したヘッダなしstackの最大高さは約8.75mmで、この8.8mm envelopeと一致する。一方、[標準的な2.54mmピンヘッダ](https://xemstudio.com/objects/pin-headers-2.54mm/)は短いはんだ側でも約3mm基板下面へ出る。AmazonのB0DRNW6KMG商品写真でも2列のピンが基板下面へ数mm出ている。商品固有のピン突出量は公開されていないが、0.7mm未満である根拠はない。したがって、ピン付き個体はLiPo envelopeへ侵入すると判断し、露出ピンによる短絡リスクもある。

| 候補 | 判定 | 公開情報の根拠 | 受入確認 |
|---|---|---|---|
| [Amazon B0C69FFVHH](https://www.amazon.co.jp/dp/B0C69FFVHH)（113991115-FA、ヘッダ未実装） | 現行頭部に合う年内候補 | AmazonはMfr P/N 113991115-FAで、商品写真はカスタネーション穴のみでピンなし。12/19確認では在庫あり、¥4,980、Amazon発送/Leverage-販売、通常12/21・最速12/20表示。[DigiKeyの113991115](https://www.digikey.jp/ja/products/detail/seeed-technology-co-ltd/113991115/18724504)もヘッダ未実装の同系統型番で、ヘッダなしが標準形であることを裏付ける。[技適217-230892](https://fccid.io/giteki/217-230892)は型式へ`XIAO-ESP32-S3-Sense`を含む。 | 出品者はSeeed公式ではないため、正規品と個体の技適表示を確認する。OV2640/OV3660/OV5640のどれが届いても、初回起動でsensor PIDと最初のJPEGを確認し、カメラ外形とマイク位置をCAD前提へ照合する。 |
| [Amazon B0DRNW6KMG](https://www.amazon.co.jp/dp/B0DRNW6KMG)（102010635-FA、pre-soldered） | 現行頭部にそのまま使う候補から除外 | pre-solderedで、写真のピン突出と標準ヘッダ寸法から0.7mm隙間へ入らない。¥5,980でも適合しない。 | 使わない。ピン除去や絶縁は加工/設計変更であり、この資料の候補にしない。 |
| [Seeed日本公式](https://jp.seeedstudio.com/XIAO-ESP32S3-Sense-p-5639.html) / 国内販売店 | 型番としては適合だが年内入手経路を確認できない | 公式は全倉庫OUT_OF_STOCK。DigiKeyは0で2027/2/12入荷予定表示、スイッチサイエンス/千石/RobotShopは在庫なし、マルツ即納0。 | 年内の確実な在庫は確認できなかった。 |

価格の扱い: 表価格¥3,024は購入表の分類合計用で変えない。B0C69FFVHHを使う場合の代替価格は¥4,980、差額は+¥1,956である。この差額は代替経路の判断だけに使い、本番用計¥65,337や合計¥75,010へは反映しない。B0DRNW6KMGの¥5,980は適合しないため差額計算に使わない。

カメラ仕様はAmazonのOV2640文言だけでは確定しない。[Seeed公式pre-solderedページ](https://jp.seeedstudio.com/Seeed-Studio-XIAO-ESP32S3-Sense-Pre-Soldered-p-6335.html)はOV2640/OV3660移行、[Seeed Wiki](https://wiki.seeedstudio.com/xiao_esp32s3_getting_started/)はOV5640/OV3660移行を示す。現行ファームと設計は3種を除外せず、sensor PIDと最初のJPEGを初回起動で確認する方針なので、カメラロット差は受入確認項目であり、ピン付き除外の主理由ではない。

## 店別の年末年始情報

| 店 | 2026/2027年の確認結果 | 対象部品の状態 |
|---|---|---|
| モノタロウ | [2026/12/15案内](https://www.monotaro.com/main/news/n/3226/): 年内最終出荷12/28。12/28 17時以降と12/29-1/3注文は1/4出荷。当日出荷以外・メーカー直送は1/4または1/5以降順次。 | 6800ZZ当日、M2×10当日、M3×10当日、M3ナット当日、接着剤当日・残97、M3×16翌々日、M2×6翌々日。ヒューズは1/12目安で年内不可。 |
| マグテック | [冬季休業](https://www.magtec.co.jp/news/20261203-01/): 12/25午後-1/4休業、年内最終出荷12/24、1/5通常再開。[12/18午後臨時休業](https://www.magtec.co.jp/news/20261204-01/)で終日出荷停止。 | N35磁石は実測用候補。年内最終出荷は12/24。 |
| 秋月電子 | 公式Xの引用検索では12/30-1/3休業、1/4 11:00通常営業。八潮店は12/28-1/5休業、1/6営業。直販サイト上の同一案内は検索できなかったため、checkout/店頭表示で再確認する。 | MG12は通販購入可能数520、低背ヘッダは在庫あり（秋葉原6、八潮4）。MG12は実測用（本番保留）。 |
| 共立エレショップ | [休業カレンダー](https://eleshop.jp/AD/cal/eleshop.html)は12/30と12/31を赤字、1/4以降は通常日表示。土日祝も赤字。 | スピーカーは店舗取扱・最短2-3日、在庫数問合せ。Micro Lipo chargerは在庫5。 |
| アクリ屋 | 商品ページは12/24-12/25発送予定（12/19再確認）。[配送案内](https://www.acry-ya.com/guide/delivery/)は正式注文後1-2週間が目安で確約ではない。年末年始の明示日程は確認できなかった。 | ドーム2個。12/24-12/25発送予定表示（12/19再確認）。発送予定は動的表示なので注文時に再確認。 |
| スイッチサイエンス | 2026/2027年末年始案内は見つからなかった。[通常配送](https://www.switch-science.com/policies/shipping-policy)は営業日14時まで当日発送を努める。 | DRV8833在庫24、VL53L4CD在庫48、Pololu白ホイール在庫12、PicoBladeハーネス100+。ホイールは実測用候補。 |
| マルツ | 2026/2027年末年始案内は見つからなかった。2025/2026案内は使わない。商品ページの現在表示だけを使う。 | HS-5065MG即納4。PCB32-73即納30。XT30U-M 920、XT30U-F 1743。1047とJST breakoutは5営業日。頭部LiPo即納0。 |
| 千石電商 | [通販案内](https://www.sengoku.co.jp/mod/sgk_cart/cart.php)は年末年始を除く、当日注文13時まで。2026/2027の正確な休業日程は未確認。 | 本体Waveshareは在庫拠点秋葉原。MAX98357Aと頭部LiPoも在庫拠点表示。XIAOは欠品中。 |
| Amazon | 店舗全体の年末保証はない。商品ページの配送日表示だけを使う。 | XIAOピンなしB0C69FFVHHは在庫表示・通常12/21/最速12/20（12/19再確認）、ピン付きB0DRNW6KMGは候補外。表示基板残20、XTAR残17、ZHハーネス残3。 |
| ヨドバシ | [配達案内](https://www.yodobashi.com/ec/support/beginner/delivery/)は商品ページ表示優先、混雑で遅れる場合あり。 | 結束テープは在庫あり。配達日は商品ページ表示に従う。 |
| 楽天/ユタカパワーバッテリー | 商品ページは1-2日以内発送予定（店舗休業日を除く）、平日15時まで即日発送。年末年始の個別日程は未確認。 | KEEPPOWER 18650は在庫表示。 |
| ふもっふのおみせ | [ガイド](https://www.fumoshop.com/pages/shopping-guide)は土日祝・年末年始は発送停止、正確な2026/2027日程は未確認。 | PTFEドット在庫あり。静的実測用候補。 |
| ねじナビ | [納期案内](https://www.neji-navi.com/contents/guide)は在庫品14時まで当日出荷、正確な2026/2027年末日程は未確認。 | 0.8mm鉛板¥988はカート投入表示。在庫数は非公開。 |
| Strawberry Linux | [FAQ](https://strawberry-linux.com/faq-ans?id=1798955)は通常2-3日内に出荷できない場合は連絡、年末年始はページ上部掲載。2026/2027日程は未確認。 | IMUは注文フォーム表示。 |
| Seeed | [FAQ](https://support.seeed.cc/portal/en/kb/articles/how-long-does-it-take-for-orders-to-get-sent)は在庫品1-3営業日。休暇時は個別通知。2026/2027年末の具体日程は未確認。 | XIAOは全倉庫OUT_OF_STOCK。 |
| RobotShop Japan | [配送ポリシー](https://jp.robotshop.com/policies/shipping-policy)は通常24営業時間以内処理、在庫なしは商品ページ表示。年末日程は未確認。 | 表示基板とD24V22F5は再入荷待ち、D24V22F6はオンデマンド。 |
| RC Japan | 公開カレンダーに2026/2027年末の休業イベントは見つからなかった。未確認として扱う。 | HS-5065MGは5-7 business days。 |
| TME | [購入方法/輸送の方法とコスト](https://www.tme.com/jp/ja/how-to-buy/)は標準2-4営業日、3kgまで$19.90+関税。年末年始の確約はない。 | D24V22F5は82、D24V22F6は2（12/19再確認）。 |
| ミスミ | [営業日案内](https://jp.misumi-ec.com/userguide/ec/calender/)は年末年始は通常より出荷に日数がかかる場合ありとだけ確認。商品ページは在庫品1日目当日出荷可能。 | M2×8キャリアねじ。正確な年末日程は未確認。 |

## 使い方

1. 年内に進めるなら、先行9品+実測追加8品¥21,911と、追加本番用のうちXIAO、丸型表示、頭部LiPo、首振りサーボ、ヒューズの調達経路を先に決める。D24V22F6は国内事業者取り寄せ候補、D24V22F5は国内発送未確認の待つものへ分ける。研究室プリンタの材料とプリンタ本体は購入対象外。
2. 実寸走行・停止実測を年内へ準備するなら、動的追加5品¥7,441を静的実測3品とは別枠で数える。駆動輪と磁石は静的実測3品へ計上済みなので二重加算しない。
3. 実測用（本番保留）は本番採用の確定ではない。実測品を本番用へ転用しても追加購入として二重加算しない。印刷承認と実機操作承認は別である。
4. 表価格と代替経路の差額は混ぜない。XIAO+¥1,956、丸型表示+¥4,260、頭部LiPo+¥123、D24V22F5/F6はTMEが海外発送なので再計算しない。店別の一括購入チェックリストは [order-checklist-2026-12-19.md](order-checklist-2026-12-19.md) を使い、在庫と国内発送元を確認できた¥48,189と未確認分を分けて判断する。
