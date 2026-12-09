export const sphere = Object.freeze({ radius: 75, innerRadius: 72.5, wheelRadius: 16, halfTrack: 25, stagger: 6.5 });

export const mechanisms = [
  { id: 'differential', title: '2輪差速台車', short: '本番の基準案', kind: 'baseline', drive: 'differential', addon: null,
    lead: '左右の車輪の速度差で、進む方向を変える。',
    action: '同速なら前後進。左右で回転速度を変えると台車が旋回し、マストと頭も向きを変えます。',
    benefit: 'モーター2個で構成できる、現在の本番候補。', limit: '横へは直接進めません。旋回時の滑りと頭の追従は実測が必要です。',
    spec: 'φ32 × 7 mm / トレッド50 mm / N20 × 2', focus: '2つの駆動輪', color: '#317cff' },
  { id: 'reaction', title: '縦型リアクションホイール', short: '回転の反力を使う', kind: 'concept', drive: 'differential', addon: 'reaction',
    lead: '内部の円盤を加減速して、台車の傾きを補う。',
    action: '縦置き円盤の回転加速度と逆向きに、台車へ反力が働きます。表示は円盤の回転と微小な傾きの説明です。',
    benefit: '車輪だけで作れない、小さな揺れや姿勢補正を狙えます。', limit: '定速回転では反力は増えません。回転数の飽和対策と、円盤・マストの干渉確認が必要です。',
    spec: '追加円盤 φ44 × 6 mm（仮）/ 車輪は基準案と同じ', focus: '縦置き円盤', color: '#f59a35' },
  { id: 'battery', title: 'スライド式バッテリー', short: '重心を動かす', kind: 'concept', drive: 'differential', addon: 'battery',
    lead: '電池を左右に動かして、重心の位置を変える。',
    action: 'レール上の電池を移動させ、静的な重心の偏りを作ります。重い電池を追加のおもりとしても利用する案です。',
    benefit: '傾きの調整と、左右に揺れる表情を狙えます。', limit: '表示の±10 mmストロークは仮です。駆動装置・配線・球殻との隙間は未設計です。',
    spec: '18650 × 2 / 左右ストローク ±10 mm（仮）', focus: '電池とスライドレール', color: '#a06adb' },
  { id: 'gyro', title: 'ジャイロスタビライザー', short: '回転軸を傾ける', kind: 'concept', drive: 'differential', addon: 'gyro',
    lead: '高速回転する円盤の軸を動かし、姿勢に力を加える。',
    action: 'ジンバルで回転軸を傾けるCMG方式の概念です。単に円盤を回すだけでなく、軸の向きを制御します。',
    benefit: '車輪とは別に姿勢へ働きかける研究案です。', limit: 'ジンバル角の限界、特異姿勢、電力と騒音が課題です。単独で全姿勢を安定化できる保証はありません。',
    spec: 'ジンバル外径 φ54 mm（仮）/ 回転数は未選定', focus: '円盤とジンバル', color: '#df7482' },
  { id: 'turntable', title: 'マストの首振り台', short: '進行方向と視線を分ける', kind: 'concept', drive: 'differential', addon: 'turntable',
    lead: '磁石を載せた台を回し、頭だけ相手に向ける。',
    action: 'マスト上部の回転台が、2個のオフセット磁石を回します。頭側が磁気結合で追従する構成案です。',
    benefit: '走行中も、進行方向とは別に頭を向けられます。', limit: '磁気伝達トルクと摺動摩擦の実測が必要です。連続回転の配線・回転軸・減速機は未設計です。',
    spec: '上部回転台 φ34 mm（仮）/ 表示振幅 ±60°', focus: '磁石の回転台と頭', color: '#30a890' },
  { id: 'ball', title: 'オムニボール駆動', short: '内部の球をローラーで駆動', kind: 'concept', drive: 'ball', addon: null,
    lead: '小さな駆動球を介して、球殻へ回転を伝える。',
    action: '直交する駆動ローラーで内部ボールを回し、外側の球殻を駆動する案です。接触関係だけを簡略表示しています。',
    benefit: '前後と左右の駆動を、一つの接触部に集める研究案です。', limit: 'ローラー予圧、伝達損失、支持構造、滑りが未検証です。図の配置だけで全方向移動が成立するわけではありません。',
    spec: '内部ボール φ36 mm（仮）/ 接触支持は省略', focus: '内部ボールとローラー', color: '#3bacc0' },
  { id: 'cross', title: '4輪クロスオムニ', short: '初回転がし用', kind: 'prototype', drive: 'cross', addon: null,
    lead: '直交する4輪で、前後と左右を駆動する。',
    action: '小さな受動ローラーを持つオムニホイールを4方向に配置。直交する2組の回転を組み合わせます。',
    benefit: '購入済み部品で、初回転がしを始める構成です。', limit: '接触抵抗、予圧の不均一、モーター4個の体積が課題です。本番候補は2輪差速です。',
    spec: 'Vstone φ38 mm / N20 × 4 / 直交配置', focus: '4つのオムニホイール', color: '#658975' },
  { id: 'tri', title: '倒立Ballbot型・3オムニ輪', short: 'NEW / 前後・横移動・その場旋回', kind: 'concept', drive: 'tri', addon: null,
    lead: '45°傾けた3輪で、球を好きな方向へ転がす。',
    action: '球の内面へ120°間隔でオムニ輪を当てる、Ballbotを裏返した構成。動作デモで前後進・横移動・その場旋回を切り替えると、3輪の回転の組み合わせが変わります。',
    benefit: '向きを変えずに横へ移動し、その場でマストと頭を回すことを狙う一体型ユニットです。',
    limit: '車輪径・支持は仮。接触予圧、横滑り、モーターの収納、球殻との摩擦と実機制御は未検証です。動きは幾何に基づく説明で、安定性や旋回性能の保証ではありません。',
    spec: '3輪 × 120° / 車軸傾斜45° / φ32 mm（仮）', focus: '45°の3輪と三角フレーム', color: '#5364df' },
  { id: 'liquid', title: '液体バラスト', short: 'NEW / 水を送って重心を移す', kind: 'concept', drive: 'differential', addon: 'liquid',
    lead: '前後のタンクへ水を送り、おもりを形ごと変える。',
    action: '小型ポンプが前後タンク間で水を移します。水色の液面と黄色の「水だけの重心」が連動します。基準の2輪台車へ追加する案で、水だけで自在に走行する方式ではありません。',
    benefit: '固体のおもりをレールで動かさず、傾き補正や揺れの打ち消しを狙います。静音化は目標で、実証済みではありません。',
    limit: '液漏れ、気泡、スロッシング、応答遅れ、ポンプ音が課題です。揺れの打ち消しや実際の機体重心は計算していません。配管・防水・収納寸法は未設計です。',
    spec: '水 合計12 mL / 前後各1.8〜10.2 mL / タンク間68 mm（仮）', focus: '前後タンク・ポンプ・配管', color: '#169dad' },
  { id: 'x45', title: 'X型4輪オムニ・45°', short: 'NEW / 放射方向からタイヤを45°回す', kind: 'concept', drive: 'x45', addon: null,
    lead: 'Xの4隅に置いた車輪の向きを、上から見て45°回す。',
    action: '橙の破線が球の中心からの放射方向、水色の両矢印がタイヤの駆動方向です。その間の小さい角度が45°。上下に45°傾ける3輪案とは別です。「上面」で平面配置を、「立体」で4輪の向きを確認できます。',
    benefit: '前後・横移動に加え、内部ユニットと頭部のその場旋回を狙う4輪案です。',
    limit: '再シミュレーションの平面配置を立体化した説明図です。車輪の高さ・支持は仮で、球面接触を成立させる車軸の上下傾斜、予圧、収納、実機の安定性は未検証です。',
    spec: '対角線45° / 135°上の4輪・配置半径52.64 mm / 放射方向＋45° / φ38.1 mm / N20 × 4', focus: '橙：放射線 / 水色：駆動方向 / 間が45°', color: '#008eaa' },
];

