// The real page in a headless Chromium (tests/browser-harness.mjs): the start screen fits
// 1366x768 with no scrolling, and the protected scene box (every character position, see
// stage.test.mjs) never sits under the card, the header or the footer, before and after a check.
import test from 'node:test';
import assert from 'node:assert/strict';
import { openBrowser, MEASURE } from './browser-harness.mjs';

let browser = null, reason = '';
try { browser = await openBrowser(); if (!browser) reason = 'no Chromium found (set AJAR_CHROME)'; }
catch (error) { reason = error.message; }
test.after(() => browser?.close());
const skip = browser ? false : `layout checks skipped: ${reason}`;

const overlaps = (a, b) => a.x < b.right - 0.5 && b.x < a.right - 0.5 && a.y < b.bottom - 0.5 && b.y < a.bottom - 0.5;
function checkScene(m, label) {
  const { box, region, panel, header, footer } = m;
  assert.ok(!overlaps(box, panel), `${label}: scene box under the card ${JSON.stringify({ box, panel })}`);
  assert.ok(box.y >= header.bottom - 0.5 || box.x >= header.right, `${label}: scene box under the header`);
  assert.ok(box.bottom <= footer.y + 0.5, `${label}: scene box under the footer (legend included)`);
  assert.ok(box.x >= region.x - 1 && box.y >= region.y - 1 && box.right <= region.x + region.w + 1 && box.bottom <= region.y + region.h + 1, `${label}: scene box outside the free region`);
  assert.ok(panel.bottom <= footer.y + 0.5, `${label}: card runs into the footer`);
  assert.ok(m.panelScroll.h <= m.panelScroll.client + 1, `${label}: the card scrolls inside (${m.panelScroll.h} > ${m.panelScroll.client})`);
}
const finishCheck = role => `(async () => {
  document.querySelector('button[data-role="${role}"]').click();
  document.querySelector('#check-form').requestSubmit();
  const copy = document.querySelector('#simulation-copy'), wait = () => new Promise(r => setTimeout(r, 40));
  for (let i = 0; i < 250 && copy.dataset.phase !== 'steps' && copy.dataset.phase !== 'done'; i++) await wait();
  if (copy.dataset.phase === 'steps') document.querySelector('#skip-animation').click();
  for (let i = 0; i < 250 && copy.dataset.phase !== 'done'; i++) await wait();
  await new Promise(r => setTimeout(r, 700)); scrollTo(0, 0);
  return copy.dataset.phase;
})()`;

test('the start screen fits 1366x768 with no scrolling, the 3 steps and the AI entry visible', { skip }, async () => {
  const page = await browser.page(1366, 768);
  const m = await page.evaluate(MEASURE);
  assert.ok(m.doc.h <= m.view.h && m.doc.w <= m.view.w, `page scrolls: ${JSON.stringify(m.doc)}`);
  assert.ok(m.steps && m.steps.h <= 24, 'the 3-step strip is one line');
  const visible = await page.evaluate(`[...document.querySelectorAll('.how-steps li, .shortcuts-title, [data-open=history], [data-open=requests], .scene-legend span')].map(el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.bottom <= innerHeight && r.right <= innerWidth; })`);
  assert.equal(visible.length, 9); assert.ok(visible.every(Boolean), 'steps, AI entry and legend on screen');
  checkScene(m, '1366x768 start');
  await page.close();
});

test('no character area sits under the card, header or footer on common screens', { skip }, async () => {
  for (const [w, h] of [[1280, 720], [1440, 900], [1528, 698], [1920, 1080], [390, 844]]) {
    const page = await browser.page(w, h);
    checkScene(await page.evaluate(MEASURE), `${w}x${h} start`);
    await page.close();
  }
});

test('at the end of a check the summary and report link are in the card, and the scene stays clear', { skip }, async () => {
  for (const [w, h, role] of [[1366, 768, 'write'], [1366, 768, 'read'], [1280, 720, 'maintain'], [390, 844, 'write']]) {
    const page = await browser.page(w, h);
    assert.equal(await page.evaluate(finishCheck(role)), 'done');
    const m = await page.evaluate(MEASURE);
    checkScene(m, `${w}x${h} ${role} done`);
    const link = await page.evaluate(`(() => { const a = document.querySelector('#view-report'), r = a.getBoundingClientRect(), p = document.querySelector('.hero-panel').getBoundingClientRect(); return { hidden: a.hidden, inside: r.top >= p.top && r.bottom <= p.bottom, dialogs: document.querySelectorAll('dialog[open]').length }; })()`);
    assert.deepEqual(link, { hidden: false, inside: true, dialogs: 0 }, `${w}x${h} ${role}: report link in the card, no modal`);
    await page.close();
  }
});
