// Name tags under the characters never overlap (tests/tags.test.mjs checks every frame).
// The choreography already keeps characters that stand still apart (motion.js, CROWD);
// this handles what is left, in screen pixels:
// - two characters standing still whose tags still touch (a phone, neighbouring doors,
//   the three of them in the vault), or a tag that would cover a door caption: the tag
//   goes above its head (rows above heads stack);
// - a character walking or flying past another: its tag fades out just before the two
//   tags would touch, and back in once it has passed.
// items: [{x, y, w, h, opacity, moving, head}] in px. x, y: the feet; w, h: tag size;
// head: sprite height above the feet. Returns [{alpha, up, top}] (top: tag top from the feet, in px).
export const TAG_GAP = 3;
// PAD: the page snaps characters to whole device pixels, so tags are kept 1 px further apart.
const RAMP = 8, PAD = 1;
const clamp = x => Math.max(0, Math.min(1, x));
// up: 0 under the feet; 1, 2… rows above the head.
export function tagBox(item, up) {
  const top = up ? item.y - item.head - TAG_GAP - item.h - (up - 1) * (item.h + TAG_GAP) : item.y + TAG_GAP;
  return { x0: item.x - item.w / 2, x1: item.x + item.w / 2, y0: top, y1: top + item.h };
}
export const touching = (a, b, pad = 0) => a.x0 < b.x1 + pad && b.x0 < a.x1 + pad && a.y0 < b.y1 + pad && b.y0 < a.y1 + pad;
// 1 when the boxes touch, falling to 0 at RAMP px apart (both ways).
function closeness(a, b) {
  const gx = Math.max(0, a.x0 - b.x1 - PAD, b.x0 - a.x1 - PAD), gy = Math.max(0, a.y0 - b.y1 - PAD, b.y0 - a.y1 - PAD);
  return clamp(1 - gx / RAMP) * clamp(1 - gy / RAMP);
}
// obstacles: boxes the tags should not cover (the door captions), in the same px.
export function placeTags(items, obstacles = []) {
  const n = items.length, up = items.map(() => 0), alpha = items.map(() => 1);
  const shown = k => items[k].opacity > 0.1, still = k => !items[k].moving && shown(k);
  const box = k => tagBox(items[k], up[k]);
  // A still tag under a door caption, or the one with the most still neighbours, goes
  // above its head; tags above heads stack in rows.
  for (let round = 0; round < 2 * n; round++) {
    const hits = items.map((_, k) => still(k) && !up[k] && obstacles.some(o => touching(box(k), o, PAD)) ? n : 0);
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++)
      if (still(i) && still(j) && !up[i] && !up[j] && touching(box(i), box(j), PAD)) { hits[i]++; hits[j]++; }
    let pick = -1;
    for (let k = 0; k < n; k++) if (hits[k] && (pick < 0 || hits[k] >= hits[pick])) pick = k;
    if (pick < 0) break;
    up[pick] = 1;
    while (up[pick] < n && items.some((_, k) => k !== pick && up[k] && touching(box(pick), box(k), PAD))) up[pick]++;
  }
  // Still tags first, then moving ones; each fades against the ones before it.
  const order = [...items.keys()].sort((a, b) => (items[a].moving - items[b].moving) || a - b);
  order.forEach((p, n2) => {
    for (const q of order.slice(0, n2)) {
      const seen = clamp(alpha[q] * items[q].opacity / 0.1);
      const c = items[p].moving || items[q].moving ? closeness(box(p), box(q)) : touching(box(p), box(q), PAD) ? 1 : 0;
      alpha[p] = Math.min(alpha[p], 1 - c * seen);
    }
  });
  return items.map((it, k) => ({ alpha: alpha[k], up: up[k], top: box(k).y0 - it.y }));
}
