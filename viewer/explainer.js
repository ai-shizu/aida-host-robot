import './explainer.css';
import * as THREE from 'three';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';
import frameStlUrl from '../cad/output/aida_motor_frame.stl?url';
import podStlUrl from '../cad/output/aida_motor_pod.stl?url';
import keelStlUrl from '../cad/output/aida_keel_battery_tray.stl?url';
import mastStlUrl from '../cad/output/aida_mast_m15x3.stl?url';
import headFrontStlUrl from './assets/aida_head_cosmetic_front_lowpoly.stl?url';
import headRearStlUrl from './assets/aida_head_cosmetic_rear_lowpoly.stl?url';
import driveLayout from '../cad/output/drive_layout.json';

export const EXPLAINER_DURATION = 30;
export const EXPLAINER_FPS = 30;

const app = document.querySelector('#explainer-app');
app.innerHTML = `
<div class="explainer-stage">
  <div class="vignette"></div>
  <svg class="leader-layer" id="leader-layer" aria-hidden="true"></svg>
  <div class="part-label-layer" id="part-label-layer" aria-hidden="true"></div>
  <div class="hud">
    <div class="hud-top">
      <div class="brand-block">
        <div class="brand-line"><span class="brand-mark"></span><span>AIDA / MECHANISM EXPLAINER</span></div>
      </div>
      <div class="chapter-card">
        <div class="chapter-kicker" id="chapter-kicker">CHAPTER 01</div>
        <div class="chapter-title" id="chapter-title">全体の動き</div>
      </div>
    </div>
    <div class="hud-bottom">
      <div class="caption-wrap" id="caption-wrap">
        <div class="caption" id="caption">球体の上に乗った頭部ごと、静かに転がります</div>
        <div class="subcaption">Concept mechanism animation / dimensions from the current CadQuery model</div>
      </div>
      <div class="legend" aria-hidden="true">
        <div class="legend-item"><span class="legend-dot" style="--c:#55c7ff"></span>駆動輪と接触部</div>
        <div class="legend-item"><span class="legend-dot" style="--c:#ffbf69"></span>低重心キール</div>
        <div class="legend-item"><span class="legend-dot" style="--c:#ff7a59"></span>磁気カップリング</div>
      </div>
    </div>
  </div>
  <div class="title-lockup" id="title-lockup">
    <div class="title-rule"></div>
    <h1>AIDAはどう動くのか</h1>
    <p>SPHERE DRIVE / LOW KEEL / MAGNETIC HEAD</p>
  </div>
  <div class="fade" id="fade"></div>
  <div class="progress-shell"><div class="progress-bar" id="progress-bar"></div></div>
</div>`;

const stage = app.querySelector('.explainer-stage');
const hud = {
  kicker: document.querySelector('#chapter-kicker'),
  title: document.querySelector('#chapter-title'),
  caption: document.querySelector('#caption'),
  captionWrap: document.querySelector('#caption-wrap'),
  titleLockup: document.querySelector('#title-lockup'),
  fade: document.querySelector('#fade'),
  progress: document.querySelector('#progress-bar'),
  leaderLayer: document.querySelector('#leader-layer'),
  labelLayer: document.querySelector('#part-label-layer'),
};

const shots = [
  {
    start: 0,
    end: 3,
    chapter: 'CHAPTER 01',
    title: '全体の動き',
    caption: '球体の上に乗った頭部ごと、静かに転がります',
  },
  {
    start: 3,
    end: 9,
    chapter: 'CHAPTER 02',
    title: '4輪オムニ駆動',
    caption: '38mmオムニホイールをN20エンコーダ付モーターで駆動し、ポッドのスロットで球殻へ押し付けます',
  },
  {
    start: 9,
    end: 15,
    chapter: 'CHAPTER 03',
    title: '低重心キール',
    caption: '18650を最下部に置き、側面キャリアのESP32/DRV8833と中央IMUで制御します',
  },
  {
    start: 15,
    end: 22,
    chapter: 'CHAPTER 04',
    title: '2点磁気カップリング',
    caption: 'オフセットした2組の磁石が、球殻越しに頭部を連れ回します',
  },
  {
    start: 22,
    end: EXPLAINER_DURATION,
    chapter: 'CHAPTER 05',
    title: '転がりながら向きを変える',
    caption: '内部ユニットが舵を切ると、頭部も同じ方向へ追従します',
  },
];

const clamp = (value, min = 0, max = 1) => Math.min(max, Math.max(min, value));
const smooth01 = value => {
  const x = clamp(value);
  return x * x * (3 - 2 * x);
};
const mix = (a, b, x) => a + (b - a) * x;

const scene = new THREE.Scene();
scene.fog = new THREE.Fog('#07111f', 520, 1100);
const camera = new THREE.PerspectiveCamera(35, 16 / 9, 1, 1800);
const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(1);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.15;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
stage.prepend(renderer.domElement);

