// Cancel while a check runs on the server, and the page's own time limit. Own file: app.js runs once per process.
import test, { mock } from 'node:test';
import assert from 'node:assert/strict';
import { installFakeDom } from './fake-dom.mjs';
import { config } from '../js/config.js';

const settle = async (n = 20) => { for (let i = 0; i < n; i++) await new Promise(resolve => setImmediate(resolve)); };
mock.timers.enable({ apis: ['setTimeout', 'Date'] });
// A server whose checks never end.
const page = installFakeDom({
  health: () => ({ ok: true, status: 200, body: { status: 'ok' } }),
  api: () => ({ status: 202, body: { schema_version: 1, ok: true, pending: true, job: 'Zx3kQ9_wLm2PpR7tUu0AaB', state: 'running' } }),
});
test.after(() => { page.restore(); mock.timers.reset(); });
const jobCalls = () => page.apiCalls().filter(p => p.startsWith('api/job/')).length;
const error = () => page.$('form-error');

test('Cancel ends the wait at once: no more questions, a short message, and a new check can start', async () => {
  await import('../js/app.js');
  await settle();
  page.$('repo').value = 'acme-demo/slow';
  page.$('check-form').dispatch('submit');
  await settle();
  for (let i = 0; i < 2; i++) { mock.timers.tick(2500); await settle(); }
  assert.equal(jobCalls(), 2);
  assert.equal(page.$('skip-animation').textContent, 'Cancel');
  page.$('skip-animation').click();
  await settle();
  assert.equal(error().textContent.startsWith('Check cancelled. No result was produced.'), true);
  assert.equal(page.$('check-button').disabled, false);
  assert.equal(page.$('report').hidden, true);
  mock.timers.tick(60000); await settle();
  assert.equal(jobCalls(), 2);
  // Start again: a new check, a new wait.
  page.$('check-form').dispatch('submit');
  await settle();
  assert.equal(page.apiCalls().filter(p => p.startsWith('api/check?')).length, 2);
  assert.equal(page.$('check-button').disabled, true);
});

test('a check that never ends stops at the time limit, with a clear message', async () => {
  const before = jobCalls();
  for (let waited = 0; waited < config.timeoutMs; waited += 2500) { mock.timers.tick(2500); await settle(5); }
  await settle();
  assert.match(error().textContent, /The check took too long\. No access conclusion was drawn\. Please try again\./);
  assert.equal(page.$('check-button').disabled, false);
  const after = jobCalls();
  assert.ok(after > before);
  mock.timers.tick(60000); await settle();
  assert.equal(jobCalls(), after);
});
