// Source dimensions are distinguished from illustrative packaging dimensions.
export const defaults = Object.freeze({ diameter: 140, shell: 2.5, headDiameter: 60, headHeight: 30, gap: 3 });
export function dimensions(diameter = defaults.diameter) {
  if (!Number.isFinite(diameter) || diameter < 120 || diameter > 150) throw new RangeError('球径は120〜150 mm');
  const scale = diameter / defaults.diameter;
  return { ...defaults, diameter, radius: diameter / 2, scale,
    innerRadius: diameter / 2 - defaults.shell,
    totalHeight: diameter + defaults.gap + defaults.headHeight,
    // The illustrative chassis scales with shell diameter; boards remain symbolic.
    wheelRadius: 12 * scale,
    wheelOffset: (diameter / 2 - defaults.shell - 12 * scale) * Math.sin(Math.PI / 3),
    wheelY: -(diameter / 2 - defaults.shell - 12 * scale) * Math.cos(Math.PI / 3),
    keelY: -48 * scale, platformY: -25 * scale };
}
export function stoppingDistance(speed, latency, deceleration, margin) {
  if (![speed, latency, deceleration, margin].every(Number.isFinite) || speed < 0 || latency < 0 || deceleration <= 0 || margin < 0) throw new RangeError('正の減速度と非負の速度・遅延・余裕が必要です');
  return speed * latency + speed * speed / (2 * deceleration) + margin;
}
export function accelerationTorque(mass = 0.8, radius = 0.07, acceleration = 0.3) {
  // Ideal thin spherical shell, pure rolling: translation + rotation.
  return (1 + 2 / 3) * mass * acceleration * radius;
}
export const parts = [
  { id:'shell', no:'01', name:'分割式球殻', en:'Spherical shell', color:'#b9cbd7', spec:'外径120–150 mm（原案）', body:'既製の透明アクリル球を想定。表示の外径140 mm・肉厚2.5 mmは検討値です。継ぎ目の段差、真球度、内面摩擦で走行が変わります。', status:'原案 + 仮寸法', note:'図面は加工用CADではありません。既製品の実測を優先。' },
  { id:'head', no:'02', name:'磁気結合ヘッド', en:'Magnetic head', color:'#c8b79b', spec:'φ60 × H30 mm（仮）', body:'1.28インチ丸液晶ボードとXIAO ESP32S3 Senseを概念配置。原案の100 g級に対し、軽量化案50–60 gは未確定。収納・放熱・電池重量の再配分が必要です。', status:'配置検討', note:'頭部寸法・支持ローラー・基板形状は説明用。' },
  { id:'magnet', no:'03', name:'磁気カップリング', en:'Magnetic coupling', color:'#dd9e5d', spec:'内外2対の磁石（仮）', body:'内側の支持ブリッジと外側ヘッドを球殻越しに連結する案。非対称配置で向きの基準を設けることを検討します。磁力・間隙・頭部摩擦は未測定です。', status:'要試作', note:'頭のyawは磁石だけでは保証されません。首振り機構を別途検証。' },
  { id:'drive', no:'04', name:'クロス型4輪駆動', en:'Cross drive', color:'#527a85', spec:'N20 × 4 / オムニφ24 mm（仮）', body:'直交2対のオムニホイールを内面に押し当てる原案。球殻との押付け機構は省略した概念配置です。予圧・すべり・逆駆動損失を実機で確認します。', status:'原案 + 仮寸法', note:'失速トルクは連続使用トルクではありません。速度と電流の実測が必要。' },
  { id:'electronics', no:'05', name:'本体制御・電源', en:'Controller & power', color:'#668b6e', spec:'ESP32 / IMU / 電池（形状は仮）', body:'本体ESP32がモーター・IMU・ToFを監視し、通信断や危険時はローカルで停止。電池は低い位置に固定する案です。基板・電源容量・配線は未確定。', status:'構成案', note:'電源スイッチ、保護回路、充電口、整備経路を確保。' },
  { id:'keel', no:'06', name:'低重心キール', en:'Ballast keel', color:'#7a828d', spec:'下方48 mm（球径140 mm時・仮）', body:'駆動ユニットを立て直す下部のおもり。電池を含む重心とモーター反力の釣り合いが重要です。表示の重心マークは方向説明で、計算結果ではありません。', status:'要実測', note:'重量配分・復元モーメント・最大加速度をまとめて測定。' },
  { id:'sensor', no:'07', name:'テーブル縁検知', en:'Edge sensing / ToF', color:'#bd814e', spec:'ToF × 1（原案）', body:'図では内部前下方に仮配置。回転球殻と継ぎ目越しの測距は成立未確認で、単一センサーでは全方向を覆えません。光路・遮蔽・欠測時停止を優先検証。', status:'重要・未検証', note:'点線は必要な光路の説明です。検知性能や安全範囲を保証しません。' },
];
export const reviews = [
  {level:'優先 01', title:'縁を「検知できる配置」がまだない', tag:'安全', issue:'本体内のToFは、回転するアクリル球殻・継ぎ目の反射や遮蔽の影響を受けます。1方向の検知だけでは横移動・退避を含む全方向の落下防止になりません。', action:'実球殻越しに天板・縁・黒色面で測定。欠測と通信断で停止し、未検知方向の移動を許可しない。本体停止系をサーバーから独立させる。', source:'build_pdf.py:104,183 / 縁検知方式は原案、成立性は未検証' },
  {level:'優先 02', title:'球の向きと頭の向きは、別の自由度', tag:'機構', issue:'原案は「その場旋回で磁気結合が頭を連れ回す」としていますが、球対称な殻と受動磁気結合だけでは、yawの追従と保持は保証できません。', action:'非対称磁石・独立首振り・摩擦伝達の方式を比較。頭部質量、球殻厚、磁石間隙を変え、保持力と回転伝達を実測する。', source:'build_pdf.py:93,103 / 独立yaw機構は追加検討案' },
  {level:'優先 03', title:'「N20なら余裕十分」はまだ言えない', tag:'駆動', issue:'原案の約0.01 N·mは球殻の回転慣性中心の見積り。並進加速、転がり抵抗、頭部摺動、4輪の接触損失、ギア効率を含める必要があります。失速トルクとの比較は連続運転の根拠になりません。', action:'薄肉球・すべりなしの理想値でも (5/3)mar ≈ 0.028 N·m（0.8 kg・r=0.07 m・a=0.3 m/s²）。車輪半径・減速比で軸トルクに換算し、実負荷の速度・電流・発熱を確認。', source:'build_pdf.py:101–102 / 0.028 N·mは理想化モデルの再計算' },
  {level:'優先 04', title:'140 mmの中に、整備できる形で収める', tag:'実装', issue:'原案の頭部100 g級と軽量化案50–60 gには開きがあります。4モーター、予圧機構、磁気支持、電池・配線・コネクターの干渉余裕はまだありません。', action:'実部品の外形と重量を採寸して重量表を作る。頭部を軽くし、音響部を本体へ分離する案を比較。分割球の開閉・電源断・充電の手順を試す。', source:'build_pdf.py:103,105 / 軽量化案は設計確定ではない' },
];
