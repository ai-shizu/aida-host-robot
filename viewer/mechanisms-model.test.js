import test from 'node:test';
import assert from 'node:assert/strict';
import { mechanisms, getMechanism, differentialWheelCenters, triOmniLayout, xOmniLayout, motionOptions, mechanismPose, wheelAngles } from './mechanisms-model.js';

test('all ten selectable ideas resolve to a complete mechanism description', () => {
  assert.equal(mechanisms.length, 10);
  assert.equal(new Set(mechanisms.map(item => item.id)).size, 10);
  for (const item of mechanisms) {
    assert.equal(getMechanism(item.id), item);
    for (const field of ['title', 'lead', 'action', 'benefit', 'limit', 'spec', 'focus']) assert.ok(item[field]);
  }
  assert.throws(() => getMechanism('missing'), RangeError);
});

test('X45 matches the resimulation diagonals and rotates driving lines 45 degrees in plan', () => {
  const layout = xOmniLayout();
  assert.equal(layout.length, 4);
  const offset = 52.64 / Math.sqrt(2);
  const expectedCenters = [[-offset, -offset], [offset, offset], [-offset, offset], [offset, -offset]];
  layout.forEach(({ center, radial, drive, angle }, i) => {
    assert.ok(Math.abs(center[0] - expectedCenters[i][0]) < 1e-10);
    assert.ok(Math.abs(center[2] - expectedCenters[i][1]) < 1e-10);
    assert.equal(drive[1], 0);
    assert.ok(Math.abs(Math.abs(radial[0] * drive[0] + radial[2] * drive[2]) - Math.SQRT1_2) < 1e-12);
    assert.ok(Math.abs(drive[0] - Math.sin(angle)) < 1e-12);
    assert.ok(Math.abs(drive[2] - Math.cos(angle)) < 1e-12);
  });
});

test('X45 wheel animation cancels projected planar carrier motion for translation and yaw', () => {
  const layout = xOmniLayout();
  for (const motion of ['forward', 'lateral', 'turn']) {
    const angles = wheelAngles('x45', motion, Math.PI / 2);
    assert.ok(angles.some(angle => Math.abs(angle) > 0.1));
    layout.forEach(({ center, drive }, i) => {
      const velocity = motion === 'forward' ? [0, 28] : motion === 'lateral' ? [28, 0] : [0.6 * center[2], -0.6 * center[0]];
      const projected = velocity[0] * drive[0] + velocity[1] * drive[2];
      assert.ok(Math.abs(projected - angles[i] * 19.05) < 1e-10);
    });
  }
  assert.deepEqual(wheelAngles('x45', 'mechanism', 1), [0, 0, 0, 0]);
  assert.deepEqual(motionOptions('x45').map(option => option.value), ['mechanism', 'forward', 'lateral', 'turn']);
});

test('three tilted omni wheels touch the inner shell with tangent axles at 120 degrees', () => {
  const layout = triOmniLayout();
  for (const { center, normal, axle } of layout) {
    const dot = normal.reduce((sum, n, i) => sum + n * axle[i], 0);
    assert.ok(Math.abs(dot) < 1e-12);
    assert.ok(Math.abs(Math.hypot(...axle) - 1) < 1e-12);
    assert.equal(axle[1], Math.SQRT1_2);
    assert.ok(Math.abs(Math.hypot(...center) + 16 - 72.5) < 1e-10);
  }
  const radialCosine = layout[0].normal[0] * layout[1].normal[0] + layout[0].normal[2] * layout[1].normal[2];
  assert.ok(Math.abs(radialCosine / 0.5 + 0.5) < 1e-12);
  const forward = wheelAngles('tri', 'forward', Math.PI / 2);
  assert.ok(Math.abs(forward[0]) < 1e-12);
  assert.ok(Math.abs(forward[1] + forward[2]) < 1e-12);
  const lateral = wheelAngles('tri', 'lateral', Math.PI / 2);
  assert.ok(lateral[0] < 0 && lateral[1] > 0 && lateral[2] > 0);
  const yaw = wheelAngles('tri', 'turn', Math.PI / 2);
  assert.ok(yaw.every(angle => angle === yaw[0] && angle < 0));
  assert.ok(motionOptions('tri').some(option => option.value === 'lateral'));
  assert.ok(!motionOptions('liquid').some(option => option.value === 'lateral'));
});

