"""Times every test file and prints the slowest ones. Run: python tools/time_tests.py
Used to decide which test files go in the slow set (tests/slow_files.txt)."""
import subprocess, sys, time, pathlib
root = pathlib.Path(__file__).resolve().parent.parent
rows = []
for f in sorted((root / "tests").glob("test_*.py")):
    t = time.time()
    subprocess.run([sys.executable, "-m", "unittest", f"tests.{f.stem}"], cwd=root, capture_output=True)
    rows.append((time.time() - t, f.name))
rows.sort(reverse=True)
for sec, name in rows[:25]:
    print(f"{sec:7.1f}s  {name}")
print(f"total {sum(r[0] for r in rows):.0f}s")
