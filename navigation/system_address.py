"""The game's own system number (SystemAddress / id64) says exactly where a system is.

For the systems the game makes up (names like "Dryao Chroa CX-A c27-6") the number holds the sector, the size code and the
small cube the system sits in. Decoding it needs no list and no internet and is exact to the cube: checked against 3.86 million
real systems, every one is inside its cube (size code d to h). Hand-made systems (Sol, Colonia) have numbers that do not
follow this, so they can come out wrong; the caller only uses it for systems whose name looks made up."""

ORIGIN = (-49985.0, -40985.0, -24105.0)       # the corner of sector (0, 0, 0)
SECTOR = 1280.0


def decode_address(address):
    """((x, y, z), error in ly) from a SystemAddress, or None when it does not look like one."""
    try:
        value = int(address)
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    mass = value & 7
    width = 7 - mass
    mask = (1 << width) - 1
    shift = 3
    bz = (value >> shift) & mask
    shift += width
    sz = (value >> shift) & 0x7F
    shift += 7
    by = (value >> shift) & mask
    shift += width
    sy = (value >> shift) & 0x3F
    shift += 6
    bx = (value >> shift) & mask
    shift += width
    sx = (value >> shift) & 0x7F
    size = 10.0 * 2 ** mass
    position = tuple(o + s * SECTOR + (b + 0.5) * size for o, s, b in zip(ORIGIN, (sx, sy, sz), (bx, by, bz)))
    return position, size * 0.87
