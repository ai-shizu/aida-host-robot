# AIDA 一括購入チェックリスト（2026-12-19）

予備なし1台分、品質優先。写真の手持ち品と3Dプリンタ材料を除いた購入表41行を、小物だけ購入可能な11行へ展開した国内発送チェックリスト49行。海外発送のD24V22F5/F6 2行は購入行へ入れない。購入操作はしていない。写真や個人情報は含めない。印刷設計条件としてのPETG/LW-PLA指定は変更しないが、材料とプリンタ本体は購入しない。

## 金額の見方

- 材料除外後の購入表基準合計: **¥75,010 + 送料**
- 国内発送経路の円建て確定分（海外発送TMEの2行を除く）: **¥74,349 + 各店送料**
- この金額には5V/6Vレギュレータが入らないため、これだけではロボットを完成できない。表価格の割当¥9,729は海外発送を避ける条件では未購入のままとし、国内発送で買える金額へ含めない。
- 実測用（本番保留）は7行¥8,693。走行・停止の実測用で、本番採用と最終機構承認の意味ではない。実測追加8品¥9,673に入るPTFEドットは静的実測にも使う本番品なので `確定` のままとし、7行へ入れず二重計上もしない。
- 手持ち品による削減額は¥0。UNO R4、ブレッドボード、AA電源、9gサーボ、HC-SR04、ULN2003系、小型DCモーターは実験限定で、本番品の代替にしない。

## 重複購入しないもの

Amazonを選ぶXIAOと丸型表示についてSeeed公式/RobotShopを追加しない。D24V22F5/F6は国内即納を確認できないため、TMEやRobotShopオンデマンドへ切り替えない。マルツを選ぶHS-5065MGについてRC Japanを追加しない。千石を選ぶ頭部LiPoについてマルツを追加しない。マリンテック直販を選ぶヒューズについてモノタロウを追加しない。

