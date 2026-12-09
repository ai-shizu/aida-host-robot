import './mechanisms.css';
import { mechanisms, getMechanism, motionOptions, mechanismPose } from './mechanisms-model.js';
import { MechanismScene } from './mechanisms-scene.js';

const requested = new URLSearchParams(location.search).get('mechanism');
let selected = mechanisms.some(item => item.id === requested) ? requested : 'tri';
let scene;
document.querySelector('#app').innerHTML = `
  <header class="topbar">
    <a class="brand" href="./"><img src="/aida-icon.svg" alt=""><strong>AIDA</strong><span>Mechanism Lab</span></a>
    <nav class="toplinks" aria-label="関連ページ"><a href="/studio.html">設計資料</a><a href="https://github.com/ai-shizu/aida-host-robot/pull/34" target="_blank" rel="noreferrer">本番CAD ↗</a></nav>
  </header>
  <main>
    <section class="heading"><div><div class="eyebrow">DRIVE MECHANISM STUDY</div><h1>球の中のしくみを、比べる。</h1><p>機構を選んで、回して、動かす。AIDAの次の駆動を考える3Dワークスペース。</p></div><div class="dimension"><strong>φ150</strong> mm<span>球内径 φ145 mm / 頭部 A</span></div></section>
    <div class="workbench">
      <aside class="sidebar" aria-label="機構の選択"><h2 class="section-label">駆動機構 <span> / ${mechanisms.length} IDEAS</span></h2><div id="variants">${mechanisms.map((item, index) => `<button class="variant" data-mechanism="${item.id}" aria-pressed="${selected === item.id}" style="--variant:${item.color}"><span class="number">${String(index + 1).padStart(2, '0')}</span><span><strong>${item.title}</strong><small>${item.short}</small></span><i class="dot"></i></button>`).join('')}</div><p class="sidebar-note">NEW：08 傾斜3輪 / 09 液体バラスト。<br>02〜05・09は2輪台車への追加案。<br>追加機構の寸法は仮です。</p></aside>
      <section class="viewport" aria-label="3D比較ビュー"><div id="stage"></div><div class="stage-top"><span><i class="live"></i>AIDA / MECHANISM LAB</span><button id="reset">表示をリセット</button></div><div class="stage-caption" id="stage-caption"></div><div class="loading" id="loading" role="status">A頭部の形状を読み込み中…</div><div class="zoom-controls" aria-label="拡大縮小"><button id="zoom-in" aria-label="拡大">+</button><button id="zoom-out" aria-label="縮小">−</button></div><div class="view-controls" aria-label="視点の選択">${[['iso', '立体'], ['front', '正面'], ['side', '側面'], ['top', '上面']].map(([view, label]) => `<button data-view="${view}" aria-pressed="${view === 'iso'}">${label}</button>`).join('')}<button id="snapshot">画像を保存</button></div><div class="stage-help">ドラッグで回転 ・ スクロール / ピンチで拡大 ・ 右ドラッグで移動</div><div class="error" id="webgl-error" role="alert" hidden><strong>3D表示を開始できませんでした。</strong><br>ブラウザのWebGL / ハードウェアアクセラレーションを有効にして再読み込みしてください。右側の説明はそのまま確認できます。</div></section>
      <aside class="inspector" aria-label="選択した機構の説明"><div class="section-label">MECHANISM NOTES</div><div id="mechanism-detail" aria-live="polite"></div></aside>
    </div>
    <section class="controls" aria-label="表示と動作の設定">
      <div class="control-group"><div class="control-title"><label for="motion">動作デモ</label><span id="motion-note">説明用アニメーション</span></div><div class="animation-row"><button id="play" class="primary" aria-pressed="false">▶ 再生</button><select id="motion"><option value="mechanism">追加機構の動き</option><option value="forward">前後進</option><option value="turn">旋回</option></select></div><div class="range-line"><label for="phase">動作位置</label><input type="range" id="phase" min="0" max="628" value="0"><output id="phase-value" for="phase">0%</output></div></div>
      <div class="control-group"><div class="control-title"><label for="opacity">球殻の透明度</label><output for="opacity" id="opacity-value">88%</output></div><div class="range-line"><span>透明</span><input type="range" id="opacity" min="0" max="100" value="12"><span>不透明</span></div><div class="check-row" style="margin-top:15px"><label><input id="cutaway" type="checkbox">球殻を半分にカット</label></div></div>
      <div class="control-group"><div class="control-title">表示するもの</div><div class="check-row"><label><input id="head" type="checkbox" checked>A頭部</label><label><input id="labels" type="checkbox" checked>部品ラベル</label></div><div class="range-line"><span>青：駆動輪</span><span>緑：電池</span><span>橙：磁石</span></div><p class="explanation" style="margin:9px 0 0;font-size:10px">外形と動きの比較用です。動力学の計算ではありません。</p></div>
    </section>
  </main>
  <footer class="footer"><p>球殻と駆動輪は公称寸法、A頭部は既存CADの軽量メッシュ。内部支持・電装は簡略形状。追加機構の収納、干渉、トルク、安定性は未検証です。</p><a href="https://app.devin.ai/sessions/b348cc9c0ea14023b69099e1b3c11c46" target="_blank" rel="noreferrer">変更を依頼 ↗</a></footer>`;

