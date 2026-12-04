import './style.css';
import { AidaScene } from './scene.js';
import { dimensions, parts, reviews, stoppingDistance } from './model.js';
import { mechanicalDrawing, architectureDrawing } from './drawings.js';

const icons={cube:'<path d="m12 3 9 5v8l-9 5-9-5V8zM3 8l9 5 9-5M12 13v8"/>',drawing:'<path d="M4 3h16v18H4zM8 7h8M8 11h8M8 15h4"/>',flow:'<rect x="8" y="3" width="8" height="5" rx="1"/><rect x="2" y="16" width="8" height="5" rx="1"/><rect x="14" y="16" width="8" height="5" rx="1"/><path d="M12 8v4M6 16v-4h12v4"/>',review:'<path d="m12 3 9 16H3zM12 9v4M12 16v1"/>',download:'<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',reset:'<path d="M3 10a9 9 0 1 1 2 8M3 4v6h6"/>',arrow:'<path d="M5 12h14m-5-5 5 5-5 5"/>',plus:'<path d="M12 5v14M5 12h14"/>',sun:'<circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l2 2m10 10 2 2M5 19l2-2M17 7l2-2"/>'};
const icon=name=>`<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${icons[name]}</svg>`;
let diameter=140,activeTab='model',scene,selected='head';
const app=document.querySelector('#app');
app.innerHTML=`
<header class="topbar">
  <a href="#" class="brand" aria-label="AIDA Design Studio ホーム"><span class="brand-symbol"><i></i></span><strong>AIDA</strong><span class="brand-divider"></span><span>Design Studio</span></a>
  <div class="header-meta"><span class="live-dot"></span> 機構検討モデル <span class="version">REV 01</span><a class="repo-link" href="https://github.com/ai-shizu/aida-host-robot" target="_blank" rel="noreferrer">GitHub ↗</a></div>
</header>
<main>
  <div class="page-heading"><div><div class="eyebrow">A ROLLING HOST, BETWEEN PEOPLE.</div><h1>小さな球体に、会話のきっかけを。</h1><p>BB-8式の球体駆動と磁気ヘッド。AIDAのしくみを、外側から内側まで。</p></div><span class="study-badge">CONCEPT STUDY <span>設計検討用</span></span></div>
  <nav class="tabs" aria-label="設計ワークスペース">${[['model','cube','3D ビューア'],['drawing','drawing','詳細設計図'],['architecture','flow','システム構成'],['review','review','設計レビュー']].map(([id,i,label])=>`<button class="tab ${id==='model'?'active':''}" data-tab="${id}" aria-pressed="${id==='model'}">${icon(i)}${label}${id==='review'?'<span class="count">4</span>':''}</button>`).join('')}<span class="tabs-trailing">単位 mm / 仮寸法を含む</span></nav>
  <section id="model-panel" class="tab-panel" aria-label="3D ビューア">
    <div class="workspace">
      <aside class="left-panel">
        <div class="panel-section"><div class="section-heading">表示モード <span>01—04</span></div><div class="mode-grid">${[['outer','外観','◒'],['xray','透過','◉'],['section','断面','◐'],['explode','分解','◇']].map(([id,label,s])=>`<button class="mode ${id==='xray'?'active':''}" data-mode="${id}" aria-pressed="${id==='xray'}"><span>${s}</span>${label}</button>`).join('')}</div></div>
        <div class="panel-section"><div class="section-heading"><label for="diameter">球殻の外径</label><output id="diameter-value" for="diameter">140 <small>mm</small></output></div><input type="range" id="diameter" min="120" max="150" value="140" step="1"><div class="range-ends"><span>120 mm</span><span>原案の範囲</span><span>150 mm</span></div><div class="section-heading range-title"><label for="explode">分解量</label><output id="explode-value" for="explode">0<small> %</small></output></div><input type="range" id="explode" min="0" max="100" value="0"><div class="range-ends"><span>組立状態</span><span>分解状態</span></div></div>
        <div class="panel-section"><div class="section-heading">表示オプション</div><label class="toggle-row"><span>部品ラベル</span><input id="labels" type="checkbox" checked><span class="switch"></span></label><label class="toggle-row"><span>自動回転</span><input id="spin" type="checkbox"><span class="switch"></span></label></div>
        <div class="panel-section component-section"><div class="section-heading">構成部品 <span>7 PARTS</span></div><div class="part-list">${parts.map(p=>`<button data-part="${p.id}" class="part-item ${p.id===selected?'active':''}" aria-pressed="${p.id===selected}"><span class="part-number">${p.no}</span><span class="part-dot" style="--part:${p.color}"></span><span>${p.name}</span><span class="part-chevron">›</span></button>`).join('')}</div></div>
      </aside>
      <div class="stage-wrap"><div class="stage-top"><span><i class="live-dot"></i> AIDA / ASSEMBLY</span><button id="reset" class="small-btn" title="初期状態に戻す">${icon('reset')}リセット</button></div><div id="stage"></div><div id="webgl-error" class="webgl-error" hidden><strong>3D表示を開始できませんでした</strong><p>WebGLが利用できるブラウザで開くか、詳細設計図タブをご覧ください。</p><button id="fallback-drawing">詳細設計図を開く</button></div><div class="stage-scale"><span></span>50 mm <small>参考スケール・遠近投影</small></div><div class="camera-controls" aria-label="視点">${[['iso','立体'],['front','正面'],['side','側面'],['top','上面']].map(([id,label])=>`<button data-view="${id}" class="${id==='iso'?'active':''}" aria-pressed="${id==='iso'}">${label}</button>`).join('')}</div><div class="stage-help"><span>ドラッグで回転</span><b>·</b><span>スクロールで拡大</span><b>·</b><span>部品を選択</span></div></div>
      <aside class="right-panel"><div class="inspector-heading">COMPONENT INSPECTOR</div><div id="inspector" aria-live="polite"></div><div class="assembly-spec"><div class="section-heading">アセンブリ / 検討値</div><dl><div><dt>球殻外径</dt><dd id="spec-diameter">φ140 <small>mm</small></dd></div><div><dt>全高</dt><dd id="spec-height">173 <small>mm</small></dd></div><div><dt>ヘッド</dt><dd>φ60 × 30 <small>mm</small></dd></div><div><dt>球殻厚</dt><dd>2.5 <small>mm</small></dd></div></dl><p>原案の球径以外は仮寸法。実部品の収納・干渉を保証しません。</p></div><button id="snapshot" class="export-btn">${icon('download')}現在の3D画像を保存</button></aside>
    </div>
    <div class="under-stage"><span class="info-mark">i</span><p>これは機構を理解するための概念モデルです。球殻以外の形状・配置・寸法は検討用で、製造用CADや動力学シミュレーションではありません。</p><button data-open-review>気になる設計ポイント ${icon('arrow')}</button></div>
  </section>
  <section id="drawing-panel" class="tab-panel" aria-label="詳細設計図" hidden><div class="document-toolbar"><div><h2>機構配置と主要寸法</h2><p>正面・側面・平面の3面から、内部構成を確認できます。</p></div><div class="toolbar-actions"><label class="dimension-select">球径 <select id="drawing-diameter">${[120,130,140,150].map(n=>`<option value="${n}" ${n===140?'selected':''}>${n} mm</option>`).join('')}</select></label><button id="export-drawing" class="small-btn">${icon('download')}SVG保存</button><button id="print-drawing" class="small-btn">印刷 / PDF</button></div></div><div id="mechanical-sheet" class="drawing-sheet"></div><div class="drawing-notes"><span class="note-pill">原案</span> 球径120–150 mm / クロス型4輪 / 磁気ヘッド <span class="note-pill proposed">検討値</span> 頭部φ60 / 殻厚2.5 / 内部配置・車輪径 <span>配線・予圧・公差は省略</span></div></section>
  <section id="architecture-panel" class="tab-panel" aria-label="システム構成" hidden><div class="document-toolbar"><div><h2>判断はサーバー、停止は本体で。</h2><p>頭部・本体・サーバーの責務と、独立した安全停止系の設計案です。</p></div><button id="export-architecture" class="small-btn">${icon('download')}SVG保存</button></div><div class="drawing-sheet">${architectureDrawing()}</div></section>
  <section id="review-panel" class="tab-panel" aria-label="設計レビュー" hidden><div class="review-intro"><div class="eyebrow">DESIGN REVIEW / 4 OPEN QUESTIONS</div><h2>原案で、先に確かめたいこと。</h2><p>BB-8の動きを実現するために、部品を確定する前に実機で確かめる4点。<br>「できない」と決めるのではなく、設計の根拠を増やすためのレビューです。</p></div><div class="review-grid">${reviews.map(r=>`<article class="review-card"><div class="review-card-top"><span>${r.level}</span><span class="review-tag">${r.tag}</span></div><h3>${r.title}</h3><p>${r.issue}</p><div class="next-step"><span>次に確かめること</span><p>${r.action}</p></div><div class="source-ref">${r.source}</div></article>`).join('')}</div>
    <div class="stop-study"><div><div class="eyebrow">SAFETY / STOPPING DISTANCE</div><h3>止まるまでに、どれだけ進む？</h3><p>仮定を変えて停止距離の目安を確認。検知位置の余裕が必要です。</p><code>d = v × t + v² / (2a) + margin</code></div><div class="stop-inputs"><label>速度 m/s<input type="number" id="speed" value="0.3" min="0" max="2" step="0.05"></label><label>遅延 ms<input type="number" id="latency" value="100" min="0" max="5000" step="10"></label><label>減速度 m/s²<input type="number" id="decel" value="0.5" min="0.01" max="10" step="0.01"></label><label>余裕 mm<input type="number" id="margin" value="30" min="0" max="1000" step="10"></label></div><div class="stop-result"><output id="stop-distance" aria-live="polite">150<span> mm</span></output><p>例示計算・安全保証ではありません</p></div></div>
    <div class="review-sources"><strong>出典と前提</strong><p>原案：<a href="https://github.com/ai-shizu/aida-host-robot/blob/main/build_pdf.py" target="_blank" rel="noreferrer">build_pdf.py</a>（93・101–105行、部品表）/ <a href="https://github.com/ai-shizu/aida-host-robot/blob/main/make_diagram2.py" target="_blank" rel="noreferrer">make_diagram2.py</a>。本ビューアは原案を置き換えません。頭部50–60 gは軽量化の検討目標、原案の記述は100 g級です。静音・控えめな表情と声・人と人の会話を中心にする方針を維持します。</p></div>
  </section>
  <footer><span><strong>AIDA</strong> — 人と人の、あいだに。</span><span>Design study · 2026.12 <a href="https://app.devin.ai/sessions/978dcc2179164bcea2acb5479fddc31a">変更を相談 ↗</a></span></footer>
</main><div id="toast" role="status"></div>`;

