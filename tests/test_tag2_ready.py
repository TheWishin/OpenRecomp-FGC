"""What a TAG2 PC that is already on the PC still needs (openrecomp/adapters/tag2_ready.py) and how the adapter says it.

Only temporary folders: no real TAG2 folder, launcher data folder or Program Files folder is read or written, and
nothing is started (the Core is a stand-in that is never asked anything).
"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openrecomp import i18n, manifest as mf
from openrecomp.adapters import tag2_ready as tr
from openrecomp.adapters.tag2 import Tag2
from openrecomp.nav import Game, Nav


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        patcher = mock.patch.dict(os.environ, {"OPENRECOMP_HOME": str(self.base / "home"),
                                               "USERPROFILE": str(self.base / "profile"),
                                               "OPENRECOMP_TAG2_ONLINE": "0", "OPENRECOMP_TAG2_SHELF": "0"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.m = next(m for m in mf.load_all()[0] if m["id"] == "tag2")


class Readiness(Case):
    def msvc(self, base, version="14.44.35207"):
        folder = base / "Microsoft Visual Studio" / "2022" / "BuildTools" / "VC" / "Tools" / "MSVC" / version
        for rel in ("include/vcruntime.h", "include/vector", "lib/x64/msvcrt.lib", "lib/x64/msvcprt.lib"):
            (folder / rel).parent.mkdir(parents=True, exist_ok=True)
            (folder / rel).write_bytes(b"")

    def sdk(self, base, version="10.0.26100.0"):
        kit = base / "Windows Kits" / "10"
        for rel in ("um/Windows.h", "ucrt/stdio.h", "shared/sdkddkver.h"):
            (kit / "Include" / version / rel).parent.mkdir(parents=True, exist_ok=True)
            (kit / "Include" / version / rel).write_bytes(b"")
        for rel in ("um/x64/kernel32.lib", "ucrt/x64/ucrt.lib"):
            (kit / "Lib" / version / rel).parent.mkdir(parents=True, exist_ok=True)
            (kit / "Lib" / version / rel).write_bytes(b"")

    def tools(self, base):
        env = {"ProgramFiles(x86)": str(base / "pf86"), "ProgramFiles": str(base / "pf")}
        return tr.build_tools(env, registry=lambda: [])

    def test_the_cpp_tools_tag2_needs_in_their_usual_places(self):
        self.assertFalse(self.tools(self.base))
        self.msvc(self.base / "pf86")
        self.assertFalse(self.tools(self.base))                         # no Windows SDK yet
        self.sdk(self.base / "pf86", "10.0.22621.0")
        self.assertFalse(self.tools(self.base))                         # too old for TAG2
        self.sdk(self.base / "pf86")
        self.assertTrue(self.tools(self.base))

    def test_an_older_msvc_is_not_enough(self):
        self.msvc(self.base / "pf86", "14.43.34808")
        self.sdk(self.base / "pf86")
        self.assertFalse(self.tools(self.base))

    def test_the_sdk_from_the_registry_and_the_environment_counts(self):
        self.msvc(self.base / "pf86")
        self.sdk(self.base / "elsewhere")
        env = {"ProgramFiles(x86)": str(self.base / "pf86"), "ProgramFiles": str(self.base / "pf")}
        kit = self.base / "elsewhere" / "Windows Kits" / "10"
        self.assertFalse(tr.build_tools(env, registry=lambda: []))
        self.assertTrue(tr.build_tools(env, registry=lambda: [kit]))
        self.assertTrue(tr.build_tools(dict(env, WindowsSdkDir=str(kit)), registry=lambda: []))

    def test_built_means_tag2s_record_names_a_game_that_exists(self):
        root = self.base / "TAG2"
        native = root / "local" / "native"
        native.mkdir(parents=True)
        self.assertEqual(tr.readiness(root, tools=lambda: False), dict(built=False, tools=False))
        exe = root / "local" / "native" / "versions" / "x" / "bin" / "TekkenTag2Hints.exe"
        (native / "current.json").write_text(json.dumps(dict(Entrypoint=str(exe))), encoding="utf-8")
        self.assertFalse(tr.built(root))
        exe.parent.mkdir(parents=True)
        exe.write_bytes(b"MZ")
        self.assertEqual(tr.readiness(root, tools=lambda: self.fail("not asked once built")), dict(built=True, tools=None))
        (native / "current.json").write_text("not json", encoding="utf-8")
        self.assertFalse(tr.built(root))

    def test_the_module_only_reads(self):
        source = Path(tr.__file__).read_text(encoding="utf-8")
        for word in ("subprocess", "urllib", "socket", "zipfile", "shutil", "open_url", "write_", "mkdir", "unlink"):
            self.assertNotIn(word, source, word)


class KnownCore:
    """A Core the launcher knows (problem ""), never started: these tests send no request."""
    on_event = None

    def problem(self):
        return ""

    def close(self):
        pass


class InTheAdapter(Case):
    def install(self, built=False):
        root = self.base / "profile" / "Downloads" / "TAG2-PC"
        (root / "local" / "native").mkdir(parents=True)
        (root / "Tag2Launcher.exe").write_bytes(b"MZ")
        if built:
            exe = root / "local" / "native" / "v" / "bin" / "TekkenTag2Hints.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"MZ")
            (root / "local" / "native" / "current.json").write_text(json.dumps(dict(Entrypoint=str(exe))), encoding="utf-8")
        return root

    def adapter(self, config=None, tools=False):
        a = Tag2(dict(self.m, adapter="tag2"), config if config is not None else {}, core=KnownCore())
        a.build_tools = lambda: tools
        return a

    def test_not_built_says_where_to_build_and_whether_the_tools_are_there(self):
        self.install()
        a = self.adapter()
        self.assertTrue(a.found())
        self.assertEqual(a.build_ready(), "@tag2.install.not_built_tools")
        self.assertEqual(a.status()["detail"], "@tag2.install.not_built_tools")
        b = self.adapter(tools=True)
        self.assertEqual(b.build_ready(), "@tag2.install.not_built")
        self.assertEqual(b.status()["detail"], "@tag2.install.not_built")

    def test_a_built_install_says_what_it_said_before(self):
        self.install(built=True)
        a = self.adapter()
        self.assertTrue(a.found())
        self.assertEqual(a.build_ready(), "@manifest.no_build")
        self.assertEqual(a.status()["detail"], "@manifest.ready_hint")

    def test_the_build_page_of_a_found_install_says_the_folder_is_in_use_not_a_t4_text(self):
        root = self.install()
        a = self.adapter({"roots": {"tag2": str(root)}})
        nav = Nav([Game(self.m, a)], language="en")
        nav.screen = "hub"
        nav.sec[nav.game.id] = "build"
        page = i18n.localize(nav.view(), "en")["build"]
        game = next(c for c in page["cards"] if c["id"] == "game")
        self.assertEqual((game["status"], game["text"]), ("done", "Play, Build and Online use this folder."))
        self.assertNotIn("Get TAG2 PC", [act["label"] for act in game["actions"]])

    def test_both_texts_are_in_every_catalog(self):
        english = i18n.catalog("en")
        for code in ("en", "de", "es", "fr", "ja", "ko", "pt-BR"):
            catalog = i18n.catalog(code)
            for key in ("tag2.install.not_built", "tag2.install.not_built_tools"):
                self.assertIn(key, catalog, code)
                if code != "en":
                    self.assertNotEqual(catalog[key], english[key], (code, key))


if __name__ == "__main__":
    unittest.main()
