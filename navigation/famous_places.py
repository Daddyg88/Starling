"""Famous and much-visited systems: where they are, and the ways people say their names.

Every position below was checked against EDSM (edsm.net) on 4 December 2026. A system's real name is the key; the
journal/Spansh name is what the game uses. With these built in, her own plotter can head for them with no internet and no
list lookup. Hand-named systems like these cannot be worked out from their names, so without this list she only knew them
after visiting or after a Spansh route had mentioned them."""

# name -> (x, y, z) in light years, Elite's galactic coordinates
PLACES = {
    "Sol": (0.0, 0.0, 0.0),
    "Alpha Centauri": (3.03125, -0.09375, 3.15625),
    "Barnard's Star": (-3.03125, 1.375, 4.9375),
    "Epsilon Indi": (3.125, -8.875, 7.125),
    "Aldebaran": (1.4375, -22.40625, -62.75),
    "Trappist-1": (-21.65625, -35.0, 10.03125),
    "Jackson's Lighthouse": (157.0, -27.0, -70.0),                            # neutron star near the bubble, the usual start of the Colonia run
    "Alioth": (-33.65625, 72.46875, -20.65625),
    "Eravate": (-42.4375, -3.15625, 59.65625),
    "Achenar": (67.5, -119.46875, 24.84375),
    "Maia": (-81.78125, -149.4375, -343.375),
    "Shinrarta Dezhra": (55.71875, 17.59375, 27.15625),
    "Deciat": (122.625, -0.8125, -47.28125),
    "Robigo": (-303.40625, 7.3125, -314.15625),
    "Betelgeuse": (169.40625, -72.5, -462.625),
    "Sagittarius A*": (25.21875, -20.90625, 25899.96875),
    "Colonia": (-9530.5, -910.28125, 19808.125),
    "Beagle Point": (-1111.5625, -134.21875, 65269.75),
    # Colonia Highway and far-out outposts (the system the station sits in)
    "Skaudai CH-B d14-34": (-5481.84375, -579.15625, 10429.9375),            # Sacaqawea Space Port
    "Rohini": (-3374.8125, -47.8125, 6912.25),                                # Eudaemon Anchorage
    "Eagle Sector IR-W d1-117": (-2054.09375, 85.71875, 6710.875),            # Eagle's Landing
    "Blu Thua AI-A c14-10": (-54.5, 149.53125, 2099.21875),                  # Hillary Depot
    "Lagoon Sector NI-S b4-10": (-469.1875, -84.84375, 4456.125),            # Amundsen Terminal
    "Omega Sector VE-Q b5-15": (-1444.3125, -85.8125, 5319.9375),            # Omega Mining Operation
    "Gandharvi": (-6703.5, -157.84375, 14108.03125),                          # Caravanserai
    "Kashyapa": (-8392.03125, -701.03125, 17555.125),                         # Kashyapa Vihara Gate
    "Oevasy SG-Y d0": (-1502.15625, -2.625, 65630.15625),                     # Semotus Beacon / Salome's Reach
}

# what you say (lower case, no punctuation) -> the system's real name
ALIASES = {
    "alpha centauri": "Alpha Centauri", "hutton orbital": "Alpha Centauri", "hutton": "Alpha Centauri",
    "barnards star": "Barnard's Star", "barnard's star": "Barnard's Star",
    "epsilon indi": "Epsilon Indi",
    "aldebaran": "Aldebaran",
    "trappist 1": "Trappist-1", "trappist one": "Trappist-1", "trappist-1": "Trappist-1",
    "jacksons lighthouse": "Jackson's Lighthouse", "jackson's lighthouse": "Jackson's Lighthouse", "the lighthouse": "Jackson's Lighthouse",
    "alioth": "Alioth",
    "eravate": "Eravate",
    "achenar": "Achenar",
    "maia": "Maia", "the pleiades": "Maia", "pleiades": "Maia", "obsidian orbital": "Maia",
    "shinrarta dezhra": "Shinrarta Dezhra", "shinrarta": "Shinrarta Dezhra",
    "deciat": "Deciat",
    "robigo": "Robigo",
    "betelgeuse": "Betelgeuse",
    "sacaqawea": "Skaudai CH-B d14-34", "sacaqawea space port": "Skaudai CH-B d14-34",
    "eudaemon anchorage": "Rohini", "rohini": "Rohini",
    "eagles landing": "Eagle Sector IR-W d1-117", "eagle's landing": "Eagle Sector IR-W d1-117",
    "hillary depot": "Blu Thua AI-A c14-10",
    "amundsen terminal": "Lagoon Sector NI-S b4-10",
    "omega mining operation": "Omega Sector VE-Q b5-15",
    "caravanserai": "Gandharvi", "gandharvi": "Gandharvi",
    "kashyapa": "Kashyapa", "vihara gate": "Kashyapa",
    "semotus beacon": "Oevasy SG-Y d0", "salomes reach": "Oevasy SG-Y d0", "salome's reach": "Oevasy SG-Y d0",
}

_BY_KEY = {" ".join(name.split()).casefold(): xyz for name, xyz in PLACES.items()}


def position(name):
    """(x, y, z) for a famous system, else None."""
    return _BY_KEY.get(" ".join(str(name or "").split()).casefold())
