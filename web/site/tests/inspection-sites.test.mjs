import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { inspectionSites,housePoint,layoutFor } from '../js/geometry.js';
import { entryPropsMarkup } from '../js/props.js';
import { leisureState,simulationFrame } from '../js/motion.js';
import { modelFor } from '../js/analysis.js';
const auto=JSON.parse(readFileSync(new URL('../mock/demo-autorelease.json',import.meta.url)));
const manual=JSON.parse(readFileSync(new URL('../mock/demo-manual-release.json',import.meta.url)));
test('GPT and Gemini each make contact with three different locations, on both layouts',()=>{
  for(const width of [390,1280]){
    const layout=layoutFor(width),start=leisureState(0,false,layout),seen=[new Set(),new Set(),new Set()];
    for(let p=.14;p<.66;p+=.001){
      const f=simulationFrame(modelFor(auto,'write'),p,start,layout);
      for(const i of [1,2])if(f.attempts[i]){
        const id=f.locations[i],site=inspectionSites[id],target=housePoint(site.point,layout);
        seen[i].add(id);assert.equal(site.actor,i);
        assert.ok(Math.abs(f.actors[i].x-target.x)<1e-8);assert.ok(Math.abs(f.actors[i].y-target.y)<1e-8);
      }
    }
    assert.deepEqual([...seen[1]],['left-window','side-hatch','right-window']);
    assert.deepEqual([...seen[2]],['chimney','skylight','roof-hatch']);
  }
});
test('each location has one matching SVG panel and ladders have separate anchors',()=>{
  const svg=entryPropsMarkup(),ids=[...svg.matchAll(/data-entry-id="([^"]+)"/g)].map(m=>m[1]);
  assert.equal(new Set(ids).size,6);assert.deepEqual([...ids].sort(),Object.keys(inspectionSites).sort());
  assert.equal((svg.match(/data-entry-panel/g)||[]).length,6);
  for(const id of ['left-ladder','ladder','roof-ladder'])assert.equal((svg.match(new RegExp(`data-prop="${id}"`,'g'))||[]).length,1);
});
test('new locations do not create a successful entry for blocked, gated or unknown data',()=>{
  const models=[modelFor(manual,'write'),modelFor(auto,'write',true),modelFor(auto,'read')];
  for(const model of models)for(let p=0;p<1.001;p+=.005){
    const f=simulationFrame(model,p);assert.deepEqual(f.openSites,[]);
    assert.ok(!f.inside&&!f.openDoor&&!f.openWindow&&!f.openRoof);
  }
});
test('additional visits preserve continuous positions across every waypoint',()=>{
  const stops=[.06,.14,.22,.235,.26,.28,.295,.30,.33,.35,.38,.395,.40,.415,.44,.48,.575,.58,.595,.615,.625,.66];
  for(const width of [390,1280]){
    const layout=layoutFor(width),start=leisureState(0,false,layout),model=modelFor(auto,'write');
    for(const t of stops){
      const a=simulationFrame(model,t-1e-7,start,layout),b=simulationFrame(model,t+1e-7,start,layout);
      for(const i of [1,2])assert.ok(Math.hypot(a.actors[i].x-b.actors[i].x,a.actors[i].y-b.actors[i].y)<.02,`${width}: actor ${i} jumps at ${t}`);
    }
  }
});
