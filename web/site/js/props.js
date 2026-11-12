import { inspectionSites } from './geometry.js';
// Native SVG props on the same 2880 x 1800 grid as the house art. Night colors: dark
// frames with warm light behind the glass. Parts marked with a class (glow, glass,
// gap) are recolored by css/site.css when a visit lights the place up (data-lit).
const r = (x, y, w, h, fill, cls = '') => `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${fill}"${cls ? ` class="${cls}"` : ''}/>`;
// A small pixel "?" shown in amber when a place could not be confirmed.
const unknownMark = (x, y) => `<g class="unknown-mark" transform="translate(${x} ${y})" shape-rendering="crispEdges">
    ${r(-14, -18, 28, 32, '#1b1408')}${r(-12, -16, 24, 28, '#f2b45a')}
    ${r(-6, -12, 12, 4, '#1b1408')}${r(2, -10, 4, 8, '#1b1408')}${r(-2, -4, 6, 4, '#1b1408')}${r(-2, 0, 4, 4, '#1b1408')}${r(-2, 7, 4, 4, '#1b1408')}
  </g>`;
export function seesawMarkup(layout) {
  return `<svg class="playground-layer" viewBox="0 0 2880 1800" aria-hidden="true">
    <g transform="translate(${layout.playground.x-1440} ${layout.playground.y-1450})">
    <g data-prop="seesaw-base" shape-rendering="crispEdges">
      ${r(1380,1534,120,5,'#05080f80')}
      <path d="M1404 1535H1476L1448 1458H1432Z" fill="#2e3a4c"/>
      ${r(1404,1531,72,6,'#1d2533')}
    </g>
    <g data-prop="seesaw-beam" transform="translate(1440 1450)">
      ${r(-216,-8,432,16,'#5e4136')}${r(-216,-8,432,4,'#8a6248')}
      ${r(-212,-15,48,9,'#1d2533')}${r(164,-15,48,9,'#1d2533')}
      ${r(-160,-39,5,31,'#1d2533')}${r(155,-39,5,31,'#1d2533')}
      ${r(-166,-43,17,5,'#1d2533')}${r(149,-43,17,5,'#1d2533')}
      ${r(-9,-9,18,18,'#c98d3e')}${r(-3,-3,6,6,'#ffe2a6')}
    </g>
    </g>
  </svg>`;
}
function windowMarkup(id) {
  const {x,y}=inspectionSites[id].point;
  return `<g data-entry-id="${id}" data-entry-kind="window" transform="translate(${x-32} ${y-82})" shape-rendering="crispEdges">
    ${r(-10,-6,84,92,'#f0a04a','glow')}
    ${r(0,0,64,80,'#384257')}${r(8,8,48,64,'#24170f')}
    <g data-entry-panel>${r(12,12,40,56,'#c97c38','glass')}${r(12,12,40,10,'#e39a4e','glass-top')}${r(28,12,4,56,'#384257')}${r(12,36,40,4,'#384257')}</g>
    ${r(-8,80,80,8,'#6a5638')}
    ${unknownMark(32,-26)}
  </g>`;
}
function ladderMarkup(id,x,top) {
  return `<g data-prop="${id}" shape-rendering="crispEdges" opacity="0">
    ${r(x-16,top,5,1400-top,'#8c7356')}${r(x+12,top,5,1400-top,'#8c7356')}
    ${Array.from({length:Math.ceil((1400-top)/24)},(_,i)=>r(x-16,top+12+i*24,33,4,'#8c7356')).join('')}
  </g>`;
}
export function entryPropsMarkup() {
  const hatch=inspectionSites['side-hatch'].point,chimney=inspectionSites.chimney.point,skylight=inspectionSites.skylight.point,roof=inspectionSites['roof-hatch'].point;
  const left=inspectionSites['left-window'].point,right=inspectionSites['right-window'].point;
  return `<svg class="entry-props-layer" viewBox="0 0 2880 1800" aria-hidden="true">
    ${windowMarkup('left-window')}${windowMarkup('right-window')}
    <g data-entry-id="side-hatch" data-entry-kind="hatch" transform="translate(${hatch.x-34} ${hatch.y-94})" shape-rendering="crispEdges">
      ${r(-10,-8,88,98,'#f0a04a','glow')}
      ${r(0,0,68,77,'#384257')}${r(6,5,56,68,'#d0843c','gap')}
      <g data-entry-panel>
        ${r(9,8,50,62,'#4a3430')}${r(12,11,44,4,'#5e4339')}
        ${[23,39,55].map(y=>r(12,y,44,3,'#33231f')).join('')}
        ${r(47,34,8,4,'#e2a64e')}${r(9,18,5,6,'#1d2533')}${r(9,54,5,6,'#1d2533')}
      </g>${r(-4,77,76,6,'#6a5638')}
      ${unknownMark(34,-22)}
    </g>
    <g data-entry-id="chimney" data-entry-kind="chimney" transform="translate(${chimney.x-34} ${chimney.y-8})" shape-rendering="crispEdges">
      ${r(-6,-14,80,40,'#f0a04a','glow')}
      ${r(8,12,52,108,'#4d2e31')}${r(8,12,7,108,'#3d2428')}
      ${[30,54,78,102].map((y,i)=>r(15,y,45,3,'#62393a')+r(i%2?36:25,y-18,3,18,'#62393a')).join('')}
      ${r(0,0,68,14,'#4a3d33')}${r(7,2,54,8,'#c97c38','glass')}
      <g data-entry-panel>${r(8,9,52,4,'#2a1d1c')}</g>
      ${unknownMark(34,-34)}
    </g>
    <g data-entry-id="skylight" data-entry-kind="skylight" transform="translate(${skylight.x-34} ${skylight.y-39}) rotate(27)">
      ${r(-8,-8,108,56,'#f0a04a','glow')}
      ${r(0,0,92,40,'#3d2428')}${r(4,4,84,32,'#384257')}
      <g data-entry-panel>${r(8,8,76,24,'#c97c38','glass')}${r(42,8,4,24,'#384257')}${r(12,10,21,3,'#f1b066','glass-top')}</g>
      ${r(62,34,16,4,'#6a5638')}
      ${unknownMark(46,-24)}
    </g>
    <g data-entry-id="roof-hatch" data-entry-kind="roof-hatch" transform="translate(${roof.x-38} ${roof.y-6}) rotate(27)">
      ${r(-8,-8,94,41,'#f0a04a','glow')}
      ${r(0,0,78,25,'#3d2428')}${r(4,4,70,17,'#c97c38','gap')}
      <g data-entry-panel>${r(5,5,68,15,'#5a3434')}${r(54,11,9,4,'#e2a64e')}</g>
      ${unknownMark(39,-24)}
    </g>
    ${ladderMarkup('left-ladder',left.x-54,left.y-6)}${ladderMarkup('right-ladder',right.x+60,right.y-6)}
    ${ladderMarkup('left-roof-ladder',left.x-54,roof.y+70)}${ladderMarkup('right-roof-ladder',right.x+60,roof.y+70)}
  </svg>`;
}
