// Loads js/app.js (and with it js/scene.js, report.js, examples.js) against the fake
// DOM in tests/fake-dom.mjs, so a missing import or an undefined name in the
// browser-only modules fails here instead of in the browser.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { installFakeDom } from './fake-dom.mjs';
import { modelFor } from '../js/analysis.js';
import { narrationSteps, logLines } from '../js/narration.js';
const read = name => JSON.parse(readFileSync(new URL(`../mock/${name}.json`, import.meta.url)));
const auto = read('demo-autorelease'), manual = read('demo-manual-release');
const tick = () => new Promise(resolve => setImmediate(resolve));
async function settle(n = 20) { for (let i = 0; i < n; i++) await tick(); }

const panel = JSON.parse(readFileSync(new URL('../data/panel.json', import.meta.url)));
const page = installFakeDom({ files: { 'mock/demo-autorelease.json': auto, 'mock/demo-manual-release.json': manual, 'data/panel.json': panel } });
test.after(() => page.restore());
// The full narration goes to the report ("What we checked"); the card shows one line at a time.
const logText = () => page.root.querySelectorAll('#checked-list li').map(li => li.textContent.slice(1));
// seen: every counter text and card line, in order, each time either changes.
async function runToEnd(seen = null) {
  const look = () => { const now = [page.$('simulation-count').textContent, page.$('simulation-message').textContent]; if (seen && now.join('|') !== seen.at(-1)?.join('|')) seen.push(now); };
  for (let i = 0; i < 4000 && page.$('simulation-copy').dataset.phase !== 'done'; i++) { page.runFrames(1); look(); if (!page.pending()) await settle(2); }
  assert.equal(page.$('simulation-copy').dataset.phase, 'done', 'the simulation never finished');
}

test('app.js and scene.js load, build the scene and reset it without errors', async () => {
  await import('../js/app.js');
  await settle();
  assert.equal(page.root.querySelectorAll('.actor-anchor').length, 3);
  assert.equal(page.root.querySelectorAll('[data-entry-id]').length, 6);
  // The fit ran: both worlds got an explicit placement.
  for (const world of page.root.querySelectorAll('.world')) assert.match(world.style.width, /px$/);
  assert.equal(page.$('home').dataset.fit, 'true');
  page.runFrames(60); // idle seesaw frames
});

test('a Write check on demo-autorelease plays every narration step and shows the report', async () => {
  page.$('check-form').dispatch('submit');
  await settle();
  await runToEnd();
  const expected = logLines(narrationSteps(modelFor(auto, 'write'), auto), 'write').map(l => l.text);
  assert.deepEqual(logText(), expected);
  assert.equal(page.$('simulation-message').textContent, 'Write could publish a release with your secret.');
  assert.equal(page.$('simulation-detail').textContent, 'Create a release tag → starts your release workflow → uses DEMO_PUBLISH_TOKEN');
  assert.equal(page.$('simulation-kind').textContent, 'Saved demo');
  assert.equal(page.$('simulation-count').textContent, '');
  assert.equal(page.$('report').hidden, false);
  for (const line of logText()) assert.doesNotMatch(line, /claude|gpt|gemini/i);
});

test('the report: what happened, our advice and the grid on top; technical details collapsed', async () => {
  const { story, adviceLine } = await import('../js/story.js');
  // The visible text: glossary explanations (shown on hover, focus or tap) left out.
  const shown = el => el.isText ? el.data : el.classList?.contains('term-tip') ? '' : (el._text || '') + el.children.map(shown).join('');
  assert.equal(shown(page.$('story')), story(auto, 'write').join(' '));
  assert.equal(shown(page.$('advice')), adviceLine(auto));
  assert.equal(page.$('advice-steps').querySelectorAll('li').length, 3);
  assert.match(page.$('apply-note').textContent, /ajar apply ajar-dev\/demo-autorelease/);
  const rows = page.$('role-grid').querySelectorAll('tbody tr');
  assert.equal(rows.length, 6);
  assert.deepEqual(rows.at(-2).querySelectorAll('td').map(td => td.dataset.status), ['no', 'yes', 'yes']);
  // No environment holds a secret in this demo: the environment row says No for every role.
  assert.deepEqual(rows.at(-1).querySelectorAll('td').map(td => td.dataset.status), ['no', 'no', 'no']);
  // Glossary terms are buttons with their explanation next to them.
  const terms = page.$('report').querySelectorAll('.term-word').map(b => b.textContent.toLowerCase());
  for (const t of ['release tag', 'workflow', 'secret']) assert.ok(terms.some(x => x.startsWith(t)), t);
  const details = page.$('technical-details');
  assert.equal(details.open, false);
  for (const id of ['checked-list', 'role-ladder', 'protections', 'preview-protections', 'download-json', 'unknowns']) assert.ok(page.$(id).closest('#technical-details'), id);
  // Said once on top: the old one-line summaries are gone.
  assert.equal(page.$('report-summary'), null); assert.equal(page.$('analysis-summary'), null);
});

