"""Pad startup and old installed readers must never enter the legacy joystick driver."""
import ast
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest import mock

class ReaderSafety(unittest.TestCase):
    def test_launcher_never_calls_legacy_joystick_api(self):
        folder = Path(__file__).resolve().parents[1] / "openrecomp"
        calls = []
        for path in folder.rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
                if isinstance(node, ast.Call):
                    name = getattr(node.func, "attr", getattr(node.func, "id", ""))
                    if name.startswith("joyGet"):
                        calls.append(f"{path.relative_to(folder)}:{node.lineno}: {name}")
        self.assertEqual(calls, [])

    def test_legacy_t5_install_never_constructs_or_scans_winmm(self):
        from test_t5_controls_no_tk import PadBindingsWithoutTk, Subject, make_install
        imports = PadBindingsWithoutTk()
        imports.setUp()
        self.addCleanup(imports.tearDown)
        with tempfile.TemporaryDirectory() as folder:
            root = make_install(folder, "legacy-reader")
            path = Path(root) / "lobby/t5lobby/padnav.py"
            path.write_text(textwrap.dedent('''
                touched = []
                class Source:
                    def __init__(self, *args, **kwargs):
                        touched.append(type(self).__name__)
                        self.slots = {}
                    def scan(self):
                        touched.append("scan " + type(self).__name__)
                    def read(self):
                        return []
                class XInputSource(Source): pass
                class HidSource(Source): pass
                class KeyboardSource(Source): pass
                class WinMMSource:
                    def __init__(self, *args, **kwargs):
                        raise AssertionError("legacy driver must never be touched")
                def default_sources(keyboard=False):
                    return [XInputSource(), HidSource(), WinMMSource()]
            '''), encoding="utf-8")
            adapter = Subject(root)
            self.assertTrue(adapter.controls_supported())
            module = adapter._controls_modules[3]
            with mock.patch.dict(os.environ, {}, clear=True), \
                    mock.patch("openrecomp.adapters.t5_controls.os.name", "nt"):
                sources = adapter._controls_sources(module)
            for source in sources:
                source.scan()
                source.read()
            self.assertEqual([type(source).__name__ for source in sources],
                             ["XInputSource", "HidSource", "KeyboardSource"])
            self.assertFalse(any("WinMM" in name for name in module.touched))

    @unittest.skipUnless(sys.platform == "win32", "Windows native reader startup")
    def test_native_reader_list_starts_in_child_process(self):
        with tempfile.TemporaryDirectory() as folder:
            env = dict(os.environ, OPENRECOMP_TESTING="1")
            for key in ("OPENRECOMP_HOME", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME"):
                env[key] = folder
            code = """
from types import SimpleNamespace
from openrecomp.app import Backend
from openrecomp.pad import HidPlayStationReader, XInputReader
backend = SimpleNamespace(pads=None, _pad_root=None)
Backend._load_pads(backend, [])
assert [type(reader) for reader in backend.pads.readers] == [XInputReader, HidPlayStationReader]
backend.pads.poll()
backend.pads.return_requested(0.016)
backend.pads.reset_return()
backend.pads.forget()
print('native readers started and paused')
"""
            result = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1],
                                    env=env, capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("native readers started and paused", result.stdout)


if __name__ == "__main__":
    unittest.main()