function resetPhase() {
  if (scene) scene.phase = 0;
  document.querySelector('#phase').value = 0;
  document.querySelector('#phase-value').textContent = '0%';
}
function selectMechanism(id) {
  const item = getMechanism(id);
  selected = id;
  document.querySelectorAll('[data-mechanism]').forEach(button => button.setAttribute('aria-pressed', button.dataset.mechanism === id));
  if (matchMedia('(max-width: 680px)').matches) {
    const button = document.querySelector(`[data-mechanism="${id}"]`);
    const sidebar = document.querySelector('.sidebar');
    sidebar.scrollLeft += button.getBoundingClientRect().left - sidebar.getBoundingClientRect().left - (sidebar.clientWidth - button.clientWidth) / 2;
  }
  const status = item.kind === 'concept' ? '概念案 / 寸法は仮' : item.kind === 'baseline' ? '本番候補 / 公称寸法を参照' : '初回試作 / 公称寸法を参照';
  document.querySelector('#mechanism-detail').innerHTML = `<span class="status ${item.kind}">${status}</span><h2>${item.title}</h2><p class="lead">${item.lead}</p><p class="explanation">${item.action}</p><div class="detail"><h3>この案で狙うこと</h3><p>${item.benefit}</p></div><div class="detail"><h3>まだ確かめていないこと</h3><p>${item.limit}</p></div><div class="spec">${item.spec}</div>`;
  document.querySelector('#stage-caption').textContent = id === 'x45' ? '45° = 上から見た放射線と駆動方向の角度 / 上下の傾斜ではありません' : item.kind === 'concept' ? 'CONCEPT / 着色部が追加・変更する機構' : 'REFERENCE / 形状は配置の説明用';
  document.querySelector('#motion').innerHTML = motionOptions(id).map(option => `<option value="${option.value}">${option.label}</option>`).join('');
  document.querySelector('#motion').value = item.addon ? 'mechanism' : 'forward';
  document.querySelector('#mechanism-detail').insertAdjacentHTML('beforeend', '<p id="mechanism-state" class="spec" aria-live="off"></p>');
  if (scene) { scene.setVariant(id); scene.motion = item.addon ? 'mechanism' : 'forward'; }
  resetPhase();
  const url = new URL(location.href);
  url.searchParams.set('mechanism', selected);
  history.replaceState(null, '', url);
}
selectMechanism(selected);
try {
  scene = new MechanismScene(document.querySelector('#stage'), loaded => {
    document.querySelector('#loading').textContent = loaded ? '' : '頭部CADを取得できないため、簡略ドームを表示しています。';
  });
  scene.setVariant(selected);
  scene.motion = getMechanism(selected).addon ? 'mechanism' : 'forward';
} catch (error) {
  console.error('3D initialization failed', error);
  document.querySelector('#webgl-error').hidden = false;
  document.querySelector('#loading').textContent = '';
  document.querySelectorAll('.controls input, .controls select, #play, #snapshot, #zoom-in, #zoom-out').forEach(control => { control.disabled = true; });
}
document.querySelectorAll('[data-mechanism]').forEach(button => button.addEventListener('click', () => selectMechanism(button.dataset.mechanism)));
document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', () => {
  scene?.view(button.dataset.view);
  document.querySelectorAll('[data-view]').forEach(other => other.setAttribute('aria-pressed', other === button));
}));
function setPlaying(running) {
  if (scene) scene.running = running;
  const button = document.querySelector('#play');
  button.setAttribute('aria-pressed', running);
  button.textContent = running ? 'Ⅱ 一時停止' : '▶ 再生';
}
document.querySelector('#play').addEventListener('click', () => { if (scene) setPlaying(!scene.running); });
document.querySelector('#motion').addEventListener('change', event => { if (scene) scene.motion = event.target.value; resetPhase(); });
document.querySelector('#phase').addEventListener('input', event => { setPlaying(false); if (scene) scene.phase = Number(event.target.value) / 100; document.querySelector('#phase-value').textContent = `${Math.round(Number(event.target.value) / 6.28)}%`; });
document.querySelector('#opacity').addEventListener('input', event => {
  document.querySelector('#opacity-value').textContent = `${100 - Number(event.target.value)}%`;
  if (scene) { scene.shellOpacity = Number(event.target.value) / 100; scene.setDisplay(); }
});
for (const [id, property] of [['head', 'showHead'], ['labels', 'showLabels'], ['cutaway', 'cutaway']]) {
  document.querySelector(`#${id}`).addEventListener('change', event => { if (scene) { scene[property] = event.target.checked; scene.setDisplay(); } });
}
document.querySelector('#zoom-in').addEventListener('click', () => scene?.zoom(0.85));
document.querySelector('#zoom-out').addEventListener('click', () => scene?.zoom(1.15));
document.querySelector('#reset').addEventListener('click', () => {
  if (!scene) return;
  setPlaying(false);
  resetPhase();
  scene.motion = getMechanism(selected).addon ? 'mechanism' : 'forward';
  scene.shellOpacity = 0.12;
  scene.showHead = true;
  scene.showLabels = true;
  scene.cutaway = false;
  scene.setDisplay();
  document.querySelector('#opacity').value = 12;
  document.querySelector('#opacity-value').textContent = '88%';
  document.querySelector('#motion').value = scene.motion;
  document.querySelector('#head').checked = true;
  document.querySelector('#labels').checked = true;
  document.querySelector('#cutaway').checked = false;
  document.querySelector('[data-view="iso"]').click();
});
document.querySelector('#snapshot').addEventListener('click', () => {
  if (!scene) return;
  const link = document.createElement('a');
  link.download = `aida-${selected}.png`;
  link.href = scene.renderer.domElement.toDataURL('image/png');
  link.click();
});
function updatePhase() {
  const readout = document.querySelector('#mechanism-state');
  if (readout && selected === 'liquid') {
    const front = mechanismPose(selected, scene?.phase ?? 0).liquidFront * 12;
    readout.textContent = `前 ${(front).toFixed(1)} mL / 後 ${(12 - front).toFixed(1)} mL · 合計12.0 mL`;
  }
  if (scene?.running) {
    const phase = Math.round((scene.phase % (Math.PI * 2)) * 100);
    document.querySelector('#phase').value = phase;
    document.querySelector('#phase-value').textContent = `${Math.round(phase / 6.28)}%`;
  }
  requestAnimationFrame(updatePhase);
}
updatePhase();
