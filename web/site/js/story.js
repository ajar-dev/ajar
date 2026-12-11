// Plain-English text for the narration and the report. Every sentence is built from the
// check result's fields (capability ids and statuses, details, recommendation, changes,
// unread reads), never from its free text or the repository name, so the saved demos
// and any live check read the same way. Unknown ids fall back to the result's own
// summary; unknown statuses read as "couldn't confirm" and never as safe.
import { title, modelFor, credentialIds } from './analysis.js';
import { config } from './config.js';

// What a role can do, as a verb phrase: "Can Write <verb>?"
export const verbs = {
  propose_via_fork: 'propose changes from a fork',
  triage_issues_prs: 'organize issues and pull requests',
  review_prs: 'review pull requests',
  push_branches: 'push code to a branch',
  push_default_branch: 'push straight to the main branch',
  merge_prs: 'merge pull requests',
  land_without_approval: 'add code without anyone’s review',
  create_tags: 'create release tags',
  create_github_release: 'publish a release with files',
  replace_release_assets: 'replace published release files',
  trigger_tag_workflows: 'start workflows by creating a tag',
  run_release_automation: 'start a release workflow that uses a secret or token',
  run_credentialed_workflow: 'start another workflow that uses a secret or token',
  read_repo_secrets: 'read your secrets with a workflow of their own',
  overwrite_repo_secrets: 'replace your secrets',
  overwrite_environment_secrets: 'replace a secret kept in an environment, without reading it',
  change_rulesets: 'change your protection rules',
  configure_environments: 'change who approves releases',
};
// An id this page does not know yet still gets a readable line, from the result's summary.
export const verbFor = (id, cap) => verbs[id] || String(cap?.summary || 'do one more thing this check looked at').replace(/\s*\(.*?\)\s*/g, ' ').trim();
export const list = (items, word = 'and') => items.length < 3 ? items.join(` ${word} `) : `${items.slice(0, -1).join(', ')} ${word} ${items.at(-1)}`;
const first = (items, n) => items.slice(0, n);
// "secret NAME" and the other labels the core gives a job's credentials.
export function credentialWords(labels = []) {
  const words = labels.map(label => {
    const text = String(label);
    const secret = text.match(/^secret (\S+)$/);
    if (secret) return `the secret ${secret[1]}`;
    if (/^all secrets/.test(text)) return 'all your secrets';
    if (/^inherited secrets/.test(text)) return 'the secrets passed down to it';
    if (/^OIDC token/.test(text)) return 'a sign-in token for outside services';
    return 'a secret or token';
  });
  return list([...new Set(words)]) || 'a secret or token';
}
const secretNames = details => [...new Set((details || []).map(d => d?.secret).filter(s => typeof s === 'string'))];
const secretWords = (names, same = false) => same ? names.length === 1 ? 'that secret' : 'those secrets'
  : names.length === 1 ? `the secret ${names[0]}` : names.length ? `the secrets ${list(names)}` : 'your secrets';
const capsOf = (data, role) => Object.fromEntries((data?.roles?.[role]?.capabilities || []).map(c => [c.id, c]));
const statusOf = (caps, id) => caps[id]?.status || 'unknown';
// Several capabilities shown as one: anything open wins, then anything unconfirmed.
export function combined(statuses) {
  for (const s of ['yes', 'unknown', 'gated']) if (statuses.includes(s)) return s;
  return statuses.length ? 'no' : 'unknown';
}
// GitHub's own "upgrade or make this repository public" answer: the plan lacks the feature, so reading as
// an admin would not help. The core marks those reads with plan: true.
export const notOnPlan = 'not available on this GitHub plan';
function unreadReason(data) {
  const unread = data?.unread || [], plan = unread.filter(u => u?.plan === true), other = unread.filter(u => u?.plan !== true);
  if (other.some(u => u?.status === 403 || u?.status === 404)) return plan.length ? `some settings need an admin to read and others are ${notOnPlan}` : 'some settings need an admin to read';
  if (other.length) return 'some settings could not be read';
  if (plan.length) return `some settings are ${notOnPlan}`;
  return 'the check could not tell';
}

