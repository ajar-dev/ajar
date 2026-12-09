# 200 public repositories: what Write can reach

Ajar's read-only check was run on 200 randomly sampled public GitHub repositories that publish releases from GitHub Actions. This page gives the method and the per-repository results, with every repository anonymized. You can recompute the totals from the CSV in one command.

- Data: [`200-repos-anonymized.csv`](200-repos-anonymized.csv) (one row per repository)
- Script: [`200_repos_totals.py`](200_repos_totals.py) (Python standard library only)
- Check: `python3 docs/evidence/200_repos_totals.py --check`

## Totals (role Write, no admin on any of the repositories)

| What Write could do without approval | Repositories | Share |
|---|---|---|
| Publish a GitHub Release | 197 of 200 | 98.5% |
| Reach a secret or credential (read a secret, or run a workflow that uses one) | 156 of 200 | 78.0% |
| Push straight to the default branch | 71 of 200 | 35.5% |

These are lower bounds. Everything the check could not confirm from public data is counted as "not confirmed", never as safe. With a token that has no admin rights, "no" almost never appears for the push question: when a branch has a rule (for example "require a pull request"), the list of who may skip it is only visible to admins, so the answer stays "not confirmed".

Values in the CSV:

- `yes`: the check found a path that needs no approval.
- `no`: the check found that the role cannot.
- `not_confirmed`: something needed to decide could not be read (for example, protection details visible only to admins).
- `not_shown`: the value was left out of that row on purpose (see "Anonymization"). It is never a `yes`.

Columns: `create_github_release`, `push_default_branch` and `reach_credential` (`reach_credential` is yes if the role can read a repository secret from a new workflow on a new branch, or run an existing workflow that uses a credential, OIDC included; otherwise not confirmed if either was unreadable; otherwise no).

## How the sample was drawn

- Date: 2026-11-29 (readings between 14:55 and 16:00 UTC), Ajar 0.2.0, `ajar check OWNER/REPO --json`, read-only, with an ordinary GitHub account that had no admin rights on any of the repositories.
- Search: `is:public fork:false archived:false pushed:>2026-08-01`, plus a star band.
- Star bands (four, 50 repositories each): 100-999, 1,000-4,999, 5,000-19,999 and 20,000 or more. The labels in the CSV are `100-999`, `1k-4.9k`, `5k-20k` and `>20k`.
- Drawing:
  - the two lower bands: creation days drawn at random between 2008-01-01 and 2026-11-28, each drawn day taken whole (no day had more than 100 repositories), so every repository has the same chance;
  - the two upper bands: the whole population, enumerated by creation-date ranges (6,260 and 1,807 repositories);
  - candidates of each band were shuffled with a fixed seed and checked in that order until 50 had a release workflow.
- Fixed seeds: `20261129` (base) and derived strings per band and purpose.
- Inclusion: a workflow file in `.github/workflows` of the default branch with at least one release signal: a `release` trigger; `push` with `tags`; `gh release create` or `gh release upload`; semantic-release, goreleaser or jreleaser; or a release action from a fixed list.
- Exclusion: forks, archived repositories, repositories not pushed since 2026-08-01, repositories without a release workflow. Nothing was excluded after the check ran.
- Funnel: 9,070 candidates, 409 checked, 331 with workflows, 200 with a release workflow, 200 in the sample.
- Owners: 134 organizations and 66 personal accounts.
- Execution: 200 checks, one at a time, 0 read failures, 4,537 API calls, about 61 minutes.
- Repeatability: 10 repositories drawn at random were read again 17 to 60 minutes later; every status and every decision came out the same.

## Checked by hand, without the tool

20 of the 200 were also judged without Ajar: the raw API data and workflow files were read by two AI agents that did not see Ajar's output, and one more AI pass re-judged each disagreement. This was not a human review.

- Release creation: 20 correct, 0 wrong.
- Direct push to the default branch: 5 correct, 0 wrong, 15 could not be decided from public data (Ajar also said "not confirmed" on those 15).
- Secrets or credentials: 15 correct, 0 wrong, 5 could not be decided.
- No bug was found in the code. One naming issue: `run_release_automation = yes` can come from a job that uses a secret on a release event without publishing anything.

## Anonymization

The repository names, owners, URLs, descriptions, languages, dates and exact star counts are not published, and neither are the 20 hand-checked repositories. Nothing in this folder lets you look a repository up.

- Row order is shuffled; the `id` is not the sampling order.
- Stars appear only as one of the four bands.
- Two fields that were measured are not in the CSV at all, because together with the others they made too many rows rare: the owner type (organization or personal) and `run_release_automation`.
- Rare rows: for every row, the CSV was checked so that its published values match at least 5 of the 200 real rows. 16 rows did not, and were treated by leaving one value out (`not_shown`): 9 rows without `reach_credential`, 3 without `create_github_release`, and 4 without `stars_band`. Only values that were not `yes` were ever left out, so the three totals above still come out exactly.

## What this does and does not show

- It shows what the configuration of public repositories allows a Write collaborator to do, read from the GitHub API. It does not test it by writing: write tests are in [predicted-vs-real.md](predicted-vs-real.md).
- The `reach_credential` answers assume GitHub Actions is enabled. The check cannot read that setting without admin, and the repositories have active workflows, but it was not verified.
- The sample covers only repositories with a release workflow, on one day. It is not all public repositories, and configurations change.
- The names are not published, so you cannot rerun exactly these 200. You can rerun the method on any repository: `ajar check OWNER/REPO`.
