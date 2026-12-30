# SPDX-License-Identifier: MIT
"""The offscreen shelf uses local artwork even before the player adds a release."""
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest import mock

import test_ui_polish
from openrecomp import ps2_games
from openrecomp.adapters.base import Missing
from openrecomp.nav import Game
from test_ui_loads import spin
from tools.package_release import SOURCE_FILES
from tools.t4_test_bundle import OMITTED_BRANDING


class PS2Payload(unittest.TestCase):
    def test_release_includes_the_two_landscapes_and_their_adapters(self):
        expected = {"openrecomp/ui/assets/ps2-summit.svg", "openrecomp/ui/assets/ps2-crossing.svg",
                    "openrecomp/game_kinds.py", "openrecomp/ps2_games.py"}
        expected.update("openrecomp/adapters/" + name + ".py" for name in
                        ("ps2", "ps2_core", "ps2_install", "ps2_online", "ps2_support",
                         "recomp_game", "release_install", "online_family"))
        self.assertFalse(expected - SOURCE_FILES)
        self.assertTrue({p for p in expected if p.endswith(".svg")} <= OMITTED_BRANDING)


class PS2Artwork(unittest.TestCase):
    setUpClass = classmethod(test_ui_polish.ScenePolish.setUpClass.__func__)
    setUp = test_ui_polish.ScenePolish.setUp
    tearDown = test_ui_polish.ScenePolish.tearDown
    named = test_ui_polish.ScenePolish.named
    publish = test_ui_polish.ScenePolish.publish

    wait_pages = test_ui_polish.ScenePolish.wait_pages

    def test_landscapes_are_specific_to_the_two_preview_cards(self):
        self.assertFalse(any(item.isVisible() for item in self.named("shelfLandscape")))
        self.nav.games.extend(Game(m, Missing(m)) for m in ps2_games.manifests())
        for index, name in enumerate(("ps2-summit.svg", "ps2-crossing.svg"), 1):
            self.nav.start_focus = index
            self.publish()
            images = [item for item in self.named("shelfLandscape") if item.isVisible()]
            self.assertEqual(len(images), 2)
            focused = max(images, key=lambda item: item.width())
            self.assertEqual(focused.property("source").fileName(), name)
            for _ in range(100):
                if focused.property("paintedWidth") > 0:
                    break
                spin(10)
            self.assertGreater(focused.property("paintedWidth"), 0)
            self.assertGreater(focused.property("paintedHeight"), 0)


class PackageWithoutPictures(unittest.TestCase):
    """The release leaves the launcher's picture files out: every page of the PS2 games loads without asking for one."""
    setUpClass = classmethod(test_ui_polish.ScenePolish.setUpClass.__func__)

    def test_shelf_and_pages_ask_for_no_missing_picture(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtQml import QQmlApplicationEngine
        from openrecomp.app import UI_DIR
        from openrecomp.nav import Nav
        from test_ui_loads import FakeBackend
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        ui = Path(temp.name) / "ui"
        shutil.copytree(UI_DIR, ui)
        for name in OMITTED_BRANDING:
            (ui / Path(name).relative_to("openrecomp/ui")).unlink(missing_ok=True)
        with mock.patch.object(ps2_games, "LANDSCAPES", ui / "assets"):
            nav = Nav([Game(m, Missing(m)) for m in ps2_games.manifests()], language="en")
            nav.dry = True
            backend, engine, warnings = FakeBackend(nav), QQmlApplicationEngine(), []
            engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
            engine.setInitialProperties({"backend": backend, "wantFull": False})
            engine.load(QUrl.fromLocalFile(str(ui / "Main.qml")))
            self.assertTrue(engine.rootObjects(), warnings)
            try:
                spin(60)
                self.win = engine.rootObjects()[0]
                seen = lambda name: [i for i in test_ui_polish.ScenePolish.named(self, name) if i.isVisible()]  # noqa: E731
                self.assertEqual(seen("shelfLandscape"), [])
                self.assertGreaterEqual(len(seen("shelfDecoration")), 2)     # the number instead
                nav.screen = "hub"
                for game in nav.games:
                    nav.game = game
                    for section in ("online", "build", "settings", "controls"):
                        nav.sec[game.id] = section
                        backend._v = nav.view()
                        self.assertEqual(backend._v["gameTheme"], game.id)
                        backend.viewChanged.emit()
                        spin(60)
                self.assertEqual(warnings, [])
            finally:
                del engine
