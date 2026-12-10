# Predictions registered before the second test repository existed

Made on 2026-12-09 from Ajar's own `check_snapshot` on a hand-built snapshot of the planned configuration of `ajar-dev/demo-sandbox-2`. No network, no repository yet.

- `planned/predictions.txt`: the prediction per role (light, strict, applied).
- `planned/*.json`: the full output behind it.
- `SHA256SUMS`: hashes of the files above. Check with `sha256sum -c SHA256SUMS`: the last line (`gt/repo2_files.py`, the text of the repository's workflows) refers to a harness file that is not published, so that one line fails here by design; the five `planned/` lines must be OK.
- This commit is dated before the repository was created; the git history is the date proof.
