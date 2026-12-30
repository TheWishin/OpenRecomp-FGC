# SPDX-License-Identifier: MIT
"""Installs and updates from the games' GitHub releases (a stand-in on 127.0.0.1 with a test key) and from a local ZIP:
synthetic files, temporary profiles, no real programs."""
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ps2_fixtures as fx  # noqa: E402
import release_fixtures as rf
from openrecomp import game_releases as gr, ps2_games
from openrecomp.adapters import ps2_install


class PS2Releases(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(ps2_install, "user_dir", return_value=str(self.home)))
        self.enterContext(patch.object(ps2_install, "default_root", return_value=self.home / "missing"))
        self.config = {}

    def release(self, game, version, prefix="", wrong_id=False, incomplete=False):
        path = self.home / f"{game}-{version}.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(f"{prefix}games/{game}/profile.json",
                             json.dumps({"id": "different" if wrong_id else game}))
            archive.writestr(prefix + "tools/player/build_game.py", "# synthetic")
            archive.writestr(prefix + "python/python.exe", "stub")
            if not incomplete:
                archive.writestr(prefix + "bin/runtime/ps2play.exe", "stub")
            archive.writestr(prefix + "release.json", json.dumps({"version": version}))
            archive.writestr(prefix + "save/", "")
        return path

    def install(self, manifest, path, expected="reload"):
        self.assertEqual(ps2_install.install_source(manifest, self.config, str(path)), expected)
        return ps2_install.find_root(manifest, self.config)

    def test_interrupted_unpack_and_save_copy_keep_current_install_and_retry(self):
        for manifest in ps2_games.manifests():
            game = manifest["id"]
            with self.subTest(game=game):
                old = Path(self.install(manifest, self.release(game, "first")))
                (old / "save" / "controls.ini").write_text("bindings")
                (old / "save" / "slot").mkdir()
                (old / "save" / "slot" / "save.dat").write_bytes(b"progress")
                (old / "save" / "stale.lock").touch()
                (old / "save" / "interrupted.tmp").touch()
                (old / "game").mkdir()
                (old / "game" / "game.dll").write_bytes(b"old stub")
                archive = self.release(game, "second", prefix="Game/")
                parent = old.parent
                stale = parent / "pending-dead1234"
                stale.mkdir()
                (stale / "half").touch()
                os.utime(stale, (1, 1))
                for target in ("zipfile.ZipFile.open", "shutil.copy2", "pathlib.Path.rename"):
                    with self.subTest(interrupted=target), patch(target, side_effect=OSError("cut off")):
                        self.assertEqual(self.install(manifest, archive, "@ps2.install_failed"), str(old))
                    self.assertEqual(list(parent.iterdir()), [old])
                    self.assertEqual((old / "save" / "slot" / "save.dat").read_bytes(), b"progress")
                updated = Path(self.install(manifest, archive))
                self.assertNotEqual(old, updated)
                self.assertEqual((updated / "save" / "controls.ini").read_text(), "bindings")
                self.assertEqual((updated / "save" / "slot" / "save.dat").read_bytes(), b"progress")
                self.assertFalse((updated / "save" / "stale.lock").exists())
                self.assertFalse((updated / "save" / "interrupted.tmp").exists())
                self.assertFalse((updated / "game" / "game.dll").exists())
                self.assertTrue((old / "game" / "game.dll").exists())
                self.assertEqual(self.install(manifest, archive), str(updated))

    def test_wrong_game_incomplete_release_and_invalid_paths_do_not_register(self):
        for manifest in ps2_games.manifests():
            game = manifest["id"]
            with self.subTest(game=game):
                wrong = "tag1" if game == "t5ps2" else "t5ps2"
                for archive in (self.release(wrong, "other"), self.release(game, "bad", wrong_id=True),
                                self.release(game, "missing", incomplete=True)):
                    self.assertIsNone(self.install(manifest, archive, "@ps2.install_invalid"))
                path = self.release(game, "unsafe")
                with zipfile.ZipFile(path, "a") as archive:
                    archive.writestr("../outside", "blocked")
                self.assertIsNone(self.install(manifest, path, "@ps2.zip_invalid"))
                self.assertNotIn("roots", self.config)


