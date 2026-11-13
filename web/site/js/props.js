import { inspectionSites } from './geometry.js';
// Native SVG props on the same 2880 x 1800 grid as the house art, in the daylight colors
// of the art. Parts marked with a class (glow, glass, gap) are recolored by css/site.css
// when a visit reports on the place (data-lit): a reached place gets a soft golden glow.
const r = (x, y, w, h, fill, cls = '') => `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${fill}"${cls ? ` class="${cls}"` : ''}/>`;
// A small pixel "?" shown in amber when a place could not be confirmed.
const unknownMark = (x, y) => `<g class="unknown-mark" transform="translate(${x} ${y})" shape-rendering="crispEdges">
    ${r(-14, -18, 28, 32, '#3b2a1e')}${r(-12, -16, 24, 28, '#f2b45a')}
    ${r(-6, -12, 12, 4, '#3b2a1e')}${r(2, -10, 4, 8, '#3b2a1e')}${r(-2, -4, 6, 4, '#3b2a1e')}${r(-2, 0, 4, 4, '#3b2a1e')}${r(-2, 7, 4, 4, '#3b2a1e')}
  </g>`;
export function seesawMarkup(layout) {
  return `<svg class="playground-layer" viewBox="0 0 2880 1800" aria-hidden="true">
    <g transform="translate(${layout.playground.x-1440} ${layout.playground.y-1450})">
    <g data-prop="seesaw-base" shape-rendering="crispEdges">
      ${r(1380,1534,120,5,'#547C6940')}
      <path d="M1404 1535H1476L1448 1458H1432Z" fill="#547C69"/>
      ${r(1404,1531,72,6,'#355749')}
    </g>
    <g data-prop="seesaw-beam" transform="translate(1440 1450)">
      ${r(-216,-8,432,16,'#BA7959')}${r(-216,-8,432,4,'#D4A16D')}
      ${r(-212,-15,48,9,'#355749')}${r(164,-15,48,9,'#355749')}
      ${r(-160,-39,5,31,'#355749')}${r(155,-39,5,31,'#355749')}
      ${r(-166,-43,17,5,'#355749')}${r(149,-43,17,5,'#355749')}
      ${r(-9,-9,18,18,'#D3A85B')}${r(-3,-3,6,6,'#F4ECD9')}
    </g>
    </g>
  </svg>`;
}
function windowMarkup(id) {
  const {x,y}=inspectionSites[id].point;
  return `<g data-entry-id="${id}" data-entry-kind="window" transform="translate(${x-32} ${y-82})" shape-rendering="crispEdges">
    ${r(-10,-6,84,92,'#ffd77a','glow')}
    ${r(0,0,64,80,'#547C69')}${r(8,8,48,64,'#29474A')}
    <g data-entry-panel>${r(12,12,40,56,'#AEC1B9','glass')}${r(12,12,40,10,'#C4D4CC','glass-top')}${r(28,12,4,56,'#547C69')}${r(12,36,40,4,'#547C69')}</g>
    ${r(-8,80,80,8,'#D3A85B')}
    ${unknownMark(32,-26)}
  </g>`;
}
function ladderMarkup(id,x,top) {
  return `<g data-prop="${id}" shape-rendering="crispEdges" opacity="0">
    ${r(x-16,top,5,1400-top,'#B79567')}${r(x+12,top,5,1400-top,'#B79567')}
    ${Array.from({length:Math.ceil((1400-top)/24)},(_,i)=>r(x-16,top+12+i*24,33,4,'#B79567')).join('')}
  </g>`;
}
export function entryPropsMarkup() {
  const hatch=inspectionSites['side-hatch'].point,chimney=inspectionSites.chimney.point,skylight=inspectionSites.skylight.point,roof=inspectionSites['roof-hatch'].point;
  const left=inspectionSites['left-window'].point,right=inspectionSites['right-window'].point;
  return `<svg class="entry-props-layer" viewBox="0 0 2880 1800" aria-hidden="true">
    ${windowMarkup('left-window')}${windowMarkup('right-window')}
    <g data-entry-id="side-hatch" data-entry-kind="hatch" transform="translate(${hatch.x-34} ${hatch.y-94})" shape-rendering="crispEdges">
      ${r(-10,-8,88,98,'#ffd77a','glow')}
      ${r(0,0,68,77,'#547C69')}${r(6,5,56,68,'#29474A','gap')}
      <g data-entry-panel>
        ${r(8,7,52,64,'#A77550')}${r(11,11,46,4,'#C99B69')}
        ${[23,39,55].map(y=>r(11,y,46,3,'#875D42')).join('')}
        ${r(47,34,8,4,'#D3A85B')}${r(8,18,5,6,'#355749')}${r(8,54,5,6,'#355749')}
      </g>${r(-4,77,76,6,'#D3A85B')}
      ${unknownMark(34,-22)}
    </g>
    <g data-entry-id="chimney" data-entry-kind="chimney" transform="translate(${chimney.x-34} ${chimney.y-8})" shape-rendering="crispEdges">
      ${r(-6,-14,80,40,'#ffd77a','glow')}
      ${r(8,12,52,108,'#B87555')}${r(8,12,7,108,'#A5674B')}
      ${[30,54,78,102].map((y,i)=>r(15,y,45,3,'#D39A72')+r(i%2?36:25,y-18,3,18,'#D39A72')).join('')}
      ${r(0,0,68,14,'#D3A85B')}${r(7,2,54,8,'#29474A','gap')}
      <g data-entry-panel>${r(8,9,52,4,'#875D42')}</g>
      ${unknownMark(34,-34)}
    </g>
    <g data-entry-id="skylight" data-entry-kind="skylight" transform="translate(${skylight.x-34} ${skylight.y-39}) rotate(27)">
      ${r(-8,-8,108,56,'#ffd77a','glow')}
      ${r(0,0,92,40,'#87553E')}${r(4,4,84,32,'#547C69')}
      <g data-entry-panel>${r(8,8,76,24,'#AEC1B9','glass')}${r(42,8,4,24,'#547C69')}${r(12,10,21,3,'#DFEADF','glass-top')}</g>
      ${r(62,34,16,4,'#D3A85B')}
      ${unknownMark(46,-24)}
    </g>
    <g data-entry-id="roof-hatch" data-entry-kind="roof-hatch" transform="translate(${roof.x-38} ${roof.y-6}) rotate(27)">
      ${r(-8,-8,94,41,'#ffd77a','glow')}
      ${r(0,0,78,25,'#87553E')}${r(4,4,70,17,'#B87555','gap')}
      <g data-entry-panel>${r(4,4,70,17,'#C57D62')}${r(54,11,9,4,'#D3A85B')}</g>
      ${unknownMark(39,-24)}
    </g>
    ${ladderMarkup('left-ladder',left.x-54,left.y-6)}${ladderMarkup('right-ladder',right.x+60,right.y-6)}
    ${ladderMarkup('left-roof-ladder',left.x-54,roof.y+70)}${ladderMarkup('right-roof-ladder',right.x+60,roof.y+70)}
  </svg>`;
}
// The ground in front of the house, by day: a lawn that continues the park's below the
// scene (on wide, low screens that is a quarter of the screen), with a few tufts of
// grass. Drawn in the same grid, far past the world's edges and bottom, so it fills the
// hero on any screen. Colors come from css/site.css (classes), so each palette tints it;
// palette b also shows the long shadows of the low sun (on the right): the house's and
// the seesaw's stretch to the left. Nothing here sits where a character stands or walks.
export function groundMarkup(layout) {
  const h = layout.house, gx = x => x * h.scale + h.x, G = 1400 * h.scale + h.y;
  const s = h.scale / 1.25, P = Math.max(4, Math.round(5 * s));
  let seed = 7;
  const rand = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  const parts = [];
  // Lawn: plain from just under the porch down, with dithered rows so it is not flat.
  parts.push(r(-2880, G + 14 * s, 8640, 4000, '#9aab86', 'lawn'));
  for (let y = G + 14 * s, k = 0; y < G + 900; y += P * 3, k++) {
    const cls = k < 2 ? 'lawn-edge' : 'lawn-dot';
    for (let x = -2880 + (k % 2) * P * 4; x < 5760; x += P * 8) parts.push(r(x, y, P, P, '#8c9e78', cls));
  }
  const top = gx(1440);
  // Grass: small tufts on the lawn, taller ones along the bottom edge.
  const grass = [];
  const tuft = (x, y, size, cls) => {
    const u = Math.max(2, Math.round(P * size));
    grass.push(r(x, y - u * 3, u, u * 3, '#7f9668', cls), r(x - u * 2, y - u * 2, u, u * 2, '#7f9668', cls), r(x + u * 2, y - u * 2, u, u * 2, '#7f9668', cls), r(x - u, y - u, u * 4, u, '#7f9668', cls));
  };
  for (let i = 0; i < 420; i++) {
    const x = Math.round(-2880 + rand() * 8640), d = rand(), y = Math.round(G + (50 + d * d * 560) * s);
    if (Math.abs(x - (top - 80 * d * d * s)) < (130 + 260 * d) * s) continue;
    tuft(x, y, .8 + d * 1.2, d > .5 ? 'grass' : 'grass-2');
  }
  for (let x = -2880; x < 5760; x += Math.round((26 + rand() * 30) * s)) tuft(x, Math.round(G + (640 + rand() * 60) * s), 1.6 + rand() * 1.2, 'grass-edge');
  const left = gx(900), seesaw = layout.playground;
  // Each shadow widens and fades as it goes away from the sun.
  const shadow = (x0, y0, length, near, far) => `<path d="M${x0} ${y0 - near}L${x0 - length} ${y0 - far * .7}L${x0 - length} ${y0 + far * .3}L${x0} ${y0 + near * .4}Z" fill="url(#long-shadow)"/>`;
  const shadows = `<g class="long-shadow">${shadow(left + 30, G + 4 * s, 1000 * s, 10 * s, 40 * s)}${shadow(seesaw.x + 20, seesaw.floor, 420, 5, 16)}</g>`;
  return `<svg class="ground-layer" viewBox="0 0 2880 1800" aria-hidden="true">
    <defs><linearGradient id="long-shadow" x1="1" x2="0" y1="0" y2="0"><stop offset="0" stop-color="#7a4a50" stop-opacity=".26"/><stop offset=".7" stop-color="#7a4a50" stop-opacity=".1"/><stop offset="1" stop-color="#7a4a50" stop-opacity="0"/></linearGradient></defs>
    <g shape-rendering="crispEdges">${parts.join('')}${grass.join('')}</g>
    ${shadows}
  </svg>`;
}
