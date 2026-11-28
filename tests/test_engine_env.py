import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from personality import llm_server


@mock.patch("os.pathsep", ";")                      # Windows style, so the drive letters (C:) are not cut at the colon on Linux
class EngineEnvTests(unittest.TestCase):
    def test_the_exe_temporary_folder_is_not_passed_on(self):
        mine = r"C:\Users\D\AppData\Local\Temp\_MEI00003a082"
        path = ";".join([mine, r"C:\Windows\system32", mine + r"\sub", r"C:\Tools"])
        env = llm_server.engine_env({"PATH": path, "TCL_LIBRARY": mine + r"\_tcl_data", "_PYI_ARCHIVE_FILE": "x", "KEEP": "1"})
        self.assertEqual(env["PATH"].split(";"), [r"C:\Windows\system32", r"C:\Tools"])
        self.assertNotIn("TCL_LIBRARY", env)
        self.assertNotIn("_PYI_ARCHIVE_FILE", env)
        self.assertEqual(env["KEEP"], "1")

    def test_an_ordinary_environment_is_unchanged(self):
        path = ";".join([r"C:\Windows", r"C:\Python312"])
        env = llm_server.engine_env({"PATH": path, "OTHER": "2"})
        self.assertEqual(env, {"PATH": path, "OTHER": "2"})

    def test_a_folder_that_merely_starts_with_mei_is_kept(self):
        path = ";".join([r"C:\Games\_MEIDOWNLOADS", r"C:\_MEI"])
        self.assertEqual(llm_server.engine_env({"PATH": path})["PATH"], path)

    def test_the_engine_is_started_with_that_environment(self):
        seen = {}

        class Fake:
            pid = 1

            def poll(self):
                return 7                      # stops at once: only the way it was started matters here

        def popen(command, **kwargs):
            seen.update(kwargs)
            return Fake()

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        server = llm_server.ServerModel(base / "llama-server.exe", base / "m.gguf", popen=popen, sleep=lambda s: None)
        path = ";".join([r"C:\Temp\_MEI00003a082", r"C:\Windows"])
        old = os.environ.get("PATH")
        os.environ["PATH"] = path
        try:
            with self.assertRaises(RuntimeError):
                server.start()
        finally:
            os.environ["PATH"] = old if old is not None else ""
        self.assertEqual(seen["env"]["PATH"], r"C:\Windows")


if __name__ == "__main__":
    unittest.main()


class RuntimeCopyTests(unittest.TestCase):
    def test_the_runtime_file_is_copied_next_to_the_engine(self):
        with tempfile.TemporaryDirectory() as system, tempfile.TemporaryDirectory() as engine:
            (Path(system) / "vcruntime140.dll").write_bytes(b"abcdef")
            self.assertTrue(llm_server.ensure_runtime_copy(engine, system))
            self.assertEqual((Path(engine) / "vcruntime140.dll").read_bytes(), b"abcdef")

    def test_a_different_sized_copy_is_replaced(self):
        with tempfile.TemporaryDirectory() as system, tempfile.TemporaryDirectory() as engine:
            (Path(system) / "vcruntime140.dll").write_bytes(b"new file")
            (Path(engine) / "vcruntime140.dll").write_bytes(b"old")
            self.assertTrue(llm_server.ensure_runtime_copy(engine, system))
            self.assertEqual((Path(engine) / "vcruntime140.dll").read_bytes(), b"new file")

    def test_nothing_happens_when_windows_has_no_such_file(self):
        with tempfile.TemporaryDirectory() as system, tempfile.TemporaryDirectory() as engine:
            self.assertFalse(llm_server.ensure_runtime_copy(engine, system))
            self.assertFalse((Path(engine) / "vcruntime140.dll").exists())

    def test_a_missing_engine_folder_does_not_raise(self):
        with tempfile.TemporaryDirectory() as system:
            (Path(system) / "vcruntime140.dll").write_bytes(b"x")
            self.assertFalse(llm_server.ensure_runtime_copy(Path(system) / "nope", system))

    def test_not_on_windows_nothing_is_copied(self):
        with tempfile.TemporaryDirectory() as engine:
            self.assertFalse(llm_server.ensure_runtime_copy(engine))
