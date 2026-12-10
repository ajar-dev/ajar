# Output of `check --json`

`check OWNER/REPO --json` prints one JSON object on stdout, also when it fails. It is the input for later steps, so the format is a contract.

The same object comes back, with no printing, from `ajar.core.check_repository(repo, intent, get=...)` and `ajar.core.check_snapshot(snapshot, intent)`, for code that uses the tool as a library.

- `schema_version` changes on any incompatible change: a key removed or renamed, or the meaning of a value changed. New keys can appear without a bump.
- Ids (capabilities, decisions, statuses, change ids, intents) are stable and meant for code.
- Free text (`summary`, `text`, `note`, `detail`, `limit`) can change at any time. Do not parse it.
- Everything describes configuration. The output never names reviewers or other people, and it never contains secret values or tokens.

## Top level on success
- `schema_version`: integer, currently 1.
- `ok`: true.
- `tool`: `{package, version}`.
- `repository`: `{full_name, owner_type, default_branch, visibility, archived}`.
- `collected_at`: UTC timestamp of the read. It is the only value that changes between two runs on the same configuration.
- `intent`: `{id, description, tasks: [{capability, text}]}`.
- `summary`: one line.
- `roles`: an object with keys `triage`, `write`, `maintain`, in that order.
  `admin` is not in it: the tool does not calculate admin. The terminal text shows it as a fixed line ("admin: everything, including settings and secrets", or "does not exist" on a personal account).
