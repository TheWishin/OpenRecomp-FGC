"""The Online login card shows its focused row when the card is new (Back from the direct page lands on the Direct
connection row at the card's end) and when the window gets smaller. 1280x720, offscreen, synthetic data."""
import os
from pathlib import Path
import unittest

os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ.setdefault("QT_QUICK_BACKEND", "software")

from PySide6.QtCore import QPointF, QUrl
from PySide6.QtGui import QFontDatabase, QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine

from openrecomp.app import UI_DIR
from test_ui_loads import FakeBackend, spin, wait_pages


def scene_items(parent):
    for child in parent.childItems():
        yield child
        yield from scene_items(child)


class LoginCardReveal(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        for font in (Path(UI_DIR) / "fonts").glob("*.ttf"):
            QFontDatabase.addApplicationFont(str(font))

    def setUp(self):
        from tools.online_shots import scene
        self.nav = scene("t4", "disconnect_retry", "en")
        self.nav.dry = True
        self.backend = FakeBackend(self.nav)
        self.engine = QQmlApplicationEngine()
        self.warnings = []
        self.engine.warnings.connect(lambda ws: self.warnings.extend(w.toString() for w in ws))
        self.engine.setInitialProperties({"backend": self.backend, "wantFull": False})
        self.engine.load(QUrl.fromLocalFile(str(Path(UI_DIR) / "Main.qml")))
        self.assertTrue(self.engine.rootObjects(), self.warnings)
        self.win = self.engine.rootObjects()[0]
        self.win.setWidth(1280)
        self.win.setHeight(720)
        self.win.show()
        wait_pages(self.win)

    def tearDown(self):
        self.win.setProperty("allowClose", True)
        self.win.close()
        del self.win
        del self.engine
        self.assertEqual(self.warnings, [])

    def publish(self):
        from tools.online_shots import snapshot
        self.backend._v = snapshot(self.nav)
        self.backend.viewChanged.emit()           # one signal only, as when Back swaps the direct page for the card
        wait_pages(self.win)
        spin(60)

    def viewport(self):
        found = [item for item in scene_items(self.win.contentItem()) if item.objectName() == "loginViewport"]
        self.assertTrue(found, "loginViewport")
        return found[0]

    def focus_last_footer_row(self):
        items = self.nav.items()
        footer = [n for n, item in enumerate(items) if item.get("region") == "login" or item.get("id") in
                  ("online_server", "online_fingerprint", "mode_direct", "native")]
        self.assertTrue(footer)
        self.nav.focus[self.nav.key()] = footer[-1]
        return items[footer[-1]]

    def assert_focused_link_inside(self, label):
        viewport = self.viewport()
        links = [item for item in scene_items(viewport) if item.objectName() == "loginLinkLabel" and item.isVisible()
                 and item.property("text") == label]
        self.assertTrue(links, label)
        top = links[0].mapToItem(viewport, QPointF()).y()
        self.assertGreaterEqual(top, -1)
        self.assertLessEqual(top + links[0].height(), viewport.height() + 1,
                             "contentY %s, viewport %s" % (viewport.property("contentY"), viewport.height()))

    def test_a_new_card_shows_the_row_the_focus_landed_on(self):
        from openrecomp import i18n
        self.nav.screen = "start"                  # another page first: the card is made anew afterwards
        self.publish()
        self.nav.screen = "hub"
        row = self.focus_last_footer_row()
        self.publish()
        self.assertGreater(self.viewport().property("contentY"), 0)
        self.assert_focused_link_inside(i18n.text("en", row["label"][1:]) if row["label"].startswith("@")
                                        else row["label"])

    def test_a_smaller_window_keeps_the_focused_row_in_view(self):
        from openrecomp import i18n
        self.win.setWidth(1920)
        self.win.setHeight(1080)
        row = self.focus_last_footer_row()
        self.publish()
        self.win.setWidth(1280)
        self.win.setHeight(720)
        spin(120)
        self.assertGreater(self.viewport().property("contentY"), 0)
        self.assert_focused_link_inside(i18n.text("en", row["label"][1:]) if row["label"].startswith("@")
                                        else row["label"])


if __name__ == "__main__":
    unittest.main()
