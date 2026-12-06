# AIDA Mechanism Lab

ブラウザで7つの駆動機構を比較する、日本語の概念ビューアーです。

## 実行

```sh
npm ci
npm run dev -- --host 0.0.0.0
```

トップページが機構比較、`/studio.html` が従来のDesign Studio、`/explainer.html` が既存の説明アニメーションです。`?mechanism=battery` などで選択案を共有できます。

```sh
npm test
npm run build
npm run preview -- --host 0.0.0.0 --port 4173
```

## 表示の根拠

| 対象 | 根拠と省略 |
| --- | --- |
| 球殻 | 外径150 mm・肉厚2.5 mmの公称寸法 |
| 2輪差速 | [PR #34](https://github.com/ai-shizu/aida-host-robot/pull/34) の32×7 mm車輪、トレッド50 mm、前後ずらし±6.5 mm、球面接触から求める車輪中心。支持・電装は簡略形状 |
| 4輪クロス | 既存CADの車輪半径19.05 mm、幅23.4 mm、中心高さ−9.2815 mm・水平半径52.638 mmを参照。支持は簡略形状 |
| A頭部 | 既存の軽量STLを再利用。目・塗装・アンテナは表示用形状 |
| 追加案 | 円盤44 mm、電池移動±10 mm、ジンバル外径54 mm、首振り台34 mm、内部ボール36 mmは説明用の仮寸法 |

追加案は収納設計、製造用CAD、動力学シミュレーションではありません。機構の動き、前後進、旋回は説明用の周期アニメーションです。回転数、伝達効率、安定性、接触力、磁気追従は計算していません。リアクションホイールの反力は回転速度ではなく回転加速度によるため、定速回転で姿勢補正を継続できることを示しません。

## 構成

`mechanisms-model.js` のregistryが各案の説明、基準寸法、動作姿勢を持ちます。`mechanisms-scene.js` が3D表示、`mechanisms.js` が選択と操作の状態を持ちます。旧Design Studioのモデルとファームウェアは変更していません。