## Amazon — ¥17,543

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | Seeed Studio XIAO ESP32S3 Sense（113991115-FA、ヘッダ未実装） | 1 | ¥4,980 | 本番用 | [B0C69FFVHH](https://www.amazon.co.jp/dp/B0C69FFVHH)。ピン付きB0DRNW6KMGは買わない。表価格との差額+¥1,956。技適表示・sensor PID・最初のJPEGを受入確認。 |
| [ ] | Waveshare ESP32-S3-Touch-LCD-1.28 | 1 | ¥8,255 | 本番用 | [Amazon](https://www.amazon.co.jp/waveshare/dp/B0CM68M8LR)。RobotShopと二重購入しない。表価格との差額+¥4,260。 |
| [ ] | XTAR PB2SL V2 18650対応USB-C充電器 | 1 | ¥3,528 | 本番用 | [Amazon](https://www.amazon.co.jp/dp/B08TQVMXZH)。 |
| [ ] | ZH1.5mm 6P - 2.54mmジャンパ変換ケーブル 300mm CB-ZH1.5-P300 | 2 | ¥780 | 実測用（本番保留） | [Amazon](https://www.amazon.co.jp/CB-ZH1-5-P300/dp/B0H2RVB5Y3)。MG12実測用。 |

## 海外発送のため購入保留 — D24V22F5/F6

| 商品 | 数量 | 参考価格 | 扱い | リンク/注意 |
|---|---:|---:|---|---|
| Pololu D24V22F5 5V 2.5A降圧レギュレータ | 1 | US$36.01+国際配送/関税 | 海外発送のため購入保留 | [TME POLOLU-2858](https://www.tme.com/jp/ja/details/pololu-2858/)。国内発送を避ける条件では購入行に入れない。表価格の円建て割当は¥5,805。 |
| Pololu D24V22F6 6V 2.5A降圧レギュレータ | 1 | 約US$37+国際配送/関税 | 海外発送のため購入保留 | [TME POLOLU-2859](https://www.tme.com/jp/ja/details/pololu-2859/)。国内発送を避ける条件では購入行に入れない。表価格の円建て割当は¥3,924。 |

国内在庫の確認結果: RobotShopではD24V22F5が再入荷待ち、D24V22F6がオンデマンド、D24V25F5/F6も再入荷待ちまたはオンデマンドである。S18V20F6とD36V50F6も再入荷待ち表示だった。スイッチサイエンスで在庫表示のあるD24V90F5（40.6×20.3mm、¥6,723）とD24V150F6（43.2×31.8mm、¥19,001）は、現行電源キャリアの17.8mm角スロットへ寸法適合しないため、設計変更なしには購入候補へ入れない。したがって5V/6V電源だけは国内発送の一括購入が成立しない。

## マルツ — ¥13,556

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | MAX98357A搭載 I2Sオーディオモジュール SFE-DEV-14809 | 1 | ¥1,628 | 本番用 | [マルツ](https://www.marutsu.co.jp/pc/i/3622062/)。取寄納期をcheckoutで確認。 |
| [ ] | Hitec HS-5065MG デジタルミニサーボ | 1 | ¥8,745 | 本番用 | [マルツ](https://www.marutsu.co.jp/pc/i/2330054/)。RC Japanと二重購入しない。表価格との差額+¥2,783。 |
| [ ] | Keystone 1047 18650×2 solder-lugホルダー | 1 | ¥2,222 | 本番用 | [マルツ](https://www.marutsu.co.jp/pc/i/10245736/)。 |
| [ ] | タカチ PCB32-73 ガラスエポキシユニバーサル基板 32×73mm | 2 | ¥308 | 本番用 | [マルツ](https://www.marutsu.co.jp/pc/i/3658042/)。 |
| [ ] | AMASS XT30U-M + XT30U-F | 1組 | ¥260 | 本番用 | [XT30U-M](https://www.marutsu.co.jp/pc/i/1359456/) / [XT30U-F](https://www.marutsu.co.jp/pc/i/1359455/)。 |
| [ ] | Adafruit JST-PH 2-Pin SMT Right Angle Breakout Board 1862 | 1 | ¥393 | 本番用 | [マルツ](https://www.marutsu.co.jp/pc/i/25641686/)。 |

## 千石電商 — ¥3,710

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | Waveshare ESP32-S3-DEV-KIT-N16R8（SKU 28409、without header） | 1 | ¥2,500 | 本番用 | [千石電商](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-6L6R)。必ずwithout header。 |
| [ ] | DATA POWER DTP502035(PHR) 3.7V 300mAh LiPo | 1 | ¥1,210 | 本番用 | [千石電商](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-5GHG)。マルツと二重購入しない。表価格との差額+¥123。 |

## 秋月電子 — ¥5,485

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | MG12A06E-060310-50 エンコーダ付きギアモーター 6V 50:1 | 2 | ¥4,600 | 実測用（本番保留） | [秋月電子](https://akizukidenshi.com/catalog/g/g130984/)。 |
| [ ] | ロープロファイルピンヘッダー 1×40 8.5mm 2211S-40G-85 | 2 | ¥80 | 本番用 | [秋月電子](https://akizukidenshi.com/catalog/g/g102899/)。Waveshare付属20ピンは使わない。 |
| [ ] | カーボン抵抗 1/4W100kΩ CF25J100KB | 1袋100本入 | ¥200 | 本番用 | [秋月125104](https://akizukidenshi.com/catalog/g/g125104)。ADC分圧に1本使う。残りは最小販売単位によるもので設計予備ではない。 |
| [ ] | カーボン抵抗 1/4W33kΩ CF25J33KB | 1袋100本入 | ¥200 | 本番用 | [秋月125333](https://akizukidenshi.com/catalog/g/g125333)。ADC分圧に1本使う。 |
| [ ] | カーボン抵抗 1/4W10kΩ CF25J10KB | 1袋100本入 | ¥100 | 本番用 | [秋月125103](https://akizukidenshi.com/catalog/g/g125103)。DRV8833 nFAULT pull-upに1本使う。 |
| [ ] | カーボン抵抗 1/4W220Ω CF25J220RB | 1袋100本入 | ¥200 | 本番用 | [秋月125221](https://akizukidenshi.com/catalog/g/g125221)。サーボ信号直列抵抗に1本使う。 |
| [ ] | 積層セラミックコンデンサー 0.1μF50V X7R 2.54mmピッチ | 1個 | ¥10 | 本番用 | [秋月112670](https://akizukidenshi.com/catalog/g/g112670)。ADCノイズ低減。 |
| [ ] | ピンヘッダー 1×40 (40P) | 1個 | ¥35 | 本番用 | [秋月100167](https://akizukidenshi.com/catalog/g/g100167)。Pololuモジュール用。ESP32固定用低背ヘッダとは別。 |
| [ ] | 熱収縮チューブ(スミチューブC 黒) Φ3×0.2×1m | 1本 | ¥60 | 本番用 | [秋月106789](https://akizukidenshi.com/catalog/g/g106789)。 |

## オヤイデ — ¥946

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | UL1007 AWG18 切売り 赤・黒 | 各1m=2m | ¥286 | 本番用 | [オヤイデAWG18](https://shop.oyaide.com/products-ul1007-awg18-cut.html)。主電源。 |
| [ ] | UL1007 AWG20 切売り 赤・黒 | 各1m=2m | ¥198 | 本番用 | [オヤイデAWG20](https://shop.oyaide.com/products-ul1007-awg20-cut.html)。モーター電源分配。 |
| [ ] | UL1007 AWG22 切売り 赤・黒 | 各1m=2m | ¥132 | 本番用 | [オヤイデAWG22](https://shop.oyaide.com/products-ul1007-awg22-cut.html)。5V/6Vレール。 |
| [ ] | UL1007 AWG24 切売り 赤・黒・黄・緑・白・青 | 各1m=6m | ¥330 | 本番用 | [オヤイデAWG24](https://shop.oyaide.com/products-ul1007-awg24-cut.html)。信号線。 |

## スイッチサイエンス — ¥12,260

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | Pololu DRV8833 Dual Motor Driver Carrier | 1 | ¥1,999 | 本番用 | [スイッチサイエンス](https://www.switch-science.com/products/1636)。 |
| [ ] | Pololu VL53L4CD ToF距離センサー | 3 | ¥9,174 | 本番用 | [スイッチサイエンス](https://www.switch-science.com/products/9913)。 |
| [ ] | Molex PicoBlade 1.25mmピッチ 2ピンコネクタ付きハーネス | 1 | ¥275 | 本番用 | [スイッチサイエンス](https://www.switch-science.com/products/3881)。 |
| [ ] | Pololu Wheel 32×7mm Pair White | 1組=2個 | ¥812 | 実測用（本番保留） | [スイッチサイエンス](https://www.switch-science.com/products/1786)。 |

## Strawberry Linux — ¥1,320

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | ICM-42688-P 6軸センサーモジュール | 1 | ¥1,320 | 本番用 | [Strawberry Linux](https://strawberry-linux.com/catalog/items?code=42688)。 |

## 共立エレショップ — ¥2,167

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | 28mm角メタルコーンスピーカー 8Ω 2W LF-K2828B112A | 1 | ¥484 | 本番用 | [共立エレショップ](https://eleshop.jp/shop/g/gG9H12C/)。 |
| [ ] | Adafruit Micro Lipo - USB LiIon/LiPoly charger v1 ID:1304 | 1 | ¥1,683 | 本番用 | [共立エレショップ](https://eleshop.jp/shop/g/gE38111/)。 |

## 楽天/ユタカパワーバッテリー — ¥2,780

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | KEEPPOWER P1832J 18650 3200mAh 保護回路付き 2本組 | 1組=2本 | ¥2,780 | 本番用 | [楽天/ユタカパワーバッテリー](https://item.rakuten.co.jp/yutaka-battery/18650_p1832j_3200mah_2/)。 |

## ミスミ — ¥792

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | SUNCO 極薄NSローヘッド ステンレス M2×8 | 8個 | ¥792 | 本番用 | [ミスミ](https://jp.misumi-ec.com/vona2/detail/221303783818/)。 |

## アクリ屋 — ¥5,170+送料

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | アクリルドーム 外径150mm・厚さ2.5mm・フランジなし | 2 | ¥5,170 | 本番用 | [アクリ屋](https://www.acry-ya.com/products/detail/126/)。送料¥900程度は別。 |

## マグテック — ¥440

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | ネオジム磁石 N35 φ15×3mm MNT0578 | 4 | ¥440 | 実測用（本番保留） | [マグテック](https://www.magtec.co.jp/shop/products/detail/12754)。 |

## ねじナビ — ¥988

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | 鉛板 0.8×50×300mm | 1 | ¥988 | 本番用 | [ねじナビ](https://neji-navi.com/products/list?category_id=230701)。1.0mmへ変えない。 |

## ふもっふのおみせ — ¥980

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | X-raypad Jade Speed Mouse Skates Universal 0.8mm PTFE Dots φ6.5mm 40個入 | 1 | ¥980 | 本番用 | [fumoshop](https://www.fumoshop.com/products/x-raypad-mouse-skates-jade-uni-dots-08)。静的実測3品の1つだが本番品でもあるため `確定` とし、実測用（本番保留）7行へ入れず二重計上しない。 |

## モノタロウ — ¥5,133

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | NTN 6800ZZ 深溝玉軸受 10×19×5mm | 2 | ¥1,296 | 実測用（本番保留） | [モノタロウ](https://www.monotaro.com/p/0032/9831/)。 |
| [ ] | M2×10 (+)ナベ頭小ねじ ステンレス 4本パック | 1パック | ¥98 | 本番用 | [モノタロウ](https://www.monotaro.com/p/1460/3411/)。 |
| [ ] | M2 六角ナット UNT-02 50個 | 1袋 | ¥1,428 | 本番用 | [モノタロウ](https://www.monotaro.com/p/1148/5784/)。 |
| [ ] | M3×16 SUS304 (+)ナベ小ねじ 6本パック | 1パック | ¥172 | 実測用（本番保留） | [モノタロウ](https://www.monotaro.com/p/7977/0287/)。 |
| [ ] | 平行ピン B種h7 S45C 3×18mm 17本パック | 1パック | ¥593 | 実測用（本番保留） | [モノタロウ](https://www.monotaro.com/p/4215/3081/)。 |
| [ ] | M2×6 (+)ナベタッピンねじ 2種溝なしB-0形 ステンレス 50本パック | 1パック | ¥593 | 本番用 | [モノタロウ](https://www.monotaro.com/p/4172/5196/)。 |
| [ ] | M3×10 皿頭小ねじ SUS 4本入り | 2袋=8本 | ¥196 | 本番用 | [モノタロウ](https://www.monotaro.com/p/1460/2711/)。 |
| [ ] | M3 六角ナット Y812-0003 50個入り | 1袋 | ¥318 | 本番用 | [モノタロウ](https://www.monotaro.com/p/2529/0477/)。 |
| [ ] | セメダイン ハイスーパー5 CA-187 | 1 | ¥439 | 本番用 | [モノタロウ](https://www.monotaro.com/p/3491/8642/)。 |

## マリンテック直販 — ¥770

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | ILF-18-5A 平型ヒューズホルダー 5A付き | 1 | ¥770 | 本番用 | [マリンテック直販](https://marintec.jp/products/fuses-and-fuse-holders-003)。モノタロウと二重購入しない。表価格との差額-¥54。 |

## ヨドバシ — ¥309

| 済 | 商品 | 数量 | 小計 | 区分 | リンク/注意 |
|---|---|---:|---:|---|---|
| [ ] | TRUSCO マジックバンド MKT-1015-BK | 1 | ¥309 | 本番用 | [ヨドバシ](https://www.yodobashi.com/product/100000001002033597/)。 |

## 小物一式の内訳（合計¥1,751）

秋月側¥805とオヤイデ側¥946で、購入表の小物1行¥1,751と一致する。抵抗は秋月の最小販売単位が100本入りのため袋単位で購入し、実装に使うのは各1本だけである。残りは設計予備として数えない。

| 品目 | 数量 | 小計 | 購入先 |
|---|---:|---:|---|
| カーボン抵抗 1/4W100kΩ CF25J100KB | 1袋100本入 | ¥200 | [秋月125104](https://akizukidenshi.com/catalog/g/g125104) |
| カーボン抵抗 1/4W33kΩ CF25J33KB | 1袋100本入 | ¥200 | [秋月125333](https://akizukidenshi.com/catalog/g/g125333) |
| カーボン抵抗 1/4W10kΩ CF25J10KB | 1袋100本入 | ¥100 | [秋月125103](https://akizukidenshi.com/catalog/g/g125103) |
| カーボン抵抗 1/4W220Ω CF25J220RB | 1袋100本入 | ¥200 | [秋月125221](https://akizukidenshi.com/catalog/g/g125221) |
| 積層セラミックコンデンサー 0.1μF50V X7R | 1個 | ¥10 | [秋月112670](https://akizukidenshi.com/catalog/g/g112670) |
| ピンヘッダー 1×40 (40P) | 1個 | ¥35 | [秋月100167](https://akizukidenshi.com/catalog/g/g100167) |
| 熱収縮チューブ(スミチューブC 黒) Φ3×0.2×1m | 1本 | ¥60 | [秋月106789](https://akizukidenshi.com/catalog/g/g106789) |
| UL1007 AWG18 赤・黒 | 各1m | ¥286 | [オヤイデAWG18](https://shop.oyaide.com/products-ul1007-awg18-cut.html) |
| UL1007 AWG20 赤・黒 | 各1m | ¥198 | [オヤイデAWG20](https://shop.oyaide.com/products-ul1007-awg20-cut.html) |
| UL1007 AWG22 赤・黒 | 各1m | ¥132 | [オヤイデAWG22](https://shop.oyaide.com/products-ul1007-awg22-cut.html) |
| UL1007 AWG24 赤・黒・黄・緑・白・青 | 各1m | ¥330 | [オヤイデAWG24](https://shop.oyaide.com/products-ul1007-awg24-cut.html) |

手持ちのDupont線とワニ口線は机上演習には使えるが、転がる機体の本番配線には使わない。USB-Cケーブルは開発・書き込みに使えるが、購入表にもともと入れていない。

## 入手性と未確定な点

- TMEは海外発送なので今回の国内発送チェックリストから外す。5V/6Vレギュレータは国内即納が確認できるまで欠品のままか、寸法適合する国内代替の設計検証が必要である。
- AmazonのXIAOは出品者がSeeed公式ではない。到着時に正規品、技適表示、カメラsensor PID、最初のJPEG、マイク位置を確認する。
- 千石の在庫拠点表示はcheckoutで発送可否を確認する。
- アクリ屋の発送予定表示、マグテック/モノタロウ/共立の年末出荷境界、Amazonの配送日表示は変わり得る。
- この一覧は購入のためのチェックリストであり、発注・印刷・マージ・実機操作を済ませた記録ではない。