function selectPart(id){
  selected=id;const p=parts.find(p=>p.id===id);
  document.querySelectorAll('[data-part]').forEach(el=>{el.classList.toggle('active',el.dataset.part===id);el.setAttribute('aria-pressed',el.dataset.part===id);});
  document.querySelector('#inspector').innerHTML=`<div class="part-visual" style="--part:${p.color}"><span>${p.no}</span>${icon(p.id==='shell'?'cube':p.id==='electronics'?'flow':'cube')}</div><div class="component-kicker">PART ${p.no} / ${p.en}</div><h2>${p.name}</h2><div class="component-status">${p.status}</div><p class="component-spec">${p.spec}</p><p class="component-body">${p.body}</p><div class="inspector-note"><span>↳</span>${p.note}</div>`;
  scene?.select(id);
}
function setTab(tab){activeTab=tab;for(const id of ['model','drawing','architecture','review'])document.querySelector(`#${id}-panel`).hidden=id!==tab;
  document.querySelectorAll('[data-tab]').forEach(b=>{b.classList.toggle('active',b.dataset.tab===tab);b.setAttribute('aria-pressed',b.dataset.tab===tab);});
  if(tab==='model')scene?.resize();
}
function setMode(mode){
  document.querySelectorAll('[data-mode]').forEach(b=>{b.classList.toggle('active',b.dataset.mode===mode);b.setAttribute('aria-pressed',b.dataset.mode===mode);});
  if(mode!=='explode'){document.querySelector('#explode').value=0;document.querySelector('#explode-value').innerHTML='0<small> %</small>';scene?.setExplode(0);}
  if(mode==='explode')scene?.setExplode(Math.max(65,scene.explode));
  scene?.setMode(mode);
  if(mode==='explode'){document.querySelector('#explode').value=scene?.explode??65;document.querySelector('#explode-value').innerHTML=`${scene?.explode??65}<small> %</small>`;}
}
function setDiameter(value){
  diameter=Number(value);const d=dimensions(diameter);
  document.querySelector('#diameter').value=diameter;document.querySelector('#diameter-value').innerHTML=`${diameter} <small>mm</small>`;
  document.querySelector('#spec-diameter').innerHTML=`φ${diameter} <small>mm</small>`;document.querySelector('#spec-height').innerHTML=`${d.totalHeight} <small>mm</small>`;
  const select=document.querySelector('#drawing-diameter');const dynamic=select.querySelector('[data-dynamic]');dynamic?.remove();
  if(![120,130,140,150].includes(diameter)){const o=new Option(`${diameter} mm`,String(diameter));o.dataset.dynamic='true';select.add(o);}select.value=String(diameter);
  document.querySelector('#mechanical-sheet').innerHTML=mechanicalDrawing(diameter);
  if(scene){scene.diameter=diameter;scene.build();}
}
function download(name,content,type){const link=document.createElement('a');link.download=name;const url=URL.createObjectURL(new Blob([content],{type}));link.href=url;link.click();setTimeout(()=>URL.revokeObjectURL(url),1000);toast('保存しました');}
function toast(message){const e=document.querySelector('#toast');e.textContent=message;e.classList.add('show');setTimeout(()=>e.classList.remove('show'),2500);}
document.querySelectorAll('[data-tab]').forEach(b=>b.addEventListener('click',()=>setTab(b.dataset.tab)));
document.querySelectorAll('[data-part]').forEach(b=>b.addEventListener('click',()=>selectPart(b.dataset.part)));
document.querySelectorAll('[data-mode]').forEach(b=>b.addEventListener('click',()=>setMode(b.dataset.mode)));
document.querySelectorAll('[data-view]').forEach(b=>b.addEventListener('click',()=>{scene?.view(b.dataset.view);document.querySelectorAll('[data-view]').forEach(el=>{el.classList.toggle('active',el===b);el.setAttribute('aria-pressed',el===b);});}));
document.querySelector('#diameter').addEventListener('input',e=>setDiameter(e.target.value));
document.querySelector('#drawing-diameter').addEventListener('change',e=>setDiameter(e.target.value));
document.querySelector('#explode').addEventListener('input',e=>{scene?.setExplode(e.target.value);document.querySelector('#explode-value').innerHTML=`${e.target.value}<small> %</small>`;});
document.querySelector('#labels').addEventListener('change',e=>{if(scene)scene.labelsVisible=e.target.checked;});
document.querySelector('#spin').addEventListener('change',e=>{if(scene)scene.spin=e.target.checked;});
document.querySelector('#reset').addEventListener('click',()=>{document.querySelector('#explode').value=0;scene?.setExplode(0);setDiameter(140);setMode('xray');selectPart('head');if(scene){scene.spin=false;scene.labelsVisible=true;scene.view('iso');}document.querySelector('#spin').checked=false;document.querySelector('#labels').checked=true;document.querySelectorAll('[data-view]').forEach(b=>{b.classList.toggle('active',b.dataset.view==='iso');b.setAttribute('aria-pressed',b.dataset.view==='iso');});});
document.querySelector('[data-open-review]').addEventListener('click',()=>setTab('review'));
document.querySelector('#fallback-drawing').addEventListener('click',()=>setTab('drawing'));
document.querySelector('#snapshot').addEventListener('click',()=>{if(!scene)return;const a=document.createElement('a');a.href=scene.snapshot();a.download=`aida-3d-${diameter}mm.png`;a.click();toast('3D画像を保存しました');});
document.querySelector('#export-drawing').addEventListener('click',()=>download(`aida-mechanical-${diameter}mm.svg`,mechanicalDrawing(diameter),'image/svg+xml;charset=utf-8'));
document.querySelector('#export-architecture').addEventListener('click',()=>download('aida-system.svg',architectureDrawing(),'image/svg+xml;charset=utf-8'));
document.querySelector('#print-drawing').addEventListener('click',()=>window.print());
for(const id of ['speed','latency','decel','margin'])document.querySelector(`#${id}`).addEventListener('input',()=>{
  const val=id=>{const input=document.querySelector(`#${id}`);if(!input.checkValidity()||!input.value.trim())throw new Error();return Number(input.value);};
  try{const mm=stoppingDistance(val('speed'),val('latency')/1000,val('decel'),val('margin')/1000)*1000;document.querySelector('#stop-distance').innerHTML=`${Math.round(mm)}<span> mm</span>`;}catch{document.querySelector('#stop-distance').textContent='値を確認';}
});
document.querySelector('.brand').addEventListener('click',e=>{e.preventDefault();setTab('model');});
selectPart(selected);setDiameter(diameter);
try{scene=new AidaScene(document.querySelector('#stage'),selectPart);}catch(error){console.error('WebGL unavailable',error);document.querySelector('#webgl-error').hidden=false;document.querySelector('#snapshot').disabled=true;}
