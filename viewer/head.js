import './mechanisms.css';
import './head.css';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';
import frontUrl from './assets/aida_head_cosmetic_front_lowpoly.stl?url';
import rearUrl from './assets/aida_head_cosmetic_rear_lowpoly.stl?url';
import coreUrl from './assets/aida_head_core_m15x3_lowpoly.stl?url';
import coverUrl from './assets/aida_head_core_rear_cover_lowpoly.stl?url';
import eyeUrl from './assets/aida_head_fixed_eye_insert_lowpoly.stl?url';
import {
  HEAD_VIEWER_REVISION,
  allPartMetadata,
  cadToScenePoint,
  cadToSceneSize,
  explodeVector,
  magnetPositions,
  ptfePadPositions,
  referenceParts,
  stlParts,
  validationFacts,
} from './head-model.js';

const stlUrls = { front: frontUrl, rear: rearUrl, core: coreUrl, cover: coverUrl, eye: eyeUrl };
const clamp01 = value => Math.max(0, Math.min(1, value));

class ProductionHeadScene {
  constructor(container, labelLayer, onLoad) {
    this.container = container;
    this.labelLayer = labelLayer;
    this.mode = 'xray';
    this.explode = 0;
    this.internalsVisible = true;
    this.sphereVisible = true;
    this.selected = 'fixedEye';
    this.parts = new Map();
    this.labels = [];
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color('#f3f5f8');
    this.camera = new THREE.PerspectiveCamera(34, 1, 1, 1000);
    this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.25;
    this.renderer.localClippingEnabled = true;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.domElement.setAttribute('role', 'img');
    this.renderer.domElement.setAttribute('aria-label', 'LCDなし本番頭部CADの3Dビューアー。ドラッグで回転、スクロールで拡大できます。');
    container.append(this.renderer.domElement);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.target.set(0, -26, 0);
    this.controls.minDistance = 70;
    this.controls.maxDistance = 430;
    this.controls.maxPolarAngle = Math.PI * 0.94;

    this.scene.add(new THREE.HemisphereLight('#ffffff', '#b8c4d2', 2.8));
    const key = new THREE.DirectionalLight('#fff4df', 3.0);
    key.position.set(120, 190, 140);
    key.castShadow = true;
    key.shadow.mapSize.set(2048, 2048);
    Object.assign(key.shadow.camera, { left: -140, right: 140, top: 140, bottom: -160, near: 20, far: 520 });
    this.scene.add(key);
    const rim = new THREE.DirectionalLight('#d7e9ff', 1.6);
    rim.position.set(-150, 80, -120);
    this.scene.add(rim);

    this.assembly = new THREE.Group();
    this.scene.add(this.assembly);
    this.buildReferenceFrame();
    this.buildPurchasedEnvelopes();
    this.view('iso');
    new ResizeObserver(() => this.resize()).observe(container);
    this.clock = new THREE.Clock();
    this.renderer.setAnimationLoop(() => this.animate());

    const loader = new STLLoader();
    Promise.all(stlParts.map(part => loader.loadAsync(stlUrls[part.fileKey]).then(geometry => [part, geometry])))
      .then(loaded => {
        for (const [part, geometry] of loaded) this.addStlPart(part, geometry);
        this.createLabels();
        this.setMode(this.mode);
        this.setExplode(this.explode);
        this.select(this.selected);
        onLoad(true);
      })
      .catch(error => {
        console.error('head STL loading failed', error);
        onLoad(false);
      });
  }

  material(color, options = {}) {
    return new THREE.MeshStandardMaterial({ color, roughness: 0.48, metalness: 0.1, ...options });
  }

  addMesh(part, mesh) {
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    mesh.userData.partId = part.id;
    let record = this.parts.get(part.id);
    if (!record) {
      record = { meta: part, group: new THREE.Group(), meshes: [] };
      record.group.userData.partId = part.id;
      this.parts.set(part.id, record);
      this.assembly.add(record.group);
    }
    record.meshes.push(mesh);
    record.group.add(mesh);
    return mesh;
  }

  addStlPart(part, geometry) {
    geometry.rotateX(-Math.PI / 2);
    geometry.computeVertexNormals();
    const options = part.kind === 'shell'
      ? { transparent: true, opacity: 0.24, roughness: 0.5, metalness: 0.03 }
      : part.kind === 'eye'
        ? { roughness: 0.2, metalness: 0.18, emissive: '#020407', emissiveIntensity: 0.04 }
        : { roughness: 0.55, metalness: 0.04 };
    const mesh = new THREE.Mesh(geometry, this.material(part.color, options));
    this.addMesh(part, mesh);
  }

