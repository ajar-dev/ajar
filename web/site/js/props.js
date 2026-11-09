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
export function entryPropsMarkup() {
  return `<svg class="entry-props-layer" viewBox="0 0 2880 1800" aria-hidden="true">
    <g data-prop="window" shape-rendering="crispEdges">
      ${r(1868,1184,64,80,'#547C69')}${r(1876,1192,48,64,'#29474A')}
      <g data-window-panel>${r(1880,1196,40,56,'#AEC1B9')}${r(1896,1196,4,56,'#547C69')}${r(1880,1220,40,4,'#547C69')}</g>
      ${r(1860,1264,80,8,'#D3A85B')}
    </g>
    <g data-prop="ladder" shape-rendering="crispEdges" opacity="0">
      ${r(1944,1260,5,140,'#B79567')}${r(1972,1260,5,140,'#B79567')}
      ${[1272,1296,1320,1344,1368,1392].map(y=>r(1944,y,33,4,'#B79567')).join('')}
    </g>
    <g data-prop="roof-ladder" shape-rendering="crispEdges" opacity="0">
      ${r(1944,1080,5,320,'#B79567')}${r(1972,1080,5,320,'#B79567')}
      ${Array.from({length:13},(_,i)=>r(1944,1092+i*24,33,4,'#B79567')).join('')}
    </g>
    <g data-prop="roof-hatch" transform="translate(1802 1004) rotate(27)">
      ${r(0,0,78,25,'#87553E')}${r(4,4,70,17,'#B87555')}
      <g data-roof-panel>${r(4,4,70,17,'#C57D62')}${r(54,11,9,4,'#D3A85B')}</g>
    </g>
  </svg>`;
}
