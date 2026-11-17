// A live check that runs on the server in the background: the page gets a job id at once, shows
// progress while it asks for the answer, and then plays the report. Own file: app.js runs once per process.
import test, { mock } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { installFakeDom } from './fake-dom.mjs';

const settle = async (n = 20) => { for (let i = 0; i < n; i++) await new Promise(resolve => setImmediate(resolve)); };
const report = JSON.parse(readFileSync(new URL('../mock/demo-autorelease.json', import.meta.url)));
const JOB = 'Zx3kQ9_wLm2PpR7tUu0AaB';
mock.timers.enable({ apis: ['setTimeout', 'Date'] });
// The server: 202 with a job id; "queued" once, "running" until 9 polls have passed, then the report.
const page = installFakeDom({
  health: () => ({ ok: true, status: 200, body: { status: 'ok' } }),
  api: (path, calls) => {
    if (path.startsWith('api/check?')) return { status: 202, body: { schema_version: 1, ok: true, pending: true, job: JOB, state: 'queued' } };
    const polls = calls.filter(p => p.startsWith('api/job/')).length;
    if (polls < 9) return { status: 202, body: { schema_version: 1, ok: true, pending: true, job: JOB, state: 'running' } };
    return { status: 200, body: report };
  },
});
test.after(() => { page.restore(); mock.timers.reset(); });
const message = () => page.$('simulation-message').textContent;

test('the check starts at once and the page shows progress while it asks for the answer', async () => {
  await import('../js/app.js');
  await settle();
  assert.equal(page.$('source-label').textContent, 'Live API');
  page.$('check-form').dispatch('submit');
  await settle();
  // The start answered with an id: one request so far, and the card says what it waits for.
  assert.deepEqual(page.apiCalls().map(p => p.split('?')[0]), ['api/check']);
  assert.equal(message(), 'Waiting for the server to start this check…');
  assert.equal(page.$('skip-animation').textContent, 'Cancel');
  assert.equal(page.$('check-button').disabled, true);
  mock.timers.tick(2500); await settle();
  assert.equal(message(), 'Reading permissions and protections…');
  for (let i = 0; i < 2; i++) { mock.timers.tick(2500); await settle(); }
  assert.equal(message(), 'Reading permissions and protections…');  // 7.5 s: not yet "still reading"
  mock.timers.tick(2500); await settle();
  assert.equal(message(), 'Still reading: large repositories take longer… 10 s');
  assert.equal(page.$('report').hidden, true);
});

test('when the answer is ready the report plays; polling asked the same job, never started another check', async () => {
  for (let i = 0; i < 6 && page.$('simulation-copy').dataset.phase !== 'steps'; i++) { mock.timers.tick(2500); await settle(); }
  assert.equal(page.$('simulation-kind').textContent, 'Live check');
  for (let i = 0; i < 4000 && page.$('simulation-copy').dataset.phase !== 'done'; i++) { page.runFrames(1); if (!page.pending()) await settle(2); }
  assert.equal(page.$('simulation-copy').dataset.phase, 'done');
  assert.equal(page.$('report').hidden, false);
  assert.equal(page.$('form-error').hidden, true);
  const calls = page.apiCalls();
  assert.equal(calls.filter(p => p.startsWith('api/check?')).length, 1);
  assert.equal(calls.length, 10);  // the start and 9 polls: one every 2.5 s
  for (const path of calls.slice(1)) assert.equal(path, `api/job/${JOB}`);
});