  buildReferenceFrame() {
    const sphereMaterial = new THREE.MeshPhysicalMaterial({
      color: '#c9e3f5', transparent: true, opacity: 0.11, roughness: 0.16, metalness: 0,
      transmission: 0.08, thickness: 2.5, side: THREE.DoubleSide, depthWrite: false,
    });
    this.sphere = new THREE.Mesh(new THREE.SphereGeometry(75, 72, 48), sphereMaterial);
    this.sphere.position.y = -75;
    this.sphere.receiveShadow = true;
    this.scene.add(this.sphere);

    const seam = new THREE.Mesh(
      new THREE.TorusGeometry(75.15, 0.28, 8, 128),
      new THREE.MeshBasicMaterial({ color: '#9eb4ca', transparent: true, opacity: 0.32 }),
    );
    seam.position.y = -75;
    seam.rotation.x = Math.PI / 2;
    this.sphereSeam = seam;
    this.scene.add(seam);

    const floor = new THREE.Mesh(
      new THREE.PlaneGeometry(520, 420),
      new THREE.MeshStandardMaterial({ color: '#e8edf3', roughness: 0.86, metalness: 0 }),
    );
    floor.rotation.x = -Math.PI / 2;
    floor.position.y = -150.6;
    floor.receiveShadow = true;
    this.scene.add(floor);
    const grid = new THREE.GridHelper(420, 21, '#cbd5df', '#e1e7ed');
    grid.position.y = -150.2;
    this.scene.add(grid);
  }

  part(id) {
    return allPartMetadata().find(part => part.id === id);
  }

  buildPurchasedEnvelopes() {
    for (const part of referenceParts) {
      if (['magnets', 'ptfePads'].includes(part.shape)) continue;
      const size = cadToSceneSize(part.cadSize);
      const center = cadToScenePoint(part.cadCenter);
      const transparent = part.id === 'plugWire';
      const material = this.material(part.color, transparent
        ? { transparent: true, opacity: 0.28, roughness: 0.38, metalness: 0.05 }
        : { roughness: 0.42, metalness: part.kind === 'electronics' ? 0.18 : 0.05 });
      const mesh = new THREE.Mesh(new THREE.BoxGeometry(...size), material);
      mesh.position.set(...center);
      this.addMesh(part, mesh);
      if (part.id === 'camera') {
        const lens = new THREE.Mesh(
          new THREE.CylinderGeometry(3.0, 3.0, 2.0, 32),
          this.material('#05070a', { roughness: 0.18, metalness: 0.32 }),
        );
        lens.rotation.x = Math.PI / 2;
        lens.position.set(20, 22, 26);
        this.addMesh(part, lens);
      }
    }

    const magnetMaterial = this.material('#e27a45', { roughness: 0.28, metalness: 0.58, emissive: '#3c1208', emissiveIntensity: 0.15 });
    for (const magnet of magnetPositions) {
      const mesh = new THREE.Mesh(new THREE.CylinderGeometry(magnet.radius, magnet.radius, magnet.thickness, 48), magnetMaterial.clone());
      mesh.position.set(...cadToScenePoint(magnet.cadCenter));
      this.addMesh(this.part('magnets'), mesh);
    }
    const padMaterial = this.material('#f4f2e9', { roughness: 0.24, metalness: 0.02, transparent: true, opacity: 0.78 });
    for (const position of ptfePadPositions) {
      const mesh = new THREE.Mesh(new THREE.CylinderGeometry(3.05, 3.05, 0.8, 32), padMaterial.clone());
      mesh.position.set(...cadToScenePoint(position));
      this.addMesh(this.part('ptfePads'), mesh);
    }
  }

  createLabels() {
    this.labelLayer.replaceChildren();
    this.labels = [];
    for (const [id, record] of this.parts) {
      if (!record.meta.labelPoint || ['plugWire', 'ptfe'].includes(id)) continue;
      const element = document.createElement('span');
      element.className = 'model-label head-label';
      element.textContent = record.meta.name ?? id;
      this.labelLayer.append(element);
      this.labels.push({ id, element, base: new THREE.Vector3(...cadToScenePoint(record.meta.labelPoint)) });
    }
  }

