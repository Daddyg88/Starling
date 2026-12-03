"""The one-click neutron list builder: Windows line endings, never overwrites the old list until the new one is finished."""
import unittest
from pathlib import Path

BAT = Path(__file__).resolve().parent.parent / "run_build_neutron_list.bat"


class NeutronListBat(unittest.TestCase):
    def test_windows_line_endings(self):
        data = BAT.read_bytes()
        self.assertIn(b"\r\n", data)
        self.assertNotIn(b"\n", data.replace(b"\r\n", b""))

    def test_builds_a_new_file_and_swaps_it_in_last(self):
        text = BAT.read_text()
        self.assertIn("neutron_stars.new.csv.gz", text)
        self.assertLess(text.index("build_neutron_list.py"), text.index("move /y"))
        self.assertIn("csv.gz.old", text)                   # the old list is kept
        self.assertIn("errorlevel 1", text)                 # a failed build swaps nothing in

    def test_a_stopped_build_exits_with_an_error(self):
        from tools import build_neutron_list as build
        self.assertIn("stopped", build.STATE)
        self.assertIn("sys.exit(2)", Path(build.__file__).read_text())

    def test_finds_the_installed_python(self):
        text = BAT.read_text()
        self.assertIn("..\\.venv\\Scripts\\python.exe", text)


if __name__ == "__main__":
    unittest.main()