export function getMechanism(id) {
  const mechanism = mechanisms.find(item => item.id === id);
  if (!mechanism) throw new RangeError(`Unknown mechanism: ${id}`);
  return mechanism;
}

export function differentialWheelCenters() {
  return [-1, 1].map(side => ({
    x: side * sphere.stagger, y: -Math.sqrt(sphere.innerRadius ** 2 - sphere.stagger ** 2 - sphere.halfTrack ** 2) + sphere.wheelRadius,
    z: side * sphere.halfTrack,
  }));
}

// The axle is tangent to the shell and inclined 45° above horizontal.
export function triOmniLayout() {
  const q = Math.SQRT1_2;
  return Array.from({ length: 3 }, (_, i) => {
    const angle = i * Math.PI * 2 / 3;
    const normal = [Math.sin(angle) * q, -q, Math.cos(angle) * q];
    return { normal, axle: [Math.sin(angle) * q, q, Math.cos(angle) * q],
      center: normal.map(value => value * (sphere.innerRadius - sphere.wheelRadius)) };
  });
}

export function xOmniLayout() {
  return [Math.PI / 4, Math.PI * 3 / 4].flatMap(axis => [-1, 1].map(side => {
    const angle = axis + Math.PI / 4;
    const radial = [side * Math.sin(axis), 0, side * Math.cos(axis)];
    return {
      center: [radial[0] * 52.64, -9.2815, radial[2] * 52.64],
      radial, angle, drive: [Math.sin(angle), 0, Math.cos(angle)],
    };
  }));
}