test('Read folds its unknown checks into one line and keeps "?" on the scene', async () => {
  page.root.querySelector('button[data-role="read"]').click();
  await settle();
  const seen = [];
  await runToEnd(seen);
  // The counter counts the lines as they appear in the card: 1, 2, 3… up to the number of
  // steps, one more for each new line (folded "Couldn't confirm" lines included), never
  // the same number on two different lines and never a jump.
  const total = narrationSteps(modelFor(auto, 'read'), auto).length, during = seen.filter(([count]) => count);
  assert.deepEqual(during.map(([count]) => count), Array.from({ length: total }, (_, i) => `${i + 1} of ${total}`));
  assert.equal(new Set(during.map(([, line]) => line)).size, total, 'a new line each time the counter moves');
  assert.equal(page.$('simulation-message').textContent, 'Ajar doesn’t work out what Read can reach, so it’s treated as not safe.');
  assert.equal(page.$('simulation-detail').textContent, '');
  assert.deepEqual(logText(), ['Checking what someone with Read could do in ajar-dev/demo-autorelease.', "Couldn't confirm 9 things Read could do. Treated as not safe."]);
  assert.equal(page.root.querySelector('#checked-list li[data-status="unknown"]').textContent[0], '?');
  const door = page.root.querySelectorAll('.door-button')[0], question = door.querySelector('.door-symbol span');
  assert.equal(question.hidden, false);
});

test('skip completes the log at once', async () => {
  page.root.querySelector('button[data-role="maintain"]').click();
  await settle();
  page.runFrames(5);
  page.$('skip-animation').click();
  await settle();
  assert.equal(page.$('simulation-copy').dataset.phase, 'done');
  assert.deepEqual(logText(), logLines(narrationSteps(modelFor(auto, 'maintain'), auto), 'maintain').map(l => l.text));
});

test('the about, example and history dialogs open without errors', async () => {
  for (const name of ['about', 'requests', 'history']) {
    page.root.querySelector(`[data-open="${name}"]`).click();
    await settle();
    const dialog = page.$(name === 'about' ? 'about-dialog' : 'examples-dialog');
    assert.equal(dialog.open, true, name);
    if (name !== 'about') assert.ok(page.$('examples-content').querySelectorAll('*').length > 0, name);
    dialog.close();
  }
});

