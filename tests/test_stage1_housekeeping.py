"""Stage 1 housekeeping: pinned libraries, the gentle code check, the fast test set, and no new silent errors outside the UI."""
import ast
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SKIP = {"core/crash.py", "core/timing.py", "core/gpu_init.py", "launcher/launcher.py", "core/move_home.py"}


class Pins(unittest.TestCase):
    def test_every_library_has_an_upper_limit(self):
        for line in (ROOT / "requirements.txt").read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or line in ("tzdata", "inno-kokoro"):
                continue
            self.assertIn("<", line, f"{line} has no upper version limit")

    def test_torch_range_allows_the_version_on_the_graphics_card_build(self):
        self.assertRegex((ROOT / "requirements.txt").read_text(), r"torch>=2\.6,<3")


class CodeCheck(unittest.TestCase):
    def test_ci_runs_the_code_check_and_config_exists(self):
        self.assertIn("ruff check", (ROOT / ".github/workflows/starling.yml").read_text())
        self.assertIn("F82", (ROOT / "ruff.toml").read_text())


class FastTests(unittest.TestCase):
    def test_slow_list_names_real_files(self):
        for line in (ROOT / "tests/slow_files.txt").read_text().splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                self.assertTrue((ROOT / "tests" / f"{line}.py").exists(), line)


class NoSilentErrors(unittest.TestCase):
    def test_non_ui_broad_excepts_leave_a_debug_line(self):
        silent = []
        for p in ROOT.rglob("*.py"):
            rel = p.relative_to(ROOT).as_posix()
            if rel.startswith(("tests/", "tools/", "ui/", ".")) or rel in SKIP:
                continue
            try:
                tree = ast.parse(p.read_text())
            except SyntaxError:
                continue
            for n in ast.walk(tree):
                if (isinstance(n, ast.ExceptHandler) and (n.type is None or getattr(n.type, "id", "") == "Exception")
                        and len(n.body) == 1 and isinstance(n.body[0], (ast.Pass, ast.Continue))
                        and n.body[0].lineno != n.lineno):
                    silent.append(f"{rel}:{n.lineno}")
        self.assertEqual(silent, [], "add a log.debug line to these silent excepts")


if __name__ == "__main__":
    unittest.main()
