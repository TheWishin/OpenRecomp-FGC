"""The TAG2 tile's pages load and change without one QML or Qt warning (docs/TAG2_DEV.md, "Tests").

The real QML scene (Main.qml, offscreen) with the real Tag2 adapter of games/tag2.json and a Core that only answers
(no process, no network). Every state a player can meet: found and built, found but not built (with and without the
C++ tools), found with an unknown Core, not found with the test switch, the live rows (switched on, signed out and
signed in, with the fighter grid), and the no-audio question. Nothing is started: the navigation runs dry, the
adapter's process starter raises, and confirm is never pressed on a start row.
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QUICK_BACKEND", "software")
# The offscreen platform looks for fonts beside Qt, where PySide6 ships none: that one warning belongs to the test
# platform and is ignored below. QT_QPA_FONTDIR is not set here: discover imports every module first, so it would
# change the fonts of every other test in the suite.
PLATFORM_ONLY = ("QFontDatabase: Cannot find font directory",)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QtMsgType, QUrl, qInstallMessageHandler  # noqa: E402
from PySide6.QtGui import QFontDatabase, QGuiApplication  # noqa: E402
from PySide6.QtQml import QQmlApplicationEngine  # noqa: E402

from openrecomp import manifest as mf  # noqa: E402
from openrecomp.adapters.tag2 import Tag2  # noqa: E402
from openrecomp.adapters.tag2_core import Call  # noqa: E402
from openrecomp.app import UI_DIR, load_games  # noqa: E402
from openrecomp.nav import Game, Nav  # noqa: E402
from test_ui_loads import FakeBackend, spin, wait_pages  # noqa: E402

START_ROWS = {"start", "own", "native", "tag2_play_online", "tag2_ranked", "tag2_sign_in", "tag2_register"}
TRUSTED_SETTINGS = dict(SkipStartupIntros=True, GraphicsBackend="vulkan", RenderScale=2, PresentVSync=False)


class AnsweringCore:
    """Stands where tag2_core.Core stands: answers settings, keeps requests open, never starts a process."""

    def __init__(self, problem=""):
        self.why = problem
        self.requests = []
        self.on_event = None

    def problem(self):
        return self.why

    def request(self, op, **fields):
        self.requests.append(op)
        return Call(op)

    def call(self, op, timeout=30, **fields):
        self.requests.append(op)
        return dict(TRUSTED_SETTINGS, **fields.get("values", {}))

    def close(self):
        pass


def never_started(*_args, **_kwargs):
    raise AssertionError("a process was started")


class Tag2PagesQuiet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])
        for font in (Path(UI_DIR) / "fonts").glob("*.ttf"):
            QFontDatabase.addApplicationFont(str(font))

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        env = mock.patch.dict(os.environ, {"OPENRECOMP_HOME": str(self.base / "home"),
                                           "USERPROFILE": str(self.base / "profile"),
                                           "OPENRECOMP_TAG2_ONLINE": "0", "OPENRECOMP_TAG2_SHELF": "0"})
        env.start()
        self.addCleanup(env.stop)
        self.manifest = next(m for m in mf.load_all()[0] if m["id"] == "tag2")
        self.messages = []

        def on_message(kind, _context, text):
            if kind in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg) \
                    and not text.startswith(PLATFORM_ONLY):
                self.messages.append(text)
        qInstallMessageHandler(on_message)
        self.addCleanup(qInstallMessageHandler, None)

    # ------------------------------------------------------------------------------------------- a TAG2 PC folder
    def install(self, built=True, account=False, name="TAG2-PC"):
        root = self.base / name
        (root / "local" / "native").mkdir(parents=True)
        (root / "Tag2Launcher.exe").write_text("inert test file", encoding="ascii")
        (root / "state.json").write_text(json.dumps(dict(highest_version="0.16.36")), encoding="utf-8")
        (root / "local" / "launcher-settings.json").write_text(json.dumps(TRUSTED_SETTINGS), encoding="utf-8")
        if built:
            entry = root / "never-executed.exe"
            entry.write_text("inert test file", encoding="ascii")
            (root / "local" / "native" / "current.json").write_text(json.dumps(dict(Entrypoint=str(entry))),
                                                                    encoding="utf-8")
        if account:
            (root / "local" / "account.dat").write_bytes(b"\x01not-a-real-sign-in")
        return root

    def adapter(self, root=None, problem="", tools=True, audio=True):
        config = {"roots": {"tag2": str(root)}} if root else {}
        a = Tag2(dict(self.manifest, adapter="tag2"), config, core=AnsweringCore(problem), popen=never_started)
        a.build_tools = lambda: tools
        a.audio_output = lambda: audio
        return a

    # ------------------------------------------------------------------------------------------- the scene
    def scene(self, a):
        nav = Nav([Game(dict(self.manifest, adapter="tag2"), a)])
        nav.dry = True
        backend = FakeBackend(nav)
        engine = QQmlApplicationEngine()
        warnings = []
        engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        engine.setInitialProperties({"backend": backend, "wantFull": False})
        engine.load(QUrl.fromLocalFile(os.path.join(UI_DIR, "Main.qml")))
        self.assertTrue(engine.rootObjects(), warnings)
        window = engine.rootObjects()[0]
        window.show()
        wait_pages(window)
        self.addCleanup(self.close, engine, window)
        return nav, backend, engine, window, warnings

    @staticmethod
    def close(engine, window):
        window.setProperty("allowClose", True)
        window.close()
        spin(10)
        engine.deleteLater()

    def go(self, nav, backend, action):
        if action == "confirm" and nav.screen == "hub" and not nav.overlay:
            items = nav.items()
            row = items[nav.focus_index(items)] if items else {}
            self.assertNotIn(row.get("id"), START_ROWS)
            self.assertNotEqual(row.get("verb"), "@start")
        self.assertNotEqual(action, "play")
        backend.go(action)
        spin(30)

    def walk(self, nav, backend, window, confirm_rows=()):
        """Shelf -> hub (or the folder picker and back), every section, every row by pad; confirm only on the rows
        named (pages that open from a row: text fields, the fighter grid)."""
        self.go(nav, backend, "confirm")
        if nav.overlay:
            wait_pages(window)
            self.go(nav, backend, "back")
        if nav.screen != "hub":
            g = nav.games[0]
            nav._select_game(g)
            nav.screen = "hub"
            backend.refresh()
        wait_pages(window)
        seen = []
        for sec in nav.sections():
            for _ in range(6):
                if nav.section() == sec:
                    break
                self.go(nav, backend, "next")
            nav.focus[nav.key()] = 0
            backend.refresh()
            wait_pages(window)
            for _ in range(len(nav.items()) + 1):
                items = nav.items()
                row = items[nav.focus_index(items)]
                if row.get("id") in confirm_rows:
                    self.go(nav, backend, "confirm")
                    wait_pages(window)
                    self.go(nav, backend, "back")
                seen.append((sec, row.get("id")))
                self.go(nav, backend, "down")
        self.go(nav, backend, "back")
        return seen

    def assertQuiet(self, warnings):
        spin(60)
        self.assertEqual(warnings, [])
        self.assertEqual(self.messages, [])

    # ------------------------------------------------------------------------------------------- the states
    def test_found_built_and_known(self):
        a = self.adapter(self.install())
        nav, backend, _engine, window, warnings = self.scene(a)
        seen = self.walk(nav, backend, window)
        self.assertIn(("play", "tag2_backend"), seen)
        self.assertIn(("build", "folder"), seen)
        self.assertQuiet(warnings)

    def test_a_setting_changed_on_its_cycler(self):
        a = self.adapter(self.install())
        nav, backend, _engine, window, warnings = self.scene(a)
        self.go(nav, backend, "confirm")
        wait_pages(window)
        while nav.items()[nav.focus_index(nav.items())].get("id") != "tag2_scale":
            self.go(nav, backend, "down")
        nav.dry = False             # a setting is changed through the (answering) Core; nothing can start from here
        self.go(nav, backend, "right")
        self.assertIn("settings_set", a.core.requests)
        self.assertEqual(a.settings()[2]["value"], 3)
        self.assertQuiet(warnings)

    def test_found_but_not_built(self):
        for tools in (True, False):
            with self.subTest(tools=tools):
                a = self.adapter(self.install(built=False, name="TAG2-PC-%s" % tools), tools=tools)
                self.assertEqual(a.status()["detail"],
                                 "@tag2.install.not_built" if tools else "@tag2.install.not_built_tools")
                nav, backend, _engine, window, warnings = self.scene(a)
                self.walk(nav, backend, window)
                self.assertQuiet(warnings)

    def test_found_with_a_core_this_launcher_does_not_know(self):
        a = self.adapter(self.install(), problem="@tag2.core_unknown")
        nav, backend, _engine, window, warnings = self.scene(a)
        self.walk(nav, backend, window)
        self.assertQuiet(warnings)

    def test_not_found_with_the_test_switch(self):
        with mock.patch.dict(os.environ, {"OPENRECOMP_TAG2_SHELF": "1"}):
            a = self.adapter()
            self.assertFalse(a.found())
            self.assertTrue(a.shelf_visible())
            nav, backend, _engine, window, warnings = self.scene(a)
            seen = self.walk(nav, backend, window)
        self.assertIn(("build", "folder"), seen)
        self.assertQuiet(warnings)

    def test_not_found_without_the_switch_has_no_tile(self):
        games, _problems = load_games({})
        self.assertNotIn("tag2", [g.id for g in games])

    def test_the_live_rows_signed_out_and_signed_in(self):
        with mock.patch.dict(os.environ, {"OPENRECOMP_TAG2_ONLINE": "1"}):
            for account in (False, True):
                with self.subTest(signed_in=account):
                    a = self.adapter(self.install(account=account, name="TAG2-PC-%s" % account))
                    if account:
                        a.set_fighter("3")
                    nav, backend, _engine, window, warnings = self.scene(a)
                    seen = self.walk(nav, backend, window, confirm_rows=("online_name", "tag2_team_0"))
                    self.assertIn(("online", "tag2_team_0" if account else "tag2_sign_in"), seen)
                    self.assertQuiet(warnings)

    def test_the_no_audio_question(self):
        a = self.adapter(self.install(), audio=False)
        nav, backend, _engine, window, warnings = self.scene(a)
        self.go(nav, backend, "confirm")
        started = []
        nav._start_checked(nav.games[0], "start", lambda: started.append(1))
        backend.refresh()
        wait_pages(window)
        self.assertEqual((nav.overlay, nav.confirm_kind), ("dialog", "start_warning"))
        self.go(nav, backend, "back")
        self.assertEqual(started, [])
        self.assertQuiet(warnings)


class NoSuiteWideQtSettings(unittest.TestCase):
    def test_no_test_module_sets_the_font_folder_for_the_whole_suite(self):
        """QT_QPA_FONTDIR set while discover imports the modules gave every later Qt test other fonts: in the full
        suite a Japanese Settings tab no longer fitted and test_online_ui saw QML warnings (G1 of 0.1.9)."""
        setter = "environ" + ".setdefault(\"QT_QPA_FONTDIR\""
        for module in Path(__file__).parent.glob("*.py"):
            text = module.read_text(encoding="utf-8")
            with self.subTest(module=module.name):
                self.assertNotIn(setter, text)
                self.assertNotIn("environ[\"QT_QPA_FONTDIR\"]", text)


if __name__ == "__main__":
    unittest.main()
