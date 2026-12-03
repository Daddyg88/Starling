"""Starling's own neutron-star route plotter: the backup for when Spansh is down or can't plot.

It reads a small list of neutron stars (made by tools/build_neutron_list.py, file data/neutron_stars.csv.gz:
name,x,y,z) and finds the route with the fewest jumps, using a neutron supercharge (4x or 6x your range)
wherever one helps. Nothing here needs the internet. If the list file isn't there, it simply does nothing."""
import array
import csv
import gzip
import heapq
import math
import os
import time

import numpy as np

from core.paths import DATA_DIR

LIST_FILE = DATA_DIR / "neutron_stars.csv.gz"
MAX_EXPANSIONS = 300000          # give up rather than freeze on a hopeless search
MAX_SECONDS = 25.0               # ...or when it has been thinking too long
MAX_CORRIDOR = 300000            # most stars the search looks at: only those in a band around the straight line
HEURISTIC_WEIGHT = 1.6           # >1 makes the search lean toward the goal: a little less perfect, far faster
MAX_BRIDGE = 3200.0              # longest hop over empty space, in light years (the galaxy has gaps with no neutron stars)


class LocalRouteError(Exception):
    pass


def dist(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def load_list(path=None):
    """[(name, (x, y, z))] from the list file, or [] when there is no usable file."""
    path = path or LIST_FILE
    if not os.path.exists(str(path)):
        return []
    out = []
    try:
        with gzip.open(str(path), "rt", encoding="utf-8", newline="") as handle:
            for row in csv.reader(handle):
                try:
                    out.append((row[0], (float(row[1]), float(row[2]), float(row[3]))))
                except (IndexError, ValueError):
                    continue          # header or damaged row
    except (OSError, EOFError):
        return out
    return out


def jumps_for(distance, jump_range, boosted_range=None):
    """Jumps to cover a distance: the first one may be boosted (from a neutron star)."""
    if boosted_range is None or distance <= jump_range:
        return max(1, math.ceil(distance / jump_range - 1e-9))
    if distance <= boosted_range:
        return 1
    return 1 + math.ceil((distance - boosted_range) / jump_range - 1e-9)


_CACHE = {}


def shared_router(path=None):
    """One loaded router for the whole run (the big list takes a few seconds to read, so only do it once)."""
    path = path or LIST_FILE
    try:
        stamp = os.path.getmtime(str(path))
    except OSError:
        return NeutronRouter([])
    cached = _CACHE.get(str(path))
    if cached is None or cached[0] != stamp:
        cached = (stamp, NeutronRouter(path=path))
        _CACHE.clear()
        _CACHE[str(path)] = cached
    return cached[1]


def _read_compact(path):
    """(names blob, name offsets, coordinates) from the list file. Compact: millions of stars in about 150 MB."""
    blob, offsets, coords = bytearray(), array.array("q"), array.array("f")
    if not os.path.exists(str(path)):
        return bytes(blob), np.zeros(0, dtype=np.int64), np.zeros((0, 3), dtype=np.float32)
    try:
        with gzip.open(str(path), "rt", encoding="utf-8", newline="") as handle:
            for row in csv.reader(handle):
                try:
                    x, y, z = float(row[1]), float(row[2]), float(row[3])
                except (IndexError, ValueError):
                    continue          # header or damaged row
                offsets.append(len(blob))
                blob += row[0].encode("utf-8") + b"\n"
                coords.extend((x, y, z))
    except (OSError, EOFError):
        pass                          # keep what was read
    offsets.append(len(blob))
    return bytes(blob), np.frombuffer(offsets, dtype=np.int64), np.frombuffer(coords, dtype=np.float32).reshape(-1, 3)


class NeutronRouter:
    def __init__(self, stars=None, path=None):
        if stars is not None:
            blob, offsets, coords = bytearray(), [], []
            for name, pos in stars:
                offsets.append(len(blob))
                blob += str(name).encode("utf-8") + b"\n"
                coords.append(pos)
            offsets.append(len(blob))
            self._blob = bytes(blob)
            self._offsets = np.array(offsets, dtype=np.int64)
            self._xyz = np.array(coords, dtype=np.float32).reshape(-1, 3)
        else:
            self._blob, self._offsets, self._xyz = _read_compact(path or LIST_FILE)

    @property
    def ready(self):
        return len(self._xyz) > 0

    def __len__(self):
        return len(self._xyz)

    def name_of(self, i):
        return self._blob[self._offsets[i]:self._offsets[i + 1] - 1].decode("utf-8", "replace")

    def find(self, name):
        """(x, y, z) of a star in the list by name, or None. The name must be spelled the way the game spells it."""
        text = " ".join(str(name or "").split())
        if not text:
            return None
        for variant in (text, text.title(), text.upper()):
            at = self._blob.find(b"\n" + variant.encode("utf-8") + b"\n") if self._blob else -1
            if at >= 0:
                i = int(np.searchsorted(self._offsets, at + 1, side="right")) - 1
            elif self._blob.startswith(variant.encode("utf-8") + b"\n"):
                i = 0
            else:
                continue
            return tuple(float(v) for v in self._xyz[i])
        return None

    def sectors(self):
        """{sector name: sector index}, learned from the list the first time it is needed (a few seconds)."""
        if getattr(self, "_sectors", None) is None:
            from navigation.system_names import learn_sectors
            self._sectors = learn_sectors((self.name_of(i), tuple(float(v) for v in self._xyz[i])) for i in range(len(self._xyz)))
        return self._sectors

    def locate(self, name):
        """(x, y, z) of a system: from the list by name, else worked out from the name itself. None if neither works."""
        found = self.find(name)
        if found is not None:
            return found
        from navigation.system_names import decode
        guess = decode(name, self.sectors())
        return guess[0] if guess else None

    def _corridor(self, start, dest, total):
        """Indexes of the stars in a band around the straight line start -> dest (the only stars worth looking at)."""
        a = np.array(start, dtype=np.float32)
        ab = np.array(dest, dtype=np.float32) - a
        length2 = float(ab @ ab) or 1.0
        width = max(1200.0, total * 0.12)
        while True:
            rel = self._xyz - a
            t = np.clip((rel @ ab) / length2, 0.0, 1.0)
            off = rel - t[:, None] * ab
            keep = np.nonzero((off * off).sum(axis=1) <= width * width)[0]
            if len(keep) <= MAX_CORRIDOR or width < 150.0:
                return keep
            width *= 0.7

    def route(self, start_name, start, dest_name, dest, jump_range, supercharge=4):
        """Waypoints in the same shape Spansh gives: [{"system","neutron","jumps","distance_left","x","y","z"}]."""
        if not self.ready:
            raise LocalRouteError("I have no neutron star list.")
        if jump_range <= 0:
            raise LocalRouteError("I don't know your jump range.")
        mult = 6 if int(supercharge) == 6 else 4
        boosted = jump_range * mult
        total = dist(start, dest)
        keep = self._corridor(start, dest, total)
        pts = self._xyz[keep]                                   # the stars we search among
        cell = boosted
        keys = np.floor(pts / cell).astype(np.int64)
        order = np.lexsort((keys[:, 2], keys[:, 1], keys[:, 0]))
        keys, pts_sorted, keep_sorted = keys[order], pts[order], keep[order]
        first = np.ones(len(keys), dtype=bool)
        first[1:] = (keys[1:] != keys[:-1]).any(axis=1)
        starts = np.nonzero(first)[0]
        ends = np.append(starts[1:], len(keys))
        grid = {tuple(keys[s]): (s, e) for s, e in zip(starts.tolist(), ends.tolist())}
        goal = np.array(dest, dtype=np.float32)

        def around(p, radius):
            """(sorted-index array, distance array) of the stars within radius of p."""
            span = int(radius // cell) + 1
            cx, cy, cz = (int(math.floor(v / cell)) for v in p)
            chunks = []
            for dx in range(-span, span + 1):
                for dy in range(-span, span + 1):
                    for dz in range(-span, span + 1):
                        hit = grid.get((cx + dx, cy + dy, cz + dz))
                        if hit:
                            chunks.append(np.arange(hit[0], hit[1]))
            if not chunks:
                return np.zeros(0, dtype=np.int64), np.zeros(0)
            idx = np.concatenate(chunks)
            d = np.sqrt(((pts_sorted[idx] - np.array(p, dtype=np.float32)) ** 2).sum(axis=1))
            ok = (d > 0) & (d <= radius)
            return idx[ok], d[ok]

        def position(node):
            return start if node == -1 else dest if node == -2 else tuple(float(v) for v in pts_sorted[node])

        def neighbours(node, here, boost):
            """(next node, jumps) for each place worth going to. Hops over empty space when no star is near."""
            radius = boosted if boost else jump_range * 3
            idx, d = around(here, radius)
            here_left = dist(here, dest)
            options = [(int(i), jumps_for(float(x), jump_range, boost) + 0.01) for i, x in zip(idx, d)]
            progress = bool(len(idx)) and bool(np.any(np.sqrt(((pts_sorted[idx] - goal) ** 2).sum(axis=1)) < here_left - 0.25 * boosted))
            reach = radius
            while not progress and reach < MAX_BRIDGE:               # a gap: look further out for the next stars
                reach = min(reach * 2, MAX_BRIDGE)
                idx, d = around(here, reach)
                if len(idx):
                    left = np.sqrt(((pts_sorted[idx] - goal) ** 2).sum(axis=1))
                    good = np.nonzero(left < here_left - 0.25 * boosted)[0]
                    if len(good):
                        cost = np.array([jumps_for(float(d[g]), jump_range, boost) for g in good]) + left[good] / boosted
                        for g in good[np.argsort(cost)[:5]]:
                            options.append((int(idx[g]), jumps_for(float(d[g]), jump_range, boost) + 0.01))
                        progress = True
            return options

        began, best, came, heap, count = time.monotonic(), {-1: 0.0}, {}, [(total / boosted, 0.0, -1)], 0
        while heap:
            _, cost, node = heapq.heappop(heap)
            if cost > best.get(node, 1e18):
                continue
            if node == -2:
                break
            count += 1
            if count > MAX_EXPANSIONS or time.monotonic() - began > MAX_SECONDS:
                raise LocalRouteError("That route was too big for me to work out.")
            here = position(node)
            boost = boosted if node >= 0 else None
            options = neighbours(node, here, boost)
            options.append((-2, jumps_for(dist(here, dest), jump_range, boost)))
            for nxt, step in options:
                new = cost + step
                if new < best.get(nxt, 1e18):
                    best[nxt], came[nxt] = new, node
                    heapq.heappush(heap, (new + HEURISTIC_WEIGHT * dist(position(nxt), dest) / boosted, new, nxt))
        if -2 not in came and start_name.casefold() != dest_name.casefold():
            raise LocalRouteError("I couldn't find a way there.")
        chain, node = [], -2
        while node != -1:
            chain.append(node)
            node = came[node]
        chain.reverse()
        out = [self._wp(start_name, start, False, 0, total)]
        previous = -1
        for node in chain:
            p = position(node)
            name = dest_name if node == -2 else self.name_of(int(keep_sorted[node]))
            d = dist(position(previous), p)
            jumps = jumps_for(d, jump_range, boosted if previous >= 0 else None)
            out.append(self._wp(name, p, node >= 0, jumps, dist(p, dest)))
            previous = node
        return out

    @staticmethod
    def _wp(name, p, neutron, jumps, left):
        return {"system": name, "neutron": bool(neutron), "jumps": int(jumps), "distance_left": round(left, 2),
                "x": p[0], "y": p[1], "z": p[2]}
