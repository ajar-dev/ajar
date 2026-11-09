import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { catalog,spriteCell,frame } from '../js/animation-catalog.js';
import { frameSVG } from '../tools/character-art.mjs';
import { AnimationClock } from '../js/animation-clock.js';
import { leisureState,simulationFrame,resultFrame } from '../js/motion.js';
import { modelFor } from '../js/analysis.js';
import { layoutFor } from '../js/geometry.js';
const names=Object.keys(catalog),fixture=JSON.parse(readFileSync(new URL('../mock/demo-autorelease.json',import.meta.url)));
test('every deployed atlas matches its versioned URL',()=>{
  for(const banks of Object.values(catalog))for(const sheet of Object.values(banks)){
    const [path,query]=sheet.src.split('?');
    const bytes=readFileSync(new URL(`../${path}`,import.meta.url));
    assert.equal(new URLSearchParams(query).get('v'),createHash('sha256').update(bytes).digest('hex').slice(0,12));
  }
});
test('GPT has exactly one left and one right arm in every cel, including climb and push',()=>{
  for(const [bank,sheet] of Object.entries(catalog.chatgpt))for(const pose of Object.keys(sheet.poses))for(let k=0;k<8;k++){
    const svg=frameSVG('chatgpt',pose,k,bank==='red');
    assert.equal((svg.match(/data-limb="left-arm"/g)||[]).length,1,`${bank}/${pose}/${k}`);
    assert.equal((svg.match(/data-limb="right-arm"/g)||[]).length,1,`${bank}/${pose}/${k}`);
  }
});
test('Gemini remains one connected silhouette without detached bars or frame-to-frame vertical drift',()=>{
  for(const [bank,sheet] of Object.entries(catalog.gemini))for(const pose of Object.keys(sheet.poses))for(let k=0;k<8;k++){
    const svg=frameSVG('gemini',pose,k,bank==='red'),pixels=new Set();
    assert.ok(!svg.includes('data-limb'));
    for(const match of svg.matchAll(/<rect x="(-?\d+)" y="(-?\d+)" width="(\d+)" height="(\d+)"/g)){
      const [,x,y,w,h]=match.map(Number);for(let dy=0;dy<h;dy++)for(let dx=0;dx<w;dx++)pixels.add(`${x+dx},${y+dy}`);
    }
    const ys=[...pixels].map(p=>Number(p.split(',')[1]));
    assert.equal(Math.min(...ys),-26);assert.equal(Math.max(...ys),-2);
    const remaining=new Set(pixels),queue=[remaining.values().next().value];remaining.delete(queue[0]);
    while(queue.length){const [x,y]=queue.pop().split(',').map(Number);for(const [dx,dy] of [[1,0],[-1,0],[0,1],[0,-1]]){const key=`${x+dx},${y+dy}`;if(remaining.delete(key))queue.push(key);}}
    assert.equal(remaining.size,0,`${bank}/${pose}/${k} contains detached pixels`);
  }
});
test('atlas cells never cross their frame or row and include first and last cels',()=>{
  for(const [name,banks] of Object.entries(catalog))for(const [bank,sheet] of Object.entries(banks))for(const pose of Object.values(sheet.poses)){
    const seen=new Set();
    for(let t=0;t<pose.duration;t+=Math.max(1,pose.duration/64)){
      const cell=spriteCell(name,bank,pose.id,t);seen.add(cell.column);
      assert.ok(cell.column>=0&&cell.column<frame.columns);assert.ok(cell.row>=0&&cell.row<sheet.rows);
      assert.equal(cell.row,pose.row);
    }
    assert.equal(seen.size,pose.frames);assert.equal(spriteCell(name,bank,pose.id,pose.duration).column,0);
    assert.equal(spriteCell(name,bank,pose.id,9000,true).column,0);
  }
});
test('the shared animation clock freezes while hidden and bounds long stalls',()=>{
  const c=new AnimationClock();c.step(0);c.step(100);assert.equal(c.elapsed,100);
  c.pause();c.step(3600000);assert.equal(c.elapsed,100);
  c.step(3600050);assert.equal(c.elapsed,150);
  c.step(9999999);assert.equal(c.elapsed,250);
});
test('render throttling preserves elapsed time rather than slowing the choreography',()=>{
  const c=new AnimationClock();let paints=0;
  for(let t=0;t<=1000;t+=10)if(c.step(t,30))paints++;
  assert.equal(c.elapsed,1000);assert.ok(paints>=24&&paints<=31);
});
test('all motions use a real cel sequence in their bank, on mobile and desktop',()=>{
  const models=['read','triage','write','maintain'].flatMap(role=>[modelFor(fixture,role),modelFor(fixture,role,true)]);
  function check(actors){actors.forEach((a,i)=>{const bank=a.red?'red':'normal';assert.ok(catalog[names[i]][bank].poses[a.pose],`${names[i]}: ${bank}/${a.pose}`);});}
  for(const width of [390,714,1280]){
    const l=layoutFor(width);
    for(let t=0;t<48;t+=.25)check(leisureState(t,false,l).actors);
    for(const m of models)for(let p=0;p<=1.001;p+=.01)check(simulationFrame(m,p,leisureState(5,false,l),l).actors);
    for(const m of models)for(const t of [0,1,4])check(resultFrame(m,t,l).actors);
  }
});
test('followers use the ladder for elevated entries instead of flying through the facade',()=>{
  for(const [id,winner] of [['run_release_automation',0],['read_repo_secrets',1],['run_credentialed_workflow',2]]){
    const m={...modelFor(fixture,'write'),selected:{id,status:'yes'}};
    const f=simulationFrame(m,.80);
    assert.equal(f.stage,'joining');
    for(const i of [0,1])if(i!==winner)assert.equal(f.actors[i].pose,'climb');
    assert.equal(f.roofLadder,winner===2);
  }
});
test('Claude hops to the handle height and lands at the door on both layouts',()=>{
  const model=modelFor(fixture,'write'),p=.32+(1.69/3)*.34;
  for(const width of [390,1280]){
    const l=layoutFor(width),a=simulationFrame(model,p,leisureState(0,false,l),l).actors[0];
    assert.equal(a.pose,'handle');
    const expected=1289*l.house.scale+l.house.y;
    assert.ok(Math.abs((a.y-88)-expected)<1e-8);
  }
});
test('an unavailable role preserves the frozen seats instead of resetting their pivots',()=>{
  const start=leisureState(1.3),m={...modelFor(fixture,'write'),outcome:'unavailable'};
  assert.deepEqual(resultFrame(m,2,layoutFor(1280),start).actors,start.actors);
});
