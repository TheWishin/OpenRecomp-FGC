"""Pages that change faster than they load: no crash of the launcher and no QML warning.

A page that was still loading in slices while the next one was already wanted was torn down half made: its bindings
ran without a parent and with the next page's data, and sometimes the launcher ended with an access violation.
"""
import time
import unittest

from PySide6.QtCore import QCoreApplication

import test_online_ui as scene


class PageChange(unittest.TestCase):
    setUpClass = scene.OnlineScene.__dict__["setUpClass"]

    def test_every_page_to_every_other_page_at_any_moment(self):
        adapter = scene.Fake(scene.manifest())
        state = dict(phase="offline", message="@online.offline", name="Player", account=False, queue="", match={},
                     saved_available=True)
        adapter.online_supported = lambda: True
        adapter.online_state = lambda: dict(state)
        adapter.text_value = lambda tid: "Player"
        nav = scene.Nav([scene.Game(adapter.m, adapter)], language="en")
        nav.dry = True
        backend = scene.FakeBackend(nav)
        engine = scene.QQmlApplicationEngine()
        warnings, views = [], []
        engine.warnings.connect(lambda ws: warnings.extend(w.toString() for w in ws))
        engine.setInitialProperties({"backend": backend, "wantFull": False})
        engine.load(scene.QUrl.fromLocalFile(str(scene.Path(scene.UI_DIR) / "Main.qml")))
        self.assertTrue(engine.rootObjects(), warnings)
        for screen, section, phase in (("start", "online", "offline"), ("hub", "online", "offline"),
                                       ("hub", "online", "logged_in"), ("hub", "online", "matched"),
                                       ("hub", "settings", "offline"), ("hub", "build", "offline"),
                                       ("hub", "controls", "offline")):
            nav.screen = screen
            nav.sec[nav.game.id] = section
            state.update(phase=phase, match=dict(opponent="Other player", ping=42) if phase == "matched" else {})
            views.append((f"{screen}/{section}/{phase}", nav.view()))
        turn = 0
        try:
            for _round in range(3):
                for name, first in views:
                    for other, then in views:
                        if first is then:
                            continue
                        backend._v = first
                        backend.viewChanged.emit()
                        end = time.perf_counter() + (turn * 7 % 30) / 1000
                        while time.perf_counter() < end:
                            QCoreApplication.processEvents()
                        backend._v = then
                        backend.viewChanged.emit()
                        QCoreApplication.processEvents()
                        turn += 1
                        self.assertEqual(warnings, [], f"{name} -> {other}")
        finally:
            del engine


if __name__ == "__main__":
    unittest.main()
