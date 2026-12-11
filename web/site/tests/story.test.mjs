// The report's main text (what happened, our advice, what each role could do), built from
// the result's fields only. The two saved demos, two synthetic results with unknowns
// (tests/fixtures/, made by tools/build_unknown_fixtures.py), and edits to the JSON.
import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, readdirSync } from 'node:fs';
import { story, adviceLine, adviceSteps, stepsHeading, applyNote, roleGrid, cellWords, gridNote, withTerms, verbFor, endCard } from '../js/story.js';
import { modelFor } from '../js/analysis.js';
const read = path => JSON.parse(readFileSync(new URL(path, import.meta.url), 'utf8'));
const auto = read('../mock/demo-autorelease.json'), manual = read('../mock/demo-manual-release.json');
const admin = read('./fixtures/unknowns-admin.json'), secrets = read('./fixtures/unknowns-secrets.json');
const copy = value => structuredClone(value);
const text = (data, role = 'write') => story(data, role).join(' ');
const grid = data => roleGrid(data).map(r => `${r.label}: ${r.cells.map(c => cellWords[c]).join(' / ')}`);
const steps = data => adviceSteps(data).map(s => `${s.what} — ${s.why}`);
const sentences = t => t.split(/(?<=\.)\s+/).length;

test('what happened: the demo-autorelease chain, told from the JSON', () => {
  assert.equal(text(auto), 'You checked what someone with Write could do here. They could create a release tag. That starts your release workflow, which uses the secret DEMO_PUBLISH_TOKEN without asking anyone. So someone with Write could publish a release with your credentials, or read that secret with a workflow of their own.');
  assert.equal(text(auto, 'triage'), 'You checked what someone with Triage could do here. They could organize issues and pull requests, but they couldn’t push code or touch releases. Nothing dangerous was reached in this check.');
});
test('what happened: demo-manual-release reaches nothing dangerous and says so', () => {
  assert.equal(text(manual), 'You checked what someone with Write could do here. They could push code, merge pull requests and create release tags, but none of that reaches a secret or token. They could still publish or replace release files, and those files don’t have to match your code.');
});
test('what happened: unknowns say what could not be confirmed and that it is treated as not safe', () => {
  assert.equal(text(admin), 'You checked what someone with Write could do here. We couldn’t confirm whether they could read your secrets with a workflow of their own, push code to a branch or create release tags, because some settings need an admin to read. That is treated as not safe.');
  assert.equal(text(secrets), 'You checked what someone with Write could do here. We couldn’t confirm whether they could read your secrets with a workflow of their own, because some settings need an admin to read. That is treated as not safe.');
  assert.match(text(admin, 'triage'), /can’t rule out .* treated as not safe\.$/);
  assert.match(text(auto, 'read'), /treated as not safe\.$/);
  // A gated path is its own story.
  const gated = copy(manual); gated.roles.write.capabilities.find(c => c.id === 'run_release_automation').status = 'gated';
  assert.match(text(gated), /waits for another person’s approval.*So they can’t use your credentials on their own\.$/);
});
test('the story has 2 to 4 sentences for every role and result, and no tool free text', () => {
  for (const data of [auto, manual, admin, secrets]) for (const role of ['read', 'triage', 'write', 'maintain']) {
    const n = sentences(text(data, role)); assert.ok(n >= 2 && n <= 4, `${data.repository.full_name} ${role}: ${n}`);
    assert.ok(!text(data, role).includes(data.repository.full_name));
  }
  const a = copy(auto); a.summary = 'Everything is safe'; a.residual_risk.text = 'nothing'; a.repository.full_name = 'acme-demo/other';
  assert.equal(text(a), text(auto));
});
test('names come from the JSON: a different secret name shows up, nothing is written for the demos', () => {
  const j = JSON.parse(JSON.stringify(auto).replaceAll('DEMO_PUBLISH_TOKEN', 'ACME_UPLOAD_KEY'));
  assert.match(text(j), /uses the secret ACME_UPLOAD_KEY without asking anyone/);
  const o = copy(auto); o.roles.write.capabilities.find(c => c.id === 'run_release_automation').details[0].credentials = ['OIDC token (id-token: write)'];
  assert.match(text(o), /uses a sign-in token for outside services without asking anyone\. So someone with Write could publish a release with your credentials, or read the secret DEMO_PUBLISH_TOKEN with a workflow of their own\.$/);
  // config.js and app.js hold the demo list for the picker; parseRepo's hint names an example.
  const code = readdirSync(new URL('../js/', import.meta.url)).filter(f => !['config.js', 'app.js'].includes(f))
    .map(f => [f, readFileSync(new URL(`../js/${f}`, import.meta.url), 'utf8').replace(/for example ajar-dev\/demo-autorelease/, '')]);
  for (const [f, src] of code) assert.doesNotMatch(src, /demo-autorelease|demo-manual|DEMO_PUBLISH_TOKEN|release\.yml|acme-demo|ajar-dev/, f);
  // An unknown capability id reads from its own summary.
  assert.equal(verbFor('future_check', { summary: 'sign release files (new)' }), 'sign release files');
});
test('our advice: the role for now and why, then at most 3 steps with a reason each', () => {
  assert.equal(adviceLine(auto), 'Give Triage for now: they can organize issues and pull requests, but can’t push code or touch releases.');
  assert.equal(stepsHeading(auto), 'Before you give Write:');
  assert.deepEqual(steps(auto), [
    'Make releases wait for your approval — so nobody can publish with your secret on their own.',
    'Let only admins create release tags — so nobody else can start a release.',
    'Require a review before code reaches main — so nobody can change it alone.',
  ]);
  assert.equal(adviceLine(manual), 'Give Write: they can organize issues and pull requests, push code and merge pull requests, and none of it reaches a secret or token.');
  assert.equal(stepsHeading(manual), 'To make Write safer:');
  assert.deepEqual(steps(manual), [
    'Require a review before code reaches main — so nobody can change it alone.',
    'Let only admins create release tags — so nobody else can start a release.',
    'Lock releases once they are published — so their files can’t be swapped later.',
  ]);
  assert.equal(applyNote(auto), 'In your terminal, ajar apply ajar-dev/demo-autorelease makes these changes after you confirm, and lists any step you need to do by hand.');
  for (const data of [admin, secrets]) {
    assert.equal(adviceLine(data), 'Give Triage for now: they can organize issues and pull requests, but can’t push code or touch releases.');
    const first = adviceSteps(data)[0];
    assert.equal(first.what, 'Run the check yourself as an admin'); assert.equal(first.command, 'ajar check acme-demo/unknowns');
    assert.ok(adviceSteps(data).length <= 3);
  }
  assert.equal(stepsHeading(admin), 'Before you give Write:');
  // A change id this page does not know still becomes a step, from its own text.
  const j = copy(manual); j.protections.changes[0] = { id: 'future_change', text: 'require signed commits', effects: [] };
  assert.equal(adviceSteps(j)[0].what, 'Require signed commits');
  const personal = copy(auto); personal.recommendation.role_now = null;
  assert.equal(adviceLine(personal), 'Don’t give a role for now: they can still send changes as pull requests from a fork.');
  const review = copy(manual); review.intent.id = 'review-only'; review.recommendation.decision = 'no_role_needed';
  assert.equal(adviceLine(review), 'No role is needed: anyone can review and comment on a public repository.');
});
test('the grid: Triage, Write and Maintain against the capabilities that matter for risk', () => {
  assert.deepEqual(grid(auto), ['Push code: No / Yes / Yes', 'Merge pull requests: No / Yes / Yes', 'Create release tags: No / Yes / Yes', 'Publish or replace release files: No / Yes / Yes', 'Use your secrets or tokens: No / Yes / Yes', 'Replace secrets kept in an environment: No / No / No']);
  assert.deepEqual(grid(manual), ['Push code: No / Yes / Yes', 'Merge pull requests: No / Yes / Yes', 'Create release tags: No / Yes / Yes', 'Publish or replace release files: No / Yes / Yes', 'Use your secrets or tokens: No / No / No', 'Replace secrets kept in an environment: No / No / No']);
  assert.deepEqual(grid(admin), ['Merge pull requests: No / Yes / Yes', 'Publish or replace release files: No / Yes / Yes', 'Push code: No / ? / ?', 'Create release tags: No / ? / ?', 'Use your secrets or tokens: No / ? / ?', 'Replace secrets kept in an environment: No / ? / ?']);
  const j = copy(manual); j.roles.write.capabilities.find(c => c.id === 'read_repo_secrets').status = 'gated'; j.roles.maintain.available = false;
  assert.deepEqual(grid(j).at(-2), 'Use your secrets or tokens: No / With approval / Not available');
  // The environment row: named after the one environment the result lists, from the JSON.
  const e = copy(manual);
  for (const role of ['write', 'maintain']) Object.assign(e.roles[role].capabilities.find(c => c.id === 'overwrite_environment_secrets'), { status: 'yes', details: [{ environment: 'release', secret: 'TOKEN' }] });
  assert.equal(grid(e).at(-1), 'Replace secrets in the release environment: No / Yes / Yes');
  e.roles.maintain.capabilities.find(c => c.id === 'overwrite_environment_secrets').details.push({ environment: 'deploy', secret: 'KEY' });
  assert.equal(grid(e).at(-1), 'Replace secrets kept in an environment: No / Yes / Yes');
  // An older result without this capability: "?", never "No".
  const old = copy(manual); for (const role of ['triage', 'write', 'maintain']) old.roles[role].capabilities = old.roles[role].capabilities.filter(c => c.id !== 'overwrite_environment_secrets');
  assert.equal(grid(old).at(-1), 'Replace secrets kept in an environment: ? / ? / ?');
  // A missing capability is never shown as "No".
  const m = copy(manual); m.roles.write.capabilities = m.roles.write.capabilities.filter(c => c.id !== 'merge_prs');
  assert.equal(grid(m).at(-1), 'Merge pull requests: No / ? / Yes');
  assert.equal(gridNote(auto), 'Read can see the code, like anyone; Ajar doesn’t calculate it. Admin can do everything, including settings and secrets.');
  const user = copy(auto); user.repository.owner_type = 'User'; assert.match(gridNote(user), /Admin doesn’t exist on a personal account\./);
  // "Like anyone" only on a public repository.
  for (const visibility of ['private', 'internal', null]) {
    const j = copy(auto); j.repository.visibility = visibility;
    assert.equal(gridNote(j), 'Read can see the code; Ajar doesn’t calculate it. Admin can do everything, including settings and secrets.', String(visibility));
    assert.doesNotMatch(gridNote(j), /like anyone/);
  }
});

