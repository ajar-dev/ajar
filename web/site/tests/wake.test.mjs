// The wait for a sleeping server (js/wake.js), with a fake clock: no real waiting.
import test from 'node:test';
import assert from 'node:assert/strict';
import { waitForServer } from '../js/wake.js';

const settings = { url: '/api/health', healthTimeoutMs: 3000, wakeTotalMs: 25000, wakeAttemptMs: 8000, wakeRetryMs: 1500 };
// answers[i] is the i-th answer: 'ok', a status number, 'throw' (no connection) or 'hang' (no answer
// before the try's own time limit).
function harness(answers) {
  let clock = 0; const calls = [], events = [];
  const fetch = async (url, { signal }) => {
    const answer = answers[Math.min(calls.length, answers.length - 1)];
    calls.push({ at: clock, url, limit: signal });
    if (answer === 'throw') throw new TypeError('Failed to fetch');
    if (answer === 'hang') { clock += signal; throw new DOMException('timeout', 'TimeoutError'); }
    if (answer === 'ok') return { ok: true, status: 200, json: async () => ({ status: 'ok' }) };
    return { ok: false, status: answer, json: async () => { throw new SyntaxError('html'); } };
  };
  const run = (extra = {}) => waitForServer({ ...settings, fetch, now: () => clock, sleep: async ms => { clock += ms; }, timeout: ms => ms,
    onWaking: () => events.push(`waking@${clock}`), ...extra });
  return { run, calls, events, time: () => clock };
}

test('a server that answers at once: Live, and no waking message', async () => {
  const h = harness(['ok']);
  assert.equal(await h.run(), true);
  assert.equal(h.calls.length, 1);
  assert.deepEqual(h.events, []);
});

test('a server that answers on the second try: Live, after the waking message', async () => {
  const h = harness(['hang', 'ok']);
  assert.equal(await h.run(), true);
  assert.equal(h.calls.length, 2);
  assert.deepEqual(h.events, ['waking@3000']);
});

test('a server that never answers: gives up after 25 seconds in all', async () => {
  for (const answer of ['throw', 502, 503, 'hang']) {
    const h = harness([answer]);
    assert.equal(await h.run(), false, String(answer));
    assert.deepEqual(h.events.length, 1);
    assert.ok(h.time() <= 25000, `${JSON.stringify(answer)} waited ${h.time()} ms`);
    assert.ok(h.time() >= 24000, `${JSON.stringify(answer)} gave up early, at ${h.time()} ms`);
    assert.ok(h.calls.length >= 3, JSON.stringify(answer));
  }
});

test('timeouts stay inside the 25 seconds', async () => {
  const h = harness(['hang']);
  assert.equal(await h.run(), false);
  assert.equal(h.time(), 25000);
  assert.equal(h.calls[0].limit, 3000);
  assert.ok(h.calls.slice(1).every(call => call.limit <= 8000 && call.at + call.limit <= 25000));
});

test('a 404 is a plain static host: the saved demo at once, no waking message', async () => {
  const h = harness([404]);
  assert.equal(await h.run(), false);
  assert.equal(h.calls.length, 1);
  assert.deepEqual(h.events, []);
});

test('choosing a source by hand stops the wait', async () => {
  let chosen = false;
  const h = harness(['throw']);
  const result = await h.run({ sleep: async () => { chosen = true; }, stop: () => chosen });
  assert.equal(result, false);
  assert.equal(h.calls.length, 1);
});
