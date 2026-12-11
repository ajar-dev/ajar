import { roles, title, modelFor, friendlyCapabilities, credentialIds, changeTitles } from './analysis.js';
import { story, adviceLine, adviceSteps, stepsHeading, applyNote, roleGrid, gridRoles, cellWords, gridNote, withTerms, confirmedSummary, finishCommands } from './story.js';

export function element(tag, cls = '', text) {
  const node = document.createElement(tag); if (cls) node.className = cls; if (text !== undefined) node.textContent = text; return node;
}
const stateWords = { yes: 'Can', no: 'Cannot', gated: 'Needs another approval', unknown: 'Unknown' };
const badgeWords = { reachable: 'Not safe yet', blocked: 'No secret reached', approval: 'Needs approval', unknown: 'Not confirmed', unavailable: 'Role not available' };
// Glossary terms: a dotted word that explains itself on hover, focus or tap.
let tipCount = 0;
function placeTip(tip) {
  // Kept inside the report column (a phone's layout viewport grows with overflow, so the
  // window width is not a safe limit).
  tip.style.left = '0px';
  const r = tip.getBoundingClientRect(), box = tip.closest('.report-inner')?.getBoundingClientRect();
  if (!box || !r.width) return;
  const left = box.left + 16, right = box.right - 16;
  if (r.right > right) tip.style.left = `${Math.round(Math.max(left - r.left, right - r.right))}px`;
  else if (r.left < left) tip.style.left = `${Math.round(left - r.left)}px`;
}
function term(part) {
  const wrap = element('span', 'term'), word = element('button', 'term-word', part.text), tip = element('span', 'term-tip', part.tip);
  const id = `term-tip-${++tipCount}`; tip.id = id; tip.setAttribute('role', 'tooltip');
  word.type = 'button'; word.setAttribute('aria-describedby', id); word.setAttribute('aria-expanded', 'false');
  word.addEventListener('click', () => { const open = word.getAttribute('aria-expanded') !== 'true'; word.setAttribute('aria-expanded', String(open)); if (open) placeTip(tip); });
  word.addEventListener('focus', () => placeTip(tip)); wrap.addEventListener('mouseenter', () => placeTip(tip));
  word.addEventListener('blur', () => word.setAttribute('aria-expanded', 'false'));
  word.addEventListener('keydown', event => { if (event.key === 'Escape') { word.setAttribute('aria-expanded', 'false'); word.blur(); } });
  wrap.append(word, tip); return wrap;
}
// Text with its glossary terms (each term once per block, via `seen`).
export function termText(node, text, seen = new Set()) {
  node.replaceChildren(...withTerms(text, seen).map(part => typeof part === 'string' ? document.createTextNode(part) : term(part)));
  return node;
}
function safeHref(value) { try { const url = new URL(value); return url.protocol === 'https:' ? url.href : null; } catch { return null; } }
function evidence(data, items = [], label = 'Show evidence') {
  const unique = [...new Map(items.filter(Boolean).map(e => [JSON.stringify(e), e])).values()];
  if (!unique.length) return null;
  const d = element('details'); d.append(element('summary', '', `${label} (${unique.length})`));
  const list = element('ul', 'evidence-list');
  for (const item of unique.slice(0, 80)) {
    const li = element('li'); let text = item.kind === 'file' ? `${item.path}:${item.line}` : item.kind === 'api' ? item.endpoint : item.url;
    let href;
    if (item.kind === 'file' && typeof item.path === 'string' && Number.isInteger(item.line)) {
      const repo = data.repository.full_name.split('/').map(encodeURIComponent).join('/');
      href = `https://github.com/${repo}/blob/${encodeURIComponent(data.repository.default_branch || 'main')}/${item.path.split('/').map(encodeURIComponent).join('/')}#L${item.line}`;
    } else if (item.kind === 'docs') href = safeHref(item.url);
    const source = element(href ? 'a' : 'code', '', String(text || 'Source'));
    if (href) { source.href = href; source.target = '_blank'; source.rel = 'noopener noreferrer'; }
    li.append(source);
    if (item.detail) li.append(element('span', 'evidence-detail', item.detail));
    list.append(li);
  }
  d.append(list);
  if (unique.length > 80) d.append(element('p', 'fine-print', 'First 80 references shown. The JSON download contains the complete evidence.'));
  return d;
}
function capabilityItem(cap) {
  const li = element('li');
  const status = element('span', 'cap-status', stateWords[cap.status] || 'Unknown');
  status.dataset.status = cap.status || 'unknown'; status.dataset.critical = String(credentialIds.includes(cap.id));
  li.append(status, document.createTextNode(friendlyCapabilities[cap.id] || cap.summary || cap.id));
  return li;
}
function roleCard(data, role, selectedRole, onRole) {
  const card = element('article', `role-card${role === selectedRole ? ' selected' : ''}`); card.dataset.role = role;
  const item = data.roles[role];
  const b = element('button', 'role-title'); b.type = 'button'; b.setAttribute('aria-pressed', String(role === selectedRole)); b.append(element('h4', '', title(role))); b.addEventListener('click', () => onRole(role)); card.append(b);
  if (role === 'read') {
    card.append(element('p', 'role-caption', 'BASELINE · NOT SEPARATELY CALCULATED'));
    const list = element('ul', 'role-list');
    list.append(capabilityItem({ id: 'view_code', summary: 'Browse public repository code', status: data.repository.visibility === 'public' ? 'yes' : 'unknown' }), capabilityItem({ id: 'credential_reach', summary: 'Credential reach is not assessed for read', status: 'unknown' }));
    card.append(list, element('p', 'role-note', 'Ajar calculates triage, write and maintain. Read is shown for context only.')); return card;
  }
  card.append(element('p', 'role-caption', item.available === false ? 'UNAVAILABLE ON THIS REPOSITORY' : item.available === 'unknown' ? 'AVAILABILITY UNKNOWN' : role === selectedRole ? 'CURRENTLY SIMULATED' : 'CALCULATED FROM THIS REPOSITORY'));
  if (item.available === false) {
    card.append(element('p', 'role-note', item.note || 'This role is not available on this type of GitHub account.'));
    const refs = evidence(data, item.availability_evidence); if (refs) card.append(refs); return card;
  }
  const ids = role === 'triage' ? ['triage_issues_prs', 'push_branches', 'read_repo_secrets'] : ['push_branches', 'merge_prs', 'read_repo_secrets'];
  const caps = Object.fromEntries(item.capabilities.map(c => [c.id, c]));
  const list = element('ul', 'role-list'); ids.forEach(id => list.append(capabilityItem(caps[id] || { id, status: 'unknown' }))); card.append(list);
  const all = element('details'); all.append(element('summary', '', `All capabilities (${item.capabilities.length})`));
  const complete = element('ul', 'role-list');
  item.capabilities.forEach(cap => {
    const li = capabilityItem(cap);
    li.append(element('span', 'evidence-detail', cap.summary));
    const refs = evidence(data, cap.evidence); if (refs) li.append(refs);
    for (const note of cap.notes || []) li.append(element('p', 'evidence-detail', note));
    complete.append(li);
  });
  all.append(complete); card.append(all); return card;
}
function changeItem(data, change, required = false) {
  const item = element('article', 'change-item'); item.append(element('h4', '', changeTitles[change.id] || 'Repository protection'));
  if (required) item.append(element('p', 'fine-print', 'Required before increasing access'));
  item.append(termText(element('p'), change.text || 'See the report for this configuration change.'));
  if (change.available === false) item.append(element('p', 'change-limit', `Not available on this GitHub plan: ${change.plan_note || 'this repository’s plan does not allow it'}. Left out of the simulation.`));
  else if (change.limit) item.append(element('p', 'change-limit', `Limit: ${change.limit}`));
  for (const effect of change.effects || []) item.append(element('p', 'effect-line', `${friendlyCapabilities[effect.id] || effect.summary}: ${stateWords[effect.before] || effect.before} → ${stateWords[effect.after] || effect.after}`));
  const refs = evidence(data, change.evidence); if (refs) item.append(refs); return item;
}
function renderAdvice(data, find) {
  const seen = new Set();
  termText(find('advice'), adviceLine(data), seen);
  const steps = adviceSteps(data), list = find('advice-steps');
  find('steps-heading').textContent = steps.length ? stepsHeading(data) : '';
  find('steps-heading').hidden = !steps.length;
  list.replaceChildren(...steps.map(step => {
    const li = element('li'); li.dataset.step = step.id;
    li.append(termText(element('strong', 'step-what'), step.what, seen), document.createTextNode(' — '), termText(element('span', 'step-why'), step.why, seen));
    if (step.command) { li.append(document.createTextNode(' ')); li.append(element('code', 'step-command', step.command)); }
    return li;
  }));
  const changes = steps.filter(s => s.id !== 'confirm_unread' && !s.unavailable);
  const apply = find('apply-note'); apply.hidden = !changes.length; apply.replaceChildren();
  if (changes.length) {
    const [before, after] = applyNote(data).split(/ajar apply \S+/);
    apply.append(document.createTextNode(before), element('code', '', `ajar apply ${data.repository.full_name}`), document.createTextNode(after));
  }
}
const copyLabel = 'Copy';
function copyText(text, button) {
  const done = ok => { button.textContent = ok ? 'Copied' : 'Press Ctrl+C'; setTimeout(() => { button.textContent = copyLabel; }, 1800); };
  try { navigator.clipboard.writeText(text).then(() => done(true), () => done(false)); } catch { done(false); }
}
function renderFinish(data, find) {
  const box = find('finish'), info = finishCommands(data); box.hidden = !info;
  const boxes = find('finish-boxes'); boxes.replaceChildren(); if (!info) return;
  find('finish-why').textContent = info.why; find('finish-note').textContent = info.note;
  for (const system of info.systems) {
    const group = element('div', 'finish-system'); group.dataset.system = system.id;
    const head = element('div', 'finish-head'), button = element('button', 'subtle-button finish-copy', copyLabel); button.type = 'button';
    button.setAttribute('aria-label', `Copy the ${system.label} commands`); button.addEventListener('click', () => copyText(system.lines.join('\n'), button));
    head.append(element('p', 'finish-label', system.label), button);
    const pre = element('pre', 'finish-code'); pre.append(element('code', '', system.lines.join('\n')));
    group.append(head, pre); boxes.append(group);
  }
}
function renderGrid(data, role, find) {
  const table = find('role-grid'); table.replaceChildren();
  const caption = element('caption', 'sr-only', 'What each role could do in this repository'), head = element('thead'), hr = element('tr');
  hr.append(element('th', 'grid-corner', ''));
  for (const r of gridRoles) { const th = element('th', r === role ? 'selected' : '', title(r)); th.setAttribute('scope', 'col'); hr.append(th); }
  head.append(hr);
  const body = element('tbody'), seen = new Set();
  let divided = false; const rows = roleGrid(data), hasBoth = rows.some(r => r.confirmed) && rows.some(r => !r.confirmed);
  for (const row of rows) {
    if (hasBoth && !row.confirmed && !divided) {
      divided = true; const sep = element('tr', 'grid-divider'), cell = element('th', '', 'Couldn’t confirm from public settings'); cell.setAttribute('colspan', '4'); sep.append(cell); body.append(sep);
    }
    const tr = element('tr'), th = termText(element('th'), row.label, seen); th.setAttribute('scope', 'row'); tr.append(th);
    if (row.reasonText) { th.append(element('span', 'row-reason', row.reasonText)); }
    row.cells.forEach((status, i) => { const td = element('td', gridRoles[i] === role ? 'selected' : ''); td.dataset.status = status; td.append(element('span', 'cell-mark', cellWords[status])); tr.append(td); });
    body.append(tr);
  }
  table.append(caption, head, body);
  const legend = find('grid-legend'); legend.replaceChildren();
  for (const [status, text] of [['yes', 'they can'], ['no', 'they can’t'], ['gated', 'only after another person approves'], ['unknown', 'couldn’t confirm, treated as not safe']]) {
    const item = element('span', 'legend-item'); const mark = element('span', 'cell-mark', cellWords[status]); mark.dataset.status = status;
    item.append(mark, document.createTextNode(` ${text}`)); legend.append(item);
  }
  find('grid-note').textContent = gridNote(data);
}
export function renderReport(data, simulatedModel, onRole, onPreview, { mock = false, whatIf = false } = {}) {
  const model = modelFor(data, simulatedModel.role);
  const find = id => document.getElementById(id);
  find('report-title').textContent = data.repository.full_name;
  find('report-source').textContent = mock ? 'SAVED DEMO CHECK' : 'LIVE PERMISSION CHECK';
  let collected = 'Collection time unavailable';
  const date = new Date(data.collected_at);
  if (!Number.isNaN(date.getTime())) collected = `Configuration read ${new Intl.DateTimeFormat('en', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC' }).format(date)} UTC`;
  find('report-date').textContent = collected;
  const badge = find('result-badge'); badge.textContent = badgeWords[model.outcome]; badge.dataset.outcome = model.outcome;
  // 1. What happened, 2. our advice, 3. what each role could do. Everything else is in the
  // technical details, collapsed.
  termText(find('story'), story(data, model.role).join(' '));
  const note = find('whatif-note'); note.hidden = !whatIf; note.textContent = whatIf ? 'This report shows the repository as it is now, without the simulated protections.' : '';
  const summary = find('confirmed-summary'), summaryText = confirmedSummary(data, model.role); summary.textContent = summaryText; summary.hidden = !summaryText;
  renderAdvice(data, find);
  renderGrid(data, model.role, find);
  renderFinish(data, find);
  find('technical-details').open = false;
  const ladder = find('role-ladder'); ladder.replaceChildren(); roles.forEach(role => ladder.append(roleCard(data, role, model.role, onRole)));
  const admin = element('article', 'role-card'); admin.append(element('h4', '', 'Admin'));
  const personal = data.repository.owner_type === 'User', org = data.repository.owner_type === 'Organization';
  admin.append(element('p', 'role-caption', personal ? 'UNAVAILABLE ON PERSONAL REPOSITORIES' : 'FULL-CONTROL CONTEXT'));
  admin.append(element('p', 'role-note', personal ? 'This role does not exist on a personal account.' : org ? 'Everything, including settings and secrets.' : 'Owner type is unknown; admin availability cannot be confirmed.'));
  admin.append(element('p', 'role-note', 'Shown for context. Ajar does not calculate admin.')); ladder.append(admin);
  const r = data.recommendation;
  const headings = { grant_now: `Start with ${r.role_now ? title(r.role_now) : 'no additional role'}.`, harden_first: `Start with ${r.role_now ? title(r.role_now) : 'no access yet'}.`, confirm_first: 'Confirm the missing information first.', no_role_needed: 'No additional role is needed.', no_role_confirmed: 'No role could be confirmed.' };
  find('recommendation-title').textContent = headings[r.decision] || 'Review before granting access.';
  let body = r.role_after_condition ? `${title(r.smallest_role || r.role_after_condition)} covers the request, but the required changes come first. Move to ${r.role_after_condition} only after ${r.condition || 'the conditions are met'}.` : r.decision === 'grant_now' ? 'This is the smallest available role that covers the requested task in the checked configuration.' : r.decision === 'no_role_needed' ? 'The contribution can use the existing public workflow without additional repository access.' : 'The report does not support granting a broader role yet.';
  find('recommendation-body').textContent = body;
  const required = find('required-changes'); required.replaceChildren();
  for (const change of r.required_changes || []) required.append(changeItem(data, change, true));
  for (const task of r.tasks_left_with_maintainer || []) required.append(element('p', 'fine-print', `Stays with the maintainer: ${task}`));
  const blocked = (r.blocked_by || []).flatMap(item => item.evidence || []); const blockedRefs = evidence(data, blocked, 'Show decision evidence'); if (blockedRefs) required.append(blockedRefs);
  const p = data.protections || {};
  find('protection-context').textContent = p.for_role ? p.applies_to_recommended_role ? `These reduce the risk of ${p.for_role}; each has limits.` : `For ${p.for_role}, if access is increased later. These do not change what ${r.role_now || 'the current role'} can do now.` : 'No additional protection calculation is available in this result.';
  const protections = find('protections'); protections.replaceChildren();
  const changes = [...new Map([...(p.required_if_raised || []), ...(p.changes || [])].map(c => [c.id, c])).values()];
  changes.forEach(c => protections.append(changeItem(data, c, Boolean(c.required))));
  if (!changes.length) protections.append(element('p', 'empty-note', 'No additional changes were listed. This is not a guarantee of safety.'));
  for (const active of p.in_place || []) protections.append(element('p', 'in-place', `Already in place: ${active.text}`));
  const preview = find('preview-protections'); preview.hidden = !r.simulation || !roles.includes(r.simulation.role);
  preview.onclick = () => onPreview(r.simulation.role);
  find('residual-risk').textContent = data.residual_risk?.text || 'No residual-risk statement was supplied. Review the unknowns before making a decision.';
  const unknowns = find('unknowns'); unknowns.replaceChildren();
  if (data.unread.length) {
    unknowns.append(element('p', '', `${data.unread.length} read${data.unread.length === 1 ? '' : 's'} could not be completed:`));
    const list = element('ul');
    data.unread.forEach(u => { const li = element('li', '', `${u.what || 'Repository information'} — ${u.plan === true ? 'not available on this GitHub plan' : u.reason || 'could not be read'}${u.status ? ` (HTTP ${u.status})` : ''}`); if (u.endpoint) li.append(element('p', 'evidence-detail', u.endpoint)); list.append(li); }); unknowns.append(list);
  } else unknowns.append(element('p', '', 'No failed reads from the endpoints used in this check.'));
  if (Array.isArray(data.plan_limited) && data.plan_limited.length) {
    unknowns.append(element('p', '', 'Not available on this GitHub plan, so none applies here:'));
    const list = element('ul'); data.plan_limited.forEach(u => { const li = element('li', '', `${u.what || 'Repository feature'} (HTTP ${u.status || 403})`); if (u.endpoint) li.append(element('p', 'evidence-detail', u.endpoint)); list.append(li); }); unknowns.append(list);
  }
  if (Array.isArray(data.not_visible) && data.not_visible.length) {
    unknowns.append(element('p', 'fine-print', 'Outside this check’s visibility:'));
    const list = element('ul', 'coverage-list'); data.not_visible.forEach(text => list.append(element('li', '', text))); unknowns.append(list);
  }
  const alerts = find('alerts'); alerts.replaceChildren();
  for (const alert of data.alerts || []) { const box = element('div', 'change-item'); box.append(element('p', '', alert.message)); const refs = evidence(data, alert.evidence); if (refs) box.append(refs); alerts.append(box); }
  find('download-json').onclick = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' }));
    const a = element('a'); a.href = url; a.download = `ajar-${data.repository.full_name.replace(/[^a-z\d._-]/gi, '-')}.json`; a.click(); setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
}