const levels = { low: 'Low', medium: 'Medium', high: 'High' };
// Pressure signals (deadline, insistence, other participants) get no note.
const HISTORY_NOTE = 'About the request itself: check this person’s history before granting it.';
const expectedNotes = {
  role_escalation_request: HISTORY_NOTE, fast_access_without_history: HISTORY_NOTE,
  unreviewable_files: 'About the files: ask for a version you can review before merging.',
  move_off_public_channel: 'Ask to keep the discussion in public.',
};
function checkPanel(record, label) {
  const content = page.$('examples-content');
  const result = content.querySelector('.panel-result');
  assert.equal(result.dataset.level, record.verdict, label);
  assert.equal(result.querySelector('.attention').textContent, `Review attention: ${levels[record.verdict]}`, label);
  assert.equal(result.querySelector('.case-label').textContent, record.label, label);
  const same = Object.values(record.attention_votes).filter(v => v === record.verdict).length;
  assert.equal(result.querySelector('.panel-votes').textContent, `${same} of 3 AIs gave ${levels[record.verdict]}.`, label);
  assert.deepEqual(result.querySelectorAll('.panel-signals li').map(li => li.dataset.type), record.signals.map(s => s.type), label);
  for (const li of result.querySelectorAll('.panel-signals li')) {
    const note = li.querySelector('.signal-note');
    if (expectedNotes[li.dataset.type]) assert.equal(note?.textContent, expectedNotes[li.dataset.type], `${label} ${li.dataset.type}`);
    else assert.equal(note, null, `${label} ${li.dataset.type}`);
  }
  assert.doesNotMatch(content.textContent, /pressure signal/i, label);
  const cards = content.querySelectorAll('.ai-card');
  assert.deepEqual(cards.map(c => c.dataset.provider), ['claude', 'gpt', 'gemini'], label);
  for (const [i, card] of cards.entries()) {
    const p = record.providers[i];
    assert.equal(card.querySelector('h5').textContent, p.name);
    assert.equal(card.querySelector('.model-id').textContent, p.answered_by);
    assert.equal(card.querySelector('.ai-card-head .attention').textContent, levels[record.attention_votes[p.id]], `${label} ${p.id} vote`);
    assert.match(card.querySelector('.ai-avatar').src, /assets\/actors\/masters\/(claude|chatgpt|gemini)-normal-idle\.svg$/);
    assert.deepEqual(card.querySelectorAll('.ai-signals li').map(li => li.dataset.type), (p.signals || []).map(s => s.type));
    for (const [j, li] of card.querySelectorAll('.ai-signals li').entries()) assert.match(li.textContent, new RegExp(p.signals[j].reason.slice(0, 20).replace(/[.*+?^${}()|[\]\\]/g, '\\$&')));
  }
  const notice = content.querySelector('.panel-notice').textContent;
  assert.match(notice, /Pre-computed\. Each AI answered on its own; the result shows what at least 2 agreed on\./);
  assert.match(notice, /Agreement is not proof\. Ajar flags patterns in the request, never the person\./);
}

test('example requests show the panel level, each AI vote and its reasons', async () => {
  page.root.querySelector('[data-open="requests"]').click();
  await settle();
  checkPanel(panel.examples[0], 'scoped request');
  page.$('example-tab-1').click(); await settle();
  checkPanel(panel.examples[1], 'pressured request');
  assert.match(page.$('examples-content').querySelector('.panel-notice').textContent, /^Pre-computed\./);
  page.$('examples-dialog').close();
});

test('the XZ replay shows the panel for each saved 2022 analysis', async () => {
  page.root.querySelector('[data-open="history"]').click();
  await settle();
  page.$('example-tab-1').click(); await settle();
  const select = page.$('examples-content').querySelector('select');
  for (const [i, record] of panel.history.entries()) {
    select.value = String(i); select.dispatch('change');
    checkPanel(record, record.id);
  }
  page.$('examples-dialog').close();
});

test('a medium result with only a request for broader access asks to check the history', async () => {
  const { panelReview } = await import('../js/examples.js');
  const vote = { id: 'claude', name: 'Claude Opus 5.5', model_requested: 'claude-opus-5-5', answered_by: 'claude-opus-5-5', status: 'analyzed', attention: 'medium', looks_normal: [],
    signals: [{ type: 'role_escalation_request', excerpt: 'Could I get write access?', reason: 'Asks for a broader role.' }] };
  const record = { id: 'synthetic', label: 'EXAMPLE', verdict: 'medium', attention_votes: { claude: 'medium', gpt: 'medium', gemini: 'low' },
    signals: [{ type: 'role_escalation_request', providers: ['claude', 'gpt'] }],
    providers: [vote, { ...vote, id: 'gpt', name: 'GPT-5.6 Sol' }, { ...vote, id: 'gemini', name: 'Gemini 4 Argon', attention: 'low', signals: [] }],
    provenance: { path: 'synthetic.json', sha256: '0'.repeat(64) } };
  const box = panelReview(record);
  const li = box.querySelector('.panel-signals li');
  assert.equal(li.querySelector('strong').textContent, 'A request for broader access');
  assert.equal(li.querySelector('.signal-note').textContent, HISTORY_NOTE);
  assert.equal(box.querySelector('.panel-result .attention').textContent, 'Review attention: Medium');
  assert.equal(box.querySelectorAll('.ai-none').map(p => p.textContent).join(), 'No signals.');
  assert.doesNotMatch(box.textContent, /pressure/i);
  const files = panelReview({ ...record, signals: [{ type: 'unreviewable_files', providers: ['claude', 'gpt'] }, { type: 'urgency_or_deadline_pressure', providers: ['claude', 'gpt'] }] });
  assert.deepEqual(files.querySelectorAll('.panel-signals li').map(l => l.querySelector('.signal-note')?.textContent ?? null), ['About the files: ask for a version you can review before merging.', null]);
  const empty = panelReview({ ...record, verdict: 'low', signals: [] });
  assert.equal(empty.querySelector('.empty-note').textContent, 'No signal got at least 2 votes. That is not a guarantee.');
});

