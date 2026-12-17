import unittest

from stt.listener import Listener


class Settings:
    def __init__(self, **kw):
        self.d = {"stt.name_wait_seconds": 6.0}
        self.d.update(kw)

    def get(self, key, default=None):
        return self.d.get(key, default)


class Bus:
    def __init__(self):
        self.sent = []

    def publish(self, kind, data):
        self.sent.append(data)


class NameWait(unittest.TestCase):
    """0.96.279: 'Starling' ... pause ... 'I need this' is one command."""

    def make(self, **kw):
        self.now = [100.0]
        bus = Bus()
        lis = Listener(bus, None, Settings(**kw), None, clock=lambda: self.now[0])
        lis._is_her_own_voice = lambda text: False
        return lis, bus

    def test_rest_after_a_pause_is_the_command(self):
        lis, bus = self.make()
        lis.handle_text("Starling.")
        self.now[0] += 4
        lis.handle_text("I need this")
        last = bus.sent[-1]
        self.assertTrue(last["wake"])
        self.assertEqual(last["command"], "I need this")

    def test_too_late_is_not_a_command(self):
        lis, bus = self.make()
        lis.handle_text("Starling.")
        self.now[0] += 20
        lis.handle_text("I need this")
        self.assertFalse(bus.sent[-1]["wake"])

    def test_only_once(self):
        lis, bus = self.make()
        lis.handle_text("Starling.")
        self.now[0] += 2
        lis.handle_text("I need this")
        self.now[0] += 2
        lis.handle_text("something else entirely")
        self.assertFalse(bus.sent[-1]["wake"])

    def test_off(self):
        lis, bus = self.make(**{"stt.name_wait_seconds": 0})
        lis.handle_text("Starling.")
        self.now[0] += 2
        lis.handle_text("I need this")
        self.assertFalse(bus.sent[-1]["wake"])

    def test_full_command_unchanged(self):
        lis, bus = self.make()
        lis.handle_text("Starling, open the galaxy map")
        self.now[0] += 2
        lis.handle_text("hello there friend")
        self.assertFalse(bus.sent[-1]["wake"])


if __name__ == "__main__":
    unittest.main()
