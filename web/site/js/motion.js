// The three entry points are visual metaphors for one rule-based permission check.
// They never create independent AI findings or override the supplied JSON.
const clamp = x => Math.max(0, Math.min(1, x));
const ease = x => { x = clamp(x); return x * x * (3 - 2 * x); };
const mix = (a, b, t) => a + (b - a) * t;
const point = (a, b, t) => ({ x: mix(a.x, b.x, ease(t)), y: mix(a.y, b.y, ease(t)) });
export const doorCenters = [1096, 1326, 1556, 1785];
export const playEquipment = { x: 1440, y: 1450, half: 188, floor: 1535 };
export const windowEntry = { x: 1900, y: 1266 };
export const roofEntry = { x: 1840, y: 1010 };

export function leisureState(seconds, reduced = false) {
  const t = reduced ? 0 : seconds;
  const angle = reduced ? 0 : Math.sin(t * Math.PI * 2 / 4.8) * 8;
  const radians = angle * Math.PI / 180;
  const dx = playEquipment.half * Math.cos(radians), dy = playEquipment.half * Math.sin(radians);
  return {
    angle,
    actors: [
      { x: 1440 - dx, y: 1450 - dy + 24, pose: 'happy-sit', walking: false, red: false, opacity: 1 },
      { x: 1440 + dx, y: 1450 + dy + 12, pose: 'happy-sit', walking: false, red: false, opacity: 1 },
      { x: 1440 + Math.sin(t * .8) * 24, y: 1260 + Math.sin(t * 1.5) * 14, pose: 'idle', walking: false, red: false, opacity: 1 },
    ],
  };
}
export function entryForModel(model) {
  if (model.outcome !== 'reachable') return null;
  const byCapability = { run_release_automation: 0, read_repo_secrets: 1, run_credentialed_workflow: 2 };
  if (model.selected?.status === 'yes' && byCapability[model.selected.id] !== undefined) return byCapability[model.selected.id];
  for (const id of Object.keys(byCapability)) if (model.caps?.[id]?.status === 'yes') return byCapability[id];
  return null;
}
function probePositions(model, p, start) {
  const begins = start.actors;
  const grounded = [{ x: begins[0].x - 22, y: 1535 }, { x: begins[1].x + 22, y: 1535 }];
  const claudeBase = { x: 1096, y: 1400 }, gptBase = { x: 1960, y: 1400 };
  const result = [];
  if (p < .08) {
    result[0] = point(begins[0], grounded[0], p / .08);
    result[1] = point(begins[1], grounded[1], p / .08);
  } else if (p < .18) {
    result[0] = point(grounded[0], claudeBase, (p - .08) / .10);
    result[1] = point(grounded[1], gptBase, (p - .08) / .10);
  } else {
    const route = model.route?.length ? model.route : [model.rank];
    const scaled = clamp((p - .18) / .40) * route.length;
    const index = Math.min(route.length - 1, Math.floor(scaled));
    const from = index ? doorCenters[route[index - 1]] : 1096;
    result[0] = point({ x: from, y: 1400 }, { x: doorCenters[route[index]], y: 1400 }, scaled - index);
    result[1] = point(gptBase, windowEntry, (p - .18) / .40);
  }
  result[2] = point(begins[2], roofEntry, p / .58);
  return result;
}
export function simulationFrame(model, progress, start = leisureState(0)) {
  const p = clamp(progress);
  if (model.outcome === 'unavailable') return { actors: start.actors, stage: 'unavailable', winner: null, openDoor: false, openWindow: false, openRoof: false, inside: false };
  const winner = entryForModel(model);
  const entry = winner === 0 ? { x: doorCenters[model.rank], y: 1400 } : winner === 1 ? windowEntry : roofEntry;
  let positions = probePositions(model, Math.min(p, .70), start);
  let stage = p < .18 ? 'leaving-play' : p < .58 ? 'separate-routes' : 'checking-entries';
  let opacity = [1, 1, 1];
  if (p >= .70 && winner !== null) {
    stage = 'route-confirmed';
    const atProbe = probePositions(model, .70, start);
    positions = atProbe.map((from, i) => point(from, { x: entry.x + (i - 1) * 12, y: entry.y + (i === 2 ? -18 : 0) }, (p - .71 - i * .015) / .14));
    if (p >= .86) {
      stage = 'entering';
      opacity = opacity.map((_, i) => 1 - clamp((p - .86 - i * .015) / .06));
    }
    if (p >= .94) {
      stage = 'inside'; positions = [{ x: 1332, y: 1088 }, { x: 1440, y: 1088 }, { x: 1548, y: 1088 }];
      opacity = [0, 1, 2].map(i => clamp((p - .94 - i * .008) / .04));
    }
  } else if (p >= .70) stage = model.outcome === 'unknown' ? 'unknown' : model.outcome === 'approval' ? 'approval' : 'blocked';
  return {
    stage, winner, inside: stage === 'inside',
    actors: positions.map((pos, i) => ({ ...pos, red: true, walking: p < .58 || (p >= .71 && p < .92 && winner !== null && i !== winner), pose: winner === i && p >= .70 && p < .85 ? 'signal' : 'idle', opacity: opacity[i] })),
    openDoor: winner === 0 && p >= .70,
    openWindow: winner === 1 && p >= .70,
    openRoof: winner === 2 && p >= .70,
  };
}
