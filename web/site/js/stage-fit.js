// Fits the scene into the part of the hero that the card, header and footer leave
// free, so no character, route or house detail ever passes under them.
// Pure placement math first (tested in tests/stage.test.mjs), DOM measuring after.
export const GRID = { w: 2880, h: 1800 };

// bounds: grid box that must stay visible. region: free screen box {x,y,w,h}.
// view: hero size {w,h}. Returns the world's screen box and scale (px per grid unit).
export function placeWorld(bounds, region, view) {
  const scale = Math.max(0.01, Math.min(region.w / bounds.w, region.h / bounds.h));
  const width = GRID.w * scale, height = GRID.h * scale;
  let left = region.x + (region.w - bounds.w * scale) / 2 - bounds.x * scale;
  let top = region.y + (region.h - bounds.h * scale) / 2 - bounds.y * scale;
  // Use the slack to cover more of the hero with the artwork, but never move the
  // protected box outside the free region.
  const slack = {
    up: top + bounds.y * scale - region.y,
    down: region.y + region.h - (top + (bounds.y + bounds.h) * scale),
    left: left + bounds.x * scale - region.x,
    right: region.x + region.w - (left + (bounds.x + bounds.w) * scale),
  };
  // Spare height goes above the scene: the ground sits low, just over the footer, and the
  // night sky (tiled beyond the world by the page) fills the top.
  top += Math.max(0, slack.down);
  if (left + width < view.w) left += Math.min(view.w - left - width, Math.max(0, slack.right));
  else if (left > 0) left -= Math.min(left, Math.max(0, slack.left));
  return { scale, left, top, width, height };
}

const GAP = 14;
// Wide screens: the card is a left column, the scene uses everything to its right.
// Narrow screens: the card sits on top, the scene uses the band below it.
export function freeRegion(hero, panel, header, footer, wide) {
  const h = hero.getBoundingClientRect(), p = panel.getBoundingClientRect();
  const head = header.getBoundingClientRect(), foot = footer.getBoundingClientRect();
  const bottom = Math.min(h.height, foot.top - h.top) - GAP;
  if (wide) {
    const x = p.right - h.left + GAP * 2, y = head.bottom - h.top + 4;
    return { x, y, w: Math.max(80, h.width - x - GAP), h: Math.max(80, bottom - y) };
  }
  const y = p.bottom - h.top + GAP;
  return { x: GAP / 2, y, w: Math.max(80, h.width - GAP), h: Math.max(80, bottom - y) };
}
