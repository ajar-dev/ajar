// Builds palette b (?palette=b): the same daylight scene in warm late-afternoon light,
// written to assets/scene/golden/ from the approved daylight artwork in tools/scene-day/
// (authoring only; the site never loads this file). Palette a is tools/scene-day/ as is.
//   node tools/golden-scene.mjs
// Runs in the same headless Chromium as tests/layout.test.mjs (no dependency). Each pixel
// is split-toned by its brightness: lights turn golden, shadows turn a warm dusky rose,
// never dark. The sky gets a low-sun gradient (soft blue on top, peach, gold at the
// horizon, drawn by css/site.css behind the transparent sky layer) and the clouds keep
// their shapes in warm cream with a rosy underside.
import { writeFileSync, mkdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { openBrowser } from '../tests/browser-harness.mjs';

const OUT = fileURLToPath(new URL('../assets/scene/golden/', import.meta.url));
// [shadow tint, light tint, gain, how much of the original stays]
const tone = {
  house: [[150, 96, 104], [255, 222, 168], 1.08, 0.22],
  park: [[132, 92, 96], [255, 214, 150], 1.12, 0.18],
  door: [[150, 96, 104], [255, 222, 168], 1.06, 0.24],
};
const jobs = [['house', 'house'], ['park', 'park'], ['door-closed', 'door'], ['door-ajar', 'door'], ['sky', 'sky']];

const page = `async (jobs, tone) => {
  const out = {};
  const smooth = t => t * t * (3 - 2 * t);
  for (const [name, kind] of jobs) {
    const img = new Image(); img.src = 'tools/scene-day/' + name + '.webp'; await img.decode();
    const c = document.createElement('canvas'); c.width = img.naturalWidth; c.height = img.naturalHeight;
    const x = c.getContext('2d'); x.drawImage(img, 0, 0);
    const data = x.getImageData(0, 0, c.width, c.height), d = data.data;
    if (kind === 'sky') {
      // The sky layer is transparent except the clouds: cream in the light, rosy below.
      for (let i = 0; i < d.length; i += 4) {
        if (d[i + 3] === 0) continue;
        const L = (d[i] * .3 + d[i + 1] * .59 + d[i + 2] * .11) / 255, t = smooth(Math.max(0, Math.min(1, (L - .6) / .4)));
        d[i] = Math.round(240 + 15 * t); d[i + 1] = Math.round(178 + 54 * t); d[i + 2] = Math.round(158 + 42 * t);
      }
    } else {
      const [S, H, gain, keep] = tone[kind];
      for (let i = 0; i < d.length; i += 4) {
        if (d[i + 3] === 0) continue;
        const L = (d[i] * .3 + d[i + 1] * .59 + d[i + 2] * .11) / 255, t = smooth(Math.min(1, L * 1.1));
        for (let k = 0; k < 3; k++) {
          const tint = S[k] + (H[k] - S[k]) * t;
          const v = d[i + k] * tint / 255 * gain;
          d[i + k] = Math.max(0, Math.min(255, Math.round(v * (1 - keep) + d[i + k] * keep)));
        }
      }
    }
    x.putImageData(data, 0, 0);
    out[name] = c.toDataURL('image/webp', name.startsWith('door') ? 1 : .9);
  }
  return out;
}`;

const browser = await openBrowser();
if (!browser) throw new Error('No Chromium found (set AJAR_CHROME).');
try {
  mkdirSync(OUT, { recursive: true });
  const tab = await browser.page(400, 300);
  const result = await tab.evaluate(`(${page})(${JSON.stringify(jobs)}, ${JSON.stringify(tone)})`);
  for (const [name, url] of Object.entries(result)) {
    const bytes = Buffer.from(url.split(',')[1], 'base64');
    writeFileSync(`${OUT}${name}.webp`, bytes);
    console.log(`golden/${name}.webp ${bytes.length} bytes`);
  }
} finally { await browser.close(); }
