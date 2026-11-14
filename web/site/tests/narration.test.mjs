import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { modelFor } from '../js/analysis.js';
import { narrationSteps, contacts, siteChecks, doorChecks, doorEntryCheck } from '../js/narration.js';
import { choreography } from '../js/motion.js';
const auto=JSON.parse(readFileSync(new URL('../mock/demo-autorelease.json',import.meta.url)));
const manual=JSON.parse(readFileSync(new URL('../mock/demo-manual-release.json',import.meta.url)));
const copy=x=>JSON.parse(JSON.stringify(x));
const all=[];for(const d of [auto,manual])for(const r of ['read','triage','write','maintain'])for(const w of [false,true])all.push([d,modelFor(d,r,w)]);
const STEP=.0005;
test('narration never names an AI and starts with what is being checked',()=>{
  for(const [d,m] of all){
    const steps=narrationSteps(m,d);
    assert.equal(steps[0].text,`Checking what someone with ${m.role[0].toUpperCase()+m.role.slice(1)} could do in ${d.repository.full_name}.`);
    for(const s of steps)assert.doesNotMatch(s.text,/claude|gpt|gemini|guide|explores|hop/i);
  }
});
test('every line is released when its character reaches the place, and every contact has exactly one line',()=>{
  for(const [d,m] of all){
    const steps=narrationSteps(m,d).filter(s=>s.key),touch=contacts(m,STEP);
    assert.equal(steps.length,touch.length,`${m.role}: lines vs contacts`);
    steps.forEach((s,i)=>{
      const c=touch[i];
      assert.equal(c.actor,s.actor,`${m.role} line ${i}: character`);assert.equal(c.key,s.key,`${m.role} line ${i}: place`);
      assert.ok(c.p>=s.p-1e-9&&c.p-s.p<STEP*1.01,`${m.role} line ${i}: contact at ${c.p}, line at ${s.p}`);
    });
    for(const s of steps)assert.ok(s.site==='doors'?m.route.includes(s.door):siteChecks[s.site]===s.id,s.key);
  }
});
test('each line reports the status from the JSON, and unknown is never presented as safe',()=>{
  for(const [d,m] of all)for(const s of narrationSteps(m,d)){
    if(!s.id)continue;
    const status=m.caps[s.id]?.status||'unknown';
    assert.equal(s.status,status,`${m.role} ${s.id}`);
    if(status==='unknown'){assert.match(s.text,/^Couldn't confirm: .+ Treated as not safe\.$/);assert.doesNotMatch(s.text,/\? (Yes|No|Only)/);}
    if(status==='yes')assert.match(s.text,/^Can (Read|Triage|Write|Maintain) .+\? Yes\.$/);
  }
  const j=copy(auto);j.roles.write.capabilities.find(c=>c.id==='create_tags').status='unknown';
  const line=narrationSteps(modelFor(j,'write'),j).find(s=>s.id==='create_tags');
  assert.equal(line.status,'unknown');assert.match(line.text,/Treated as not safe/);
});
test('blocked lines name the simulated change that stops them',()=>{
  const steps=narrationSteps(modelFor(auto,'write',true),auto).map(s=>s.text);
  assert.ok(steps.includes('Can Write create release tags? No, the release tag rule stops it.'));
  assert.ok(narrationSteps(modelFor(manual,'write'),manual).every(s=>!/stops it/.test(s.text)));
});
test('the vault line follows the outcome; doors check the ladder and release automation once',()=>{
  const reach=narrationSteps(modelFor(auto,'write'),auto),blocked=narrationSteps(modelFor(manual,'write'),manual);
  assert.equal(reach.at(-1).text,'Can Write use a secret or token without anyone’s approval? Yes.');
  assert.equal(blocked.at(-1).text,'Can Write use a secret or token without anyone’s approval? No.');
  for(const [d,m] of all)if(m.outcome!=='unavailable')assert.equal(narrationSteps(m,d).filter(s=>s.id===doorEntryCheck).length,1);
  const doors=reach.filter(s=>s.site==='doors'&&s.id!==doorEntryCheck).map(s=>s.id);
  assert.deepEqual(doors,doorChecks.slice(0,3));
  assert.ok(reach.some(s=>s.key==='door-2'&&s.text==='Can Write start a release workflow that uses a secret or token? Yes.'));
  // One way in: the line says which, and the three go in by it.
  const one=copy(auto);one.roles.write.capabilities.find(c=>c.id==='read_repo_secrets').status='no';
  const m=modelFor(one,'write');
  assert.equal(narrationSteps(m,one).at(-1).text,'Can Write use a secret or token without anyone’s approval? Yes.');
  assert.deepEqual(choreography(m).assigned.map(p=>p.key),['door-2','door-2','door-2']);
});
test('an unavailable role narrates nothing beyond the first line',()=>{
  const j=copy(auto);j.roles.maintain.available=false;
  assert.equal(narrationSteps(modelFor(j,'maintain'),j).length,1);
});
const fixture=name=>JSON.parse(readFileSync(new URL(`./fixtures/${name}.json`,import.meta.url)));
test('every line is "the question + the answer" about the chosen role, with no place name and no other role',()=>{
  const extra=[];for(const d of [fixture('unknowns-admin'),fixture('unknowns-secrets')])for(const r of ['read','triage','write','maintain'])for(const w of [false,true])extra.push([d,modelFor(d,r,w)]);
  const places=/door|window|hatch|chimney|skylight|roof|vault/i;
  for(const [d,m] of [...all,...extra]){
    const Role=m.role[0].toUpperCase()+m.role.slice(1),others=['Read','Triage','Write','Maintain','Admin'].filter(r=>r!==Role);
    for(const s of narrationSteps(m,d).slice(1)){
      assert.match(s.text,new RegExp(`^(Can ${Role} [^?]+\\? (Yes|No|No, [^.]+ stops it|Only after another person approves)\\.|Couldn't confirm: can ${Role} [^?]+\\? Treated as not safe\\.)$`),s.text);
      assert.doesNotMatch(s.text,places,s.text);
      for(const o of others)assert.ok(!s.text.includes(o),`${s.text} names ${o}`);
    }
  }
  // An id this page does not know still reads as a question, from the result's own summary.
  const j=copy(auto);const cap=j.roles.write.capabilities.find(c=>c.id==='create_tags');cap.id='future_check';cap.summary='sign release files (new)';
  const m=modelFor(j,'write');const line=narrationSteps(m,j).find(s=>s.id==='create_tags');
  assert.equal(line.text,"Couldn't confirm: can Write create release tags? Treated as not safe.");
});
