import { layoutFor, housePoint, doorCenters, windowEntry, roofEntry } from './geometry.js';
export { doorCenters } from './geometry.js';
// Separate entries are a visual metaphor for one permission result, never
// independent AI findings. A closed entry can wiggle without becoming open.
const clamp = x => Math.max(0, Math.min(1, x));
const ease = x => { x = clamp(x); return x * x * (3 - 2 * x); };
const mix = (a, b, t) => a + (b - a) * t;
const point = (a, b, t) => ({ x: mix(a.x, b.x, ease(t)), y: mix(a.y, b.y, ease(t)) });
export function leisureState(seconds, reduced = false, layout = layoutFor(1280)) {
  const t = reduced ? 0 : seconds, play = layout.playground;
  const angle = reduced ? 0 : Math.sin(t * Math.PI * 2 / 4.8) * 8;
  const rad = angle * Math.PI / 180, dx = play.half * Math.cos(rad), dy = play.half * Math.sin(rad);
  return { angle, actors: [
    { x: play.x - dx, y: play.y - dy + 24, pose: 'happy-sit', walking: false, red: false, opacity: 1 },
    { x: play.x + dx, y: play.y + dy + 12, pose: 'happy-sit', walking: false, red: false, opacity: 1 },
    { x: play.x + Math.sin(t * .8) * 24, y: play.y - 125 + Math.sin(t * 1.5) * 14, pose: 'idle', walking: false, red: false, opacity: 1 },
  ] };
}
export function entryForModel(model) {
  if (model.outcome !== 'reachable') return null;
  const byCapability = { run_release_automation: 0, read_repo_secrets: 1, run_credentialed_workflow: 2 };
  if (model.selected?.status === 'yes' && byCapability[model.selected.id] !== undefined) return byCapability[model.selected.id];
  for (const id of Object.keys(byCapability)) if (model.caps?.[id]?.status === 'yes') return byCapability[id];
  return null;
}
function probes(model, p, start, layout) {
  const hp = value => housePoint(value, layout), begins = start.actors;
  const ground = [{ x: begins[0].x - 22, y: layout.playground.floor }, { x: begins[1].x + 22, y: layout.playground.floor }];
  const base = hp({ x: 1096, y: 1400 }), gptBase = hp({ x: 1960, y: 1400 });
  let c, gpt, cTrying = false, door = model.rank;
  if (p < .08) { c = point(begins[0], ground[0], p / .08); gpt = point(begins[1], ground[1], p / .08); }
  else if (p < .18) { c = point(ground[0], base, (p - .08) / .10); gpt = point(ground[1], gptBase, (p - .08) / .10); }
  else {
    const route = model.route?.length ? model.route : [model.rank];
    const scaled = clamp((p - .18) / .44) * route.length;
    const index = Math.min(route.length - 1, Math.floor(scaled)), local = scaled - index;
    door = route[index];
    const from = hp({ x: index ? doorCenters[route[index - 1]] : 1096, y: 1400 });
    c = point(from, hp({ x: doorCenters[door], y: 1400 }), local / .40);
    cTrying = local >= .40 || p >= .62;
    gpt = point(gptBase, hp(windowEntry), (p - .18) / .16);
  }
  return { positions: [c, gpt, point(begins[2], hp(roofEntry), p / .32)], attempts: [cTrying, p >= .34, p >= .32], door };
}
export function simulationFrame(model, progress, start = leisureState(0), layout = layoutFor(1280)) {
  const p = clamp(progress);
  if (model.outcome === 'unavailable') return { actors: start.actors, stage: 'unavailable', winner: null, openDoor: false, openWindow: false, openRoof: false, inside: false, attempts: [false,false,false] };
  const winner = entryForModel(model), hp = value => housePoint(value, layout);
  const entry = hp(winner === 0 ? { x: doorCenters[model.rank], y: 1400 } : winner === 1 ? windowEntry : roofEntry);
  const probe = probes(model, Math.min(p,.76), start, layout);
  let positions = probe.positions, attempts = probe.attempts;
  let stage = p < .18 ? 'leaving-play' : p < .34 ? 'separate-routes' : 'trying-entries';
  let opacity = [1,1,1];
  if (p >= .76 && winner !== null) {
    stage = 'route-confirmed'; attempts = [false,false,false];
    positions = probe.positions.map((from,i) => point(from, { x: entry.x + (i-1)*12, y: entry.y + (i===2?-18:0) }, (p-.77-i*.008)/.11));
    if (p >= .88) { stage = 'entering'; opacity = opacity.map((_,i)=>1-clamp((p-.88-i*.01)/.05)); }
    if (p >= .95) {
      stage = 'inside'; positions = [1332,1440,1548].map(x=>hp({ x,y:1088 }));
      opacity = [0,1,2].map(i=>clamp((p-.95-i*.005)/.03));
    }
  } else if (p >= .76) { attempts = [false,false,false]; stage = model.outcome === 'unknown' ? 'unknown' : model.outcome === 'approval' ? 'approval' : 'blocked'; }
  const climbing = p >= .18 && p < .34;
  return { stage, winner, attempts, attemptDoor: probe.door, inside: stage === 'inside',
    actors: positions.map((pos,i) => ({ ...pos, red:true, opacity:opacity[i],
      walking: (i===0 && !attempts[0] && p<.62) || (i===1 && p<.34) || (p>=.77 && p<.93 && winner!==null && i!==winner),
      pose: attempts[i] ? ['knock','push','probe'][i] : i===1 && climbing ? 'climb' : winner===i && p>=.76 && p<.88 ? 'signal' : 'idle',
    })),
    openDoor: winner===0 && p>=.76, openWindow: winner===1 && p>=.76, openRoof: winner===2 && p>=.76,
  };
}
