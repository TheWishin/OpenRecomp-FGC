"""Author metadata cannot opt into Qt rich text or remote inline images."""
from pathlib import Path
import json
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


class AuthorTextSafety(unittest.TestCase):
    def test_author_facing_text_items_explicitly_use_plain_text(self):
        for name in ("Shelf.qml", "Hub.qml", "Main.qml", "Overlays.qml", "BuildPage.qml", "BuildAction.qml", "SessionPage.qml", "PageLoader.qml"):
            source = (ROOT / "openrecomp" / "ui" / name).read_text(encoding="utf-8")
            blocks = re.findall(r"\bText\s*\{(.*?)\}", source, re.S)
            self.assertTrue(blocks, name)
            for block in blocks:
                with self.subTest(file=name, text=block[:70]):
                    self.assertRegex(block, r"\btextFormat:\s*Text\.PlainText\b")

    def test_tile_titles_break_between_words(self):
        """A free slot is a narrow tile (76 px of text): its two words stand below each other, no word is cut."""
        source = (ROOT / "openrecomp" / "ui" / "Shelf.qml").read_text(encoding="utf-8")
        title = source[source.index('objectName: "shelfTileTitle"'):source.index('objectName: "shelfPlaytime"')]
        self.assertNotIn("WrapAnywhere", title)
        for path in sorted((ROOT / "openrecomp" / "i18n").glob("*.json")):
            words = json.loads(path.read_text(encoding="utf-8")).get("free_slot", "").split()
            with self.subTest(language=path.stem):
                self.assertTrue(words)
                self.assertLessEqual(max(len(w) for w in words), 8, words)


if __name__ == "__main__":
    unittest.main()
