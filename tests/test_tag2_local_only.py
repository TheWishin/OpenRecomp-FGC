"""TAG2 in 0.1.9: only a TAG2 PC that is already on the PC (coordinator decision CD1).

OpenRecomp names, asks, downloads, unpacks and installs nothing of TAG2: no download page, no release lookup, no
update check, no ZIP install. Every "network" here is a stand-in that fails the test when it is called; every
folder is temporary; nothing is started.
"""
import importlib
import json
import os
import re
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from openrecomp import game_manifest as gm, game_releases as gr, i18n, manifest as mf
from openrecomp.adapters.tag2 import Tag2

ROOT = Path(__file__).resolve().parent.parent
GONE = ("get", "get_hint", "choose", "folder_hint", "unpacking", "not_official", "not_tag2", "zip_invalid",
        "zip_too_large", "not_ntfs", "path_too_long", "folder_taken", "failed")
LANGS = ("en", "de", "es", "fr", "ja", "ko", "pt-BR")
TAG2_REPO = re.compile(r"adageshi|github\.com/[^ \"']*tag2", re.I)


class KnownCore:
    """A Core the launcher knows (problem ""), never started: these tests send no request."""
    on_event = None

    def problem(self):
        return ""

    def close(self):
        pass


def tree(folder):
    return sorted(str(p.relative_to(folder)) for p in Path(folder).rglob("*")) if Path(folder).exists() else []


