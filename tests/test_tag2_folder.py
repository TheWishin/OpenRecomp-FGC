"""Local folder registration uses inert markers and an isolated launcher home."""
import builtins
import copy
import json
import os
from pathlib import Path
import queue
import tempfile
from types import MethodType, SimpleNamespace
import unittest
from unittest import mock

from openrecomp import app, game_library, manifest as mf
from openrecomp.adapters.tag2 import Tag2
from openrecomp.adapters.base import Missing
from openrecomp.adapters import t4_install
from openrecomp.nav import Game, Nav


class LocalGameFolder(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {
            "OPENRECOMP_HOME": str(self.base / "home"),
            "USERPROFILE": str(self.base / "profile"),
            "OPENRECOMP_TAG2_ONLINE": "0", "OPENRECOMP_TAG2_SHELF": "0",
        }))
        self.files = {}
        real_isfile = os.path.isfile
        self.enterContext(mock.patch.object(os.path, "isfile", side_effect=lambda path:
            real_isfile(self.files.get(os.path.realpath(path), path))))
        self.process = self.enterContext(mock.patch("subprocess.Popen"))
        self.fetch = self.enterContext(mock.patch.object(game_library, "fetch_manifest"))
        self.manifest = next(m for m in mf.load_all([mf.BUILTIN_DIR])[0] if m["id"] == "tag2")

    def tag2(self, name="New folder (2)/TAG2-PC-Launcher"):
        root = self.base / name
        root.mkdir(parents=True)
        marker = root / ".launcher-marker"
        marker.write_text("inert marker", encoding="utf-8")
        self.files[str(root / "Tag2Launcher.exe")] = marker
        return root

    def games(self, config):
        adapter = Tag2(self.manifest, config)
        return ([Game(self.manifest, adapter)] if adapter.shelf_visible() else []), []

    def backend(self, config=None, games=None):
        backend = SimpleNamespace(config={} if config is None else config,
                                  _library_work=None, _library_results=queue.Queue(),
                                  _setup_busy=lambda: False, _load_pads=mock.Mock())
        for name in ("_preview_game", "_library_blocked", "_library_job", "_reload_library", "_install"):
            setattr(backend, name, MethodType(getattr(app.Backend, name), backend))
        backend.library = game_library.Library(backend.config)
        backend.nav = Nav([] if games is None else games, language="en", install=backend._install,
                          on_game_preview=backend._preview_game)
        return backend

    def choose(self, backend, folder):
        with mock.patch.object(app, "load_games", side_effect=self.games), \
                mock.patch.object(app.threading, "Thread") as worker:
            backend.nav._picked("library_folder", str(folder))
            if worker.called:
                worker.call_args.kwargs["target"]()
                app.Backend._poll_library(backend)

    def assert_saved(self, backend, folder):
        self.assertEqual(backend.config["roots"]["tag2"], str(folder.resolve()))
        self.assertEqual(mf.load_config()["roots"]["tag2"], str(folder.resolve()))
        self.assertIn("tag2", backend.nav.tile_ids())
        self.assertIsNone(backend.nav.library_preview)
        self.assertIsNone(backend.nav.overlay)
        self.process.assert_not_called()
        self.fetch.assert_not_called()

    def test_direct_folder_is_added_at_once_and_found_again_after_restart(self):
        folder = self.tag2()
        backend = self.backend()
        self.choose(backend, folder)
        self.assert_saved(backend, folder)
        games, _ = self.games(mf.load_config())
        self.assertEqual([g.id for g in games], ["tag2"])
        self.assertEqual(games[0].a.root, str(folder.resolve()))

    def test_extract_all_parent_saves_actual_one_level_child(self):
        folder = self.tag2("Extracted/TAG2-PC/TAG2-PC")
        backend = self.backend()
        self.choose(backend, folder.parent)
        self.assert_saved(backend, folder)

    def test_removed_folder_is_hidden_after_restart(self):
        folder = self.tag2()
        backend = self.backend()
        self.choose(backend, folder)
        self.assert_saved(backend, folder)
        self.files[str(folder / "Tag2Launcher.exe")].unlink()
        games, _ = self.games(mf.load_config())
        self.assertEqual(games, [])
        adapter = Tag2(self.manifest, mf.load_config())
        self.assertFalse(adapter.found())
        self.assertEqual(adapter.status()["status"], "@not_found")

    def test_same_root_as_build_game_folder(self):
        folder = self.tag2()
        expected = {}
        Tag2(self.manifest, expected).set_source("folder", str(folder))
        backend = self.backend()
        self.choose(backend, folder)
        self.assert_saved(backend, folder)
        self.assertEqual(backend.config["roots"], expected["roots"])

    def test_two_levels_deep_and_ambiguous_children_are_refused(self):
        deep = self.tag2("deep/child/install")
        first = self.tag2("ambiguous/one")
        self.tag2("ambiguous/two")
        for folder in (deep.parent.parent, first.parent):
            with self.subTest(folder=folder):
                backend = self.backend()
                self.choose(backend, folder)
                self.assertEqual(backend.config, {})
                self.assertNotIn("tag2", backend.nav.tile_ids())
                self.assertIsNone(backend.nav.library_preview)
        self.process.assert_not_called()
        self.fetch.assert_not_called()

    def test_unknown_folder_keeps_manifest_checks_without_running_anything(self):
        folder = self.base / "unknown"
        folder.mkdir()
        (folder / game_library.MANIFEST_NAME).write_text("invalid JSON", encoding="utf-8")
        backend = self.backend()
        self.choose(backend, folder)
        self.assertEqual(backend.config, {})
        self.assertFalse((self.base / "home" / "config.json").exists())
        self.assertIsNone(backend.nav.library_preview)
        self.process.assert_not_called()
        self.fetch.assert_not_called()

    def test_public_manifest_still_requires_author_review(self):
        from test_game_library import public_manifest
        folder = self.base / "author-game"
        folder.mkdir()
        (folder / game_library.MANIFEST_NAME).write_text(json.dumps(public_manifest()), encoding="utf-8")
        backend = self.backend()
        self.choose(backend, folder)
        self.assertEqual(backend.nav.library_preview["manifest"]["id"], "sample")
        self.assertEqual(backend.nav.confirm_kind, "library_preview")
        self.assertEqual(backend.config, {})

    def t5(self, name):
        root = self.base / name
        (root / "python").mkdir(parents=True)
        (root / "release.json").write_text('{}', encoding="utf-8")
        for relative, name in (("T5DR Online.exe", ".launcher-marker"), ("python/python.exe", "python/.python-marker")):
            marker = root / name
            marker.write_text("inert marker", encoding="utf-8")
            self.files[str(root / relative)] = marker
        return root

    def missing(self, gid, config):
        manifest = next(m for m in mf.load_all([mf.BUILTIN_DIR])[0] if m["id"] == gid)
        return Game(manifest, Missing(manifest, config))

    def test_t5_folder_uses_existing_setter_and_saves_the_detected_install(self):
        folder = self.t5("T5 wrapper/T5 install")
        config = {"t5dr_settings_copy": {"old": True}}
        game = self.missing("t5dr", config)
        setter = self.enterContext(mock.patch.object(game.a, "set_source", wraps=game.a.set_source))
        backend = self.backend(config, [game])
        self.choose(backend, folder.parent)
        setter.assert_called_once_with("folder", str(folder.resolve()))
        self.assertEqual(mf.load_config()["roots"]["t5dr"], str(folder.resolve()))
        self.assertNotIn("t5dr_settings_copy", config)
        self.process.assert_not_called()
        self.fetch.assert_not_called()

    def test_incomplete_t5_folder_does_not_bypass_manifest_validation(self):
        folder = self.t5("Incomplete T5")
        self.files[str(folder / "python/python.exe")].unlink()
        backend = self.backend()
        self.choose(backend, folder)
        self.assertEqual(backend.config, {})
        self.assertIsNone(backend.nav.library_preview)

    def test_t4_finished_folder_check_is_reloaded_even_before_first_poll(self):
        folder = self.base / "T4 wrapper" / "T4 install"
        for name in t4_install.SOURCE_TOOLS:
            marker = folder / name
            marker.parent.mkdir(parents=True, exist_ok=True)
            marker.write_text("# inert marker\n", encoding="utf-8")
        for name in t4_install.SOURCE_DIRS:
            (folder / name).mkdir()
        config = {}
        game = self.missing("t4", config)
        backend = self.backend(config, [game])

        def complete_source(sid, path):
            result = t4_install.install_source(game.m, config, path)
            game.a._source_state = dict(running=False, result=result, id=sid, ok=True)
            return "@t4.installing"

        with mock.patch.object(game.a, "set_source", side_effect=complete_source) as setter, \
                mock.patch.object(app, "load_games", return_value=([game], [])):
            backend.nav._picked("library_folder", str(folder.parent))
            self.assertIn("t4", backend.nav.source_checks)
            backend.nav.poll_sources()
        setter.assert_called_once_with("folder", str(folder.resolve()))
        self.assertEqual(mf.load_config()["roots"]["t4"], str(folder.resolve()))
        self.assertNotIn("t4", backend.nav.source_checks)
        backend._load_pads.assert_called_once()

    def test_busy_library_does_not_change_game_folder(self):
        folder = self.tag2()
        backend = self.backend()
        backend.nav.library_busy = True
        backend.nav._picked("library_folder", str(folder))
        self.assertEqual(backend.config, {})
        self.process.assert_not_called()

    def test_save_failure_restores_previous_folder_and_does_not_reload(self):
        folder = self.tag2()
        config = {"roots": {"tag2": str(self.base / "previous")}, "language": "de"}
        original = copy.deepcopy(config)
        backend = self.backend(config)
        with mock.patch.object(mf, "save_config", side_effect=OSError("unavailable")), \
                mock.patch.object(app, "load_games") as reload_games:
            backend.nav._picked("library_folder", str(folder))
        self.assertEqual(config, original)
        reload_games.assert_not_called()
        self.assertIsNone(backend.nav.overlay)

    def test_already_added_folder_is_idempotent_and_keeps_other_preferences(self):
        folder = self.tag2()
        config = {"language": "ja", "roots": {"t4": "old-t4"},
                  "online_prefs": {"t4": {"auto_login": True}}, "tag2": {"show": False}}
        backend = self.backend(config)
        self.choose(backend, folder)
        original = copy.deepcopy(config)
        self.choose(backend, folder)
        self.assert_saved(backend, folder)
        self.assertEqual(config, original)
        self.assertEqual(backend.nav.tile_ids().count("tag2"), 1)

    def test_read_only_game_folder_needs_no_write_access(self):
        folder = self.tag2("read-only game")
        marker = self.files[str(folder / "Tag2Launcher.exe")]
        original = marker.read_bytes()
        real_open = builtins.open

        def guarded_open(path, mode="r", *args, **kwargs):
            if isinstance(path, (str, os.PathLike)) and Path(os.path.realpath(path)).is_relative_to(folder.resolve()):
                if any(flag in mode for flag in "wax+"):
                    raise PermissionError("read-only selected folder")
            return real_open(path, mode, *args, **kwargs)

        backend = self.backend()
        with mock.patch.object(builtins, "open", side_effect=guarded_open):
            self.choose(backend, folder)
        self.assert_saved(backend, folder)
        self.assertEqual(marker.read_bytes(), original)
        self.assertEqual([p.name for p in folder.iterdir()], [".launcher-marker"])

    def test_long_unicode_folder_is_remembered_without_truncation(self):
        folder = self.tag2("日本語/" + "/".join(["äöü-very-long-folder-" * 2] * 6))
        self.assertGreater(len(str(folder)), 260)
        backend = self.backend()
        self.choose(backend, folder)
        self.assert_saved(backend, folder)

    def test_wrong_folder_keeps_existing_games_and_settings(self):
        wrong = self.base / "wrong folder"
        wrong.mkdir()
        config = {"language": "ko", "roots": {"tag2": "previous"}, "text_size": 130}
        original = copy.deepcopy(config)
        backend = self.backend(config)
        self.choose(backend, wrong)
        self.assertEqual(config, original)
        self.assertIsNone(backend.nav.overlay)
        self.assertIsNone(backend.nav.library_preview)
        self.process.assert_not_called()
        self.fetch.assert_not_called()

    def test_parent_with_different_games_is_ambiguous(self):
        self.t5("mixed/T5 install")
        folder = self.tag2("mixed/TAG2 install")
        self.assertIsNone(game_library.local_game_folder(str(folder.parent), []))

    def test_exact_game_folder_wins_over_other_game_in_a_child(self):
        folder = self.tag2("direct")
        self.t5("direct/T5 install")
        found = game_library.local_game_folder(str(folder), [])
        self.assertEqual(found[0]["id"], "tag2")
        self.assertEqual(found[1], str(folder.resolve()))

    def test_ambiguous_t4_children_do_not_allow_another_game_to_win(self):
        for name in ("one", "two"):
            root = self.base / "mixed-t4" / name
            for relative in t4_install.SOURCE_TOOLS:
                marker = root / relative
                marker.parent.mkdir(parents=True, exist_ok=True)
                marker.write_text("# inert marker\n", encoding="utf-8")
            for relative in t4_install.SOURCE_DIRS:
                (root / relative).mkdir()
        folder = self.tag2("mixed-t4/TAG2")
        self.assertIsNone(game_library.local_game_folder(str(folder.parent), []))

    def test_unreadable_parent_keeps_add_game_flow_available(self):
        parent = self.base / "unreadable"
        parent.mkdir()
        backend = self.backend()
        with mock.patch.object(game_library.os, "scandir", side_effect=PermissionError("unavailable")):
            self.choose(backend, parent)
        self.assertEqual(backend.config, {})
        self.assertIsNone(backend.nav.overlay)
        self.assertEqual(backend.nav.library_pending, "")
        self.process.assert_not_called()
        self.fetch.assert_not_called()

    def test_source_choice_does_not_claim_no_is_preselected(self):
        backend = self.backend()
        backend.nav._ask("library_source")
        view = {}
        backend.nav._view_library_dialog(view)
        self.assertEqual(view["hint"], "")
        self.assertEqual([option["label"] for option in view["dialog"]["options"]],
                         ["@library.github", "@library.local"])
        self.assertEqual(len(view["prompts"]), 3)


if __name__ == "__main__":
    unittest.main()