function resize() {
  const width = stage.clientWidth || 1280;
  const height = stage.clientHeight || 720;
  camera.aspect = width / height;
  camera.updateProjectionMatrix();
  renderer.setSize(width, height, false);
}
window.addEventListener('resize', resize);
resize();

scene.add(new THREE.HemisphereLight('#e6f3ff', '#17243b', 2.5));
const key = new THREE.DirectionalLight('#fff1d8', 3.2);
key.position.set(170, 310, 180);
key.castShadow = true;
key.shadow.mapSize.set(2048, 2048);
Object.assign(key.shadow.camera, { left: -240, right: 240, top: 240, bottom: -180, near: 30, far: 720 });
key.shadow.bias = -0.0005;
scene.add(key);
const rim = new THREE.DirectionalLight('#67b9ff', 1.8);
rim.position.set(-230, 140, -170);
scene.add(rim);

const floorMaterial = new THREE.MeshStandardMaterial({ color: '#152238', roughness: 0.86, metalness: 0.02 });
const floor = new THREE.Mesh(new THREE.PlaneGeometry(1600, 1100), floorMaterial);
floor.rotation.x = -Math.PI / 2;
floor.position.y = -0.4;
floor.receiveShadow = true;
scene.add(floor);
const grid = new THREE.GridHelper(1200, 40, '#315070', '#203650');
grid.position.y = 0.15;
grid.material.transparent = true;
grid.material.opacity = 0.34;
scene.add(grid);

const robot = new THREE.Group();
robot.position.y = 75;
scene.add(robot);
const shellSpin = new THREE.Group();
const internalGroup = new THREE.Group();
const headGroup = new THREE.Group();
const magnetLinkGroup = new THREE.Group();
robot.add(shellSpin, internalGroup, headGroup, magnetLinkGroup);

const materials = {
  shell: new THREE.MeshPhysicalMaterial({
    color: '#bfe8ff', transparent: true, opacity: 0.34, roughness: 0.08, metalness: 0,
    transmission: 0.18, thickness: 2.5, side: THREE.DoubleSide, depthWrite: false,
  }),
  shellMark: new THREE.MeshStandardMaterial({ color: '#80d7ff', emissive: '#1e90d0', emissiveIntensity: 0.45, transparent: true, opacity: 0.72 }),
  frame: new THREE.MeshStandardMaterial({ color: '#f4c45f', roughness: 0.48, metalness: 0.16 }),
  pod: new THREE.MeshStandardMaterial({ color: '#f7d477', roughness: 0.52, metalness: 0.1 }),
  keel: new THREE.MeshStandardMaterial({ color: '#78849a', roughness: 0.42, metalness: 0.5, emissive: '#1b263c', emissiveIntensity: 0.08, transparent: true, opacity: 0.48 }),
  pcb: new THREE.MeshStandardMaterial({ color: '#11785a', roughness: 0.38, metalness: 0.12, emissive: '#083726', emissiveIntensity: 0.16 }),
  carrier: new THREE.MeshStandardMaterial({ color: '#19385a', roughness: 0.5, metalness: 0.08, transparent: true, opacity: 0.74 }),
  sensor: new THREE.MeshStandardMaterial({ color: '#e24f45', roughness: 0.36, metalness: 0.2, emissive: '#5b100d', emissiveIntensity: 0.2 }),
  wireRed: new THREE.MeshBasicMaterial({ color: '#ff5a4f' }),
  wireBlack: new THREE.MeshBasicMaterial({ color: '#111820' }),
  wireYellow: new THREE.MeshBasicMaterial({ color: '#ffd36a' }),
  wireBlue: new THREE.MeshBasicMaterial({ color: '#4fb4ff' }),
  wireGreen: new THREE.MeshBasicMaterial({ color: '#63e08d' }),
  mast: new THREE.MeshStandardMaterial({ color: '#83cbe8', roughness: 0.4, metalness: 0.24 }),
  headShell: new THREE.MeshStandardMaterial({ color: '#e8e1d1', roughness: 0.6, metalness: 0.03, transparent: true, opacity: 1 }),
  wheel: new THREE.MeshStandardMaterial({ color: '#161c24', roughness: 0.52, metalness: 0.15 }),
  roller: new THREE.MeshStandardMaterial({ color: '#9db9c5', roughness: 0.34, metalness: 0.35 }),
  motor: new THREE.MeshStandardMaterial({ color: '#a8adb3', roughness: 0.35, metalness: 0.65 }),
  battery: new THREE.MeshStandardMaterial({ color: '#25314b', roughness: 0.45, metalness: 0.25 }),
  magnet: new THREE.MeshStandardMaterial({ color: '#ff865e', emissive: '#d43f18', emissiveIntensity: 0.52, roughness: 0.28, metalness: 0.55 }),
  contact: new THREE.MeshBasicMaterial({ color: '#52c9ff', transparent: true, opacity: 0.9 }),
  cyanGlow: new THREE.MeshBasicMaterial({ color: '#55c7ff', transparent: true, opacity: 0.65 }),
  orangeGlow: new THREE.MeshBasicMaterial({ color: '#ff865e', transparent: true, opacity: 0.72 }),
  darkFace: new THREE.MeshStandardMaterial({ color: '#07101c', roughness: 0.22, metalness: 0.1 }),
  eye: new THREE.MeshBasicMaterial({ color: '#78d7ff' }),
};

