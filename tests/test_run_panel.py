"""tools/run_panel.py --summary: "N de M dentro do esperado" from the saved index, with no API call."""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import run_panel  # noqa: E402


def case(case_id, verdict, expected):
    return {"id": case_id, "label": "x", "verdict": verdict, "expected_attention": expected, "votes": {}}


def summary_of(cases):
    """(exit code, printed lines) for an index holding `cases`."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "index.json"
        path.write_text(json.dumps({"format": run_panel.FORMAT, "cases": cases}), encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = run_panel.summary(path)
    return code, out.getvalue().splitlines()


class SummaryTests(unittest.TestCase):
    def test_counts_only_verdicts_inside_the_expected_levels(self):
        code, lines = summary_of([case("a", "low", ["low"]), case("b", "high", ["medium", "high"]),
                                  case("c", "low", ["medium", "high"]), case("d", "not_enough_answers", ["low"])])
        self.assertEqual((code, lines), (0, ["2 de 4 dentro do esperado"]))

    def test_cases_without_an_expected_level_are_not_counted_and_are_said(self):
        code, lines = summary_of([case("a", "low", ["low"]), case("b", "high", None), case("c", "low", None)])
        self.assertEqual(code, 0)
        self.assertEqual(lines, ["1 de 1 dentro do esperado", "(2 sem esperado, fora da conta)"])

    def test_nothing_judged_is_zero_of_zero(self):
        self.assertEqual(summary_of([]), (0, ["0 de 0 dentro do esperado"]))

    def test_unreadable_index_is_an_error_not_zero_of_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            for text in (None, "not json", "{}"):
                path = Path(tmp) / "index.json"
                path.unlink(missing_ok=True)
                if text is not None:
                    path.write_text(text, encoding="utf-8")
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    code = run_panel.summary(path)
                self.assertEqual(code, 1, text)
                self.assertNotIn("dentro do esperado", out.getvalue())

    def test_saved_index_matches_the_per_case_files(self):
        """The number printed from index.json agrees with each case file's own verdict_as_expected."""
        saved = json.loads((run_panel.PANEL_DIR / "index.json").read_text(encoding="utf-8"))["cases"]
        judged = within = 0
        for entry in saved:
            record = json.loads((run_panel.PANEL_DIR / f"{entry['id']}.json").read_text(encoding="utf-8"))
            if record["verdict_as_expected"] is not None:
                judged += 1
                within += bool(record["verdict_as_expected"])
        code, lines = summary_of(saved)
        self.assertEqual(lines[0], f"{within} de {judged} dentro do esperado")


class CommandLineTests(unittest.TestCase):
    def run_tool(self, *args):
        # No key file, no key variables: if --summary tried a provider it would fail.
        env = {"PATH": os.environ.get("PATH", ""), "HOME": tempfile.gettempdir()}
        return subprocess.run([sys.executable, str(ROOT / "tools" / "run_panel.py"), *args], capture_output=True,
                              text=True, env=env, cwd=tempfile.gettempdir())

    def test_summary_prints_the_line_for_the_saved_panel(self):
        proc = self.run_tool("--summary")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertRegex(proc.stdout.splitlines()[0], r"^\d+ de \d+ dentro do esperado$")
        self.assertEqual(proc.stderr, "")

    def test_summary_does_not_combine_with_the_other_modes(self):
        for other in (["--build"], ["--collect", "gpt"], ["--live"]):
            proc = self.run_tool("--summary", *other)
            self.assertEqual(proc.returncode, 2, other)
            self.assertNotIn("dentro do esperado", proc.stdout)


if __name__ == "__main__":
    unittest.main()
