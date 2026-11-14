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
- `unread`: `[{what, endpoint, status, reason}]`, every read that failed. `status` is the HTTP status, or null. `plan: true` is added (only then) when the read is a 403 with GitHub's plan text on a repository that is not public (see below): admin rights would not change the answer.
- `plan_limited`: present only when GitHub answered with its plan 403 on a feature whose absence is itself the answer: `[{what, feature, endpoint, status, reason}]`, `feature` one of `rulesets`, `branch_rules`, `classic_protection`. These are not in `unread`: the feature cannot exist here, so the calculation reads it as "none applies" (rulesets `[]`, branch rules `[]`, no classic protection).
- `not_visible`: list of things this kind of read cannot see.
- `snapshot`: the raw configuration read. Pass it back with `check --snapshot FILE` to repeat the analysis with no network. Same fields as `ajar/reader.py` builds.

## `roles.<role>`
- `available`: true, false, or `"unknown"`. False means the role does not exist on this repository (personal account).
- `note`: free text, may be empty.
- `availability_evidence`: list of evidence.
- `capabilities`: list of `{id, status, summary, evidence, notes, details, unknown_reason}`.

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
- `change_rulesets`
- `configure_environments`

Capability `status`:
- `yes`: the role can do it.
- `no`: the role cannot do it.
- `gated`: only after a required reviewer approves.
- `unknown`: could not be determined. It never counts as safe.

Capability `unknown_reason`:
- `null` when `status` is not `unknown`.
- `needs_admin`: every read behind this item failed with HTTP 403 (the account running the check lacks admin access), and nothing else about it is uncertain. The terminal says "needs admin to read".
- `plan`: every read behind this item failed with GitHub's plan 403 (`unread[].plan: true`), and nothing else about it is uncertain. The terminal and the site say "not available on this GitHub plan".
- `other`: any other unknown (a read that failed in another way, an expression or pattern that cannot be resolved, a rule the tool does not model, a 403 mixed with one of these, or a mix of plan and permission 403s).

### GitHub's plan 403
On a repository that is not public, GitHub answers some reads with HTTP 403 and the message "Upgrade to GitHub Pro or make this repository public to enable this feature." (read on 14/11/2026 from `rulesets`, `rules/branches/{branch}` and `branches/{branch}/protection` of a private repository on GitHub Free; the tool also accepts "GitHub Team"/"GitHub Enterprise" in that sentence). The docs: rulesets and protected branches exist in private repositories only on GitHub Pro, Team and Enterprise Cloud; environments in private repositories need GitHub Pro (users) or Team (organizations), and their rules are ignored on GitHub Free; required reviewers in private repositories are not on GitHub Free, Pro or Team. Any other 403 (for example "Resource not accessible by personal access token") stays `needs_admin`. On a public repository the plan text is never treated specially.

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

`decision` values:
- `grant_now`: the role reaches no credential.
- `confirm_first`: unread data prevents confirming that.
- `harden_first`: the role reaches a credential with no approval step.
- `no_role_needed`: the intent needs a role that does not exist here, and none is needed (public repositories only).
- `no_role_confirmed`: no role could be confirmed to cover the intent.

## Changes
Used in `required_changes`, `protections.changes` and `protections.required_if_raised`:
- `id`: `move_secrets_to_environment`, `default_branch_ruleset`, `tag_ruleset` or `immutable_releases`.
- `required`: true when it is a precondition for the role.
- `text`, `limit`: free text.
- `params`: machine-readable details of the change, for example `{secrets, jobs, only_workflow_token}` or `{patterns, bypass_actors}`. For `move_secrets_to_environment`, `only_workflow_token` is true when the jobs have no stored secret (only the workflow's own token and OIDC): then the text asks to put the job itself behind a required reviewer instead of moving credentials.
- `effects`: `[{id, summary, before, after}]`, the capabilities this change alone improves, recomputed by simulation.
- `evidence`: list of evidence.
- `available`: present (and false) only when this GitHub plan does not allow the change here, after GitHub's plan 403. Then `plan_note` says what it needs (for example "rulesets and branch protection in a private repository need GitHub Pro, or a public repository"), `effects` is empty, and the change is left out of the simulation and the residual risk. `ajar apply` does not try it: it lists it under "NOT APPLIED", with what it needs, before any confirmation, and applies only the rest (immutable releases still asks for its own confirmation); it refuses before writing anything (exit code 11) only when nothing else is left to apply. Immutable releases is never marked: the docs do not limit it by plan, and it was read on such a repository.

## `protections`
- `for_role`: the role these reduce the risk of.
- `applies_to_recommended_role`: false when the recommended role is too small to be affected, in which case they apply if it is ever raised.
- `changes`: optional changes, not yet in place.
- `required_if_raised`: changes required before raising the role.
- `in_place`: `[{id, text}]`, protections the configuration read already provides.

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
