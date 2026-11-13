import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { parseRepo, validateResult, modelFor, capabilities, pathText, credentialIds, sourceLine, plainSummary } from '../js/analysis.js';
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
test('one honesty line: "live" only in Live API mode, read-only always, and the page starts in saved demo wording', () => {
  // One short line for both sources; the header badge says which one is in use.
  assert.equal(sourceLine('api'), 'Read-only: nothing changes.');
  assert.equal(sourceLine('mock'), 'Read-only: nothing changes.');
  assert.doesNotMatch(sourceLine('mock'), /live/i);
  const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
  assert.match(html, /<p class="source-line" id="source-line">Read-only: nothing changes\.<\/p>/);
  assert.match(html, /<span id="source-label">Saved demo<\/span>/);
  // Said once, in one place: no second read-only or demo notice on the start screen.
  const hero = html.slice(html.indexOf('<section class="hero"'), html.indexOf('<section class="report"'));
  assert.equal((hero.match(/Read-only|nothing changes|No live request/gi) || []).length, 2);
  assert.doesNotMatch(html, /honesty-line|hero-principle|scene-legend" aria-label/);
});
test('the report summary is plain English built from the result fields, never the tool line or the repository name', () => {
  assert.equal(plainSummary(auto), 'Write is enough to prepare the release, but it can also reach a credential with no approval step. Give triage for now.');
  assert.equal(plainSummary(manual), 'Write is enough to prepare the release, and it reaches no credential in this check. Give write, with the protections below.');
  // Free text and the name change nothing; the fields do.
  const a = copy(auto); a.summary = 'Everything is safe'; a.repository.full_name = 'acme-demo/other';
  assert.equal(plainSummary(a), plainSummary(auto));
  for (const data of [auto, manual]) { assert.ok(!plainSummary(data).includes(data.repository.full_name)); assert.ok(!plainSummary(data).includes('recommended')); }
  const gated = copy(manual); changeStatus(gated, 'run_release_automation', 'gated');
  assert.match(plainSummary(gated), /reaches a credential only after another person approves/);
  const confirm = copy(auto); confirm.recommendation.decision = 'confirm_first';
  assert.match(plainSummary(confirm), /^Write is enough to prepare the release, but some settings could not be read.*Give triage for now\.$/);
  const personal = copy(auto); personal.recommendation.role_now = null;
  assert.match(plainSummary(personal), /Give no role for now; take changes as pull requests from a fork\.$/);
  const review = copy(manual); review.intent.id = 'review-only'; review.recommendation = { ...review.recommendation, decision: 'no_role_needed', smallest_role: 'triage', role_now: null };
  assert.equal(plainSummary(review), 'No role is needed: reviews and comments on a public repository work without access.');
  const none = copy(auto); none.recommendation = { ...none.recommendation, decision: 'no_role_confirmed', smallest_role: null };
  assert.equal(plainSummary(none), 'No role could be confirmed to prepare the release in this check. Give triage for now.');
  const reviewTriage = copy(manual); reviewTriage.intent.id = 'review-only'; reviewTriage.recommendation = { ...reviewTriage.recommendation, smallest_role: 'triage', role_now: 'triage' };
  assert.equal(plainSummary(reviewTriage), 'Triage is enough to review pull requests and organize issues, and it reaches no credential in this check. Give triage, with the protections below.');
});
