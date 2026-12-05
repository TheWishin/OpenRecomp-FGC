"""The portable runtime's omit list: dev-only Qt files leave the zip, nothing a player needs can (0.1.9)."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
import zipfile

from tools import package_release as package
from tools import player_matrix as matrix


ROOT = Path(__file__).resolve().parents[1]
PYSIDE = "Lib/site-packages/PySide6/"
# Exactly the development-only files of DESIGN_PL 5.2 (plus the one Designer DLL no kept file imports).
EXPECTED_OMIT = [PYSIDE + name + ".exe" for name in (
    "assistant", "designer", "linguist", "lrelease", "lupdate", "qmlcachegen", "qmlformat", "qmlimportscanner",
    "qmllint", "qmlls", "qmltyperegistrar", "rcc", "svgtoqml", "uic")] + [
    PYSIDE + "Qt6DesignerComponents.dll", PYSIDE + "include/", "*.lib", "*.pyi", PYSIDE + "typesystems/",
    PYSIDE + "glue/", PYSIDE + "doc/", PYSIDE + "scripts/", PYSIDE + "translations/*.qm"]


def load_tool(folder):
    """A private copy of tools/portable_runtime.py whose LOCK is the copy's neighbour."""
    script = Path(folder) / "portable_runtime.py"
    shutil.copyfile(ROOT / "tools" / "portable_runtime.py", script)
    spec = importlib.util.spec_from_file_location("omit_test_portable_" + Path(folder).name, script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Fixture(unittest.TestCase):
    MEMBERS = {
        "python.exe": b"inert python", "pythonw.exe": b"inert pythonw", "python312.dll": b"inert dll",
        "python312.zip": b"inert stdlib", "LICENSE.txt": b"python licence",
        PYSIDE + "__init__.py": b"# pyside", "Lib/site-packages/shiboken6/__init__.py": b"# shiboken",
        PYSIDE + "Qt6Core.dll": b"inert qt core", PYSIDE + "uic.exe": b"inert uic",
        PYSIDE + "rcc.exe": b"inert rcc", PYSIDE + "include/QtCore/qobject.h": b"// header",
        PYSIDE + "QtCore.pyi": b"# stub", PYSIDE + "pyside6.abi3.lib": b"import library",
        PYSIDE + "translations/qt_de.qm": b"qt translation", PYSIDE + "translations/README": b"kept, not .qm",
        PYSIDE + "Qt6DesignerComponents.dll": b"inert designer components",
        "Lib/site-packages/PySide6_Essentials-6.8.2.1.dist-info/LICENSE.LGPL3": b"wheel licence",
        "Lib/site-packages/PySide6_Essentials-6.8.2.1.dist-info/METADATA": b"wheel metadata",
    }
    PTH = "python312.zip\n.\nLib/site-packages\n..\n"

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="omit-test-")))
        self.cache = self.root / "cache"
        self.cache.mkdir()
        self.runtime = self.root / "portable"
        archive = self.cache / "fixture.zip"
        with zipfile.ZipFile(archive, "w") as output:
            for name, data in self.MEMBERS.items():
                output.writestr(name, data)
        data = archive.read_bytes()
        pth = self.PTH.encode()
        self.base_lock = {"schema": 1,
                          "archives": [{"filename": "fixture.zip", "sha256": hashlib.sha256(data).hexdigest(),
                                        "size": len(data)}],
                          "files": {"python312._pth": {"content_utf8": self.PTH, "size": len(pth),
                                                       "sha256": hashlib.sha256(pth).hexdigest()}}}
        for name, content in list(self.MEMBERS.items()) + [("python312._pth", pth)]:
            path = self.runtime / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        self.tool = load_tool(self.root)

    def lock(self, omit=None, **extra):
        lock = dict(self.base_lock, **extra)
        if omit is not None:
            lock["omit"] = omit
        (self.root / "portable_runtime.lock.json").write_text(json.dumps(lock), encoding="utf-8")
        return lock

    def names(self, entries):
        return {name for name, _ in entries}