function shadowed(mesh) {
  mesh.castShadow = true;
  mesh.receiveShadow = true;
  return mesh;
}

function zUpGeometry(geometry) {
  geometry.rotateX(-Math.PI / 2);
  geometry.computeVertexNormals();
  return geometry;
}

function makeCylinderBetween(a, b, radius, material) {
  const direction = b.clone().sub(a);
  const length = direction.length();
  const mesh = new THREE.Mesh(new THREE.CylinderGeometry(radius, radius, length, 12), material);
  mesh.position.copy(a).addScaledVector(direction, 0.5);
  mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), direction.normalize());
  return mesh;
}

function makeArcArrow(radius, arc, color, vertical = true) {
  const group = new THREE.Group();
  const material = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.82 });
  const torus = new THREE.Mesh(new THREE.TorusGeometry(radius, 1.25, 8, 96, arc), material);
  group.add(torus);
  const end = arc;
  const tip = new THREE.Mesh(new THREE.ConeGeometry(4.2, 10, 18), material);
  tip.position.set(Math.cos(end) * radius, Math.sin(end) * radius, 0);
  tip.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(-Math.sin(end), Math.cos(end), 0));
  group.add(tip);
  if (!vertical) group.rotation.x = Math.PI / 2;
  return group;
}

const shell = shadowed(new THREE.Mesh(new THREE.SphereGeometry(75, 96, 64), materials.shell));
shellSpin.add(shell);
const seam = new THREE.Mesh(
  new THREE.TorusGeometry(75.25, 0.42, 8, 128),
  new THREE.MeshStandardMaterial({ color: '#9edfff', transparent: true, opacity: 0.45, roughness: 0.2 })
);
seam.rotation.x = Math.PI / 2;
shellSpin.add(seam);
for (const [x, y, z] of [[0, 68, 30], [-38, 55, -35], [42, -48, 35]]) {
  const mark = new THREE.Mesh(new THREE.SphereGeometry(2.2, 16, 10), materials.shellMark);
  const scale = 75 / Math.hypot(x, y, z);
  mark.position.set(x * scale, y * scale, z * scale);
  shellSpin.add(mark);
}

const wheelRadius = 19.05;
const wheelWidth = 23.4;
const wheelHorizontalRadius = 52.63797439850252;
const wheelCenterY = -9.281495096297427;
const contactY = -12.59;
const contactHorizontalRadius = 71.4;
const wheelRotors = [];
const contactMarkers = [];

function makeWheel(angleDeg) {
  const phi = THREE.MathUtils.degToRad(angleDeg);
  const mount = new THREE.Group();
  const outward = new THREE.Vector3(Math.cos(phi), 0, -Math.sin(phi));
  const axle = new THREE.Vector3(-Math.sin(phi), 0, -Math.cos(phi));
  const up = new THREE.Vector3(0, 1, 0);
  const basis = new THREE.Matrix4().makeBasis(outward, axle, up);
  mount.setRotationFromMatrix(basis);
  mount.position.set(wheelHorizontalRadius * Math.cos(phi), wheelCenterY, -wheelHorizontalRadius * Math.sin(phi));

  const rotor = new THREE.Group();
  const tire = shadowed(new THREE.Mesh(new THREE.CylinderGeometry(wheelRadius, wheelRadius, wheelWidth, 48), materials.wheel));
  rotor.add(tire);
  const hub = shadowed(new THREE.Mesh(new THREE.CylinderGeometry(5.2, 5.2, wheelWidth + 1.2, 24), materials.motor));
  rotor.add(hub);
  for (let i = 0; i < 12; i += 1) {
    const theta = (i / 12) * Math.PI * 2;
    const roller = shadowed(new THREE.Mesh(new THREE.CapsuleGeometry(2.25, 7.2, 4, 10), materials.roller));
    roller.position.set(Math.cos(theta) * 17.55, 0, Math.sin(theta) * 17.55);
    roller.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(-Math.sin(theta), 0, Math.cos(theta)));
    rotor.add(roller);
  }
  mount.add(rotor);
  wheelRotors.push(rotor);

  const motor = shadowed(new THREE.Mesh(new THREE.BoxGeometry(10, 23, 12.2), materials.motor));
  motor.position.y = 24.2;
  mount.add(motor);
  const encoder = shadowed(new THREE.Mesh(new THREE.BoxGeometry(10.5, 5, 12.5), materials.battery));
  encoder.position.y = 38.2;
  mount.add(encoder);
  internalGroup.add(mount);

  const contact = new THREE.Mesh(new THREE.SphereGeometry(3.3, 18, 12), materials.contact.clone());
  contact.position.set(contactHorizontalRadius * Math.cos(phi), contactY, -contactHorizontalRadius * Math.sin(phi));
  contact.scale.set(1.5, 0.45, 1.5);
  internalGroup.add(contact);
  contactMarkers.push(contact);
}

