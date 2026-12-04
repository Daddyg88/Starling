"""FUEL STOPS in a plotted neutron route.

A neutron route jumps from neutron star to neutron star, and a neutron star cannot be scooped. On a very long route the tank
runs dry. This module walks along the finished route with a fuel gauge, and where the tank would drop below a safe reserve
it puts one extra stop in front of that neutron star:

    neutron A  ->  FUEL STAR F  ->  neutron B

F is a star you CAN scoop (O B A F G K M). EDSM (a public player-made map, edsm.net) is asked: "which systems within 100 ly of B
have a scoopable main star?". F must be close enough to A (one boosted jump, or a few) and close enough to B (a normal jump).
After F the tank counts as full again.

Nothing here presses a key. If EDSM cannot be reached, or finds nothing, the route is left alone and the plain fuel watch
(navigation/fuel_watch.py) still warns you on the way. The stop is an ordinary waypoint with "scoop": true."""
import json
import logging
import math
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger(__name__)

EDSM_URL = "https://www.edsm.net/api-v1/sphere-systems"
EDSM_MAX_RADIUS = 100          # the most EDSM allows in one sphere search
RESERVE = 0.25                 # never plan to arrive anywhere with less than this share of the tank
GUESS_PER_JUMP = 0.05          # before she has seen a jump: a jump costs about this share of the tank (a tester's ship used ~5%)
FREE_LS = 600                  # a neutron star with a scoopable companion this close (light seconds) counts as a free fuel stop
FREE_BELOW = 0.60              # ...used when the tank is under this share
RADII = (30, 100)              # look close first (a small, quick answer); only widen when nothing close is good enough
MAX_QUERIES = 12               # EDSM questions per route
TIME_BUDGET = 45.0             # seconds for all of them
USER_AGENT = "Starling/ship-companion"


class EdsmError(Exception):
    pass


def dist(a, b):
    return math.sqrt(sum((float(a[i]) - float(b[i])) ** 2 for i in range(3)))


class Edsm:
    """Asks EDSM for scoopable systems around a point. `opener` is only there so tests can fake the internet."""

    def __init__(self, opener=None, timeout=15, tries=2):
        self._open = opener or urllib.request.urlopen
        self.timeout = timeout
        self.tries = tries

    def scoopable_near(self, pos, radius):
        """[{"system", "x", "y", "z", "star"}] for systems within radius of pos whose main star can be scooped."""
        query = urllib.parse.urlencode({"x": pos[0], "y": pos[1], "z": pos[2], "radius": int(min(radius, EDSM_MAX_RADIUS)),
                                        "showPrimaryStar": 1, "showCoordinates": 1})
        request = urllib.request.Request("%s?%s" % (EDSM_URL, query), headers={"User-Agent": USER_AGENT})
        rows, error = None, None
        for _ in range(max(1, self.tries)):                   # EDSM is sometimes slow: one more go before giving up
            try:
                with self._open(request, timeout=self.timeout) as answer:
                    rows = json.loads(answer.read().decode("utf-8"))
                break
            except (urllib.error.URLError, OSError, ValueError, TimeoutError) as caught:
                error = caught
        if rows is None:
            raise EdsmError(str(error))
        if not isinstance(rows, list):
            raise EdsmError("EDSM gave an answer I do not understand")
        found = []
        for row in rows:
            star, coords = row.get("primaryStar") or {}, row.get("coords") or {}
            if not star.get("isScoopable") or not all(k in coords for k in "xyz"):
                continue
            found.append({"system": str(row.get("name")), "x": float(coords["x"]), "y": float(coords["y"]),
                          "z": float(coords["z"]), "star": str(star.get("type") or "")})
        return found


def _pos(waypoint):
    try:
        return (float(waypoint["x"]), float(waypoint["y"]), float(waypoint["z"]))
    except (KeyError, TypeError, ValueError):
        return None


