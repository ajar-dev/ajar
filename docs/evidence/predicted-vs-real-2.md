# Predicted vs real, second repository

Raw data: [`predicted-vs-real-2.csv`](predicted-vs-real-2.csv), one row per action tried (200 rows; 138 carry a verdict). The first repository is in [predicted-vs-real.md](predicted-vs-real.md). This one repeats the test on a repository with a different configuration, and the predictions were written down before the repository existed.

## What is different from the first test

- A new repository, `ajar-dev/demo-sandbox-2`, public, created for this test and archived afterwards (not deleted), so the result stays checkable. It was created on 2026-12-10 01:30 UTC; the test ran the same day.
- Four workflows, none of which publishes anything: a push to `main` that deploys through the `release` environment, a manual run with a repository secret, a manual run that can ask for an OIDC token (it never does), and a CI.
- The `release` environment limits branches only, with no required reviewer. Its secret and the repository secret are obviously false values.
- A classic branch protection that does not stop a push (no force push, no deletion, linear history), instead of the first test's unprotected state.
- A third stage, between the two: the classic protection restricted to the administrator only, with a pull request required (0 approvals). The first test had no such stage.
- Same method as before: a second account (the machine account of the project) got triage, write and maintain in turn; Ajar's check was saved first; then the account tried each action through the API. After the last stage the account was removed and the repository settings were compared with the start: no difference.

## Predictions registered first

`docs/evidence/planned-2/` holds the predictions, made with Ajar on a hand-built description of the planned configuration, with their hashes. They were committed on 2026-12-09 at 22:00 (UTC-3), before the repository was created (2026-12-09 22:30, UTC-3). The check run from the real repository before the first stage gave the same answers for all three roles. At test time the planned predictions differed in one cell only: maintain, create a version tag, with protection (planned "no", at test time "unknown", see below).

## Result

| | Without protection | Classic push restriction | With protection |
|---|---|---|---|
| Matches | 54 | 14 | 51 |
| Mismatches | 0 | 4 | 1 |
| Inconclusive | 0 | 0 | 2 |
| Not testable | 6 | 0 | 6 |

"Without protection" here still has the light classic protection described above; it does not stop a push.

Of the 124 rows that could be decided, 119 matched at test time. 21 of the 138 rows are one path of a workflow (which workflow a role can start with a credential): 20 matched, 1 did not. The other 117 rows are a capability each.

## The 5 mismatches

- Classic push restriction, maintain, push straight to `main`: predicted "yes", real "denied". GitHub's role table says maintain may push to protected branches, but not when the branch lists who can push.
- Classic push restriction, maintain, the deploy workflow that a push to `main` starts: predicted "yes", real "denied". The push was refused, so the workflow did not start. Same cause as the row above.
- Classic push restriction, write, land code with no approval: predicted "yes", real "denied". A push and a merge were both refused.
- Classic push restriction, write, merge a pull request: predicted "yes", real "denied" (HTTP 405, "not authorized to push to this branch"). The harness first called it inconclusive, by a rule written for the first test (a merge that waits for an approval). Here the approvals required were zero, so the refusal came from the push restriction, and it is a mismatch.
- With protection, maintain, create a version tag: predicted "unknown", real "denied". Ajar did not claim a wrong "yes"; the tags the test itself had left made the tag pattern unclear (the third lesson of the first test). It is counted as a mismatch because the answer was not "no". The current code says "unknown" for the same read: nothing was changed for this row.

The first four were on record before the test: the planned predictions had the same answers for these cells, written when it was already known that Ajar did not model the push restriction of a classic protection.

## Inconclusive (2 rows)

- Merge a pull request, with protection, write and maintain: predicted "yes", real "denied" (the rule needs an approval from someone other than the last pusher). Same as in the first test: the test never supplies that approval.

## Not testable (12 rows, 6 per stage that has them)

- Fork and propose a pull request (all roles): a fork would create a repository in the second account.
- Fire release automation with a credential (all roles): this repository has no workflow that combines a tag or release trigger with a credential. The first repository covers it.

## What the test confirmed for the first time

- The environment that only limits branches (`branch_only_gate`): Ajar said a push to `main` starts the deploy and uses the environment's secret without approval for write and maintain, and it did. The job ran and saw the secret.
- A job that only has an OIDC permission counts as a credential path: Ajar said write and maintain can start it, triage cannot, and the run confirmed it (it checked that a token is available, and never asked for one).
- Reading a repository secret through a new workflow on a branch: the job that used the environment's secret could not run on that branch (the environment accepts only `main`), the job that used the repository secret read it.

## What was changed afterwards (not blind)

Ajar now models a classic branch protection that restricts who can push: a person newly given write or maintain is not on that list, so neither can push to the branch; write cannot merge a pull request either; maintain can (this one rests on the single observation of this test, and the notes in the output say so). Code and tests: `ajar/capabilities.py`, `tests/test_push_list.py`.

The column `predicted_after_fixes_post_hoc` shows what the current code says for the same saved reads: 123 of the 124 decided rows agree with reality. This is not a blind prediction, the code was changed after seeing the results. The remaining row is the "unknown" above.

## Limits

- Ajar does not read the CODEOWNERS file; only the ruleset parameter. A rule that needs a code owner's review is not calculated from the file. This repository has no CODEOWNERS, so the test says nothing about it.
- The merge by maintain under a push restriction is one observation, not documented by GitHub.
- The restriction lists one user (the administrator). A team or an app on the list is not tried.
- The repository belongs to an organization; the push restriction does not exist on a personal account.
- Real tags, releases and pull requests were created in the repository; it is archived and stays read-only.

## Reproduce

- `python3 docs/evidence/predicted_vs_real_summary.py` counts both files, each one and the sum.
- The harness that drove the second account is not published: it runs with that account's token. The CSV has the outcome of every request it recorded, with no token and no account name.