for (const angle of [0, 90, 180, 270]) makeWheel(angle);

const battery = shadowed(new THREE.Mesh(new THREE.BoxGeometry(88, 18.4, 40), materials.battery));
battery.position.y = -40.4;
internalGroup.add(battery);
for (const x of [-21, 21]) {
  const cell = shadowed(new THREE.Mesh(new THREE.CylinderGeometry(8.7, 8.7, 62, 28), new THREE.MeshStandardMaterial({ color: '#54677f', metalness: 0.55, roughness: 0.32 })));
  cell.rotation.z = Math.PI / 2;
  cell.position.set(x, -40.5, 0);
  internalGroup.add(cell);
}

const electronicsMeshes = {};
const tofEntries = driveLayout.electronics.filter(entry => entry.kind === 'tof');
const partAnchors = {};

function cadCenter(entry) {
  return new THREE.Vector3(entry.center[0], entry.center[2], -entry.center[1]);
}

function addPartAnchor(name, position) {
  const anchor = new THREE.Object3D();
  anchor.position.copy(position);
  internalGroup.add(anchor);
  partAnchors[name] = anchor;
  return anchor;
}

function addElectronics() {
  for (const entry of driveLayout.electronics) {
    const material = entry.kind === 'carrier' ? materials.carrier : entry.kind === 'tof' || entry.kind === 'imu' ? materials.sensor : materials.pcb;
    const mesh = shadowed(new THREE.Mesh(new THREE.BoxGeometry(entry.size[0], entry.size[2], entry.size[1]), material));
    mesh.position.copy(cadCenter(entry));
    mesh.rotation.y = THREE.MathUtils.degToRad(entry.rotation_z_deg || 0);
    internalGroup.add(mesh);
    electronicsMeshes[entry.name] = mesh;

    if (entry.name === 'esp32_s3_devkitc') {
      for (const x of [-23, 23]) {
        const pins = new THREE.Mesh(new THREE.BoxGeometry(24, 1.1, 1.2), materials.darkFace);
        pins.position.set(x, 3.8, 0);
        mesh.add(pins);
      }
      const usb = new THREE.Mesh(new THREE.BoxGeometry(7, 3.2, 5.5), materials.motor);
      usb.position.set(-34.2, -1.2, 0);
      mesh.add(usb);
    }
    if (entry.kind === 'motor_driver' || entry.kind === 'regulator') {
      const chip = new THREE.Mesh(new THREE.BoxGeometry(entry.size[0] * 0.42, 1.1, entry.size[2] * 0.34), materials.darkFace);
      chip.position.y = entry.size[2] / 2 + 0.65;
      mesh.add(chip);
    }
    if (entry.kind === 'tof') {
      for (const x of [-3.2, 3.2]) {
        const lens = new THREE.Mesh(new THREE.CylinderGeometry(1.45, 1.45, 0.45, 18), materials.darkFace);
        lens.position.set(x, -entry.size[2] / 2 - 0.08, 0);
        mesh.add(lens);
      }
    }
  }
  addPartAnchor('esp32', electronicsMeshes.esp32_s3_devkitc.position.clone());
  addPartAnchor('drivers', electronicsMeshes.drv8833_1.position.clone().lerp(electronicsMeshes.drv8833_2.position, 0.5));
  addPartAnchor('imu', electronicsMeshes.icm42688_imu.position.clone());
  if (tofEntries.length) addPartAnchor('tof', electronicsMeshes[tofEntries[tofEntries.length - 1].name].position.clone());
}
addElectronics();
addPartAnchor('battery', new THREE.Vector3(0, -40.5, 0));
addPartAnchor('motors', new THREE.Vector3(wheelHorizontalRadius, -1.5, 0));

function makeWire(points, material, radius = 0.34) {
  const curve = new THREE.CatmullRomCurve3(points.map(point => new THREE.Vector3(...point)));
  const mesh = new THREE.Mesh(new THREE.TubeGeometry(curve, 36, radius, 7, false), material);
  internalGroup.add(mesh);
  return mesh;
}

