# AIDA 購入リスト（2026-12-09）

対象構成: **2輪差動台車 + マスト首振りサーボ + 磁気結合ヘッド**。本体電装は `firmware/body`、頭部電装は `firmware/head`、音声入出力はサーバー判断層のASR/TTS契約に合わせる。購入数量は実装数に予備を含めた発注数。価格は2026-12-09時点の表示価格または直近確認価格で、送料は含まない。

> 注文専用の統合表。4輪クロスオムニは保険案なので本表では買わない。本体ファームウェアのピン割当は4輪版のままなので、2輪差動へ配線するときは `firmware/body/esp32/board_config.h` を更新する。

## 統合発注表

| 区分 | 部品・型番 | 実装数 | 発注数（予備込み） | 単価 | 小計 | 日本の購入先 | 用途・注意 |
|---|---|---:|---:|---:|---:|---|---|
| 本体制御 | ESP32-S3-DevKitC-1-N8（ESP32-S3-WROOM-1-N8） | 1 | 2（1予備） | ¥2,300 | ¥4,600 | [秋月電子](https://akizukidenshi.com/catalog/g/gM-17073/) / [参考情報](https://robot-jp.com/wiki/index.php/Parts:DevBoard:ESP32-S3-DevKitC-1) | 本体主制御。PSRAM付きN8R8ではなくN8を選び、GPIO35-37をIMU用に使えるようにする |
| モーター | 秋月 MG12A06E-060310-50 エンコーダ付きギアモーター 6V 50:1 | 2 | 4（2予備） | ¥2,300 | ¥9,200 | [秋月電子](https://akizukidenshi.com/catalog/g/g130984/) / [仕様PDF](https://akizukidenshi.com/goodsaffix/MG12E.pdf) | 2輪差動の左右駆動。予備2個は故障交換と4輪比較用。定格180rpm、7PPR×50、出力軸1400counts/rev。通販在庫384個確認 |
| モータードライバ | Pololu DRV8833 Dual Motor Driver Carrier | 1 | 2（1予備） | ¥1,999 | ¥3,998 | [スイッチサイエンス](https://www.switch-science.com/products/1636) | 1枚で左右2ch。25kHz PWM、2.7-10.8V、1.2A連続/ch |
| IMU | ICM-42688-P 6軸センサーモジュール | 1 | 2（1予備） | ¥1,320 | ¥2,640 | [Strawberry Linux](https://strawberry-linux.com/catalog/items?code=42688) | 本体姿勢・滑り検出。SPI優先、I2C也可。磁気センサーなし |
| ToF | Pololu VL53L4CD ToF距離センサー | 3 | 4（1予備） | ¥3,058 | ¥12,232 | [スイッチサイエンス](https://www.switch-science.com/products/9913) | テーブル縁検知。100Hz、最大1.2m、1mm分解能。XSHUTでI2Cアドレスを振り分ける |
| 顔表示 | Waveshare ESP32-S3-Touch-LCD-1.28（GC9A01A、QMI8658） | 1 | 2（1予備） | ¥8,255 | ¥16,510 | [Amazon](https://www.amazon.co.jp/waveshare/dp/B0CM68M8LR) | 頭部の顔表示・頭部IMU・ESP-NOWノード。RobotShopは安いがオンデマンド表示なので即納はAmazon優先 |
| カメラ | Seeed Studio XIAO ESP32S3 Sense（OVカメラ付き） | 1 | 2（1予備） | ¥4,580 | ¥9,160 | [Amazon](https://www.amazon.co.jp/Seeed-Studio-ESP32S3-Sense-%E3%81%AF%E3%82%93%E3%81%A0%E4%BB%98%E3%81%8D%E6%B8%88%E3%81%BF/dp/B0DRNW6KMG) | 頭部カメラ専用。技適217-230892。はんだ付け済み版 |
| マイク | INMP441 I2S MEMSマイクモジュール | 1 | 2（1予備） | ¥749 | ¥1,498 | [Amazon](https://www.amazon.co.jp/-/en/Omnidirectional-Microphone-Interface-Precision-Ultra-small/dp/B084VN5NRR) | サーバーASR入力用。BCLK/LRC/DOUTのI2S。高精度品が必要になればICS-43434系へ換装検討 |
| 音声アンプ | MAX98357A搭載 I2Sオーディオモジュール SFE-DEV-14809 | 1 | 2（1予備） | ¥1,628 | ¥3,256 | [マルツ](https://www.marutsu.co.jp/pc/i/3622062/) | TTS出力用。BCLK/LRC/DIN。4Ω最大3.2W、出力はBTLなのでスピーカー端子をGNDへ落とさない |
| スピーカー | 28mm角メタルコーンスピーカー 8Ω 2W LF-K2828B112A | 1 | 2（1予備） | ¥484 | ¥968 | [共立エレショップ](https://eleshop.jp/shop/g/gG9H12C/) | 通常声量TTS用。重量と音圧を実測し、頭部/球側の最終配置を決める |
| 首振りサーボ | Hitec HS-5065MG デジタルミニサーボ | 1 | 2（1予備） | ¥8,745 | ¥17,490 | [マルツ](https://www.marutsu.co.jp/pc/i/2330054/) | マスト首振り。6Vで2.2kg·cm、0.11s/60°、11.9g、23.6×11.6×24mm、メタルギア/ボールベアリング。即納在庫4個確認。UBEC側へ接続する |
| 本体電池 | KEEPPOWER P1832J 18650 3200mAh 保護回路付き 2本組 | 2本 | 2組=4本（2本予備） | ¥3,400 | ¥6,800 | [楽天/日昇洋行](https://review.rakuten.co.jp/item/1/272105_10003115/1.1/) | 2S 7.4V本体電源。PSE表記、保護回路付き、同ロット2本を使う |
| 電池ボックス | 18650用2直列バッテリーボックス（スイッチ・リード線付き） | 1 | 2（1予備） | ¥749 | ¥1,498 | [Amazon](https://www.amazon.co.jp/dp/B0HK2L8GV3) | 90×42×18.8mm。2S直列。保護回路付きセルと組み合わせる |
| 充電器 | XTAR PB2SL V2 18650対応USB-C充電器 | 1 | 1 | ¥3,528 | ¥3,528 | [Amazon](https://www.amazon.co.jp/dp/B08TQVMXZH) | セルを取り出して1本ずつ充電。直列パックのまま充電しない |
| 5V電源 | Pololu S9V11E2F5 5V昇降圧レギュレータ | 1 | 2（1予備） | ¥924 | ¥1,848 | [スイッチサイエンス](https://www.switch-science.com/products/11379) | ESP32とセンサーのロジック系5V。モーター電源と分ける |
| サーボ電源 | HOBBYWING UBEC 3A スイッチモード（5V/6V切替） | 1 | 2（1予備） | ¥1,650 | ¥3,300 | [タイガー模型](https://www.tiger-m.org/products/detail.php?product_id=5771) | 首振りサーボ専用5V/6V 3A。ロジック用S9V11E2F5と分離し、サーボ電流でESP32を落とさない |
| 頭部電池 | 502030 LiPo 3.7V 200mAh JST付き | 1 | 2（1予備） | ¥694 | ¥1,388 | [Amazon](https://www.amazon.co.jp/-/en/502030-200mAh-0-74Wh-Battery-Electronics/dp/B0FSKWWYZK) | 頭部独立電源候補。JST極性とWaveshare側充電回路を確認 |
| 小物 | JST ZH/SHコネクタ、ピンヘッダ、配線、電解コンデンサ、熱収縮チューブ | 1式 | 1式（予備含む） | — | ¥3,000 | 秋月・マルツ・共立 | モーター6pin、丸液晶SH1.0、2.54mmピン、100µF級コンデンサ等 |
| 球殻 | アクリルドーム 外径150mm・厚さ2.5mm・フランジなし | 2 | 4（2予備） | ¥2,585 | ¥10,340 | [アクリ屋](https://www.acry-ya.com/products/detail/126/) | 2個で本番球殻、予備2個で割れ・加工失敗に備える。送料¥900程度 |
| 駆動輪 | Pololu Wheel 32×7mm Pair Black（item 1087） | 1組=2個 | 2組=4個（1組予備） | ¥874 | ¥1,748 | [RobotShop Japan](https://jp.robotshop.com/products/pololu-wheel-32-x-7mm-black-pair) | 2輪差動の駆動輪。シリコンタイヤ、3mm D軸プレスフィット。在庫が1組ならTME/DigiKeyも確認 |
| 磁石 | ネオジム磁石 N35 φ15×3mm MNT0578 | 4 | 8（4予備） | ¥110 | ¥880 | [マグテック](https://www.magtec.co.jp/shop/products/detail/12754) | マスト/頭部磁気結合。小型・安価なので欠け・紛失用に倍量確保 |
| バラスト | 鉛板 0.8×50×300mm（9545） | 1 | 2（1予備） | ¥1,538 | ¥3,076 | [モノタロウ](https://www.monotaro.com/p/6953/3529/) | 低重心化。前後ポケットへ切って入れ、遊びが出ないよう固定。鉛は手袋で扱う |
| 滑り止め | 中興化成 PTFE粘着テープ ASF110FR-13X10 | 1 | 1（長さに余裕） | ¥1,428 | ¥1,428 | [モノタロウ](https://www.monotaro.com/p/3126/4880/) | 磁気ヘッドの滑り・横ずれせん断力調整。13mm×10m |
| ネジ | M3×30 ナベ小ねじ SUS 4本入り | 2袋=8本 | 3袋=12本（1袋予備） | ¥153 | ¥459 | [モノタロウ](https://www.monotaro.com/p/1460/3578/) | マスト/フランジ固定用。M3ナットと組み合わせる |
| ナット | M3 六角ナット Y812-0003 50個入り | 1袋 | 1袋（袋内予備多数） | ¥318 | ¥318 | [モノタロウ](https://www.monotaro.com/p/2529/0477/) | M3×30ねじの受け側 |
| 固定材 | TRUSCO マジックバンド MKT-1015-BK | 1 | 1（長さに余裕） | ¥417 | ¥417 | [モノタロウ](https://www.monotaro.com/p/3955/1556/) | 電池ボックス、バラスト、基板類の固定 |
| 接着剤 | セメダイン ハイスーパー5 CA-187 | 1 | 1 | ¥439 | ¥439 | [モノタロウ](https://www.monotaro.com/p/3491/8642/) | PETG/金属/磁石の固定。5分硬化型エポキシ |
| 3Dプリント材料 | Polymaker PETG Black 1.75mm 1kg | 1 | 1（予備余力あり） | ¥3,400 | ¥3,400 | [SK本舗](https://skhonpo.com/products/polymaker-petg-1kg) | 台車フレーム、モータークレードル、マスト、磁石ホルダの印刷材料 |

## 概算

- 電装・音声・電源小計: **約¥102,914**
- 機構小計: **約¥22,505**
- 合計: **約¥125,419 + 送料**

Hard Botの本番実装分は商品小計¥27,675（アクリ屋送料¥900は別）。上の機構小計は割れ・欠け・加工失敗に備えた予備込み発注数へ換算した金額。

## 車型4輪フォールバック（今回は発注しない）

統合発注表の予備をそのまま実装へ回せば、Pololu 32mmホイール2組とモーター4個は既に手元に揃う。フォールバック構成でも予備を維持する場合だけ、下記を追加する。

| 追加部品 | 追加数 | 単価 | 購入先 |
|---|---:|---:|---|
| Pololu Wheel 32×7mm Pair Black（item 1087） | 1組 | $4.67 + 送料 | [TME](https://www.tme.com/jp/ja/details/pololu-1087/robotto-gong-xuetorc-yongakusesari/pololu/pololu-wheel-32x7mm-pair-black/) |
| 秋月 MG12A06E-060310-50 エンコーダ付きギアモーター | 2個 | ¥2,300 | [秋月電子](https://akizukidenshi.com/catalog/g/g130984/) |

キャスター、プリロードばね、オムニ輪、38mm用ハブは買わない。

## 注文前確認

1. ESP32-S3はPSRAMなしN8を優先する。N8R8を使う場合はGPIO35-37がPSRAMへ割り当てられるため、IMUピンを再割当する。
2. Pololu 32mmホイールはRobotShopの在庫が薄い。2組入手できなければTMEまたはDigiKeyのPololu品を使う。
3. Waveshare丸液晶は国内だとオンデマンド表示があり得る。到着が遅い場合はAmazonのWaveshare出品かWaveshare直販へ切り替える。
4. 首振りサーボはHS-5065MGを基準にする。実測でトルク不足なら同寸法の上位メタルギアサーボへ換え、サーボ電流とUBEC温度を同時に確認する。
5. 18650は同型番・同ロットで揃え、直列パックのまま充電しない。
