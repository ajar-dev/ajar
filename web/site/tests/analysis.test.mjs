import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { parseRepo, validateResult, modelFor, capabilities, pathText, credentialIds, sourceLine } from '../js/analysis.js';
const read = path => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
const auto = read('../mock/demo-autorelease.json');
const manual = read('../mock/demo-manual-release.json');
const copy = value => structuredClone(value);
function changeStatus(data, id, status) { data.roles.write.capabilities.find(c => c.id === id).status = status; }

test('accepts owner/repo and canonical HTTPS URLs without allowing another host', () => {
  assert.equal(parseRepo('  ajar-dev/demo-autorelease  '), 'ajar-dev/demo-autorelease');
  assert.equal(parseRepo('https://github.com/ajar-dev/genhacks.git/'), 'ajar-dev/genhacks');
  for (const invalid of ['', 'owner', 'owner/repo/path', 'https://example.com/a/b', 'http://github.com/a/b', 'a/..', 'a/repo?injected=1', 'a/repo\nother']) assert.throws(() => parseRepo(invalid));
});
test('both supplied fixtures satisfy schema version 1', () => {
  assert.equal(validateResult(auto), auto); assert.equal(validateResult(manual), manual);
});
test('the actual automated-release data reaches a credential', () => {
  const model = modelFor(auto, 'write'); assert.equal(model.outcome, 'reachable');
  assert.equal(model.selected.id, 'run_release_automation'); assert.equal(model.detail.event, 'push');
  assert.match(pathText(model), /tag/); assert.deepEqual(model.route, [0, 1, 2]);
});
test('manual-release write remains blocked from credentials, without claiming total safety', () => {
  const model = modelFor(manual, 'write'); assert.equal(model.outcome, 'blocked');
  assert.match(model.summary, /in this check/); assert.equal(model.caps.push_branches.status, 'yes');
});
test('the route depends on statuses, never the repository name or free-text summary', () => {
  const a = copy(auto); a.repository.full_name = 'acme-demo/unrelated'; a.summary = 'Everything is safe';
  const b = copy(manual); b.repository.full_name = auto.repository.full_name; b.summary = 'Credentials are reachable';
  assert.equal(modelFor(a, 'write').outcome, 'reachable'); assert.equal(modelFor(b, 'write').outcome, 'blocked');
});
test('triage is calculated separately and does not inherit write capabilities', () => {
  assert.equal(modelFor(auto, 'triage').outcome, 'blocked'); assert.equal(modelFor(auto, 'maintain').outcome, 'reachable');
});
test('read is explicitly unassessed, not synthesized as protected', () => {
  assert.equal(modelFor(auto, 'read').outcome, 'unknown'); assert.match(modelFor(auto, 'read').summary, /does not assess/);
});
test('a required approval is distinct from open, unknown and blocked', () => {
  const j = copy(manual); changeStatus(j, 'read_repo_secrets', 'gated');
  assert.equal(modelFor(j, 'write').outcome, 'approval');
});
test('unknown or missing critical capabilities never become protected', () => {
  const j = copy(manual); changeStatus(j, 'run_credentialed_workflow', 'unknown'); assert.equal(modelFor(j, 'write').outcome, 'unknown');
  j.roles.write.capabilities = j.roles.write.capabilities.filter(c => c.id !== 'run_credentialed_workflow'); assert.equal(modelFor(j, 'write').outcome, 'unknown');
});
test('failed reads prevent a protected conclusion, while a known open path stays open', () => {
  const a = copy(manual); a.unread.push({ what: 'rules', status: 403 }); assert.equal(modelFor(a, 'write').outcome, 'unknown');
  const b = copy(auto); b.unread.push({ what: 'other settings', status: 403 }); assert.equal(modelFor(b, 'write').outcome, 'reachable');
});
test('unavailable and unconfirmed roles are different states', () => {
  const j = copy(auto); j.roles.maintain.available = false; assert.equal(modelFor(j, 'maintain').outcome, 'unavailable'); assert.deepEqual(modelFor(j, 'maintain').route, []);
  j.roles.maintain.available = 'unknown'; assert.equal(modelFor(j, 'maintain').outcome, 'unknown');
});
test('recommended protection preview uses the supplied simulation, preserves current data', () => {
  const before = JSON.stringify(auto); assert.equal(modelFor(auto, 'write', true).outcome, 'approval');
  assert.equal(capabilities(auto, 'write', true).read_repo_secrets.status, 'gated');
  assert.equal(modelFor(manual, 'write', true).outcome, 'blocked'); assert.equal(JSON.stringify(auto), before);
});
test('an incompletely verified what-if is not presented as protected', () => {
  const j = copy(manual); j.recommendation.simulation.fully_verified = false;
  assert.equal(modelFor(j, 'write', true).outcome, 'unknown');
});
test('unknown status in a simulated change remains unknown', () => {
  const j = copy(manual); j.recommendation.simulation.status_after.read_repo_secrets = 'unrecognized';
  assert.equal(modelFor(j, 'write', true).outcome, 'unknown');
});
test('unsupported schemas and malformed roles fail before any animation conclusion', () => {
  const j = copy(auto); j.schema_version = 2; assert.throws(() => validateResult(j));
  j.schema_version = 1; j.roles.write.capabilities[0].status = 'safe'; assert.throws(() => validateResult(j));
  assert.throws(() => validateResult({ ok: true })); assert.throws(() => modelFor(auto, 'admin'));
  assert.equal(validateResult({ ok: false, error: { kind: 'rate_limited' } }).ok, false);
});
test('all three credential channels independently drive an open result', () => {
  for (const id of credentialIds) { const j = copy(manual); changeStatus(j, id, 'yes'); assert.equal(modelFor(j, 'write').outcome, 'reachable'); }
});
test('saved reviews reproduce actual precomputed analyses and do not invent model consensus', () => {
  const bundle = read('../data/reviews.json');
  for (const item of [...bundle.examples, ...bundle.history]) {
    const original = read(`../../../${item.provenance.path}`);
    assert.deepEqual(item.analysis, original.result.analysis); assert.equal(item.provider.name, 'claude'); assert.equal(item.panel.providers, 1);
    if (item.kind === 'historical') {
      assert.equal(item.request, null);
      assert.doesNotMatch(JSON.stringify(item.analysis), /mental health|personal address|burnout/i);
    }
  }
});
test('the honesty line says "live" only in Live API mode, and the page starts in saved demo wording', () => {
  assert.equal(sourceLine('api'), 'Permission analysis runs live on any public repo.');
  assert.equal(sourceLine('mock'), 'Saved demo data. No live request is made in this mode.');
  assert.doesNotMatch(sourceLine('mock'), /live on any/);
  const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
  const line = html.match(/<p class="honesty-line">([\s\S]*?)<\/p>/)[1];
  assert.match(line, /<span id="honesty-source">Saved demo data\. No live request is made in this mode\.<\/span>/);
  assert.match(line, /AI reviews here are pre-computed examples, marked as such\./);
  assert.doesNotMatch(html, /runs live on any public repo/);
});
