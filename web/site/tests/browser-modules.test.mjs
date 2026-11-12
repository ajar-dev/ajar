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

const reviews = JSON.parse(readFileSync(new URL('../data/reviews.json', import.meta.url)));
const page = installFakeDom({ files: { 'mock/demo-autorelease.json': auto, 'mock/demo-manual-release.json': manual, 'data/reviews.json': reviews } });
test.after(() => page.restore());
const logText = () => page.root.querySelectorAll('#simulation-log li').map(li => li.textContent.slice(1));
async function runToEnd() {
  for (let i = 0; i < 4000 && page.$('simulation-copy').dataset.phase !== 'done'; i++) { page.runFrames(1); if (!page.pending()) await settle(2); }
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
  assert.equal(page.$('simulation-message').textContent, 'Write can reach a workflow credential.');
  assert.equal(page.$('simulation-detail').textContent, 'Create a tag → start release automation → use a credential.');
  assert.equal(page.$('simulation-kind').textContent, 'SAVED DEMO · ACCESS SIMULATION');
  assert.equal(page.$('report').hidden, false);
  for (const line of logText()) assert.doesNotMatch(line, /claude|gpt|gemini/i);
});

test('Read folds its unknown checks into one line and keeps "?" on the scene', async () => {
  page.root.querySelector('button[data-role="read"]').click();
  await settle();
  await runToEnd();
  assert.deepEqual(logText(), ['Simulating Read access…', "Couldn't confirm 9 paths for Read. Treated as not safe."]);
  assert.equal(page.root.querySelector('#simulation-log li[data-status="unknown"]').textContent[0], '?');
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
