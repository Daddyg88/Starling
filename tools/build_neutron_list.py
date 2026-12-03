"""Make Starling's neutron star list from a Spansh galaxy dump, WITHOUT storing the dump.

Run on your own PC (needs the internet; the dump is ~80 GB but is only streamed through, never saved):
    python tools/build_neutron_list.py https://downloads.spansh.co.uk/galaxy.json.gz
or from a file you already have:
    python tools/build_neutron_list.py galaxy.json.gz
Writes data/neutron_stars.csv.gz (name,x,y,z,id64,arrival,scoop). scoop = light seconds to the nearest star in the same system that a fuel scoop works
on (blank if there is none), so Starling can plan fuel stops that cost no extra jump. Safe to stop with Ctrl+C: it writes what it has so far.
Check Spansh's terms before sharing the result with anyone."""
import csv
import gzip
import json
import re
import sys
import urllib.request

STATE = {"stopped": False}
PREFILTER = b'"Neutron Star"'
SCOOPABLE = re.compile(r"^[OBAFGKM] \(")      # Spansh's star types: "K (Yellow-Orange) Star", "M (Red dwarf) Star", "B (Blue-White super giant) Star"...


def stream(source):
    if str(source).startswith(("http://", "https://")):
        request = urllib.request.Request(source, headers={"User-Agent": "Starling-neutron-list"})
        return gzip.GzipFile(fileobj=urllib.request.urlopen(request, timeout=60))
    return gzip.open(source, "rb")


def scoop_distance(system):
    """Light seconds to the nearest star in this system that a fuel scoop works on, rounded; "" when there is none."""
    near = []
    for body in system.get("bodies") or []:
        if not isinstance(body, dict) or body.get("type", "Star") != "Star":
            continue
        if SCOOPABLE.match(str(body.get("subType") or "")) and isinstance(body.get("distanceToArrival"), (int, float)):
            near.append(body["distanceToArrival"])
    return int(round(min(near))) if near else ""


def neutron_systems(lines):
    """Yield (name, x, y, z, id64, arrival, scoop) for each system line that has a neutron star. One system per line.
    arrival is how far the neutron star is from where you arrive, in light seconds (blank if the dump does not say).
    scoop is how far the nearest scoopable star of the same system is, in light seconds (blank if there is none or the dump does not say)."""
    for line in lines:
        if PREFILTER not in line:                  # cheap test first: almost every line stops here
            continue
        text = line.strip().rstrip(b",")
        if not text.startswith(b"{"):
            continue
        try:
            system = json.loads(text)
            coords = system["coords"]
        except (ValueError, KeyError, TypeError):
            continue
        neutrons = [b for b in system.get("bodies") or [] if isinstance(b, dict) and b.get("subType") == "Neutron Star"]
        if neutrons:
            arrivals = [b["distanceToArrival"] for b in neutrons if isinstance(b.get("distanceToArrival"), (int, float))]
            yield (system.get("name"), coords["x"], coords["y"], coords["z"], system.get("id64", ""),
                   round(min(arrivals), 1) if arrivals else "", scoop_distance(system))


def build(source, out_path, progress=None):
    count = seen = 0
    with gzip.open(out_path, "wt", encoding="utf-8", newline="") as out:
        writer = csv.writer(out)
        counter = {"n": 0}

        def lines():
            for line in stream(source):
                counter["n"] += 1
                if progress and counter["n"] % 1000000 == 0:
                    progress(counter["n"], count)
                yield line
        try:
            for row in neutron_systems(lines()):
                writer.writerow(row)
                count += 1
        except KeyboardInterrupt:
            print("Stopped early; keeping what was found.")
            STATE["stopped"] = True
    return count


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    target = sys.argv[2] if len(sys.argv) > 2 else "data/neutron_stars.csv.gz"
    found = build(sys.argv[1], target, lambda n, c: print("%d million systems read, %d neutron systems so far" % (n // 1000000, c)))
    print("Done: %d neutron systems written to %s" % (found, target))
    if STATE["stopped"]:
        sys.exit(2)          # an incomplete list: the .bat file must not swap it in
