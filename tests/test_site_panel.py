"""web/site/data/panel.json: built from the saved 3-AI panel by tools/build_site_panel.py, kept up to date,
limited to the cases the site shows, and with nothing from the mode 2 files test."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_site_panel  # noqa: E402


class SitePanelTests(unittest.TestCase):
    def test_committed_file_is_up_to_date(self):
        self.assertEqual(build_site_panel.OUT.read_text(encoding="utf-8"), build_site_panel.render(build_site_panel.build()),
                         "run python3 tools/build_site_panel.py")

    def test_only_site_cases_with_saved_levels_and_votes(self):
        data = build_site_panel.build()
        records = data["examples"] + data["history"]
        self.assertEqual([r["id"] for r in records], list(build_site_panel.EXAMPLES + build_site_panel.HISTORY))
        for r in records:
            original = json.loads((build_site_panel.PANEL_DIR / f"{r['id']}.json").read_text(encoding="utf-8"))
            self.assertEqual(r["verdict"], original["verdict"])
            self.assertEqual(r["attention_votes"], original["panel"]["attention_votes"])
            for p in r["providers"]:
                self.assertEqual(p["status"], original["providers"][p["id"]]["status"])
                if p["status"] == "analyzed":
                    self.assertEqual(p["attention"], original["providers"][p["id"]]["attention"])

    def test_refusal_is_kept_as_a_refusal(self):
        entry = build_site_panel.provider_entry("claude", {"status": "declined", "model_requested": "claude-opus-5-5",
                                                            "answered_by": "claude-opus-5-5", "error_kind": "refusal"})
        self.assertEqual(entry["status"], "declined")
        self.assertNotIn("attention", entry)
        self.assertEqual(entry["error_kind"], "refusal")

    def test_no_mode2_and_no_historical_text(self):
        data = build_site_panel.build()
        text = json.dumps(data)
        self.assertNotRegex(text, r"(?i)mode2|panel-files|files-v1|Item \d|amostras")
        for r in data["history"]:
            self.assertIsNone(r["request"])


if __name__ == "__main__":
    unittest.main()
