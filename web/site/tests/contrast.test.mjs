// WCAG AA contrast for the cozy day theme: every text/background pair the site uses, read
// from the tokens in css/site.css. Translucent surfaces (the card, the chips in the scene)
// are composited over the darkest and the brightest scene colors behind them (both
// palettes and the red alert), and the worse result counts. Literal pairs must still appear in the CSS, so the
// test fails if the stylesheet drifts away from what is checked here.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const css = readFileSync(new URL('../css/site.css', import.meta.url), 'utf8');
const root = css.match(/:root\{([\s\S]*?)\n\}/)[1];
const tokens = Object.fromEntries([...root.matchAll(/--([\w-]+):([^;]+);/g)].map(m => [m[1], m[2].trim()]));
function parse(color) {
  color = color.trim();
  const v = color.match(/^var\(--([\w-]+)\)$/); if (v) return parse(tokens[v[1]]);
  const h = color.match(/^#([0-9a-f]{6})$/i);
  if (h) return [0, 2, 4].map(i => parseInt(h[1].slice(i, i + 2), 16)).concat(1);
  const r = color.match(/^rgba?\(([^)]+)\)$/);
  if (r) { const p = r[1].split(',').map(Number); return [p[0], p[1], p[2], p[3] ?? 1]; }
  throw new Error(`unknown color ${color}`);
}
const over = (top, base) => { const [r, g, b, a] = parse(top), [R, G, B] = typeof base === 'string' ? parse(base) : base; return [r * a + R * (1 - a), g * a + G * (1 - a), b * a + B * (1 - a), 1]; };
const lum = ([r, g, b]) => { const c = [r, g, b].map(x => { x /= 255; return x <= .03928 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4; }); return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]; };
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((m, n) => n - m); return (x + .05) / (y + .05); };
// What can sit behind the paper card and the scene chips: the day sky, the lawn, a dark
// tree, the vault room, the late-afternoon sky and lawn (palette b), and the red alert.
const SCENE = ['#d9ebdf', '#9aab86', '#355749', '#29474a', '#f6a85e', '#b39a6e', '#9e2a22', '#5a1a14'];
const backgrounds = bg => {
  if (bg.startsWith('scene:')) return SCENE.map(s => over(bg.slice(6), s));
  if (bg.startsWith('card:')) return SCENE.map(s => over(bg.slice(5), over('var(--card)', s)));
  return [parse(bg)];
};
// [text, background, size ('normal' 4.5:1 or 'large' 3:1), where]
const pairs = [
  ...['--text', '--text-2', '--text-3'].flatMap(t => ['--bg', '--surface', '--raised', '--field'].map(b => [`var(${t})`, `var(${b})`, 'normal', `${t} on ${b}`])),
  ...['--text', '--text-2', '--text-3'].map(t => [`var(${t})`, 'scene:var(--card)', 'normal', `${t} on the paper card`]),
  ['var(--text)', 'scene:var(--chip)', 'normal', 'labels, nav pills and the source line over the scene'],
  ['var(--text-2)', 'scene:var(--chip)', 'normal', 'source line over the scene'],
  ['var(--on-amber)', 'var(--amber)', 'normal', 'primary button, report link'],
  ['var(--on-amber)', 'var(--amber-hover)', 'normal', 'primary button hover'],
  ['var(--raised)', 'var(--text)', 'normal', 'selected role, selected door'],
  ...['--amber-text', '--danger-text', '--ok-text'].flatMap(t => ['--surface', '--raised'].map(b => [`var(${t})`, `var(${b})`, 'normal', `${t} on ${b}`])),
  ['#8a2a22', '#f8d9d2', 'normal', '"can reach" marks and badges'],
  ['#2c5a3a', '#d9eadc', 'normal', '"cannot" marks and badges'],
  ['var(--on-amber)', '#f2b45a', 'normal', 'unknown "?" marks and badges'],
  ['#8f2a20', '#fbe4dd', 'normal', 'form error in the card'],
  ['var(--text)', 'card:rgba(58,42,31,.08)', 'normal', 'neutral narration mark'],
];

test('the theme tokens are all defined', () => {
  for (const name of ['bg', 'surface', 'raised', 'field', 'card', 'chip', 'text', 'text-2', 'text-3', 'amber', 'on-amber', 'amber-text', 'danger-text', 'ok-text']) assert.ok(tokens[name], name);
});
test('every text/background pair meets WCAG AA (4.5:1 normal text, 3:1 large text)', () => {
  for (const [fg, bg, size, where] of pairs) {
    for (const literal of [fg, bg.replace(/^(scene|card):/, '')]) if (!literal.startsWith('var(')) assert.ok(css.includes(literal), `${where}: ${literal} is no longer in site.css`);
    for (const back of backgrounds(bg)) {
      const r = ratio(parse(fg), back), min = size === 'large' ? 3 : 4.5;
      assert.ok(r >= min, `${where}: ${fg} on ${bg} is ${r.toFixed(2)}:1, needs ${min}:1`);
    }
  }
});
test('one accent color: a warm amber, and a light theme', () => {
  const accents = new Set((css.match(/var\(--amber(?:-hover)?\)/g) || []));
  assert.ok(accents.size >= 1);
  assert.doesNotMatch(css, /--(?:accent|green|sage|salmon|blue)\s*:/);
  assert.match(root, /color-scheme:light/);
  assert.doesNotMatch(css, /color-scheme:dark/);
});
