// The page when the server never answers: "Waking up the server…" for 25 s, then the saved demo
// with its usual honest text. Own file: app.js runs once per process.
import test, { mock } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { installFakeDom } from './fake-dom.mjs';
import { sourceLine } from '../js/analysis.js';

const settle = async (n = 20) => { for (let i = 0; i < n; i++) await new Promise(resolve => setImmediate(resolve)); };
const read = name => JSON.parse(readFileSync(new URL(`../mock/${name}.json`, import.meta.url)));
mock.timers.enable({ apis: ['setTimeout', 'Date'] });
const page = installFakeDom({ files: { 'mock/demo-autorelease.json': read('demo-autorelease') },
  health: () => { throw new TypeError('Failed to fetch'); } });
test.after(() => { page.restore(); mock.timers.reset(); });

test('the server never answers: the saved demo after 25 seconds', async () => {
  await import('../js/app.js');
  await settle();
  assert.equal(page.$('source-label').textContent, 'Waking up the server…');
  assert.equal(page.$('source-line').textContent, sourceLine('mock'));
  let waited = 0;
  while (page.$('source-label').textContent === 'Waking up the server…' && waited < 40000) {
    mock.timers.tick(500); waited += 500; await settle(5);
  }
  assert.equal(page.$('source-label').textContent, 'Saved demo');
  assert.equal(page.$('source-line').textContent, sourceLine('mock'));
  assert.ok(waited >= 24000 && waited <= 26000, `gave up after ${waited} ms`);
  assert.ok(page.healthCalls() > 2);
  assert.equal(page.$('demo-switch').getAttribute('aria-label'), 'Try the manual-release demo');
});
