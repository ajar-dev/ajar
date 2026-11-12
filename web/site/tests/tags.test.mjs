// Two characters never stand at the same place, and their name tags never overlap.
// Every frame (60 per second) of every simulation, on the screens below, with the tag
// sizes the page draws (tests/layout.test.mjs checks those sizes and scales in Chromium).
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { modelFor } from '../js/analysis.js';
import { leisureState, simulationFrame, resultFrame, choreography, stays, crowded } from '../js/motion.js';
import { layoutFor } from '../js/geometry.js';
import { placeTags, tagBox, touching } from '../js/tags.js';
import { TAGS, SCREENS } from './tag-sizes.mjs';

const auto = JSON.parse(readFileSync(new URL('../mock/demo-autorelease.json', import.meta.url)));
const manual = JSON.parse(readFileSync(new URL('../mock/demo-manual-release.json', import.meta.url)));
const models = [];
for (const d of [auto, manual]) for (const r of ['read', 'triage', 'write', 'maintain']) for (const w of [false, true]) models.push(modelFor(d, r, w));
const ways = ['run_release_automation', 'read_repo_secrets', 'run_credentialed_workflow'];
for (let mask = 1; mask < 8; mask++) for (const role of ['write', 'maintain']) {
  const j = JSON.parse(JSON.stringify(auto));
  for (const c of j.roles[role].capabilities) if (ways.includes(c.id)) c.status = mask & (1 << ways.indexOf(c.id)) ? 'yes' : 'no';
  models.push(modelFor(j, role));
}

function overlaps(actors, inside, width, scale) {
  const size = TAGS[width <= 600 ? 'narrow' : 'wide'], s = inside ? size.inside : size;
  const items = actors.map((a, i) => ({ x: a.x * scale, y: a.y * scale, w: s.w[i], h: s.h, opacity: a.opacity ?? 1, moving: Boolean(a.moving), head: 126 * scale * (a.scale ?? 1) }));
  const tags = placeTags(items), found = [];
  for (let i = 0; i < 3; i++) for (let j = i + 1; j < 3; j++) {
    const seen = k => tags[k].alpha * items[k].opacity;
    if (seen(i) > .1 && seen(j) > .1 && touching(tagBox(items[i], tags[i].up), tagBox(items[j], tags[j].up))) found.push(`${i}/${j}`);
  }
  return found;
}

test('no two name tags overlap in any frame, on any checked screen', () => {
  for (const [width, , idle, scale, done] of SCREENS) {
    const l = layoutFor(width);
    for (let t = 0; t < 24; t += 1 / 60) assert.deepEqual(overlaps(leisureState(t, false, l).actors, false, width, idle), [], `${width}: playground at ${t.toFixed(2)} s`);
    for (const m of models) {
      const plan = choreography(m), start = leisureState(0, false, l);
      for (let ms = 0; ms <= plan.total; ms += 1000 / 60) {
        const f = simulationFrame(m, ms / plan.total, start, l);
        assert.deepEqual(overlaps(f.actors, f.inside, width, scale), [], `${width}: ${m.role}${m.whatIf ? ' what-if' : ''} at ${Math.round(ms)} ms (${f.locations})`);
      }
      for (const s of [0, 1, 6]) { const f = resultFrame(m, s, l, start); assert.deepEqual(overlaps(f.actors, f.inside, width, done), [], `${width}: ${m.role} result`); }
    }
  }
});

test('two characters never stand still at the same place or crowd each other', () => {
  for (const m of models) {
    const all = stays(choreography(m).legs);
    for (let i = 0; i < 3; i++) for (let j = i + 1; j < 3; j++) for (const A of all[i]) for (const B of all[j]) {
      const together = Math.min(A.to, B.to) > Math.max(A.from, B.from);
      assert.ok(!together || !crowded(A.point, B.point), `${m.role}: ${A.key} and ${B.key} at ${Math.round(Math.max(A.from, B.from))} ms`);
    }
  }
});

test('in the vault the three stand side by side', () => {
  const m = modelFor(auto, 'write'), f = simulationFrame(m, 1);
  assert.ok(f.inside);
  assert.ok(f.actors[0].x < f.actors[1].x && f.actors[1].x < f.actors[2].x);
  assert.ok(new Set(f.actors.map(a => a.y)).size === 1);
});
