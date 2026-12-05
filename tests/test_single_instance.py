"""One copy of Starling at a time, and the start-up window that shows she is really starting."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from core import single_instance as S
from launcher import launcher as L


class LockTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "data" / "starling.lock"

    def tearDown(self):
        self.tmp.cleanup()

    def test_first_copy_gets_it_and_a_second_does_not(self):
        first, second = S.InstanceLock(self.path), S.InstanceLock(self.path)
        self.assertTrue(first.acquire())
        self.assertFalse(second.acquire())
        first.release()
        self.assertTrue(second.acquire())
        second.release()

    def test_asking_twice_is_fine(self):
        lock = S.InstanceLock(self.path)
        self.assertTrue(lock.acquire())
        self.assertTrue(lock.acquire())
        lock.release()

    def test_is_running_never_creates_or_keeps_the_lock(self):
        self.assertFalse(S.is_running(self.path))
        self.assertFalse(self.path.exists())             # checking does not make files
        holder = S.InstanceLock(self.path)
        holder.acquire()
        self.assertTrue(S.is_running(self.path))
        holder.release()
        self.assertFalse(S.is_running(self.path))
        other = S.InstanceLock(self.path)
        self.assertTrue(other.acquire())                  # the check itself did not leave it locked
        other.release()

    def test_wait_until_free_sees_the_old_copy_close(self):
        holder = S.InstanceLock(self.path)
        holder.acquire()
        seen = []

        def sleep(seconds):
            holder.release()                              # the old copy finishes closing while we wait

        self.assertTrue(S.wait_until_free(self.path, 20, progress=seen.append, sleep=sleep))
        self.assertEqual(seen, [0])

    def test_wait_until_free_gives_up(self):
        holder = S.InstanceLock(self.path)
        holder.acquire()
        ticks = iter(range(0, 1000, 5))
        self.assertFalse(S.wait_until_free(self.path, 20, sleep=lambda s: None, clock=lambda: next(ticks)))
        holder.release()

    def test_the_program_waits_a_little_then_refuses(self):
        holder = S.InstanceLock(self.path)
        holder.acquire()
        ticks = iter(range(0, 1000, 5))
        lock, got = S.acquire_or_wait(self.path, seconds=10, sleep=lambda s: None, clock=lambda: next(ticks))
        self.assertFalse(got)
        self.assertIsNone(lock)
        holder.release()

    def test_the_program_takes_over_when_the_old_copy_closes_in_time(self):
        holder = S.InstanceLock(self.path)
        holder.acquire()
        lock, got = S.acquire_or_wait(self.path, seconds=10, sleep=lambda s: holder.release())
        self.assertTrue(got)
        lock.release()

    def test_an_unwritable_folder_never_blocks_her(self):
        with mock.patch("core.single_instance.os.open", side_effect=OSError("no")):
            self.assertTrue(S.InstanceLock(self.path).acquire())

    def test_ready_note(self):
        folder = Path(self.tmp.name) / "data"
        self.assertFalse(S.is_ready(folder))
        S.mark_ready(folder)
        self.assertTrue(S.is_ready(folder))
        S.clear_ready(folder)
        self.assertFalse(S.is_ready(folder))
        S.clear_ready(folder)                              # clearing twice is fine


class LauncherGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.layout = L.Layout(Path(self.tmp.name) / "Starling")
        self.layout.app.mkdir(parents=True)
        self.said, self.bar, self.spawned = [], [], []

        def popen(*a, **k):
            self.spawned.append(a)
            return self.process
        self.process = SimpleNamespace(poll=lambda: None)
        self.launcher = L.Launcher(self.layout, self.said.append, repo="Ben/Starling", run=lambda *a, **k: None,
                                   popen=popen, progress=self.bar.append, pause=lambda s: None)

    def tearDown(self):
        self.tmp.cleanup()

    def test_a_second_click_while_the_first_is_starting_stops(self):
        first = S.InstanceLock(self.layout.home / "launcher.lock")
        self.layout.home.mkdir(parents=True, exist_ok=True)
        self.assertTrue(first.acquire())
        self.assertEqual(self.launcher.run_all(), "already_starting")
        self.assertIn(L.ALREADY_STARTING, self.said)
        self.assertEqual(self.spawned, [])                  # nothing was started
        first.release()

    def test_the_launcher_lock_is_let_go_afterwards(self):
        with mock.patch.object(L.Launcher, "_run_all", return_value=None):
            self.launcher.run_all()
            self.assertFalse(S.is_running(self.layout.home / "launcher.lock"))

    def test_she_is_already_running_so_no_second_copy_and_no_update(self):
        with mock.patch.object(S, "is_running", return_value=True), \
             mock.patch.object(S, "wait_until_free", return_value=False), \
             mock.patch.object(L.Launcher, "get_newest") as newest, \
             mock.patch.object(L.Launcher, "apply_waiting_update") as apply:
            self.assertEqual(self.launcher.run_all(), "already_running")
        self.assertIn(L.ALREADY_RUNNING, self.said)
        newest.assert_not_called()
        apply.assert_not_called()                           # never swap files under a copy that is running
        self.assertEqual(self.spawned, [])

    def test_an_old_copy_that_is_still_closing_is_waited_for(self):
        with mock.patch.object(S, "is_running", return_value=True), \
             mock.patch.object(S, "wait_until_free", return_value=True) as waited, \
             mock.patch.object(L.Launcher, "get_newest"), \
             mock.patch.object(L.Launcher, "apply_waiting_update"), \
             mock.patch.object(L.Launcher, "ensure_environment"), \
             mock.patch.object(L.Launcher, "make_desktop_shortcut"), \
             mock.patch.object(L.Launcher, "start_dashboard", return_value="ready") as start:
            (self.layout.app / "main.py").write_text("x")
            self.assertEqual(self.launcher.run_all(), "ready")
        waited.assert_called_once()
        start.assert_called_once()

    def test_the_dashboard_saying_already_running_is_not_an_error(self):
        self.process = SimpleNamespace(poll=lambda: S.EXIT_ALREADY_RUNNING)
        self.assertEqual(self.launcher.start_dashboard(watch_seconds=3), "already_running")
        self.assertIn(L.ALREADY_RUNNING, self.said)

    def test_the_ready_note_ends_the_wait_early(self):
        data = self.layout.app / "data"

        def popen(*a, **k):
            S.mark_ready(data)                                # the dashboard says "I'm up"
            return SimpleNamespace(poll=lambda: None)
        self.launcher.popen = popen
        self.assertEqual(self.launcher.start_dashboard(watch_seconds=20), "ready")
        self.assertEqual(self.said[-1], "Starling is ready.")
        self.assertEqual(self.bar[-1], 1.0)

    def test_an_old_ready_note_is_not_believed(self):
        data = self.layout.app / "data"
        S.mark_ready(data)                                    # left over from last time
        self.assertEqual(self.launcher.start_dashboard(watch_seconds=0), None)
        self.assertFalse(S.is_ready(data))

    def test_the_bar_only_moves_forward(self):
        data = self.layout.app / "data"
        calls = {"n": 0}

        def poll():
            calls["n"] += 1
            if calls["n"] == 3:
                S.mark_ready(data)
            return None
        self.process = SimpleNamespace(poll=poll)
        with mock.patch.object(L.time, "sleep", lambda s: None):
            self.launcher.start_dashboard(watch_seconds=20)
        self.assertEqual(self.bar, sorted(self.bar))
        self.assertGreaterEqual(self.bar[0], L.START_FROM)

    def test_start_text_explains_a_slow_start(self):
        self.assertEqual(L.start_text(1), "Starting Starling...")
        self.assertIn("30 seconds", L.start_text(10))
        self.assertIn("not crashed", L.start_text(40))


if __name__ == "__main__":
    unittest.main()