// ---- Narration -------------------------------------------------------------------------
// The simulation's lines: the question being checked and its answer, about the chosen role.
const blockers = { tag_ruleset: 'the release tag rule', default_branch_ruleset: 'the review rule', move_secrets_to_environment: 'the approval step', immutable_releases: 'locking releases' };
// (The what-if run says so in the card's label, "What-if · nothing applied".)
export function openingLine(data, role) {
  return `Checking what someone with ${title(role)} could do in ${String(data?.repository?.full_name || 'this repository')}.`;
}
export function questionLine(role, verb, status, blocker = null) {
  const q = `Can ${title(role)} ${verb}?`;
  if (status === 'yes') return `${q} Yes.`;
  if (status === 'gated') return `${q} Only after another person approves.`;
  if (status === 'no') return blocker ? `${q} No, ${blockers[blocker] || 'a suggested protection'} stops it.` : `${q} No.`;
  return `Couldn't confirm: can ${title(role)} ${verb}? Treated as not safe.`;
}
export const foldedUnknownLine = (role, count) => `Couldn't confirm ${count} things ${title(role)} could do. Treated as not safe.`;
export const vaultVerb = 'use a secret or token without anyone’s approval';

// ---- Card at the end of the animation ----------------------------------------------------
// One line on what the chosen role could do with your secrets and, when there is a way in,
// the chain that gets there (read from the same fields as "What happened"). The model's
// capabilities are used, so the what-if run reads its own result.
const secretOf = label => String(label).match(/^secret (\S+)$/)?.[1];
// Chain: bare secret names ("NPM_TOKEN"), other credentials in words.
const chainCredentials = labels => list([...new Set((labels || []).map(l => secretOf(l) || credentialWords([l])))]) || 'a secret or token';
// Line: "your secret", "your secrets", or "your secrets or tokens" when not all are secrets.
const yourCredentials = (labels = []) => labels.length && labels.every(secretOf)
  ? new Set(labels.map(secretOf)).size === 1 ? 'your secret' : 'your secrets' : 'your secrets or tokens';
const releaseStart = { push: 'Create a release tag', create: 'Create a release tag', release: 'Publish a release' };
const workflowStart = { workflow_dispatch: 'Run a workflow by hand', push: 'Push a branch', create: 'Create a branch' };
export function endCard(model) {
  const Role = title(model.role), caps = model.caps || {}, st = id => caps[id]?.status || 'unknown';
  if (model.outcome === 'unavailable') return { line: `${Role} isn’t a role you can give on this repository.`, chain: '' };
  if (model.role === 'read') return { line: 'Ajar doesn’t work out what Read can reach, so it’s treated as not safe.', chain: '' };
  if (model.outcome === 'reachable') {
    if (st('run_release_automation') === 'yes') {
      const d = openDetail(caps.run_release_automation), start = releaseStart[d?.event];
      return { line: `${Role} could publish a release with ${yourCredentials(d?.credentials)}.`,
        chain: `${start ? `${start} → starts` : 'Start'} your release workflow → uses ${chainCredentials(d?.credentials)}` };
    }
    if (st('run_credentialed_workflow') === 'yes') {
      const d = openDetail(caps.run_credentialed_workflow), start = workflowStart[d?.event] || 'A repository event';
      return { line: `${Role} could use ${yourCredentials(d?.credentials)} without your approval.`,
        chain: `${start} → starts a workflow → uses ${chainCredentials(d?.credentials)}` };
    }
    const names = secretNames(caps.read_repo_secrets?.details);
    return { line: `${Role} could copy ${names.length === 1 ? 'your secret' : 'your secrets'}.`,
      chain: `Push a branch with their own workflow → reads ${names.length ? list(names) : 'your secrets'}` };
  }
  if (model.outcome === 'approval') {
    const gated = credentialIds.map(id => caps[id]).find(c => c?.status === 'gated');
    const noun = gated?.id === 'read_repo_secrets' ? secretNames(gated.details).length === 1 ? 'your secret' : 'your secrets' : yourCredentials(openDetail(gated)?.credentials);
    return { line: `${Role} could use ${noun} only after another person approves.`, chain: '' };
  }
  if (model.outcome === 'blocked') return { line: `${Role} couldn’t use your secrets in this check.`, chain: '' };
  return { line: `Couldn’t confirm whether ${Role} could use your secrets. Treated as not safe.`, chain: '' };
}

