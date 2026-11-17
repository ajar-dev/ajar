// A live check that ends badly on the server, or that the page cannot follow: each case ends with a clear
// message and the offer of the saved demo, never an endless wait. Own file: app.js runs once per process.
import test, { mock } from 'node:test';
import assert from 'node:assert/strict';
import { installFakeDom } from './fake-dom.mjs';

const settle = async (n = 20) => { for (let i = 0; i < n; i++) await new Promise(resolve => setImmediate(resolve)); };
const JOB = 'Zx3kQ9_wLm2PpR7tUu0AaB';
const pendingBody = { schema_version: 1, ok: true, pending: true, job: JOB, state: 'running' };
const errorBody = (kind, message = 'x') => ({ schema_version: 1, ok: false, error: { kind, message } });
mock.timers.enable({ apis: ['setTimeout', 'Date'] });
// What the fake server does depends on the repository asked for.
const behaviour = {
  'acme-demo/too-long': () => ({ status: 504, body: errorBody('timeout') }),
  'acme-demo/restarted': () => ({ status: 410, body: errorBody('job_lost') }),
  'acme-demo/gone-offline': () => { throw new TypeError('Failed to fetch'); },
  'acme-demo/flaky': (n) => { if (n < 3) throw new TypeError('Failed to fetch'); return { status: 504, body: errorBody('timeout') }; },
  'acme-demo/crash': () => ({ status: 500, body: errorBody('internal_error') }),
  'acme-demo/html': () => ({ status: 504 }),
};
let repo = null, jobPolls = 0;
const page = installFakeDom({
  health: () => ({ ok: true, status: 200, body: { status: 'ok' } }),
  api: (path) => {
    if (path.startsWith('api/check?')) {
      repo = decodeURIComponent(new URLSearchParams(path.split('?')[1]).get('repo')); jobPolls = 0;
      if (repo === 'acme-demo/limit') return { status: 429, body: errorBody('too_many_requests') };
      return { status: 202, body: pendingBody };
    }
    return behaviour[repo](++jobPolls);
  },
});
test.after(() => { page.restore(); mock.timers.reset(); });
const error = () => page.$('form-error');
async function check(name, polls) {
  page.$('repo').value = name;
  page.$('check-form').dispatch('submit');
  await settle();
  for (let i = 0; i < polls; i++) { mock.timers.tick(2500); await settle(); }
}

test('the server ended the check with a timeout: the page says so and offers the saved demo', async () => {
  await import('../js/app.js');
  await settle();
  await check('acme-demo/too-long', 1);
  assert.equal(error().hidden, false);
  assert.match(error().textContent, /The check took too long on the server\. No access conclusion was drawn/);
  assert.match(error().textContent, /Open a saved demo check instead/);
  assert.equal(page.$('check-button').disabled, false);
  assert.equal(page.$('report').hidden, true);
});

test('the server restarted in the middle: a clear error, and the check can be started again', async () => {
  await check('acme-demo/restarted', 1);
  assert.match(error().textContent, /This check was lost: the server restarted or the result expired\. Start it again/);
  assert.equal(page.$('check-button').disabled, false);
  assert.equal(jobPolls, 1);  // no more questions after the error
  mock.timers.tick(30000); await settle();
  assert.equal(jobPolls, 1);
});

test('a request that fails is tried again, three failures in a row end the wait', async () => {
  await check('acme-demo/gone-offline', 3);
  assert.match(error().textContent, /could not connect/);
  assert.equal(jobPolls, 3);
  mock.timers.tick(30000); await settle();
  assert.equal(jobPolls, 3);
  await check('acme-demo/flaky', 3);  // two failures, then the answer: not a connection error
  assert.match(error().textContent, /took too long on the server/);
  assert.equal(jobPolls, 3);
});

test('an error of the server and an error page that is not an Ajar answer are both short messages', async () => {
  await check('acme-demo/crash', 1);
  assert.match(error().textContent, /The check could not finish on the server\. No access conclusion or recommendation was produced/);
  await check('acme-demo/html', 1);
  assert.match(error().textContent, /The check could not finish\. No access conclusion or recommendation was produced/);
});

test('a refused start never polls', async () => {
  const before = page.apiCalls().length;
  await check('acme-demo/limit', 0);
  assert.match(error().textContent, /Too many checks in the last minute/);
  assert.equal(page.apiCalls().length, before + 1);
});
