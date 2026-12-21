"""Reads shadow-mode logs (freeform_shadow.jsonl, from diagnostics zips) and prints what the guesses look like.
Usage:  python tools/review_shadow.py path/to/freeform_shadow.jsonl [more files...]
It never changes anything. Entries seen in more than one file are counted once."""
import json
import sys


def read(paths):
    seen, rows = set(), []
    for path in paths:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                key = (row.get("time"), row.get("heard"))
                if key not in seen:
                    seen.add(key)
                    rows.append(row)
    return rows


def summary(rows):
    picked = [r for r in rows if r.get("pick")]
    slow = [r for r in rows if (r.get("seconds") or 0) > 5]
    lines = ["%d guesses: %d picked a command, %d said 'none'; %d took more than 5 seconds (slowest %.1f s)."
             % (len(rows), len(picked), len(rows) - len(picked), len(slow), max([r.get("seconds") or 0 for r in rows] or [0]))]
    for row in sorted(rows, key=lambda r: r.get("time") or ""):
        pick = row.get("pick") or {}
        shown = row.get("shown") or []
        lines.append("  %s  heard %r -> %s (%.1f s, %d options shown%s)" % (
            row.get("time"), row.get("heard"), pick.get("id") or "none", row.get("seconds") or 0, len(shown),
            "; shown first: " + shown[0] if shown else ""))
    lines.append("Enough to judge? " + ("yes" if len(rows) >= 30 else "not yet: %d of about 30 needed, so shadow mode stays observe-only." % len(rows)))
    return "\n".join(lines)


if __name__ == "__main__":
    print(summary(read(sys.argv[1:])))
