// Narration for the access simulation. Every line comes from the check result: each
// visit in the choreography checks one capability id, and the line states that
// capability's status for the simulated role. The characters stand in for one
// collaborator with that role, so the narration never names them. A line is released
// at the exact moment its character arrives (the visit's time in the plan), so the
// text and the picture describe the same check.
import { choreography, simulationFrame, TIMING } from './motion.js';
import { title } from './analysis.js';
import { doorChecks, doorEntryCheck, siteChecks, siteNames, placeName } from './checks.js';
export { doorChecks, doorEntryCheck, siteChecks, siteNames };

// [what the role can do, short noun for "Blocked: … stops …" and "Couldn't confirm: …"]
const phrases = {
  propose_via_fork: ['propose changes from a fork', 'fork proposals'],
  triage_issues_prs: ['organize issues and pull requests', 'issue and pull request triage'],
  push_branches: ['push to a branch', 'branch pushes'],
  change_rulesets: ['change protection rules', 'protection rule changes'],
  run_release_automation: ['start release automation', 'release automation'],
  create_tags: ['create release tags', 'release tags'],
  overwrite_repo_secrets: ['replace repository secrets', 'secret changes'],
  read_repo_secrets: ['read a secret through a workflow', 'secret reads'],
  replace_release_assets: ['replace published release files', 'release file changes'],
  trigger_tag_workflows: ['start workflows with a tag', 'tag workflows'],
  run_credentialed_workflow: ['start a credentialed workflow from a repository event', 'event workflows'],
};
const changeNames = {
  tag_ruleset: 'tag ruleset', default_branch_ruleset: 'branch ruleset',
  move_secrets_to_environment: 'environment approval', immutable_releases: 'immutable releases',
};
function unknownReason(model, data) {
  if (model.role === 'read') return 'Read is not calculated';
  const unread = data?.unread || [];
  if (unread.some(u => u?.status === 403 || u?.status === 404)) return 'some settings need admin to read';
  if (unread.length) return 'some settings could not be read';
  if (model.whatIf) return 'the simulated changes are not fully verified';
  return 'the result does not say';
}
// The what-if change that turned this capability off, read from its recorded effects.
function blockingChange(id, model, data) {
  if (!model.whatIf) return null;
  const changes = [...(data?.recommendation?.required_changes || []), ...(data?.protections?.changes || []), ...(data?.protections?.required_if_raised || [])];
  return changes.find(c => (c.effects || []).some(e => e.id === id && e.before !== 'no' && e.after === 'no')) || null;
}
// key: 'door-N' or a site id. The line starts with the place the character reached.
export function checkLine(key, id, model, data) {
  const cap = model.caps?.[id], status = cap?.status || 'unknown', [verb, noun] = phrases[id];
  const name = placeName(key);
  if (status === 'yes') return { status, text: `${name}: can ${verb}` };
  if (status === 'gated') return { status, text: `${name}: can ${verb} only after another person approves` };
  if (status === 'no') {
    const change = blockingChange(id, model, data);
    return { status, text: change ? `Blocked: ${changeNames[change.id] || 'a recommended change'} stops ${noun}` : `${name}: cannot ${verb}` };
  }
  return { status: 'unknown', text: `Couldn't confirm: ${noun}; ${unknownReason(model, data)}. Treated as not safe.` };
}
const list = names => names.length < 3 ? names.join(' and ') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`;
// The vault line. When the route opens it names the way (or ways) in that the result opened.
export function vaultLine(model, data, plan = choreography(model)) {
  switch (model.outcome) {
    case 'reachable': {
      const ways = plan.paths.map(p => `the ${p.key.startsWith('door-') ? placeName(p.key) : placeName(p.key).toLowerCase()}`);
      return { status: 'yes', text: `Vault: credential reachable. ${ways.length > 1 ? 'Ways' : 'Way'} in: ${list(ways)}` };
    }
    case 'approval': return { status: 'gated', text: 'Vault: a credential needs another person’s approval' };
    case 'blocked': return { status: 'no', text: 'Vault: no credential reachable in this check' };
    default: return { status: 'unknown', text: `Couldn't confirm: vault access; ${unknownReason(model, data)}. Treated as not safe.` };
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
  const opening = { p: 0, ms: 0, status: 'info', text: `Simulating ${title(model.role)} access…` };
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
  steps.push({ p: plan.vaultAt / plan.total, ms: plan.vaultAt, site: 'vault', ...vaultLine(model, data, plan) });
  return steps;
}
export const LINE_GAP_MS = TIMING.gap;
// What the log shows: consecutive "Couldn't confirm" steps fold into one line
// ("Couldn't confirm 9 paths for Read. Treated as not safe."). The steps themselves
// stay one per place, so each place in the scene still gets its own "?".
export function logLines(steps, role) {
  const lines = [];
  for (const step of steps) {
    const last = lines.at(-1);
    if (step.status === 'unknown' && last?.status === 'unknown') {
      last.count++; last.text = `Couldn't confirm ${last.count} paths for ${title(role)}. Treated as not safe.`;
    } else lines.push({ status: step.status || 'info', text: step.text, count: 1 });
  }
  return lines;
}
