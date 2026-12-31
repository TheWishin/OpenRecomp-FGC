# SPDX-License-Identifier: MIT
"""The launcher's use of a release folder: its own core per game, settings and locks shared with its own launcher, the
disc sentences, the two commands. Synthetic folders, no game program."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ps2_fixtures as fx  # noqa: E402
from openrecomp import i18n
from openrecomp.adapters import ps2_core as core


class PS2CoreTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, OPENRECOMP_HOME=str(self.home)))
        self.games = [core.Core(str(fx.write(self.home / ("Test " + game), game)), game) for game in ("t5ps2", "tag1")]

    def test_each_folder_keeps_its_own_core(self):
        first, second = self.games
        self.assertNotEqual(first.native.ROOT, second.native.ROOT)
        self.assertEqual(first.native.BOOT, first.profile["boot"])
        self.assertEqual(second.native.BOOT, second.profile["boot"])
        self.assertIs(core.load_native(first.root, first.game), first.native)
        for name in ("ps2core", "gameprofile", "disc_probe"):
            self.assertNotIn(name, sys.modules)
        self.assertNotIn("PS2L_GAME", os.environ)
        self.assertFalse(any("Test t" in path for path in sys.path))

    def test_a_folder_without_a_usable_core_is_incomplete_not_a_crash(self):
        for text in (None, "raise RuntimeError('broken')", "DEFAULTS = {}"):
            for game in ("t5ps2", "tag1"):
                root = fx.write(self.home / "broken" / str(len(text or "")) / game, game)
                file = root / "launcher" / "ps2core.py"
                file.unlink() if text is None else file.write_text(text)
                broken = core.Core(str(root), game)
                self.assertIsNone(broken.native)
                self.assertEqual(broken.folder_problem(), "@ps2.folder_incomplete")
                self.assertEqual(broken.play_problems(broken.load_settings()), ["@ps2.folder_incomplete"])
                self.assertEqual(broken.choices("resolution"), [])
                self.assertFalse(broken.in_use())
                self.assertEqual(broken.verify_iso(self.home), (False, "@ps2.folder_incomplete"))

    def test_every_wrong_disc_has_its_own_sentence_in_every_language(self):
        for game in self.games:
            other = next(iter(fx.DISC[game.game]["other"]))
            name = fx.DISC[game.game]["other"][other]
            iso = self.home / "disc.iso"
            cases = [("ok", "", ""), ("damaged", "", "iso_damaged"), ("version", "", "iso_other_copy"),
                     ("ok", other, "iso_other_disc"), ("ok", "SLUS_999.99", "iso_unknown_disc"), ("", "\x00text", "iso_not_game")]
            for state, boot, key in cases:
                with self.subTest(game=game.game, key=key):
                    fx.disc(iso, game.game, state, boot)
                    ok, why = game.verify_iso(str(iso))
                    self.assertEqual(ok, not key)
                    if key:
                        self.assertEqual(why["_text"], "ps2." + key)
                        for language in i18n.LANGUAGES:
                            text = i18n.localize(why, language)
                            self.assertIn(game.profile["serial"], text)
                            self.assertNotIn("{", text)
                    if key == "iso_other_disc":
                        self.assertIn(name, i18n.localize(why, "de"))
                        self.assertIn(other.replace("_", "-").replace(".", ""), i18n.localize(why, "ja"))
            raw = fx.disc(self.home / "disc.bin", game.game)
            self.assertEqual(game.verify_iso(str(raw)), (False, "@disc_image.rename"))
            self.assertEqual(game.verify_iso(str(raw.replace(raw.with_suffix(".chd")))), (False, "@ps2.iso_not_iso"))
            iso.unlink()
            self.assertEqual(game.verify_iso(str(iso))[1]["_text"], "ps2.iso_gone")
            self.assertEqual(game.iso_missing(dict(iso=str(iso)))["_text"], "ps2.iso_gone")
            self.assertEqual(game.iso_missing({}), "@ps2.iso_choose_first")

    def test_interrupted_files_do_not_make_a_finished_build(self):
        for game in self.games:
            with self.subTest(game=game.game):
                iso = fx.disc(self.home / "test image.iso", game.game)
                log = Path(game.LOG_DIR)
                log.mkdir(parents=True)
                (log / "build_game.log").write_text("BUILD OK\n")
                (log / "build_game_state.json").write_text("{")
                player = Path(game.root, "bin", "runtime", "ps2play.exe")
                output = Path(game.GAME_DIR)
                output.mkdir()
                stamp, dll = output / "build_id.txt", output / "game.dll"
                stamp.write_text("0123456789ABCDEF\n")
                self.assertFalse(game.built())
                dll.touch()
                self.assertFalse(game.built())
                dll.write_bytes(b"stand-in")
                self.assertEqual(game.find_runtime(), (str(player), ""))
                self.assertEqual(game.find_runtime(game.load_settings()), (None, "@ps2.iso_choose_first"))
                (output / "disc.txt").write_text(str(iso) + "\n", encoding="utf-8")
                imported = game.load_settings()
                self.assertEqual(game.game_env(imported)["PS2G_ISO"], str(iso))
                self.assertEqual(game.find_runtime(imported), (str(player), ""))
                iso.unlink()
                self.assertEqual(game.play_problems(imported)[0]["_text"], "ps2.iso_gone")
                self.assertEqual(game.build_id(), "0123456789abcdef")
                for broken in (b"", b"01234", b"x" * 16, b"0" * 16 + b" " * 48 + b"junk", b"\xff"):
                    stamp.write_bytes(broken)
                    self.assertFalse(game.built())
                    self.assertIsNone(game.find_runtime()[0])
                stamp.unlink()
                self.assertFalse(game.built())

    def test_settings_are_the_release_s_own_file(self):
        first, second = self.games
        first.save_settings(dict(first.load_settings(), renderer="vulkan", sound=False, volume=40))
        document = json.loads(Path(first.root, "launcher", "settings.json").read_text())
        self.assertEqual((document["renderer"], document["volume"], document["last_run"]), ("vulkan", 40, None))
        self.assertEqual(first.load_settings()["volume"], 40)
        self.assertEqual(second.load_settings()["volume"], 100)
        self.assertEqual([value for value, _label in first.choices("input_delay")][:2], ["auto", "0"])
        self.assertEqual(first.choices("made_up"), [])

    def test_build_and_player_arguments(self):
        for game in self.games:
            with self.subTest(game=game.game):
                python = Path(game.root, "python", "python.exe")
                command = [str(python), "-I", "-X", "utf8", "-u", game.build_script(), "--game", game.game, "--iso", "own.iso"]
                self.assertEqual(game.build_command("own.iso"), command)
                self.assertEqual(game.build_command("own.iso", force=True), command + ["--force"])
                player = Path(game.root, "bin", "runtime", "ps2play.exe")
                self.assertEqual(core.player_command(game.root, game.game),
                                 [str(player), "--root", game.root, "--game", game.game])
                player.unlink()
                self.assertEqual(core.player_command(game.root, game.game), [])
                Path(game.build_script()).unlink()
                with self.assertRaises(RuntimeError):
                    game.build_command("own.iso")

    def test_player_environment_and_exit(self):
        for game in self.games:
            with self.subTest(game=game.game):
                with patch.dict(os.environ, PS2G_NET="stale"):
                    env = game.game_env(dict(game.load_settings(), resolution="native", language="auto"), "ja", online=True)
                self.assertEqual((env["PS2G_LANG"], env["PS2G_LOADING_TEXT"]), ("ja", "match ja"))
                self.assertNotIn("PS2G_NET", env)
                script = "import os, sys; print(os.environ['PS2G_INTERNAL_RES']); sys.exit(int(sys.argv[1]))"
                texts = {0: "", 7: "", 6: "@ps2.exit_stuck", 13: "@ps2.exit_graphics"}
                for code in (0, 7, 6, 13, 42):
                    run = core.GameRun(game, [sys.executable, "-I", "-c", script, str(code)], env)
                    record = run.wait()
                    self.assertEqual((record["exit"], record["ok"]), (code, code in (0, 7)))
                    text = core.exit_text(record)
                    self.assertEqual(text if code != 42 else text["_text"], texts.get(code, "ps2.exit_code"))
                    log = Path(run.log_path).read_text()
                    self.assertTrue(log.rstrip().endswith("native"), log)
                    self.assertNotIn("PS2G_ISO", log)
                run = core.GameRun(game, [sys.executable, "-I", "-c", "import time; time.sleep(10)"], env)
                forgotten = Path(game.root, "forgotten.txt")
                self.assertFalse(forgotten.exists())        # a game that ended by itself: a crash stays known
                run.stop()
                self.assertTrue(run.wait()["ok"])
                self.assertTrue(forgotten.exists())

    def test_a_release_without_forget_compiling_plays(self):
        for game in self.games:
            with self.subTest(game=game.game):
                path = Path(game.root, "launcher", "ps2core.py")
                path.write_text(path.read_text(encoding="utf-8").replace("def forget_compiling", "def _not_there"),
                                encoding="utf-8")
                older = core.Core(game.root, game.game)
                self.assertIsNotNone(older.native)          # not an incomplete folder
                self.assertFalse(hasattr(older.native, "forget_compiling"))
                run = core.GameRun(older, [sys.executable, "-I", "-c", "import time; time.sleep(10)"],
                                   older.game_env(older.load_settings(), "en"))
                run.stop()
                self.assertTrue(run.wait()["ok"])


if __name__ == "__main__":
    unittest.main()