  setMode(mode) {
    const previousMode = this.mode;
    if (mode === 'explode' && previousMode !== 'explode') {
      this.preExplodeView = { target: this.controls.target.clone(), position: this.camera.position.clone() };
      const direction = this.camera.position.clone().sub(this.controls.target).normalize();
      this.controls.target.set(0, -5, 0);
      this.camera.position.copy(this.controls.target).add(direction.multiplyScalar(285));
      this.controls.update();
    } else if (mode !== 'explode' && previousMode === 'explode' && this.preExplodeView) {
      this.controls.target.copy(this.preExplodeView.target);
      this.camera.position.copy(this.preExplodeView.position);
      this.controls.update();
    }
    this.mode = mode;
    if (this.sphere) this.sphere.material.opacity = mode === 'explode' ? 0.045 : 0.11;
    if (this.sphereSeam) this.sphereSeam.material.opacity = mode === 'explode' ? 0.12 : 0.32;
    const shellOpacity = { outer: 1, xray: 0.22, explode: 0.18, section: 0.42 }[mode] ?? 0.22;
    const showInternals = mode !== 'outer' && this.internalsVisible;
    for (const [id, record] of this.parts) {
      const kind = record.meta.kind;
      record.group.visible = kind === 'shell' || kind === 'eye' || kind === 'core' || showInternals;
      if (kind === 'shell') {
        for (const mesh of record.meshes) {
          mesh.material.opacity = shellOpacity;
          mesh.material.transparent = shellOpacity < 1;
          mesh.material.depthWrite = shellOpacity >= 1;
        }
      }
      if (['electronics', 'wire', 'magnet', 'pad'].includes(kind)) record.group.visible = showInternals;
    }
    this.setClipping(mode === 'section');
    this.setExplode(this.explode);
  }

  setClipping(enabled) {
    const plane = enabled ? [new THREE.Plane(new THREE.Vector3(0, 0, -1), 6)] : null;
    for (const record of this.parts.values()) {
      for (const mesh of record.meshes) {
        if (mesh.material) mesh.material.clippingPlanes = plane;
      }
    }
    if (this.sphere) this.sphere.material.clippingPlanes = plane;
  }

  setExplode(amount) {
    this.explode = Number(amount);
    for (const record of this.parts.values()) {
      const vector = explodeVector(record.meta, this.mode === 'explode' ? this.explode : 0);
      record.group.position.set(...vector);
    }
  }

  setInternals(visible) {
    this.internalsVisible = visible;
    this.setMode(this.mode);
  }

  setSphere(visible) {
    this.sphereVisible = visible;
    this.sphere.visible = visible;
    this.sphereSeam.visible = visible;
  }

  select(id) {
    this.selected = id;
    for (const [partId, record] of this.parts) {
      const active = partId === id;
      for (const mesh of record.meshes) {
        if (mesh.material?.emissive) {
          const eye = record.meta.kind === 'eye';
          mesh.material.emissive.set(active ? (eye ? '#071322' : '#2d65b7') : (eye ? '#020407' : '#000000'));
          mesh.material.emissiveIntensity = active ? (eye ? 0.12 : 0.24) : (eye ? 0.04 : 0);
        }
      }
    }
    for (const label of this.labels) label.element.classList.toggle('focus', label.id === id);
  }

  view(name) {
    const target = name === 'head' ? new THREE.Vector3(0, 18, 8) : new THREE.Vector3(0, -28, 0);
    const positions = {
      iso: [170, 90, 220],
      front: [0, 2, 300],
      side: [300, -2, 0],
      top: [0.1, 300, 0.1],
      head: [72, 54, 94],
    };
    this.controls.target.copy(target);
    this.camera.position.set(...(positions[name] ?? positions.iso));
    this.controls.update();
  }

  zoom(scale) {
    const direction = this.camera.position.clone().sub(this.controls.target);
    const length = THREE.MathUtils.clamp(direction.length() * scale, this.controls.minDistance, this.controls.maxDistance);
    direction.setLength(length);
    this.camera.position.copy(this.controls.target).add(direction);
    this.controls.update();
  }

  resize() {
    const width = this.container.clientWidth || 640;
    const height = this.container.clientHeight || 520;
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(width, height, false);
  }

  updateLabels() {
    const width = this.container.clientWidth;
    const height = this.container.clientHeight;
    const small = width < 680;
    for (const label of this.labels) {
      const record = this.parts.get(label.id);
      const internalLabelInOuterMode = this.mode === 'outer' && !['shell', 'eye'].includes(record?.meta.kind);
      if (!record || !record.group.visible || small || internalLabelInOuterMode) {
        label.element.hidden = true;
        continue;
      }
      const point = label.base.clone().add(record.group.position).project(this.camera);
      const visible = point.z < 1 && Math.abs(point.x) < 1.05 && Math.abs(point.y) < 1.05;
      label.element.hidden = !visible;
      if (visible) {
        label.element.style.left = `${(point.x * 0.5 + 0.5) * width}px`;
        label.element.style.top = `${(-point.y * 0.5 + 0.5) * height}px`;
      }
    }
  }

