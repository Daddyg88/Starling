import inspect
import unittest

from core import proc_job


class JobTests(unittest.TestCase):
    def test_never_raises_and_is_false_without_windows_or_pid(self):
        self.assertFalse(proc_job.tie_to_us(0))
        self.assertFalse(proc_job.tie_to_us(None))
        import sys
        if sys.platform != "win32":
            self.assertFalse(proc_job.tie_to_us(12345))

    def test_the_engine_start_ties_it_to_starling(self):
        from personality import llm_server
        self.assertIn("proc_job.tie_to_us", inspect.getsource(llm_server.ServerModel.start))

    def test_a_failing_tie_does_not_stop_the_engine_starting(self):
        source = inspect.getsource(__import__("personality.llm_server", fromlist=["x"]).ServerModel.start)
        self.assertIn("except Exception:", source.split("proc_job.tie_to_us")[1].split("\n")[1])


if __name__ == "__main__":
    unittest.main()
