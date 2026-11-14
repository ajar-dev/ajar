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

// Words a visitor sees on the start screen: every visible text node in the viewport, except
// the role names (picker and door captions) and the text in the field. Tokens with a letter
// or a digit count; arrows and separators do not.
export const VISIBLE_WORDS = `(() => {
  const seen = el => {
    for (let e = el; e && e !== document.documentElement; e = e.parentElement) {
      const cs = getComputedStyle(e);
      if (e.hidden || cs.display === 'none' || cs.visibility === 'hidden' || +cs.opacity < .05 || cs.clip !== 'auto' && cs.position === 'absolute') return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 1 && r.height > 1 && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;
  };
  const words = [], walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    const el = n.parentElement;
    if (!el || el.closest('script, style, dialog, .role-picker, .door-button, svg') || !seen(el)) continue;
    words.push(...n.textContent.split(/\\s+/).filter(w => /[\\p{L}\\p{N}]/u.test(w)));
  }
  return words;
})()`;

test('the start screen fits 1366x768 with no scrolling, the AI links and the source line visible', { skip }, async () => {
  const page = await browser.page(1366, 768);
  const m = await page.evaluate(MEASURE);
  assert.ok(m.doc.h <= m.view.h && m.doc.w <= m.view.w, `page scrolls: ${JSON.stringify(m.doc)}`);
  const visible = await page.evaluate(`[...document.querySelectorAll('[data-open=history], [data-open=requests], .source-line, #check-button, .role-picker')].map(el => { const r = el.getBoundingClientRect(); return r.width > 0 && r.bottom <= innerHeight && r.right <= innerWidth; })`);
  assert.equal(visible.length, 5); assert.ok(visible.every(Boolean), 'the field, the roles, the AI links and the source line on screen');
  // The start screen keeps to the essentials: no steps strip (it is in "How it works"), no legend.
  assert.equal(await page.evaluate(`document.querySelectorAll('.hero .how-steps, .hero .scene-legend, .hero .honesty-line, .hero .hero-principle, .hero .shortcuts-title').length`), 0);
  assert.equal(await page.evaluate(`[...document.querySelectorAll('#shortcuts .text-button')].map(b => b.textContent.trim()).join(' · ')`), 'Replay the XZ case · See how 3 AIs read a request');
  checkScene(m, '1366x768 start');
  await page.close();
});

test('the start screen shows at most 35 words at 1366x768 (role names and the field text aside)', { skip }, async () => {
  const page = await browser.page(1366, 768);
  await page.evaluate(MEASURE);
  const words = await page.evaluate(VISIBLE_WORDS);
  assert.ok(words.length <= 35, `${words.length} words: ${words.join(' ')}`);
  assert.ok(words.length >= 20, `the count found too little (${words.join(' ')}): is the test still reading the page?`);
  await page.close();
});

test('during the check the card shows one narration line at a time, with a counter; the full list is in the report', { skip }, async () => {
  for (const [w, h] of [[1366, 768], [390, 844]]) {
    const page = await browser.page(w, h);
    await page.evaluate(MEASURE);
    const mid = await page.evaluate(`(async () => {
      document.querySelector('#check-form').requestSubmit();
      await new Promise(r => setTimeout(r, 6000));
      const msg = document.querySelector('#simulation-message'), r = msg.getBoundingClientRect(), p = document.querySelector('.hero-panel').getBoundingClientRect();
      return { phase: document.querySelector('#simulation-copy').dataset.phase, lines: document.querySelectorAll('.hero-panel li').length,
        count: document.querySelector('#simulation-count').textContent, size: parseFloat(getComputedStyle(msg).fontSize),
        inside: r.top >= p.top && r.bottom <= p.bottom, text: msg.textContent };
    })()`);
    assert.equal(mid.phase, 'steps', `${w}x${h}`);
    assert.equal(mid.lines, 0, `${w}x${h}: no list in the card`);
    assert.match(mid.count, /^\d+ of \d+$/, `${w}x${h}: counter`);
    assert.ok(mid.size >= (w < 600 ? 18 : 20), `${w}x${h}: the line is large (${mid.size} px)`);
    assert.ok(mid.inside && mid.text.length > 3, `${w}x${h}: the line is in the card`);
    assert.equal(await page.evaluate(finishCheck('write')), 'done');
    const end = await page.evaluate(`({ count: document.querySelector('#simulation-count').textContent, list: document.querySelectorAll('#checked-list li').length,
      report: !document.querySelector('#report').hidden, title: document.querySelector('#checked-title').textContent })`);
    assert.deepEqual({ count: end.count, report: end.report, title: end.title }, { count: '', report: true, title: 'What we checked' });
    assert.ok(end.list >= 5, `${w}x${h}: the report lists every line (${end.list})`);
    await page.close();
  }
});