test('a refusal or an invalid answer shows as such, with no level and no vote', async () => {
  const { aiCard, statusWords } = await import('../js/examples.js');
  const declined = aiCard({ id: 'claude', name: 'Claude Opus 5.5', model_requested: 'claude-opus-5-5', answered_by: 'claude-opus-5-5', status: 'declined', error_kind: 'refusal' });
  assert.equal(declined.dataset.status, 'declined');
  assert.equal(declined.querySelector('.ai-card-head .attention').textContent, 'Declined');
  assert.equal(declined.querySelector('.ai-status').textContent, statusWords.declined);
  assert.match(statusWords.declined, /^Declined to answer\. Not counted as a vote\.$/);
  assert.equal(declined.querySelectorAll('.ai-signals li').length, 0);
  const invalid = aiCard({ id: 'gemini', name: 'Gemini 4 Argon', model_requested: 'google/gemini-4-argon', answered_by: 'google/gemini-4-argon', status: 'invalid_format' });
  assert.equal(invalid.querySelector('.ai-status').textContent, 'Answered in an invalid format. Not counted as a vote.');
  assert.doesNotMatch(invalid.textContent, /Low|Medium|High/);
});

test('the repository check ends with no modal and the report link in the card', async () => {
  page.root.querySelector('button[data-role="write"]').click();
  await settle(); await runToEnd();
  assert.equal(page.$('view-report').hidden, false);
  assert.equal(page.root.querySelectorAll('dialog[open]').length, 0);
  assert.ok(page.$('view-report').closest('.hero-panel'));
});

test('confirmed first: demos show no summary and no box; a result with admin-only unknowns shows both', async () => {
  // After the Write check on demo-autorelease above: nothing unknown, so the screen is unchanged.
  assert.equal(page.$('confirmed-summary').hidden, true);
  assert.equal(page.$('finish').hidden, true);
  assert.equal(page.$('simulation-confirmed').textContent, '');
  const { renderReport } = await import('../js/report.js');
  const admin = JSON.parse(readFileSync(new URL('./fixtures/unknowns-admin.json', import.meta.url)));
  renderReport(admin, modelFor(admin, 'write'), () => {}, () => {});
  assert.equal(page.$('confirmed-summary').hidden, false);
  assert.equal(page.$('confirmed-summary').textContent, 'Confirmed from public settings: 12 of 18 answers for Write. 6 need the repository owner’s access.');
  assert.equal(page.$('finish').hidden, false);
  const codes = page.$('finish-boxes').querySelectorAll('code').map(c => c.textContent);
  assert.equal(codes.length, 2);
  assert.match(codes[0], /^python -m pip install --user \S+\npython -m ajar check acme-demo\/unknowns$/);
  assert.match(codes[1], /~\/\.ajar\/bin\/ajar check acme-demo\/unknowns$/);
  assert.equal(page.$('finish-boxes').querySelectorAll('button').length, 2);
  // Confirmed rows first, then the divider, then the "?" rows with their reason.
  const rows = page.$('role-grid').querySelectorAll('tbody tr');
  const divider = rows.findIndex(r => r.classList.contains('grid-divider'));
  assert.ok(divider > 0 && divider < rows.length - 1);
  assert.ok(rows.slice(divider + 1).every(r => /only the owner can see this/.test(r.textContent)));
  assert.ok(rows.slice(0, divider).every(r => !/only the owner/.test(r.textContent)));
  // Back to a fully read result: both disappear again.
  renderReport(auto, modelFor(auto, 'write'), () => {}, () => {});
  assert.equal(page.$('confirmed-summary').hidden, true);
  assert.equal(page.$('finish').hidden, true);
  assert.equal(page.$('finish-boxes').querySelectorAll('button').length, 0);
});
