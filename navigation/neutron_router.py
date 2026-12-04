"""Starling's own neutron-star route plotter: the backup for when Spansh is down or can't plot.

It reads a small list of neutron stars (made by tools/build_neutron_list.py, file data/neutron_stars.csv.gz:
name,x,y,z) and finds the route with the fewest jumps, using a neutron supercharge (4x or 6x your range)
wherever one helps. Nothing here needs the internet. If the list file isn't there, it simply does nothing."""
import array
import csv
import gzip
import heapq
import json
import math
import os
import threading
import time

import numpy as np

from core.paths import DATA_DIR

LIST_FILE = DATA_DIR / "neutron_stars.csv.gz"
MAX_EXPANSIONS = 300000          # give up rather than freeze on a hopeless search
MAX_SECONDS = 20.0               # ...or when it has been thinking too long
MAX_CORRIDOR = 300000            # most stars the search looks at: only those in a band around the straight line
HEURISTIC_WEIGHT = 2.2           # >1 makes the search lean toward the goal: a little less perfect, far faster (always finished in tests)
REFINE_WEIGHT = 1.5              # the careful second pass leans less, so it finds shorter routes but can be slow
REFINE_SECONDS = 3.0             # a second, more careful pass may use up to this long (it keeps the better route)
REFINE_ONLY_IF_QUICK = 0.5       # ...and only runs when the first pass was this fast (in tests, a slow first pass meant the second never finished)
FAR_ARRIVAL = 3000.0             # a neutron star further than this from where you arrive costs extra (light seconds)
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


def _cache_path(path):
    text = str(path)
    for suffix in (".csv.gz", ".gz", ".csv"):
        if text.endswith(suffix):
            return text[:-len(suffix)] + ".cache.npz"
    return text + ".cache.npz"


def _read_cache(path):
    """The ready-made binary copy of the list, if it is there and newer than the csv. Loads in about a second."""
    cache = _cache_path(path)
    try:
        source = os.stat(str(path))
        with np.load(cache, allow_pickle=False) as data:
            if int(data["size"]) != source.st_size or int(data["mtime"]) != int(source.st_mtime):
                return None
            scoop = data["scoop"] if "scoop" in data.files else np.zeros(len(data["xyz"]), dtype=np.uint16)     # copies made before 0.96.187 have none
            return data["blob"].tobytes(), data["offsets"], data["xyz"], data["arrival"], scoop
    except (OSError, ValueError, KeyError, EOFError):
        return None


def _write_cache(path, blob, offsets, xyz, arrival, scoop):
    try:
        source = os.stat(str(path))
        temp = _cache_path(path) + ".tmp.npz"
        np.savez(temp, blob=np.frombuffer(blob, dtype=np.uint8), offsets=offsets, xyz=xyz, arrival=arrival, scoop=scoop,
                 size=source.st_size, mtime=int(source.st_mtime))
        os.replace(temp, _cache_path(path))
    except OSError:
        pass                          # no cache is fine: it is only a speed-up