// ---- Report: what happened -------------------------------------------------------------
const releaseTrigger = { push: 'They could create a release tag.', create: 'They could create a release tag.', release: 'They could publish a release.' };
const eventWords = { workflow_dispatch: 'by running it by hand', push: 'by pushing a branch', create: 'by creating a branch' };
const openDetail = cap => (cap?.details || []).find(d => d?.status === 'yes' && Array.isArray(d.credentials) && d.credentials.length) || (cap?.details || []).find(d => Array.isArray(d?.credentials) && d.credentials.length);
export function story(data, role) {
  const Role = title(role), model = modelFor(data, role), caps = capsOf(data, role);
  const s = [`You checked what someone with ${Role} could do here.`];
  if (role === 'read') return [...s, 'Ajar doesn’t work out what Read can reach, so this check couldn’t confirm it.', 'That is treated as not safe.'];
  if (model.outcome === 'unavailable') return [...s, `${Role} isn’t a role you can give on this repository.`];
  const st = id => statusOf(caps, id), ra = caps.run_release_automation, cw = caps.run_credentialed_workflow, rs = caps.read_repo_secrets;
  if (model.outcome === 'reachable') {
    const readNames = secretNames(rs?.details);
    if (st('run_release_automation') === 'yes') {
      const d = openDetail(ra), labels = d?.credentials || [];
      s.push(releaseTrigger[d?.event] || 'They could start your release workflow.');
      s.push(`${releaseTrigger[d?.event] ? 'That starts your release workflow, which' : 'It'} uses ${credentialWords(labels)} without asking anyone.`);
      const used = labels.map(l => String(l).match(/^secret (\S+)$/)?.[1]).filter(Boolean);
      const same = readNames.length > 0 && readNames.every(n => used.includes(n));
      const also = st('read_repo_secrets') === 'yes' ? `, or read ${secretWords(readNames, same)} with a workflow of their own`
        : st('run_credentialed_workflow') === 'yes' ? `, or start another workflow that uses ${credentialWords(openDetail(cw)?.credentials)}` : '';
      s.push(`So someone with ${Role} could publish a release with your credentials${also}.`);
    } else if (st('run_credentialed_workflow') === 'yes') {
      const d = openDetail(cw);
      s.push(`They could start a workflow ${eventWords[d?.event] || 'from a repository event'}, and it uses ${credentialWords(d?.credentials)} without asking anyone.`);
      s.push(`So someone with ${Role} could use your credentials without your approval${st('read_repo_secrets') === 'yes' ? `, or read ${secretWords(readNames)} with a workflow of their own` : ''}.`);
    } else {
      s.push('They could push a branch with a workflow of their own.');
      s.push(`That workflow can read ${secretWords(readNames)}, with no approval step.`);
      s.push(`So someone with ${Role} could copy your secrets.`);
    }
    return s;
  }
  if (model.outcome === 'unknown') {
    const risky = [...credentialIds, 'push_branches', 'create_tags', 'create_github_release', 'replace_release_assets', 'merge_prs'];
    const open = risky.filter(id => st(id) === 'unknown').map(id => verbFor(id, caps[id]));
    const unseen = Object.values(caps).filter(c => c.status === 'unknown' && !risky.includes(c.id)).map(c => verbFor(c.id, c));
    const items = first([...open, ...unseen], 3);
    s.push(items.length ? `We couldn’t confirm whether they could ${list(items, 'or')}, because ${unreadReason(data)}.`
      : `${title(unreadReason(data))}, so we can’t rule out a way to your secrets.`);
    s.push('That is treated as not safe.');
    return s;
  }
  if (model.outcome === 'approval') {
    if (st('run_release_automation') === 'gated') s.push(`They could start your release workflow, but it waits for another person’s approval before it uses ${credentialWords(openDetail(ra)?.credentials)}.`);
    else if (st('run_credentialed_workflow') === 'gated') s.push(`They could start a workflow that uses ${credentialWords(openDetail(cw)?.credentials)}, but it waits for another person’s approval first.`);
    else s.push(`A workflow of their own could read ${secretWords(secretNames(rs?.details))} only after another person approves.`);
    s.push('So they can’t use your credentials on their own.');
    return s;
  }
  // Blocked: nothing reaches a credential.
  const can = ['push_branches', 'merge_prs', 'create_tags'].filter(id => st(id) === 'yes').map(id => ({ push_branches: 'push code', merge_prs: 'merge pull requests', create_tags: 'create release tags' })[id]);
  if (can.length) s.push(`They could ${list(can)}, but none of that reaches a secret or token.`);
  else s.push(`They could ${st('triage_issues_prs') === 'yes' ? 'organize issues and pull requests' : 'see the code'}, but they couldn’t push code or touch releases.`);
  if (st('create_github_release') === 'yes' || st('replace_release_assets') === 'yes') s.push('They could still publish or replace release files, and those files don’t have to match your code.');
  else s.push('Nothing dangerous was reached in this check.');
  return s;
}

