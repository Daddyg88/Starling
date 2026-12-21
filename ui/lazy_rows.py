"""Builds a long list of settings rows a few at a time, so a long page never freezes the window.

Why this exists (0.96.288): the dashboard used to build EVERY settings page before it showed its window. The 'What she reacts to'
page has more than 200 rows, and each row is several window pieces, so on a slower computer the window stayed invisible for minutes
(her voice and listening worked, but there was no dashboard). Now that page is built only when it is opened, in small chunks, and
the window stays responsive while it fills in.

This file has no window code in it, so it can be tested without a screen: the dashboard hands it the function that builds one row
and the function that schedules "do the next chunk a moment later".
"""

from core.logger import get_logger

log = get_logger("lazy_rows")

CHUNK = 12                  # rows per step: small enough that the window never feels stuck
DELAY_MS = 15               # pause between steps so the window can draw and answer the mouse


class LazyRows:
    """Calls build_one(index, item) for each item, `chunk` at a time, using schedule(function) to ask for the next step."""

    def __init__(self, items, build_one, schedule, chunk=CHUNK, on_done=None):
        self.items = list(items)
        self.build_one = build_one
        self.schedule = schedule
        self.chunk = max(1, int(chunk))
        self.on_done = on_done
        self.next = 0
        self.started = False
        self._finished = False

    @property
    def done(self):
        return self.next >= len(self.items)

    def start(self):
        """Builds the first chunk now and schedules the rest. Safe to call twice (the second call does nothing)."""
        if self.started:
            return
        self.started = True
        self.step()

    def step(self):
        """One chunk. If rows are left, asks for another step later."""
        self._build(self.chunk)
        if not self.done:
            try:
                self.schedule(self.step)
            except Exception:
                log.debug("ignored error: could not schedule the next rows, building the rest now", exc_info=True)
                self._build(None)

    def finish(self):
        """Builds every row that is still missing, right now (used when something needs to scroll to a row that is not there yet)."""
        self.started = True
        self._build(None)

    def _build(self, count):
        end = len(self.items) if count is None else min(len(self.items), self.next + count)
        while self.next < end:
            index = self.next
            self.next += 1                       # counted first: a row that fails is skipped, never retried forever
            try:
                self.build_one(index, self.items[index])
            except Exception:
                log.exception("A settings row could not be built (row %d); the rest still build", index)
        if self.done and not self._finished:
            self._finished = True
            if self.on_done is not None:
                try:
                    self.on_done()
                except Exception:
                    log.debug("ignored error in on_done", exc_info=True)