def _read_compact(path):
    """(names blob, name offsets, coordinates, arrival distances, scoop distances) from the list file. Compact: millions of stars in about 175 MB.
    scoop = light seconds to the nearest scoopable star in the same system (7th column of the list, 0 = none or not known)."""
    empty = (b"", np.zeros(1, dtype=np.int64), np.zeros((0, 3), dtype=np.float32), np.zeros(0, dtype=np.float32), np.zeros(0, dtype=np.uint16))
    if not os.path.exists(str(path)):
        return empty
    cached = _read_cache(path)
    if cached is not None:
        return cached
    blob, offsets, coords, arrival, scoop = bytearray(), array.array("q"), array.array("f"), array.array("f"), array.array("H")
    complete = True
    try:
        with gzip.open(str(path), "rt", encoding="utf-8", newline="") as handle:
            for row in csv.reader(handle):
                try:
                    x, y, z = float(row[1]), float(row[2]), float(row[3])
                except (IndexError, ValueError):
                    continue          # header or damaged row
                try:
                    far = float(row[5])
                except (IndexError, ValueError):
                    far = float("nan")                  # older lists have no arrival distance
                try:
                    near = min(65535, max(0, int(round(float(row[6])))))
                except (IndexError, ValueError):
                    near = 0                            # older lists have no scoop distance
                offsets.append(len(blob))
                blob += row[0].encode("utf-8") + b"\n"
                coords.extend((x, y, z))
                arrival.append(far)
                scoop.append(near)
    except (OSError, EOFError):
        complete = False              # keep what was read, but do not save it as the ready-made copy
    offsets.append(len(blob))
    offsets_np = np.frombuffer(offsets, dtype=np.int64)
    coords_np = np.frombuffer(coords, dtype=np.float32).reshape(-1, 3)
    arrival_np = np.frombuffer(arrival, dtype=np.float32)
    scoop_np = np.frombuffer(scoop, dtype=np.uint16)
    if complete and len(coords_np):
        _write_cache(path, bytes(blob), offsets_np, coords_np, arrival_np, scoop_np)
    return bytes(blob), offsets_np, coords_np, arrival_np, scoop_np


def warm_up(path=None):
    """Start reading the list in the background, so it is ready by the time a plot needs it."""
    threading.Thread(target=shared_router, args=(path,), name="neutron-list", daemon=True).start()


