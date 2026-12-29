"""Real QML geometry for local-player Controls, using art-free adapter fixtures."""
import importlib.util
import os
from pathlib import Path
import tempfile
import unittest

from tools import controls_local_shots as shots


class LocalControlsFixtures(unittest.TestCase):
    def test_real_adapters_project_both_keyboard_players_without_any_game_art(self):
        with tempfile.TemporaryDirectory() as folder:
            for game in shots.GAMES:
                for mode in shots.MODES:
                    with self.subTest(game=game, mode=mode):
                        nav = shots.scene(game, mode, "en", Path(folder) / game / mode)
                        try:
                            view = shots.snapshot(nav)
                            self.assertEqual(view["hero"], "")
                            self.assertEqual(nav.game.a.controls_local_setup()["mode"], mode)
                            tabs = view["bindingsPage"]["tabs"]
                            self.assertGreaterEqual(sum(tab["type"] == "keyboard" for tab in tabs), 2)
                            self.assertEqual(bool(view["bindingsPage"]["detail"]["onlineHint"]), game == "t4" or mode != "one")
                            if mode == "two_keyboards":
                                self.assertTrue(next(tab for tab in tabs if tab["active"])["label"].startswith("P2"))
                        finally:
                            nav.game.a.controls_close()


@unittest.skipUnless(importlib.util.find_spec("PySide6"), "PySide6 is required for QML geometry")
class LocalControlsGeometry(unittest.TestCase):
    def test_controller_focus_stays_visible_through_every_row_at_the_minimum_window(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        with tempfile.TemporaryDirectory() as folder:
            renderer = None
            try:
                for game in shots.GAMES:
                    nav = shots.scene(game, "two_keyboards", "de", Path(folder) / game)
                    try:
                        if renderer is None:
                            renderer = shots.SceneWindow(nav)
                        for index, row in enumerate(nav.items()):
                            if row.get("kind") == "group":
                                continue
                            nav.focus[nav.key()] = index
                            layout = renderer.publish(nav, 960, 540)
                            with self.subTest(game=game, row=row.get("id")):
                                self.assertEqual(layout["problems"], [], layout)
                    finally:
                        nav.game.a.controls_close()
            finally:
                if renderer is not None:
                    renderer.close()

    def test_help_and_online_rules_fit_all_languages_down_to_the_minimum_window(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        os.environ.setdefault("QT_QUICK_BACKEND", "software")
        with tempfile.TemporaryDirectory() as folder:
            renderer = None
            try:
                for game in shots.GAMES:
                    for language in sorted(path.stem for path in (shots.ROOT / "openrecomp/i18n").glob("*.json")):
                        for mode in shots.MODES:
                            nav = shots.scene(game, mode, language, Path(folder) / game / language / mode)
                            try:
                                if renderer is None:
                                    renderer = shots.SceneWindow(nav)
                                for width, height in ((1920, 1080), (1280, 720), (960, 540)):
                                    with self.subTest(game=game, language=language, mode=mode, size=(width, height)):
                                        layout = renderer.publish(nav, width, height)
                                        self.assertEqual(layout["problems"], [], layout)
                                        self.assertEqual(renderer.warnings, [])
                                for fid in ("ctl:device",):
                                    items = nav.items()
                                    nav.focus[nav.key()] = next(i for i, row in enumerate(items) if row.get("id") == fid)
                                    layout = renderer.publish(nav, 1280, 720)
                                    self.assertEqual(layout["problems"], [], layout)
                                    self.assertFalse(nav.view()["bindingsPage"]["detail"]["onlineHint"])
                            finally:
                                nav.game.a.controls_close()
            finally:
                if renderer is not None:
                    renderer.close()

    def test_tab_reveal_is_minimal_and_live_updates_preserve_manual_scroll(self):
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
        with tempfile.TemporaryDirectory() as folder:
            nav = shots.scene("t4", "two_keyboards", "de", folder, pad_count=4)
            renderer = shots.SceneWindow(nav)
            try:
                renderer.publish(nav, 1280, 720)
                viewport = next(item for item in shots.descendants(renderer.window.contentItem())
                                if item.objectName() == "bindingsTabViewport")
                tabs = nav.view()["bindingsPage"]["tabs"]
                nav._ctl_select(nav.game, tabs[-1]["id"])
                renderer.publish(nav, 1280, 720)
                end = viewport.property("contentX")
                self.assertGreater(end, 0)
                renderer.publish(nav, 1280, 720)
                self.assertAlmostEqual(viewport.property("contentX"), end)
                viewport.setProperty("contentX", 0)
                nav.game.a.reader.keys = {"W"}
                renderer.publish(nav, 1280, 720)
                self.assertAlmostEqual(viewport.property("contentX"), 0)
                right = next(item for item in shots.descendants(renderer.window.contentItem())
                             if item.objectName() == "bindingsTabsRight")
                self.assertTrue(right.isVisible())
                nav._ctl_select(nav.game, tabs[0]["id"])
                renderer.publish(nav, 1280, 720)
                self.assertAlmostEqual(viewport.property("contentX"), 0)
            finally:
                nav.game.a.controls_close()
                renderer.close()


if __name__ == "__main__":
    unittest.main()
