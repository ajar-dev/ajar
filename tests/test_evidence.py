"""docs/evidence: the published data and the scripts that recompute the numbers stay consistent. No network."""
import csv
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "docs" / "evidence"
STATUS = {"yes", "no", "not_confirmed", "not_shown"}
BANDS = {"100-999", "1k-4.9k", "5k-20k", ">20k", "not_shown"}


def run(script, *args):
    return subprocess.run([sys.executable, "-I", str(EVIDENCE / script), *args], capture_output=True, text=True)


class EvidenceTests(unittest.TestCase):
    def rows(self):
        with open(EVIDENCE / "200-repos-anonymized.csv", newline="", encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def test_200_repos_csv_has_only_the_published_columns_and_values(self):
        rows = self.rows()
        self.assertEqual(len(rows), 200)
        self.assertEqual(list(rows[0]), ["id", "stars_band", "create_github_release", "push_default_branch", "reach_credential"])
        self.assertEqual(len({r["id"] for r in rows}), 200)
        for r in rows:
            self.assertIn(r["stars_band"], BANDS)
            for column in ("create_github_release", "push_default_branch", "reach_credential"):
                self.assertIn(r[column], STATUS)

    def test_the_published_totals_are_the_lower_bounds_of_the_write_up(self):
        # the totals of the write-up are lower bounds: the script must reproduce exactly these numbers
        rows = self.rows()
        self.assertEqual(sum(r["create_github_release"] == "yes" for r in rows), 197)
        self.assertEqual(sum(r["reach_credential"] == "yes" for r in rows), 156)
        self.assertEqual(sum(r["push_default_branch"] == "yes" for r in rows), 71)

    def test_totals_script_passes_its_own_check(self):
        out = run("200_repos_totals.py", "--check")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("claim reach_credential: at least 156 -> 156 ok", out.stdout)

    def test_totals_script_fails_when_a_claim_is_not_met(self):
        import tempfile
        rows = self.rows()
        for r in rows:
            if r["reach_credential"] == "yes":
                r["reach_credential"] = "not_confirmed"
                break
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "changed.csv"
            with open(path, "w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
                w.writeheader()
                w.writerows(rows)
            out = run("200_repos_totals.py", "--check", str(path))
        self.assertEqual(out.returncode, 1)
        self.assertIn("FAIL", out.stdout)

    def test_predicted_vs_real_summary_matches_the_text(self):
        out = run("predicted_vs_real_summary.py")
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("matched at test time: 85 of 88", out.stdout)
        self.assertIn("with protection: match 40, mismatch 3, inconclusive 2, not testable 6", out.stdout)

    def test_panel_cases_summary_matches_the_saved_answers(self):
        out = run("panel_cases_summary.py")
        self.assertEqual(out.returncode, 0, out.stdout + out.stderr)
        self.assertIn("30 of 30 cases with an expectation", out.stdout)

    def test_no_account_name_token_or_path_in_the_evidence_folder(self):
        forbidden = ("ajar-test-bot", "ghp" + "_", "github_pat" + "_", "/home/", "gmail" + ".com")
        for path in EVIDENCE.iterdir():
            text = path.read_text(encoding="utf-8")
            for word in forbidden:
                self.assertNotIn(word, text, f"{path.name}: {word}")


if __name__ == "__main__":
    unittest.main()
