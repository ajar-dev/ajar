# Adversarial review, 2026-12

A second model was asked to break Ajar's answers. This page lists every hypothesis it raised, what the public documentation says, what was decided, what was changed and which test pins it.

## Who did what

- Review: Claude Fable 5.2, called through the API, with no context about the project except the source files and the README (it did not see the history, the tests' intent or the author's notes). It had no tools and ran nothing: each hypothesis comes from reading the code and from what it remembers of GitHub's documentation.
- Check against the documentation: before any fix was written, each hypothesis was checked against the public GitHub documentation by Claude Code (the page is linked in the docstring of the phase 1 test and named below). Nothing was tried on a real repository for this review; where the documentation is silent, the page says so and the answer became "unknown" or the cautious reading, never a new "no".
- Fixes: patches written by Claude Fable 5.2 from a written decision per hypothesis, applied and corrected by Claude Code. The final diff was reviewed once more by Claude Fable 5.2, and the points that held were fixed. So the same model family found the problems, wrote the fixes and reviewed them: the tests and the written decisions are the independent part, not the authorship.
- Decisions on what to fix and how: the author of the project (Murilo).

## Result

20 hypotheses and 8 claims in the README were examined.

- 12 confirmed and corrected: H2, H3, H4, H5, H6, H8, H9, H10, H12, H13, H15, H17.
- 3 where the documentation is silent and Ajar used to say "no": now "unknown", with the reason in the evidence: H7, H18, H19.
- 2 not modeled, listed under "Not modeled" in the README, with no test: H16, H20.
- 3 discarded (below), and one left as it is on purpose (`default_push_state` for maintain).
- 2 README sentences corrected: "Unknown never counts as safe" and "fixed rules based on GitHub's documentation".

The 13 failing tests written first (as expected failures, commit b001b38) are now ordinary passing tests. The controls written in phase 1 (the same configuration answers correctly when the path really is closed or open) have equivalents among the `control` tests of the new modules.

## One line per hypothesis

Confidence is the reviewer's, checked against the documentation. "Medium" means the documentation does not state the behaviour outright and the reading of its wording is the basis; the fix goes in the cautious direction.

