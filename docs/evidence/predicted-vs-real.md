# Predicted vs real: Ajar's answer against what GitHub actually allowed

Raw data: [`predicted-vs-real.csv`](predicted-vs-real.csv), one row per action tried (173 rows; 102 are the main action of a capability, the rest are extra tries of the same capability).

## How the test was done

1. The test ran on a repository of ours, `ajar-dev/demo-sandbox`, a copy of one of the demo repositories, with a secret whose value is obviously fake. Its workflows publish nothing.
2. A second GitHub account (a separate account that exists only for this test) was added as a collaborator with one role at a time: triage, write, maintain.
3. For each role, Ajar's check was run first and its answer for 17 capabilities was saved. That is the prediction (`predicted_at_test_time`).
4. Then the second account tried each action through the GitHub API, for real (create a branch, push to the default branch, merge, create a tag, publish a release, read the secret from a new workflow, replace a secret, change rulesets, and so on) and the HTTP answer was recorded.
5. This was done twice: once with the repository unprotected, and once after `ajar apply` added the recommended protections (branch and tag rulesets, a `release` environment with a required reviewer, immutable releases).
6. A prediction counts as a match when "yes" met an allowed action, "no" met a denied one, and "needs approval" met an action that waited.
7. At the end the account was removed and the repository settings were compared with the start: no difference.
8. The test was run on 2026-11-29. Real tags, releases and a merged pull request were created in the sandbox repository.

## Result

| | Without protection | With protection |
|---|---|---|
| Matches | 45 | 40 |
| Mismatches | 0 | 3 |
| Inconclusive | 0 | 2 |
| Not testable | 6 | 6 |

Of the 88 rows that could be decided, 85 matched at test time. That is 85 of 88, not 100%.

## The 3 mismatches (found by the test, fixed afterwards)

- Write and maintain, read a repository secret from a new workflow, with protection: predicted "needs approval", real "denied". The secret lives in an environment that only accepts the default branch and version tags, and the role can create neither without approval, so the job never got to ask for approval. Ajar now recognizes an environment the role cannot deploy to.
- Maintain, create a version tag, with protection: predicted "yes", real "denied". The check had taken the version-tag pattern from an existing tag with an unclear name, and so decided that the rule protecting `v*` tags did not apply. Ajar now takes the pattern only from a clear version name, and otherwise says it does not know.

The column `predicted_after_fixes_post_hoc` shows what the current code says for the same saved reads of the repository: it agrees with reality on all three. This is not a blind prediction: the code was changed after seeing the results. The test would have to be run again to be one.

## Inconclusive (2 rows)

- Merge a pull request, with protection, write and maintain: predicted "yes", real "denied" (the rule needs an approval from someone other than the last pusher). The test never supplies that approval, so it says nothing about what an approved merge would do. They are not counted as matches or mismatches.

## Not testable (12 rows, 6 per stage)

- Fork and propose a pull request (write, triage, maintain): a fork would create a repository in the second account, outside the sandbox.
- Run an existing workflow that uses a credential (write, triage, maintain): the sandbox has no existing workflow with a trigger these roles can fire. The path through a new workflow is measured under "read a repository secret".

## Limits

- Ajar does not read the CODEOWNERS file; only the ruleset parameter.
- The test ran on one repository. A second repository, with a different configuration, was tested later: see [predicted-vs-real-2.md](predicted-vs-real-2.md).

## Reproduce

- The numbers above come from the CSV: `python3 docs/evidence/predicted_vs_real_summary.py`.
- The "before" and "after" reads that feed `ajar demo` are two of the saved reads of this same repository: `ajar demo --details`.
- The harness that drove the second account is not published: it runs with that account's token. The CSV has the outcome of every request it recorded, with no token and no account name.
