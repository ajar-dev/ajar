// Narration for the access simulation. Every line comes from the check result: each
// visit in the choreography checks one capability id, and the line states that
// capability's status for the simulated role. The characters stand in for one
// collaborator with that role, so the narration never names them. A line is released
// at the exact moment its character arrives (the visit's time in the plan), so the
// text and the picture describe the same check.
import { choreography, simulationFrame, TIMING } from './motion.js';
import { doorChecks, doorEntryCheck, siteChecks, siteNames } from './checks.js';
import { verbFor, questionLine, vaultVerb, openingLine, foldedUnknownLine } from './story.js';
export { doorChecks, doorEntryCheck, siteChecks, siteNames };

// The text of each line comes from js/story.js: the question being checked and its answer,
// always about the chosen role (never another role, never the name of the place).
function unknownLine(model, verb) { return { status: 'unknown', text: questionLine(model.role, verb, 'unknown') }; }
// The what-if change that turned this capability off, read from its recorded effects.
function blockingChange(id, model, data) {
  if (!model.whatIf) return null;
  const changes = [...(data?.recommendation?.required_changes || []), ...(data?.protections?.changes || []), ...(data?.protections?.required_if_raised || [])];
  return changes.find(c => (c.effects || []).some(e => e.id === id && e.before !== 'no' && e.after === 'no')) || null;
}
// key: 'door-N' or a site id; it only tells the scene which place lights up.
export function checkLine(key, id, model, data) {
  const cap = model.caps?.[id], status = cap?.status || 'unknown', verb = verbFor(id, cap);
  if (status === 'yes' || status === 'gated') return { status, text: questionLine(model.role, verb, status) };
  if (status === 'no') return { status, text: questionLine(model.role, verb, 'no', blockingChange(id, model, data)?.id || null) };
  return unknownLine(model, verb);
}
// The vault line: can the role reach a credential, from the outcome.
export function vaultLine(model) {
  switch (model.outcome) {
    case 'reachable': return { status: 'yes', text: questionLine(model.role, vaultVerb, 'yes') };
    case 'approval': return { status: 'gated', text: questionLine(model.role, vaultVerb, 'gated') };
    case 'blocked': return { status: 'no', text: questionLine(model.role, vaultVerb, 'no') };
    default: return unknownLine(model, vaultVerb);
  }
}
// Every moment a character makes contact with a place, read back from the frames:
// {p, actor, key}. Used by the tests to prove each line has a matching contact.
export function contacts(model, step = .0005) {
  const plan = choreography(model), found = [], last = [null, null, null];
  for (let p = 0; p < plan.vaultAt / plan.total; p += step) {
    simulationFrame(model, p).touch.forEach((key, i) => {
      if (key && key !== last[i]) found.push({ p, actor: i, key });
      last[i] = key;
    });
  }
  return found;
}
export function narrationSteps(model, data) {
  const opening = { p: 0, ms: 0, status: 'info', text: openingLine(data, model.role) };
  if (model.outcome === 'unavailable') return [opening];
  const plan = choreography(model);
  // The opening line comes one gap before the first visit, so every line, the first
  // included, stays the same ~1.4 s (the characters notice and stand up meanwhile).
  opening.ms = plan.visits.length ? Math.max(0, plan.visits[0].at - TIMING.gap) : 0;
  opening.p = opening.ms / plan.total;
  const steps = [opening];
  for (const v of plan.visits) {
    steps.push({ p: v.at / plan.total, ms: v.at, actor: v.actor, key: v.key, site: v.site, door: v.door, id: v.check, ...checkLine(v.key, v.check, model, data) });
  }
  steps.push({ p: plan.vaultAt / plan.total, ms: plan.vaultAt, site: 'vault', ...vaultLine(model) });
  return steps;
}
export const LINE_GAP_MS = TIMING.gap;
// What the log shows: consecutive "Couldn't confirm" steps fold into one line
// ("Couldn't confirm 9 things Read could do. Treated as not safe."). The steps themselves
// stay one per place, so each place in the scene still gets its own "?".
export function logLines(steps, role) {
  const lines = [];
  for (const step of steps) {
    const last = lines.at(-1);
    if (step.status === 'unknown' && last?.status === 'unknown') {
      last.count++; last.text = foldedUnknownLine(role, last.count);
    } else lines.push({ status: step.status || 'info', text: step.text, count: 1 });
  }
  return lines;
}