def plan_stops(waypoints, level, capacity, per_jump, jump_range, boost, finder, max_queries=MAX_QUERIES, budget=TIME_BUDGET, companion=None):
    """Returns (new waypoints, [names of the stops added], why) where why is "" or a short note about a stop she could not find.

    waypoints   Spansh/own-plotter shape: the first is where you are, each has "jumps" (jumps from the one before) and x, y, z.
    level       tonnes in the main tank now; capacity the tank size.
    per_jump    tonnes one jump costs (None = guess from the tank size).
    boost       how many times longer a jump is from a neutron star (4 or 6).
    companion   optional: name -> light seconds to a scoopable star in the same system (or None). A neutron star with a close
                companion is a FREE fuel stop (no extra jump): it is marked "scoop_ls" and the tank counts as full there."""
    if not waypoints or len(waypoints) < 2 or not capacity or level is None or jump_range <= 0:
        return list(waypoints or []), [], ""
    capacity, level = float(capacity), float(level)
    per = float(per_jump) if per_jump else capacity * GUESS_PER_JUMP
    floor = capacity * RESERVE
    route, added, why, queries, free = [dict(w) for w in waypoints], [], "", 0, []
    began = time.monotonic()
    i = 1
    while i < len(route):
        cost = per * int(route[i].get("jumps") or 0)
        if level - cost >= floor:
            level -= cost
            if companion and route[i].get("neutron") and level < capacity * FREE_BELOW:
                try:
                    ls = companion(route[i]["system"])
                except Exception:
                    ls = None
                if ls and ls <= FREE_LS:
                    route[i]["scoop_ls"] = int(ls)
                    free.append(route[i]["system"])
                    level = capacity                             # a free stop: scoop the companion
            i += 1
            continue
        a, b = _pos(route[i - 1]), _pos(route[i])
        if a is None or b is None:
            return route, added, "a stop has no position"
        reach_a = jump_range * (boost if route[i - 1].get("neutron") else 1)
        best = None
        for radius in RADII:
            if best is not None:
                break
            if queries >= max_queries or time.monotonic() - began > budget:
                return route, added, "too many questions for EDSM"
            queries += 1
            try:
                candidates = finder(b, min(jump_range, radius, EDSM_MAX_RADIUS))
            except EdsmError as error:
                return route, added, "EDSM: %s (asked around %s)" % (error, route[i]["system"])
            best = _best(candidates, a, b, route, level, per, capacity, jump_range, reach_a)
        if best is None:
            return route, added, "no scoopable star near %s" % route[i]["system"]
        _, c, j1, j2 = best
        stop = {"system": c["system"], "neutron": bool(c.get("neutron")), "scoop": True, "jumps": int(j1),
                "distance_left": round(float(route[i].get("distance_left") or 0) + dist((c["x"], c["y"], c["z"]), b), 2),
                "x": c["x"], "y": c["y"], "z": c["z"], "star": c.get("star", "")}
        if c.get("ls"):
            stop["scoop_ls"] = int(c["ls"])                       # a neutron star with a close scoopable companion: boost AND fuel
        route[i]["jumps"] = int(j2)
        route.insert(i, stop)
        added.append(c["system"])
        level = capacity                                         # scooped full at F
        level -= per * j2
        i += 2                                                   # past F and B
    return route, added, why


def _best(candidates, a, b, route, level, per, capacity, jump_range, reach_a):
    """The scoopable star that needs the fewest jumps: reachable from A, and one normal jump from B."""
    best = None
    names = {w["system"].casefold() for w in route}
    if True:
        for c in candidates:
            p = (c["x"], c["y"], c["z"])
            d1, d2 = dist(a, p), dist(p, b)
            if d1 <= 0 or d2 <= 0 or d2 > jump_range or d1 > reach_a * 3 or c["system"].casefold() in names:
                continue
            j1, j2 = max(1, math.ceil(d1 / reach_a)), max(1, math.ceil(d2 / jump_range))
            if level - per * j1 < capacity * 0.10:
                continue                                        # we would be dry before we got there
            score = (j1 + j2, 1 if c.get("ls") else 0, d1 + d2)
            if best is None or score < best[0]:
                best = (score, c, j1, j2)
    return best
