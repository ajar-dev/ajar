import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { modelFor } from '../js/analysis.js';
import { leisureState,simulationFrame,resultFrame } from '../js/motion.js';
import { layoutFor,housePoint,sceneBounds,inspectionSites } from '../js/geometry.js';
import { placeWorld } from '../js/stage-fit.js';
const auto=JSON.parse(readFileSync(new URL('../mock/demo-autorelease.json',import.meta.url)));
const manual=JSON.parse(readFileSync(new URL('../mock/demo-manual-release.json',import.meta.url)));
// Sprite cel around the foot pivot, plus the name tag under it.
const box=a=>({x0:a.x-70,x1:a.x+70,y0:a.y-115,y1:a.y+55});
const inside=(b,r)=>b.x0>=r.x&&b.x1<=r.x+r.w&&b.y0>=r.y&&b.y1<=r.y+r.h;
test('every character position, the house and the seesaw stay inside the protected scene box',()=>{
  const models=[];for(const d of [auto,manual])for(const r of ['read','triage','write','maintain'])for(const w of [false,true])models.push(modelFor(d,r,w));
  // Every combination of open ways in, so each ending route is sampled.
  const ways=['run_release_automation','read_repo_secrets','run_credentialed_workflow'];
  for(let mask=1;mask<8;mask++)for(const role of ['write','maintain']){
    const j=JSON.parse(JSON.stringify(auto));
    for(const c of j.roles[role].capabilities)if(ways.includes(c.id))c.status=mask&(1<<ways.indexOf(c.id))?'yes':'no';
    models.push(modelFor(j,role));
  }
  for(const width of [390,1280]){
    const l=layoutFor(width),b=sceneBounds(l);
    for(let t=0;t<30;t+=.1)for(const a of leisureState(t,false,l).actors)assert.ok(inside(box(a),b),`${width}: idle ${a.x},${a.y}`);
    for(const m of models)for(const s of [0,3.3,11.7])for(let p=0;p<=1.0001;p+=.002)
      for(const a of simulationFrame(m,p,leisureState(s,false,l),l).actors)assert.ok(inside(box(a),b),`${width}: ${m.role} p=${p.toFixed(3)} ${a.x},${a.y}`);
    for(const m of models)for(const t of [0,1,6])for(const a of resultFrame(m,t,l).actors)assert.ok(inside(box(a),b));
    const house=[housePoint({x:904,y:836},l),housePoint({x:1976,y:1396},l)];
    assert.ok(inside({x0:house[0].x,y0:house[0].y,x1:house[1].x,y1:house[1].y},b),`${width}: house art`);
    for(const site of Object.values(inspectionSites))assert.ok(inside(box(housePoint(site.point,l)),b));
    assert.ok(l.playground.x-216>=b.x&&l.playground.x+216<=b.x+b.w,`${width}: seesaw`);
  }
});
test('the fitted world keeps the protected box inside the free region on every checked screen',()=>{
  // Free regions measured from the page layout (card column or band, header, footer).
  const screens=[[1366,768,{x:465,y:88,w:887,h:620}],[1440,900,{x:490,y:88,w:936,h:752}],[1528,698,{x:519,y:88,w:995,h:552}],[1920,1080,{x:582,y:88,w:1324,h:932}],[390,844,{x:7,y:470,w:376,h:290}],[390,844,{x:7,y:560,w:376,h:200}],
    // Nov 12, with the 3-step strip, the AI entry and the scene legend (measured by tests/layout.test.mjs's harness).
    [1366,768,{x:492,y:92,w:860,h:586}],[1440,900,{x:518,y:92,w:908,h:718}],[1528,698,{x:548,y:92,w:967,h:516}],[1920,1080,{x:556,y:92,w:1350,h:898}],[390,844,{x:7,y:502,w:376,h:206}]];
  for(const [w,h,region] of screens){
    const l=layoutFor(w),b=sceneBounds(l),p=placeWorld(b,region,{w,h});
    const sx=p.left+b.x*p.scale,sy=p.top+b.y*p.scale;
    assert.ok(sx>=region.x-1e-6&&sy>=region.y-1e-6,`${w}x${h}`);
    assert.ok(sx+b.w*p.scale<=region.x+region.w+1e-6&&sy+b.h*p.scale<=region.y+region.h+1e-6,`${w}x${h}`);
    assert.ok(p.scale>0);
  }
});
