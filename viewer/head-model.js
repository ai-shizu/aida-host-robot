export const HEAD_VIEWER_REVISION = '2026-12-23 LCD-less production head';

export function cadToScenePoint(point) {
  const [x, y, z] = point;
  return [x, z, -y];
}

export function cadToSceneSize(size) {
  const [x, y, z] = size;
  return [x, z, y];
}

export const stlParts = [
  {
    id: 'shellFront',
    no: '01',
    name: 'frontコスメティックシェル',
    short: 'BB-8風 front shell',
    color: '#eee7d8',
    kind: 'shell',
    fileKey: 'front',
    explode: [-48, 8, 18],
    labelPoint: [-28, -28, 38],
    spec: 'LW-PLA / 推定4.64 g',
    body: '半球ドーム、短円筒、逆円錐フレア、メインアイベゼル、カメラポート、アンテナソケットを持つ本番概念Aの前面側です。',
  },
  {
    id: 'shellRear',
    no: '02',
    name: 'rearコスメティックシェル',
    short: 'BB-8風 rear shell',
    color: '#e5ddce',
    kind: 'shell',
    fileKey: 'rear',
    explode: [48, 4, -18],
    labelPoint: [26, 28, 35],
    spec: 'LW-PLA / 推定4.41 g',
    body: 'frontとの2分割で、機能コアを分解せず外装を外せるようにした後面側です。周方向パネルラインは塗装またはデカールで表現します。',
  },
  {
    id: 'fixedEye',
    no: '03',
    name: '固定黒アイ挿入部',
    short: 'fixed black optical insert',
    color: '#07090d',
    kind: 'eye',
    fileKey: 'eye',
    explode: [-45, 35, -15],
    labelPoint: [-9, -41, 24],
    spec: '黒PETG / 推定5.90 g',
    body: '丸型LCDの代わりに入れる固定光学レンズ形状です。フランジ下面をベッド側にして印刷し、frontシェル裏側から foam tape または少量のシリコン接着剤で保持します。',
  },
  {
    id: 'core',
    no: '04',
    name: '機能インナーコア',
    short: 'functional inner core',
    color: '#b9c2cc',
    kind: 'core',
    fileKey: 'core',
    explode: [0, 0, 0],
    labelPoint: [-23, 5, 15],
    spec: 'PETG / 推定12.51 g',
    body: 'φ15×3磁石、PTFEパッド、XIAO Sense、DTP502035、JST-PH breakout、カメラモジュール、マイク音響チムニーを保持します。丸型LCDポケットはありません。',
  },
  {
    id: 'rearCover',
    no: '05',
    name: 'リアカバー',
    short: 'rear electronics cover',
    color: '#8f9aa6',
    kind: 'core',
    fileKey: 'cover',
    explode: [0, -18, -28],
    labelPoint: [0, 14, 18],
    spec: 'PETG / 推定0.67 g',
    body: '電装トレイの後ろ開口を閉じる薄いカバーです。M2セルフタッピングねじで固定します。',
  },
];