function addWiring() {
  makeWire([[29, -39, 14], [18, -38, 27], [1, -38.5, 31.6]], materials.wireRed, 0.46);
  makeWire([[29, -42, 13], [15, -41, 27], [-4, -38.5, 31.6]], materials.wireBlack, 0.42);
  makeWire([[2, -38.2, 31], [26, -31, 22], [27, -30, -22], [8, -34, -32.5]], materials.wireRed, 0.32);
  makeWire([[-2, -38.2, 31], [23, -32, 22], [23, -31, -22], [4, -34, -32.5]], materials.wireBlack, 0.3);
  makeWire([[24, -35.5, -32], [18, -28, -19], [7, -26.2, -3]], materials.wireBlue, 0.28);
  makeWire([[22, -36.2, -32], [15, -29, -18], [4, -26.2, 2]], materials.wireGreen, 0.28);
  tofEntries.forEach((entry, index) => {
    const pos = electronicsMeshes[entry.name].position;
    makeWire([[20, -34, -30], [pos.x * 0.45, -25.5, pos.z * 0.45], [pos.x, pos.y + 1, pos.z]], index === 0 ? materials.wireBlue : materials.wireGreen, 0.24);
  });
  const motorEnds = [
    [42, -14, 0],
    [0, -14, -42],
    [-42, -14, 0],
    [0, -14, 42],
  ];
  motorEnds.forEach((end, index) => {
    const startX = index < 2 ? -18 : 18;
    const lane = index % 2 ? 1.2 : -1.2;
    makeWire([[startX + lane, -38, 31], [startX + lane, -24, 24], [end[0] * 0.68, -18, end[2] * 0.68], end], index % 2 ? materials.wireYellow : materials.wireGreen, 0.28);
  });
}
addWiring();

const driveArrow = makeArcArrow(84, 4.7, '#55c7ff', true);
driveArrow.position.z = -3;
robot.add(driveArrow);
const yawArrow = makeArcArrow(43, 4.9, '#ff865e', false);
yawArrow.position.y = 79;
robot.add(yawArrow);

const gravityArrow = new THREE.Group();
const gravityMaterial = new THREE.MeshBasicMaterial({ color: '#ffbf69', transparent: true, opacity: 0.78 });
const shaft = new THREE.Mesh(new THREE.CylinderGeometry(1.1, 1.1, 34, 12), gravityMaterial);
shaft.position.y = -18;
const cone = new THREE.Mesh(new THREE.ConeGeometry(4, 10, 20), gravityMaterial);
cone.position.y = -40;
cone.rotation.x = Math.PI;
gravityArrow.add(shaft, cone);
gravityArrow.position.set(-34, -9, 24);
internalGroup.add(gravityArrow);

function addMagnets() {
  const magnetGeometry = new THREE.CylinderGeometry(7.5, 7.5, 3.0, 36);
  for (const x of [-8.25, 8.25]) {
    const inner = shadowed(new THREE.Mesh(magnetGeometry, materials.magnet));
    inner.position.set(x, 68.1, 0);
    internalGroup.add(inner);
    const outer = shadowed(new THREE.Mesh(magnetGeometry, materials.magnet));
    outer.position.set(x, 76.7, 0);
    headGroup.add(outer);
    const link = makeCylinderBetween(new THREE.Vector3(x, 67.8, 0), new THREE.Vector3(x, 77.4, 0), 1.2, materials.orangeGlow.clone());
    magnetLinkGroup.add(link);
    const halo = new THREE.Mesh(new THREE.SphereGeometry(9.5, 24, 16), materials.orangeGlow.clone());
    halo.position.set(x, 74.9, 0);
    halo.scale.set(1, 0.42, 1);
    magnetLinkGroup.add(halo);
  }
}
addMagnets();
addPartAnchor('magnet', new THREE.Vector3(8.25, 68.1, 0));

function addFace() {
  const face = new THREE.Group();
  face.position.set(0, 100, 44.2);
  const bezel = new THREE.Mesh(new THREE.TorusGeometry(17.8, 1.7, 12, 64), new THREE.MeshStandardMaterial({ color: '#c86f3c', roughness: 0.3, metalness: 0.42 }));
  const lcd = new THREE.Mesh(new THREE.CircleGeometry(16.3, 56), materials.darkFace);
  lcd.position.z = 0.4;
  face.add(bezel, lcd);

  const irisMaterial = new THREE.MeshBasicMaterial({ color: '#26384d', transparent: true, opacity: 0.86 });
  const iris = new THREE.Mesh(new THREE.TorusGeometry(9.4, 0.72, 10, 64), irisMaterial);
  iris.position.z = 0.82;
  face.add(iris);
  const innerLens = new THREE.Mesh(new THREE.CircleGeometry(7.4, 48), new THREE.MeshStandardMaterial({ color: '#02070e', roughness: 0.08, metalness: 0.22 }));
  innerLens.position.z = 0.86;
  face.add(innerLens);
  const highlightMaterial = new THREE.MeshBasicMaterial({ color: '#dff6ff', transparent: true, opacity: 0.78 });
  const highlight = new THREE.Mesh(new THREE.CircleGeometry(2.15, 20), highlightMaterial);
  highlight.position.set(-4.3, 5.2, 0.96);
  highlight.scale.set(0.62, 1.05, 1);
  face.add(highlight);
  const glint = new THREE.Mesh(new THREE.CircleGeometry(0.72, 14), new THREE.MeshBasicMaterial({ color: '#ffffff', transparent: true, opacity: 0.86 }));
  glint.position.set(-5.1, 6.0, 1.0);
  face.add(glint);
  headGroup.add(face);

  const cameraPort = new THREE.Group();
  cameraPort.position.set(22, 108.5, 36.8);
  cameraPort.rotation.y = -0.35;
  const portRing = new THREE.Mesh(new THREE.TorusGeometry(5.2, 1.25, 10, 36), new THREE.MeshStandardMaterial({ color: '#c86f3c', roughness: 0.38, metalness: 0.3 }));
  const port = new THREE.Mesh(new THREE.CircleGeometry(4.2, 28), materials.darkFace);
  port.position.z = 0.3;
  cameraPort.add(portRing, port);
  headGroup.add(cameraPort);
}
addFace();

