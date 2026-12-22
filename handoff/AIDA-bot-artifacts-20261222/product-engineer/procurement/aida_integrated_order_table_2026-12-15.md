# AIDA 統合発注表（差し替え用、2026-12-15）

> 注文専用の統合表。電気設計の根拠、配線図、ピン割り当て、充電ルールは [electrical-design-2026-12-09.md](electrical-design-2026-12-09.md) を先に確認する。4輪クロスオムニは保険案なので本表では買わない。表内の「確定」は型番選定の確定だけであり、現時点の発注許可ではない。
>
> **発注ゲート**: [PR #65](https://github.com/ai-shizu/aida-host-robot/pull/65)の`80b1a812`では、センサーノイズseedを揃えた滑らかな連続球内面のT4/MJXで、実機既定・10秒通常起動・操作4秒・停止caseは操作2秒後に零指令1回を使った。起動を含む14秒の無指令holdは保持したが、forwardは12.005秒、reverseは11.820秒に頭部離脱した。単発停止ではforward_stopが停止指令0.005秒後に離脱し、物理刻み半減でも0.285秒しか保持せず、reverse_stopは停止指令前に離脱したため、両方向とも停止評価不能だった。離脱後の距離は停止距離としない。PR #64のビード内面でのhold離脱とその秒数は内面離散化artifactのため発注根拠に使わない。剛体タイヤ接触と未計測物性を含むため部品の実機不適合とは断定しないが、保持・持続走行・停止の同時成立は示せない。したがって駆動輪・モーターと磁石/回転マスト関連4品の計6品は「保留」を維持し、購入・印刷は保留とし、マージもしない。保留除外額は参考残額であり、発注許可ではない。

## 統合発注表

| 区分 | 部品・型番 | 実装数 | 発注数 | 単価 | 小計 | 日本の購入先 | 用途・注意 | 状態 |
|---|---|---:|---:|---:|---:|---|---|---|
| 本体制御 | Waveshare ESP32-S3-DEV-KIT-N16R8（SKU 28409、without header、ESP32-S3-WROOM-1-N16R8、16MB flash/8MB PSRAM） | 1 | 1 | ¥2,500 | ¥2,500 | [千石電商](https://www.sengoku.co.jp/mod/sgk_cart/detail.php?code=EEHD-6L6R) / [Waveshare製品ページ](https://www.waveshare.com/esp32-s3-dev-kit-n8r8.htm?sku=28409) | 本体主制御。ESP32-S3-DevKitC-1ピン互換、63.3×25.4mm、GPIO47/48は3.3V域、RGB LEDはGPIO38。GPIO35-37はPSRAM用。N32R16VはGPIO47/48が1.8V域なので不適合。SKU 28409はピンヘッダ未はんだ付け。20ピンヘッダは4本付属するが、各列22連続ピンへは20+2ピンの継ぎ合わせが必要で寸法も未公開なので、低背実装が寸法確定できる別行の2211S-40G-85を使う | 確定 |
| モーター | 秋月 MG12A06E-060310-50 エンコーダ付きギアモーター 6V 50:1 | 2 | 2 | ¥2,300 | ¥4,600 | [秋月電子](https://akizukidenshi.com/catalog/g/g130984/) / [仕様PDF](https://akizukidenshi.com/goodsaffix/MG12A06E-060310-50_2504.pdf) | 2輪差動の左右駆動。定格180rpm、7PPR×50、出力軸1400counts/rev。機械包絡はギアボックス9mm+モーター/エンコーダ22±1mmの公差上限32mm、後部円筒Ø12.2mm。PR #65の滑らかな内面T4で頭部保持と実用的な正逆走行/停止の同時成立を示せなかったため発注保留 | 保留 |
| モータードライバ | Pololu DRV8833 Dual Motor Driver Carrier | 1 | 1 | ¥1,999 | ¥1,999 | [スイッチサイエンス](https://www.switch-science.com/products/1636) | 1枚で左右2ch。2.7-10.8V、1.2A連続/ch。MG12のストール最大0.6Aに対して余裕あり | 確定 |
| IMU | ICM-42688-P 6軸センサーモジュール | 1 | 1 | ¥1,320 | ¥1,320 | [Strawberry Linux](https://strawberry-linux.com/catalog/items?code=42688) | 本体姿勢・滑り検出。SPI優先、I2C也可。磁気センサーなし | 確定 |
| ToF | Pololu VL53L4CD ToF距離センサー | 3 | 3 | ¥3,058 | ¥9,174 | [スイッチサイエンス](https://www.switch-science.com/products/9913) | テーブル縁検知。XSHUTでI2Cアドレスを振り分ける | 確定 |
| 顔表示 | Waveshare ESP32-S3-Touch-LCD-1.28（GC9A01A、QMI8658） | 1 | 1 | ¥3,995 | ¥3,995 | [RobotShop Japan](https://jp.robotshop.com/products/waveshare-esp32-s3-development-board-w-128-round-touch-lcd-compact-size-accelerometer-gyroscope) / [Amazon代替](https://www.amazon.co.jp/waveshare/dp/B0CM68M8LR) | 頭部の顔表示・頭部IMU・ESP-NOWノード。内蔵充電回路は300mAhセルへそのまま使わない。RobotShopはオンデマンド表示があり得る | 確定 |
| カメラ | Seeed Studio XIAO ESP32S3 Sense（OVカメラ付き） | 1 | 1 | ¥3,024 | ¥3,024 | [Seeed日本公式](https://jp.seeedstudio.com/XIAO-ESP32S3-Sense-p-5639.html) / [Amazon代替](https://www.amazon.co.jp/Seeed-Studio-ESP32S3-Sense-%E3%81%AF%E3%82%93%E3%81%A0%E4%BB%98%E3%81%8D%E6%B8%88%E3%81%BF/dp/B0DRNW6KMG) | 頭部カメラと内蔵PDMマイク。技適217-230892。OV5640/OV3660移行ロットがあり、初回起動でセンサーPIDを確認する | 確定 |
| 音声アンプ | MAX98357A搭載 I2Sオーディオモジュール SFE-DEV-14809 | 1 | 1 | ¥1,628 | ¥1,628 | [マルツ](https://www.marutsu.co.jp/pc/i/3622062/) | TTS出力用。20.32×20.32mm、端子台なし。本体球側の`(0,-20,-6.25)`垂直配置。BCLK/LRC/DIN。SDピンは初版では未接続 | 確定 |
| スピーカー | 28mm角メタルコーンスピーカー 8Ω 2W LF-K2828B112A | 1 | 1 | ¥484 | ¥484 | [共立エレショップ](https://eleshop.jp/shop/g/gG9H12C/) | 本体球側の前方垂直配置 `(25,0,-2.75)`。ブラケットはPR #48反映済み、無孔球殻で音響実測 | 確定 |
| 首振りサーボ | Hitec HS-5065MG デジタルミニサーボ | 1 | 1 | ¥5,962 | ¥5,962 | [RC Japan](https://www.rcjapan.net/index.php?cPath=251_364_700&main_page=product_info&products_id=19853) / [即納時はマルツ](https://www.marutsu.co.jp/pc/i/2330054/) | マスト首振り。6Vで2.2kg·cm、0.11s/60°、11.9g、23.6×11.6×24mm。同一型番を安いRC Japanで買う。5-7営業日。専用6Vレギュレータへ接続し、信号はESP32の3.3V PWMを220Ω直列で入れる | 確定 |
| 本体電池 | KEEPPOWER P1832J 18650 3200mAh 保護回路付き 2本組 | 2本 | 1組=2本 | ¥2,780 | ¥2,780 | [楽天/ユタカパワーバッテリー](https://item.rakuten.co.jp/yutaka-battery/18650_p1832j_3200mah_2/) | 2S 7.4V本体電源。PSE表記、保護回路付き、全長69mm±0.85mm、最大連続放電6.2A。同ロット2本を使う | 確定 |
| 電池ホルダー | Keystone 1047 18650×2 solder-lugホルダー | 1 | 1 | ¥2,222 | ¥2,222 | [マルツ](https://www.marutsu.co.jp/pc/i/10245736/) | 保護回路付き18650の69mm長に対応。実物77×40×15mm、端子/半田/配線込みの検証包絡86×42×20.5mm。はんだラグへ直接配線し、大型ユニバーサル基板を不要にする | 確定 |
| キャリア基板 | タカチ PCB32-73 ガラスエポキシユニバーサル基板 32×73mm | 2 | 2 | ¥154 | ¥308 | [マルツ](https://www.marutsu.co.jp/pc/i/3658042/) / [タカチ図面](https://www.takachi-el.co.jp/assets/attachments/images/PCB32-73.pdf) | 1枚は58×24mmの電源キャリア、もう1枚は68×26mmのESP32キャリアへ切断する。板厚1.2mm、2.54mm格子、φ1mmスルーホール | 確定 |
| ESP32固定ヘッダ | 秋月 ロープロファイルピンヘッダー 1×40 8.5mm 2211S-40G-85 | 2 | 2 | ¥40 | ¥80 | [秋月電子](https://akizukidenshi.com/catalog/g/g102899/) | ヘッダ未はんだ付けのSKU 28409両側端子へはんだ付けし、ESP32キャリアへ直接はんだ付けして構造固定に使う。両側で44ピン必要なので1×40を2本使う。ハウジング高さ2.54mmを基板下面スペーサに使い、高いメスソケットは使わない。車輪回転包絡を避けるため、はんだ後のキャリア裏面ピン出は0.5mm以内へ切り詰める | 確定 |
| 主電源コネクタ | AMASS XT30U-M + XT30U-F | 1組 | 1組 | ¥260 | ¥260 | [XT30U-M/マルツ](https://www.marutsu.co.jp/pc/i/1359456/) / [XT30U-F/マルツ](https://www.marutsu.co.jp/pc/i/1359455/) | 本体電源の着脱点。定格20A。パック側とロボット側で正負を同時に切り離す | 確定 |
| ヒューズ | マリンテック ILF-18-5A 平型ヒューズホルダー 5A付き | 1 | 1 | ¥824 | ¥824 | [モノタロウ](https://www.monotaro.com/p/6239/1808/) | パック正極へ直列。AWG18、簡易防水、DC48V対応、5Aヒューズ付き | 確定 |
| 充電器 | XTAR PB2SL V2 18650対応USB-C充電器 | 1 | 1 | ¥3,528 | ¥3,528 | [Amazon](https://www.amazon.co.jp/dp/B08TQVMXZH) | セルを取り出して1本ずつ充電。直列パックのまま充電しない | 確定 |
| 5V電源 | Pololu D24V22F5 5V 2.5A降圧レギュレータ | 1 | 1 | ¥5,805 | ¥5,805 | [RobotShop Japan](https://jp.robotshop.com/products/pololu-5v-25a-step-down-voltage-regulator-d24v22f5) | ESP32ロジック系とMAX98357Aの5V。17.8×17.8×8mm、逆電圧保護付き。連続2.2A級。モーター電源と分ける。2026-12-15時点は再入荷待ち表示 | 確定 |
| サーボ電源 | Pololu D24V22F6 6V 2.5A降圧レギュレータ | 1 | 1 | ¥3,924 | ¥3,924 | [RobotShop Japan](https://jp.robotshop.com/products/pololu-6v-25a-step-down-voltage-regulator-d24v22f6) | 首振りサーボ専用6V。17.8×17.8×8mm、逆電圧保護付き。連続2.2A級でHS-5065MGの最大1.2Aに対して余裕を持つ | 確定 |
| 頭部電池 | DATA POWER DTP502035(PHR) 3.7V 300mAh LiPo | 1 | 1 | ¥1,087 | ¥1,087 | [マルツ](https://www.marutsu.co.jp/pc/i/1559500/) / [仕様PDF](https://www.marutsu.co.jp/contents/shop/marutsu/datasheet/spe-01-DTP502035%28PHR%29-300mah-3.7v-en-1.0ver-1.pdf) | 公称37×20×5.6mm、設計包絡38×21×6.2mm、7.5g、PHR-2、保護回路内蔵。頭部内中心 `(0,-6,7.8)`。連続放電1C=300mA。カメラ連続配信には使わない | 確定 |
| 頭部充電器 | Adafruit Micro Lipo - USB LiIon/LiPoly charger v1 ID:1304 | 1 | 1 | ¥1,683 | ¥1,683 | [共立エレショップ](https://eleshop.jp/shop/g/gE38111/) | 100mA既定で300mAhセルを安全に充電。500mAジャンパはショートしない | 確定 |
| 頭部電池コネクタ | Adafruit JST-PH 2-Pin SMT Right Angle Breakout Board 1862 | 1 | 1 | ¥393 | ¥393 | [マルツ](https://www.marutsu.co.jp/pc/i/25641686/) / [Adafruit](https://www.adafruit.com/product/1862) | DTP502035(PHR)のPHR-2へ正しく嵌合する基板側コネクタ。13×10mm、高さ7.3mm、0.7g。頭部内の分岐点にする | 確定 |
| Waveshare電池ハーネス | Molex PicoBlade 1.25mmピッチ 2ピンコネクタ付きハーネス | 1 | 1 | ¥275 | ¥275 | [スイッチサイエンス](https://www.switch-science.com/products/3881) | WaveshareのMX1.25電池入力へ接続。頭部内の分岐ハーネスを作る | 確定 |
| キャリア固定ねじ | SUNCO 極薄NSローヘッド ステンレス M2×8 | 8個 | 8個 | ¥99 | ¥792 | [ミスミ](https://jp.misumi-ec.com/vona2/detail/221303783818/) | ESP32/電源キャリアのM2ボス固定。頭部高さ1.1mmなので2.54mmヘッダ実装のモジュール下へ収まる | 確定 |
| モーターハーネス | ZH1.5mm 6P - 2.54mmジャンパ変換ケーブル 300mm CB-ZH1.5-P300 | 2 | 2 | ¥390 | ¥780 | [Amazon](https://www.amazon.co.jp/CB-ZH1-5-P300/dp/B0H2RVB5Y3) | MG12のZH1.5-6PINを圧着工具なしで2.54mm系へ変換。28AWG、定格約0.85Aでモーターストール0.6Aを上回る | 確定 |
| 小物 | 100kΩ/33kΩ/10kΩ/220Ω抵抗、0.1µFセラミックコンデンサ、ピンヘッダ、AWG18-24配線、熱収縮チューブ | 1式 | 1式 | — | ¥3,000 | 秋月・マルツ・共立 | 電源分圧、nFAULT pull-up、2.54mmピン、絶縁・固定材料 | 確定 |
| 球殻 | アクリルドーム 外径150mm・厚さ2.5mm・フランジなし | 2 | 2 | ¥2,585 | ¥5,170 | [アクリ屋](https://www.acry-ya.com/products/detail/126/) | 2個で本番球殻。送料¥900程度 | 確定 |
| 駆動輪 | Pololu Wheel 32×7mm Pair White | 1組=2個 | 1組=2個 | ¥812 | ¥812 | [スイッチサイエンス](https://www.switch-science.com/products/1786) | 2輪差動の駆動輪。黒と同じ32mm/3mm D軸で、内部部品なので白でよい。シリコンタイヤ、3mm D軸プレスフィット。PR #65で床転がり抵抗・タイヤ接触/プリロードの実測または機構/制御余裕が必要と判明したため発注保留 | 保留 |
| 磁石 | ネオジム磁石 N35 φ15×3mm MNT0578 | 4 | 4 | ¥110 | ¥440 | [マグテック](https://www.magtec.co.jp/shop/products/detail/12754) | マスト/頭部磁気結合 | 保留 |
| バラスト | 鉛板 0.8×50×300mm | 1 | 1 | ¥988 | ¥988 | [ねじナビ](https://neji-navi.com/products/list?category_id=230701) | 低重心化。既設計と同じ0.8×50×300mmを維持し、積層高さと質量を変えない。前後ポケットへ切って入れ、遊びが出ないよう固定。鉛は手袋で扱う | 確定 |
| 滑りパッド | X-raypad Jade Speed Mouse Skates Universal 0.8mm PTFE Dots φ6.5mm 40個入 | 1 | 1 | ¥980 | ¥980 | [fumoshop](https://www.fumoshop.com/products/x-raypad-mouse-skates-jade-uni-dots-08) | 磁気ヘッド底面3箇所。CADは0.8mm厚φ6.5mm一体成形PTFEを前提にする。同一品の安い購入先 | 確定 |
| マスト軸受 | NTN 6800ZZ 深溝玉軸受 10×19×5mm | 2 | 2 | ¥648 | ¥1,296 | [モノタロウ](https://www.monotaro.com/p/0032/9831/) | 回転マスト上下支持。外輪だけを圧入する | 保留 |
| サーボ固定ねじ | M2×10 (+)ナベ頭小ねじ ステンレス 4本パック | 1パック | 1パック | ¥98 | ¥98 | [モノタロウ](https://www.monotaro.com/p/1460/3411/) | HS-5065MGの耳4箇所。ナットで挟む | 確定 |
| サーボ固定ナット | M2 六角ナット UNT-02 50個 | 1袋 | 1袋 | ¥1,428 | ¥1,428 | [モノタロウ](https://www.monotaro.com/p/1148/5784/) | M2×10ねじ4組用。残りは予備 | 確定 |
| マスト横ピン | M3×16 SUS304 (+)ナベ小ねじ 6本パック | 1パック | 1パック | ¥172 | ¥172 | [モノタロウ](https://www.monotaro.com/p/7977/0287/) | 回転マスト軸と磁石キャップの横ピン1箇所。頭部径5.5mm/高2mmは現行SUS316L品と同じ。M3ナットは共用 | 保留 |
| カップラー剪断ピン | 平行ピン B種h7 S45C 3×18mm 17本パック | 1パック | 1パック | ¥593 | ¥593 | [モノタロウ](https://www.monotaro.com/p/4215/3081/) | ホーンカップラーと回転シャフトのφ3横ピン1箇所 | 保留 |
| 頭部シェルねじ | M2×6 (+)ナベタッピンねじ 2種溝なしB-0形 ステンレス 50本パック | 1パック | 1パック | ¥593 | ¥593 | [モノタロウ](https://www.monotaro.com/p/4172/5196/) | 頭部前後外殻とリアカバーのM2自攻ねじ。CAD下穴φ1.6mm | 確定 |
| ネジ | M3×10 皿頭小ねじ SUS 4本入り | 2袋=8本 | 2袋=8本 | ¥98 | ¥196 | [モノタロウ](https://www.monotaro.com/p/1460/2711/) | フランジ固定用。最新CADの皿穴に対応し、M3ナットと組み合わせる | 確定 |
| ナット | M3 六角ナット Y812-0003 50個入り | 1袋 | 1袋 | ¥318 | ¥318 | [モノタロウ](https://www.monotaro.com/p/2529/0477/) | M3×10皿ねじとM3×16マスト横ピンの受け側 | 確定 |
| 固定材 | TRUSCO マジックバンド MKT-1015-BK | 1 | 1 | ¥309 | ¥309 | [ヨドバシ](https://www.yodobashi.com/product/100000001002033597/) | 電池ホルダー、バラスト、基板類の固定。同一品の安い購入先 | 確定 |
| 接着剤 | セメダイン ハイスーパー5 CA-187 | 1 | 1 | ¥439 | ¥439 | [モノタロウ](https://www.monotaro.com/p/3491/8642/) | PETG/金属/磁石の固定。5分硬化型エポキシ | 確定 |
| 3Dプリント材料（構造） | Polymaker PETG Black 1.75mm 1kg | 1 | 1 | ¥3,400 | ¥3,400 | [SK本舗](https://skhonpo.com/products/polymaker-petg-1kg) | 台車フレーム、モータークレードル、マスト、頭部コアの印刷材料 | 確定 |
| 3Dプリント材料（頭部外殻） | colorFabb LW-PLA Natural 1.75mm 750g | 1 | 1 | ¥7,150 | ¥7,150 | [filament3d.jp](https://filament3d.jp/store/products/colorfabb-lw-pla) | 頭部前後コスメティックシェル用。発泡条件の較正が必要。BB-8白は塗装/デカールで仕上げる | 確定 |

## 概算

- 電装・音声・電源小計: **約¥62,427**
- 機構小計: **約¥24,382**
- 合計: **約¥86,809 + 送料**
- うち発注保留候補: **約¥7,913**
- 発注保留候補を除く参考残額: **約¥78,896**（発注許可ではない）

音声まわりの時計方式は未決である。電池バックアップ付き時計（RTC）は現合計に含めておらず、追加購入も未決である。確定した場合は数量と価格をこの表へ追加する。

## 実機測定が必要な項目

実機測定が必要な項目は、シリコンタイヤの荷重-変位、実接触幅・接触斑・肩の丸み、タイヤ/アクリル摩擦とクリープ、床転がり抵抗、磁石法線力・横剛性・角度依存性、マストキャップ実接触荷重配分である。
