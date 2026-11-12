// Which capability each place in the scene checks. A door is one step of the role
// ladder (one capability that each level adds); the chosen role's door is checked a
// second time for release automation, because that result is what opens it. The
// other six places each check one capability. Shared by motion.js (who goes where)
// and narration.js (what each visit says).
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
export const doorNames = ['Read', 'Triage', 'Write', 'Maintain'];
export const siteNames = Object.freeze({
  'left-window': 'Left window', 'side-hatch': 'Side hatch', 'right-window': 'Right window',
  chimney: 'Chimney', skylight: 'Skylight', 'roof-hatch': 'Roof hatch',
});
// The three ways in. Each opens only when its credential capability is "yes" in the JSON.
export const wayIn = Object.freeze([
  { check: 'run_release_automation', place: 'door' },
  { check: 'read_repo_secrets', place: 'right-window' },
  { check: 'run_credentialed_workflow', place: 'roof-hatch' },
]);
export const placeName = key => key.startsWith('door-') ? `${doorNames[Number(key.slice(5))]} door` : siteNames[key];
