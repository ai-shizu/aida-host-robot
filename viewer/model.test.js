import test from 'node:test';
import assert from 'node:assert/strict';
import { dimensions, stoppingDistance, accelerationTorque } from './model.js';
import { mechanicalDrawing, architectureDrawing } from './drawings.js';

test('inner wheel contact stays tangent throughout the source diameter range', () => {
  for(let diameter=120;diameter<=150;diameter++){
    const d=dimensions(diameter);
    assert.ok(Math.abs(Math.hypot(d.wheelOffset,d.wheelY)+d.wheelRadius-d.innerRadius)<1e-10);
    assert.ok(mechanicalDrawing(diameter).includes(`r="${d.wheelRadius*1.5}"`));
    assert.equal(d.totalHeight,diameter+33);
    assert.ok(Math.abs(d.keelY)+5.5*d.scale<d.innerRadius);
  }
});
test('rejects model dimensions outside the documented concept range', () => {
  for(const value of [119,151,NaN,Infinity,'140'])assert.throws(()=>dimensions(value),RangeError);
});
test('stopping distance includes latency travel, braking travel and margin', () => {
  assert.ok(Math.abs(stoppingDistance(.3,.1,.5,.03)-.15)<1e-12);
  assert.ok(stoppingDistance(.4,.1,.5,.03)>stoppingDistance(.3,.1,.5,.03));
  assert.ok(stoppingDistance(.3,.2,.5,.03)>stoppingDistance(.3,.1,.5,.03));
  assert.ok(stoppingDistance(.3,.1,.25,.03)>stoppingDistance(.3,.1,.5,.03));
  assert.equal(stoppingDistance(0,.1,.5,.03),.03);
  for(const args of [[.3,.1,0,.03],[-1,0,1,0],[1,-1,1,0],[1,0,1,-1],[NaN,0,1,0]])assert.throws(()=>stoppingDistance(...args),RangeError);
});
test('torque estimate includes both thin-shell rotation and translation', () => {
  assert.ok(Math.abs(accelerationTorque()-.028)<1e-12);
});
test('dimension sheet derives total height and diameter from the selected assembly', () => {
  for(const diameter of [120,137,140,150]){
    const svg=mechanicalDrawing(diameter);
    assert.ok(svg.includes(`φ${diameter}（検討値）`));
    assert.ok(svg.includes(`H ${diameter+33}`));
    assert.ok(svg.includes('製作用図面ではありません'));
    assert.ok(!svg.includes('NaN'));
  }
});
test('architecture keeps a server-independent safety stop and labels uncertain interfaces', () => {
  const svg=architectureDrawing();
  assert.ok(svg.includes('サーバー応答を待たない'));
  assert.ok(svg.includes('無線方式未確定'));
  assert.ok(svg.includes('通信タイムアウト'));
});
