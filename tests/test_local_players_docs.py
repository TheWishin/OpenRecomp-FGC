"""The local-player guide uses the page's names and keeps implementation details out."""
import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class LocalPlayersDocs(unittest.TestCase):
    def test_page_and_choice_names_match_the_catalog(self):
        catalog = json.loads((ROOT / "openrecomp/i18n/en.json").read_text(encoding="utf-8"))
        for name in ("README.md", "docs/LOCAL_PLAYERS.md"):
            text = (ROOT / name).read_text(encoding="utf-8")
            with self.subTest(name=name):
                self.assertIn("**" + catalog["section.controls"] + "**", text)
                self.assertNotIn("**Controls**", text)
                for key in ("controls.local.title", "controls.local.one", "controls.local.mixed",
                            "controls.local.keyboards", "controls.local.controllers", "controls.local.player1"):
                    self.assertIn(catalog[key], text)

    def test_guide_is_for_players_and_explains_the_correct_online_rules(self):
        text = (ROOT / "docs/LOCAL_PLAYERS.md").read_text(encoding="utf-8")
        for forbidden in ("TEKKEN4_", "T5_NET_", "[general]", "[port1]", "Automated checks",
                          "fake devices", "Before release", "Unit tests"):
            self.assertNotIn(forbidden, text)
        self.assertIn("Online Tekken 4 always uses player 1's keyboard and controller.", text)
        self.assertIn("Second controller, if connected", text)
        self.assertIn("including **One player**", text)
        self.assertIn("**Online player** to **Automatic**", text)

    def test_catalogs_have_dynamic_keys_and_compact_online_copy(self):
        for path in (ROOT / "openrecomp/i18n").glob("*.json"):
            catalog = json.loads(path.read_text(encoding="utf-8"))
            with self.subTest(language=path.stem):
                actual = catalog["controls.local.keys_actual"]
                for placeholder in ("player1", "player2", "p1_directions", "p2_directions", "p1_attacks", "p2_attacks"):
                    self.assertIn("{" + placeholder + "}", actual)
                self.assertNotIn("P1:", catalog["controls.local.keyboard_help"])
                self.assertNotIn(catalog["controls.local.online"], catalog["controls.local.online_t4"])
                self.assertNotIn(catalog["controls.local.online"], catalog["controls.local.online_t5_auto"])
                # (an existing .bak is not replaced: only what always holds is promised)
                self.assertNotIn(".bak", catalog["controls.local.replace_custom"])
                self.assertIn(catalog["controls.local.custom"], catalog["controls.local.replace_custom"])
                self.assertTrue(catalog["controls.local.skipped"])
                self.assertTrue(catalog["controls.local.reset_overlap"])


if __name__ == "__main__":
    unittest.main()
