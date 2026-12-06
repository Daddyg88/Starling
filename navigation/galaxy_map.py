"""
THE ROUTE MAP: a top-down picture of the galaxy with its 42 regions and your plotted neutron route on it.

This file is plain Python with no window code, so it can be tested. ui/route_overlay.py draws what it makes.

How the picture is made
  * The region map (navigation/region_data.py) is a 2048 x 2048 grid; one cell is about 49 light years. It is read once and kept.
  * A "view" is the square patch of galaxy you look at: the whole galaxy for a long route, or just the part around the route for
    a short one, so a 150 ly hop is still visible.
  * build_scene() turns the view, the route and where you are into a "scene": a coloured background, lines, dots and words.
    The window (or a test) just draws the scene.

Galaxy coordinates: x goes east, z goes north (towards the galactic centre from Sol). On the picture north is up.
"""

import math
from dataclasses import dataclass

from navigation import regions as region_lookup
from navigation.region_data import regionmap, regions

CELL_LY = 4096.0 / 83.0                   # one cell of the region grid
GRID = len(regionmap)                     # 2048
X_MIN, Z_MIN = region_lookup.X0, region_lookup.Z0
GALAXY_SPAN = GRID * CELL_LY              # about 101,000 ly
MIN_SPAN_LY = 1500.0                      # never zoom in further than this
WHOLE_BELOW = 0.40                        # a route spanning more than this share of the galaxy shows the whole galaxy

# The same look as the biology overlay: see-through, orange outlines, and just two other colours.
KEY = "#010101"                           # this exact colour is see-through (Windows)
ORANGE = "#ff8c1a"                        # region borders, the frame and the words
EDGE = ORANGE
AHEAD = "#35e0ff"                         # cyan: the route still to fly
BEHIND = "#1f7f8f"                        # the same cyan, dimmer: the part you have flown
WAYPOINT = "#ffd42a"                      # yellow: the waypoints
WAYPOINT_DONE = "#8a7420"                 # yellow, dimmer: waypoints you have passed
NEUTRON = WAYPOINT
FUEL = "#3dff7a"                          # green: a planned fuel stop (a big dot), or a neutron star with a scoopable star close by (a small dot)
FUEL_DONE = "#1f8a42"                     # green, dimmer: a fuel stop you have passed
HERE = AHEAD
GOAL = WAYPOINT
LANDMARK = ORANGE
TEXT = ORANGE
MUTED = ORANGE
GOOD = ORANGE
WARN = ORANGE
BAD = ORANGE

LANDMARKS = (("Sol", 0.0, 0.0), ("Sgr A*", 25.2, 25899.0), ("Colonia", -9530.0, 19808.0))

_rows = None


def grid():
    """The region grid as 2048 rows of 2048 bytes (the region number of each cell). Built once, about 4 MB."""
    global _rows
    if _rows is None:
        _rows = [b"".join(bytes([value]) * run for run, value in row) for row in regionmap]
    return _rows


@dataclass(frozen=True)
class View:
    x: float          # west edge, light years
    z: float          # south edge
    span: float       # width and height

    @property
    def centre(self):
        return self.x + self.span / 2.0, self.z + self.span / 2.0


WHOLE = View(X_MIN, Z_MIN, GALAXY_SPAN)


def has_position(point):
    try:
        return point is not None and all(point.get(k) is not None for k in ("x", "y", "z")) and \
            all(math.isfinite(float(point[k])) for k in ("x", "y", "z"))
    except (TypeError, ValueError, AttributeError):
        return False


def fit_view(points, margin=0.4):
    """The view that shows all these (x, z) points with some room around them. Long routes get the whole galaxy."""
    points = [(float(x), float(z)) for x, z in points]
    if not points:
        return WHOLE
    xs, zs = [p[0] for p in points], [p[1] for p in points]
    span = max(max(xs) - min(xs), max(zs) - min(zs), 1.0)
    span = max(span * (1.0 + 2 * margin), MIN_SPAN_LY)
    if span >= GALAXY_SPAN * WHOLE_BELOW:
        return WHOLE
    centre_x, centre_z = (max(xs) + min(xs)) / 2.0, (max(zs) + min(zs)) / 2.0
    return View(centre_x - span / 2.0, centre_z - span / 2.0, span)


def to_pixel(view, size, x, z):
    """Galaxy (x, z) -> picture (column, row). North (larger z) is up."""
    scale = size / view.span
    return (float(x) - view.x) * scale, (view.z + view.span - float(z)) * scale


def region_number(x, z):
    px = int((float(x) - X_MIN) / CELL_LY)
    pz = int((float(z) - Z_MIN) / CELL_LY)
    if px < 0 or pz < 0 or px >= GRID or pz >= GRID:
        return 0
    return grid()[pz][px]


def region_name(x, z):
    number = region_number(x, z)
    return regions[number] if number else None


