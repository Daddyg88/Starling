"""What she believes is in your hold from mining (tonnes of each mineral).

Before 0.96.295 she only ever added: every refined tonne in the session was counted and nothing was taken off, so after selling, jettisoning
or dying she still said "200 tonnes in the hold" (a tester's Type-11 said 300 tonnes in a hold that cannot hold that). Now:
  * refined tonnes are added (MiningRefined),
  * jettisoned (EjectCargo) and sold (MarketSell) tonnes are taken off, and dying empties it,
  * and the game's own hold total (Status.json "Cargo") is the last word: if she thinks there is more mined stuff than the hold really
    holds, her numbers are scaled down to fit.
It only counts what you MINED; other cargo in the hold is never taken off her total."""
from mining import minerals

TOLERANCE = 2.0          # tonnes: Status.json can be one refined tonne behind


class Hold:
    def __init__(self):
        self.reset()

    def reset(self):
        self.counts = {}
        self.total = 0

    def add(self, key, tonnes=1):
        self.counts[key] = self.counts.get(key, 0) + tonnes
        self.total += tonnes
        return self.counts[key]

    def remove(self, kind, tonnes):
        """Takes tonnes of one mineral off (never below zero). kind is the game's name for it ('platinum')."""
        key = minerals.normal(kind)
        try:
            tonnes = int(tonnes)
        except (TypeError, ValueError):
            return
        have = self.counts.get(key, 0)
        if not key or have <= 0 or tonnes <= 0:
            return
        take = min(have, tonnes)
        self.counts[key] = have - take
        self.total -= take
        if self.counts[key] == 0:
            del self.counts[key]

    def reconcile(self, real_total):
        """real_total: tonnes the game says are in the hold (None when unknown). Scales her numbers down when they are bigger."""
        if not isinstance(real_total, (int, float)) or real_total < 0:
            return
        if self.total <= real_total + TOLERANCE:
            return
        if real_total < 0.5:
            self.reset()
            return
        factor = real_total / float(self.total)
        scaled = {key: int(count * factor) for key, count in self.counts.items()}
        self.counts = {key: count for key, count in scaled.items() if count > 0}
        self.total = sum(self.counts.values())


hold = Hold()
