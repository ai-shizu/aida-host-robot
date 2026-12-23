import test from 'node:test';
import assert from 'node:assert/strict';
import { allPartMetadata, cadToScenePoint, cadToSceneSize, explodeVector, magnetPositions, referenceParts, stlParts, validationFacts } from './head-model.js';

test('CAD Z-up coordinates convert to the viewer Y-up frame', () => {
  assert.deepEqual(cadToScenePoint([1, 2, 3]), [1, 3, -2]);
  assert.deepEqual(cadToSceneSize([10, 20, 30]), [10, 30, 20]);
});

test('production head viewer part metadata is complete and unique', () => {
  const parts = allPartMetadata();
  assert.equal(stlParts.length, 4);
  assert.equal(referenceParts.length, 7);
  assert.equal(new Set(parts.map(part => part.id)).size, parts.length);
  for (const part of parts) {
    assert.equal(part.explode.length, 3);
    assert.equal(part.labelPoint.length, 3);
    assert.ok(part.name && part.spec && part.body && part.color);
    assert.ok(part.explode.every(Number.isFinite));
  }
});

test('explode vectors scale linearly and clamp the control range', () => {
  const part = stlParts.find(item => item.id === 'shellFront');
  assert.deepEqual(explodeVector(part, 50), [-24, 4, 9]);
  assert.deepEqual(explodeVector(part, 0), [0, 0, 0]);
  assert.deepEqual(explodeVector(part, 150), part.explode);
  assert.deepEqual(explodeVector(part, -10), [0, 0, 0]);
});

test('production envelope data matches the LCD-less head design decisions', () => {
  const xiao = referenceParts.find(part => part.id === 'xiao');
  const battery = referenceParts.find(part => part.id === 'battery');
  assert.deepEqual(xiao.cadSize, [22.5, 19.0, 8.8]);
  assert.deepEqual(battery.cadSize, [38.0, 21.0, 6.2]);
  assert.equal(magnetPositions.length, 2);
  assert.equal(magnetPositions[1].cadCenter[0] - magnetPositions[0].cadCenter[0], 16.5);
});

test('smooth-shell viewer has no fixed-eye remnant', () => {
  const parts = allPartMetadata();
  assert.equal(parts.some(part => part.id.toLowerCase().includes('eye')), false);
  const facts = Object.fromEntries(validationFacts);
  assert.equal(facts['印刷STL'], '7/7 watertight');
  assert.equal(facts['頭部総重量'], '推定46.16 g');
  const front = stlParts.find(part => part.id === 'shellFront');
  assert.match(front.spec, /4\.97 g/);
  assert.match(front.body, /開口も挿入部もない連続面/);
});
