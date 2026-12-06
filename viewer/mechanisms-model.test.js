import test from 'node:test';
import assert from 'node:assert/strict';
import { mechanisms, getMechanism, differentialWheelCenters, mechanismPose, wheelAngles } from './mechanisms-model.js';

test('all seven selectable ideas resolve to a complete mechanism description', () => {
  assert.equal(mechanisms.length, 7);
  assert.equal(new Set(mechanisms.map(item => item.id)).size, 7);
  for (const item of mechanisms) {
    assert.equal(getMechanism(item.id), item);
    for (const field of ['title', 'lead', 'action', 'benefit', 'limit', 'spec', 'focus']) assert.ok(item[field]);
  }
  assert.throws(() => getMechanism('missing'), RangeError);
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
