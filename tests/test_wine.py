"""Wine / Proton (Linux, Steam Deck; docs/LINUX_STEAM_DECK.md). play-on-linux.sh starts the launcher there. Tekken 4's
releases before 0.1.7 build and check with PowerShell scripts that Wine and Proton cannot run: there the launcher says so
(@t4.no_powershell) instead of starting them; newer ones run on Python.
On Windows nothing is asked. The CJK fallback list keeps Windows' fonts first and adds the Linux ones. The T5DR
problem check's wine_graphics finding has its texts. No PowerShell, Wine or game is started here."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openrecomp import app, wine
from openrecomp.adapters import support

ROOT = Path(__file__).parents[1]


class Fn:
    def __init__(self, ret):
        self.ret = ret

    def __call__(self):
        return self.ret


class WineNtdll:
    wine_get_version = Fn(b"10.0")


class WindowsNtdll:
    pass


def never(*_a, **_k):
    raise AssertionError("PowerShell was started")


class Detect(unittest.TestCase):
    def test_stand_ins(self):
        self.assertEqual(wine.wine_version(WineNtdll()), "10.0")
        self.assertIsNone(wine.wine_version(WindowsNtdll()))

    @unittest.skipUnless(os.name == "nt", "Windows")
    def test_this_pc_is_windows(self):
        self.assertIsNone(wine.wine_version())
        with mock.patch.object(wine.subprocess, "run", never):
            self.assertTrue(wine.powershell_works())         # nothing started on Windows


class PowerShell(unittest.TestCase):
    def test_answers(self):
        self.assertTrue(wine.powershell_works(run=never, wine=None) if os.name == "nt" else True)
        silent = lambda *a, **k: subprocess.CompletedProcess(a[0], 0, "", "")    # Wine's stand-in: no output
        self.assertFalse(wine.powershell_works(run=silent, wine="10.0"))
        ok = lambda *a, **k: subprocess.CompletedProcess(a[0], 0, "orpsok\r\n", "")
        self.assertTrue(wine.powershell_works(run=ok, wine="10.0"))

        def missing(*_a, **_k):
            raise FileNotFoundError("powershell.exe")
        self.assertFalse(wine.powershell_works(run=missing, wine="10.0"))


class Adapters(unittest.TestCase):
    def test_t4_build_refused_without_powershell(self):
        from openrecomp.adapters import t4

        class Fake:
            _online_work_active = running = _building = lambda self: False
            _build_by_powershell = lambda self: True
        with mock.patch.object(wine, "powershell_works", return_value=False):
            with self.assertRaises(RuntimeError) as e:
                t4.T4.build_start(Fake())
            self.assertEqual(str(e.exception), "@t4.no_powershell")

    def test_t4_releases_from_017_build_without_powershell(self):
        from openrecomp.adapters import t4
        for command, wanted in ((["powershell.exe", "-File", "build_game.ps1"], True), (["C:\\T4\\python\\python.exe", "-I"], False)):
            fake = mock.Mock(core=mock.Mock(build_command=lambda iso, command=command: command))
            self.assertIs(t4.T4._build_by_powershell(fake), wanted)
        self.assertTrue(t4.T4._build_by_powershell(mock.Mock(core=None)))

    def test_t4_direct_scripts_refused_without_powershell(self):
        from openrecomp.adapters import t4_online
        cancel = mock.Mock(is_set=lambda: False)
        with mock.patch.object(wine, "powershell_works", return_value=False), \
                mock.patch.object(t4_online.subprocess, "Popen", never):
            with self.assertRaises(t4_online.DirectCheckError) as e:
                t4_online.T4Direct._direct_process(object(), ["powershell.exe", "-File", "x.ps1"], cancel)
            self.assertEqual(str(e.exception), "@t4.no_powershell")


class Start(unittest.TestCase):
    """What the launcher does when play-on-linux.sh started it (tools/linux)."""
    def start(self, root, version="11.0", set_fonts=lambda: None):
        calls = []
        done = wine.linux_start(root, run=lambda command, **kw: calls.append((command, kw["cwd"])),
                                version=lambda: version, set_fonts=set_fonts,
                                unix=lambda path: "/home/pläyer/" + os.path.basename(path) if os.path.isfile(path) else None)
        return done, calls

    def test_nothing_on_windows(self):
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(self.start(root, version=None), (False, []))
            self.assertEqual(os.listdir(root), [])

    def test_mark_script_and_execute_bit(self):
        with tempfile.TemporaryDirectory() as root:
            def broken():
                raise OSError("registry")
            done, calls = self.start(root, set_fonts=broken)
            self.assertEqual((done, len(calls), calls[0][1]), (True, 1, root))
            self.assertEqual(calls[0][0], ["start.exe", "/unix", "/bin/chmod", "755", "/home/pläyer/" + wine.START])
            self.assertTrue((Path(root) / "logs" / "linux-opened").is_file())
            own = (ROOT / "openrecomp" / "linux" / wine.START).read_bytes()
            script = Path(root) / wine.START
            self.assertEqual(script.read_bytes(), own)
            script.write_bytes(b"#!/bin/bash\nold\n")              # after an update of the launcher
            self.start(root)
            self.assertEqual(script.read_bytes(), own)
            self.assertEqual(sorted(os.listdir(root)), ["logs", wine.START])

    def test_the_linux_name_is_wines_answer(self):
        import ctypes
        kept, asked = ctypes.create_string_buffer("/home/pläyer/x y.sh".encode()), []

        def ask(path):
            asked.append(path)
            return ctypes.addressof(kept) if path.endswith(".sh") else None
        kernel = mock.Mock(wine_get_unix_file_name=mock.Mock(side_effect=ask))
        self.assertEqual(wine.unix_path(os.path.join("here", "x y.sh"), kernel), "/home/pläyer/x y.sh")
        self.assertEqual(asked, [os.path.abspath(os.path.join("here", "x y.sh"))])
        self.assertIsNone(wine.unix_path("nothing", kernel))
        self.assertIsNone(wine.unix_path("x.sh", object()), "Windows has no such function")

    def test_a_folder_that_cannot_be_written_stops_nothing(self):
        with tempfile.TemporaryDirectory() as root:
            (Path(root) / "logs").write_bytes(b"")
            (Path(root) / (wine.START + ".new")).mkdir()
            self.assertEqual(self.start(root), (True, []))

    def test_the_shipped_script_is_the_written_one(self):
        sys.path.insert(0, str(ROOT / "tools" / "linux"))
        self.addCleanup(sys.path.remove, str(ROOT / "tools" / "linux"))
        import play_on_linux
        self.assertEqual((ROOT / "openrecomp" / "linux" / wine.START).read_bytes(), play_on_linux.text("openrecomp"))


class Texts(unittest.TestCase):
    def test_keys_in_every_catalog(self):
        keys = ("t4.no_powershell", "support.finding.wine_graphics.title", "support.finding.wine_graphics.fix")
        for path in sorted((ROOT / "openrecomp" / "i18n").glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            for key in keys:
                self.assertTrue(data.get(key), (path.name, key))
        self.assertEqual(support.FINDINGS["wine_graphics"], ("@support.finding.wine_graphics.title",
                                                             "@support.finding.wine_graphics.fix"))

    def test_cjk_fallbacks_keep_windows_first(self):
        self.assertEqual(app.CJK_FALLBACKS[:2], ["Yu Gothic UI", "Malgun Gothic"])
        self.assertIn("Noto Sans CJK JP", app.CJK_FALLBACKS)


if __name__ == "__main__":
    unittest.main()
