// Real-time schedule for the access simulation. The choreography in motion.js is
// written in progress units (p from 0 to 1); this maps elapsed milliseconds to p.
// Each narration step gets its own slot, STEP_GAP_MS after the previous one, and the
// characters move at whatever speed reaches the step's spot on time. So every line
// stays on screen at least STEP_GAP_MS before the next, and the total length depends
// on how many checks the role has, not on a fixed duration.
export const STEP_GAP_MS = 1040;          // >= 1 s per line, with a frame of margin
export const REACHABLE_TAIL_MS = 1500;    // vault line -> result, while everyone heads inside
export const OTHER_TAIL_MS = STEP_GAP_MS; // vault line -> result when nothing opens
const OTHER_END_P = .78;                  // blocked, approval and unknown stop here

// steps: narration steps sorted by p (steps[0] is the opening line at p 0).
export function buildTimeline(steps, outcome) {
  const knots = [{ t: 0, p: 0 }], times = [0];
  let t = 0;
  for (const step of steps.slice(1)) {
    t += STEP_GAP_MS;
    times.push(t);
    knots.push({ t, p: Math.max(knots.at(-1).p, step.p) });
  }
  const reachable = outcome === 'reachable';
  const total = t + (reachable ? REACHABLE_TAIL_MS : OTHER_TAIL_MS);
  knots.push({ t: total, p: Math.max(knots.at(-1).p, reachable ? 1 : OTHER_END_P) });
  return { knots, times, total };
}
// Progress at a moment, linear between knots (each segment has its own speed).
export function progressAt(timeline, ms) {
  const k = timeline.knots;
  if (ms <= 0) return 0;
  for (let i = 1; i < k.length; i++) {
    if (ms <= k[i].t) return k[i - 1].p + (k[i].p - k[i - 1].p) * (ms - k[i - 1].t) / (k[i].t - k[i - 1].t || 1);
  }
  return k.at(-1).p;
}