async function loadCad() {
  const loader = new STLLoader();
  const [frame, pod, keel, mast, headFront, headRear] = await Promise.all([
    frameStlUrl, podStlUrl, keelStlUrl, mastStlUrl, headFrontStlUrl, headRearStlUrl,
  ].map(url => loader.loadAsync(url)));

  const frameMesh = shadowed(new THREE.Mesh(zUpGeometry(frame), materials.frame));
  internalGroup.add(frameMesh);
  const keelMesh = shadowed(new THREE.Mesh(zUpGeometry(keel), materials.keel));
  internalGroup.add(keelMesh);
  const mastMesh = shadowed(new THREE.Mesh(zUpGeometry(mast), materials.mast));
  internalGroup.add(mastMesh);

  const rho = wheelHorizontalRadius;
  for (const angleDeg of [0, 90, 180, 270]) {
    const phi = THREE.MathUtils.degToRad(angleDeg);
    const podGeometry = pod.clone();
    podGeometry.rotateZ(phi);
    podGeometry.translate(rho * Math.cos(phi), rho * Math.sin(phi), wheelCenterY);
    zUpGeometry(podGeometry);
    internalGroup.add(shadowed(new THREE.Mesh(podGeometry, materials.pod)));
  }

  for (const [geometry, material] of [[headFront, materials.headShell], [headRear, materials.headShell]]) {
    const headGeometry = zUpGeometry(geometry);
    headGeometry.translate(0, 75, 0);
    headGroup.add(shadowed(new THREE.Mesh(headGeometry, material)));
  }
}

function motionAt(t) {
  if (t < 9) {
    return { x: -105 + 22 * t, z: 0, yaw: 0, distance: 22 * t };
  }
  if (t < 22) {
    return { x: 93, z: 0, yaw: 0, distance: 198 };
  }
  const q = t - 22;
  const turn = smooth01(q / 8);
  return {
    x: 93 + 31 * q,
    z: -72 * turn * (0.35 + 0.65 * q / 8),
    yaw: -1.08 * turn,
    distance: 198 + 31 * q,
  };
}

function shotAt(t) {
  return shots.findIndex(shot => t >= shot.start && t < shot.end) === -1 ? shots.length - 1 : shots.findIndex(shot => t >= shot.start && t < shot.end);
}

function updateHud(t, shotIndex) {
  const shot = shots[shotIndex];
  if (hud.kicker.textContent !== shot.chapter) hud.kicker.textContent = shot.chapter;
  if (hud.title.textContent !== shot.title) hud.title.textContent = shot.title;
  if (hud.caption.textContent !== shot.caption) hud.caption.textContent = shot.caption;
  hud.progress.style.width = `${(t / EXPLAINER_DURATION) * 100}%`;

  const titleIn = smooth01(t / 0.7);
  const titleOut = 1 - smooth01((t - 2.15) / 0.65);
  const titleOpacity = Math.min(titleIn, titleOut);
  hud.titleLockup.style.opacity = titleOpacity.toFixed(3);
  hud.titleLockup.style.transform = `translateY(${mix(12, 0, titleIn)}px)`;
  hud.captionWrap.style.opacity = t < 2.35 ? 0 : Math.min(1, (t - 2.35) / 0.45).toFixed(3);

  let fade = 0;
  for (const boundary of [3, 9, 15, 22]) {
    const distance = Math.abs(t - boundary);
    fade = Math.max(fade, 1 - clamp(distance / 0.24));
  }
  fade = Math.max(fade, 1 - clamp(t / 0.32), clamp((t - (EXPLAINER_DURATION - 0.55)) / 0.55));
  hud.fade.style.opacity = (fade * 0.88).toFixed(3);
}