class LocalOnly(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        patcher = mock.patch.dict(os.environ, {"OPENRECOMP_HOME": str(self.home),
                                               "USERPROFILE": str(self.base / "profile"),
                                               "OPENRECOMP_TAG2_ONLINE": "0", "OPENRECOMP_TAG2_SHELF": "0"})
        patcher.start()
        self.addCleanup(patcher.stop)
        for target in ("check_release", "store_update"):
            p = mock.patch.object(gm, target, side_effect=AssertionError(f"game_manifest.{target} was called"))
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(gr, "open_url", side_effect=AssertionError("game_releases.open_url was called"))
        p.start()
        self.addCleanup(p.stop)
        self.m = next(m for m in mf.load_all()[0] if m["id"] == "tag2")

    def never(self, *_args, **_kwargs):
        self.fail("a request was built")

    def install(self, readme="TAG2 PC 0.16.28 - build 44 - Preview\n", state=None):
        root = self.base / "profile" / "Downloads" / "TAG2-PC"
        (root / "local").mkdir(parents=True)
        (root / "Tag2Launcher.exe").write_bytes(b"MZ")
        if readme is not None:
            (root / "README.txt").write_text(readme, encoding="utf-8")
        if state is not None:
            (root / "state.json").write_text(json.dumps(state), encoding="utf-8")
        return root

    def adapter(self, config=None):
        a = Tag2(dict(self.m, adapter="tag2"), config if config is not None else {}, core=KnownCore(), fetch=self.never)
        a.build_tools = lambda: False
        return a

    # ---------------------------------------------------------------- no update check
    def test_the_manifest_has_no_updates_block(self):
        shipped = json.loads((ROOT / "games" / "tag2.json").read_text(encoding="utf-8"))
        self.assertNotIn("updates", shipped)
        self.assertNotIn("updates", self.m)
        self.assertEqual(self.m["code_adapter"], "tag2")
        self.assertEqual(self.m["shelf"], "found")

    def test_no_update_check_is_ever_asked(self):
        self.install()
        a = self.adapter()
        self.assertTrue(a.found())
        self.assertIsNone(a.update)
        self.assertFalse(a.check_updates())
        self.assertFalse(a.check_updates(wait=True))
        self.assertIsNone(a.update_offer())
        self.assertNotEqual(a.status()["status"], "@setup.update_available")
        self.assertEqual(tree(self.home / "art"), [])

    def test_the_version_is_still_read_from_tag2s_own_files(self):
        self.install()
        a = self.adapter()
        self.assertEqual(a.installed_version(), "0.16.28")
        self.assertEqual(a.status()["version"], i18n.literal("0.16.28"))
        (Path(a.root) / "state.json").write_text(json.dumps(dict(highest_version="0.16.33")), encoding="utf-8")
        self.assertEqual(a.installed_version(), "0.16.33")
        (Path(a.root) / "state.json").write_text("not json", encoding="utf-8")
        self.assertEqual(a.installed_version(), "0.16.28")
        (Path(a.root) / "README.txt").unlink()
        self.assertEqual(a.installed_version(), "")
        self.assertEqual(a.status()["version"], "@unknown")

    # ---------------------------------------------------------------- no ZIP install, no download page
    def test_one_plain_folder_row_and_no_link(self):
        a = self.adapter()
        rows = a.sources()
        self.assertEqual(len(rows), 1)
        row = rows[0]
        self.assertEqual((row["id"], row["kind"], row["exts"]), ("folder", "folder", []))
        self.assertNotIn(".zip", json.dumps(row))
        self.assertFalse(hasattr(a, "build_links"))      # no link mechanism at all (T2)
        self.assertEqual(a.source_state()["running"], False)
        self.assertFalse(hasattr(a, "fetch_digest"))

    def test_a_zip_is_refused_and_nothing_is_written(self):
        zip_path = self.base / "profile" / "Downloads" / "TAG2-PC-Launcher-0.16.28.zip"
        zip_path.parent.mkdir(parents=True)
        with zipfile.ZipFile(zip_path, "w") as z:
            z.writestr("Tag2Launcher.exe", b"MZ launcher")
            z.writestr("Tag2.Launcher.Core.dll", b"MZ core")
        config = {}
        a = self.adapter(config)
        before = tree(self.home), tree(self.base / "profile")
        with self.assertRaises(RuntimeError) as cm:
            a.set_source("folder", str(zip_path))
        self.assertEqual(i18n.localize(cm.exception.args[0], "en"),
                         i18n.localize(a.message("manifest.not_install", exe=i18n.literal("Tag2Launcher.exe")), "en"))
        self.assertEqual(config, {})
        self.assertFalse(a.found())
        self.assertEqual((tree(self.home), tree(self.base / "profile")), before)
        self.assertFalse((self.home / "installs").exists())

    def test_a_tag2_folder_is_taken_as_before(self):
        root = self.install()
        config = {}
        a = self.adapter(config)
        self.assertEqual(a.set_source("folder", str(root)), "reload")
        self.assertEqual(config["roots"]["tag2"], os.path.realpath(root))

    def test_the_zip_installer_is_gone(self):
        self.assertFalse((ROOT / "openrecomp" / "adapters" / "tag2_install.py").exists())
        with self.assertRaises(ImportError):
            importlib.import_module("openrecomp.adapters.tag2_install")

    # ---------------------------------------------------------------- not found
    def test_not_found_the_tile_stays_hidden(self):
        a = self.adapter()
        self.assertFalse(a.found())
        self.assertFalse(a.shelf_visible())
        from openrecomp.app import load_games
        self.assertNotIn("tag2", [g.m["id"] for g in load_games({})[0]])

    def test_a_tag2_pc_in_another_folder_has_no_tile_unless_chosen_before(self):
        """No tile = no Build page: the docs may offer TAG2 > Build > Game folder only when the tile shows."""
        root = self.base / "elsewhere" / "TAG2-PC"
        root.mkdir(parents=True)
        (root / "Tag2Launcher.exe").write_bytes(b"MZ")
        from openrecomp.app import load_games
        self.assertFalse(self.adapter().shelf_visible())
        self.assertNotIn("tag2", [g.m["id"] for g in load_games({})[0]])
        chosen = {"roots": {"tag2": str(root)}}                 # chosen earlier (0.1.8 or a tester): still shows
        self.assertTrue(self.adapter(chosen).shelf_visible())
        page = (ROOT / "docs" / "TAG2.md").read_text(encoding="utf-8")
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8").split("\n## v0.1.8", 1)[0]
        for text in (page, changelog):
            self.assertNotIn("somewhere else? Choose its folder", text)
            self.assertNotIn("(another folder: TAG2 > Build > Game folder)", text)
        self.assertIn("When the tile shows, TAG2 > Build > **Game folder**", page)

    def test_the_test_switch_shows_a_missing_tile_that_offers_nothing_to_download(self):
        a = self.adapter()
        self.assertEqual(Tag2.missing_hint, "@tag2.not_found")
        with mock.patch.dict(os.environ, {"OPENRECOMP_TAG2_SHELF": "1"}):
            self.assertTrue(a.shelf_visible())
            from openrecomp.app import load_games
            games = {g.m["id"]: g for g in load_games({})[0]}
            self.assertIn("tag2", games)
            self.assertEqual(games["tag2"].a.status()["detail"], "@tag2.not_found")
        self.assertTrue(self.adapter({"tag2": {"show": True}}).shelf_visible())
        status = a.status()
        self.assertEqual((status["status"], status["detail"]), ("@not_found", "@tag2.not_found"))
        self.assertFalse(hasattr(a, "build_links"))      # no link mechanism at all (T2)
        self.assertEqual(i18n.localize("@tag2.not_found", "en"),
                         "TAG2 PC was not found on this PC. If you have it, choose the folder that holds Tag2Launcher.exe.")

    # ---------------------------------------------------------------- texts and files
    def test_no_catalog_keeps_a_text_of_the_zip_install(self):
        english = i18n.catalog("en")
        for code in LANGS:
            catalog = i18n.catalog(code)
            self.assertFalse([k for k in catalog if k in {"tag2.install." + g for g in GONE}], code)
            self.assertIn("tag2.not_found", catalog, code)
            if code != "en":
                self.assertNotEqual(catalog["tag2.not_found"], english["tag2.not_found"], code)
            for key in ("tag2.install.not_built", "tag2.install.not_built_tools"):
                self.assertIn(key, catalog, code)

    def test_no_shipped_file_names_tag2s_repository(self):
        hits = []
        for folder in ("openrecomp", "games"):
            for path in (ROOT / folder).rglob("*"):
                if not path.is_file() or "__pycache__" in path.parts:
                    continue
                try:
                    text = path.read_text(encoding="utf-8")
                except (UnicodeDecodeError, OSError):
                    continue
                hits += [f"{path.relative_to(ROOT)}: {m.group(0)}" for m in TAG2_REPO.finditer(text)]
        self.assertEqual(hits, [])


if __name__ == "__main__":
    unittest.main()