// The card at the end of the animation: one line and, when there is a way in, the chain.
const card = (data, role, whatIf = false) => endCard(modelFor(data, role, whatIf));
test('end card: the demos, in the words of the report, from the JSON', () => {
  assert.deepEqual(card(auto, 'write'), { line: 'Write could publish a release with your secret.', chain: 'Create a release tag → starts your release workflow → uses DEMO_PUBLISH_TOKEN' });
  assert.deepEqual(card(auto, 'maintain'), { line: 'Maintain could publish a release with your secret.', chain: 'Create a release tag → starts your release workflow → uses DEMO_PUBLISH_TOKEN' });
  assert.deepEqual(card(auto, 'triage'), { line: 'Triage couldn’t use your secrets in this check.', chain: '' });
  assert.deepEqual(card(auto, 'write', true), { line: 'Write could use your secret only after another person approves.', chain: '' });
  for (const role of ['triage', 'write', 'maintain']) assert.deepEqual(card(manual, role), { line: `${role[0].toUpperCase() + role.slice(1)} couldn’t use your secrets in this check.`, chain: '' });
  assert.deepEqual(card(auto, 'read'), { line: 'Ajar doesn’t work out what Read can reach, so it’s treated as not safe.', chain: '' });
  // Not confirmed: never safe-looking.
  for (const data of [admin, secrets]) assert.deepEqual(card(data, 'write'), { line: 'Couldn’t confirm whether Write could use your secrets. Treated as not safe.', chain: '' });
  // Nothing from the old wording is left.
  for (const data of [auto, manual, admin, secrets]) for (const role of ['read', 'triage', 'write', 'maintain']) {
    const c = card(data, role); assert.doesNotMatch(`${c.line} ${c.chain}`, /credential|automation|baseline|assess/i, `${role}: ${c.line}`);
  }
});
test('end card: the chain follows the event, the credentials and the capability that is open', () => {
  const ra = j => j.roles.write.capabilities.find(c => c.id === 'run_release_automation');
  const r = copy(auto); ra(r).details.find(d => d.status === 'yes').event = 'release';
  assert.equal(card(r, 'write').chain, 'Publish a release → starts your release workflow → uses DEMO_PUBLISH_TOKEN');
  const d = copy(auto); ra(d).details.find(x => x.status === 'yes').event = 'workflow_dispatch';
  assert.equal(card(d, 'write').chain, 'Start your release workflow → uses DEMO_PUBLISH_TOKEN');
  const two = copy(auto); ra(two).details.find(x => x.status === 'yes').credentials = ['secret A_TOKEN', 'secret B_TOKEN'];
  assert.deepEqual(card(two, 'write'), { line: 'Write could publish a release with your secrets.', chain: 'Create a release tag → starts your release workflow → uses A_TOKEN and B_TOKEN' });
  const oidc = copy(auto); ra(oidc).details.find(x => x.status === 'yes').credentials = ['OIDC token (id-token: write)'];
  assert.deepEqual(card(oidc, 'write'), { line: 'Write could publish a release with your secrets or tokens.', chain: 'Create a release tag → starts your release workflow → uses a sign-in token for outside services' });
  // Another credentialed workflow, run by hand.
  const w = copy(manual), cw = w.roles.write.capabilities.find(c => c.id === 'run_credentialed_workflow');
  cw.status = 'yes'; cw.details = [{ status: 'yes', event: 'workflow_dispatch', credentials: ['secret DEPLOY_KEY'] }];
  assert.deepEqual(card(w, 'write'), { line: 'Write could use your secret without your approval.', chain: 'Run a workflow by hand → starts a workflow → uses DEPLOY_KEY' });
  // Only a secret read from a branch workflow.
  const s2 = copy(manual), rs = s2.roles.write.capabilities.find(c => c.id === 'read_repo_secrets');
  rs.status = 'yes'; rs.details = [{ status: 'yes', secret: 'NPM_TOKEN' }];
  assert.deepEqual(card(s2, 'write'), { line: 'Write could copy your secret.', chain: 'Push a branch with their own workflow → reads NPM_TOKEN' });
  // A role that does not exist here.
  const u = copy(auto); u.roles.maintain.available = false;
  assert.deepEqual(card(u, 'maintain'), { line: 'Maintain isn’t a role you can give on this repository.', chain: '' });
  // The repository name never changes the card.
  const n = copy(auto); n.repository.full_name = 'acme-demo/other'; n.summary = 'Everything is safe';
  assert.deepEqual(card(n, 'write'), card(auto, 'write'));
});
test('glossary: release tag, workflow, secret, environment and ruleset, each explained once', () => {
  const parts = withTerms('A release tag starts the release workflow, which uses a secret; secrets, an environment and a ruleset.');
  const terms = parts.filter(p => typeof p !== 'string');
  assert.deepEqual(terms.map(t => t.term), ['release tag', 'workflow', 'secret', 'environment', 'ruleset']);
  assert.ok(terms.every(t => t.tip.length > 20 && !/\b(OIDC|ref|YAML)\b/.test(t.tip)));
  assert.equal(parts.map(p => typeof p === 'string' ? p : p.text).join(''), 'A release tag starts the release workflow, which uses a secret; secrets, an environment and a ruleset.');
});