def background(view, size):
    """size rows of size '#rrggbb' strings: see-through (KEY) everywhere except an orange line along the region borders."""
    rows = grid()
    ids = []
    for py in range(size):
        z = view.z + view.span - (py + 0.5) * view.span / size
        pz = int((z - Z_MIN) / CELL_LY)
        line = []
        for px in range(size):
            x = view.x + (px + 0.5) * view.span / size
            cx = int((x - X_MIN) / CELL_LY)
            line.append(rows[pz][cx] if 0 <= pz < GRID and 0 <= cx < GRID else 0)
        ids.append(line)
    colours = {}
    out = []
    for py in range(size):
        line = []
        for px in range(size):
            number = ids[py][px]
            border = ((px + 1 < size and ids[py][px + 1] != number) or (py + 1 < size and ids[py + 1][px] != number))
            key = (number, border)
            if key not in colours:
                colours[key] = EDGE if border and number else KEY
            line.append(colours[key])
        out.append(line)
    return out


EDGE_ROOM = 0.08                          # the start and the destination sit this share of the picture in from opposite edges


def zoom_view(points, margin=EDGE_ROOM):
    """The square view that holds all these (x, z) points with only a thin margin: the two ends of a route land near opposite edges."""
    points = [(float(x), float(z)) for x, z in points]
    if not points:
        return WHOLE
    xs, zs = [p[0] for p in points], [p[1] for p in points]
    span = max(max(xs) - min(xs), max(zs) - min(zs), 1.0)
    span = min(max(span * (1.0 + 2 * margin), MIN_SPAN_LY), GALAXY_SPAN)
    centre_x, centre_z = (max(xs) + min(xs)) / 2.0, (max(zs) + min(zs)) / 2.0
    return View(centre_x - span / 2.0, centre_z - span / 2.0, span)


def route_view(points, index=0, here_point=None):
    """The picture stays fixed on the whole route (start near one edge, destination near the other) so it never zooms in as
    you pass waypoints. 'index' and 'here_point' are kept so old callers still work."""
    if len(points) < 2:
        return fit_view([(p["x"], p["z"]) for p in points] + ([(here_point["x"], here_point["z"])] if here_point else []))
    return zoom_view([(p["x"], p["z"]) for p in points])


# ---- the route ----
def route_points(waypoints):
    """Waypoints that have a position, in order: [{system, x, y, z, neutron, index}]. 'index' is its place in the full list."""
    out = []
    for index, waypoint in enumerate(waypoints or []):
        if has_position(waypoint):
            out.append({"system": str(waypoint.get("system", "")), "x": float(waypoint["x"]), "y": float(waypoint["y"]),
                        "z": float(waypoint["z"]), "neutron": bool(waypoint.get("neutron")), "index": index,
                        "fuel": bool(waypoint.get("scoop") or waypoint.get("scoop_ls")),
                        "near": bool(waypoint.get("scoop_near"))})
    return out


def distance(a, b):
    return math.sqrt((a["x"] - b["x"]) ** 2 + (a["y"] - b["y"]) ** 2 + (a["z"] - b["z"]) ** 2)


def route_stats(points):
    """Length of the whole route, the straight line from start to end, and how straight the route is (0-100)."""
    if len(points) < 2:
        return {"length": 0.0, "direct": 0.0, "straight": 100, "verdict": ""}
    length = sum(distance(points[i], points[i + 1]) for i in range(len(points) - 1))
    direct = distance(points[0], points[-1])
    straight = int(round(100.0 * direct / length)) if length > 0 else 100
    straight = max(0, min(100, straight))
    if straight >= 85:
        verdict = "Good route"
    elif straight >= 60:
        verdict = "A winding route"
    else:
        verdict = "A long way round"
    return {"length": length, "direct": direct, "straight": straight, "verdict": verdict}


def regions_along(points, limit=8):
    """Region names in the order the route passes through them (each once in a row)."""
    names = []
    for i in range(len(points) - 1):
        a, b = points[i], points[i + 1]
        steps = max(1, int(math.hypot(b["x"] - a["x"], b["z"] - a["z"]) / CELL_LY))
        for s in range(steps + 1):
            t = s / float(steps)
            name = region_name(a["x"] + (b["x"] - a["x"]) * t, a["z"] + (b["z"] - a["z"]) * t)
            if name and (not names or names[-1] != name):
                names.append(name)
    if len(points) == 1:
        name = region_name(points[0]["x"], points[0]["z"])
        if name:
            names.append(name)
    if len(names) > limit:
        names = names[:limit - 1] + [names[-1]]
    return names


def with_commas(value):
    return "{:,}".format(int(round(value)))


