import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { modelFor } from '../js/analysis.js';
import { narrationSteps } from '../js/narration.js';
import { buildTimeline, progressAt, STEP_GAP_MS } from '../js/timeline.js';
import { simulationFrame, choreography, TIMING } from '../js/motion.js';
const auto=JSON.parse(readFileSync(new URL('../mock/demo-autorelease.json',import.meta.url)));
const manual=JSON.parse(readFileSync(new URL('../mock/demo-manual-release.json',import.meta.url)));
const all=[];for(const d of [auto,manual])for(const r of ['read','triage','write','maintain'])for(const w of [false,true])all.push([d,modelFor(d,r,w)]);
const plan=(d,m)=>{const steps=narrationSteps(m,d);return{steps,tl:buildTimeline(steps,choreography(m).total)};};
test('lines come about 1.4 to 1.5 seconds apart, and the last one stays at least a second before the result',()=>{
  assert.ok(STEP_GAP_MS>=1400&&STEP_GAP_MS<=1500);
  for(const [d,m] of all){
    const {steps,tl}=plan(d,m);
    assert.equal(tl.times.length,steps.length);
    for(let i=1;i<tl.times.length;i++){
      const gap=tl.times[i]-tl.times[i-1];
      // The first visit also covers leaving the seesaw and crossing the courtyard.
      if(i===1)assert.ok(gap>=1400&&gap<=2200,`${m.role}: first line after ${gap} ms`);
      else assert.ok(gap>=1400&&gap<=1500,`${m.role}: line ${i} after ${gap} ms`);
    }
    assert.ok(tl.total-tl.times.at(-1)>=1000,`${m.role}: last line before the result`);
  }
});
test('each line is released at its visit time, and progress only moves forward at an even rate',()=>{
  for(const [d,m] of all){
    const {steps,tl}=plan(d,m);
    steps.forEach((s,i)=>assert.ok(Math.abs(progressAt(tl,tl.times[i])-s.p)<1e-9,`${m.role} step ${i}`));
    let last=0;for(let t=0;t<=tl.total+50;t+=10){const p=progressAt(tl,t);assert.ok(p>=last-1e-12);last=p;}
    assert.equal(progressAt(tl,tl.total),1);
    assert.ok(Math.abs(progressAt(tl,tl.total/2)-.5)<1e-12);
  }
});
test('Write on demo-autorelease takes 16 to 18 seconds from the click to the result, and the route opens',()=>{
  const m=modelFor(auto,'write'),{tl}=plan(auto,m);
  assert.ok(tl.total>=16000&&tl.total<=18000,`${tl.total} ms`);
  assert.ok(simulationFrame(m,progressAt(tl,tl.total)).inside);
  assert.ok(TIMING.contact<TIMING.gap);
});
