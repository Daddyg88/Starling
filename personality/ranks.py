"""The names of the game's ranks, and how she says yours (0.96.261).

The journal gives each rank as a number. The names below are the game's own, in order. Elite ranks above the top number are "Elite I" to "Elite V"
for Combat, Trade and Exploration."""

RANK_KEYS = ("Combat", "Trade", "Explore", "Soldier", "Exobiologist", "Federation", "Empire", "CQC")

NAMES = {
    "Combat": ["Harmless", "Mostly Harmless", "Novice", "Competent", "Expert", "Master", "Dangerous", "Deadly", "Elite", "Elite I", "Elite II", "Elite III", "Elite IV", "Elite V"],
    "Trade": ["Penniless", "Mostly Penniless", "Peddler", "Dealer", "Merchant", "Broker", "Entrepreneur", "Tycoon", "Elite", "Elite I", "Elite II", "Elite III", "Elite IV", "Elite V"],
    "Explore": ["Aimless", "Mostly Aimless", "Scout", "Surveyor", "Trailblazer", "Pathfinder", "Ranger", "Pioneer", "Elite", "Elite I", "Elite II", "Elite III", "Elite IV", "Elite V"],
    "Soldier": ["Defenceless", "Mostly Defenceless", "Rookie", "Soldier", "Gunslinger", "Warrior", "Gladiator", "Deadeye", "Elite"],
    "Exobiologist": ["Directionless", "Mostly Directionless", "Compiler", "Collector", "Cataloguer", "Taxonomist", "Gourmet", "Curator", "Elite"],
    "Federation": ["None", "Recruit", "Cadet", "Midshipman", "Petty Officer", "Chief Petty Officer", "Warrant Officer", "Ensign", "Lieutenant", "Lieutenant Commander",
                   "Post Commander", "Post Captain", "Rear Admiral", "Vice Admiral", "Admiral"],
    "Empire": ["None", "Outsider", "Serf", "Master", "Squire", "Knight", "Lord", "Baron", "Viscount", "Count", "Earl", "Marquis", "Duke", "Prince", "King"],
    "CQC": ["Helpless", "Mostly Helpless", "Amateur", "Semi Professional", "Professional", "Champion", "Hero", "Legend", "Elite"],
}

WORDS = {   # what a person says -> the rank key
    "combat": "Combat", "fighting": "Combat", "pilot": "Combat", "trade": "Trade", "trading": "Trade", "trader": "Trade", "merchant": "Trade",
    "exploration": "Explore", "explorer": "Explore", "explore": "Explore", "exploring": "Explore", "soldier": "Soldier", "mercenary": "Soldier",
    "foot": "Soldier", "exobiology": "Exobiologist", "exobiologist": "Exobiologist", "exobio": "Exobiologist", "federation": "Federation", "federal": "Federation",
    "empire": "Empire", "imperial": "Empire", "cqc": "CQC",
}


def rank_name(key, number):
    names = NAMES.get(key, [])
    if isinstance(number, int) and 0 <= number < len(names):
        return names[number]
    return None


def one(ranks, key):
    """'Dangerous', or None when the game has not said (or the rank is None / not started)."""
    name = rank_name(key, (ranks or {}).get(key))
    return None if name in (None, "None") else name


def main_three(ranks):
    """(combat, trade, explore) names, any of which may be None."""
    return one(ranks, "Combat"), one(ranks, "Trade"), one(ranks, "Explore")
