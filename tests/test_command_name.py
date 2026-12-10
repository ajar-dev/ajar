"""The command shown in suggestions ("For a live read: ...", "$ ... check", "To revert: ... undo") is one that works
on the system in use: `python -m ajar` on Windows (ajar.exe can be blocked, the scripts folder is often not on
PATH), the installed command elsewhere, and the running Python by name when run as a module."""
import contextlib
import io
import unittest
from unittest import mock

from ajar import cli

found = lambda name: f"/usr/bin/{name}"
missing = lambda name: None


class CommandNameTests(unittest.TestCase):
    def test_windows_always_uses_python_dash_m(self):
        for argv0 in ("C:\\Users\\a\\Scripts\\ajar.exe", "ajar", "C:\\x\\ajar\\__main__.py", "-c", ""):
            self.assertEqual(cli.command_name(argv0, "win32", "C:\\Python312\\python.exe", found), "python -m ajar")

    def test_installed_command_elsewhere(self):
        for platform in ("linux", "darwin"):
            self.assertEqual(cli.command_name("/home/a/.ajar/bin/ajar", platform, "/usr/bin/python3", found), "ajar")

    def test_module_run_uses_the_running_python_when_path_finds_it(self):
        for argv0 in ("/x/ajar/__main__.py", "-c", ""):
            self.assertEqual(cli.command_name(argv0, "linux", "/usr/bin/python3.12", found), "python3.12 -m ajar")
            self.assertEqual(cli.command_name(argv0, "darwin", "/opt/homebrew/bin/python3", found), "python3 -m ajar")

    def test_module_run_falls_back_to_python3_when_path_does_not_find_it(self):
        self.assertEqual(cli.command_name("/x/__main__.py", "linux", "/tmp/venv/bin/python", missing), "python3 -m ajar")
        self.assertEqual(cli.command_name("/x/__main__.py", "linux", "", found), "python3 -m ajar")

    def test_demo_and_help_use_it(self):
        with mock.patch.object(cli, "_prog", return_value="python -m ajar"):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(cli.main(["demo"]), 0)
        text = out.getvalue()
        self.assertIn("For a live read: python -m ajar check OWNER/REPO", text.splitlines()[0])
        self.assertIn("$ python -m ajar check ajar-dev/demo-sandbox", text)
        self.assertNotIn("python3", text)


if __name__ == "__main__":
    unittest.main()
