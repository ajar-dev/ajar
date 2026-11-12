// Builds the night scene layers in assets/scene/ from the approved daylight artwork in
// tools/scene-day/ (authoring only; the site never loads this file).
//   node tools/night-scene.mjs
// Runs in the same headless Chromium as tests/layout.test.mjs (no dependency): each
// pixel is mapped through a small day -> night palette (the two nearest anchors,
// blended by distance, so soft edges stay soft). The sky is drawn from scratch: deep
// blue at the top, warm amber at the horizon, a few pixel stars.
import { writeFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { openBrowser } from '../tests/browser-harness.mjs';

const OUT = fileURLToPath(new URL('../assets/scene/', import.meta.url));
// day color -> night color
const palettes = {
  house: {
    '#ece4cc': '#272e43', '#f4e4cc': '#2b3349', '#ecdccc': '#2a3147', '#bcbca4': '#3a4256',
    '#9ca484': '#384257', '#9cac84': '#384257', '#94a47c': '#333d51', '#9cac94': '#3a4459', '#647c64': '#283041',
    '#bc7454': '#5b2b2f', '#bc6c54': '#4e2429', '#cc9c5c': '#e0a14b', '#cca45c': '#e6aa52',
    '#142c2c': '#d8893b', '#142c34': '#d8893b', '#0c2424': '#a85d29',
    '#344c4c': '#191c28', '#2c4c4c': '#1b2030',
  },
  park: {
    '#9cac8c': '#162130', '#a4ac94': '#172231', '#a4ac8c': '#162130', '#a4b494': '#172231', '#94a484': '#141e2c',
    '#9ca48c': '#162130', '#8c9c74': '#131c29', '#8c9c7c': '#131c29', '#949c84': '#151f2d', '#a4b48c': '#162130',
    '#547464': '#0f1824', '#5c7c64': '#101a26', '#5c7c6c': '#101a26',
    '#cc9c5c': '#1d1b29', '#cca45c': '#1d1b29', '#c49c5c': '#1d1b29', '#cca464': '#1d1b29', '#bc7c64': '#201a28',
    '#243c3c': '#090e16', '#ece4d4': '#2b2a36', '#f4ecdc': '#2e2d39',
  },
  door: {
    '#bc7c5c': '#4a3430', '#bc745c': '#46312e', '#c47c5c': '#4f3733', '#c47c64': '#4f3733', '#b4745c': '#45302d', '#c48464': '#52393a',
    '#34544c': '#222a39', '#345444': '#222a39', '#3c544c': '#252e3d', '#2c4c44': '#1f2737', '#344c44': '#1f2737', '#244c44': '#1f2737',
    '#2c4444': '#1d2433', '#2c544c': '#222a39', '#1c443c': '#1d2433',
    '#243c3c': '#171c28', '#143434': '#141822', '#1c3c3c': '#151a25', '#243c34': '#171c28', '#244444': '#1a2030', '#243434': '#151a25', '#1c3c34': '#151a25',
    '#0c2424': '#110e12', '#0c2c2c': '#110e12', '#0c242c': '#110e12',
    '#845c4c': '#3a2a28', '#7c5444': '#33252a', '#7c5c4c': '#33252a', '#7c544c': '#33252a', '#84644c': '#3a2c26', '#8c644c': '#3a2c26',
    '#343c34': '#1c2029', '#3c3c34': '#1e2129', '#d4ac5c': '#ecb85e', '#cca45c': '#ecb85e',
  },
};
const sky = {
  stops: [[0, '#060a19'], [.3, '#0e1631'], [.5, '#1d1d3e'], [.6, '#3b2747'], [.66, '#7a3a43'], [.7, '#c26a3b'], [.725, '#e59343'], [.9, '#e8983f'], [.905, '#141e2c'], [1, '#141e2c']],
  stars: 150, starTop: .02, starBottom: .52,
};
const jobs = [
  ['house', 'house'], ['park', 'park'], ['door-closed', 'door'], ['door-ajar', 'door'],
];

const page = `async (jobs, palettes, sky) => {
  const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16));
  const encode = (c, quality = 1) => c.toDataURL('image/webp', quality);
  const out = {};
  for (const [name, pal] of jobs) {
    const anchors = Object.entries(palettes[pal]).map(([d, n]) => [hex(d), hex(n)]);
    const img = new Image(); img.src = 'tools/scene-day/' + name + '.webp'; await img.decode();
    const c = document.createElement('canvas'); c.width = img.naturalWidth; c.height = img.naturalHeight;
    const x = c.getContext('2d'); x.drawImage(img, 0, 0);
    const data = x.getImageData(0, 0, c.width, c.height), d = data.data;
    const cache = new Map();
    for (let i = 0; i < d.length; i += 4) {
      if (d[i + 3] === 0) continue;
      const key = (d[i] << 16) | (d[i + 1] << 8) | d[i + 2];
      let rgb = cache.get(key);
      if (!rgb) {
        let a = null, b = null;
        for (const anchor of anchors) {
          const [r, g, bl] = anchor[0], dist = (d[i] - r) ** 2 + (d[i + 1] - g) ** 2 + (d[i + 2] - bl) ** 2;
          if (!a || dist < a.dist) { b = a; a = { dist, anchor }; } else if (!b || dist < b.dist) b = { dist, anchor };
        }
        const wa = 1 / (a.dist + 1), wb = b ? 1 / (b.dist + 1) : 0;
        rgb = [0, 1, 2].map(k => Math.round((a.anchor[1][k] * wa + (b ? b.anchor[1][k] * wb : 0)) / (wa + wb)));
        cache.set(key, rgb);
      }
      d[i] = rgb[0]; d[i + 1] = rgb[1]; d[i + 2] = rgb[2];
    }
    // The day park has a few blurred light marks low in the lawn; at night the lawn is plain.
    if (name === 'park') for (let y = 800; y < c.height; y++) for (let px = 0; px < c.width; px++) {
      const i = (y * c.width + px) * 4, j = (799 * c.width + px) * 4; d[i] = d[j]; d[i + 1] = d[j + 1]; d[i + 2] = d[j + 2]; d[i + 3] = d[j + 3];
    }
    x.putImageData(data, 0, 0); out[name] = encode(c, name.startsWith('door') ? 1 : .9);
  }
  // The sky: a gradient and seeded pixel stars (the same every build).
  const c = document.createElement('canvas'); c.width = 1440; c.height = 900;
  const x = c.getContext('2d'), g = x.createLinearGradient(0, 0, 0, 900);
  for (const [at, color] of sky.stops) g.addColorStop(at, color);
  x.fillStyle = g; x.fillRect(0, 0, 1440, 900);
  let seed = 7; const rand = () => (seed = (seed * 1103515245 + 12345) % 2147483648) / 2147483648;
  for (let i = 0; i < sky.stars; i++) {
    const px = Math.floor(rand() * 1440), py = Math.floor((sky.starTop + rand() * (sky.starBottom - sky.starTop)) * 900);
    const size = rand() < .12 ? 3 : 2, fade = 1 - py / (sky.starBottom * 900);
    x.fillStyle = 'rgba(246,233,207,' + (0.25 + rand() * 0.6 * fade).toFixed(2) + ')';
    x.fillRect(px, py, size, size);
  }
  out.sky = encode(c);
  return out;
}`;

const browser = await openBrowser();
if (!browser) throw new Error('No Chromium found (set AJAR_CHROME).');
try {
  const tab = await browser.page(400, 300);
  const result = await tab.evaluate(`(${page})(${JSON.stringify(jobs)}, ${JSON.stringify(palettes)}, ${JSON.stringify(sky)})`);
  for (const [name, url] of Object.entries(result)) {
    const bytes = Buffer.from(url.split(',')[1], 'base64');
    writeFileSync(`${OUT}${name}.webp`, bytes);
    console.log(`${name}.webp ${bytes.length} bytes`);
  }
} finally { await browser.close(); }