const partLabelSpecs = [
  { key: 'motors', text: 'N20×4＋エンコーダ', start: 3.3, end: 8.7, dx: -220, dy: -56 },
  { key: 'battery', text: '2S 18650（低重心）', start: 9.3, end: 14.7, dx: -210, dy: 44 },
  { key: 'esp32', text: 'ESP32-S3', start: 9.5, end: 14.7, dx: 88, dy: -76 },
  { key: 'drivers', text: 'DRV8833×2＋5V', start: 9.7, end: 14.7, dx: 98, dy: 54 },
  { key: 'imu', text: 'IMU中央固定', start: 10.0, end: 14.7, dx: -88, dy: -82 },
  { key: 'tof', text: 'VL53L4CD×3（下向き）', start: 10.2, end: 14.7, dx: -210, dy: -8 },
  { key: 'magnet', text: 'φ15磁石×2＋クロスピン', start: 15.4, end: 21.6, dx: 100, dy: -60 },
];
const partLabelNodes = new Map();
const leaderNodes = new Map();
for (const spec of partLabelSpecs) {
  const node = document.createElement('div');
  node.className = 'part-label';
  node.textContent = spec.text;
  hud.labelLayer.appendChild(node);
  partLabelNodes.set(spec.key, node);
  const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
  line.setAttribute('class', 'leader-line');
  hud.leaderLayer.appendChild(line);
  leaderNodes.set(spec.key, line);
}

function updatePartLabels(t) {
  const width = stage.clientWidth || 1280;
  const height = stage.clientHeight || 720;
  hud.leaderLayer.setAttribute('viewBox', `0 0 ${width} ${height}`);
  const projected = new THREE.Vector3();
  for (const spec of partLabelSpecs) {
    const node = partLabelNodes.get(spec.key);
    const line = leaderNodes.get(spec.key);
    const anchor = partAnchors[spec.key];
    const fadeIn = smooth01((t - spec.start) / 0.35);
    const fadeOut = 1 - smooth01((t - (spec.end - 0.35)) / 0.35);
    const opacity = Math.min(fadeIn, fadeOut);
    if (!anchor || opacity <= 0.01) {
      node.style.opacity = '0';
      line.style.opacity = '0';
      continue;
    }
    anchor.getWorldPosition(projected).project(camera);
    if (projected.z > 1) {
      node.style.opacity = '0';
      line.style.opacity = '0';
      continue;
    }
    const sx = (projected.x * 0.5 + 0.5) * width;
    const sy = (-projected.y * 0.5 + 0.5) * height;
    const lx = clamp(sx + spec.dx, 96, width - 96);
    const ly = clamp(sy + spec.dy, 76, height - 120);
    node.style.opacity = opacity.toFixed(2);
    node.style.transform = `translate(${lx}px, ${ly}px) translate(-50%, -50%)`;
    line.style.opacity = (opacity * 0.82).toFixed(2);
    line.setAttribute('x1', sx.toFixed(1));
    line.setAttribute('y1', sy.toFixed(1));
    line.setAttribute('x2', lx.toFixed(1));
    line.setAttribute('y2', ly.toFixed(1));
  }
}

function updateMaterials(t, shotIndex) {
  const pulse = 0.5 + 0.5 * Math.sin(t * Math.PI * 4);
  materials.shell.opacity = [0.48, 0.16, 0.18, 0.12, 0.28][shotIndex];
  materials.shellMark.opacity = shotIndex === 1 ? 0.9 : 0.52;
  materials.headShell.opacity = shotIndex === 3 ? 0.44 : 1;
  materials.keel.emissiveIntensity = shotIndex === 2 ? 0.3 + 0.42 * pulse : 0.08;
  materials.keel.color.set(shotIndex === 2 ? '#ffbf69' : '#78849a');
  materials.magnet.emissiveIntensity = shotIndex === 3 ? 0.65 + 0.5 * pulse : 0.42;
  for (const marker of contactMarkers) {
    marker.material.opacity = shotIndex === 1 ? 0.62 + 0.36 * pulse : 0.32;
    marker.scale.setScalar(shotIndex === 1 ? 1.35 + 0.28 * pulse : 1);
    marker.scale.y *= 0.35;
  }
  driveArrow.visible = shotIndex === 1 || shotIndex === 4;
  yawArrow.visible = shotIndex === 3 || shotIndex === 4;
  gravityArrow.visible = shotIndex === 2;
  magnetLinkGroup.visible = true;
  for (const child of magnetLinkGroup.children) {
    if (child.material) child.material.opacity = shotIndex === 3 ? 0.58 + 0.28 * pulse : 0.2;
  }
}

function updateMechanism(t) {
  const motion = motionAt(t);
  robot.position.x = motion.x;
  robot.position.z = motion.z;
  shellSpin.rotation.z = -motion.distance / 75;
  const wheelAngle = motion.distance / wheelRadius;
  for (const rotor of wheelRotors) rotor.rotation.y = wheelAngle;

  let tilt = 0;
  if (t >= 9 && t < 15) {
    const local = t - 9;
    tilt = THREE.MathUtils.degToRad(9.5) * Math.exp(-0.42 * local) * Math.sin(local * Math.PI * 1.55 + 0.55);
  }
  internalGroup.rotation.z = tilt;
  headGroup.rotation.z = tilt * 0.35;

  let demoYaw = 0;
  if (t >= 15 && t < 22) {
    demoYaw = Math.sin(((t - 15) / 7) * Math.PI * 2) * 1.02;
  }
  const yaw = Math.PI / 2 + motion.yaw + demoYaw;
  internalGroup.rotation.y = yaw;
  headGroup.rotation.y = yaw;
  magnetLinkGroup.rotation.y = yaw;
}

