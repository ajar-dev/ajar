// Narration for the access simulation. Every line comes from the check result:
// a scene spot is one capability id, and the line states that capability's status
// for the simulated role. The characters stand in for one collaborator with that
// role, so the narration never names them. Lines are timed to the moment a
// character reaches the spot (sampled from simulationFrame), so the text and the
// picture describe the same check.
import { simulationFrame } from './motion.js';
import { title } from './analysis.js';

// Which capability each spot checks. Doors follow the role ladder (one capability
// that each level adds); the chosen role's door also checks release automation,
// because that is the result that opens it.
export const doorChecks = ['propose_via_fork', 'triage_issues_prs', 'push_branches', 'change_rulesets'];
export const doorEntryCheck = 'run_release_automation';
export const siteChecks = Object.freeze({
  'left-window': 'create_tags',
  'side-hatch': 'overwrite_repo_secrets',
  'right-window': 'read_repo_secrets',
  chimney: 'replace_release_assets',
  skylight: 'trigger_tag_workflows',
  'roof-hatch': 'run_credentialed_workflow',
});
export const siteNames = Object.freeze({
  doors: 'Doors', 'left-window': 'Left window', 'side-hatch': 'Side hatch', 'right-window': 'Right window',
  chimney: 'Chimney', skylight: 'Skylight', 'roof-hatch': 'Roof hatch',
});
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
export function checkLine(site, id, model, data) {
  const cap = model.caps?.[id], status = cap?.status || 'unknown', [verb, noun] = phrases[id];
  const name = siteNames[site];
  if (status === 'yes') return { status, text: `${name}: can ${verb}` };
  if (status === 'gated') return { status, text: `${name}: can ${verb} only after another person approves` };
  if (status === 'no') {
    const change = blockingChange(id, model, data);
    return { status, text: change ? `Blocked: ${changeNames[change.id] || 'a recommended change'} stops ${noun}` : `${name}: cannot ${verb}` };
  }
  return { status: 'unknown', text: `Couldn't confirm: ${noun}; ${unknownReason(model, data)}. Treated as not safe.` };
}
export function vaultLine(model, data) {
  switch (model.outcome) {
    case 'reachable': return { status: 'yes', text: 'Vault: workflow credential reachable' };
    case 'approval': return { status: 'gated', text: 'Vault: a credential needs another person’s approval' };
    case 'blocked': return { status: 'no', text: 'Vault: no credential reachable in this check' };
    default: return { status: 'unknown', text: `Couldn't confirm: vault access; ${unknownReason(model, data)}. Treated as not safe.` };
  }
}
const contactPoses = new Set(['knock', 'handle', 'push', 'probe', 'inspect']);
// Every moment a character makes contact with a spot, in order: {p, actor, site, door}.
export function contacts(model, end = .66, step = .0005) {
  const found = [], last = [null, null, null];
  for (let p = 0; p < end; p += step) {
    const f = simulationFrame(model, p);
    f.actors.forEach((a, i) => {
      const touching = i === 0 ? f.attempts[0] : contactPoses.has(a.pose) && Boolean(f.locations?.[i]);
      const key = touching ? (i === 0 ? `door-${f.attemptDoor}` : f.locations[i]) : null;
      if (key && key !== last[i]) found.push({ p, actor: i, site: i === 0 ? 'doors' : f.locations[i], door: i === 0 ? f.attemptDoor : null });
      last[i] = key;
    });
  }
  return found;
}
export function narrationSteps(model, data) {
  const steps = [{ p: 0, status: 'info', text: `Simulating ${title(model.role)} access…` }];
  if (model.outcome === 'unavailable') return steps;
  const touch = contacts(model), lastDoor = model.route[model.route.length - 1];
  for (const c of touch) {
    if (c.site === 'doors') {
      steps.push({ p: c.p, site: 'doors', id: doorChecks[c.door], ...checkLine('doors', doorChecks[c.door], model, data) });
      if (c.door === lastDoor) {
        const p = c.p + (.66 - c.p) * .35;
        steps.push({ p, site: 'doors', id: doorEntryCheck, ...checkLine('doors', doorEntryCheck, model, data) });
      }
    } else steps.push({ p: c.p, site: c.site, id: siteChecks[c.site], ...checkLine(c.site, siteChecks[c.site], model, data) });
  }
  steps.push({ p: .66, site: 'vault', ...vaultLine(model, data) });
  return steps.sort((a, b) => a.p - b.p);
}
// What the log shows: consecutive "Couldn't confirm" steps fold into one line
// ("Couldn't confirm 9 paths for Read. Treated as not safe."). The steps themselves
// stay one per spot, so each spot in the scene still gets its own "?".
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