# ---- the scene ----
def build_scene(waypoints, index, here, destination="", jumps_left=0, stops_left=0, size=300):
    """
    Everything the window has to draw, as plain data:
      background  size x size '#rrggbb'
      lines       [(x1, y1, x2, y2, colour, width, dash)]
      dots        [(x, y, radius, fill, outline)]
      labels      [(x, y, text, colour, anchor)]
      text        [(text, colour)]   lines for under the picture
      has_route   True when there is a route with positions
    waypoints = the follower's list (the first is where the route started), index = the waypoint you are heading for,
    here = your (x, y, z) or None.
    """
    points = route_points(waypoints)
    here_point = None
    if here is not None and len(here) == 3:
        here_point = {"x": float(here[0]), "y": float(here[1]), "z": float(here[2]), "system": "", "neutron": False, "index": -1}
    view = route_view(points, index, here_point) if points else WHOLE
    scene = {"view": view, "size": size, "background": background(view, size), "lines": [], "dots": [], "labels": [],
             "text": [], "has_route": len(points) >= 2}

    def px(point):
        return to_pixel(view, size, point["x"], point["z"])

    for name, x, z in LANDMARKS:
        cx, cy = to_pixel(view, size, x, z)
        if 6 < cx < size - 6 and 6 < cy < size - 6:
            scene["dots"].append((cx, cy, 2.5, LANDMARK, ""))
            scene["labels"].append((cx + 5, cy - 5, name, LANDMARK, "sw"))

    if len(points) >= 2:
        for i in range(len(points) - 1):
            a, b = px(points[i]), px(points[i + 1])
            flown = points[i + 1]["index"] < index
            scene["lines"].append((a[0], a[1], b[0], b[1], BEHIND if flown else AHEAD, 2, None))
        for point in points:
            cx, cy = px(point)
            flown = point["index"] < index
            if point.get("fuel"):
                scene["dots"].append((cx, cy, 3.6 if flown else 4.6, FUEL_DONE if flown else FUEL, ""))      # fuel stops: bigger and green
                continue
            if point.get("near"):                     # a neutron star with a scoopable star close by: a possible fuel stop, a smaller green dot
                scene["dots"].append((cx, cy, 3.0 if flown else 3.8, FUEL_DONE if flown else FUEL, ""))
                continue
            colour = WAYPOINT_DONE if flown else WAYPOINT
            scene["dots"].append((cx, cy, 2.6 if flown else 3.4, colour, ""))
        goal = px(points[-1])
        scene["dots"].append((goal[0], goal[1], 7.0, "", GOAL))
        scene["dots"].append((goal[0], goal[1], 2.5, GOAL, ""))
        nxt = next((p for p in points if p["index"] >= index), None)
        if nxt is not None:
            cx, cy = px(nxt)
            scene["dots"].append((cx, cy, 6.5, "", FUEL if (nxt.get("fuel") or nxt.get("near")) else WAYPOINT))
            if here_point is not None:
                hx, hy = px(here_point)
                scene["lines"].append((hx, hy, cx, cy, AHEAD, 1, (3, 3)))
    if here_point is not None:
        hx, hy = px(here_point)
        scene["dots"].append((hx, hy, 6.0, "", HERE))
        scene["dots"].append((hx, hy, 2.8, HERE, ""))

    # words under the picture
    if scene["has_route"]:
        stats = route_stats(points)
        goal_name = destination or points[-1]["system"]
        scene["text"].append(("NEUTRON ROUTE to %s" % goal_name, TEXT))
        scene["text"].append(("%d neutron stop%s, %d jump%s left" % (stops_left, "" if stops_left == 1 else "s", jumps_left,
                                                                    "" if jumps_left == 1 else "s"), MUTED))
        colour = GOOD if stats["straight"] >= 85 else (WARN if stats["straight"] >= 60 else BAD)
        scene["text"].append(("%s: %s ly, %d%% straight" % (stats["verdict"], with_commas(stats["length"]), stats["straight"]), colour))
        fuel_ahead = sum(1 for p in points if p.get("fuel") and p["index"] >= index)
        if fuel_ahead:
            scene["text"].append(("%d fuel stop%s ahead (green)" % (fuel_ahead, "" if fuel_ahead == 1 else "s"), FUEL))
        near_ahead = sum(1 for p in points if p.get("near") and not p.get("fuel") and p["index"] >= index)
        if near_ahead:
            scene["text"].append(("%d more with a scoopable star in the system (small green)" % near_ahead, FUEL))
        names = regions_along(points)
        if names:
            scene["text"].append(("Via " + " > ".join(names), MUTED))
    else:
        where = region_name(here_point["x"], here_point["z"]) if here_point is not None else None
        scene["text"].append(("No route plotted", TEXT))
        scene["text"].append(("You are in %s" % where if where else "Position not known yet", MUTED))
    return scene


def test_route():
    """A sample route from Sol to Colonia for the 'show a test route map' button."""
    steps = [("Sol", 0, 0, 0, False), ("Neutron A", -900, -40, 1500, True), ("Neutron B", -2100, -90, 3400, True),
             ("Fuel Star", -3300, -150, 5600, False), ("Neutron C", -4700, -260, 8200, True),
             ("Neutron D", -6200, -420, 11500, True), ("Neutron E", -7800, -600, 14600, True),
             ("Neutron F", -8900, -800, 17300, True), ("Colonia", -9530, -910, 19808, True)]
    return [{"system": n, "x": x, "y": y, "z": z, "neutron": neutron, "jumps": 3, "distance_left": 0.0, "scoop": n == "Fuel Star"}
            for n, x, y, z, neutron in steps]