test('light theme: cream card, warm dark text, no dark surfaces, one accent on the main button', { skip }, async () => {
  const page = await browser.page(1366, 768);
  await page.evaluate(MEASURE);
  const t = await page.evaluate(`(() => {
    const rgb = s => s.match(/[\\d.]+/g).map(Number), lum = ([r, g, b]) => (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
    const bg = el => rgb(getComputedStyle(el).backgroundColor), fg = el => rgb(getComputedStyle(el).color);
    const panel = document.querySelector('.hero-panel'), h1 = document.querySelector('.hero h1'), button = document.querySelector('#check-button');
    return { card: lum(bg(panel)), text: lum(fg(h1)), textRgb: fg(h1), radius: parseFloat(getComputedStyle(panel).borderTopLeftRadius),
      shadow: getComputedStyle(panel).boxShadow !== 'none', button: bg(button), scheme: getComputedStyle(document.documentElement).colorScheme,
      body: lum(bg(document.body)), report: lum(bg(document.querySelector('#report'))), dialog: lum(bg(document.querySelector('#about-dialog'))) };
  })()`);
  assert.ok(t.card > 0.9 && t.body > 0.85 && t.report > 0.9 && t.dialog > 0.9, `light surfaces ${JSON.stringify(t)}`);
  assert.ok(t.text < 0.25 && t.textRgb.slice(0, 3).some(v => v > 0) && t.textRgb[0] > t.textRgb[2], `warm dark text, not pure black ${t.textRgb}`);
  assert.ok(t.radius >= 20 && t.shadow, 'round corners and a soft shadow');
  assert.ok(t.button[0] > 200 && t.button[1] > 110 && t.button[1] < 170 && t.button[2] < 90, `warm amber button ${t.button}`);
  assert.equal(t.scheme, 'light');
  await page.close();
});

test('scene: the late-afternoon layers load from assets/scene/ and the low sun casts its long shadows', { skip }, async () => {
  const page = await browser.page(1366, 768);
  await page.evaluate(MEASURE);
  const p = await page.evaluate(`({ layers: [...document.querySelectorAll('.scene-layer')].map(i => new URL(i.src).pathname), doors: [...document.querySelectorAll('.door-image')].map(i => new URL(i.src).pathname), shadow: getComputedStyle(document.querySelector('.long-shadow')).display, palette: document.documentElement.dataset.palette })`);
  assert.equal(p.layers.length, 3);
  assert.ok(p.doors.length > 0);
  for (const src of [...p.layers, ...p.doors]) assert.match(src, /^\/assets\/scene\/[\w-]+\.webp$/);
  assert.notEqual(p.shadow, 'none');
  assert.equal(p.palette, undefined);
  await page.close();
});

test('alert: when the role reaches the vault the whole scene turns bright red', { skip }, async () => {
  const page = await browser.page(1366, 768);
  await page.evaluate(MEASURE);
  assert.equal(await page.evaluate(finishCheck('write')), 'done');
  await page.evaluate(`new Promise(r => setTimeout(r, 1600))`);
  const a = await page.evaluate(`(() => { const w = getComputedStyle(document.querySelector('.tone-wash')); return { tone: document.querySelector('.hero').dataset.tone, color: w.backgroundColor, opacity: +w.opacity, blend: w.mixBlendMode }; })()`);
  const [r, g, b] = a.color.match(/\d+/g).map(Number);
  assert.equal(a.tone, 'alert');
  assert.ok(r > 180 && g < 90 && b < 90 && a.opacity >= 0.6, `bright red wash ${JSON.stringify(a)}`);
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
  const body = '.hero-deck, .checked-list li, .simulation-detail, .story, .advice, .advice-steps li, .apply-note, .role-grid tbody th, .grid-note, .section-heading>p, .role-list>li, .change-item>p:not([class]), .residual-section>p:last-child, .unknown-section p:not([class]), .evidence-section>p, .about-steps p, .dialog-deck, .case-panel>p:not([class]), .scene-legend li, .panel-votes, .panel-signals li, .ai-card';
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

test('report: technical details start collapsed, and a glossary explanation stays on screen when tapped', { skip }, async () => {
  for (const [w, h] of [[1366, 768], [390, 844]]) {
    const page = await browser.page(w, h);
    assert.equal(await page.evaluate(finishCheck('write')), 'done');
    const r = await page.evaluate(`(async () => {
      const details = document.querySelector('#technical-details'), list = document.querySelector('#checked-list');
      const out = { open: details.open, listShown: list.checkVisibility(), tips: [] };
      for (const word of document.querySelectorAll('#report .term-word')) {
        word.scrollIntoView({ block: 'center' }); word.click(); await new Promise(r => setTimeout(r, 30));
        const t = word.nextElementSibling.getBoundingClientRect();
        out.tips.push({ text: word.textContent, shown: t.height > 0, left: t.left, right: t.right, docW: document.documentElement.scrollWidth });
        word.click(); word.blur();
      }
      return out;
    })()`);
    assert.equal(r.open, false, `${w}x${h}: technical details collapsed`);
    assert.equal(r.listShown, false, `${w}x${h}: the full check list is inside the collapsed details`);
    assert.ok(r.tips.length >= 3, `${w}x${h}: glossary terms on the main report`);
    for (const t of r.tips) assert.ok(t.shown && t.left >= 0 && t.right <= w && t.docW <= w, `${w}x${h}: tip for "${t.text}" ${JSON.stringify(t)}`);
    await page.close();
  }
});
