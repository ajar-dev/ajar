// The 3-AI panel on the site: data/panel.json matches the saved panel results it was built from
// (tools/build_site_panel.py), shows only the cases the site uses, and carries nothing from the
// mode 2 files test. The rendering is checked in browser-modules.test.mjs.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
const read = path => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
const bundle = read('../data/panel.json');
const records = [...bundle.examples, ...bundle.history];
const SITE_CASES = ['example-normal-triage', 'example-pressure-fast-publish', 'xz-2022-both-threads', 'xz-2022-java-thread', 'xz-2022-patch-thread'];

test('panel.json holds exactly the cases the site shows', () => {
  assert.equal(bundle.format, 'ajar.site-panel/1');
  assert.deepEqual(records.map(r => r.id).sort(), [...SITE_CASES].sort());
  assert.deepEqual(bundle.examples.map(r => r.label), ['EXAMPLE', 'EXAMPLE']);
  assert.deepEqual(bundle.history.map(r => r.label), ['historical', 'historical', 'historical']);
});

test('each case shows the panel level and each AI vote exactly as saved', () => {
  for (const r of records) {
    const raw = readFileSync(new URL(`../../../${r.provenance.path}`, import.meta.url));
    assert.equal(createHash('sha256').update(raw).digest('hex'), r.provenance.sha256, r.id);
    const original = JSON.parse(raw);
    assert.equal(r.verdict, original.verdict, r.id);
    assert.deepEqual(r.attention_votes, original.panel.attention_votes, r.id);
    assert.deepEqual(r.signals.map(s => s.type), original.panel.signals.map(s => s.type), r.id);
    for (const s of r.signals) assert.ok(s.providers.length >= 2, `${r.id}: a panel signal needs 2 votes`);
    assert.deepEqual(r.providers.map(p => p.id), ['claude', 'gpt', 'gemini']);
    for (const p of r.providers) {
      const o = original.providers[p.id];
      assert.equal(p.status, o.status); assert.equal(p.answered_by, o.answered_by); assert.equal(p.model_requested, o.model_requested);
      if (p.status === 'analyzed') {
        assert.equal(p.attention, o.attention);
        assert.deepEqual(p.signals, o.signals.map(({ type, excerpt, reason }) => ({ type, excerpt, reason })));
      }
    }
  }
  // The levels the site shows today.
  assert.deepEqual(Object.fromEntries(records.map(r => [r.id, r.verdict])), {
    'example-normal-triage': 'low', 'example-pressure-fast-publish': 'high',
    'xz-2022-both-threads': 'high', 'xz-2022-java-thread': 'high', 'xz-2022-patch-thread': 'high',
  });
});

test('historical cases carry no conversation text and no personal details', () => {
  for (const r of bundle.history) {
    assert.equal(r.request, null);
    assert.doesNotMatch(JSON.stringify(r), /mental health|personal address|burnout|health issue/i);
  }
});

test('nothing from the mode 2 files test is in the site data', () => {
  const text = JSON.stringify(bundle);
  assert.doesNotMatch(text, /mode2|panel-files|files-v1|Item \d|amostras/i);
  for (const r of records) assert.ok(!('items' in r));
});

test('the experimental file-check summary matches the saved blind test and says how small it is', () => {
  const blind = read('../../../data/precomputed/panel/mode2-blind.json');
  const flagged = blind.items.filter(i => i.verdict === 'flagged').length, clear = blind.items.filter(i => i.verdict === 'not_flagged').length;
  const claudeDeclined = blind.items.filter(i => i.votes.claude === 'declined').length;
  const geminiAlone = blind.items.filter(i => i.votes.gemini === 'flagged' && i.verdict === 'not_flagged').length;
  assert.deepEqual([blind.items.length, flagged, clear, claudeDeclined, geminiAlone], [8, 3, 5, 2, 1]);
  const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
  const text = html.match(/<p id="experimental-text">([\s\S]*?)<\/p>/)[1];
  assert.match(text, /8 files \(3 with a planted problem, 5 normal\)/);
  assert.match(text, /flagged 3 of 3 and 0 of 5/);
  assert.match(text, /Claude declined 2 files and Gemini raised 1 false alarm/);
  assert.match(text, /not a general measure of accuracy/);
  // Only the summary: no item labels, votes or reasons anywhere on the page.
  assert.doesNotMatch(html, /Item \d|mode2-blind/);
  assert.equal((html.match(/Experimental: file check/g) || []).length, 1);
});