class EmptyListIsTodaysRuntime(Fixture):
    def test_no_list_and_an_empty_list_give_every_member(self):
        everything = set(self.MEMBERS) | {"python312._pth"}
        for omit in (None, []):
            with self.subTest(omit=omit):
                self.lock(omit)
                self.assertEqual(self.names(self.tool.expected_entries(self.cache)), everything)
                runtime = self.tool.runtime_entries(self.runtime, self.cache)
                self.assertEqual(self.names(runtime), everything)
                self.assertEqual(dict(runtime)[PYSIDE + "uic.exe"], b"inert uic")

    def test_an_empty_list_still_refuses_an_extra_runtime_file(self):
        self.lock([])
        (self.runtime / PYSIDE / "extra.exe").write_bytes(b"MZ not pinned")
        with self.assertRaisesRegex(ValueError, "Unlisted or modified"):
            self.tool.runtime_entries(self.runtime, self.cache)


class OmittedFilesLeave(Fixture):
    OMIT = [PYSIDE + "uic.exe", PYSIDE + "rcc.exe", PYSIDE + "include/", "*.lib", "*.pyi",
            PYSIDE + "translations/*.qm", PYSIDE + "Qt6DesignerComponents.dll"]

    def test_catalog_and_runtime_leave_out_exactly_the_matches(self):
        self.lock(self.OMIT)
        gone = {PYSIDE + "uic.exe", PYSIDE + "rcc.exe", PYSIDE + "include/QtCore/qobject.h", PYSIDE + "QtCore.pyi",
                PYSIDE + "pyside6.abi3.lib", PYSIDE + "translations/qt_de.qm", PYSIDE + "Qt6DesignerComponents.dll"}
        kept = set(self.MEMBERS) - gone | {"python312._pth"}
        self.assertEqual(self.names(self.tool.expected_entries(self.cache)), kept)
        # The prepared runtime folder still holds everything; only the kept files come out of it.
        self.assertTrue((self.runtime / PYSIDE / "uic.exe").is_file())
        self.assertEqual(self.names(self.tool.runtime_entries(self.runtime, self.cache)), kept)
        self.assertIn(PYSIDE + "translations/README", kept)

    def test_a_zip_that_still_carries_an_omitted_file_is_refused(self):
        self.lock(self.OMIT)
        entries = self.tool.runtime_entries(self.runtime, self.cache)
        self.tool.validate_entries(entries, cache_root=self.cache)
        with self.assertRaisesRegex(ValueError, "Unlisted or modified"):
            self.tool.validate_entries(entries + [(PYSIDE + "uic.exe", b"inert uic")], cache_root=self.cache)

    def test_a_kept_file_cannot_be_missing(self):
        self.lock(self.OMIT)
        entries = [(n, d) for n, d in self.tool.runtime_entries(self.runtime, self.cache)
                   if n != PYSIDE + "Qt6Core.dll"]
        with self.assertRaisesRegex(ValueError, "missing pinned files"):
            self.tool.validate_entries(entries, cache_root=self.cache)

    def test_folder_patterns_and_globs(self):
        self.assertTrue(self.tool.is_omitted(PYSIDE + "include/QtCore/qobject.h", (PYSIDE + "include/",)))
        self.assertFalse(self.tool.is_omitted(PYSIDE + "includes.txt", (PYSIDE + "include/",)))
        self.assertTrue(self.tool.is_omitted("Lib/site-packages/shiboken6/Shiboken.pyi", ("*.pyi",)))
        self.assertFalse(self.tool.is_omitted(PYSIDE + "QtCore.PYI", ("*.pyi",)))  # case-sensitive
        self.assertFalse(self.tool.is_omitted("Lib/site-packages/x.py", ("*.pyi",)))


class NothingNeededCanBeOmitted(Fixture):
    def test_required_generated_and_licence_files_are_refused(self):
        for pattern in ("python.exe", "pythonw.exe", "LICENSE.txt", "python312._pth", PYSIDE + "__init__.py",
                        "Lib/site-packages/PySide6_Essentials-6.8.2.1.dist-info/", "*.LGPL3", "*.txt",
                        "python312.*"):
            with self.subTest(pattern=pattern):
                self.lock([pattern])
                with self.assertRaisesRegex(ValueError, "cannot be omitted"):
                    self.tool.expected_entries(self.cache)

    def test_the_downloaded_source_and_its_licences_are_protected(self):
        lock = {"files": {}, "downloads": [{"target": "licenses/sources/src.zip",
                                            "licenses_prefix": "licenses/PySide6"}]}
        self.assertTrue(self.tool.protected_entry("licenses/sources/src.zip", lock))
        self.assertTrue(self.tool.protected_entry("licenses/PySide6/LICENSES/LGPL-3.0-only.txt", lock))
        self.assertTrue(self.tool.protected_entry(PYSIDE + "NOTICE.md", lock))
        self.assertFalse(self.tool.protected_entry(PYSIDE + "uic.exe", lock))

    def test_bad_or_unused_patterns_are_refused(self):
        for omit in (["*"], ["**/"], ["/python.exe"], ["Lib\\site-packages\\x.exe"], ["Lib/../python.exe"],
                     ["C:/x"], [""], [" *.lib"], ["*.lib", "*.lib"], [3], "*.lib"):
            with self.subTest(omit=omit):
                self.lock(omit)
                with self.assertRaises(ValueError):
                    self.tool.expected_entries(self.cache)
        self.lock(["*.nothing"])
        with self.assertRaisesRegex(ValueError, "matches no file"):
            self.tool.expected_entries(self.cache)


