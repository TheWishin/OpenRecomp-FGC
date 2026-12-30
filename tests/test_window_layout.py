"""No word is broken in the middle and nothing is cut: shelf, settings, online page and match page of all four games, in
all seven languages, at 960x540; test_window_layout_720 does 1280x720 (tools/window_layout.py lists the places and writes the pictures)."""
import unittest

from openrecomp import i18n
from tools import window_layout


class Measuring(unittest.TestCase):
    def test_line_ends(self):
        for before, after, whole in (("N", "Ü", True), (" ", "a", False), ("-", "a", False), ("ー", "ト", False),
                                     ("신", "청", True), ("必", "要", False)):
            with self.subTest(before + after):
                self.assertEqual(window_layout.may_end(before, after), not whole)

    def test_a_broken_word_and_a_cut_row_are_found(self):
        window = window_layout.Window()
        self.addCleanup(window.close)
        nav = window_layout.shelf_nav("de")
        window.show(nav, (960, 540))
        self.assertEqual(window_layout.measure(window.win), [])
        label = next(i for i in window_layout.items(window.win) if i.objectName() == "promptLabel" and i.property("text"))
        label.setProperty("text", "HAUPTMENÜHAUPTMENÜ")
        label.setWidth(60)
        self.assertIn("broken-word", {reason for reason, _name, _text in window_layout.measure(window.win)})


def layout(language, size):
    def test(self):
        found, warnings, shown = window_layout.run([language], [size])
        self.assertGreater(shown, 150)
        self.assertEqual(window_layout.places(found), {})
        self.assertEqual(warnings, [])
    return test


def layouts(size):
    return {"test_" + language.replace("-", "_"): layout(language, size) for language in i18n.LANGUAGES}


Layout = type("Layout", (unittest.TestCase,), layouts((960, 540)))


if __name__ == "__main__":
    unittest.main()
