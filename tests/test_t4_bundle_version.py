"""Unmarked T4 release folders use the same version for updates and adapter pages."""
import json
import os
import sys
import unittest

from openrecomp import game_releases as gr, game_setup as gs, i18n
from openrecomp.adapters import t4
from openrecomp.nav import Game, Nav

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_game_setup import Env
from test_game_setup_nav import Game5, Setup
import release_fixtures as rf


class BundleVersion(Env):
    def bundle(self, version="0.1.6-beta", name="T4"):
        root = self.dir / name
        for marker in gr.SOURCES["t4"].markers:
            path = root / marker
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("# synthetic release marker\n", encoding="utf-8")
        (root / "release.json").write_text(json.dumps(dict(version=version)), encoding="utf-8")
        return root

    def check(self, root, launcher="0.1.10"):
        setup = gs.GameSetup({}, worker=lambda fn: fn(), launcher=launcher)
        self.assertTrue(setup.check("t4", str(root), force=True))
        [(_, kind, _, error)] = setup.poll()
        self.assertEqual((kind, error), ("check", None))
        return setup

    def test_same_release_has_no_update_badge_or_update_all(self):
        root = self.bundle()
        release = self.gh.add_t4("v0.1.6-beta")
        release["body"] = "<!-- min_launcher: 0.1.11 -->"
        setup = self.check(root)
        state = setup.view("t4")
        self.assertEqual((state["installed"], state["available"], state["required"], state["unknown"]),
                         ("0.1.6-beta", False, False, False))
        adapter = Game5("t4")
        adapter.root = str(root)
        nav = Nav([Game(adapter.m, adapter)], language="en", on_setup=Setup())
        nav.setup_state = {"t4": state}
        self.assertFalse(nav.setup_update_needed(nav.games[0]))
        self.assertNotIn("update", nav.view()["shelf"]["tiles"][0])
        nav.screen = "hub"
        for section in ("play", "online", "build"):
            nav.sec["t4"] = section
            rows = nav.items()
            self.assertNotIn("game_update", [row.get("id") for row in rows])
            self.assertNotIn("Update all", repr(i18n.localize(rows, "en")))

    def test_newer_release_updates_and_writes_marker_then_offers_nothing(self):
        root = self.bundle()
        entries = rf.t4_entries("v0.1.7") + [("T4/release.json", '{"version":"0.1.7"}')]
        self.gh.add_t4("v0.1.7", prerelease=False, zip_data=rf.zip_bytes(entries))
        setup = self.check(root)
        self.assertEqual((setup.view("t4")["available"], setup.view("t4")["required"]), (True, True))
        self.assertTrue(setup.update("t4", str(root)))
        [(_, kind, result, error)] = setup.poll()
        self.assertEqual((kind, error, result["version"]), ("update", None, "0.1.7"))
        marker = json.loads((root / gr.MARKER).read_text(encoding="utf-8"))
        self.assertEqual((marker["game"], marker["version"]), ("t4", "0.1.7"))
        self.assertEqual(gr.installed_version("t4", str(root)), "0.1.7")
        self.assertEqual(t4.release_version(str(root)), "0.1.7")
        setup.check("t4", str(root), force=True)
        setup.poll()
        self.assertEqual((setup.view("t4")["available"], setup.view("t4")["required"]), (False, False))

    def test_plain_014_release_number_is_known(self):
        root = self.bundle("0.1.4")
        self.assertEqual(gr.installed_version("t4", str(root)), "0.1.4")
        self.assertEqual(t4.release_version(str(root)), "0.1.4")
        self.assertFalse(gr.unknown_version_updatable("t4", str(root)))
        self.assertFalse(gr.on_test_track("t4", str(root)))
        self.assertEqual(gr.channel({}, "t4", str(root)), "prerelease")

    def test_bundle_beta_suffix_selects_the_test_track_without_claiming_ownership(self):
        from openrecomp import uninstall

        root = self.bundle()
        self.assertTrue(gr.on_test_track("t4", str(root)))
        self.assertEqual(gr.channel({}, "t4", str(root)), "prerelease")
        self.assertFalse(gr.managed("t4", str(root)))
        plan = uninstall.plan(dict(roots=dict(t4=str(root))), program=str(self.dir / "launcher"))
        self.assertEqual(plan["games"], [])
        self.assertIn(dict(game="t4", root=str(root), why="not_ours"), plan["skipped"])

    def test_broken_missing_or_invalid_release_stays_unknown(self):
        root = self.bundle()
        for content in ("{broken", "[]", '{"version":"not-a-version"}', '{}',
                        '[' * 1500 + '0' + ']' * 1500,
                        json.dumps(dict(version='1' * 5000 + '.1.2')), None):
            with self.subTest(content=content):
                path = root / "release.json"
                if content is None:
                    path.unlink()
                else:
                    path.write_text(content, encoding="utf-8")
                self.assertEqual(gr.installed_version("t4", str(root)), "")
                self.assertEqual(t4.release_version(str(root)), "")
                self.assertTrue(gr.unknown_version_updatable("t4", str(root)))

    def test_release_metadata_without_release_markers_is_not_a_release(self):
        root = self.bundle()
        for marker in gr.SOURCES["t4"].markers:
            (root / marker).unlink()
        self.assertEqual(gr.installed_version("t4", str(root)), "")
        self.assertEqual(t4.release_version(str(root)), "")
        self.assertFalse(gr.unknown_version_updatable("t4", str(root)))

    def test_git_directory_or_worktree_file_is_not_a_release(self):
        self.gh.add_t4("v0.1.7")
        for kind in ("directory", "file"):
            with self.subTest(kind=kind):
                root = self.bundle(name=kind)
                if kind == "directory":
                    (root / ".git").mkdir()
                else:
                    (root / ".git").write_text("gitdir: synthetic", encoding="utf-8")
                self.assertEqual(gr.installed_version("t4", str(root)), "")
                self.assertEqual(t4.release_version(str(root)), "")
                self.assertFalse(gr.unknown_version_updatable("t4", str(root)))
                self.assertFalse(self.check(root).view("t4")["available"])

    def test_launcher_marker_wins_over_disagreeing_bundle_metadata(self):
        root = self.bundle("0.1.6-beta")
        (root / gr.MARKER).write_text(json.dumps(dict(game="t4", version="0.1.7", prerelease=False)), encoding="utf-8")
        self.assertEqual(gr.installed_version("t4", str(root)), "0.1.7")
        self.assertEqual(t4.release_version(str(root)), "0.1.7")
        self.assertFalse(gr.unknown_version_updatable("t4", str(root)))

    def test_same_release_refuses_update_but_allows_explicit_reinstall(self):
        root = self.bundle()
        self.gh.add_t4("v0.1.6-beta")
        offer = self.offer("t4", "prerelease")
        with self.assertRaises(gr.ReleaseError) as raised:
            gr.update_in_place("t4", offer, str(root))
        self.assertEqual(raised.exception.key, "@setup.err_not_newer")
        result = gr.update_in_place("t4", offer, str(root), reinstall=True)
        self.assertEqual(result["version"], "0.1.6-beta")
        self.assertTrue((root / gr.MARKER).is_file())

    def test_lobby_announcement_compares_with_the_bundle_version(self):
        root = self.bundle("0.1.6")
        same = self.gh.add_t4("v0.1.6", prerelease=False)
        setup = gs.GameSetup({}, worker=lambda fn: fn())
        self.assertTrue(setup.note_lobby("t4", same, str(root)))
        self.assertEqual((setup.view("t4")["installed"], setup.view("t4")["required"]), ("0.1.6", False))
        newer = self.gh.add_t4("v0.1.7", prerelease=False)
        self.assertTrue(setup.note_lobby("t4", newer, str(root)))
        self.assertTrue(setup.view("t4")["required"])


if __name__ == "__main__":
    unittest.main()
