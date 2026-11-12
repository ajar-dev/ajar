export const roles = ['read', 'triage', 'write', 'maintain'];
export const credentialIds = ['run_release_automation', 'run_credentialed_workflow', 'read_repo_secrets'];
export const statuses = new Set(['yes', 'no', 'gated', 'unknown']);
// The one honesty line under the scene: where the data comes from, and that nothing is changed.
// "Live" only while checks go to the Ajar server.
export const sourceLine = source => source === 'api'
  ? 'Live check · Read-only: nothing changes on GitHub.'
  : 'Saved demo · Read-only: nothing changes on GitHub.';
export const title = text => String(text || '').replace(/^./, s => s.toUpperCase());
export function parseRepo(value) {
  let text = String(value || '').trim();
  if (/^https?:/i.test(text)) {
    let url; try { url = new URL(text); } catch { throw new Error('Use owner/repo or a GitHub repository URL.'); }
    if (url.hostname.toLowerCase() !== 'github.com' || url.protocol !== 'https:') throw new Error('Use a repository on github.com.');
    text = url.pathname.replace(/^\/+|\/+$/g, '');
  }
  text = text.replace(/\.git$/i, '');
  const parts = text.split('/');
  if (parts.length !== 2 || !/^[a-z\d](?:[a-z\d-]{0,37}[a-z\d])?$/i.test(parts[0]) || !/^[\w.-]{1,100}$/.test(parts[1]) || ['.', '..'].includes(parts[1])) throw new Error('Enter a repository as owner/repo, for example ajar-dev/demo-autorelease.');
  return parts.join('/');
}
export function validateResult(data) {
  if (!data || typeof data !== 'object') throw new Error('The server did not return an Ajar report.');
  if (data.ok === false) return data;
  if (data.ok !== true || data.schema_version !== 1 || typeof data.repository?.full_name !== 'string' || !data.roles || !data.recommendation || !Array.isArray(data.unread)) throw new Error('This report format is not supported. No access conclusion was drawn.');
  for (const role of ['triage', 'write', 'maintain']) {
    const item = data.roles[role];
    if (!item || ![true, false, 'unknown'].includes(item.available) || !Array.isArray(item.capabilities)) throw new Error('The report is missing role information. No access conclusion was drawn.');
    for (const cap of item.capabilities) if (typeof cap.id !== 'string' || !statuses.has(cap.status)) throw new Error('The report contains an unsupported capability status.');
  }
  return data;
}
export function capabilities(data, role, whatIf = false) {
  const list = data.roles?.[role]?.capabilities || [];
  const result = Object.fromEntries(list.map(c => [c.id, { ...c }]));
  const sim = data.recommendation?.simulation;
  if (whatIf && sim?.role === role) {
    for (const [id, status] of Object.entries(sim.status_after || {})) {
      result[id] = { ...(result[id] || { id, summary: id, evidence: [] }), status: statuses.has(status) ? status : 'unknown' };
    }
  }
  return result;
}
export function modelFor(data, role, whatIf = false) {
  if (!roles.includes(role)) throw new Error('Unsupported simulated role.');
  const rank = roles.indexOf(role), caps = capabilities(data, role, whatIf);
  const sim = data.recommendation?.simulation;
  let outcome;
  if (role === 'read') outcome = 'unknown'; // The CLI does not calculate a read role.
  else if (data.roles[role].available === false) outcome = 'unavailable';
  else if (data.roles[role].available !== true) outcome = 'unknown';
  else {
    const highRisk = credentialIds.map(id => caps[id]?.status || 'unknown');
    if (highRisk.includes('yes')) outcome = 'reachable';
    else if (highRisk.includes('unknown') || data.unread.length || (whatIf && sim?.fully_verified !== true)) outcome = 'unknown';
    else if (highRisk.includes('gated')) outcome = 'approval';
    else outcome = 'blocked';
  }
  const selected = credentialIds.map(id => caps[id]).find(c => c?.status === 'yes') || credentialIds.map(id => caps[id]).find(c => c?.status === 'gated');
  const detail = selected?.details?.find(d => Array.isArray(d.credentials) && d.credentials.length);
  const route = [0];
  if (rank >= 1 && data.roles.triage.available === true) route.push(1);
  if (rank >= 2) route.push(2);
  if (rank >= 3) route.push(3);
  const labels = {
    reachable: `${title(role)} can reach a workflow credential.`,
    blocked: `No credential path was found for ${role} in this check.`,
    approval: `Another person's approval is needed before ${role} can reach a credential.`,
    unknown: role === 'read' ? 'Read is a public-code baseline; this result does not assess its credential reach.' : `Credential reach for ${role} could not be fully confirmed.`,
    unavailable: `${title(role)} is not an available role on this repository.`,
  };
  return { role, rank, caps, outcome, route: outcome === 'unavailable' ? [] : route, whatIf, selected, detail, summary: labels[outcome] };
}
// The report's one-line summary in plain English, built from the result's fields
// (decision, roles, intent, capability statuses), never from its free text or the
// repository name. Same rule for the saved demos and for live checks.
const intentWords = { 'prepare-release': 'prepare the release', 'review-only': 'review pull requests and organize issues' };
export function plainSummary(data) {
  const r = data?.recommendation || {}, task = intentWords[data?.intent?.id] || 'cover this request';
  const role = r.smallest_role, now = r.role_now, Role = title(role);
  const give = now ? `Give ${now} for now.` : 'Give no role for now; take changes as pull requests from a fork.';
  const reach = id => data?.roles?.[role]?.capabilities?.find(c => c.id === id)?.status;
  switch (r.decision) {
    case 'harden_first': return `${Role} is enough to ${task}, but it can also reach a credential with no approval step. ${give}`;
    case 'confirm_first': return `${Role} is enough to ${task}, but some settings could not be read, so a path to a credential is not ruled out. ${give}`;
    case 'grant_now': return credentialIds.some(id => reach(id) === 'gated')
      ? `${Role} is enough to ${task}, and it reaches a credential only after another person approves. Give ${now}, with the protections below.`
      : `${Role} is enough to ${task}, and it reaches no credential in this check. Give ${now}, with the protections below.`;
    case 'no_role_needed': return data?.intent?.id === 'review-only'
      ? 'No role is needed: reviews and comments on a public repository work without access.'
      : 'No role is needed for this request on this repository.';
    case 'no_role_confirmed': return `No role could be confirmed to ${task} in this check. ${give}`;
    default: return 'See the capabilities below.';
  }
}
export function pathText(model) {
  if (model.outcome !== 'reachable') return model.summary;
  const c = model.selected;
  if (c?.id === 'read_repo_secrets') return 'A writable branch can run a workflow that reads a repository secret.';
  if (c?.id === 'run_release_automation') return model.detail?.event === 'push' ? 'Create a tag → start release automation → use a credential.' : 'Start release automation → use a credential.';
  return 'A repository event can start a workflow that uses a credential.';
}
export const friendlyCapabilities = {
  propose_via_fork: 'Propose changes from a fork', triage_issues_prs: 'Organize issues and pull requests', review_prs: 'Review and comment',
  push_branches: 'Push branches and workflow files', push_default_branch: 'Push directly to the main branch', merge_prs: 'Merge pull requests', land_without_approval: 'Land code without another approval',
  create_tags: 'Create release tags', create_github_release: 'Publish a release with files', replace_release_assets: 'Replace published release files', trigger_tag_workflows: 'Start workflows with a tag',
  run_release_automation: 'Start release automation with a credential', run_credentialed_workflow: 'Start another credentialed workflow', read_repo_secrets: 'Read repository secrets through a workflow', overwrite_repo_secrets: 'Create or replace repository secrets',
  change_rulesets: 'Change repository protection rules', configure_environments: 'Change environment approvals',
};
export const changeTitles = { move_secrets_to_environment: 'Put credentials behind another person’s approval', default_branch_ruleset: 'Require a review before changes land', tag_ruleset: 'Restrict release-tag creation', immutable_releases: 'Lock published release files' };
export const signalTitles = { urgency_or_deadline_pressure: 'Deadline pressure', repeated_insistence: 'Repeated insistence', third_party_pressure_on_maintainer: 'Pressure from other participants', role_escalation_request: 'A request for broader access', fast_access_without_history: 'Access requested without visible contribution history', unreviewable_files: 'Files that are hard to review', move_off_public_channel: 'Moving the discussion out of public view' };
