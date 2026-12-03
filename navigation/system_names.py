"""Work out roughly WHERE a system is from its name alone, with no internet.

Elite names most systems like "Eorgh Prooe CQ-Y f0": a sector name (a 1,280 ly block of space), two letters, a dash,
a letter, a size code (a..h) and a number. The letters and the number say which small cube inside the sector the
system is in, and the size code says how big that cube is (a = 10 ly ... f = 320 ly ... h = 1,280 ly).
So the middle of that cube is a good guess for the position.

Tested against 3.86 million real neutron systems: right to within the cube on 99.96% of them. Hand-named systems
(Sol, Colonia...) don't follow the pattern, so they get no answer here. The sector table is learned from the
neutron list itself, so a sector with no neutron star in it is also unknown. Both cases return None."""
import math
import re

ORIGIN = (-49985.0, -40985.0, -24105.0)       # the corner of sector (0, 0, 0)
SECTOR = 1280.0
NAME = re.compile(r"^(.*) ([A-Z]{2})-([A-Z]) ([a-h])(?:(\d+)-)?(\d+)$")
SPOKEN = re.compile(r"^(.*?) ([a-z]{2})[- ]([a-z]) ([a-h])\s?(?:(\d+)[- ])?(\d+)$", re.I)      # typed or heard: any capitals, hyphens may be spaces
MAX_ERROR = 400.0                              # sizes a..f are always inside this; g and h are too rough


def boxel_size(code):
    return 10.0 * 2 ** "abcdefgh".index(code)


def sector_of(position):
    return tuple(int(math.floor((p - o) / SECTOR)) for p, o in zip(position, ORIGIN))


def decode(name, sectors):
    """((x, y, z), error in ly) for a procedural system name, or None. sectors: {sector name: (i, j, k) or None}."""
    match = SPOKEN.match(" ".join(str(name or "").split()))
    if not match:
        return None
    sector_name, l12, l3, code, n1, _ = match.groups()
    l12, l3, code = l12.upper(), l3.upper(), code.lower()
    sector = sectors.get(sector_name)
    if sector is None and hasattr(sectors, "folded"):
        sector = sectors.folded(sector_name)
    if sector is None:
        return None
    size = boxel_size(code)
    if code not in "def" or size * 0.87 > MAX_ERROR:      # only d, e and f were checked against real systems; a, b and c are not trusted
        return None
    number = (ord(l12[0]) - 65) + 26 * (ord(l12[1]) - 65) + 676 * (ord(l3) - 65) + 17576 * int(n1 or 0)
    boxel = (number % 128, (number // 128) % 128, number // 16384)
    per_sector = int(SECTOR // size)
    if max(boxel) >= per_sector:
        return None
    position = tuple(o + s * SECTOR + (b + 0.5) * size for o, s, b in zip(ORIGIN, sector, boxel))
    return position, size * 0.87


class Sectors(dict):
    """The sector table, which can also be asked without caring about capital letters."""

    def folded(self, name):
        if not hasattr(self, "_fold"):
            self._fold = {key.casefold(): (key, value) for key, value in self.items()}
        found = self._fold.get(str(name).casefold())
        return found[1] if found else None

    def proper(self, name):
        """The sector's own spelling, whatever capitals were used."""
        self.folded("")
        found = self._fold.get(str(name).casefold())
        return found[0] if found else None


def canonical(name, sectors):
    """The name as the game spells it ('Eorgh Prooe CQ-Y f9'), from a spoken or badly capitalised one. None if it isn't that kind of name."""
    match = SPOKEN.match(" ".join(str(name or "").split()))
    if not match or not hasattr(sectors, "proper"):
        return None
    sector_name, l12, l3, code, n1, n2 = match.groups()
    proper = sectors.proper(sector_name)
    if proper is None:
        return None
    return "%s %s-%s %s%s%s" % (proper, l12.upper(), l3.upper(), code.lower(), (n1 + "-") if n1 else "", n2)


def learn_sectors(rows):
    """{sector name: sector (i, j, k)} from (name, (x, y, z)) rows. A name that lands in two places is dropped."""
    table = Sectors()
    for name, position in rows:
        match = NAME.match(name)
        if not match:
            continue
        sector_name, here = match.group(1), sector_of(position)
        if table.setdefault(sector_name, here) != here:
            table[sector_name] = None
    return table
