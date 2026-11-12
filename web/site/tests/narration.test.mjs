import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { modelFor } from '../js/analysis.js';
import { narrationSteps, contacts, siteChecks, doorChecks, doorEntryCheck } from '../js/narration.js';
const auto=JSON.parse(readFileSync(new URL('../mock/demo-autorelease.json',import.meta.url)));
const manual=JSON.parse(readFileSync(new URL('../mock/demo-manual-release.json',import.meta.url)));
const copy=x=>JSON.parse(JSON.stringify(x));
const all=[];for(const d of [auto,manual])for(const r of ['read','triage','write','maintain'])for(const w of [false,true])all.push([d,modelFor(d,r,w)]);
test('narration never names an AI and starts with the simulated role',()=>{
  for(const [d,m] of all){
    const steps=narrationSteps(m,d);
    assert.equal(steps[0].text,`Simulating ${m.role[0].toUpperCase()+m.role.slice(1)} access…`);
    for(const s of steps)assert.doesNotMatch(s.text,/claude|gpt|gemini|guide|explores|hop/i);
  }
});
test('every contact in the animation has exactly one narrated check, and no check lacks a contact',()=>{
  for(const [d,m] of all){
    const steps=narrationSteps(m,d),touch=contacts(m);
    const sites=steps.filter(s=>s.site&&s.site!=='vault'&&s.id!==doorEntryCheck);
    assert.equal(sites.length,touch.length);
    touch.forEach((c,i)=>{const s=sites.filter(x=>x.p===c.p&&x.site===c.site);assert.equal(s.length,1,`${m.role}: ${c.site} at ${c.p}`);});
    for(const c of touch)assert.ok(c.site==='doors'?m.route.includes(c.door):siteChecks[c.site],c.site);
  }
});
test('each line reports the status from the JSON, and unknown is never presented as safe',()=>{
  for(const [d,m] of all)for(const s of narrationSteps(m,d)){
    if(!s.id)continue;
    const status=m.caps[s.id]?.status||'unknown';
    assert.equal(s.status,status,`${m.role} ${s.id}`);
    if(status==='unknown'){assert.match(s.text,/^Couldn't confirm: .+ Treated as not safe\.$/);assert.doesNotMatch(s.text,/: can |cannot|Blocked/);}
    if(status==='yes')assert.match(s.text,/: can /);
  }
  const j=copy(auto);j.roles.write.capabilities.find(c=>c.id==='create_tags').status='unknown';
  const line=narrationSteps(modelFor(j,'write'),j).find(s=>s.id==='create_tags');
  assert.equal(line.status,'unknown');assert.match(line.text,/Treated as not safe/);
});
test('blocked lines name the simulated change that stops them',()=>{
  const steps=narrationSteps(modelFor(auto,'write',true),auto).map(s=>s.text);
  assert.ok(steps.includes('Blocked: tag ruleset stops release tags'));
  assert.ok(narrationSteps(modelFor(manual,'write'),manual).every(s=>!s.text.startsWith('Blocked')));
});
test('the vault line follows the outcome, and the doors check release automation only on the chosen door',()=>{
  const reach=narrationSteps(modelFor(auto,'write'),auto),blocked=narrationSteps(modelFor(manual,'write'),manual);
  assert.equal(reach.at(-1).text,'Vault: workflow credential reachable');
  assert.equal(blocked.at(-1).text,'Vault: no credential reachable in this check');
  for(const [d,m] of all)if(m.outcome!=='unavailable')assert.equal(narrationSteps(m,d).filter(s=>s.id===doorEntryCheck).length,1);
  const doors=reach.filter(s=>s.site==='doors'&&s.id!==doorEntryCheck).map(s=>s.id);
  assert.deepEqual(doors,doorChecks.slice(0,3));
});
test('an unavailable role narrates nothing beyond the first line',()=>{
  const j=copy(auto);j.roles.maintain.available=false;
  assert.equal(narrationSteps(modelFor(j,'maintain'),j).length,1);
});