class NeutronRouter:
    def __init__(self, stars=None, path=None):
        self.last_stats = {}
        self._path = None
        if stars is not None:
            blob, offsets, coords, arrival, scoop = bytearray(), [], [], [], []
            for row in stars:
                name, pos = row[0], row[1]
                offsets.append(len(blob))
                blob += str(name).encode("utf-8") + b"\n"
                coords.append(pos)
                arrival.append(row[2] if len(row) > 2 else float("nan"))
                scoop.append(int(row[3]) if len(row) > 3 and row[3] else 0)
            offsets.append(len(blob))
            self._blob = bytes(blob)
            self._offsets = np.array(offsets, dtype=np.int64)
            self._xyz = np.array(coords, dtype=np.float32).reshape(-1, 3)
            self._arrival = np.array(arrival, dtype=np.float32)
            self._scoop = np.array(scoop, dtype=np.uint16)
        else:
            self._path = path or LIST_FILE
            self._blob, self._offsets, self._xyz, self._arrival, self._scoop = _read_compact(self._path)

    @property
    def ready(self):
        return len(self._xyz) > 0

    def __len__(self):
        return len(self._xyz)

    @property
    def has_scoop_data(self):
        """True when the list was built with the 'nearest scoopable star in the system' column (tools/build_neutron_list.py, 0.96.187+)."""
        return len(self._scoop) == len(self._xyz) and bool(len(self._scoop)) and bool(self._scoop.any())

    def scoop_ls(self, index):
        """Light seconds from arrival to the nearest scoopable star in this star's system, or None (none there, or not known)."""
        try:
            value = int(self._scoop[index])
        except (IndexError, ValueError):
            return None
        return value or None

    def scoop_ls_of(self, name):
        """scoop_ls for a star found by name (None when it is not in the list, or has no scoopable companion)."""
        text = " ".join(str(name or "").split())
        if not text or not self._blob or not self.has_scoop_data:
            return None
        at = self._blob.find(b"\n" + text.encode("utf-8") + b"\n")
        if at >= 0:
            i = int(np.searchsorted(self._offsets, at + 1, side="right")) - 1
        elif self._blob.startswith(text.encode("utf-8") + b"\n"):
            i = 0
        else:
            return None
        return self.scoop_ls(i)

    def companions_near(self, pos, radius, max_ls, limit=40):
        """Neutron stars within radius ly of pos that have a scoopable star within max_ls light seconds in their system:
        [{"system", "x", "y", "z", "ls", "neutron"}], nearest first. Works offline (needs the scoop column)."""
        if not self.has_scoop_data:
            return []
        p = np.array(pos, dtype=np.float32)
        near = np.nonzero((np.abs(self._xyz[:, 0] - p[0]) <= radius) & (np.abs(self._xyz[:, 1] - p[1]) <= radius)
                          & (np.abs(self._xyz[:, 2] - p[2]) <= radius) & (self._scoop > 0) & (self._scoop <= max_ls))[0]
        if not len(near):
            return []
        d = np.sqrt(((self._xyz[near] - p) ** 2).sum(axis=1))
        keep = np.nonzero((d > 0) & (d <= radius))[0]
        order = keep[np.argsort(d[keep])][:limit]
        return [{"system": self.name_of(int(near[k])), "x": float(self._xyz[near[k]][0]), "y": float(self._xyz[near[k]][1]),
                 "z": float(self._xyz[near[k]][2]), "ls": int(self._scoop[near[k]]), "neutron": True, "star": "N"} for k in order]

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
        """{sector name: sector index}, learned from the list the first time it is needed (about 10 seconds), then saved beside the list."""
        if getattr(self, "_sectors", None) is None:
            from navigation.system_names import Sectors, learn_sectors
            saved = self._read_sectors()
            if saved is not None:
                self._sectors = Sectors(saved)
            else:
                self._sectors = learn_sectors((self.name_of(i), tuple(float(v) for v in self._xyz[i])) for i in range(len(self._xyz)))
                self._write_sectors()
        return self._sectors

    def _sectors_file(self):
        return _cache_path(self._path)[:-len(".cache.npz")] + ".sectors.json" if self._path else None

    def _read_sectors(self):
        target = self._sectors_file()
        try:
            source = os.stat(str(self._path))
            with open(target, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            if data.get("size") != source.st_size or data.get("mtime") != int(source.st_mtime):
                return None
            return {k: (tuple(v) if v else None) for k, v in data["table"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None

    def _write_sectors(self):
        target = self._sectors_file()
        if not target:
            return
        try:
            source = os.stat(str(self._path))
            with open(target + ".tmp", "w", encoding="utf-8") as handle:
                json.dump({"size": source.st_size, "mtime": int(source.st_mtime),
                           "table": {k: (list(v) if v else None) for k, v in self._sectors.items()}}, handle)
            os.replace(target + ".tmp", target)
        except OSError:
            pass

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

    def route(self, start_name, start, dest_name, dest, jump_range, supercharge=4, refine=True):
        """Waypoints in the same shape Spansh gives: [{"system","neutron","jumps","distance_left","x","y","z"}].

        A quick search first (it leans toward the goal). If refine is on and there is time, a second, more careful search
        runs and the route with fewer jumps wins. last_stats says what happened."""
        if not self.ready:
            raise LocalRouteError("I have no neutron star list.")
        if jump_range <= 0:
            raise LocalRouteError("I don't know your jump range.")
        mult = 6 if int(supercharge) == 6 else 4
        boosted = jump_range * mult
        total = dist(start, dest)
        keep = self._corridor(start, dest, total)
        pts = self._xyz[keep]                                   # the stars we search among
        far = self._arrival[keep] if len(self._arrival) == len(self._xyz) else np.full(len(keep), np.nan, dtype=np.float32)
        cell = boosted
        keys = np.floor(pts / cell).astype(np.int64)
        order = np.lexsort((keys[:, 2], keys[:, 1], keys[:, 0]))
        keys, pts_sorted, keep_sorted, far_sorted = keys[order], pts[order], keep[order], far[order]
        first = np.ones(len(keys), dtype=bool)
        first[1:] = (keys[1:] != keys[:-1]).any(axis=1)
        starts = np.nonzero(first)[0]
        ends = np.append(starts[1:], len(keys))
        grid = {tuple(keys[s]): (s, e) for s, e in zip(starts.tolist(), ends.tolist())}
        goal = np.array(dest, dtype=np.float32)

        def around(p, radius):
            """(sorted-index array, distance array) of the stars within radius of p."""
            span = int(radius // cell) + 1
            if span > 2:                          # a wide look (hopping a gap): measure everything once, it is quicker than visiting every cell
                d = np.sqrt(((pts_sorted - np.array(p, dtype=np.float32)) ** 2).sum(axis=1))
                idx = np.nonzero((d > 0) & (d <= radius))[0]
                return idx, d[idx]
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

        def arrival_cost(i):
            """Extra cost (in jumps) of a neutron star that is a long way from where you arrive. Unknown = free."""
            value = float(far_sorted[i])
            if value != value or value <= FAR_ARRIVAL:
                return 0.0
            return min(1.0, (value - FAR_ARRIVAL) / 27000.0)

        def neighbours(here, boost):
            """(next node, jumps) for each place worth going to. Hops over empty space when no star is near."""
            radius = boosted if boost else jump_range * 3
            idx, d = around(here, radius)
            here_left = dist(here, dest)
            options = [(int(i), jumps_for(float(x), jump_range, boost) + 0.01 + arrival_cost(int(i))) for i, x in zip(idx, d)]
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
                            options.append((int(idx[g]), jumps_for(float(d[g]), jump_range, boost) + 0.01 + arrival_cost(int(idx[g]))))
                        progress = True
            return options

        def search(weight, seconds):
            """(chain of nodes, expansions) or raises LocalRouteError."""
            began, best, came, count = time.monotonic(), {-1: 0.0}, {}, 0
            heap = [(weight * total / boosted, 0.0, -1)]
            while heap:
                _, cost, node = heapq.heappop(heap)
                if cost > best.get(node, 1e18):
                    continue
                if node == -2:
                    break
                count += 1
                if count > MAX_EXPANSIONS or time.monotonic() - began > seconds:
                    raise LocalRouteError("That route was too big for me to work out.")
                here = position(node)
                boost = boosted if node >= 0 else None
                options = neighbours(here, boost)
                options.append((-2, jumps_for(dist(here, dest), jump_range, boost)))
                for nxt, step in options:
                    new = cost + step
                    if new < best.get(nxt, 1e18):
                        best[nxt], came[nxt] = new, node
                        heapq.heappush(heap, (new + weight * dist(position(nxt), dest) / boosted, new, nxt))
            if -2 not in came and start_name.casefold() != dest_name.casefold():
                raise LocalRouteError("I couldn't find a way there.")
            chain, node = [], -2
            while node != -1:
                chain.append(node)
                node = came[node]
            chain.reverse()
            return chain, count

        def build(chain):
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

        began = time.monotonic()
        chain, count = search(HEURISTIC_WEIGHT, MAX_SECONDS)
        route = build(chain)
        quick = (sum(w["jumps"] for w in route), time.monotonic() - began)
        self.last_stats = {"quick_jumps": quick[0], "quick_seconds": round(quick[1], 2), "refined": False, "stars_searched": int(len(keep))}
        left = REFINE_SECONDS if refine else 0.0
        if refine and quick[1] < REFINE_ONLY_IF_QUICK:
            try:
                better, more = search(REFINE_WEIGHT, left)
                alt = build(better)
                jumps = sum(w["jumps"] for w in alt)
                self.last_stats.update(refined=True, refined_jumps=jumps, refined_seconds=round(time.monotonic() - began, 2))
                if jumps < quick[0]:
                    route = alt
            except LocalRouteError:
                pass                  # the careful pass ran out of time: keep the quick answer
        self.last_stats["jumps"] = sum(w["jumps"] for w in route)
        return route

    @staticmethod
    def _wp(name, p, neutron, jumps, left):
        return {"system": name, "neutron": bool(neutron), "jumps": int(jumps), "distance_left": round(left, 2),
                "x": p[0], "y": p[1], "z": p[2]}
