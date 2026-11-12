// The real page in a headless Chromium (tests/browser-harness.mjs): the start screen fits
// 1366x768 with no scrolling, and the protected scene box (every character position, see
// stage.test.mjs) never sits under the card, the header or the footer, before and after a check.
import test from 'node:test';
import assert from 'node:assert/strict';
import { openBrowser, MEASURE } from './browser-harness.mjs';
import { TAGS, SCREENS } from './tag-sizes.mjs';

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
  const visible = await page.evaluate(`[...document.querySelectorAll('.how-steps li, .shortcuts-title, [data-open=history], [data-open=requests], .source-line')].map(el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.bottom <= innerHeight && r.right <= innerWidth; })`);
  assert.equal(visible.length, 7); assert.ok(visible.every(Boolean), 'steps, AI entry and the source line on screen');
  // The start screen keeps to the essentials: no scene legend, one honesty line.
  assert.equal(await page.evaluate(`document.querySelectorAll('.hero .scene-legend, .hero .honesty-line, .hero .hero-principle').length`), 0);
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

// Text sizes: nothing informative under 13 px; body copy at least 16 px on desktop and 15 px on a phone.
const TEXT_SIZES = `(() => {
  const body = '.hero-deck, .simulation-log li, .simulation-detail, .report-lead, .analysis-summary, .section-heading>p, .role-list>li, .change-item>p:not([class]), .residual-section>p:last-child, .unknown-section p:not([class]), .evidence-section>p, .about-steps p, .dialog-deck, .case-panel>p:not([class]), .scene-legend li, .panel-votes, .panel-signals li, .ai-card';
  const shown = el => { const r = el.getBoundingClientRect(), cs = getComputedStyle(el); return r.width > 1 && r.height > 1 && cs.visibility !== 'hidden' && cs.clip === 'auto' && cs.clipPath === 'none' && !el.closest('[hidden]'); };
  const small = [], thin = [];
  for (const el of document.querySelectorAll('body *')) {
    if (!shown(el) || el.closest('svg') || el.closest('.actor-anchor, .door-symbol')) continue;
    const own = [...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim());
    if (!own) continue;
    const size = parseFloat(getComputedStyle(el).fontSize);
    if (size < 13) small.push(el.className + ' ' + size + ' ' + el.textContent.trim().slice(0, 30));
  }
  for (const el of document.querySelectorAll(body)) if (shown(el)) thin.push([el.className || el.tagName, parseFloat(getComputedStyle(el).fontSize)]);
  return { small, body: thin };
})()`;
test('text sizes: nothing under 13 px, body copy at least 16 px (15 px on a phone), in the scene, report and dialogs', { skip }, async () => {
  for (const [w, h] of [[1366, 768], [390, 844]]) {
    const min = w < 600 ? 15 : 16, page = await browser.page(w, h);
    const check = (r, label) => {
      assert.deepEqual(r.small, [], `${w}x${h} ${label}: text under 13 px`);
      for (const [cls, size] of r.body) assert.ok(size >= min, `${w}x${h} ${label}: ${cls} is ${size} px`);
    };
    check(await page.evaluate(TEXT_SIZES), 'start');
    await page.evaluate(`(async () => { document.querySelector('#check-form').requestSubmit(); await new Promise(r => setTimeout(r, 4000)); })()`);
    check(await page.evaluate(TEXT_SIZES), 'during the check');
    assert.equal(await page.evaluate(finishCheck('write')), 'done');
    await page.evaluate(`document.querySelectorAll('#report details').forEach(d => d.open = true)`);
    check(await page.evaluate(TEXT_SIZES), 'result and report');
    for (const open of ['about', 'history', 'requests']) {
      await page.evaluate(`(async () => { document.querySelectorAll('dialog[open]').forEach(d => d.close()); document.querySelector('[data-open=${open}]').click(); await new Promise(r => setTimeout(r, 400)); document.querySelectorAll('dialog[open] details').forEach(d => d.open = true); })()`);
      check(await page.evaluate(TEXT_SIZES), `${open} dialog`);
    }
    await page.close();
  }
});

// Name tags (tests/tags.test.mjs checks every frame with these sizes and scales): the page
// draws tags no larger, and the world no smaller, than tests/tag-sizes.mjs says.
const TAG_STATE = `(() => ({ scale: document.querySelector('#world').getBoundingClientRect().width / 2880,
  tags: [...document.querySelectorAll('.actor-label')].map(e => [e.offsetWidth, e.offsetHeight]) }))()`;
test('name tags and world scale match the sizes the every-frame tag test uses', { skip }, async () => {
  for (const [w, h, idle, run, done] of SCREENS) {
    const page = await browser.page(w, h), size = TAGS[w <= 600 ? 'narrow' : 'wide'];
    const fits = (state, s, scale, label) => {
      assert.ok(state.scale >= scale - .002, `${w}x${h} ${label}: world scale ${state.scale.toFixed(3)} < ${scale}`);
      state.tags.forEach(([tw, th], i) => assert.ok(tw <= s.w[i] && th <= s.h, `${w}x${h} ${label}: tag ${i} is ${tw}x${th}`));
    };
    await page.evaluate(MEASURE);
    fits(await page.evaluate(TAG_STATE), size, idle, 'start');
    await page.evaluate(`(async () => { document.querySelector('#check-form').requestSubmit(); await new Promise(r => setTimeout(r, 3000)); })()`);
    fits(await page.evaluate(TAG_STATE), size, run, 'during the check');
    assert.equal(await page.evaluate(finishCheck('write')), 'done');
    fits(await page.evaluate(TAG_STATE), size.inside, done, 'result');
    // In the vault the tags stay readable: none under another tag or a door caption.
    const covered = await page.evaluate(`(() => {
      const touch = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
      const tags = [...document.querySelectorAll('.actor-label')].filter(t => +getComputedStyle(t).opacity > .1).map(t => t.getBoundingClientRect());
      const captions = [...document.querySelectorAll('.door-button>span')].map(c => c.getBoundingClientRect());
      return { shown: tags.length, covered: tags.filter((t, i) => captions.some(c => touch(t, c)) || tags.some((u, j) => j !== i && touch(t, u))).length };
    })()`);
    assert.deepEqual(covered, { shown: 3, covered: 0 }, `${w}x${h}: tags in the vault`);
    await page.close();
  }
});
test('during a whole Write check on 1280x720, no two visible name tags overlap in any painted frame', { skip }, async () => {
  const page = await browser.page(1280, 720);
  await page.evaluate(MEASURE);
  const found = await page.evaluate(`(async () => {
    document.querySelector('#check-form').requestSubmit();
    const copy = document.querySelector('#simulation-copy'), found = [];
    const touch = (a, b) => a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
    for (let i = 0; i < 3000 && copy.dataset.phase !== 'done'; i++) {
      await new Promise(r => requestAnimationFrame(r));
      const tags = [...document.querySelectorAll('.actor')].map(el => { const tag = el.querySelector('.actor-label'); return { r: tag.getBoundingClientRect(), seen: +getComputedStyle(el).opacity * +getComputedStyle(tag).opacity }; });
      for (let a = 0; a < 3; a++) for (let b = a + 1; b < 3; b++) if (tags[a].seen > .1 && tags[b].seen > .1 && touch(tags[a].r, tags[b].r)) found.push(a + '/' + b + ' at frame ' + i);
    }
    return { found, done: copy.dataset.phase };
  })()`);
  assert.equal(found.done, 'done');
  assert.deepEqual(found.found, []);
  await page.close();
});
