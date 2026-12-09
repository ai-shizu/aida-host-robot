import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { STLLoader } from 'three/addons/loaders/STLLoader.js';
import frontUrl from './assets/aida_head_cosmetic_front_lowpoly.stl?url';
import rearUrl from './assets/aida_head_cosmetic_rear_lowpoly.stl?url';
import { getMechanism, differentialWheelCenters, triOmniLayout, xOmniLayout, mechanismPose, wheelAngles } from './mechanisms-model.js';

export class MechanismScene {
  constructor(container, onHeadLoad) {
    this.container = container;
    this.id = 'differential';
    this.phase = 0;
    this.running = false;
    this.motion = 'mechanism';
    this.shellOpacity = 0.12;
    this.showHead = true;
    this.showLabels = true;
    this.cutaway = false;
    this.scene = new THREE.Scene();
    this.scene.background = new THREE.Color('#f3f5f8');
    this.camera = new THREE.PerspectiveCamera(34, 1, 1, 1800);
    this.renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.ACESFilmicToneMapping;
    this.renderer.toneMappingExposure = 1.35;
    this.renderer.localClippingEnabled = true;
    this.renderer.domElement.setAttribute('aria-label', 'AIDA駆動機構の3Dモデル。ドラッグで回転、ピンチで拡大。視点ボタンでも操作できます。');
    this.renderer.domElement.setAttribute('role', 'img');
    container.append(this.renderer.domElement);
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.target.set(0, 94, 0);
    this.controls.minDistance = 180;
    this.controls.maxDistance = 720;
    this.controls.maxPolarAngle = Math.PI * 0.91;
    this.scene.add(new THREE.HemisphereLight('#ffffff', '#b3c2d4', 3));
    for (const [color, intensity, position] of [['#fff4e3', 3.1, [130, 280, 160]], ['#dbeaff', 2, [-180, 100, -120]]]) {
      const light = new THREE.DirectionalLight(color, intensity);
      light.position.set(...position);
      this.scene.add(light);
    }
    const grid = new THREE.GridHelper(650, 26, '#d1d9e4', '#e3e8ef');
    grid.position.y = -0.5;
    this.scene.add(grid);
    this.root = new THREE.Group();
    this.root.position.y = 75;
    this.scene.add(this.root);
    this.labelLayer = document.createElement('div');
    this.labelLayer.className = 'model-label-layer';
    this.labelLayer.setAttribute('aria-hidden', 'true');
    container.parentElement.append(this.labelLayer);
    this.build();
    this.view('iso');
    new ResizeObserver(() => this.resize()).observe(container);
    this.clock = new THREE.Clock();
    this.renderer.setAnimationLoop(() => this.animate());
    const loader = new STLLoader();
    Promise.all([frontUrl, rearUrl].map(url => loader.loadAsync(url))).then(geometries => {
      this.headGeometries = geometries.map(geometry => geometry.rotateX(-Math.PI / 2));
      this.build();
      onHeadLoad(true);
    }).catch(() => onHeadLoad(false));
  }

  mat(color, extra = {}) { return new THREE.MeshStandardMaterial({ color, roughness: 0.48, metalness: 0.14, ...extra }); }
  mesh(parent, geometry, color, position = [0, 0, 0], extra = {}) {
    const mesh = new THREE.Mesh(geometry, this.mat(color, extra));
    mesh.position.set(...position);
    parent.add(mesh);
    return mesh;
  }
  box(parent, size, color, position) { return this.mesh(parent, new THREE.BoxGeometry(...size), color, position); }
  cylinder(parent, radius, length, color, position) { return this.mesh(parent, new THREE.CylinderGeometry(radius, radius, length, 40), color, position); }
  group(parent, position = [0, 0, 0]) { const group = new THREE.Group(); group.position.set(...position); parent.add(group); return group; }
  ring(parent, radius, tube, color, position = [0, 0, 0]) { return this.mesh(parent, new THREE.TorusGeometry(radius, tube, 10, 72), color, position); }
  label(text, position, focus = false, part = null) {
    const element = document.createElement('span');
    element.className = `model-label${focus ? ' focus' : ''}`;
    element.textContent = text;
    this.labelLayer.append(element);
    this.labels.push({ element, position: new THREE.Vector3(...position), part });
  }

