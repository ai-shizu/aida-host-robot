# AIDA 購入リスト（2026-12-09）

対象構成: **2輪差動台車 + マスト首振りサーボ + 磁気結合ヘッド**。発注数量は予備なしの実装数。価格は2026-12-09時点の表示価格または直近確認価格で、送料は含まない。

> 注文専用の統合表。電気設計の根拠、配線図、ピン割り当て、充電ルールは [electrical-design-2026-12-09.md](electrical-design-2026-12-09.md) を先に確認する。4輪クロスオムニは保険案なので本表では買わない。

## 統合発注表

| 区分 | 部品・型番 | 実装数 | 発注数 | 単価 | 小計 | 日本の購入先 | 用途・注意 |
|---|---|---:|---:|---:|---:|---|---|
| 本体制御 | ESP32-S3-DevKitC-1-N8R8（ESP32-S3-WROOM-1-N8R8） | 1 | 1 | ¥2,380 | ¥2,380 | [秋月電子](https://akizukidenshi.com/catalog/g/g131148/) / [公式](https://www.espressif.com/ja-jp/products/devkits/esp32-s3-devkitc-1) | 本体主制御。旧N8は生産中止のため現行N8R8を選ぶ。GPIO33-37はoctal PSRAM用なのでIMUは別ピンへ割り当てる |
| モーター | 秋月 MG12A06E-060310-50 エンコーダ付きギアモーター 6V 50:1 | 2 | 2 | ¥2,300 | ¥4,600 | [秋月電子](https://akizukidenshi.com/catalog/g/g130984/) / [仕様PDF](https://akizukidenshi.com/goodsaffix/MG12A06E-060310-50_2504.pdf) | 2輪差動の左右駆動。定格180rpm、7PPR×50、出力軸1400counts/rev。機械包絡はギアボックス9mm+モーター/エンコーダ22±1mmの公差上限32mm、後部円筒Ø12.2mm |
| モータードライバ | Pololu DRV8833 Dual Motor Driver Carrier | 1 | 1 | ¥1,999 | ¥1,999 | [スイッチサイエンス](https://www.switch-science.com/products/1636) | 1枚で左右2ch。2.7-10.8V、1.2A連続/ch。MG12のストール最大0.6Aに対して余裕あり |
| IMU | ICM-42688-P 6軸センサーモジュール | 1 | 1 | ¥1,320 | ¥1,320 | [Strawberry Linux](https://strawberry-linux.com/catalog/items?code=42688) | 本体姿勢・滑り検出。SPI優先、I2C也可。磁気センサーなし |
| ToF | Pololu VL53L4CD ToF距離センサー | 3 | 3 | ¥3,058 | ¥9,174 | [スイッチサイエンス](https://www.switch-science.com/products/9913) | テーブル縁検知。XSHUTでI2Cアドレスを振り分ける |
| 顔表示 | Waveshare ESP32-S3-Touch-LCD-1.28（GC9A01A、QMI8658） | 1 | 1 | ¥3,995 | ¥3,995 | [RobotShop Japan](https://jp.robotshop.com/products/waveshare-esp32-s3-development-board-w-128-round-touch-lcd-compact-size-accelerometer-gyroscope) / [Amazon代替](https://www.amazon.co.jp/waveshare/dp/B0CM68M8LR) | 頭部の顔表示・頭部IMU・ESP-NOWノード。内蔵充電回路は300mAhセルへそのまま使わない。RobotShopはオンデマンド表示があり得る |
| カメラ | Seeed Studio XIAO ESP32S3 Sense（OVカメラ付き） | 1 | 1 | ¥2,860 | ¥2,860 | [マルツ](https://www.marutsu.co.jp/pc/i/2956746/) / [Amazon代替](https://www.amazon.co.jp/Seeed-Studio-ESP32S3-Sense-%E3%81%AF%E3%82%93%E3%81%A0%E4%BB%98%E3%81%8D%E6%B8%88%E3%81%BF/dp/B0DRNW6KMG) | 頭部カメラと内蔵PDMマイク。技適217-230892。マルツは取り寄せの場合がある |
| 音声アンプ | MAX98357A搭載 I2Sオーディオモジュール SFE-DEV-14809 | 1 | 1 | ¥1,628 | ¥1,628 | [マルツ](https://www.marutsu.co.jp/pc/i/3622062/) | TTS出力用。20.32×20.32mm、端子台なし。本体球側の`(0,-20,-6.25)`垂直配置。BCLK/LRC/DIN。SDピンは初版では未接続 |
| スピーカー | 28mm角メタルコーンスピーカー 8Ω 2W LF-K2828B112A | 1 | 1 | ¥484 | ¥484 | [共立エレショップ](https://eleshop.jp/shop/g/gG9H12C/) | 本体球側の前方垂直配置 `(25,0,-2.75)`。ブラケットはPR #48反映済み、無孔球殻で音響実測 |
| 首振りサーボ | Hitec HS-5065MG デジタルミニサーボ | 1 | 1 | ¥8,745 | ¥8,745 | [マルツ](https://www.marutsu.co.jp/pc/i/2330054/) | マスト首振り。6Vで2.2kg·cm、0.11s/60°、11.9g、23.6×11.6×24mm。専用D24V22F6レギュレータへ接続し、信号はESP32の3.3V PWMを220Ω直列で入れる |
| 本体電池 | KEEPPOWER P1832J 18650 3200mAh 保護回路付き 2本組 | 2本 | 1組=2本 | ¥2,780 | ¥2,780 | [楽天/ユタカパワーバッテリー](https://item.rakuten.co.jp/yutaka-battery/18650_p1832j_3200mah_2/) | 2S 7.4V本体電源。PSE表記、保護回路付き、全長69mm±0.85mm、最大連続放電6.2A。同ロット2本を使う |
| 電池ホルダー | Keystone 1047 18650×2 solder-lugホルダー | 1 | 1 | ¥2,222 | ¥2,222 | [マルツ](https://www.marutsu.co.jp/pc/i/10245736/) | 保護回路付き18650の69mm長に対応。実物77×40×15mm、端子/半田/配線込みの検証包絡86×42×20.5mm。はんだラグへ直接配線し、大型ユニバーサル基板を不要にする |
| 電源基板 | タカチ PCB32-73 ガラスエポキシユニバーサル基板 32×73mm | 1 | 1 | ¥154 | ¥154 | [マルツ](https://www.marutsu.co.jp/pc/i/3658042/) | 58×24mmへ切断し、DRV8833とD24V22F5/F6を実装する電源キャリアにする |
| 主電源コネクタ | AMASS XT30U-M + XT30U-F | 1組 | 1組 | ¥260 | ¥260 | [XT30U-M/マルツ](https://www.marutsu.co.jp/pc/i/1359456/) / [XT30U-F/マルツ](https://www.marutsu.co.jp/pc/i/1359455/) | 本体電源の着脱点。定格20A。パック側とロボット側で正負を同時に切り離す |
| ヒューズ | マリンテック ILF-18-5A 平型ヒューズホルダー 5A付き | 1 | 1 | ¥824 | ¥824 | [モノタロウ](https://www.monotaro.com/p/6239/1808/) | パック正極へ直列。AWG18、簡易防水、DC48V対応、5Aヒューズ付き |
| 充電器 | XTAR PB2SL V2 18650対応USB-C充電器 | 1 | 1 | ¥3,528 | ¥3,528 | [Amazon](https://www.amazon.co.jp/dp/B08TQVMXZH) | セルを取り出して1本ずつ充電。直列パックのまま充電しない |
| 5V電源 | Pololu D24V22F5 5V 2.5A降圧レギュレータ | 1 | 1 | ¥3,727 | ¥3,727 | [RobotShop Japan](https://jp.robotshop.com/products/pololu-5v-25a-step-down-voltage-regulator-d24v22f5) | ESP32ロジック系とMAX98357Aの5V。17.8×17.8×8mm、逆電圧保護付き。連続2.2A級。モーター電源と分ける |
| サーボ電源 | Pololu D24V22F6 6V 2.5A降圧レギュレータ | 1 | 1 | ¥3,924 | ¥3,924 | [RobotShop Japan](https://jp.robotshop.com/products/pololu-6v-25a-step-down-voltage-regulator-d24v22f6) | 首振りサーボ専用6V。17.8×17.8×8mm、逆電圧保護付き。連続2.2A級でHS-5065MGの最大1.2Aに対して余裕を持つ |
| 頭部電池 | DATA POWER DTP502035(PHR) 3.7V 300mAh LiPo | 1 | 1 | ¥1,087 | ¥1,087 | [マルツ](https://www.marutsu.co.jp/pc/i/1559500/) / [仕様PDF](https://www.marutsu.co.jp/contents/shop/marutsu/datasheet/spe-01-DTP502035%28PHR%29-300mah-3.7v-en-1.0ver-1.pdf) | 公称37×20×5.6mm、設計包絡38×21×6.2mm、7.5g、PHR-2、保護回路内蔵。頭部内中心 `(0,-6,7.8)`。連続放電1C=300mA。カメラ連続配信には使わない |
| 頭部充電器 | Adafruit Micro Lipo - USB LiIon/LiPoly charger v1 ID:1304 | 1 | 1 | ¥1,683 | ¥1,683 | [共立エレショップ](https://eleshop.jp/shop/g/gE38111/) | 100mA既定で300mAhセルを安全に充電。500mAジャンパはショートしない |
| 頭部電池コネクタ | Adafruit JST-PH 2-Pin SMT Right Angle Breakout Board 1862 | 1 | 1 | ¥393 | ¥393 | [マルツ](https://www.marutsu.co.jp/pc/i/25641686/) / [Adafruit](https://www.adafruit.com/product/1862) | DTP502035(PHR)のPHR-2へ正しく嵌合する基板側コネクタ。13×10mm、高さ7.3mm、0.7g。頭部内の分岐点にする |
| Waveshare電池ハーネス | Molex PicoBlade 1.25mmピッチ 2ピンコネクタ付きハーネス | 1 | 1 | ¥275 | ¥275 | [スイッチサイエンス](https://www.switch-science.com/products/3881) | WaveshareのMX1.25電池入力へ接続。頭部内の分岐ハーネスを作る |
| キャリア固定ねじ | SUNCO 極薄NSローヘッド ステンレス M2×8 | 8個 | 8個 | ¥99 | ¥792 | [ミスミ](https://jp.misumi-ec.com/vona2/detail/221303783818/) | ESP32/電源キャリアのM2ボス固定。頭部高さ1.1mmなので2.54mmヘッダ実装のモジュール下へ収まる |
| モーターハーネス | ZH1.5mm 6P - 2.54mmジャンパ変換ケーブル 300mm CB-ZH1.5-P300 | 2 | 2 | ¥390 | ¥780 | [Amazon](https://www.amazon.co.jp/CB-ZH1-5-P300/dp/B0H2RVB5Y3) | MG12のZH1.5-6PINを圧着工具なしで2.54mm系へ変換。28AWG、定格約0.85Aでモーターストール0.6Aを上回る |
| 小物 | 100kΩ/33kΩ/10kΩ/220Ω抵抗、0.1µFセラミックコンデンサ、ピンヘッダ、AWG18-24配線、熱収縮チューブ | 1式 | 1式 | — | ¥3,000 | 秋月・マルツ・共立 | 電源分圧、nFAULT pull-up、2.54mmピン、絶縁・固定材料 |
| 球殻 | アクリルドーム 外径150mm・厚さ2.5mm・フランジなし | 2 | 2 | ¥2,585 | ¥5,170 | [アクリ屋](https://www.acry-ya.com/products/detail/126/) | 2個で本番球殻。送料¥900程度 |
| 駆動輪 | Pololu Wheel 32×7mm Pair Black（item 1087） | 1組=2個 | 1組=2個 | ¥874 | ¥874 | [RobotShop Japan](https://jp.robotshop.com/products/pololu-wheel-32-x-7mm-black-pair) | 2輪差動の駆動輪。シリコンタイヤ、3mm D軸プレスフィット。在庫が1組ならTME/DigiKeyも確認 |
| 磁石 | ネオジム磁石 N35 φ15×3mm MNT0578 | 4 | 4 | ¥110 | ¥440 | [マグテック](https://www.magtec.co.jp/shop/products/detail/12754) | マスト/頭部磁気結合 |
| 磁石試験 | ネオジム磁石 N35 φ20×5mm MNT0876 | 4 | 4 | ¥158 | ¥632 | [マグテック](https://www.magtec.co.jp/shop/products/detail/13048) | φ20ダミー頭部の保持試験用。量産採用は実測後に決める |
| バラスト | 鉛板 0.8×50×300mm（9545） | 1 | 1 | ¥1,538 | ¥1,538 | [モノタロウ](https://www.monotaro.com/p/6953/3529/) | 低重心化。前後ポケットへ切って入れ、遊びが出ないよう固定。鉛は手袋で扱う |
| 滑りパッド | X-raypad Jade Speed Mouse Skates Universal 0.8mm PTFE Dots φ6.5mm 40個入 | 1 | 1 | ¥1,080 | ¥1,080 | [ヨドバシ](https://www.yodobashi.com/product/100000001009458331/) | 磁気ヘッド底面3箇所。CADは0.8mm厚φ6.5mm一体成形PTFEを前提にする |
| マスト軸受 | NTN 6800ZZ 深溝玉軸受 10×19×5mm | 2 | 2 | ¥648 | ¥1,296 | [モノタロウ](https://www.monotaro.com/p/0032/9831/) | 回転マスト上下支持。外輪だけを圧入する |
| サーボ固定ねじ | M2×10 (+)ナベ頭小ねじ ステンレス 4本パック | 1パック | 1パック | ¥98 | ¥98 | [モノタロウ](https://www.monotaro.com/p/1460/3411/) | HS-5065MGの耳4箇所。ナットで挟む |
| サーボ固定ナット | M2 六角ナット UNT-02 50個 | 1袋 | 1袋 | ¥1,428 | ¥1,428 | [モノタロウ](https://www.monotaro.com/p/1148/5784/) | M2×10ねじ4組用。残りは予備 |
| マスト横ピン | M3×16 SUS316L (+)ナベ小ねじ 20本パック | 1パック | 1パック | ¥593 | ¥593 | [モノタロウ](https://www.monotaro.com/p/4169/9551/) | 回転マスト軸と磁石キャップの横ピン1箇所。M3ナットは共用 |
| カップラー剪断ピン | 平行ピン B種h7 S45C 3×18mm 17本パック | 1パック | 1パック | ¥593 | ¥593 | [モノタロウ](https://www.monotaro.com/p/4215/3081/) | ホーンカップラーと回転シャフトのφ3横ピン1箇所 |
| 頭部シェルねじ | M2×6 (+)ナベタッピンねじ 2種溝なしB-0形 ステンレス 50本パック | 1パック | 1パック | ¥593 | ¥593 | [モノタロウ](https://www.monotaro.com/p/4172/5196/) | 頭部前後外殻とリアカバーのM2自攻ねじ。CAD下穴φ1.6mm |
| ネジ | M3×10 皿頭小ねじ SUS 4本入り | 2袋=8本 | 2袋=8本 | ¥98 | ¥196 | [モノタロウ](https://www.monotaro.com/p/1460/2711/) | フランジ固定用。最新CADの皿穴に対応し、M3ナットと組み合わせる |
| ナット | M3 六角ナット Y812-0003 50個入り | 1袋 | 1袋 | ¥318 | ¥318 | [モノタロウ](https://www.monotaro.com/p/2529/0477/) | M3×10皿ねじとM3×16マスト横ピンの受け側 |
| 固定材 | TRUSCO マジックバンド MKT-1015-BK | 1 | 1 | ¥417 | ¥417 | [モノタロウ](https://www.monotaro.com/p/3955/1556/) | 電池ホルダー、バラスト、基板類の固定 |
| 接着剤 | セメダイン ハイスーパー5 CA-187 | 1 | 1 | ¥439 | ¥439 | [モノタロウ](https://www.monotaro.com/p/3491/8642/) | PETG/金属/磁石の固定。5分硬化型エポキシ |
| 3Dプリント材料（構造） | Polymaker PETG Black 1.75mm 1kg | 1 | 1 | ¥3,400 | ¥3,400 | [SK本舗](https://skhonpo.com/products/polymaker-petg-1kg) | 台車フレーム、モータークレードル、マスト、頭部コアの印刷材料 |
| 3Dプリント材料（頭部外殻） | colorFabb LW-PLA Natural 1.75mm 750g | 1 | 1 | ¥7,150 | ¥7,150 | [filament3d.jp](https://filament3d.jp/store/products/colorfabb-lw-pla) | 頭部前後コスメティックシェル用。発泡条件の較正が必要。BB-8白は塗装/デカールで仕上げる |

## 概算

- 電装・音声・電源小計: **約¥62,614**
- 機構小計: **約¥26,255**
- 合計: **約¥88,869 + 送料**

Hard Botの機械部品は2輪差動の本番実装分だけを入れる。予備は入れない。

## 旧案からの重要な変更

1. INMP441は削除する。XIAO ESP32S3 Sense内蔵のPDMマイクを使う。
2. 汎用18650電池ボックスは削除する。保護回路付きセル約69mmに対して寸法と電流容量が不足する。
3. 電池ホルダーはKeystone 1047 solder-lugホルダーへ変更し、大型ユニバーサル基板を削除する。
4. 主電源にはXT30と5Aヒューズを追加する。
5. 5V/6VレールはD24V22F5/F6とし、電流余裕と逆電圧保護を確保する。
6. 頭部電池は502030 200mAhからDTP502035(PHR) 300mAhへ変更する。
7. 頭部電池は外部100mA充電器で充電する。Waveshare内蔵充電回路は使わない。
8. スピーカーとMAX98357Aは本体球側へ置く。

## 車型4輪フォールバック（今回は発注しない）

予備なしで発注するため、車型4輪フォールバックへ変える場合は下記を追加する。

| 追加部品 | 追加数 | 単価 | 購入先 |
|---|---:|---:|---|
| Pololu Wheel 32×7mm Pair Black（item 1087） | 1組 | $4.67 + 送料 | [TME](https://www.tme.com/jp/ja/details/pololu-1087/robotto-gong-xuetorc-yongakusesari/pololu/pololu-wheel-32x7mm-pair-black/) |
| 秋月 MG12A06E-060310-50 エンコーダ付きギアモーター | 2個 | ¥2,300 | [秋月電子](https://akizukidenshi.com/catalog/g/g130984/) |
| Pololu DRV8833 Dual Motor Driver Carrier | 1枚 | ¥1,999 | [スイッチサイエンス](https://www.switch-science.com/products/1636) |

キャスター、プリロードばね、オムニ輪、38mm用ハブは買わない。

## 注文前確認

1. ESP32-S3は現行N8R8を使う。旧N8とN8R2のDevKitCは生産中止なので新規購入先へ入れない。
2. Pololu 32mmホイールはRobotShopの在庫が薄い。2組入手できなければTMEまたはDigiKeyのPololu品を使う。
3. D24V22F5/F6はRobotShopで入荷待ちまたは取り寄せ表示があり得る。入手できなければTME `POLOLU-2858`と`POLOLU-2859`を使う。
4. Waveshare丸液晶は国内だとオンデマンド表示があり得る。到着が遅い場合はAmazonのWaveshare出品かWaveshare直販へ切り替える。
5. 首振りサーボはHS-5065MGを基準にする。実測でトルク不足なら同寸法の上位メタルギアサーボへ換え、サーボ電流とD24V22F6の温度を同時に確認する。
6. 18650は同型番・同ロットで揃え、直列パックのまま充電しない。
7. スピーカー位置は干渉検証済み。固定ブラケットと音抜き構造はPR #48の機械CADへ反映済みだが、購入ねじは本表の頭部/フレームねじと共用する。