- `alerts`: `[{message, evidence}]`.
- `recommendation`: see below.
- `protections`: see below.
- `residual_risk`: `{role, text}`. `role` is the role it applies to, or null when no role is recommended. With `plan_excluded` (list of change ids) only when some changes were left out of the simulation because this GitHub plan does not allow them here (see `available` under Changes).
- `unread`: `[{what, endpoint, status, reason}]`, every read that failed. `status` is the HTTP status, or null. `plan: true` is added (only then) when the read is a 403 with GitHub's plan text on a repository that is not public (see below): admin rights would not change the answer. More keys, each only when it has content:
  - `limit: true` and `reset` (only then): the read was left out because GitHub's rate limit ran out during a check made without gh's login (see "Reading without gh's login"); `reset` is when GitHub said the limit comes back (epoch seconds), when it said. `status` is the limit's 403 or 429, but it is not a permission answer: `cause` is `api_limit`.
  - `cause` (HTTP 401, 403, or a read left out by the limit): `api_limit` (the limit, above), `no_login` (HTTP 401 to a read made with no login: GitHub shows it only to a logged-in account with admin on the repository), `plan` (GitHub does not offer it on this plan here; no token or role changes that), `token` (GitHub's "Resource not accessible by personal access token/integration", and the repository data says this account has admin here: the token lacks the permission), `account` (the account lacks the role: GitHub's "Must have admin rights", or the fine-grained 403 on an Administration read when the account has no admin) or `not_confirmed` (anything else, including the repository data not saying whether the account has admin). Never guessed: on a Secrets or Environments read without admin it stays `not_confirmed`, since the docs ask for collaborator access there, not admin.
  - `permission` (HTTP 403, not the plan's): the fine-grained token repository permission that reads the endpoint, for example `"Administration: read"`. From a table checked on 14/11/2026 against the docs page "Permissions required for fine-grained personal access tokens" and the `X-Accepted-GitHub-Permissions` header of real responses (they agreed on every endpoint the tool reads); absent for an endpoint not in the table, and the text then says "not confirmed".
  - `how_to_read`: the same as text.
  - `impact` (every read that is not the plan's): `{changes_recommendation, if, then, together_with, text}`. Measured by recomputing the recommendation with the read in its safest form (no repository secrets, no organization secrets, no secrets in that environment, Actions disabled, immutable releases on), never asserted. `changes_recommendation` is true when the decision, the role now, the required changes or what stays open would change, false when not (the current recommendation already counts the read as not safe), and null when the read has no safest form here (then the effect is not calculated). `if` is that safest form, `then` what would change. `together_with` lists the other reads it changes the recommendation with, when the role waits for them together (for example both secret lists).
- `token_advice`: present only when every failed 403 that is not the plan's has `cause: "token"` and a known `permission`: one line saying which permissions to add to the fine-grained token for this repository. It never contains a token.
- `plan_limited`: present only when GitHub answered with its plan 403 on a feature whose absence is itself the answer: `[{what, feature, endpoint, status, reason}]`, `feature` one of `rulesets`, `branch_rules`, `classic_protection`. These are not in `unread`: the feature cannot exist here, so the calculation reads it as "none applies" (rulesets `[]`, branch rules `[]`, no classic protection).
- `not_visible`: list of things this kind of read cannot see.
- `snapshot`: the raw configuration read. Pass it back with `check --snapshot FILE` to repeat the analysis with no network. Same fields as `ajar/reader.py` builds. `snapshot.repo.viewer_admin` (whether the account running the check has admin here, from GitHub's `permissions` in the repository data) is kept only when some read failed with a 403 that is not the plan's. `snapshot.environments[].custom_rules` (`[{app, enabled}]`, the environment's custom deployment protection rules, from `GET /repos/{owner}/{repo}/environments/{name}/deployment_protection_rules`) is present only when it was read, and it is read only for an environment with selected branches/tags and no required reviewer (see "Environment that only limits branches"); `[]` means read and none. `snapshot.rulesets[].required_deployments` is present only on a ruleset that has a "require deployments to succeed" rule: the sorted environment names its `required_deployment_environments` lists, or `null` when the rule came without them; on a tag ruleset it makes creating a tag it covers `unknown` for a role without bypass (the ref needs a successful deployment there first, and whether the role can get one is not calculated), and the evidence names the ruleset, the environment and what the environment asks, as read. `snapshot.tags.name` is present only when a tag exists: the name of the first tag `GET /repos/{owner}/{repo}/tags?per_page=1` lists (not confirmed to be the most recent). It sets how version tags are named only when it clearly is a version (r1 test, 29/11/2026: a tag the test made, `gt-r1-pw-r6`, had been taken as `gt-r*`): `v` and digits, with dots or not (`v1`, `v1.2.3`), keeps `v*`; digits with at least one dot (`2.4.1`) give `*` (every tag); letters followed by such a version (`release-2.0`) give those letters plus `*` (`release-*`); each may end in a semver suffix (`-rc.1`, `+build.5`). The version tag example and the suggested tag ruleset follow it, and `create_tags` cites it in its evidence; with no tag read they stay `v*`. Any other name (`gt-r1-pw-r6`, `nightly`, `r6`, `build-123`) is not clear: `v*` is tested and suggested, and `create_tags` is `unknown` (`unknown_reason` `other`) unless a tested tag is `yes`, with the tag and "how version tags are named here is not clear" in its evidence. `snapshot.default_branch.protection.read_from` is present (`"branch"`) only when the protection details could not be read but `GET /repos/{owner}/{repo}/branches/{branch}` said `protection.enabled: false`: read as no classic protection (the same values as GitHub's 404 "Branch not protected"), with that endpoint in the evidence, and the details are not listed in `unread`.

## `roles.<role>`
- `available`: true, false, or `"unknown"`. False means the role does not exist on this repository (personal account).
- `note`: free text, may be empty.
- `availability_evidence`: list of evidence.
- `capabilities`: list of `{id, status, summary, evidence, notes, details, unknown_reason}`, plus `assumptions` when there is one.
- `assumptions` (present only when the capability's conclusion rests on something that was not read): list of stable ids. Today the only one is `"actions_enabled"`: whether Actions is enabled could not be read, so it was taken as enabled (unknown never counts as safe). It is on `trigger_tag_workflows`, `run_release_automation` and `run_credentialed_workflow` when their workflows were read, at least one path exists and the status is not `no`, and on `read_repo_secrets` (write and maintain: a workflow of its own on a new branch) when the status is not `no` (`yes`, `gated` or `unknown`: with Actions disabled each of these would be `no`). The rule, checked by `tests/test_actions_assumption_property.py` on every synthetic fixture and saved demo: a capability carries it exactly when its status would differ with Actions read and disabled. Never on `no`: assuming Actions is on only overstates risk, so a `no` stands either way, even with paths read (the note string stays in `notes`). Absent when Actions was read. Read this key, not the text in `notes` (the note string stays there unchanged). The full terminal report (`--details`) says it next to the status ("YES, assumes Actions is on (not read)", the same after NEEDS APPROVAL or UNKNOWN; never after NO); the short report does not, and counts the read under COULD NOT READ.

Capability `id`, always present for each role:
- `propose_via_fork`
- `triage_issues_prs`
- `review_prs`
- `push_branches`
- `push_default_branch`
- `merge_prs`
- `land_without_approval`
- `create_tags`
- `create_github_release`
- `replace_release_assets`
- `trigger_tag_workflows`
- `run_release_automation`
- `run_credentialed_workflow`
- `read_repo_secrets`
- `overwrite_repo_secrets`
- `overwrite_environment_secrets`: replace a secret stored in an environment, without reading it (the summary names the environment, for example "replace a secret stored in the release environment, without reading it"; `details` lists `{environment, secret}`). `no` for triage. For write and maintain: `yes` only on an organization repository and only for a secret read in an environment's secret list (`GET /repos/{owner}/{repo}/environments/{name}/secrets`); a list that was not read, or the environments not read, is `unknown` with that read; a personal account repository with a stored environment secret is `unknown` (the docs disagree and it was not tested); `no` when every environment's list was read and none holds a secret. Basis: the REST docs ask for collaborator access ("Authenticated users must have collaborator access to a repository to create, update, or read secrets."), while the "Using secrets" page says admin; in a test on 29/11/2026 GitHub accepted a new secret from write and maintain in an organization repository's environment that had a required reviewer and branch rules, and refused triage (403). A required reviewer does not stop it: the job then runs with the replaced value after approval. It never holds a role back; when `yes` after the simulated changes, `residual_risk` names it.
- `change_rulesets`
- `configure_environments`

Capability `status`:
- `yes`: the role can do it.
- `no`: the role cannot do it.
- `gated`: only after a required reviewer approves.
- `unknown`: could not be determined. It never counts as safe.

Capability `unknown_reason`:
- `null` when `status` is not `unknown`.
- `needs_admin`: every read behind this item failed with HTTP 403 (a permission 403, not the plan's) or with HTTP 401 to a read made with no login, and nothing else about it is uncertain. The terminal says "needs admin to read", or "token cannot read" when `token_advice` is present (the account has admin; only the token lacks permissions). `unread[].cause` tells which for each read.
- `plan`: every read behind this item failed with GitHub's plan 403 (`unread[].plan: true`), and nothing else about it is uncertain. The terminal and the site say "not available on this GitHub plan".
- `api_limit`: every read behind this item was left out by GitHub's rate limit (`unread[].limit: true`), and nothing else about it is uncertain. The terminal says "API limit".
- `other`: any other unknown (a read that failed in another way, an expression or pattern that cannot be resolved, a rule the tool does not model, a 403 mixed with one of these, or a mix of plan and permission 403s).

### GitHub's plan 403
On a repository that is not public, GitHub answers some reads with HTTP 403 and the message "Upgrade to GitHub Pro or make this repository public to enable this feature." (read on 14/11/2026 from `rulesets`, `rules/branches/{branch}` and `branches/{branch}/protection` of a private repository on GitHub Free; the tool also accepts "GitHub Team"/"GitHub Enterprise" in that sentence). The docs: rulesets and protected branches exist in private repositories only on GitHub Pro, Team and Enterprise Cloud; environments in private repositories need GitHub Pro (users) or Team (organizations), and their rules are ignored on GitHub Free; required reviewers in private repositories are not on GitHub Free, Pro or Team. Any other 403 (for example "Resource not accessible by personal access token") stays `needs_admin`. On a public repository the plan text is never treated specially.

### Environment that only limits branches
A job whose environment has no required reviewer but limits which branches/tags can deploy is `unknown` for a role, with one exception, measured per path (workflow, job, trigger): `yes` when every condition below was read and holds, and the evidence says "write can start this deploy without approval".
- The role pushes (write, maintain), and the trigger is a branch push that fires on the default branch: a `push` with no filter, or with a `branches` filter that names it with literals and `*`/`**` (no `!` pattern, no `branches-ignore`). A tag push, a manual run or another event is not tied to the default branch here and stays `unknown`.
- The environment uses selected branches and tags (`custom_branch_policies`), its rules were read (`deployment-branch-policies`), and a `branch` rule allows the default branch. Rules are matched with literals and `*` only, and `*` never crosses `/` (docs: "Wildcard characters will not match /"); a rule with `?`, `[`, `{` or with no type is not modeled. "Protected branches only" is not modeled.
- Its custom deployment protection rules were read and there are none (an app that approves or rejects is a gate the environment list does not show).
- The rulesets list was read, and the role can push directly to the default branch (`push_default_branch` is `yes`: classic protection and branch rules read, nothing stops it).

Any condition not read keeps the path `unknown` with that read in the evidence (and in `unread`, with its `permission`; custom deployment protection rules: "Actions: read", from the docs page on fine-grained token permissions); any condition that does not hold (rules only for tags or for other branches, a custom rule, a push the role cannot make) keeps it `unknown`, never `yes`. The first API evidence of the path names the condition that failed, or the conclusion. With `yes`, the required change (`move_secrets_to_environment`, a required reviewer on the job) is confirmed: the decision is `harden_first`, and its effect reads `yes -> gated`.

### Environment the role cannot deploy to
`read_repo_secrets` (a workflow of the role's own) is `no` for a secret stored only in an environment whose deployment rules allow only refs the role cannot create or move, with or without a required reviewer: the job never starts there, so there is no approval to wait for (r1 test, 29/11/2026: the job failed on the environment rules). Docs: "The deployment branch or tag rule is matched against the `GITHUB_REF` of the workflow run." It holds only when every piece was read and holds (`capabilities.environment_lock`):
- The environment uses selected branches and tags and its rules were read; every rule is a `branch` or `tag` rule made of literals and `*` (anything else, "protected branches only", or a plan that ignores environment rules: not a lock). A branch rule that could match a pull request ref (`pull/1/merge`, `refs/pull/1/merge`) is not a lock.
- A branch rule that matches the default branch: the role can neither push there directly nor land code there with no approval (`push_default_branch` and `land_without_approval` both `no`).
- Any other branch or tag rule: an active ruleset with no bypass for the role covers every name it matches, for creation and for updates (a literal name goes through the usual ruleset match; a wildcard needs a ruleset that includes all refs, the same pattern, or `**`, or `*` for a pattern with no `/`, and no exclusion). A tag rule needs updates covered only when a tag exists (tags read).
- The repository and organization secret lists were read and do not have the same name.
Anything not read or not shown keeps the old answer: `gated` with a required reviewer, `unknown` without one.

### Classic protection that restricts who can push

When the classic protection of the default branch lists who can push (users, teams, apps: `restrictions` in GitHub's answer), a person newly given a role is not on the list. `push_default_branch` is then `no` for write and for maintain (GitHub's roles table says maintain may push to protected branches; that does not hold under a push restriction), `merge_prs` is `no` for write and `yes` for maintain, and `land_without_approval` follows: `no` for write, and for maintain it is decided by the required approvals as usual. A workflow started by a push to the default branch is then out of reach for both. Only classic protection counts, and only when the branch is protected. The merge by maintain rests on one observation (docs/evidence/predicted-vs-real-2.md): GitHub's docs do not say it, and the `notes` of the capability say so. No new keys; demos and saved reads without a push list are unchanged (`tests/test_push_list.py`).

## Evidence
Each item has a `kind`:
- `file`: `{kind, path, line, detail}`, a line in a workflow file.
- `api`: `{kind, endpoint, detail}`, a rule or endpoint that was read.
- `docs`: `{kind, url, detail}`, what GitHub's documentation states.

## `recommendation`
- `decision`: one of the values below.
- `smallest_role`: smallest role that covers the intent, or null. On a repository that is not public, only a role that exists there counts (with no role, a person cannot see the repository).
- `role_now`: role to grant now, or null for no role. On a repository that is not public, `recommended_now` never says "no role": it says "no access yet; the maintainer keeps doing the work", and `role_note` explains why and names the smallest possible role. In `residual_risk`, confirmed items follow "can still" and items that could not be confirmed follow "may still be able to", each marked "(not confirmed)".
- `recommended_now`: the same, as text.
- `role_after_condition`: role to move to, or null.
- `condition`: what must happen first, as text, or null.
- `required_changes`: list of changes, see below.
- `blocked_by`: list of `{id, status, summary, details, evidence}`, the capabilities that hold the role back.
- `tasks_left_with_maintainer`: list of text.
- `unlocks_now`: list of `{id, status, summary, evidence}`, what `role_now` reaches.
- `role_note`: `{text, evidence}` or null.
- `simulation`: `{role, fully_verified, required_changes_clear_high_risk, still_open, status_before, status_after}` or null. Computed only; nothing is applied.
- `plan_precondition`: present only when the decision is `confirm_first` or `harden_first` and this GitHub plan does not allow some of the changes that would limit the role (see `available` under Changes). `{needs, missing, what, unconfirmed, unprotected, could, text}`: `needs` is the plan or visibility where they exist ("GitHub Pro or a public repository" on a personal account; "a public repository" when a required reviewer is among them; "GitHub Team or GitHub Enterprise Cloud, or a public repository" or "GitHub Enterprise Cloud or a public repository" on an organization), `missing` the change ids, `what` the same as text ("the branch and tag rules"), `unconfirmed` whether unread data also stays open, `unprotected` the capability ids the role could still use with every change the plan allows (status `yes` in `simulation.status_after`) and `could` the same as text. `condition` is then `text`, for example "GitHub Pro or a public repository, so the branch and tag rules can exist, and confirming what could not be read; on this plan, write would be unprotected: it could push to main, create version tags, publish releases and replace their files": confirming what could not be read is not enough on its own. With `confirm_first`, `summary` says so too.

- `waiting_for`: present when the decision is `confirm_first`, or `harden_first` with failed reads or with something no change closes, and no `plan_precondition` applies. It keeps the two reasons apart: `{role, changes, reads, unresolved, text}`. `changes` are the ids of the required changes the role waits for; `reads` are the failed reads (`unread[].what`) that a capability still open after those changes depends on (its evidence names that read); `unresolved` are the capability ids still open after those changes for another reason (an expression, a branch-only environment rule that is not a confirmed `yes`, a confirmed path no change closes). `condition` is then `text`, for example "applying the required change and reading repository secret names", and `summary` names the required change and the number of reads apart (for example "write covers prepare-release but waits for a required reviewer on pages.yml#deploy and 2 failed reads"); it does not blame reading when only the required change is missing.
- `plan_warning`: present only when the decision is `grant_now` and this GitHub plan does not allow the protections that would limit the role (GitHub's plan 403): the same keys as `plan_precondition`, with `text` such as "on this GitHub plan, write is unprotected: it could push to main, create version tags and publish releases; the branch and tag rules need GitHub Pro or a public repository". The role stays recommended; `summary` and the terminal (a "Warning:" line) always say it.

`decision` values:
- `grant_now`: the role reaches no credential.
- `confirm_first`: an unknown prevents confirming that (a failed read, or something reading more would not settle, such as an environment that only limits branches in a way the tool does not model); `waiting_for` says which.
- `harden_first`: the role reaches a credential with no approval step.
- `no_role_needed`: the intent needs a role that does not exist here, and none is needed (public repositories only).
- `no_role_confirmed`: no role could be confirmed to cover the intent.

## Changes
Used in `required_changes`, `protections.changes` and `protections.required_if_raised`:
- `id`: `move_secrets_to_environment`, `default_branch_ruleset`, `tag_ruleset` or `immutable_releases`.
- `required`: true when it is a precondition for the role.
- `text`, `limit`: free text.
- `params`: machine-readable details of the change, for example `{secrets, jobs, only_workflow_token}` or `{patterns, bypass_actors}`. For `move_secrets_to_environment`, `only_workflow_token` is true when the jobs have no stored secret (only the workflow's own token and OIDC): then the text asks to put the job itself behind a required reviewer instead of moving credentials. Its `text` asks only for what is left, read part by part with the same state `ajar apply` uses for "Left to you" (environment `release`): moving the secret, making the job use the environment and deleting the repository secret each appear only when missing, and a part whose state could not be read stays, marked "not confirmed". With the secret already only in `release` and the job already using it, the text asks only for the required reviewer. `params` is unchanged.
- `effects`: `[{id, summary, before, after}]`, the capabilities this change alone improves, recomputed by simulation.
- `evidence`: list of evidence.
- `available`: present (and false) only when this GitHub plan does not allow the change here, after GitHub's plan 403. Then `plan_note` says what it needs (for example "rulesets and branch protection in a private repository need GitHub Pro, or a public repository"), `effects` is empty, and the change is left out of the simulation and the residual risk. `ajar apply` does not try it: it lists it under "NOT APPLIED", with what it needs, before any confirmation, and applies only the rest (immutable releases still asks for its own confirmation); it refuses before writing anything (exit code 11) only when nothing else is left to apply. Immutable releases is never marked: the docs do not limit it by plan, and it was read on such a repository.

## `protections`
- `for_role`: the role these reduce the risk of.
- `applies_to_recommended_role`: false when the recommended role is too small to be affected, in which case they apply if it is ever raised.
- `changes`: optional changes, not yet in place.
- `required_if_raised`: changes required before raising the role.
- `in_place`: `[{id, text}]`, protections the configuration read already provides.

### Reading without gh's login
`check` reads through `gh api` whenever gh is installed and logged in (gh keeps its login; Ajar never asks it for the token). Otherwise it reads GitHub's REST API directly (`ajar/access.py`), and says so in one line on stderr:
- with `GITHUB_TOKEN` or `GH_TOKEN` set (in that order), with that token, sent only to api.github.com and never printed (the line names the variable, never the value). A rejected token stops with `gh_not_logged_in` (exit 3) and a message that names the variable.
- with neither, with no token: public data only, and GitHub allows 60 requests per hour per IP. Reads GitHub keeps for an account with admin answer HTTP 401 and are listed in `unread` with `cause: "no_login"`; capabilities that depend only on them are `unknown` with `unknown_reason: "needs_admin"`.

Measured on 03/12/2026 with no token: a check of ajar-dev/demo-sandbox sends 20 requests; a large public repository with 24 workflow files and over 12 rulesets needs more than 40, so two checks in one hour do not fit. The reads go in order of importance: repository data, workflow list and files, environments, rulesets, the default branch and its rules, tags and releases, then what only admins read. In these two modes, when the limit runs out after the repository data was read, the check does not stop: that read and every later one are listed in `unread` with `limit: true` (no more requests are sent), the result is calculated from what was read (unknown never counts as safe), and the terminal says how to read the rest. If the limit is already used up before the repository data, nothing is concluded: `rate_limited` (exit 5) with a short message (when it comes back, and `gh auth login` or `GITHUB_TOKEN` for 5,000 per hour). With gh, a limit reached mid-read still stops the check, as before (5,000 per hour makes it rare).

## On failure
- `schema_version`, `ok` (false), `tool`.
- `repository`: `{full_name}`, or null when none was given.
- `error`: `{kind, message, exit_code}`.
- `unread`: list, may be empty.

A failure never carries a recommendation.

Error `kind` and exit code:
- `invalid_repository`, `bad_snapshot`: 2.
- `gh_missing`, `gh_not_logged_in`, `gh_outdated`: 3.
- `not_found`, `forbidden`, `no_default_branch`: 4.
- `rate_limited`: 5.
- `network`: 6.
- `gh_error`, `internal_error`: 7.

Exit code 0 means the analysis finished, whatever it found. Wrong command line arguments also exit with 2, with usage text and no JSON.
