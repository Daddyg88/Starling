"""Sums up the sub-target experiment (subtarget_experiment.jsonl, from the diagnostics zips).
Usage:  python tools/review_subtarget.py path/to/subtarget_experiment.jsonl [more files...]"""
import json
import sys

from control import subtarget_experiment


def read(paths):
    seen, rows = set(), []
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                key = (row.get("time"), row.get("wanted"), row.get("landed"))
                if key not in seen:
                    seen.add(key)
                    rows.append(row)
    return rows


if __name__ == "__main__":
    print(subtarget_experiment.summary(read(sys.argv[1:])))