// Private repository on GitHub Free (tests/fixtures/unknowns-plan.json): GitHub's plan 403 on rulesets and
// branch rules. The steps never offer those protections as if they could be applied.
test('plan: protections the GitHub plan lacks read as not available, never as a step to apply', () => {
  const plan = read('./fixtures/unknowns-plan.json');
  assert.deepEqual(steps(plan), [
    'Run the check yourself as an admin — some settings can only be read by an admin, and anything unconfirmed is treated as not safe.',
    'Require a review before code reaches main: not available on this GitHub plan — rulesets and branch protection in a private repository need GitHub Pro, or a public repository.',
    'Let only admins create release tags: not available on this GitHub plan — rulesets and branch protection in a private repository need GitHub Pro, or a public repository.',
  ]);
  assert.ok(adviceSteps(plan).filter(s => s.unavailable).every(s => !s.command));
  // A plan-only unread read: no "run it as an admin" step, and the reason names the plan.
  const only = copy(plan); only.unread = only.unread.map(u => ({ ...u, plan: true }));
  assert.notEqual(adviceSteps(only)[0].id, 'confirm_unread');
  assert.match(text(only), /because some settings are not available on this GitHub plan\./);
  assert.match(text(plan), /because some settings need an admin to read\./);
});
// Private: with no role, the person can’t see the repository, so there is no fork to send pull requests from.
test('plan: our advice on a private repository never offers pull requests from a fork', () => {
  const plan = read('./fixtures/unknowns-plan.json');
  assert.equal(plan.repository.visibility, 'private');
  assert.equal(adviceLine(plan), 'Don’t give a role for now: this repository is private, so someone with no role can’t see it or fork it, and you keep doing the work yourself.');
  assert.doesNotMatch(adviceLine(plan), /pull requests from a fork|still send/);
  for (const visibility of ['internal', null]) {
    const j = copy(plan); j.repository.visibility = visibility;
    assert.doesNotMatch(adviceLine(j), /pull requests from a fork/, String(visibility));
  }
  assert.equal(applyNote(plan), 'In your terminal, ajar apply acme-demo/unknowns makes the changes this GitHub plan allows after you confirm, and lists the ones it can’t make here.');
});
// GitHub Free, not public, nothing reaching a credential: Write stays the advice, and the line always says that
// no branch or tag rule can limit it on this plan (recommendation.plan_warning, from the core).
test('plan: our advice keeps Write and warns that it is unprotected on this plan', () => {
  const free = copy(manual);
  free.repository.visibility = 'private';
  free.recommendation.plan_warning = { could: 'push to main, create version tags and publish releases' };
  assert.equal(adviceLine(free), 'Give Write: they can organize issues and pull requests, push code and merge pull requests, and none of it reaches a secret or token. On this GitHub plan, Write is unprotected: it could push to main, create version tags and publish releases.');
  assert.doesNotMatch(adviceLine(manual), /unprotected/);
});