function updateCamera(t, shotIndex) {
  const targetBase = new THREE.Vector3(robot.position.x, 0, robot.position.z);
  const local = t - shots[shotIndex].start;
  const length = shots[shotIndex].end - shots[shotIndex].start;
  const u = clamp(local / length);
  let target;
  let offset;
  if (shotIndex === 0) {
    target = targetBase.clone().add(new THREE.Vector3(0, 98, 0));
    const angle = 0.42 + u * 0.24;
    offset = new THREE.Vector3(Math.sin(angle) * 365, 126, Math.cos(angle) * 365);
  } else if (shotIndex === 1) {
    target = targetBase.clone().add(new THREE.Vector3(0, 50, 0));
    const angle = 0.55 + u * 0.34;
    offset = new THREE.Vector3(Math.sin(angle) * 265, 92, Math.cos(angle) * 265);
  } else if (shotIndex === 2) {
    target = targetBase.clone().add(new THREE.Vector3(0, 34, 0));
    offset = new THREE.Vector3(292 + 20 * u, 96, 58 - 20 * u);
  } else if (shotIndex === 3) {
    target = targetBase.clone().add(new THREE.Vector3(0, 101, 0));
    const angle = 0.72 - u * 0.28;
    const radius = 194 - 18 * Math.sin(u * Math.PI);
    offset = new THREE.Vector3(Math.sin(angle) * radius, 112, Math.cos(angle) * radius);
  } else {
    target = targetBase.clone().add(new THREE.Vector3(0, 91, 0));
    const angle = 0.22 + u * 0.48;
    const radius = 385 - 34 * Math.sin(u * Math.PI);
    offset = new THREE.Vector3(Math.sin(angle) * radius, 156, Math.cos(angle) * radius);
  }
  camera.position.copy(target).add(offset);
  camera.lookAt(target);
}

function update(t) {
  const shotIndex = shotAt(t);
  updateMechanism(t);
  updateMaterials(t, shotIndex);
  updateCamera(t, shotIndex);
  updateHud(t, shotIndex);
  updatePartLabels(t);
  renderer.render(scene, camera);
}

let readyResolve;
window.__sceneReady = new Promise(resolve => { readyResolve = resolve; });
window.__setFrame = frame => {
  update(clamp(frame / EXPLAINER_FPS, 0, EXPLAINER_DURATION - 1 / EXPLAINER_FPS));
  return true;
};
window.__recordExplainer = async (duration = EXPLAINER_DURATION, fps = EXPLAINER_FPS, bitrate = 4_500_000) => {
  if (!renderer.domElement.captureStream || typeof MediaRecorder === 'undefined') {
    throw new Error('MediaRecorder canvas capture is not available');
  }
  const mimeType = [
    'video/webm;codecs=vp9',
    'video/webm;codecs=vp8',
    'video/webm',
  ].find(type => MediaRecorder.isTypeSupported(type));
  if (!mimeType) throw new Error('No supported WebM MediaRecorder codec');
  const stream = renderer.domElement.captureStream(0);
  const track = stream.getVideoTracks()[0];
  const recorder = new MediaRecorder(stream, { mimeType, videoBitsPerSecond: bitrate });
  const chunks = [];
  recorder.addEventListener('dataavailable', event => {
    if (event.data.size) chunks.push(event.data);
  });
  const stopped = new Promise(resolve => recorder.addEventListener('stop', resolve, { once: true }));
  recorder.start(250);
  const totalFrames = Math.round(duration * fps);
  let renderedFrames = 0;
  await new Promise(resolve => {
    const step = () => {
      update(Math.min(renderedFrames / fps, EXPLAINER_DURATION - 1 / EXPLAINER_FPS));
      track.requestFrame();
      renderedFrames += 1;
      if (renderedFrames < totalFrames) setTimeout(step, 1000 / fps);
      else resolve();
    };
    step();
  });
  recorder.stop();
  await stopped;
  for (const track of stream.getTracks()) track.stop();
  const blob = new Blob(chunks, { type: mimeType });
  const dataUrl = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.addEventListener('load', () => resolve(reader.result));
    reader.addEventListener('error', () => reject(reader.error));
    reader.readAsDataURL(blob);
  });
  return { base64: dataUrl.split(',', 2)[1], mimeType, bytes: blob.size, frames: renderedFrames };
};
window.__explainerMeta = { duration: EXPLAINER_DURATION, fps: EXPLAINER_FPS, frames: EXPLAINER_DURATION * EXPLAINER_FPS };

loadCad().then(() => {
  update(0);
  readyResolve(true);
  if (!new URLSearchParams(window.location.search).has('capture')) {
    const started = performance.now();
    const tick = now => {
      update(((now - started) / 1000) % EXPLAINER_DURATION);
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
  }
}).catch(error => {
  console.error('CAD load failed', error);
  hud.caption.textContent = 'CADの読み込みに失敗しました';
  readyResolve(false);
});
