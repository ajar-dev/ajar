import { inspectionSites } from './geometry.js';
const r = (x, y, w, h, fill) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${fill}"/>`;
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
    ${r(0,0,64,80,'#547C69')}${r(8,8,48,64,'#29474A')}
    <g data-entry-panel>${r(12,12,40,56,'#AEC1B9')}${r(28,12,4,56,'#547C69')}${r(12,36,40,4,'#547C69')}</g>
    ${r(-8,80,80,8,'#D3A85B')}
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
      ${r(0,0,68,77,'#547C69')}${r(6,5,56,68,'#29474A')}
      <g data-entry-panel>
        ${r(8,7,52,64,'#A77550')}${r(11,11,46,4,'#C99B69')}
        ${[23,39,55].map(y=>r(11,y,46,3,'#875D42')).join('')}
        ${r(47,34,8,4,'#D3A85B')}${r(8,18,5,6,'#355749')}${r(8,54,5,6,'#355749')}
      </g>${r(-4,77,76,6,'#D3A85B')}
    </g>
    <g data-entry-id="chimney" data-entry-kind="chimney" transform="translate(${chimney.x-34} ${chimney.y-8})" shape-rendering="crispEdges">
      ${r(8,12,52,108,'#B87555')}${r(8,12,7,108,'#A5674B')}
      ${[30,54,78,102].map((y,i)=>r(15,y,45,3,'#D39A72')+r(i%2?36:25,y-18,3,18,'#D39A72')).join('')}
      ${r(0,0,68,14,'#D3A85B')}${r(7,2,54,8,'#29474A')}
      <g data-entry-panel>${r(8,9,52,4,'#875D42')}</g>
    </g>
    <g data-entry-id="skylight" data-entry-kind="skylight" transform="translate(${skylight.x-34} ${skylight.y-39}) rotate(27)">
      ${r(0,0,92,40,'#87553E')}${r(4,4,84,32,'#547C69')}
      <g data-entry-panel>${r(8,8,76,24,'#AEC1B9')}${r(42,8,4,24,'#547C69')}${r(12,10,21,3,'#DFEADF')}</g>
      ${r(62,34,16,4,'#D3A85B')}
    </g>
    <g data-entry-id="roof-hatch" data-entry-kind="roof-hatch" transform="translate(${roof.x-38} ${roof.y-6}) rotate(27)">
      ${r(0,0,78,25,'#87553E')}${r(4,4,70,17,'#B87555')}
      <g data-entry-panel>${r(4,4,70,17,'#C57D62')}${r(54,11,9,4,'#D3A85B')}</g>
    </g>
    ${ladderMarkup('left-ladder',left.x-54,left.y-6)}${ladderMarkup('ladder',right.x+60,right.y-6)}${ladderMarkup('roof-ladder',right.x+60,roof.y+70)}
  </svg>`;
}
