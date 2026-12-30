# SPDX-License-Identifier: MIT
"""The two PS2 games are built-in cards of the shelf, and never a file's."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call

from openrecomp import adapters, game_library, manifest, ps2_games
from openrecomp.adapters.base import Missing
from openrecomp.app_game_setup import GameSetupBackend
from openrecomp.game_releases import SOURCES
from openrecomp.nav_game_setup import SETUP_GAMES


class PS2LibraryTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.builtins = [manifest.BUILTIN_DIR]

    def test_both_games_are_on_the_builtin_shelf_after_the_other_two(self):
        self.assertEqual(manifest.load_all([self.folder]), ([], []))
        cards, problems = manifest.load_all(self.builtins)
        self.assertEqual(problems, [])
        self.assertEqual([m["id"] for m in cards][:4], ["t4", "t5dr", "t5ps2", "tag1"])
        for m in cards:
            if ps2_games.is_game(m):
                self.assertEqual(m["sections"], ["play", "online", "build", "settings"])
                self.assertEqual(m["platform"], "PS2")

    def test_every_installed_game_is_asked_for_updates(self):
        backend = GameSetupBackend()
        backend.setup = Mock()
        backend._setup_root = lambda gid: str(self.folder / gid)
        backend._setup_check_all()
        self.assertEqual(backend.setup.check.call_args_list, [
            call(gid, str(self.folder / gid), force=False) for gid in ("t5dr", "t4", "t5ps2", "tag1")])
        self.assertEqual(set(SETUP_GAMES), set(SOURCES))

    def test_a_file_cannot_select_the_adapter_or_replace_a_card(self):
        for m in ps2_games.manifests():
            with self.subTest(game=m["id"]):
                with self.assertRaises(manifest.ManifestError):
                    manifest.validate(m)
                with self.assertRaises(manifest.ManifestError):
                    manifest.validate(dict(m, adapter="generic", exe="other.exe"))
                spoof = dict(schema_version=2, id=m["id"], title="Other", platform="PC",
                             numeral="O", accent="#abcdef", start={"exe": "other.exe"})
                with self.assertRaises(manifest.ManifestError):
                    manifest.validate(spoof)
                (self.folder / (m["id"] + ".json")).write_text(json.dumps(spoof), encoding="utf-8")
        cards, _ = manifest.load_all(self.builtins + [self.folder])
        self.assertEqual([m for m in cards if m["id"] in ps2_games.GAMES], ps2_games.manifests())
        self.assertEqual(manifest.load_all([self.folder])[0], [])

    def test_folders_are_game_specific(self):
        games = ps2_games.manifests()
        for m in games:
            game = m["id"]
            root = self.folder / game
            profile = root / "games" / game / "profile.json"
            profile.parent.mkdir(parents=True)
            profile.write_text(json.dumps({"id": game}), encoding="utf-8")
            build = root / "tools" / "player" / "build_game.py"
            build.parent.mkdir(parents=True)
            build.touch()
            with self.subTest(game=game):
                self.assertEqual(game_library.local_game_folder(str(root), []), (m, str(root.resolve())))
                wrong = adapters.make(m, {"roots": {game: str(self.folder / "absent")}})
                self.assertIsInstance(wrong, Missing)
                self.assertEqual(wrong.wrong_folder, str(self.folder / "absent"))
        self.assertIsNone(game_library.local_game_folder(str(self.folder), []))
