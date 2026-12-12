# Evidence

What Ajar claims, what backs each claim, and how much weight it deserves. Everything here can be rechecked from this repository, except where a row says it cannot.

No repository that belongs to someone else is named in this folder: no name, owner, link, description, language, date or exact star count. Stars appear only as bands.

## Evidence levels

| Level | What it is | Item | Files | Check it |
|---|---|---|---|---|
| Real world | The real GitHub API on a real repository, written to by a second account | Predicted vs real: 102 capability checks; 85 of the 88 that could be decided matched at test time, 3 mismatches were found and fixed | [predicted-vs-real.md](predicted-vs-real.md), [predicted-vs-real.csv](predicted-vs-real.csv) | `python3 docs/evidence/predicted_vs_real_summary.py` |
| Real world | A second repository with a different configuration, predictions committed before it existed | Predicted vs real: 138 checks; 119 of the 124 that could be decided matched at test time, 5 mismatches (4 of them on a classic push restriction that Ajar did not model yet, fixed afterwards; one answered "unknown"). Both repositories together: 204 of 212 | [predicted-vs-real-2.md](predicted-vs-real-2.md), [predicted-vs-real-2.csv](predicted-vs-real-2.csv), [planned-2/](planned-2) | `python3 docs/evidence/predicted_vs_real_summary.py` |
| Real world | Real public repositories, read only | 200 repositories: 197 can publish a release, 156 can reach a credential, 71 can push to the default branch, all without approval (lower bounds) | [200-repos.md](200-repos.md), [200-repos-anonymized.csv](200-repos-anonymized.csv) | `python3 docs/evidence/200_repos_totals.py --check` |
| Real world | 40 real public requests for access, read by the 3-AI panel | 11 flagged medium, 29 low, 0 high. This is how often the panel flags, not how often it is right: no human reading of the flagged ones yet | [panel-real-requests.md](panel-real-requests.md) | Aggregates only; the messages are not published, so it cannot be rerun |
| Real world (1 case) | A merged pull request that cites an Ajar finding | The pull request description says: "This follows a finding of Ajar" (immutable releases were off). It was merged on 2026-11-11, and the same change went into two sibling repositories. The author of Ajar had contributed reviews to this project before. We only report what the description says: nothing here says how the maintainer used Ajar | [PR 148](https://github.com/home-mandate/spec/pull/148), [PR 44](https://github.com/home-mandate/spec-ts/pull/44), [PR 152](https://github.com/home-mandate/ha-home-mandate/pull/152) | Open the links, or `gh api repos/home-mandate/spec/pulls/148 --jq .body` |
| Controlled | Unit and integration tests, no network | The whole suite passes | [`tests/`](../../tests) | `python3 -m unittest discover -s tests -t .` (the web server tests need `pip install -e '.[server]'`, otherwise they are skipped) |
| Controlled | An outside review by another model (Claude Fable 5.2, no project context), checked against the public documentation | 20 hypotheses: 12 confirmed and corrected, 3 now answer "unknown", 2 listed as not modeled, 3 discarded; each with its test | [adversarial-review-2026-12.md](adversarial-review-2026-12.md) | `python3 -m unittest tests.test_review_2026_12_triggers tests.test_review_2026_12_approval tests.test_review_2026_12_credentials tests.test_review_2026_12_followup` |
| Controlled | Mutation analysis: the code is broken on purpose and the tests must notice | 282 mutations, all detected (measured on 2026-12-04) | [`tests/mutation_check.py`](../../tests/mutation_check.py) | `python3 tests/mutation_check.py` (slow; needs the server extra) |
| Controlled | The 3-AI panel on cases with a written expectation | 30 of 30 inside the expectation. 27 of the 30 are examples written for the project, so this measures little | [data/precomputed/panel/](../../data/precomputed/panel) | `python3 docs/evidence/panel_cases_summary.py` |
| Experimental | File check: which files of a change deserve a careful look | 8 files (3 with a planted problem, 5 normal): the panel flagged 3 of 3 and 0 of 5. Alone, Claude declined 2 and Gemini flagged 1 normal file. Too small to be a measure of accuracy | [docs/mode2-blind-test.md](../mode2-blind-test.md) | `python3 docs/evidence/panel_cases_summary.py` (votes; the answer key is not public, only its hash) |

How to read the levels:

- Real world: the thing measured is real GitHub, not something we made up. It still has limits, written next to each result.
- Controlled: we built the situation, so it shows that the code does what we meant, not that it is right about the world.
- Experimental: a first look, too small to rely on.

## Limits that apply to all of it

- Unknown is the aim: what Ajar tried to read and could not is never counted as safe. "Not confirmed" is a result, and the 200-repository totals are lower bounds for that reason. Some inputs are not read at all; an outside review of 2026-12 listed them and the answers that were wrong ([adversarial-review-2026-12.md](adversarial-review-2026-12.md)); the remaining ones are under "Not modeled" in the main README.
- The second-account tests ran against two repositories we control, with fake secrets and workflows that publish nothing. Ajar does not read the CODEOWNERS file; only the ruleset parameter.
- The 200 repositories are only those with a release workflow, on one day (2026-11-29).
- The panel's agreement is not proof that the panel is right.
