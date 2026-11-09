import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { modelFor } from '../js/analysis.js';
import { leisureState, simulationFrame, entryForModel } from '../js/motion.js';
import { layoutFor, housePoint, windowEntry, roofEntry } from '../js/geometry.js';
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
test('three characters probe separate doors, window and roof', () => {
  const a = simulationFrame(modelFor(auto,'write'), .655).actors;
  assert.equal(a[0].y,housePoint({x:0,y:1400},layout).y); assert.equal(a[1].y,housePoint(windowEntry,layout).y); assert.equal(a[2].y,housePoint(roofEntry,layout).y);
  assert.ok(a.every(x=>x.red)); assert.ok(a[0].x<a[1].x);
});
test('each explicitly confirmed credential channel can lead the others inside', () => {
  for (const [id,winner] of [['run_release_automation',0],['read_repo_secrets',1],['run_credentialed_workflow',2]]) {
    const m = {...modelFor(auto,'write'), selected:{id,status:'yes'}};
    assert.equal(entryForModel(m),winner);
    const a = simulationFrame(m,.80); assert.equal(a.winner,winner);
    assert.equal([a.openDoor,a.openWindow,a.openRoof].filter(Boolean).length,1);
    const final = simulationFrame(m,1); assert.ok(final.inside);
    assert.ok(final.actors.every(x=>x.opacity===1 && x.y===housePoint({x:0,y:1088},layout).y));
  }
});
test('door, window and roof attempts have distinct cels and stop at a blocked result', () => {
  const model = modelFor(manual,'write');
  const f = simulationFrame(model,.655);
  assert.deepEqual(f.actors.map(a=>a.pose),['push','push','probe']);
  assert.deepEqual(f.attempts,[true,true,true]);
  assert.equal(simulationFrame(model,.37).actors[1].pose,'climb');
  assert.deepEqual(simulationFrame(model,1).attempts,[false,false,false]);
});
test('responsive layouts keep targets attached to house geometry and idle seats beside it', () => {
  for(const width of [390,1280]) {
    const l=layoutFor(width), start=leisureState(0,false,l), m=modelFor(manual,'write');
    const f=simulationFrame(m,.7,start,l);
    assert.deepEqual({x:f.actors[1].x,y:f.actors[1].y},housePoint(windowEntry,l));
    assert.deepEqual({x:f.actors[2].x,y:f.actors[2].y},housePoint(roofEntry,l));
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
  const f=simulationFrame(m,1); assert.ok(f.actors.every(x=>!x.red)); assert.equal(f.winner,null);
});
test('all routes have finite positions and valid opacity through the complete transition', () => {
  for(const m of [modelFor(auto,'write'),modelFor(manual,'maintain'),modelFor(auto,'read')])
    for(let p=0;p<1.001;p+=.002) for(const a of simulationFrame(m,p,leisureState(1.2)).actors){assert.ok(Number.isFinite(a.x)&&Number.isFinite(a.y));assert.ok(a.opacity>=0&&a.opacity<=1);}
});
