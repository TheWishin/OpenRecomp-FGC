"""Choosing a .cue or .bin in the launcher: the ISO is made in the game folder's "disc", checked, saved; updates keep it."""
import os
import sys
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_disc_image import ISO, made_up_iso, raw  # noqa: E402
from openrecomp import game_releases, i18n, uninstall  # noqa: E402
from openrecomp.adapters.ps2 import PS2  # noqa: E402


class Choose(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = os.path.join(temp.name, "game")
        os.mkdir(self.root)
        self.dir, self.saved = temp.name, []
        self.game = a = PS2.__new__(PS2)
        a.root, a.s, a.config = self.root, {}, {}
        a._settings_lock, a._verified_iso, a.iso_note = threading.RLock(), None, ""
        a._source_state = dict(running=True, result="", id="iso", ok=False)
        a.region_problem = lambda: ""
        self.verdict = (True, "")
        a.core = SimpleNamespace(wanted_disc=lambda: ("SLUS_200.01", len(ISO)), verify_iso=lambda path: self.verdict,
                                 save_settings=lambda s: self.saved.append(s["iso"]), other_disc=lambda boot: "other " + boot,
                                 effective_iso=lambda s: s.get("iso") or "")

    def choose(self, data, name="copy.bin"):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as stream:
            stream.write(data)
        self.game._check_iso(path)
        return path

    def isos(self):
        folder = os.path.join(self.root, "disc")
        return [n for n in os.listdir(folder) if n.endswith((".iso", ".part"))] if os.path.isdir(folder) else []

    def test_the_setting_names_the_iso(self):
        self.choose(raw(ISO, 2))
        iso = os.path.join(self.root, "disc", "SLUS-20001.iso")
        self.assertEqual((self.saved, self.game.s["iso"]), ([iso], iso))
        self.assertTrue(self.game._source_state["ok"])
        self.assertEqual(self.game.iso_note, "@ps2.iso_confirmed")

    def test_refusals_leave_nothing(self):
        self.choose(raw(made_up_iso("SLUS_210.59"), 2))
        self.assertIn("other SLUS_210.59", i18n.localize(self.game.iso_note, "en"))
        self.verdict = (False, "no")
        self.choose(raw(ISO, 1))
        self.choose(b"nothing")
        self.assertIn("not a PlayStation 2", i18n.localize(self.game.iso_note, "en"))
        self.assertEqual((self.isos(), self.saved), ([], []))

    def test_every_error_has_a_text_in_every_language(self):
        from openrecomp import disc_image
        for kind in disc_image.KINDS:
            for language in i18n.LANGUAGES:
                note = self.game._disc_image_problem(disc_image.DiscImageError(kind, "a.bin", needed=5_000_000))
                text = i18n.localize(note, language)
                self.assertFalse("{" in text or "disc_image." in text or text.startswith("@"), (kind, language, text))

    def test_updates_keep_the_folder(self):
        for game in ("t5ps2", "tag1", "t4"):
            with self.subTest(game):
                root, new = os.path.join(self.dir, game), os.path.join(self.dir, game + "-new")
                for folder in (os.path.join(root, "disc"), os.path.join(root, "tools"), os.path.join(new, "tools")):
                    os.makedirs(folder)
                open(os.path.join(root, "disc", "A.iso"), "w").close()
                game_releases.swap(game_releases.SOURCES[game], root, new, os.path.join(self.dir, game + "-backup"))
                self.assertEqual(os.listdir(os.path.join(root, "disc")), ["A.iso"])
                self.assertIn("disc", game_releases.SOURCES[game].protected)

    def test_uninstall_keeps_disc_copies(self):
        os.mkdir(os.path.join(self.root, "disc"))
        for name in ("disc/SLUS-20001.iso", "disc/SLUS-20001.iso.json", "disc/.lock", "my.cue", "my.bin"):
            open(os.path.join(self.root, name), "w").close()
        with mock.patch.object(uninstall.game_releases, "managed", return_value=True), \
                mock.patch.object(uninstall.safety, "require_removable"), \
                mock.patch.object(uninstall, "_unsafe", return_value=False):
            kept = uninstall.remove_game("tag1", self.root)["kept"]
        self.assertEqual(sorted(os.path.basename(p) for p in kept), ["SLUS-20001.iso", "my.bin", "my.cue"])
        self.assertFalse(os.path.exists(self.root))


if __name__ == "__main__":
    unittest.main()
