"""Runs the tests. Usage:
    python tools/run_tests.py fast   - skips the slow files listed in tests/slow_files.txt (about half the time)
    python tools/run_tests.py        - runs everything (same as the full run GitHub does)
Run the full set before every push; the fast set is for quick checks while you work."""
import pathlib, sys, unittest

root = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(root))


def slow_names():
    out = set()
    for line in (root / "tests" / "slow_files.txt").read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.add(line)
    return out


def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item


def main(argv):
    fast = "fast" in argv
    suite = unittest.defaultTestLoader.discover(str(root / "tests"), top_level_dir=str(root))
    skip = slow_names() if fast else set()
    keep = unittest.TestSuite(t for t in flatten(suite) if type(t).__module__.split(".")[-1] not in skip)
    result = unittest.TextTestRunner(verbosity=1).run(keep)
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