class TheShippedLock(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("omit_test_real_portable", ROOT / "tools/portable_runtime.py")
        self.tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tool)
        self.lock = self.tool.load_lock()

    def test_the_list_is_the_development_only_files(self):
        self.assertEqual(list(self.tool.omit_patterns(self.lock)), EXPECTED_OMIT)

    def test_no_pattern_touches_what_the_launcher_or_the_package_scanner_needs(self):
        needed = set(self.tool.REQUIRED) | set(package.REQUIRED_RUNTIME) | set(self.lock["files"])
        needed |= {PYSIDE + name for name in (
            "Qt6Quick.dll", "Qt6QuickControls2.dll", "Qt6Svg.dll", "Qt6Designer.dll", "Qt6Help.dll",
            "Qt6UiTools.dll", "Qt6Test.dll", "Qt6QuickTest.dll", "QtQuickControls2.pyd", "QtDesigner.pyd",
            "plugins/imageformats/qsvg.dll", "qml/QtQuick/Shapes/qmldir", "resources/icudtl.dat",
            "support/__init__.py")}
        patterns = self.tool.omit_patterns(self.lock)
        for name in sorted(needed):
            self.assertFalse(self.tool.is_omitted(name, patterns), name)
        for name in self.tool.REQUIRED:
            self.assertTrue(self.tool.protected_entry(name, self.lock), name)

    def test_the_real_cache_catalog_is_smaller_and_complete(self):
        cache = Path(os.environ.get("OPENRECOMP_TEST_PORTABLE_CACHE", ROOT / "dist" / "portable-cache"))
        if not (cache / "python-3.12.10-embed-amd64.zip").is_file():
            self.skipTest("Set OPENRECOMP_TEST_PORTABLE_CACHE to a verified portable-cache folder (read only)")
        names = {name for name, _ in self.tool.expected_entries(cache)}
        self.assertTrue(set(package.REQUIRED_RUNTIME) <= names)
        self.assertTrue(self.tool.REQUIRED <= names)
        for gone in (PYSIDE + "designer.exe", PYSIDE + "QtCore.pyi", PYSIDE + "Qt6DesignerComponents.dll",
                     PYSIDE + "translations/qt_de.qm", PYSIDE + "scripts/pyside_tool.py"):
            self.assertNotIn(gone, names)
        self.assertTrue(any(name.startswith("licenses/PySide6/") for name in names))
        self.assertIn("licenses/sources/pyside-setup-everywhere-src-6.8.2.1.zip", names)


class MatrixFingerprintLeavesOmittedFilesOut(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="omit-matrix-")))

    def make(self, name, extra=()):
        root = self.temp / name
        for rel in ("pythonw.exe", PYSIDE + "Qt6Core.dll", *extra):
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"inert " + rel.encode())
        return root

    def test_prepared_runtime_and_slim_package_hash_the_same(self):
        full = self.make("full", (PYSIDE + "uic.exe", PYSIDE + "include/QtCore/qobject.h", PYSIDE + "QtCore.pyi",
                                  PYSIDE + "translations/qt_de.qm"))
        slim = self.make("slim")
        self.assertEqual(matrix.runtime_fingerprint(full), matrix.runtime_fingerprint(slim))
        kept_extra = self.make("other", (PYSIDE + "translations/README",))
        self.assertNotEqual(matrix.runtime_fingerprint(kept_extra), matrix.runtime_fingerprint(slim))


if __name__ == "__main__":
    unittest.main()