  build() {
    this.container.parentElement.dataset.mechanism = this.id;
    this.root.traverse(object => { object.geometry?.dispose(); object.material?.map?.dispose(); object.material?.dispose(); });
    this.root.clear();
    this.labelLayer.replaceChildren();
    this.labels = [];
    this.wheels = [];
    this.rotor = null;
    this.gimbal = null;
    this.ball = null;
    this.water = null;
    this.waterCG = null;
    this.directionGuides = null;
    const mechanism = getMechanism(this.id);
    this.shell = this.group(this.root);
    this.shellMesh = this.mesh(this.shell, new THREE.SphereGeometry(75, 72, 48), '#c6daec', [0, 0, 0], {
      transparent: true, opacity: this.shellOpacity, depthWrite: false, side: THREE.DoubleSide, roughness: 0.2,
    });
    this.seam = this.ring(this.shell, 75.1, 0.35, '#a9bcd3');
    this.seam.rotation.x = Math.PI / 2;
    this.seam.material.transparent = true;
    this.seam.material.opacity = 0.45;
    for (const position of [[0, 0, 75], [75, 0, 0], [0, 75, 0]]) this.mesh(this.shell, new THREE.SphereGeometry(1.8, 12, 8), '#8ba6c6', position);
    this.internal = this.group(this.root);
    this.drive = this.group(this.internal);
    this.cylinder(this.drive, 38, 3, '#b6c5d4', [0, -22, 0]);
    this.cylinder(this.drive, 26, 4, '#7f91a7', [0, -62, 0]);
    if (mechanism.drive === 'differential') {
      for (const [i, center] of differentialWheelCenters().entries()) {
        const side = i === 0 ? -1 : 1;
        this.wheel([center.z, center.y, center.x], 16, 7, 0, false);
        const motor = this.cylinder(this.drive, 5, 22, '#b5a477', [side * 10, center.y, center.x]);
        motor.rotation.z = Math.PI / 2;
        this.box(this.drive, [14, 9, 12], '#c9c1a8', [side * 15, center.y, center.x]);
      }
    } else if (mechanism.drive === 'cross') {
      for (let i = 0; i < 4; i++) {
        const angle = i * Math.PI / 2;
        this.wheel([Math.sin(angle) * 52.638, -9.2815, Math.cos(angle) * 52.638], 19.05, 23.4, angle, true);
        const mount = this.group(this.drive, [Math.sin(angle) * 35, -12, Math.cos(angle) * 35]);
        mount.rotation.y = angle;
        this.box(mount, [12, 10, 23], '#bcad86', [0, 0, 0]);
      }
    } else if (mechanism.drive === 'x45') {
      this.directionGuides = this.group(this.internal);
      for (const { center, angle, radial, drive } of xOmniLayout()) {
        this.wheel(center, 19.05, 23.4, angle, true);
        const spoke = this.box(this.drive, [5, 4, 52.64], '#8b9aac', [center[0] / 2, -14, center[2] / 2]);
        spoke.rotation.y = Math.atan2(radial[0], radial[2]);
        const line = new THREE.Line(new THREE.BufferGeometry().setFromPoints([
          new THREE.Vector3(0, 17, 0), new THREE.Vector3(radial[0] * 74, 17, radial[2] * 74),
        ]), new THREE.LineDashedMaterial({ color: '#c47b18', dashSize: 3, gapSize: 2 }));
        line.computeLineDistances();
        this.directionGuides.add(line);
        const origin = new THREE.Vector3(center[0], 17, center[2]);
        for (const sign of [-1, 1]) this.directionGuides.add(new THREE.ArrowHelper(
          new THREE.Vector3(...drive).multiplyScalar(sign), origin, 23, '#008eaa', 5, 3,
        ));
        const start = Math.atan2(radial[0], radial[2]);
        const arc = Array.from({ length: 25 }, (_, i) => {
          const a = start + Math.PI / 4 * i / 24;
          return origin.clone().add(new THREE.Vector3(Math.sin(a) * 15, 1, Math.cos(a) * 15));
        });
        this.directionGuides.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(arc), new THREE.LineBasicMaterial({ color: '#ad6010' })));
        const canvas = document.createElement('canvas');
        canvas.width = 192; canvas.height = 96;
        const context = canvas.getContext('2d');
        context.fillStyle = '#ffffff'; context.fillRect(0, 0, 192, 96);
        context.fillStyle = '#77410b'; context.font = 'bold 58px sans-serif'; context.textAlign = 'center';
        context.fillText('45°', 96, 69);
        const text = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(canvas), depthTest: false }));
        text.position.copy(origin).add(new THREE.Vector3(Math.sin(start + Math.PI / 8) * 29, 5, Math.cos(start + Math.PI / 8) * 29));
        text.scale.set(17, 8.5, 1);
        this.directionGuides.add(text);
      }
    } else if (mechanism.drive === 'tri') {
      const layout = triOmniLayout();
      const frame = layout.map(({ center }) => new THREE.Vector3(...center).multiplyScalar(0.72));
      frame.push(frame[0].clone());
      this.mesh(this.drive, new THREE.TubeGeometry(new THREE.CatmullRomCurve3(frame, false, 'catmullrom', 0), 48, 2, 8, false), mechanism.color);
      for (const { center, axle } of layout) {
        const mount = this.wheel(center, 16, 12, 0, true);
        mount.quaternion.setFromUnitVectors(new THREE.Vector3(1, 0, 0), new THREE.Vector3(...axle));
        this.cylinder(mount, 5, 20, '#b5a477', [-16, 0, 0]).rotation.z = Math.PI / 2;
      }
    } else {
      this.ball = this.mesh(this.drive, new THREE.SphereGeometry(18, 40, 30), '#409db5', [0, -54.5, 0]);
      this.ring(this.ball, 18.2, 0.7, '#c7eced').rotation.x = Math.PI / 2;
      this.ring(this.ball, 18.2, 0.7, '#c7eced');
      for (const angle of [0, Math.PI / 2]) {
        const roller = this.cylinder(this.drive, 6, 19, '#64748a', [Math.sin(angle) * 23, -48, Math.cos(angle) * 23]);
        roller.rotation.z = Math.PI / 2;
        roller.rotation.y = angle;
      }
    }
    this.battery = this.group(this.internal, [0, -37, 0]);
    this.box(this.battery, [43, 19, 68], '#526178', [0, 0, 0]);
    for (const x of [-10, 10]) {
      const cell = this.cylinder(this.battery, 8.8, 64, '#537b70', [x, 2, 0]);
      cell.rotation.x = Math.PI / 2;
      const cap = this.cylinder(this.battery, 5, 1, '#bfcbd4', [x, 2, 32.5]);
      cap.rotation.x = Math.PI / 2;
    }
    this.box(this.internal, [2, 24, 58], '#6b9485', [34, -34, 0]);
    this.box(this.internal, [2, 21, 48], '#71938a', [-34, -35, 0]);
    this.mast = this.group(this.internal);
    for (const x of [-16, 16]) this.box(this.mast, [4, 73, 5], '#b6c4d1', [x, 14, -9]);
    this.box(this.mast, [39, 4, 15], '#b6c4d1', [0, 49, -9]);
    this.magnet = this.group(this.mast, [0, 57, 0]);
    for (const x of [-8.25, 8.25]) this.cylinder(this.magnet, 7.5, 3, '#d39962', [x, 0, 0]);
    this.head = this.group(this.root, [0, 75, 0]);
    if (this.headGeometries) {
      for (const geometry of this.headGeometries) this.mesh(this.head, geometry.clone(), '#eeeae1');
    } else {
      this.mesh(this.head, new THREE.SphereGeometry(45.5, 48, 32, 0, Math.PI * 2, 0, Math.PI / 2), '#eeeae1', [0, 6, 0]);
      this.cylinder(this.head, 32.5, 9, '#dbd8d0', [0, 2, 0]);
    }
    for (const y of [8, 30]) {
      const radius = Math.sqrt(45.5 ** 2 - (y - 6) ** 2);
      this.ring(this.head, radius + 0.1, 0.6, '#d18448', [0, y, 0]).rotation.x = Math.PI / 2;
    }
    this.ring(this.head, 17.8, 1.6, '#9c714f', [0, 25, 44.2]);
    this.mesh(this.head, new THREE.CircleGeometry(16.3, 56), '#0b111a', [0, 25, 44.8], { roughness: 0.08, metalness: 0.4 });
    this.ring(this.head, 9.4, 0.65, '#314255', [0, 25, 45.1]);
    this.mesh(this.head, new THREE.CircleGeometry(2.1, 20), '#e5f2fc', [-4, 30, 45.3]);
    this.ring(this.head, 5.2, 1, '#9c714f', [22, 33.5, 36.8]).rotation.y = 0.35;
    const port = this.mesh(this.head, new THREE.CircleGeometry(4.2, 24), '#101b28', [22.1, 33.5, 37.2]);
    port.rotation.y = 0.35;
    for (const [x, y, height] of [[-10, 49, 22], [-16, 46, 13]]) this.cylinder(this.head, 0.75, height, '#a1a6ac', [x, y + height / 2, -4]);
    if (mechanism.addon === 'reaction') {
      this.rotor = this.group(this.internal, [0, 11, 16]);
      this.makeRotor(this.rotor, 22, mechanism.color);
      this.box(this.internal, [48, 3, 13], '#9aa9bc', [0, -13, 16]);
    }
    if (mechanism.addon === 'battery') {
      for (const z of [-23, 23]) {
        const rail = this.cylinder(this.internal, 1.6, 64, '#be9ace', [0, -48, z]);
        rail.rotation.z = Math.PI / 2;
      }
      this.box(this.battery, [44, 2, 52], '#a38abf', [0, -10, 0]);
    }
    if (mechanism.addon === 'gyro') {
      this.gimbal = this.group(this.internal, [0, 10, 16]);
      this.ring(this.gimbal, 27, 1.7, mechanism.color);
      this.rotor = this.group(this.gimbal);
      this.makeRotor(this.rotor, 21, '#a9bacb');
      for (const x of [-28, 28]) this.box(this.internal, [3, 26, 6], '#a5b4c6', [x, -3, 16]);
    }
    if (mechanism.addon === 'turntable') {
      this.cylinder(this.mast, 17, 5, mechanism.color, [0, 51, 0]);
      this.ring(this.magnet, 15, 1, '#43a98f').rotation.x = Math.PI / 2;
    }
    if (mechanism.addon === 'liquid') {
      this.water = [];
      for (const z of [34, -34]) {
        this.mesh(this.internal, new THREE.BoxGeometry(32, 28, 22), '#94dce5', [0, 0, z], { transparent: true, opacity: 0.2, depthWrite: false });
        const edges = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(32, 28, 22)), new THREE.LineBasicMaterial({ color: '#258595' }));
        edges.position.set(0, 0, z);
        this.internal.add(edges);
        this.water.push(this.mesh(this.internal, new THREE.BoxGeometry(28, 24, 18), '#28accf', [0, -6, z], { transparent: true, opacity: 0.72 }));
      }
      const points = [[16, -8, 34], [27, -8, 34], [27, -8, 0], [27, -8, -34], [16, -8, -34]].map(point => new THREE.Vector3(...point));
      this.mesh(this.internal, new THREE.TubeGeometry(new THREE.CatmullRomCurve3(points), 64, 1.4, 10, false), '#4f879a');
      this.cylinder(this.internal, 6, 14, '#169dad', [27, -8, 0]).rotation.x = Math.PI / 2;
      this.waterCG = this.mesh(this.internal, new THREE.SphereGeometry(3, 16, 12), '#f4b52b', [0, -17, 0]);
      this.label('黄：水だけの重心 / 機体全体ではない', [0, -17, 0], true);
      this.label('前タンク / ＋Z', [-23, 0, 34]);
      this.label('後タンク / −Z', [-23, 0, -34]);
    }
    const focusPoints = { reaction: [28, 18, 18], battery: [-39, -37, 10], gyro: [32, 20, 18], turntable: [30, 59, 0], ball: [23, -55, 6], cross: [65, -9, 0], differential: [39, -53, 0], tri: [45, -40, 0], liquid: [30, 0, 34], x45: [0, 18, 68] };
    this.label('A頭部 / 磁気結合', [-42, 118, 0], false, 'head');
    this.label('φ150 mm 球殻', [74, 34, -12]);
    this.label(mechanism.focus, focusPoints[this.id], true);
    this.setDisplay();
  }

  wheel(position, radius, width, angle, omni) {
    const mount = this.group(this.drive, position);
    mount.rotation.y = angle;
    const rotor = this.group(mount);
    this.cylinder(rotor, omni ? radius - 2 : radius, width, '#466d9d', [0, 0, 0]).rotation.z = Math.PI / 2;
    this.cylinder(rotor, 5, width + 1, '#c0cddd', [0, 0, 0]).rotation.z = Math.PI / 2;
    for (let i = 0; i < (omni ? 12 : 8); i++) {
      const a = i * Math.PI * 2 / (omni ? 12 : 8);
      if (omni) {
        const roller = this.mesh(rotor, new THREE.CapsuleGeometry(2.1, 7, 3, 8), '#8fb5c1', [0, Math.cos(a) * (radius - 3), Math.sin(a) * (radius - 3)]);
        roller.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, -Math.sin(a), Math.cos(a)));
      } else {
        this.box(rotor, [width + 0.4, 4, 1.2], '#8ba6c5', [0, Math.cos(a) * 10, Math.sin(a) * 10]).rotation.x = a;
      }
    }
    this.wheels.push(rotor);
    return mount;
  }
  makeRotor(parent, radius, color) {
    this.cylinder(parent, radius, 6, color, [0, 0, 0]).rotation.x = Math.PI / 2;
    this.ring(parent, radius - 2, 1.5, '#d3dbe4');
    this.mesh(parent, new THREE.CircleGeometry(3, 20), '#fff6d9', [radius * 0.64, 0, 3.1]);
    this.cylinder(parent, 5, 10, '#8596ab', [0, 0, 0]).rotation.x = Math.PI / 2;
  }
  setVariant(id) { getMechanism(id); this.id = id; this.phase = 0; this.build(); }
  setDisplay() {
    this.head.visible = this.showHead;
    if (this.directionGuides) this.directionGuides.visible = this.showLabels;
    this.shellMesh.material.opacity = this.shellOpacity;
    this.shell.visible = this.shellOpacity > 0;
    const planes = this.cutaway ? [new THREE.Plane(new THREE.Vector3(0, 0, -1), 0)] : [];
    this.shell.traverse(object => { if (object.material) object.material.clippingPlanes = planes; });
  }
  view(name) {
    const views = { iso: [255, 205, 290], front: [0, 105, 390], side: [390, 105, 0], top: [0, 440, 0.1] };
    this.camera.position.set(...views[name]);
    this.controls.target.set(0, 94, 0);
    this.controls.update();
  }
  zoom(factor) { this.camera.position.sub(this.controls.target).multiplyScalar(factor).clampLength(180, 720).add(this.controls.target); this.controls.update(); }
  resize() {
    const { clientWidth: width, clientHeight: height } = this.container;
    if (!width || !height) return;
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(width, height);
  }
  animate() {
    const delta = Math.min(this.clock.getDelta(), 0.05);
    if (this.running) this.phase += delta;
    const pose = mechanismPose(this.id, this.phase);
    const internalYaw = ['tri', 'x45'].includes(this.id) && this.motion === 'turn';
    const carrierYaw = internalYaw ? Math.sin(this.phase) * 0.6 : 0;
    this.internal.rotation.set(0, carrierYaw, pose.tilt);
    this.head.rotation.y = pose.headYaw + carrierYaw;
    this.head.rotation.z = pose.tilt * 0.3;
    this.magnet.rotation.y = pose.headYaw;
    this.battery.position.x = pose.battery;
    if (this.rotor) this.rotor.rotation.z = pose.rotor;
    if (this.gimbal) this.gimbal.rotation.y = pose.gimbal;
    if (this.water) {
      this.water.forEach((water, index) => {
        const fill = index === 0 ? pose.liquidFront : 1 - pose.liquidFront;
        water.scale.y = fill;
        water.position.y = -12 + 12 * fill;
      });
      this.waterCG.position.set(0, pose.liquidCG.y, pose.liquidCG.z);
    }
    const moving = this.motion !== 'mechanism';
    this.root.position.z = this.motion === 'forward' ? Math.sin(this.phase) * 28 : 0;
    this.root.position.x = this.motion === 'lateral' ? Math.sin(this.phase) * 28 : 0;
    this.root.rotation.y = this.motion === 'turn' && !internalYaw ? Math.sin(this.phase) * 0.6 : 0;
    this.shell.rotation.x = this.motion === 'forward' ? Math.sin(this.phase) * 28 / 75 : 0;
    this.shell.rotation.z = this.motion === 'lateral' ? -Math.sin(this.phase) * 28 / 75 : 0;
    const angles = wheelAngles(getMechanism(this.id).drive, this.motion, this.phase);
    this.wheels.forEach((wheel, i) => { wheel.rotation.x = angles[i]; });
    if (this.ball) this.ball.rotation.x = moving ? Math.sin(this.phase) * 2 : 0;
    this.controls.update();
    this.root.updateMatrixWorld(true);
    const width = this.container.clientWidth, height = this.container.clientHeight;
    for (const label of this.labels) {
      const position = this.root.localToWorld(label.position.clone()).project(this.camera);
      label.element.hidden = !this.showLabels || (label.part === 'head' && !this.showHead) || Math.abs(position.x) > 0.94 || Math.abs(position.y) > 0.94 || position.z > 1;
      label.element.style.left = `${(position.x + 1) * width / 2}px`;
      label.element.style.top = `${Math.max(100, Math.min(height - 110, (1 - position.y) * height / 2))}px`;
    }
    this.renderer.render(this.scene, this.camera);
  }
}
