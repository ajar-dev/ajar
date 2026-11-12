// The page on a waking server: the second /api/health try answers, so the badge goes from
// "Waking up the server…" to "Live API". Own file: app.js runs once per process.
import test, { mock } from 'node:test';
import assert from 'node:assert/strict';
import { installFakeDom } from './fake-dom.mjs';

const settle = async (n = 20) => { for (let i = 0; i < n; i++) await new Promise(resolve => setImmediate(resolve)); };
mock.timers.enable({ apis: ['setTimeout', 'Date'] });
const page = installFakeDom({ health: attempt => { if (attempt === 0) throw new TypeError('Failed to fetch'); return { ok: true, status: 200, body: { status: 'ok' } }; } });
test.after(() => { page.restore(); mock.timers.reset(); });

test('the server answers on the second try: Live API', async () => {
  await import('../js/app.js');
  await settle();
  assert.equal(page.$('source-label').textContent, 'Waking up the server…');
  const demoLine = page.$('source-line').textContent;
  mock.timers.tick(1500);
  await settle();
  assert.equal(page.$('source-label').textContent, 'Live API');
  assert.notEqual(page.$('source-line').textContent, demoLine);
  assert.equal(page.$('demo-switch'), null);
  assert.equal(page.healthCalls(), 2);
});