  animate() {
    this.controls.update();
    this.updateLabels();
    this.renderer.render(this.scene, this.camera);
  }

  snapshot() {
    this.renderer.render(this.scene, this.camera);
    return this.renderer.domElement.toDataURL('image/png');
  }
}

const app = document.querySelector('#app');
const parts = allPartMetadata();
let scene;
let selected = 'fixedEye';
app.innerHTML = `
  <header class="topbar">
    <a class="brand" href="./"><img src="/aida-icon.svg" alt=""><strong>AIDA</strong><span>Production Head CAD</span></a>
    <nav class="toplinks" aria-label="関連ページ"><a href="/">機構比較</a><a href="/studio.html">設計資料</a><a href="https://github.com/ai-shizu/aida-host-robot/pull/76" target="_blank" rel="noreferrer">PR #76 ↗</a></nav>
  </header>
  <main>
    <section class="heading"><div><div class="eyebrow">LCD-LESS BB-8 HEAD / PRODUCTION CAD</div><h1>固定黒アイの頭部を、確認する。</h1><p>実CADのSTLを使う本番頭部ビューアー。透過・断面・分解で、XIAO、電池、マイク、磁石、固定アイの配置を確認できます。</p></div><div class="dimension"><strong>51.73</strong> g<span>推定頭部総重量 / ${HEAD_VIEWER_REVISION}</span></div></section>
    <div class="workbench head-workbench">
      <aside class="sidebar head-sidebar" aria-label="表示設定">
        <h2 class="section-label">表示モード</h2>
        <div class="head-mode-grid">${[['outer', '外観'], ['xray', '透過'], ['section', '断面'], ['explode', '分解']].map(([id, label]) => `<button class="head-mode" data-mode="${id}" aria-pressed="${id === 'xray'}">${label}</button>`).join('')}</div>
        <div class="head-control"><label for="explode">分解量 <output id="explode-value">0%</output></label><input type="range" id="explode" min="0" max="100" value="0"></div>
        <div class="check-row head-checks"><label><input id="internals" type="checkbox" checked>内部電装</label><label><input id="sphere" type="checkbox" checked>150mm球殻</label><label><input id="labels" type="checkbox" checked>ラベル</label><label><input id="spin" type="checkbox">自動回転</label></div>
        <h2 class="section-label parts-heading">構成部品 <span> / ${parts.length} ITEMS</span></h2>
        <div id="head-parts">${parts.map(part => `<button class="variant head-part" data-part="${part.id}" aria-pressed="${part.id === selected}" style="--variant:${part.color}"><span class="number">${part.no}</span><span><strong>${part.name}</strong><small>${part.short}</small></span><i class="dot"></i></button>`).join('')}</div>
      </aside>
      <section class="viewport" aria-label="本番頭部3Dビュー"><div id="stage"></div><div class="head-label-layer" id="label-layer"></div><div class="stage-top"><span><i class="live"></i>AIDA / HEAD CAD</span><button id="reset">表示をリセット</button></div><div class="stage-caption">単位 mm / STLはcad/outputのSTEPから低ポリ化 / 電装は検証envelope</div><div class="loading" id="loading" role="status">本番頭部CADを読み込み中…</div><div class="zoom-controls" aria-label="拡大縮小"><button id="zoom-in" aria-label="拡大">+</button><button id="zoom-out" aria-label="縮小">−</button></div><div class="view-controls" aria-label="視点の選択">${[['iso', '立体'], ['front', '正面'], ['side', '側面'], ['top', '上面'], ['head', '頭部拡大']].map(([view, label]) => `<button data-view="${view}" aria-pressed="${view === 'iso'}">${label}</button>`).join('')}<button id="snapshot">画像を保存</button></div><div class="stage-help">ドラッグで回転 ・ スクロール / ピンチで拡大 ・ 右ドラッグで移動</div><div class="error" id="webgl-error" role="alert" hidden><strong>3D表示を開始できませんでした。</strong><br>ブラウザのWebGL / ハードウェアアクセラレーションを有効にして再読み込みしてください。</div></section>
      <aside class="inspector" aria-label="選択した部品の説明"><div class="section-label">PART INSPECTOR</div><div id="part-detail" aria-live="polite"></div><div class="detail"><h3>検証済み / 未検証</h3><div class="fact-list">${validationFacts.map(([name, value]) => `<div class="fact"><span>${name}</span><strong>${value}</strong></div>`).join('')}</div></div><div class="detail"><h3>注意</h3><p>このビューアーは組立・配置確認用です。物理的な印刷fit、磁気保持、頭部電池の電圧低下、XIAO-only ESP-NOWの実機確認を示すものではありません。</p></div></aside>
    </div>
  </main>
  <footer class="footer"><p>固定黒アイ・XIAO・DTP502035・JST-PH breakoutを含むLCDなし本番頭部。STEP/STLの製作マスターはcad/outputにあります。</p><a href="https://github.com/ai-shizu/aida-host-robot/pull/76" target="_blank" rel="noreferrer">PR #76を開く ↗</a></footer>`;