class GitHubReleases(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.gh = self.enterContext(rf.FakeGitHub())
        self.enterContext(patch.dict(os.environ, {gr.TEST_ENV: self.gh.base, gr.TEST_KEY_ENV: rf.public_key().hex(),
                                                  "OPENRECOMP_HOME": str(self.home / "home")}))

    def offer(self, game):
        return gr.latest(gr.SOURCES[game], "prerelease")

    def install(self, game, parent="games"):
        parent = self.home / parent
        parent.mkdir(exist_ok=True)
        return Path(gr.install_fresh(game, self.offer(game), str(parent)))

    def test_the_sources_name_the_two_repositories_and_the_release_key(self):
        for game, (repository, number, name) in rf.PS2.items():
            src = gr.SOURCES[game]
            self.assertEqual((src.repository, src.repository_id), (repository, number))
            self.assertEqual(src.keys, ("19f5844ad99435605c4fc6585dbb87a5e620b672c81537830878ed3f2da4a79f",))
            self.assertEqual(src.asset.format(version="0.1.0-beta.1"), name + "-v0.1.0-beta.1-Windows-x64.zip")
            self.assertEqual(src.folder, ps2_games.profile(game)["folder"])

    def test_a_repository_that_is_not_public_yet_has_no_offer_and_no_error(self):
        for game, (repository, _number, _name) in rf.PS2.items():
            self.assertIsNone(self.offer(game))                    # public, without a release
            self.gh.private.add(repository)
            self.assertIsNone(self.offer(game))                    # GitHub answers 404
        self.gh.server.shutdown()
        self.gh.server.server_close()
        with self.assertRaises(gr.ReleaseError) as failed:         # no answer at all
            self.offer("tag1")
        self.assertEqual(failed.exception.key, "@setup.err_network")

    def test_install_checks_signature_checksum_game_and_version(self):
        bad = [(dict(signed=False), "@setup.err_signature"), (dict(seed=bytes(range(1, 33))), "@setup.err_signature")]
        for game in rf.PS2:
            for options, text in bad:
                rf.add_ps2(self.gh, game, "0.1.0-beta.1", **options)
                with self.subTest(game=game, text=text), self.assertRaises(gr.ReleaseError) as refused:
                    self.install(game)
                self.assertEqual(refused.exception.key, text)
            other = "tag1" if game == "t5ps2" else "t5ps2"
            name = rf.PS2[game][2]
            for version, content in (("0.1.0-beta.1", other), ("0.1.0-beta.9", game)):    # the other game, another version
                files = {**fx.files(game), "release.json": json.dumps(dict(game=content, version=version))}
                data = rf.zip_bytes([(f"{name}-v0.1.0-beta.1/{path}", text) for path, text in files.items()])
                rf.add_ps2(self.gh, game, "0.1.0-beta.1", data=data)
                with self.subTest(game=game, content=content, version=version), self.assertRaises(gr.ReleaseError) as refused:
                    self.install(game)
                self.assertEqual(refused.exception.key, "@setup.err_zip")
            self.assertEqual([p.name for p in (self.home / "games").iterdir()
                              if (p / "release.json").exists()], [] if game == "t5ps2" else ["Tekken5Rollback"])
            rf.add_ps2(self.gh, game, "0.1.0-beta.1")
            root = self.install(game)
            self.assertEqual(root.name, ps2_games.profile(game)["folder"])
            self.assertEqual(gr.installed_version(game, str(root)), "0.1.0-beta.1")
            self.assertEqual(gr.installed_version(other, str(root)), "")

    def test_an_update_keeps_the_player_s_files_and_asks_for_a_build_only_when_its_parts_changed(self):
        for game in rf.PS2:
            with self.subTest(game=game):
                rf.add_ps2(self.gh, game, "0.1.0-beta.1")
                root = self.install(game)
                mine = {"save/controls.ini": "mine", "save/card/slot": "progress", "game/game.dll": "built",
                        "game/build_id.txt": "0123456789abcdef", "launcher/settings.json": '{"volume": 40}',
                        "logs/last.log": "log"}
                for name, text in mine.items():
                    (root / name).parent.mkdir(parents=True, exist_ok=True)
                    (root / name).write_text(text)
                rf.add_ps2(self.gh, game, "0.1.0-beta.2")
                done = gr.update_in_place(game, self.offer(game), str(root))
                self.assertEqual((done["version"], done["restart"], done["rebuild"]), ("0.1.0-beta.2", False, True))
                self.assertEqual({name: (root / name).read_text() for name in mine}, mine)
                self.assertEqual((root / "engine" / "readme.txt").read_text(), "engine 0.1.0-beta.2")
                self.assertTrue(gr.ps2_rebuild_required(game, str(root)))
                stamp = root / "game" / "build_id.txt"
                os.utime(stamp, ns=(stamp.stat().st_atime_ns, stamp.stat().st_mtime_ns + 10**9))
                self.assertFalse(gr.ps2_rebuild_required(game, str(root)))      # built by the game's own launcher
                os.utime(stamp, ns=(stamp.stat().st_atime_ns, stamp.stat().st_mtime_ns - 10**9))
                self.assertTrue(gr.ps2_rebuild_required(game, str(root)))
                gr.clear_rebuild(game, str(root))
                self.assertFalse(gr.ps2_rebuild_required(game, str(root)))
                self.assertEqual(json.loads((root / "release.json").read_text())["version"], "0.1.0-beta.2")

    @unittest.skipUnless(os.name == "nt", "only Windows refuses to replace a file that is open")
    def test_an_update_waits_for_a_reader_of_its_note(self):
        """Seen on 0.1.12: the page read the marker while the finished update wrote it: "Nothing was changed", and the
        note that the game needs a new build was lost."""
        for game, seconds in zip(rf.PS2, (.4, 30)):         # a short look, and one that never ends
            with self.subTest(game=game):
                rf.add_ps2(self.gh, game, "0.1.0-beta.1")
                root = self.install(game)
                rf.add_ps2(self.gh, game, "0.1.0-beta.2")
                offer, reader = self.offer(game), open(root / gr.MARKER, "rb")
                self.addCleanup(reader.close)
                closing = threading.Timer(seconds, reader.close)
                self.addCleanup(closing.cancel)
                done = gr.update_in_place(game, offer, str(root), progress=lambda step, *_: step == "swap" and closing.start())
                self.assertEqual((done["version"], done["rebuild"]), ("0.1.0-beta.2", True))
                self.assertEqual(gr.installed_version(game, str(root)), "0.1.0-beta.2")
                self.assertEqual(gr.ps2_rebuild_required(game, str(root)), seconds < 1)
                self.assertFalse((root / (gr.MARKER + ".tmp")).exists())