export function motionOptions(id) {
  const item = getMechanism(id);
  return [
    { value: 'mechanism', label: item.addon === 'liquid' ? '水を前後へ送る' : item.addon ? '追加機構の動き' : '静止して構成を見る' },
    { value: 'forward', label: '前後進' },
    ...(['tri', 'x45'].includes(item.drive) ? [{ value: 'lateral', label: '横移動' }] : []),
    ...(['differential', 'tri', 'x45'].includes(item.drive) ? [{ value: 'turn', label: 'その場旋回' }] : []),
  ];
}

export function mechanismPose(id, phase) {
  const { addon } = getMechanism(id);
  const liquidFront = addon === 'liquid' ? 0.5 + Math.sin(phase) * 0.35 : 0.5;
  return {
    rotor: phase * 5 + Math.sin(phase) * 2,
    battery: addon === 'battery' ? Math.sin(phase) * 10 : 0,
    gimbal: addon === 'gyro' ? Math.sin(phase) * Math.PI / 5 : 0,
    headYaw: addon === 'turntable' ? Math.sin(phase) * Math.PI / 3 : 0,
    tilt: addon === 'reaction' ? Math.sin(phase) * 0.035 : 0,
    liquidFront,
    liquidCG: {
      y: -12 + 12 * (liquidFront ** 2 + (1 - liquidFront) ** 2),
      z: (2 * liquidFront - 1) * 34,
    },
  };
}

export function wheelAngles(drive, motion, phase) {
  if (drive === 'ball') return [];
  const distance = Math.sin(phase) * 28;
  if (drive === 'x45') {
    return xOmniLayout().map(({ center, drive: direction }) => {
      if (motion === 'forward') return distance * direction[2] / 19.05;
      if (motion === 'lateral') return distance * direction[0] / 19.05;
      if (motion === 'turn') return Math.sin(phase) * 0.6 * (center[2] * direction[0] - center[0] * direction[2]) / 19.05;
      return 0;
    });
  }
  if (drive === 'tri') {
    // Project shell rolling onto each axle; yaw counters carrier motion.
    const rolling = sphere.innerRadius / sphere.radius * distance / sphere.wheelRadius;
    return triOmniLayout().map(({ axle }) => motion === 'forward' ? rolling * axle[0]
      : motion === 'lateral' ? -rolling * axle[2]
        : motion === 'turn' ? -sphere.innerRadius / sphere.wheelRadius * Math.sin(phase) * 0.6 * axle[1] : 0);
  }
  if (drive === 'cross') {
    return motion === 'forward' ? [distance / 19.05, 0, -distance / 19.05, 0] : [0, 0, 0, 0];
  }
  if (motion === 'forward') return [distance / 16, distance / 16];
  if (motion === 'turn') {
    const angle = Math.sin(phase) * 0.6 * 25 / 16;
    return [angle, -angle];
  }
  return [0, 0];
}