function setPressed(selector, value, attribute) {
  document.querySelectorAll(selector).forEach(button => button.setAttribute('aria-pressed', button.dataset[attribute] === value));
}

function selectPart(id) {
  selected = id;
  const part = parts.find(item => item.id === id);
  setPressed('#head-parts [data-part]', id, 'part');
  document.querySelector('#part-detail').innerHTML = `<span class="status">PART ${part.no}</span><h2>${part.name}</h2><p class="lead">${part.spec}</p><p class="explanation">${part.body}</p>`;
  scene?.select(id);
}

function setMode(mode) {
  setPressed('[data-mode]', mode, 'mode');
  if (mode === 'explode' && Number(document.querySelector('#explode').value) < 65) document.querySelector('#explode').value = 70;
  if (mode !== 'explode') document.querySelector('#explode').value = 0;
  document.querySelector('#explode-value').textContent = `${document.querySelector('#explode').value}%`;
  scene?.setMode(mode);
  scene?.setExplode(Number(document.querySelector('#explode').value));
}

function reset() {
  document.querySelector('#explode').value = 0;
  document.querySelector('#explode-value').textContent = '0%';
  document.querySelector('#internals').checked = true;
  document.querySelector('#sphere').checked = true;
  document.querySelector('#labels').checked = true;
  document.querySelector('#spin').checked = false;
  if (scene) {
    scene.internalsVisible = true;
    scene.setSphere(true);
    scene.controls.autoRotate = false;
    scene.setMode('xray');
    scene.setExplode(0);
    scene.view('iso');
  }
  setPressed('[data-mode]', 'xray', 'mode');
  setPressed('[data-view]', 'iso', 'view');
  selectPart('fixedEye');
}

try {
  scene = new ProductionHeadScene(document.querySelector('#stage'), document.querySelector('#label-layer'), loaded => {
    document.querySelector('#loading').textContent = loaded ? '' : 'STLを読み込めないため、電装envelopeだけを表示しています。';
  });
  scene.resize();
  selectPart(selected);
} catch (error) {
  console.error('3D initialization failed', error);
  document.querySelector('#webgl-error').hidden = false;
  document.querySelector('#loading').textContent = '';
}

document.querySelectorAll('#head-parts [data-part]').forEach(button => button.addEventListener('click', () => selectPart(button.dataset.part)));
document.querySelectorAll('[data-mode]').forEach(button => button.addEventListener('click', () => setMode(button.dataset.mode)));
document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', () => {
  scene?.view(button.dataset.view);
  setPressed('[data-view]', button.dataset.view, 'view');
}));
document.querySelector('#explode').addEventListener('input', event => {
  document.querySelector('#explode-value').textContent = `${event.target.value}%`;
  if (scene?.mode !== 'explode') setMode('explode');
  else scene.setExplode(Number(event.target.value));
});
document.querySelector('#internals').addEventListener('change', event => scene?.setInternals(event.target.checked));
document.querySelector('#sphere').addEventListener('change', event => scene?.setSphere(event.target.checked));
document.querySelector('#labels').addEventListener('change', event => { document.querySelector('#label-layer').hidden = !event.target.checked; });
document.querySelector('#spin').addEventListener('change', event => { if (scene) scene.controls.autoRotate = event.target.checked; if (scene) scene.controls.autoRotateSpeed = 0.8; });
document.querySelector('#zoom-in').addEventListener('click', () => scene?.zoom(0.85));
document.querySelector('#zoom-out').addEventListener('click', () => scene?.zoom(1.15));
document.querySelector('#reset').addEventListener('click', reset);
document.querySelector('#snapshot').addEventListener('click', () => {
  if (!scene) return;
  const link = document.createElement('a');
  link.download = 'aida-production-head.png';
  link.href = scene.snapshot();
  link.click();
});
