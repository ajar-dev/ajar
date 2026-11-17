// A minimal fake DOM, just enough to load js/app.js and js/scene.js in Node with no
// dependency. It parses the real index.html (and markup inserted at runtime) into
// plain element objects and supports the simple selectors the site uses.
// Not a test file itself: tests/browser-modules.test.mjs uses it.
import { readFileSync } from 'node:fs';
import { catalog, frame } from '../js/animation-catalog.js';

const VOID = new Set(['meta', 'link', 'input', 'img', 'br', 'hr', 'source', 'area', 'base', 'col', 'embed', 'wbr']);
const camel = s => s.replace(/-([a-z])/g, (_, c) => c.toUpperCase());

class Style {
  setProperty(k, v) { this[k] = String(v); }
  getPropertyValue(k) { return this[k] ?? ''; }
  removeProperty(k) { delete this[k]; }
}
class ClassList {
  constructor(el) { this.el = el; }
  get set() { return new Set((this.el.attrs.class || '').split(/\s+/).filter(Boolean)); }
  write(set) { this.el.attrs.class = [...set].join(' '); }
  add(...c) { const s = this.set; c.forEach(x => s.add(x)); this.write(s); }
  remove(...c) { const s = this.set; c.forEach(x => s.delete(x)); this.write(s); }
  toggle(c, force) { const s = this.set, on = force ?? !s.has(c); on ? s.add(c) : s.delete(c); this.write(s); return on; }
  contains(c) { return this.set.has(c); }
}
export class FakeElement {
  constructor(tag, doc) {
    this.tagName = tag.toUpperCase(); this.localName = tag.toLowerCase(); this.ownerDocument = doc;
    this.attrs = {}; this.children = []; this.parentNode = null; this.style = new Style(); this.listeners = {};
    this.classList = new ClassList(this); this._text = ''; this.scrollTop = 0; this.scrollHeight = 0;
    const el = this;
    this.dataset = new Proxy({}, {
      get: (_, k) => typeof k === 'string' ? el.attrs[`data-${k.replace(/[A-Z]/g, c => `-${c.toLowerCase()}`)}`] : undefined,
      set: (_, k, v) => { el.attrs[`data-${k.replace(/[A-Z]/g, c => `-${c.toLowerCase()}`)}`] = String(v); return true; },
      deleteProperty: (_, k) => { delete el.attrs[`data-${k.replace(/[A-Z]/g, c => `-${c.toLowerCase()}`)}`]; return true; },
    });
  }
  get id() { return this.attrs.id || ''; } set id(v) { this.attrs.id = v; }
  get className() { return this.attrs.class || ''; } set className(v) { this.attrs.class = v; }
  get hidden() { return 'hidden' in this.attrs; } set hidden(v) { if (v) this.attrs.hidden = ''; else delete this.attrs.hidden; }
  get disabled() { return 'disabled' in this.attrs; } set disabled(v) { if (v) this.attrs.disabled = ''; else delete this.attrs.disabled; }
  get open() { return 'open' in this.attrs; } set open(v) { if (v) this.attrs.open = ''; else delete this.attrs.open; }
  get value() { return this.attrs.value ?? ''; } set value(v) { this.attrs.value = String(v); }
  get src() { return this.attrs.src ?? ''; } set src(v) { this.attrs.src = String(v); }
  get textContent() { return this._text + this.children.map(c => c.isText ? c.data : c.textContent).join(''); }
  set textContent(v) { this.children = []; this._text = String(v ?? ''); }
  set innerHTML(html) { this.children = []; this._text = ''; parseInto(this, html); }
  get innerHTML() { return ''; }
  get firstChild() { return this.children.find(c => !c.isText) || null; }
  get clientWidth() { return this.ownerDocument.width; } get clientHeight() { return this.ownerDocument.height; }
  setAttribute(k, v) { this.attrs[k] = String(v); } getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; }
  removeAttribute(k) { delete this.attrs[k]; } hasAttribute(k) { return k in this.attrs; }
  append(...nodes) { for (const n of nodes) { if (n == null) continue; if (typeof n === 'string' || n.isText) { this.children.push({ isText: true, data: String(n.data ?? n) }); continue; } n.parentNode?.removeChild?.(n); n.parentNode = this; this.children.push(n); } }
  appendChild(n) { this.append(n); return n; }
  prepend(...nodes) { const old = this.children; this.children = []; this.append(...nodes); this.children.push(...old); }
  replaceChildren(...nodes) { this.children = []; this._text = ''; this.append(...nodes); }
  removeChild(n) { this.children = this.children.filter(c => c !== n); n.parentNode = null; return n; }
  remove() { this.parentNode?.removeChild(this); }
  insertAdjacentHTML(where, html) {
    const holder = new FakeElement('div', this.ownerDocument); parseInto(holder, html);
    const nodes = holder.children.filter(n => !n.isText); nodes.forEach(n => { n.parentNode = this; });
    if (where === 'afterbegin') this.children.unshift(...nodes); else this.children.push(...nodes);
  }
  closest(sel) { let e = this; while (e && e.matches) { if (e.matches(sel)) return e; e = e.parentNode; } return null; }
  addEventListener(type, fn) { (this.listeners[type] ||= []).push(fn); }
  removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] || []).filter(f => f !== fn); }
  dispatch(type, extra = {}) { const event = { type, target: this, preventDefault() {}, stopPropagation() {}, ...extra }; for (const fn of this.listeners[type] || []) fn(event); return event; }
  click() { this.dispatch('click'); }
  focus() {} blur() {} scrollIntoView() {} showModal() { this.attrs.open = ''; } close() { delete this.attrs.open; }
  requestSubmit() { this.dispatch('submit'); }
  getBoundingClientRect() {
    const d = this.ownerDocument, r = (this.ownerDocument.rects?.[this.attrs.class?.split(' ')[0]]) || { x: 0, y: 0, width: d.width, height: d.height };
    return { left: r.x, top: r.y, x: r.x, y: r.y, width: r.width, height: r.height, right: r.x + r.width, bottom: r.y + r.height };
  }
  *walk() { for (const c of this.children) { if (c.isText) continue; yield c; yield* c.walk(); } }
  querySelectorAll(sel) { const parts = sel.trim().split(/\s+/).map(parseCompound); return [...this.walk()].filter(e => matchesChain(e, parts, this)); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  matches(sel) { return matchesChain(this, sel.trim().split(/\s+/).map(parseCompound), null); }
}
function parseCompound(s) {
  const out = { tag: null, id: null, classes: [], attrs: [] };
  const m = s.match(/^[a-zA-Z][\w-]*/); if (m) out.tag = m[0].toLowerCase();
  for (const x of s.matchAll(/#([\w-]+)/g)) out.id = x[1];
  for (const x of s.replace(/\[[^\]]*\]/g, '').matchAll(/\.([\w-]+)/g)) out.classes.push(x[1]);
  for (const x of s.matchAll(/\[([\w-]+)(?:([$^*]?=)"?([^"\]]*)"?)?\]/g)) out.attrs.push({ name: x[1], op: x[2], value: x[3] });
  return out;
}
function matchOne(e, c) {
  if (c.tag && e.localName !== c.tag) return false;
  if (c.id && e.attrs.id !== c.id) return false;
  if (c.classes.some(k => !e.classList.contains(k))) return false;
  for (const a of c.attrs) {
    if (!(a.name in e.attrs)) return false;
    const v = e.attrs[a.name];
    if (a.op === '=' && v !== a.value) return false;
    if (a.op === '$=' && !v.endsWith(a.value)) return false;
    if (a.op === '^=' && !v.startsWith(a.value)) return false;
    if (a.op === '*=' && !v.includes(a.value)) return false;
  }
  return true;
}
function matchesChain(e, parts, root) {
  if (!matchOne(e, parts.at(-1))) return false;
  let i = parts.length - 2, p = e.parentNode;
  while (i >= 0 && p && p !== root) { if (matchOne(p, parts[i])) i--; p = p.parentNode; }
  return i < 0;
}
function parseInto(root, html) {
  html = html.replace(/<!--[\s\S]*?-->/g, '').replace(/<!doctype[^>]*>/i, '');
  const stack = [root], re = /<\/?([a-zA-Z][\w-]*)((?:\s+[^\s=>\/]+(?:="[^"]*")?)*)\s*(\/?)>|([^<]+)/g;
  for (const m of html.matchAll(re)) {
    const top = stack.at(-1);
    if (m[4] !== undefined) { if (m[4].trim()) top.children.push({ isText: true, data: m[4] }); continue; }
    if (m[0].startsWith('</')) { const i = stack.map(e => e.localName).lastIndexOf(m[1].toLowerCase()); if (i > 0) stack.length = i; continue; }
    const el = new FakeElement(m[1], root.ownerDocument);
    for (const a of m[2].matchAll(/([^\s=>\/]+)(?:="([^"]*)")?/g)) el.attrs[a[1]] = a[2] ?? '';
    top.append(el);
    if (!m[3] && !VOID.has(el.localName)) stack.push(el);
  }
}
class FakeImage extends FakeElement {
  constructor(doc) { super('img', doc); this.naturalWidth = 0; this.naturalHeight = 0; }
  decode() {
    const path = this.src.split('?')[0];
    for (const banks of Object.values(catalog)) for (const sheet of Object.values(banks)) {
      if (sheet.src.split('?')[0] === path) { this.naturalWidth = frame.width * frame.columns; this.naturalHeight = frame.height * sheet.rows; }
    }
    return Promise.resolve();
  }
}
// Installs the fake globals. Returns a handle to drive animation frames and inspect the page.
// `health(attempt)` answers GET /api/health: return { ok, status, body } or throw (no connection).
// Default: 404, like a plain static host with no Ajar server.
// `api(path, calls)` answers GET /api/check and /api/job/<id> the same way ({ ok, status, body }, or throw for
// no connection); `calls` is every such path so far, this one last. Without it those paths fail like any unknown file.
export function installFakeDom({ width = 1528, height = 698, files = {}, health = () => ({ ok: false, status: 404 }), api = null } = {}) {
  const html = readFileSync(new URL('../index.html', import.meta.url), 'utf8');
  const doc = { width, height, listeners: {}, hidden: false, rects: {} };
  const root = new FakeElement('html', doc); parseInto(root, html);
  const body = root.querySelector('body');
  Object.assign(doc, {
    documentElement: root, body,
    createElement: tag => new FakeElement(tag, doc),
    createElementNS: (_, tag) => new FakeElement(tag, doc),
    createTextNode: data => ({ isText: true, data: String(data) }),
    getElementById: id => root.querySelector(`#${id}`),
    querySelector: sel => root.querySelector(sel),
    querySelectorAll: sel => root.querySelectorAll(sel),
    addEventListener: (t, fn) => { (doc.listeners[t] ||= []).push(fn); },
    removeEventListener() {},
    fonts: { ready: Promise.resolve() },
  });
  // Layout boxes the fit code measures (class name -> rect), roughly the desktop page.
  doc.rects = { hero: { x: 0, y: 0, width, height }, 'hero-panel': { x: 46, y: 84, width: 474, height: 420 }, 'site-header': { x: 0, y: 0, width, height: 88 }, 'hero-footer': { x: 25, y: height - 47, width: width - 50, height: 32 } };
  let frames = [], now = 0, healthCalls = 0;
  const apiCalls = [];
  const media = query => ({ matches: /min-width:\s*761px/.test(query) ? width >= 761 : /max-width:\s*600px/.test(query) ? width <= 600 : false, media: query, addEventListener() {}, removeEventListener() {} });
  const g = globalThis, saved = {};
  const set = (k, v) => { saved[k] = Object.getOwnPropertyDescriptor(g, k); Object.defineProperty(g, k, { value: v, configurable: true, writable: true }); };
  set('document', doc); set('window', g); set('innerWidth', width); set('innerHeight', height); set('devicePixelRatio', 1);
  set('matchMedia', media);
  set('ResizeObserver', class { constructor(cb) { this.cb = cb; } observe() {} unobserve() {} disconnect() {} });
  set('IntersectionObserver', class { constructor(cb) { this.cb = cb; } observe() {} disconnect() {} });
  set('requestAnimationFrame', cb => { frames.push(cb); return frames.length; });
  set('cancelAnimationFrame', () => { frames = []; });
  set('Image', function Image() { return new FakeImage(doc); });
  set('addEventListener', () => {}); set('removeEventListener', () => {});
  set('scrollTo', () => {});
  set('fetch', async (url, init = {}) => {
    const path = String(url).replace(/^\.?\//, '');
    if (api && /^api\/(check\?|job\/)/.test(path)) {
      if (init.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
      apiCalls.push(path);
      const answer = await api(path, apiCalls);
      return { ok: answer.status >= 200 && answer.status < 300, status: answer.status, json: async () => { if (answer.body === undefined) throw new SyntaxError('not JSON'); return JSON.parse(JSON.stringify(answer.body)); } };
    }
    if (path === 'api/health') {
      const answer = await health(healthCalls++);
      return { ok: answer.ok, status: answer.status, json: async () => { if (answer.body === undefined) throw new SyntaxError('not JSON'); return answer.body; } };
    }
    if (!(path in files)) throw new TypeError(`fake fetch: no file for ${path}`);
    return { ok: true, status: 200, json: async () => JSON.parse(JSON.stringify(files[path])) };
  });
  return {
    doc, root,
    $: id => doc.getElementById(id),
    // Run queued animation frames, advancing the clock by `step` ms each time.
    runFrames(count, step = 33) { for (let i = 0; i < count && frames.length; i++) { const queue = frames; frames = []; now += step; queue.forEach(cb => cb(now)); } },
    pending: () => frames.length,
    healthCalls: () => healthCalls,
    apiCalls: () => [...apiCalls],
    restore() { for (const [k, d] of Object.entries(saved)) { if (d) Object.defineProperty(g, k, d); else delete g[k]; } },
  };
}
