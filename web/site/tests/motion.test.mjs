import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { modelFor } from '../js/analysis.js';
import { leisureState, simulationFrame, choreography } from '../js/motion.js';
import { layoutFor, housePoint } from '../js/geometry.js';
const layout = layoutFor(1280);
const auto = JSON.parse(readFileSync(new URL('../mock/demo-autorelease.json', import.meta.url)));
const manual = JSON.parse(readFileSync(new URL('../mock/demo-manual-release.json', import.meta.url)));
test('seated characters remain attached to opposite seats; Gemini stays above', () => {
  for (let t = 0; t < 10; t += .1) {
    const {angle, actors:a} = leisureState(t);
    assert.ok(Math.abs(a[0].y - 24 + a[1].y - 12 - layout.playground.y*2) < 1e-8);
    assert.ok(a[0].x < a[2].x && a[1].x > a[2].x);
    assert.ok(a[2].y < Math.min(a[0].y,a[1].y)-80);
    assert.ok(Math.abs(angle)<=8); assert.ok(['sit','laugh','wave','look','sit-blink'].includes(a[0].pose));
  }
});
test('reduced motion keeps the playground static', () => assert.deepEqual(leisureState(0,true),leisureState(1000,true)));
test('during the checks the three characters work at different places at the same time', () => {
  const m = modelFor(auto,'write'), plan = choreography(m);
  for (const v of plan.visits) {
    const f = simulationFrame(m, (v.at + 1) / plan.total);
    const others = f.locations.filter((loc, i) => i !== v.actor && loc);
    assert.ok(!others.includes(v.key) || v.site === 'doors', `${v.key} is crowded`);
    assert.ok(f.actors.every(x => x.red));
  }
  assert.equal(simulationFrame(m, (plan.visits[0].at - 1) / plan.total).stage, 'leaving-play');
});
test('a blocked result stops everyone where they are, with no way in', () => {
  const model = modelFor(manual,'write'), plan = choreography(model);
  const f = simulationFrame(model, 1);
  assert.deepEqual(f.attempts, [false,false,false]);
  assert.ok(f.actors.every(a => a.pose === 'blocked'));
  assert.equal(f.stage, 'blocked'); assert.deepEqual(plan.paths, []);
  assert.ok(simulationFrame(model, (plan.vaultAt - 1) / plan.total).actors.every(a => a.pose !== 'blocked'));
});
test('responsive layouts keep idle seats beside the house', () => {
  for(const width of [390,1280]) {
    const l=layoutFor(width);
    assert.ok(l.playground.x < housePoint({x:890,y:1400},l).x + 100);
    assert.ok(l.playground.floor < 1450);
  }
});
test('blocked, approval and unknown results never open any entry or reach the vault', () => {
  for (const m of [modelFor(manual,'write'),modelFor(auto,'write',true),modelFor(auto,'read')]) {
    assert.notEqual(m.outcome,'reachable');
    for(let p=0;p<=1.001;p+=.01){const f=simulationFrame(m,p);assert.ok(!f.inside&&!f.openDoor&&!f.openWindow&&!f.openRoof);}
  }
});
test('unavailable roles retain the playground without angry faces', () => {
  const m={...modelFor(auto,'write'),outcome:'unavailable'};
  const f=simulationFrame(m,1); assert.ok(f.actors.every(x=>!x.red)); assert.deepEqual(f.paths,[]);
});
test('all routes have finite positions and valid opacity through the complete transition', () => {
  for(const m of [modelFor(auto,'write'),modelFor(manual,'maintain'),modelFor(auto,'read')])
    for(let p=0;p<1.001;p+=.002) for(const a of simulationFrame(m,p,leisureState(1.2)).actors){assert.ok(Number.isFinite(a.x)&&Number.isFinite(a.y));assert.ok(a.opacity>=0&&a.opacity<=1);}
});
