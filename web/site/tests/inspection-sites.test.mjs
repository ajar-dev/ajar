// Who checks what, and where. The visits are spread across the three characters, each
// contact happens exactly at the place's anchor, and the plan never jumps or rushes.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { inspectionSites,housePoint,layoutFor,doorCenters } from '../js/geometry.js';
import { entryPropsMarkup } from '../js/props.js';
import { leisureState,simulationFrame,choreography,canReach,TIMING } from '../js/motion.js';
import { modelFor } from '../js/analysis.js';
const auto=JSON.parse(readFileSync(new URL('../mock/demo-autorelease.json',import.meta.url)));
const manual=JSON.parse(readFileSync(new URL('../mock/demo-manual-release.json',import.meta.url)));
const all=[];for(const d of [auto,manual])for(const r of ['read','triage','write','maintain'])for(const w of [false,true])all.push(modelFor(d,r,w));
const kind=key=>key.startsWith('door-')?'door':key.endsWith('window')?'window':key==='chimney'?'chimney':key==='side-hatch'?'hatch':'roof';
const target=(key,layout)=>housePoint(key.startsWith('door-')?{x:doorCenters[Number(key.slice(5))],y:1400}:inspectionSites[key].point,layout);

test('Write on demo-autorelease: no character takes more than half of the visits',()=>{
  const visits=choreography(modelFor(auto,'write')).visits,counts=[0,1,2].map(i=>visits.filter(v=>v.actor===i).length);
  assert.equal(visits.length,10);
  for(const c of counts)assert.ok(c<=visits.length/2,`${counts}`);
});
test('every character checks different kinds of places, and the doors are shared',()=>{
  for(const m of all){
    const visits=choreography(m).visits;if(!visits.length)continue;
    for(const i of [0,1,2]){
      const mine=visits.filter(v=>v.actor===i);
      assert.ok(mine.length<=Math.ceil(visits.length/2),`${m.role}: ${i} has ${mine.length}`);
      assert.ok(new Set(mine.map(v=>kind(v.key))).size>=2,`${m.role}: character ${i} visits one kind of place`);
    }
    assert.ok(new Set(visits.filter(v=>v.site==='doors').map(v=>v.actor)).size>=2,`${m.role}: one character has all the doors`);
    for(const v of visits)assert.ok(canReach(v.actor,v.key),`${m.role}: ${v.actor} cannot reach ${v.key}`);
  }
});
test('the plan is the same every time for the same data, and changes with the role',()=>{
  const sig=m=>choreography(m).visits.map(v=>`${v.key}:${v.actor}`).join(',');
  for(const d of [auto,manual])for(const r of ['read','triage','write','maintain'])for(const w of [false,true])
    assert.equal(sig(modelFor(d,r,w)),sig(modelFor(JSON.parse(JSON.stringify(d)),r,w)));
  assert.notEqual(sig(modelFor(auto,'write')),sig(modelFor(auto,'maintain')));
});
test('contacts happen exactly at each place, on both layouts',()=>{
  for(const width of [390,1280]){
    const layout=layoutFor(width),start=leisureState(0,false,layout),m=modelFor(auto,'write'),plan=choreography(m);
    for(const v of plan.visits){
      const f=simulationFrame(m,(v.at+1)/plan.total,start,layout),a=f.actors[v.actor],t=target(v.key,layout);
      assert.equal(f.touch[v.actor],v.key);
      assert.ok(Math.abs(a.x-t.x)<1e-6,`${width}: ${v.key} x`);
      if(a.pose!=='handle')assert.ok(Math.abs(a.y-t.y)<1e-6,`${width}: ${v.key} y`);
    }
  }
});
test('each place has one matching SVG panel, and there is a ladder for each window and each side of the roof',()=>{
  const svg=entryPropsMarkup(),ids=[...svg.matchAll(/data-entry-id="([^"]+)"/g)].map(m=>m[1]);
  assert.equal(new Set(ids).size,6);assert.deepEqual([...ids].sort(),Object.keys(inspectionSites).sort());
  assert.equal((svg.match(/data-entry-panel/g)||[]).length,6);
  assert.equal((svg.match(/class="unknown-mark"/g)||[]).length,6);
  for(const id of ['left-ladder','right-ladder','left-roof-ladder','right-roof-ladder'])assert.equal((svg.match(new RegExp(`data-prop="${id}"`,'g'))||[]).length,1);
});
test('blocked, gated and unknown data never open a way in',()=>{
  for(const model of [modelFor(manual,'write'),modelFor(auto,'write',true),modelFor(auto,'read')])for(let p=0;p<1.001;p+=.005){
    const f=simulationFrame(model,p);assert.deepEqual(f.openSites,[]);
    assert.ok(!f.inside&&!f.openDoor&&!f.openWindow&&!f.openRoof);
  }
});
test('positions never jump, and nobody rushes: top speed stays calm on both layouts',()=>{
  for(const width of [390,1280]){
    const layout=layoutFor(width),start=leisureState(0,false,layout);
    for(const m of all){
      const plan=choreography(m);let prev=null,top=0;
      for(let t=0;t<=plan.total;t+=10){
        const f=simulationFrame(m,t/plan.total,start,layout);
        if(prev)f.actors.forEach((a,i)=>{
          if(a.opacity<1||prev[i].opacity<1)return; // fading through a way in, or appearing inside
          const v=Math.hypot(a.x-prev[i].x,a.y-prev[i].y)/10/layout.house.scale;
          if(a.pose!=='handle'&&prev[i].pose!=='handle'&&a.pose!=='enter')top=Math.max(top,v);
          assert.ok(v<2,`${width} ${m.role}: actor ${i} jumps at ${t} ms`);
        });
        prev=f.actors;
      }
      assert.ok(top<.75,`${width} ${m.role}${m.whatIf?' what-if':''}: top speed ${top.toFixed(2)} grid units/ms`);
    }
  }
  assert.ok(TIMING.walk<=.32&&TIMING.fly<=.4);
});
