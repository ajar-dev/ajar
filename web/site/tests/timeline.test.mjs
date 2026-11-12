import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { modelFor } from '../js/analysis.js';
import { narrationSteps } from '../js/narration.js';
import { buildTimeline, progressAt, STEP_GAP_MS } from '../js/timeline.js';
import { simulationFrame } from '../js/motion.js';
const auto=JSON.parse(readFileSync(new URL('../mock/demo-autorelease.json',import.meta.url)));
const manual=JSON.parse(readFileSync(new URL('../mock/demo-manual-release.json',import.meta.url)));
const all=[];for(const d of [auto,manual])for(const r of ['read','triage','write','maintain'])for(const w of [false,true])all.push([d,modelFor(d,r,w)]);
const plan=(d,m)=>{const steps=narrationSteps(m,d);return{steps,tl:buildTimeline(steps,m.outcome)};};
test('every narration line stays at least one second before the next, including the result',()=>{
  assert.ok(STEP_GAP_MS>=1000);
  for(const [d,m] of all){
    const {steps,tl}=plan(d,m);
    assert.equal(tl.times.length,steps.length);
    for(let i=1;i<tl.times.length;i++)assert.ok(tl.times[i]-tl.times[i-1]>=1000,`${m.role}: line ${i}`);
    assert.ok(tl.total-tl.times.at(-1)>=1000,`${m.role}: last line before the result`);
  }
});
test('each line appears when its character reaches the spot, and progress only moves forward',()=>{
  for(const [d,m] of all){
    const {steps,tl}=plan(d,m);
    steps.forEach((s,i)=>assert.ok(Math.abs(progressAt(tl,tl.times[i])-s.p)<1e-9,`${m.role} step ${i}`));
    let last=0;for(let t=0;t<=tl.total+50;t+=10){const p=progressAt(tl,t);assert.ok(p>=last-1e-12);last=p;}
    assert.equal(progressAt(tl,tl.total),m.outcome==='reachable'?1:.78);
  }
});
test('Write on demo-autorelease ends well under the old 24 seconds, and the route still opens',()=>{
  const m=modelFor(auto,'write'),{tl}=plan(auto,m);
  assert.ok(tl.total<=13000,`${tl.total} ms`);
  assert.ok(simulationFrame(m,progressAt(tl,tl.total)).inside);
});
