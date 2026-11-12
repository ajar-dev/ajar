// Real-time schedule for the access simulation. The choreography (motion.js) places
// every visit at its own millisecond, TIMING.gap apart, and the characters move with
// eased starts and stops in between. Progress p is simply elapsed time over the total,
// so motion speed never jumps between lines.
import { TIMING } from './motion.js';
export const STEP_GAP_MS = TIMING.gap;

// steps: narration steps with their time (ms); total: the plan's length in ms.
export function buildTimeline(steps, total) {
  return { times: steps.map(s => s.ms ?? 0), total };
}
export function progressAt(timeline, ms) {
  if (!(ms > 0)) return 0;
  return Math.min(1, ms / timeline.total);
}