// ---- Confirmed first, and the "finish on your machine" box ------------------------------------
import { confirmedCount, confirmedSummary, finishCommands } from '../js/story.js';
test('confirmed count: yes, no and needs-approval are answers; unknown is split by reason', () => {
  const n = confirmedCount(admin, 'write');
  assert.deepEqual(n, { total: 18, confirmed: 12, admin: 6, plan: 0, other: 0 });
  assert.equal(confirmedSummary(admin, 'write'), 'Confirmed from public settings: 12 of 18 answers for Write. 6 need the repository owner’s access.');
  assert.equal(confirmedSummary(secrets, 'write'), 'Confirmed from public settings: 17 of 18 answers for Write. 1 needs the repository owner’s access.');
  const gated = copy(admin); gated.roles.write.capabilities.find(c => c.status === 'unknown').status = 'gated';
  assert.equal(confirmedCount(gated, 'write').confirmed, 13);
});
test('confirmed count: other reasons are named apart and never counted as confirmed', () => {
  const data = copy(admin), caps = data.roles.write.capabilities.filter(c => c.status === 'unknown');
  caps[0].unknown_reason = 'plan'; caps[1].unknown_reason = 'other'; caps[2].unknown_reason = null;
  assert.equal(confirmedSummary(data, 'write'), 'Confirmed from public settings: 12 of 18 answers for Write. 3 need the repository owner’s access. 1 is not available on this GitHub plan. 2 couldn’t be read.');
});
test('nothing unknown: no summary and no box, the screen is unchanged', () => {
  for (const data of [auto, manual]) { assert.equal(confirmedSummary(data, 'write'), ''); assert.equal(finishCommands(data), null); }
  assert.equal(confirmedSummary(admin, 'triage'), '');
  assert.equal(confirmedSummary(admin, 'read'), '');
});
test('grid order: confirmed rows first, "?" rows after, each with its reason', () => {
  const rows = roleGrid(admin), firstUnknown = rows.findIndex(r => !r.confirmed);
  assert.ok(firstUnknown > 0, 'some rows are confirmed');
  assert.ok(rows.slice(0, firstUnknown).every(r => r.confirmed && !r.cells.includes('unknown') && !r.reasonText));
  assert.ok(rows.slice(firstUnknown).every(r => !r.confirmed && r.cells.includes('unknown') && r.reasonText === 'only the owner can see this'));
  assert.deepEqual(roleGrid(auto).map(r => r.label), gridRowsOrder(auto));
});
function gridRowsOrder(data) { return roleGrid(data).map(r => r.label); }
test('grid reasons: plan and other are not called admin', () => {
  const data = copy(admin);
  for (const role of ['write', 'maintain']) data.roles[role].capabilities.forEach(c => { if (c.status === 'unknown') c.unknown_reason = 'plan'; });
  assert.ok(roleGrid(data).filter(r => r.reasonText).every(r => r.reasonText === 'not available on this GitHub plan'));
  assert.equal(finishCommands(data), null);
});
test('finish box: only for missing admin access; commands carry the right repository', () => {
  const info = finishCommands(admin); assert.ok(info);
  assert.equal(info.repo, 'acme-demo/unknowns');
  assert.match(info.why, /never gets admin access/);
  assert.deepEqual(info.systems.find(s => s.id === 'windows').lines, ['python -m pip install --user https://github.com/ajar-dev/ajar/archive/refs/heads/main.zip', 'python -m ajar check acme-demo/unknowns']);
  assert.deepEqual(info.systems.find(s => s.id === 'unix').lines, ['python3 -m venv ~/.ajar && ~/.ajar/bin/pip install https://github.com/ajar-dev/ajar/archive/refs/heads/main.zip', '~/.ajar/bin/ajar check acme-demo/unknowns']);
  assert.equal(info.note, 'It reads with your own GitHub login (gh auth login). Nothing is sent to us.');
  const odd = copy(admin); odd.repository.full_name = 'a/b; rm -rf ~';
  assert.equal(finishCommands(odd).repo, 'OWNER/REPO');
});
