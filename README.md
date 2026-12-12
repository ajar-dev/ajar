# Ajar

Submitted to GenHacks 2026 · Project page: https://devpost.com/software/ajar-ybsvoq · Video (3 min): https://youtu.be/XGh3-Wd4ysc · Live demo: https://ajar-b57eed4.deployxa.online

Before an open source maintainer gives someone access, Ajar shows what each GitHub role could actually do in that repository, recommends the smallest role and the protections to add first, and uses AI to point out patterns seen in past takeovers in the access request, without judging the person.

## Quick start (60 seconds)

Windows (PowerShell):

```
python -m pip install --user https://github.com/ajar-dev/ajar/archive/refs/heads/main.zip
python -m ajar demo        # the check before and after the fix, from recorded data: no network, no token
python -m ajar check OWNER/REPO    # a live read of any public repository
```

(If `python` does not exist, use `py`.)

macOS / Linux:

```
python3 -m venv ~/.ajar && ~/.ajar/bin/pip install https://github.com/ajar-dev/ajar/archive/refs/heads/main.zip
~/.ajar/bin/ajar demo      # the check before and after the fix, from recorded data: no network, no token
~/.ajar/bin/ajar check OWNER/REPO  # a live read of any public repository
```

No git or pipx needed. If you use pipx: `pipx install https://github.com/ajar-dev/ajar/archive/refs/heads/main.zip`. The rest of this page writes the command as `ajar`; on Windows, write `python -m ajar` instead.

A token is optional: with the GitHub CLI logged in (`gh auth login`), Ajar uses it; otherwise it uses `GITHUB_TOKEN` if set, or reads public data with no token (60 requests per hour; settings only admins can see are listed as unknown).

## The problem

Maintainers are often overworked volunteers, and requests like "can I get commit rights to help?" arrive all the time. Saying yes is usually the kind thing to do, but it is hard to know what a role really allows once workflows, secrets and release automation are involved.

In 2024, a backdoor was found in XZ Utils, a small compression library used by most Linux systems. It had been planted by a contributor who spent about two years earning the trust of a tired solo maintainer, helped by other accounts pushing for a new co-maintainer, until they were given release rights.

## What Ajar does

- Reads the repository's configuration and works out what triage, write and maintain can do there in practice: push, merge, tags, releases, workflows that use a secret.
- Recommends the smallest role for the request, and what to change before a bigger role is safe.
- Reads the conversation where someone asks for access and points out patterns seen in past takeovers (urgency, pile-on pressure, asking for release rights with no history). It talks about the request, never about who wrote it.
- Changes nothing on its own. `ajar apply` can add the recommended protections, but only after the maintainer reads the plan and types an exact confirmation, and every apply can be undone. The maintainer decides.

Real output on one of the demo repositories, where a release workflow uses a publishing secret:

```
$ ajar check ajar-dev/demo-autorelease
ajar-dev/demo-autorelease: write covers prepare-release but reaches credentials with no approval
  step; recommended now: triage.

WHAT EACH ROLE CAN DO HERE
  no role (any account): pull requests from a fork; reviews and comments
  triage: organize issues and pull requests
  write, beyond triage: push, direct push to main, merge, landing code with no approval, version
    tags, releases, swapping release assets, release automation with a credential, reading secrets,
    overwriting secrets
  maintain: same as write here
  admin: everything, including settings and secrets

RECOMMENDED NOW: triage
  Smallest role that covers the request: write; move to it after applying the required changes
  - required: move DEMO_PUBLISH_TOKEN to an environment with a required reviewer and prevent
    self-review, and make .github/workflows/release.yml#publish use that environment
PROTECTIONS for write (simulated; nothing was changed): add a default branch ruleset (pull request
  with 1 approval); add a tag ruleset for v*; turn on immutable releases
RESIDUAL RISK (write, all changes applied): write can still publish a new GitHub Release with assets
  using a tag outside v* or one that exists, and the assets need not match the code; replace a
  secret stored in the release environment, without reading it.
COULD NOT READ: nothing from the endpoints this tool uses

Evidence for each line (file:line, endpoints, docs) and the full report: add --details.
```

In plain words: give triage now; give write only after the secret sits behind an environment that needs a reviewer's approval.

## Install