export const referenceParts = [
  {
    id: 'xiao',
    no: 'E1',
    name: 'XIAO ESP32S3 Sense',
    short: 'camera + PDM microphone node',
    color: '#275da8',
    kind: 'electronics',
    shape: 'box',
    cadCenter: [3.0, -0.5, 16.0],
    cadSize: [22.5, 19.0, 8.8],
    explode: [0, 42, 0],
    labelPoint: [3, -0.5, 16],
    spec: '簡略envelope 22.5×19.0×8.8 mm',
    body: '本番頭部の唯一の制御基板です。カメラ撮影、PDMマイク、ESP-NOW heartbeatを担当します。顔表示と頭部IMUはありません。',
  },
  {
    id: 'camera',
    no: 'E2',
    name: 'XIAO Senseカメラ',
    short: 'unfolded camera module',
    color: '#141a22',
    kind: 'electronics',
    shape: 'box',
    cadCenter: [20.0, -22.25, 22.0],
    cadSize: [8.0, 6.5, 8.0],
    explode: [38, 32, 24],
    labelPoint: [20, -26, 22],
    spec: 'QVGA JPEG / 要求時撮影',
    body: 'FPCを展開して前面ポケットへ入れます。連続配信は10秒で自動停止し、通常はCaptureOnceを使います。',
  },
  {
    id: 'battery',
    no: 'E3',
    name: 'DTP502035 LiPo',
    short: '300 mAh head battery',
    color: '#26334f',
    kind: 'electronics',
    shape: 'box',
    cadCenter: [0.0, -6.0, 7.8],
    cadSize: [38.0, 21.0, 6.2],
    explode: [-38, 20, 0],
    labelPoint: [-14, -8, 8],
    spec: '3.7 V 300 mAh / 連続300 mA上限',
    body: '頭部独立電源です。カメラ撮影ピークに対する余裕が小さいため、実機で電圧低下・brownout・発熱を確認します。',
  },
  {
    id: 'breakout',
    no: 'E4',
    name: 'JST-PH breakout',
    short: 'Adafruit 1862 battery interface',
    color: '#16865a',
    kind: 'electronics',
    shape: 'box',
    cadCenter: [3.0, -3.0, 26.0],
    cadSize: [13.5, 10.5, 8.0],
    explode: [18, 52, -14],
    labelPoint: [3, -3, 30],
    spec: '電池の脱着・充電インターフェース',
    body: 'DTP502035の線側PHR-2を受ける基板側インターフェースです。XIAOのBATパッドへ直接配線します。',
  },
  {
    id: 'plugWire',
    no: 'E5',
    name: 'プラグ・線曲げ包絡',
    short: 'plug and wire-bend allowance',
    color: '#c8443c',
    kind: 'wire',
    shape: 'box',
    cadCenter: [14.75, -3.0, 26.0],
    cadSize: [10.0, 7.0, 7.0],
    explode: [38, 52, -18],
    labelPoint: [18, -3, 26],
    spec: '+X方向10 mmの作業包絡',
    body: '実際の部品ではなく、嵌合と線曲げに必要な検証包絡です。半透明で表示します。',
  },
  {
    id: 'magnets',
    no: 'M1',
    name: 'ネオジム磁石',
    short: 'Ø15×3 mm magnets',
    color: '#e27a45',
    kind: 'magnet',
    shape: 'magnets',
    cadCenter: [0, 0, -1.15],
    cadSize: [16.5, 3.0, 15.0],
    explode: [-30, -22, 0],
    labelPoint: [8.25, 0, -1],
    spec: 'Ø15×3 mm / 2個',
    body: '頭部を球殻上面へ保持する購入磁石です。2個を磁石ポケットへ入れます。',
  },
  {
    id: 'ptfePads',
    no: 'M2',
    name: 'PTFEパッド',
    short: 'low-friction contact pads',
    color: '#f0eee4',
    kind: 'pad',
    shape: 'ptfePads',
    cadCenter: [0, 0, -2.35],
    cadSize: [46.0, 1.5, 30.0],
    explode: [30, -26, 0],
    labelPoint: [0, 13, -2],
    spec: '0.8 mm PTFE dots',
    body: '頭部が球殻内面へ接触する低摩擦パッドです。中央・左右・後方に配置します。',
  },
];

export const magnetPositions = [-8.25, 8.25].map(x => ({
  cadCenter: [x, 0, -1.15],
  radius: 7.5,
  thickness: 3.0,
}));

export const ptfePadPositions = [
  [-18.0, -17.0, -2.35],
  [18.0, -17.0, -2.35],
  [0.0, 13.0, -2.35],
];

export const validationFacts = [
  ['印刷STL', '8/8 watertight'],
  ['印刷部品干渉', '0.0 mm³'],
  ['頭部総重量', '推定51.73 g'],
  ['マイク音孔', '閉塞0.0 mm³'],
  ['残る確認', '印刷fit・実機電流・ESP-NOW'],
];

export function explodeVector(part, amount) {
  const scale = Math.max(0, Math.min(100, amount)) / 100;
  return part.explode.map(value => value * scale + 0);
}

export function allPartMetadata() {
  return [...stlParts, ...referenceParts];
}
