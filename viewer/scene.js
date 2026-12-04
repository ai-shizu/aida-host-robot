import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { dimensions, parts } from './model.js';

export class AidaScene {
  constructor(container, onSelect) {
    this.container=container; this.onSelect=onSelect;
    this.diameter=140; this.mode='xray'; this.explode=0; this.labelsVisible=true; this.spin=false;
    this.scene=new THREE.Scene(); this.scene.background=new THREE.Color('#f5f7fa');
    this.camera=new THREE.PerspectiveCamera(32,1,1,2000);
    this.renderer=new THREE.WebGLRenderer({antialias:true,alpha:false,preserveDrawingBuffer:true});
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio,2));
    this.renderer.shadowMap.enabled=true; this.renderer.shadowMap.type=THREE.PCFSoftShadowMap;
    this.renderer.outputColorSpace=THREE.SRGBColorSpace;
    this.renderer.toneMapping=THREE.ACESFilmicToneMapping; this.renderer.toneMappingExposure=1.4;
    this.renderer.domElement.setAttribute('aria-label','AIDA 3Dモデル。ドラッグで回転、ホイール・ピンチで拡大縮小。下の方向ボタンでも視点を変更できます。');
    this.renderer.domElement.setAttribute('role','img');
    container.appendChild(this.renderer.domElement);
    this.controls=new OrbitControls(this.camera,this.renderer.domElement);
    this.controls.enableDamping=true; this.controls.minDistance=145; this.controls.maxDistance=650;
    this.controls.maxPolarAngle=Math.PI*.88; this.controls.target.set(0,90,0);
    this.scene.add(new THREE.HemisphereLight('#ffffff','#a8b6c6',2.8));
    const key=new THREE.DirectionalLight('#fff5e7',3.2); key.position.set(120,280,150); key.castShadow=true;
    key.shadow.mapSize.set(2048,2048); Object.assign(key.shadow.camera,{left:-170,right:170,top:200,bottom:-170,near:1,far:600});
    key.shadow.bias=-.001; this.scene.add(key);
    const fill=new THREE.DirectionalLight('#d8e9ff',2); fill.position.set(-200,110,-160); this.scene.add(fill);
    const floor=new THREE.Mesh(new THREE.PlaneGeometry(1600,1600),new THREE.MeshStandardMaterial({color:'#f5f7fa',roughness:1}));
    floor.rotation.x=-Math.PI/2; floor.position.y=-.7; floor.receiveShadow=true; this.scene.add(floor);
    const grid=new THREE.GridHelper(600,30,'#c9d5e0','#e0e6ed'); grid.material.transparent=true; grid.material.opacity=.6; this.scene.add(grid);
    this.root=new THREE.Group(); this.scene.add(this.root);
    this.labelLayer=document.createElement('div'); this.labelLayer.className='model-labels'; this.labelLayer.setAttribute('aria-hidden','true'); container.appendChild(this.labelLayer);
    this.raycaster=new THREE.Raycaster();
    this.renderer.domElement.addEventListener('pointerdown',e=>{this.down={x:e.clientX,y:e.clientY};});
    this.renderer.domElement.addEventListener('pointerup',e=>{
      if(!this.down||Math.hypot(e.clientX-this.down.x,e.clientY-this.down.y)>6)return;
      const rect=container.getBoundingClientRect(); this.raycaster.setFromCamera(new THREE.Vector2((e.clientX-rect.left)/rect.width*2-1,-(e.clientY-rect.top)/rect.height*2+1),this.camera);
      const hit=this.raycaster.intersectObjects(this.root.children,true).find(h=>h.object.userData.part&&h.object.visible&&(h.object.userData.part!=='shell'||this.mode==='outer'));
      if(hit)onSelect(hit.object.userData.part);
    });
    this.resizeObserver=new ResizeObserver(()=>this.resize()); this.resizeObserver.observe(container);
    this.build(); this.view('iso'); this.animate();
  }
  material(color,extra={}) {return new THREE.MeshStandardMaterial({color,roughness:.58,metalness:.12,...extra});}
  addMesh(group,geometry,material,id,pos=[0,0,0]){
    const mesh=new THREE.Mesh(geometry,material);mesh.position.set(...pos);mesh.castShadow=true;mesh.receiveShadow=true;mesh.userData.part=id;group.add(mesh);return mesh;
  }
  box(group,w,h,z,mat,id,pos){return this.addMesh(group,new THREE.BoxGeometry(w,h,z),mat,id,pos);}
  cylinder(group,r,h,mat,id,pos){return this.addMesh(group,new THREE.CylinderGeometry(r,r,h,32),mat,id,pos);}
  build(){
    this.root.traverse(o=>{o.geometry?.dispose();if(o.material){for(const m of Array.isArray(o.material)?o.material:[o.material])m.dispose();}});
    this.root.clear();this.labelLayer.replaceChildren();this.labels=[];
    const d=dimensions(this.diameter),r=d.radius,s=d.scale;
    this.root.position.y=r;
    const alloy=this.material('#b3c1ce',{metalness:.65,roughness:.32}), bronze=this.material('#b9a47b',{metalness:.55}), dark=this.material('#314452');
    const wheelMat=this.material('#345966'),rollerMat=this.material('#89a4ac'),pcb=this.material('#668b6e'),ballast=this.material('#606b79',{metalness:.7});
    const magnetMat=this.material('#d5a46f',{metalness:.6}), headMat=this.material('#e1d4bf',{roughness:.7});
    const group=id=>{const g=new THREE.Group();g.userData.part=id;this.root.add(g);return g;};
    this.groups={shell:group('shell'),head:group('head'),magnet:group('magnet'),drive:group('drive'),electronics:group('electronics'),keel:group('keel'),sensor:group('sensor')};
    this.shellMat=this.material('#dbe7ef',{transparent:true,opacity:.16,depthWrite:false,side:THREE.DoubleSide,roughness:.18,metalness:.2});
    this.shellMesh=this.addMesh(this.groups.shell,new THREE.SphereGeometry(r,72,48),this.shellMat,'shell');
    const seam=new THREE.Mesh(new THREE.TorusGeometry(r+.15,.45,8,100),this.material('#c1ced9',{transparent:true,opacity:.65}));seam.rotation.x=Math.PI/2;seam.userData.part='shell';this.groups.shell.add(seam);
    // Head: hemisphere, downward-facing support rollers and two-magnet coupling.
    const h=this.groups.head;h.position.y=r+3;
    this.addMesh(h,new THREE.SphereGeometry(30,48,24,0,Math.PI*2,0,Math.PI/2),headMat,'head');
    this.cylinder(h,30,2,alloy,'head',[0,0,0]);
    const face=this.addMesh(h,new THREE.SphereGeometry(19,40,24),this.material('#233541',{roughness:.24}),'head',[0,14,21]);face.scale.set(1,.72,.5);
    for(const x of [-7,7]){const eye=this.addMesh(h,new THREE.SphereGeometry(2.5,20,12),this.material('#b6ced8',{emissive:'#537485',emissiveIntensity:.45}),'head',[x,15,30]);eye.scale.set(1,1.3,.5);}
    this.addMesh(h,new THREE.SphereGeometry(2.8,20,12),dark,'head',[14,23,17]);
    for(let a=0;a<3;a++){const t=a*2*Math.PI/3;this.addMesh(h,new THREE.SphereGeometry(3,16,12),this.material('#eceff1'),'head',[Math.cos(t)*18,-1,Math.sin(t)*18]);}
    // Magnet/support assembly is an explicit conceptual addition, not confirmed CAD.
    const m=this.groups.magnet;
    for(const x of [-17,17]){
      this.cylinder(m,5,3.5,magnetMat,'magnet',[x,r-8,0]);
      this.cylinder(h,5,3,magnetMat,'head',[x,3,0]);
      const rail=this.box(m,3,r+12*s,4,alloy,'magnet',[x*.85,(r-8+d.platformY)/2,0]);
      rail.scale.y=(r-8-d.platformY)/(r+12*s);
    }
    this.box(m,46,3,15,alloy,'magnet',[0,r-11,0]);
    const drive=this.groups.drive;
    this.cylinder(drive,37*s,3,alloy,'drive',[0,d.platformY,0]);
    for(let i=0;i<4;i++){
      const a=i*Math.PI/2,radial=new THREE.Vector3(Math.cos(a),0,Math.sin(a));
      const wheel=new THREE.Group();wheel.userData.part='drive';
      const axis=new THREE.Vector3(-radial.z,0,radial.x);
      // Cylinder axis is tangential. The wheel contacts the inner sphere along its radial plane.
      wheel.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0),axis);
      wheel.position.set(radial.x*d.wheelOffset,d.wheelY,radial.z*d.wheelOffset);drive.add(wheel);
      this.cylinder(wheel,d.wheelRadius-2*s,9*s,wheelMat,'drive',[0,0,0]);
      this.cylinder(wheel,3*s,11*s,bronze,'drive',[0,0,0]);
      for(let j=0;j<10;j++){
        const t=j*Math.PI/5;
        const roller=this.addMesh(wheel,new THREE.CapsuleGeometry(2*s,5*s,4,8),rollerMat,'drive',[Math.cos(t)*(d.wheelRadius-2*s),0,Math.sin(t)*(d.wheelRadius-2*s)]);
        roller.quaternion.setFromUnitVectors(new THREE.Vector3(0,1,0),new THREE.Vector3(-Math.sin(t),0,Math.cos(t)));
      }
      const motor=this.box(drive,12*s,10*s,24*s,bronze,'drive',[radial.x*(d.wheelOffset-18*s),d.wheelY,radial.z*(d.wheelOffset-18*s)]);motor.rotation.y=a+Math.PI/2;
      const bracket=this.box(drive,20*s,3*s,12*s,alloy,'drive',[radial.x*35*s,d.platformY-3*s,radial.z*35*s]);bracket.rotation.y=-a;
    }
    const e=this.groups.electronics;
    this.box(e,40*s,2,27*s,pcb,'electronics',[0,d.platformY+5,0]);
    this.box(e,17,3,15,alloy,'electronics',[-6*s,d.platformY+8,0]);
    this.box(e,7,3,7,dark,'electronics',[12*s,d.platformY+8,4*s]);
    for(const x of [-9,9]){const cell=this.cylinder(e,8*s,40*s,this.material('#788699'),'electronics',[x*s,-40*s,0]);cell.rotation.x=Math.PI/2;}
    for(let x=-14;x<=14;x+=7)this.box(e,1,2,3,bronze,'electronics',[x*s,d.platformY+7,14*s]);
    const keel=this.groups.keel;
    this.box(keel,38*s,11*s,32*s,ballast,'keel',[0,d.keelY,0]);
    for(const x of [-13,13])this.cylinder(keel,2*s,1,this.material('#c5ced7'),'keel',[x*s,d.keelY+6*s,10*s]);
    const sensor=this.groups.sensor;
    const module=this.box(sensor,12,3,9,pcb,'sensor',[0,-37*s,39*s]);module.rotation.x=.65;
    this.box(sensor,5,4,3,dark,'sensor',[0,-38*s,42*s]);
    const points=[new THREE.Vector3(0,-39*s,43*s),new THREE.Vector3(0,-r-10,110*s)];
    const path=new THREE.Line(new THREE.BufferGeometry().setFromPoints(points),new THREE.LineDashedMaterial({color:'#bd814e',dashSize:3,gapSize:3}));path.computeLineDistances();sensor.add(path);
    const ring=new THREE.Mesh(new THREE.TorusGeometry(9,.5,8,32),this.material('#bd814e',{transparent:true,opacity:.6}));ring.rotation.x=Math.PI/2;ring.position.set(0,-r+.4,101*s);sensor.add(ring);
    const labelPositions={shell:[-r*.82,25,8],head:[35,r+25,5],magnet:[26,r-10,0],drive:[d.wheelOffset+7,d.wheelY,0],electronics:[-28,-37*s,16],keel:[-24,d.keelY-4,6],sensor:[15,-36*s,48*s]};
    for(const p of parts){const el=document.createElement('span');el.textContent=p.no+' '+p.name;el.className='model-label';this.labelLayer.appendChild(el);this.labels.push({el,id:p.id,position:new THREE.Vector3(...labelPositions[p.id])});}
    this.setMode(this.mode);this.setExplode(this.explode);this.select(this.selected||'head');
  }
  setMode(mode){
    this.mode=mode;
    this.shellMat.opacity=mode==='outer'?.94:mode==='section'?.2:.14;
    this.shellMat.depthWrite=mode==='outer';
    this.shellMesh.geometry.dispose();
    this.shellMesh.geometry=new THREE.SphereGeometry(this.diameter/2,72,48,mode==='section'?Math.PI/2:0,mode==='section'?Math.PI:Math.PI*2);
    this.setExplode(mode==='explode'?Math.max(65,this.explode):this.explode);
  }
  setExplode(value){
    this.explode=Number(value);const v=this.explode/100;
    if(!this.groups)return;
    this.groups.head.position.y=this.diameter/2+3+75*v;
    this.groups.magnet.position.y=28*v;this.groups.electronics.position.z=65*v;
    this.groups.keel.position.y=-26*v;this.groups.drive.position.x=-25*v;
    this.frame();
  }
  select(id){
    this.selected=id;
    // Material instances are shared within a part; use labels rather than recoloring shared geometry.
    for(const l of this.labels)l.el.classList.toggle('selected',l.id===id);
  }
  view(name){
    const pos={iso:[240,190,290],front:[0,100,390],side:[390,100,0],top:[0,470,.01]};
    this.controls.target.set(0,this.diameter/2+20,0);
    this.camera.position.set(...pos[name]);this.frame();
  }
  frame(){
    if(!this.groups)return;
    this.root.updateMatrixWorld(true);
    const box=new THREE.Box3().setFromObject(this.root),center=box.getCenter(new THREE.Vector3());
    const direction=this.camera.position.clone().sub(this.controls.target).normalize();
    if(direction.lengthSq()===0)direction.set(1,.5,1).normalize();
    const right=new THREE.Vector3().crossVectors(this.camera.up,direction).normalize();
    const up=new THREE.Vector3().crossVectors(direction,right).normalize();
    const tan=Math.tan(THREE.MathUtils.degToRad(this.camera.fov/2));
    let distance=0;
    for(const x of [box.min.x,box.max.x])for(const y of [box.min.y,box.max.y])for(const z of [box.min.z,box.max.z]){
      const p=new THREE.Vector3(x,y,z).sub(center),depth=p.dot(direction);
      distance=Math.max(distance,Math.abs(p.dot(right))/(tan*this.camera.aspect)+depth,Math.abs(p.dot(up))/tan+depth);
    }
    this.controls.target.copy(center);
    this.camera.position.copy(center).addScaledVector(direction,distance*1.28);
    this.controls.maxDistance=Math.max(900,distance*2);
    this.controls.update();
  }
  resize(){const w=this.container.clientWidth,h=this.container.clientHeight;if(w<1||h<1)return;this.camera.aspect=w/h;this.camera.updateProjectionMatrix();this.renderer.setSize(w,h);this.frame();}
  animate(){
    requestAnimationFrame(()=>this.animate());
    if(this.container.clientWidth===0)return;
    this.controls.autoRotate=this.spin;this.controls.autoRotateSpeed=.7;this.controls.update();
    this.root.updateMatrixWorld(true);
    for(const l of this.labels){
      const p=l.position.clone();if(l.id==='head')p.y+=75*this.explode/100;
      if(l.id==='magnet')p.y+=28*this.explode/100;
      if(l.id==='electronics')p.z+=65*this.explode/100;
      if(l.id==='drive')p.x-=25*this.explode/100;
      if(l.id==='keel')p.y-=26*this.explode/100;
      this.root.localToWorld(p);p.project(this.camera);
      l.el.style.display=this.labelsVisible&&p.z<1&&(this.mode!=='outer'||['head','shell'].includes(l.id))?'':'none';
      l.el.style.left=`${(p.x*.5+.5)*this.container.clientWidth}px`;l.el.style.top=`${(-p.y*.5+.5)*this.container.clientHeight}px`;
    }
    this.renderer.render(this.scene,this.camera);
  }
  snapshot(){this.renderer.render(this.scene,this.camera);return this.renderer.domElement.toDataURL('image/png');}
}