// ---- Report: our advice ------------------------------------------------------------------
const taskWords = { triage_issues_prs: 'organize issues and pull requests', push_branches: 'push code', merge_prs: 'merge pull requests', review_prs: 'review pull requests' };
export function adviceLine(data) {
  const r = data?.recommendation || {}, now = r.role_now, Now = title(now);
  if (r.decision === 'no_role_needed') return data?.intent?.id === 'review-only'
    ? 'No role is needed: anyone can review and comment on a public repository.'
    : 'No role is needed for this request: they can send changes as pull requests from a fork.';
  // On a repository that is not public, someone with no role can’t see it, let alone fork it (the terminal’s Note).
  if (!now) return data?.repository?.visibility === 'public'
    ? 'Don’t give a role for now: they can still send changes as pull requests from a fork.'
    : 'Don’t give a role for now: this repository is private, so someone with no role can’t see it or fork it, and you keep doing the work yourself.';
  const caps = capsOf(data, now), st = id => statusOf(caps, id);
  const wanted = (data?.intent?.tasks || []).map(t => t?.capability).filter(id => taskWords[id]);
  const can = first([...new Set(wanted.length ? wanted : ['triage_issues_prs', 'push_branches', 'merge_prs'])].filter(id => st(id) === 'yes').map(id => taskWords[id]), 3);
  const cant = [];
  if (st('push_branches') !== 'yes') cant.push('push code');
  if (['create_tags', 'create_github_release', 'replace_release_assets'].every(id => st(id) === 'no')) cant.push('touch releases');
  const reach = combined(credentialIds.map(st));
  const canText = can.length ? `they can ${list(can)}` : 'they can help with issues and pull requests';
  const later = r.decision === 'grant_now' ? '' : ' for now';
  let tail = cant.length ? `, but can’t ${list(cant, 'or')}` : '';
  if (r.decision === 'grant_now') tail += reach === 'gated' ? ', and your secrets stay behind another person’s approval' : reach === 'no' ? ', and none of it reaches a secret or token' : '';
  // GitHub Free, not public: the role is granted, but no branch or tag rule can exist to limit it here.
  const warn = r.plan_warning?.could ? ` On this GitHub plan, ${Now} is unprotected: it could ${r.plan_warning.could}.` : '';
  return `Give ${Now}${later}: ${canText}${tail}.${warn}`;
}
// Where the steps lead: before a bigger role, or to make the given role safer.
export function stepsHeading(data) {
  const r = data?.recommendation || {}, p = data?.protections || {};
  if (r.decision === 'grant_now' && p.for_role && p.for_role === r.role_now) return `To make ${title(p.for_role)} safer:`;
  const next = r.role_after_condition || p.for_role;
  return next && next !== r.role_now ? `Before you give ${title(next)}:` : 'Before you give more access:';
}
const stepText = {
  move_secrets_to_environment: c => (c.effects || []).some(e => e.id === 'run_release_automation')
    ? ['Make releases wait for your approval', `so nobody can publish with your ${(c.params?.secrets || []).length > 1 ? 'secrets' : 'secret'} on their own.`]
    : ['Make workflows that use your secrets wait for your approval', 'so nobody can use them on their own.'],
  default_branch_ruleset: (c, data) => [`Require a review before code reaches ${data?.repository?.default_branch || 'the main branch'}`, 'so nobody can change it alone.'],
  tag_ruleset: () => ['Let only admins create release tags', 'so nobody else can start a release.'],
  immutable_releases: () => ['Lock releases once they are published', 'so their files can’t be swapped later.'],
};
// At most 3 steps: first, reading what was missing; then required changes; then the ones
// that close a way to a credential; then the rest, in the result's order.
export function adviceSteps(data, max = 3) {
  const r = data?.recommendation || {}, p = data?.protections || {}, steps = [];
  if ((data?.unread || []).some(u => u?.plan !== true)) steps.push({ id: 'confirm_unread', what: 'Run the check yourself as an admin', why: 'some settings can only be read by an admin, and anything unconfirmed is treated as not safe.', command: `ajar check ${data.repository.full_name}` });
  const all = [...new Map([...(r.required_changes || []), ...(p.required_if_raised || []), ...(p.changes || [])].map(c => [c.id, c])).values()];
  const rank = c => (r.required_changes || []).some(x => x.id === c.id) || c.required ? 0 : (c.effects || []).some(e => credentialIds.includes(e.id) && e.after !== e.before) ? 1 : 2;
  const ordered = all.map((c, i) => [c, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map(([c]) => c);
  for (const c of ordered) {
    const [what, why] = stepText[c.id]?.(c, data) || [title(String(c.text || 'Add the protection listed in the technical details')), c.limit ? `limit: ${c.limit}.` : 'see the technical details.'];
    // Never offered as if it could be applied: the plan does not allow it in this repository.
    if (c.available === false) steps.push({ id: c.id, what: `${what}: ${notOnPlan}`, why: `${c.plan_note || 'this repository’s plan does not allow it'}.`, unavailable: true });
    else steps.push({ id: c.id, what, why });
  }
  return first(steps, max);
}
export const applyNote = data => {
  const p = data?.protections || {}, r = data?.recommendation || {};
  const blocked = [...(r.required_changes || []), ...(p.required_if_raised || []), ...(p.changes || [])].some(c => c?.available === false);
  return blocked
    ? `In your terminal, ajar apply ${data.repository.full_name} makes the changes this GitHub plan allows after you confirm, and lists the ones it can’t make here.`
    : `In your terminal, ajar apply ${data.repository.full_name} makes these changes after you confirm, and lists any step you need to do by hand.`;
};

// ---- Report: what each role could do here ------------------------------------------------
export const gridRows = [
  { label: 'Push code', ids: ['push_branches'] },
  { label: 'Merge pull requests', ids: ['merge_prs'] },
  { label: 'Create release tags', ids: ['create_tags'] },
  { label: 'Publish or replace release files', ids: ['create_github_release', 'replace_release_assets'] },
  { label: 'Use your secrets or tokens', ids: credentialIds },
  { label: data => environmentRowLabel(data), ids: ['overwrite_environment_secrets'] },
];
// Named after the environment the result lists, when it is only one: "Replace secrets in the release environment".
export function environmentRowLabel(data) {
  const names = new Set(gridRoles.flatMap(role => (capsOf(data, role).overwrite_environment_secrets?.details || [])
    .map(d => d?.environment).filter(n => typeof n === 'string' && n)));
  return names.size === 1 ? `Replace secrets in the ${[...names][0]} environment` : 'Replace secrets kept in an environment';
}
export const gridRoles = ['triage', 'write', 'maintain'];
export const cellWords = { yes: 'Yes', no: 'No', gated: 'With approval', unknown: '?', unavailable: 'Not available' };
// Why a "?" is a "?", in a few words. Order of strength when several reasons meet: the owner's
// access first (the one the terminal can fix), then the plan, then anything else.
export const unknownReasonWords = { needs_admin: 'only the owner can see this', plan: notOnPlan, other: 'couldn’t be read' };
const reasonRank = ['needs_admin', 'plan', 'other'];
export function reasonOf(cap) { const r = cap?.unknown_reason; return reasonRank.includes(r) ? r : 'other'; }
const strongest = reasons => reasonRank.find(r => reasons.includes(r)) || null;
export function roleGrid(data) {
  const rows = gridRows.map(row => {
    const reasons = [];
    const cells = gridRoles.map(role => {
      const item = data?.roles?.[role];
      if (item?.available === false) return 'unavailable';
      const caps = capsOf(data, role), status = combined(row.ids.map(id => statusOf(caps, id)));
      if (status === 'unknown') row.ids.forEach(id => { if (statusOf(caps, id) === 'unknown') reasons.push(reasonOf(caps[id])); });
      return status;
    });
    const reason = strongest(reasons);
    return { label: typeof row.label === 'function' ? row.label(data) : row.label, cells, reason, reasonText: reason ? unknownReasonWords[reason] : '', confirmed: !cells.includes('unknown') };
  });
  // Confirmed rows first, the "?" rows after them (each group keeps its own order).
  return [...rows.filter(r => r.confirmed), ...rows.filter(r => !r.confirmed)];
}
// "Confirmed from public settings: 12 of 18 answers for Write. 6 need the repository owner's access."
// Counted from the role's capabilities: yes, no and "needs approval" are answers; unknown is split
// by its reason. Null when nothing is unknown, so a fully read repository looks the same as before.
export function confirmedCount(data, role) {
  const item = data?.roles?.[role];
  if (!item || item.available === false || !Array.isArray(item.capabilities) || !item.capabilities.length) return null;
  const total = item.capabilities.length, unknown = item.capabilities.filter(c => !['yes', 'no', 'gated'].includes(c?.status));
  const admin = unknown.filter(c => reasonOf(c) === 'needs_admin').length, plan = unknown.filter(c => reasonOf(c) === 'plan').length;
  return { total, confirmed: total - unknown.length, admin, plan, other: unknown.length - admin - plan };
}
export function confirmedSummary(data, role) {
  const n = confirmedCount(data, role); if (!n || n.confirmed === n.total) return '';
  const parts = [`Confirmed from public settings: ${n.confirmed} of ${n.total} answers for ${title(role)}.`];
  if (n.admin) parts.push(`${n.admin} need${n.admin === 1 ? 's' : ''} the repository owner’s access.`);
  if (n.plan) parts.push(`${n.plan} ${n.plan === 1 ? 'is' : 'are'} ${notOnPlan}.`);
  if (n.other) parts.push(`${n.other} couldn’t be read.`);
  return parts.join(' ');
}
// The "finish on your machine" box: only when something is unknown for lack of admin access.
const repoName = /^[A-Za-z0-9](?:[A-Za-z0-9._-]*)\/[A-Za-z0-9._-]+$/;
export function finishCommands(data) {
  const needs = gridRoles.some(role => (data?.roles?.[role]?.capabilities || []).some(c => c?.status === 'unknown' && reasonOf(c) === 'needs_admin'));
  if (!needs) return null;
  const full = data?.repository?.full_name, repo = typeof full === 'string' && repoName.test(full) ? full : 'OWNER/REPO';
  const zip = config.installZip;
  return {
    repo,
    why: 'This site never gets admin access to your repository, on purpose, so it can’t see the settings only an admin can read.',
    systems: [
      { id: 'windows', label: 'Windows (PowerShell)', lines: [`python -m pip install --user ${zip}`, `python -m ajar check ${repo}`] },
      { id: 'unix', label: 'macOS / Linux', lines: [`python3 -m venv ~/.ajar && ~/.ajar/bin/pip install ${zip}`, `~/.ajar/bin/ajar check ${repo}`] },
    ],
    note: 'It reads with your own GitHub login (gh auth login). Nothing is sent to us.',
  };
}
export function gridNote(data) {
  const repo = data?.repository || {};
  // "Like anyone" only on a public repository; elsewhere Read is what lets someone see the code.
  const read = repo.visibility === 'public' ? 'Read can see the code, like anyone; Ajar doesn’t calculate it.' : 'Read can see the code; Ajar doesn’t calculate it.';
  const admin = repo.owner_type === 'User' ? 'Admin doesn’t exist on a personal account.' : 'Admin can do everything, including settings and secrets.';
  return `${read} ${admin}`;
}

// ---- Glossary ----------------------------------------------------------------------------
export const glossary = [
  { term: 'release tag', match: /\brelease tags?\b/i, text: 'A label on one exact version of the code, like v1.0.0. Creating one can start a release.' },
  { term: 'workflow', match: /\bworkflows?\b/i, text: 'A script GitHub runs for you automatically, for example to test or publish your project.' },
  { term: 'secret', match: /\bsecrets?\b/i, text: 'A password or token saved in the repository so workflows can use it, for example to publish.' },
  { term: 'environment', match: /\benvironments?\b/i, text: 'A named stage on GitHub that can hold secrets and make a workflow wait for someone’s approval.' },
  { term: 'ruleset', match: /\brulesets?\b/i, text: 'A set of GitHub rules for branches or tags, like who can create a tag or merge without review.' },
];
// Splits a text into plain parts and glossary terms (the first time each term appears).
export function withTerms(text, seen = new Set()) {
  const parts = [];
  let rest = String(text);
  for (;;) {
    let best = null;
    for (const g of glossary) {
      if (seen.has(g.term)) continue;
      const m = rest.match(g.match);
      // "release tag" before "tag"; the earliest match wins.
      if (m && (!best || m.index < best.m.index)) best = { g, m };
    }
    if (!best) break;
    if (best.m.index) parts.push(rest.slice(0, best.m.index));
    parts.push({ term: best.g.term, text: best.m[0], tip: best.g.text });
    seen.add(best.g.term);
    rest = rest.slice(best.m.index + best.m[0].length);
  }
  if (rest) parts.push(rest);
  return parts;
}