- H2. Setting "Allow GitHub Actions to create and approve pull requests" was never read. Source: GitHub changelog 2022-05-03 and the Actions settings page ("Managing GitHub Actions settings for a repository"). Verdict: confirmed, medium. Fix: the setting is read only when a pull request approval is required; if it is on or could not be read, a rule that revalidates approvals gives "unknown", not "no". A recording made before this change (no such key) keeps the old answer. Tests: `test_review_2026_12_approval.py` (`test_h02_*`), `test_review_2026_12_followup.py` (`H02SimulatedRuleTests`).
- H3. "Dismiss stale reviews" is not "require approval of the most recent reviewable push". Source: "Available rules for rulesets" and "About protected branches". Verdict: confirmed, medium. Fix: only the last-push approval makes landing without approval "no"; dismissing stale reviews alone gives "yes" (someone else's open pull request is a precondition). `ajar apply` already installs both settings. Tests: `test_h03_*` in `test_review_2026_12_approval.py`; `tests/test_ajar.py` (`test_dismiss_stale_alone_does_not_stop_landing`).
- H4. Moving an existing tag also fires `push: tags`; only `creation` was checked. Source: "Available rules for rulesets" (restrict creations and restrict updates are separate rules). Verdict: confirmed, medium (the documentation does not classify a tag move outright). Fix: a `push` trigger on tags is "no" only if creation is blocked and either no tag exists or updates are blocked too; tags not read gives "unknown". Tests: `test_h04_*` in `test_review_2026_12_triggers.py`.
- H5. One probe name stood for a whole pattern. Source: "Creating rulesets for a repository" (a ruleset applies only to refs that match). Verdict: confirmed, high. Fix: wildcard filters are tried with several names and the most open result wins; "blocked" needs proof that one ruleset covers the whole pattern, otherwise "unknown"; `push_branches` follows the same rule. Tests: `test_h05_*`.
- H6. Python `fnmatch` lets `*` cross `/`; GitHub's rulesets do not. Source: "Creating rulesets for a repository", "Using fnmatch syntax". Verdict: confirmed, high for `*`, medium for a bare `**`. Fix: ref patterns are matched with path semantics (`*` and `?` stay inside one segment, `**/` crosses directories, a bare `**` behaves like `*`); the "covers every name" test needs `**/*`. Tests: `test_h06_*`, and the existing `tests/test_environment_lock.py` cases updated to say so.
- H7. An `update` rule was counted as blocking creation of a branch. Source: "Available rules for rulesets" is silent on creation. Verdict: documentation silent. Fix: update-only gives "unknown". Test: `test_h07_*`.
- H8. Required status checks alone were treated as stopping a direct push. Source: "About protected branches" (a commit that already passed the checks can be pushed directly). Verdict: confirmed, medium-high. Fix: checks alone give "unknown"; checks plus reviews, a push restriction, `update` or a merge queue stay "no". Tests: `test_h08_*`.
- H9. Team, GitHub App and deploy key bypass actors were ignored. Source: "Creating rulesets for a repository" (bypass list) and the REST rulesets page (`actor_type`). Verdict: confirmed, medium. Fix: any bypass actor that is not a repository role, other than the organization admins, gives "unknown" (an allowlist: a type nobody knows today also gives "unknown"); a matching role bypass still wins. The classic push list with teams and apps is not modeled (see the README). Tests: `test_h09_*`, `H09AllowlistTests`.
- H10. `workflow_run` was not among the events a triage role can set off. Source: "Events that trigger workflows" (`workflow_run` runs on the default branch and can read secrets). Verdict: confirmed, high that the path exists; whether a fork pull request is allowed to run depends on a setting that is not read. Fix: a credentialed `workflow_run` workflow gives triage "unknown", never "no". Tests: `H10WorkflowRunTests`.
- H12. The workflow token with write permission was never a credential. Source: "Automatic token authentication". Verdict: confirmed as a design question; decision: a job whose `permissions:` grants a write scope counts as a write through a workflow (not as a read of secrets), only when the job has no other credential. A workflow with no `permissions:` block is not counted (the repository default is not modeled; listed in the README). Tests: `H12WorkflowTokenTests`.
- H13. Triage `read_repo_secrets` was a constant "no", and the note said the run uses default-branch code. Source: "Secure use" (pull_request_target, untrusted checkout). Verdict: confirmed, high. Fix: a `pull_request_target`, `workflow_run` or `issue_comment` job that checks out the pull request head and has any credential gives triage "unknown" for secrets; with a write token, also for pushing, tags and releases; the note is dropped in that case. Without a head checkout the answer stays "no". Tests: `H13HeadCheckoutTests`, `H13BroadeningTests`.
- H15. `secrets[expression]` was invisible. Source: the contexts page is silent on dynamic names; the basis is the project rule that what cannot be resolved is not "no". Verdict: confirmed by the project's own rule. Fix: a dynamic secret name is a credential. Tests: `H15DynamicSecretTests`.
- H17. `on: create` also fires for a new branch. Source: "Events that trigger workflows" (`create`: branch or tag). Verdict: confirmed, high. Fix: a `create` trigger also evaluates creating a branch, as a separate kind of path that feeds release automation and credentialed runs but not "fire workflows by creating a tag". Tests: `test_h17_*`, `H17CreateKindTests`.
- H18. `overwrite_environment_secrets` was "no" when no secret is stored. Source: "Using secrets" (an environment secret takes precedence over a repository secret of the same name); who may add one is not documented, and it was seen for write and maintain in a test on an organization. Verdict: documentation silent. Fix: environments that exist and hold no secret give "unknown" (organization and personal account); no environment at all stays "no". Tests: `H18EnvironmentSecretTests`, `H18PersonalOwnerTests`.
- H19. Required reviewers counted as a gate on private repositories. Source: "Managing environments for deployment" (reviewers only for public repositories on Free, Pro and Team). Verdict: documentation silent on a stored rule that the plan ignores. Fix: gated only on a public repository; private or internal gives "unknown". Tests: `H19ReviewersPlanTests`.
- H16. OIDC from the role's own workflow. Source: "About security hardening with OpenID Connect". Verdict: real omission, not a wrong answer for any capability Ajar claims. No code, no test; listed under "Not modeled".
- H20. Self-hosted runners. Source: "Secure use". Same as H16.

## Discarded, with the reason

- H1 (the role approves a pull request opened from a second account of its own): out of the model, which calculates one person per role. Not "documentation silent".
- H11 (`pull_request_target` workflows on other branches): the documentation says the event runs in the context of the default branch of the base repository, which contradicts the hypothesis for github.com. The reviewer remembered different behaviour on older GitHub Enterprise Server versions; Ajar is not tested there. Workflows on other branches are still not read (README, "Not modeled").
- H14 (a default-branch workflow runs the caller's code inside an environment): same class as H13. The `pull_request_target`, `workflow_run` and `issue_comment` forms are now covered by the H13 fix; the `workflow_dispatch` form with a chosen ref is not.
- Left as it is on purpose: `default_push_state` says "yes" for maintain on any classic-protected branch, which the roles table supports and which may be too cautious in practice (a wrong "yes", not a wrong "no"). It was not changed because the right rule is not simple to state without a test on a real repository.

## Found in the review of the fixes, not fixed

The second review pass (of the diff) raised points that were real but outside the decided scope, or already present before. They stay open and are on the "Not modeled" list or here:

- A push to a branch that already exists (including the default branch, through an unfiltered `on: push` or `branches: ['**']`) is measured only against rules about creating branches. Not a regression: the old code gave the same answer.
- A workflow with no `permissions:` block is not counted as holding a write token (the repository default is not used).
- An environment that a job references but that does not exist yet is created by GitHub on first use; Ajar answers "no" for replacing its secrets.
- A ruleset exclusion pattern that does not compile is treated as "does not match".
- On a private repository where the plan ignores environment rules, an environment secret is still "gated" in `secret_analysis` while `job_gate` says "open" (existing behaviour).

## What did not change

- The recorded demo outputs, the site's saved reports and `ajar demo` are byte-identical to before. New reads happen only where they decide an answer, and a recording that lacks the new key keeps the old answer.
- The published evidence (the predicted-vs-real tables and the 200-repository totals) was not regenerated.
- The 282-mutation analysis was not rerun for this change.

## Cost

Claude Fable 5.2 through the API, in US dollars, from the project's own ledger:

- Finding hypotheses and reviewing the first tests: 4.24.
- Fixes: 3.88 for the three patches that were used, 1.09 for the second pass, 1.51 for the review of the diff.
- Wasted calls: 3.07 (one answer cut at the output limit) and 1.06 (a call that went to another model by mistake and came back empty).
- Total for this review: 14.85.
