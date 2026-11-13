// Real-browser layout checks without a dependency: a local static server (node:http)
// and a headless Chromium driven over the DevTools protocol (Node's own WebSocket).
// Chromium comes from AJAR_CHROME, or from a Playwright browser cache when present. Extra shared
// libraries (for a machine without Chromium's system packages) come from AJAR_CHROME_LIBS, or from
// ~/.cache/ajar-chrome-libs when that folder exists. Without a working Chromium, the layout tests
// are skipped with the reason (the pure checks in stage.test.mjs still run).
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { existsSync, readdirSync, readFileSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir, homedir } from 'node:os';
import { join, extname, normalize } from 'node:path';
import { fileURLToPath } from 'node:url';

const SITE = fileURLToPath(new URL('..', import.meta.url));
const TYPES = { '.html': 'text/html', '.js': 'text/javascript', '.mjs': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml', '.webp': 'image/webp', '.png': 'image/png', '.woff2': 'font/woff2' };

export function findChrome() {
  if (process.env.AJAR_CHROME && existsSync(process.env.AJAR_CHROME)) return process.env.AJAR_CHROME;
  const cache = join(homedir(), '.cache', 'ms-playwright');
  if (!existsSync(cache)) return null;
  for (const dir of readdirSync(cache).sort().reverse()) {
    for (const rel of ['chrome-linux/headless_shell', 'chrome-linux/chrome']) {
      const path = join(cache, dir, rel);
      if ((dir.startsWith('chromium_headless_shell-') || dir.startsWith('chromium-')) && existsSync(path)) return path;
    }
  }
  return null;
}

function serveSite() {
  const server = createServer((req, res) => {
    const path = normalize(decodeURIComponent(new URL(req.url, 'http://x').pathname)).replace(/^(\.\.[/\\])+/, '');
    const file = join(SITE, path.endsWith('/') ? `${path}index.html` : path);
    if (!file.startsWith(SITE) || !existsSync(file)) { res.writeHead(404); res.end(); return; }
    res.writeHead(200, { 'Content-Type': TYPES[extname(file)] || 'application/octet-stream' });
    res.end(readFileSync(file));
  });
  return new Promise(resolve => server.listen(0, '127.0.0.1', () => resolve(server)));
}

export async function openBrowser() {
  const chrome = findChrome(); if (!chrome) return null;
  const server = await serveSite();
  const profile = mkdtempSync(join(tmpdir(), 'ajar-chrome-'));
  const libs = process.env.AJAR_CHROME_LIBS || join(homedir(), '.cache', 'ajar-chrome-libs');
  const env = existsSync(libs) ? { ...process.env, LD_LIBRARY_PATH: [libs, process.env.LD_LIBRARY_PATH].filter(Boolean).join(':') } : process.env;
  const proc = spawn(chrome, ['--headless', '--no-sandbox', '--disable-gpu', '--hide-scrollbars', '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'], env });
  const wsUrl = await new Promise((resolve, reject) => {
    let text = ''; const timer = setTimeout(() => reject(new Error('Chromium did not start')), 15000);
    proc.stderr.on('data', chunk => { text += chunk; const m = text.match(/ws:\/\/\S+/); if (m) { clearTimeout(timer); resolve(m[0]); } });
    proc.on('exit', () => reject(new Error(`Chromium exited: ${text.trim().split('\n')[0]}`)));
  }).catch(error => { proc.kill('SIGKILL'); server.close(); rmSync(profile, { recursive: true, force: true }); throw error; });
  const ws = new WebSocket(wsUrl);
  await new Promise((resolve, reject) => { ws.onopen = resolve; ws.onerror = reject; });
  let id = 0; const waiting = new Map(), listeners = [];
  ws.onmessage = event => {
    const msg = JSON.parse(event.data);
    if (msg.id && waiting.has(msg.id)) { const { resolve, reject } = waiting.get(msg.id); waiting.delete(msg.id); msg.error ? reject(new Error(msg.error.message)) : resolve(msg.result); }
    else listeners.forEach(fn => fn(msg));
  };
  const send = (method, params = {}, sessionId) => new Promise((resolve, reject) => { const n = ++id; waiting.set(n, { resolve, reject }); ws.send(JSON.stringify({ id: n, method, params, sessionId })); });
  const base = `http://127.0.0.1:${server.address().port}/`;

  async function page(width, height, path = '') {
    const { targetId } = await send('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await send('Target.attachToTarget', { targetId, flatten: true });
    const call = (method, params) => send(method, params, sessionId);
    await call('Page.enable'); await call('Runtime.enable');
    await call('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: width < 600 });
    const loaded = new Promise(resolve => listeners.push(msg => { if (msg.sessionId === sessionId && msg.method === 'Page.loadEventFired') resolve(); }));
    await call('Page.navigate', { url: base + path });
    await loaded;
    const evaluate = async (expression) => {
      const r = await call('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
      if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
      return r.result.value;
    };
    const screenshot = async () => Buffer.from((await call('Page.captureScreenshot', { format: 'png' })).data, 'base64');
    return { evaluate, screenshot, close: () => send('Target.closeTarget', { targetId }) };
  }
  async function close() {
    try { ws.close(); } catch { /* already closed */ }
    proc.kill('SIGKILL'); server.close();
    try { rmSync(profile, { recursive: true, force: true }); } catch { /* temp profile */ }
  }
  return { page, close };
}

// Measures the hero in the page: card, header, footer, fitted world and the protected
// scene box (sceneBounds in grid units, scaled like the world).
export const MEASURE = `(async () => {
  await document.fonts.ready;
  await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
  const { sceneBounds, layoutFor } = await import('./js/geometry.js');
  const { freeRegion } = await import('./js/stage-fit.js');
  const rect = el => { const r = el.getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height, right: r.right, bottom: r.bottom }; };
  const panel = document.querySelector('.hero-panel'), world = document.querySelector('#world');
  const w = world.getBoundingClientRect(), scale = w.width / 2880, b = sceneBounds(layoutFor(innerWidth));
  const box = { x: w.left + b.x * scale, y: w.top + b.y * scale, w: b.w * scale, h: b.h * scale };
  box.right = box.x + box.w; box.bottom = box.y + box.h;
  const actors = [...document.querySelectorAll('.actor-anchor .actor')].map(rect);
  return { view: { w: innerWidth, h: innerHeight }, doc: { h: document.documentElement.scrollHeight, w: document.documentElement.scrollWidth },
    panel: rect(panel), panelScroll: { h: panel.scrollHeight, client: panel.clientHeight },
    header: rect(document.querySelector('.site-header')), footer: rect(document.querySelector('.hero-footer')),
    box, actors, region: freeRegion(document.querySelector('.hero'), panel, document.querySelector('.site-header'), document.querySelector('.hero-footer'), innerWidth >= 761), steps: document.querySelector('.hero .how-steps') ? rect(document.querySelector('.hero .how-steps')) : null };
})()`;