test('tilted-wheel speeds match shell contact motion and cancel carrier yaw', () => {
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const dot = (a, b) => a.reduce((sum, value, i) => sum + value * b[i], 0);
  for (const [motion, shellOmega, carrierOmega] of [
    ['forward', [28 / 75, 0, 0], [0, 0, 0]],
    ['lateral', [0, 0, -28 / 75], [0, 0, 0]],
    ['turn', [0, 0, 0], [0, 0.6, 0]],
  ]) {
    const angles = wheelAngles('tri', motion, Math.PI / 2);
    triOmniLayout().forEach(({ normal, axle }, i) => {
      const tangent = cross(axle, normal);
      const shell = cross(shellOmega, normal).map(value => value * 72.5);
      const carrier = cross(carrierOmega, normal).map(value => value * 72.5);
      assert.ok(Math.abs(16 * angles[i] - dot(shell.map((value, j) => value - carrier[j]), tangent)) < 1e-10);
    });
  }
});

test('liquid transfer conserves water and reverses the water-only center of mass', () => {
  for (let phase = 0; phase < Math.PI * 2; phase += 0.1) {
    const front = mechanismPose('liquid', phase).liquidFront * 12;
    const rear = 12 - front;
    assert.ok(front >= 1.8 - 1e-10 && front <= 10.2 + 1e-10);
    assert.ok(rear >= 1.8 - 1e-10 && rear <= 10.2 + 1e-10);
    assert.equal(front + rear, 12);
    const center = mechanismPose('liquid', phase).liquidCG;
    const expectedY = (front * (-12 + front) + rear * (-12 + rear)) / 12;
    assert.ok(Math.abs(center.y - expectedY) < 1e-10);
    assert.ok(Math.abs(center.z - (front * 34 - rear * 34) / 12) < 1e-10);
  }
  assert.ok(mechanismPose('liquid', Math.PI / 2).liquidFront > 0.5);
  assert.ok(mechanismPose('liquid', Math.PI * 1.5).liquidFront < 0.5);
  assert.equal(mechanismPose('liquid', 0).liquidCG.y, -6);
  assert.ok(mechanismPose('liquid', Math.PI / 2).liquidCG.y > -6);
});

test('baseline wheel positions match the production CAD contact geometry', () => {
  const [left, right] = differentialWheelCenters();
  assert.equal(right.z - left.z, 50);
  assert.equal(right.x - left.x, 13);
  assert.ok(Math.abs(left.y - -51.742158217759794) < 1e-9);
  assert.equal(left.y, right.y);
});

test('motion demonstrates only the selected addition and keeps its stated travel limits', () => {
  for (const item of mechanisms) {
    for (const phase of [0, Math.PI / 2, Math.PI, Math.PI * 1.5, 2 * Math.PI]) {
      const pose = mechanismPose(item.id, phase);
      assert.ok(Math.abs(pose.battery) <= 10);
      assert.ok(Math.abs(pose.headYaw) <= Math.PI / 3);
      assert.ok(Math.abs(pose.gimbal) <= Math.PI / 5);
      if (item.id !== 'battery') assert.equal(pose.battery, 0);
      if (item.id !== 'turntable') assert.equal(pose.headYaw, 0);
      if (item.id !== 'gyro') assert.equal(pose.gimbal, 0);
    }
  }
  assert.equal(mechanismPose('battery', Math.PI / 2).battery, 10);
  assert.equal(mechanismPose('turntable', Math.PI / 2).headYaw, Math.PI / 3);
});

test('forward motion drives opposing cross wheels consistently in world space', () => {
  const angles = wheelAngles('cross', 'forward', Math.PI / 2);
  assert.equal(angles[0] * 19.05, 28);
  assert.equal(-angles[2] * 19.05, 28);
  assert.equal(angles[1], 0);
  assert.equal(angles[3], 0);
  assert.deepEqual(wheelAngles('cross', 'mechanism', 1), [0, 0, 0, 0]);
  const forward = wheelAngles('differential', 'forward', 1);
  assert.equal(forward[0], forward[1]);
  const turn = wheelAngles('differential', 'turn', 1);
  assert.equal(turn[0], -turn[1]);
});