Requirements: Python 3.10+. Optional: the [GitHub CLI](https://cli.github.com/) (`gh`), logged in with your own account (`gh auth login`), to read private repositories and settings that need admin, and for `apply`/`undo`. Without it, `check` reads with `GITHUB_TOKEN` (or `GH_TOKEN`) if set, or with no token.

See the quick start above (Windows, or macOS / Linux). With pipx:

```
pipx install https://github.com/ajar-dev/ajar/archive/refs/heads/main.zip
```

or, from a local copy:

```
python3 -m venv .venv && . .venv/bin/activate && pip install -e .
```

The package is `ajar-cli`; the command is `ajar`. For new AI analyses (`review --live`), install the extra: `pip install -e ".[ai]"`.

## Use

```
ajar demo                                      # recorded scenario, offline (add --details for the evidence)
ajar check OWNER/REPO                          # short report
ajar check OWNER/REPO --intent review-only     # the task: prepare-release (default) or review-only
ajar check OWNER/REPO --details                # full report, with the evidence for each line
ajar check OWNER/REPO --json                   # complete result as JSON (docs/json-output.md)

ajar review https://github.com/OWNER/REPO/issues/123   # analysis of the access request
ajar review request.txt                                # or a text file, or - for stdin
```

`review` without `--live` only replays recorded answers and sends nothing. With `--live` it calls Claude, which needs your own API key in `~/.config/genhacks/env` as `GENHACKS_ANTHROPIC_KEY=...` (chmod 600). Output format: `docs/review-output.md`.

## Apply with approval

`ajar apply` adds the protections that `ajar check` recommends for the repository, and nothing else. It needs a repository admin's `gh` login.

```
ajar apply OWNER/REPO --plan   # show exactly what would be done; changes nothing
ajar apply OWNER/REPO          # show the plan, then ask you to type: apply OWNER/REPO
ajar undo FILE                 # revert one apply; asks you to type: undo OWNER/REPO
```

- The plan lists one change at a time: what changes, which risk in the report it closes, the API call (method and path), and whether it can be undone. Items already in place are skipped and listed as skipped.
- What it can add: a ruleset `ajar: protect default branch` (changes only by pull request with 1 approval, old approvals dismissed on push, the last push approved by someone else), a ruleset `ajar: protect release tags` (version tags cannot be created, moved or deleted), and an environment `release` with you as required reviewer and self-review prevented, deployable only from the protected refs: the default branch and the version tags (GitHub cannot mix "protected branches only" with tag rules, so they are named one by one). In both rulesets only the admin role can bypass (an admin can change rulesets anyway); write and maintain cannot.
- Immutable releases is asked separately, after the rest, with its own typed confirmation (`immutable`): turning it off later does not unlock releases published while it was on. Saying no leaves the rest applied.
- Anything other than the exact text cancels, and there is no flag to skip the question. If the account is not an admin, nothing is changed.
- It never edits workflow files and never reads, copies or moves a secret. At the end it lists the manual steps (recreate the secret in the environment, point the job at it, delete the old secret) and writes a suggested workflow patch to a local file for you to review; it never applies the patch.
- Every apply writes an undo file outside the repository (`~/.local/state/ajar/undo/OWNER-REPO-<time>.json`, readable only by you) before each next call, and prints the undo command. If a call fails, it stops there, keeps the undo file with what was already done and shows how to revert it.
- `undo` reverts only what that apply created or changed: it deletes the rulesets it created (not one renamed since), puts back the previous settings of what it changed, removes the branch and tag rules it added to an existing environment, and deletes the environment it created (with its rules) only if it holds no secret by then; if it cannot list the environment's secrets, it leaves the environment as it is.
- After applying, it runs the check again and shows what changed in the report, and why anything still open stays open (for example, the job does not use the environment yet).
- Exit codes: 0 done (or `--plan`), 1 cancelled, 9 not an admin, 10 a call failed (the undo file is kept); the others as in `check` (`docs/json-output.md`).

## Ajar watch (a GitHub Action)

`ajar check` needs someone to run it. Ajar watch runs it for you and opens **one issue** when what triage, write or maintain can do changes (for example: "Write: publish a release with your secret — was NO, now YES"). With no change it does nothing. It only reads settings; it never changes them.

Copy [`examples/ajar-watch.yml`](examples/ajar-watch.yml) to `.github/workflows/ajar-watch.yml`:

```yaml
on:
  branch_protection_rule:
  push: { branches: [main], paths: [".github/workflows/**"] }
  schedule: [{ cron: "17 6 * * *" }]
  workflow_dispatch:
permissions: { contents: read, issues: write }
jobs:
  watch:
    runs-on: ubuntu-latest
    steps:
      - uses: ajar-dev/ajar@<commit-sha>   # full 40-character SHA of a commit you reviewed
```

- **Pin the Action to a commit SHA: `uses: ajar-dev/ajar@<commit-sha>`.** A branch or tag can be moved to different code later; a SHA cannot. The Action installs Ajar from its own checkout, so the SHA fixes the version of the Action and of Ajar together (nothing is downloaded from `main`).
- **Token: only the workflow's own `GITHUB_TOKEN`, with `contents: read` and `issues: write`.** Do not store an admin token as a repository secret for this or anything like it: anyone with Write can add a workflow of their own that reads that secret, which is exactly the kind of reach Ajar warns about. The Action has no secrets and its example workflow does not use any.
- **What it can't read shows as NOT READ, never as safe.** `GITHUB_TOKEN` cannot see settings only an admin can read (for example the details of a classic branch protection or the secret lists), so those items appear as NOT READ, and a change from or to NOT READ is reported as a change. For the complete picture, an admin still runs `ajar check OWNER/REPO` locally.
- **When it runs:** a branch protection rule is created, edited or deleted; a workflow file is pushed to your default branch; once a day; and by hand. GitHub has no workflow event for a collaborator being added or for rulesets and environments, so the daily run is what catches those. It is not real time.
- **The last result** is kept as a hidden line (statuses only, no names, no evidence) in the body of the issue the Action opened. The first run opens that issue and closes it; a change adds a comment with the difference, refreshes the body and reopens it. Anyone who can edit issues can edit that line, so treat the issue as a notice, not as a record.
- It does not check out code, does not run on `pull_request_target` and does not run anyone's code: it reads settings through the API. By default it installs the copy of Ajar that came with the Action; `ajar-source` is an optional input to install something else.
- **An alarm, not a lock.** Anyone with Write can edit the state issue (including its hidden line) or push a workflow of their own that does the same, and so can silence or fake this Action. It tells an honest maintainer that something changed; it does not stop anyone, and it is not evidence against someone who has Write. Keep the real protections (rulesets, environments) as the lock.
- It speaks only about settings, never about who changed them (the audit log does that).

## How it works

Two parts, and only one uses AI:
- The repository check is code, not AI: it reads the configuration and works out what each role can reach.
- The AI reads only the access request, never the repository. Three AIs answer on their own and the code counts the votes.

`ajar demo` replays the video's scenario offline. `ajar check` reads any public repository live, and your own private ones with your `gh` login.

- Reading: `check` and `review` send only GET requests: through `gh api` with your own `gh` login, or, for `check` without it, straight to GitHub's API with `GITHUB_TOKEN`/`GH_TOKEN` or with no token; only `apply` and `undo` write, after the typed confirmation, and only to rulesets, environments and the immutable releases setting of that one repository. It reads the repository, workflow files, rulesets, branch protection and environments. Ajar never sees or stores your token.
- Calculation, no AI: fixed rules decide what each role reaches, and every line has evidence (a workflow file and line, an API endpoint or a docs page). Most rules come from GitHub's documentation; a few come from tests on real repositories (for example the numeric ids of base roles as bypass actors, and the effect of a push restriction on merging), and where the documentation is silent the rule takes the cautious reading and the evidence says so. Protections are simulated to show what each one would change.
- AI: only in `review`. The conversation is sent to Claude; when it comes from GitHub, accounts are replaced by "Participant N". The answer must use a fixed list of 7 signals, each quoted excerpt must appear in the conversation, and answers with words that judge a person are rejected.
- 3-AI panel (precomputed, `data/precomputed/panel/`): Claude Opus 5.5, GPT-5.6 Sol (called directly at OpenAI) and Gemini 4 Argon (called through OpenRouter, pinned to Google AI Studio / Google Vertex with fallbacks off) each read the same request alone, with the same frozen instructions. A signal is shown only when at least 2 of them report it; the attention level is the one at least 2 gave, otherwise "no agreement". Agreeing is not the same as being right. The website never calls an AI live. `review --provider gpt|gemini` uses keys `GENHACKS_OPENAI_KEY` and `GENHACKS_OPENROUTER_KEY`.

## Experimental: file check

The same 3 AIs can also be asked which files in a change deserve a careful look (`ajar.review.core.review_files`; not a command and not on the website yet). In a small blind test with 8 files (3 with a planted problem, 5 normal), the panel flagged 3 of 3 and 0 of 5. Alone, Claude declined 2 files and Gemini raised 1 false alarm; a declined file still counts as needing review. A test this small is not a general measure of accuracy. Only the votes are in the repository (`data/precomputed/panel/mode2-blind.json`); the files and the answer key are not.

## How is this different from OpenSSF Scorecard?

Scorecard gives a repository an overall security score. Ajar answers a narrower question: what could this person do with this role in this repository, and what should change before you grant it.

## Honest limits

- Unknown is the aim, not a guarantee: anything Ajar tried to read and could not is listed and treated as a risk. Some inputs are not read or not modeled at all (see "Not modeled" below), and for those Ajar can still answer "no" when the honest answer is "unknown". An outside review in 2026-12 tested 20 hypotheses of this kind; 12 were confirmed and corrected, and 3 more now answer "unknown" ([`docs/evidence/adversarial-review-2026-12.md`](docs/evidence/adversarial-review-2026-12.md)).
- Ajar does not understand locks written as a script inside a workflow (for example, a step that checks who started the run). It only sees what GitHub itself enforces: rulesets, branch protection and environments.
- On someone else's repository, without admin access, several reads come back as unknown (branch protection details, secret lists, Actions settings). The report marks them "needs admin to read".
- With no token, GitHub allows 60 requests per hour. A small repository takes about 20; a large one can run out. Then the check does not stop: what it could not read is marked "API limit", stays unknown, and the report says how to read the rest (`gh auth login` or `GITHUB_TOKEN`).
- Read and admin are not calculated. The report covers triage, write and maintain; admin is a fixed line.
- The file check is experimental and was tested on 8 files only.
- It is not a vulnerability scanner. It looks at access and configuration, not at the code.
- It sees only what the GitHub API shows your account; organization settings and other people's secrets are usually out of reach.
- The AI results on the website are precomputed 3-AI panel answers (`web/site/data/panel.json`, built by `tools/build_site_panel.py` from `data/precomputed/panel/`), not generated live. Agreement is not proof.

## Not modeled

Things Ajar does not read or does not calculate. An answer of "no" does not cover them:

- OpenID Connect trust: a workflow of the role's own that mints a cloud token is not calculated, and the trust policy on the cloud side is not read.
- Self-hosted runners: `runs-on` is not read, so code that runs on a persistent runner with its own credentials is not counted.
- The repository's default permission for the workflow token: a workflow with no `permissions:` block is not counted as holding a write token.
- Existing branches: a push to a branch that already exists (including the default branch, through an unfiltered `on: push`) is not measured against creation rules; only new branches and tags are.
- Workflows on branches other than the default branch, CODEOWNERS contents and Dependabot secrets.
- Teams and apps on a classic push restriction, and what a person given a role could do through a team or app named as a ruleset bypass actor (the answer is "unknown", not a calculation).
- Anything written as a script inside a workflow (for example, a step that checks who started the run).
- `ajar apply` simulations assume that GitHub Actions cannot approve pull requests, because that setting is read only when a real approval rule already exists.

## Evidence

What the claims rest on, with the data and a command for each, is in [`docs/evidence/`](docs/evidence/): a test of Ajar's answers against what GitHub allowed for a second account, on two repositories, a read-only measurement of 200 public repositories (anonymized), the 3-AI panel on 40 real access requests (aggregates only), and the evidence levels from real-world to experimental.

From a copy of this repository:

```
python3 -m unittest discover -s tests -t .                  # the test suite, no network
python3 docs/evidence/200_repos_totals.py --check           # recompute the 200-repository totals from the CSV
python3 docs/evidence/predicted_vs_real_summary.py          # recount predicted vs real
python3 docs/evidence/panel_cases_summary.py                # recount the saved panel answers
```

## Built with

- AI tools used in development: Claude Code (writing and testing the code), Claude Opus (`claude-opus-5-5`) via the Anthropic API for the access request analysis.
- Libraries and tools: Python, PyYAML, the Anthropic Python SDK and httpx (optional, for `review --live`), the OpenAI and OpenRouter HTTP APIs (panel), GitHub CLI (`gh`), FastAPI and uvicorn (optional, for the website's server).

## License

MIT, see [LICENSE](LICENSE). The fonts in `web/site/assets/fonts/` keep their own SIL Open Font License (the `OFL-*.txt` files next to them).
