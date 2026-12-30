"""tools/make_installer.py and tools/installer/setup.cpp: the archive, bundle checks, texts, manifest.

Compiling the real Setup needs Visual Studio's C++ tools and takes a while: set OPENRECOMP_SETUP_BUILD_TEST=1
for that test (the release check and the installer proof run it). zip.h: test_installer_zip.py; real Setup
programs: test_installer_run.py.
"""
import hashlib
import io
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import make_installer as mi  # noqa: E402

SETUP = (ROOT / "tools" / "installer" / "setup.cpp").read_text(encoding="utf-8")


def bundle(extra=(), skip=()):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", zipfile.ZIP_DEFLATED) as z:
        for name in ("START_HERE.txt", "OpenRecomp-FGC/portable/pythonw.exe", "OpenRecomp-FGC/portable/python312._pth",
                     "OpenRecomp-FGC/openrecomp/app.py", "OpenRecomp-FGC/openrecomp/__init__.py", "T4/tools/build_game.ps1"):
            if name not in skip:
                z.writestr(name, '__version__ = "1.2.3"\n' if name.endswith("__init__.py") else name * 50)
        for name, content in extra:
            z.writestr(name, content)
    data.seek(0)
    return data


class BundleTest(unittest.TestCase):
    def test_launcher_and_t4_taken_start_texts_left_out(self):
        files = mi.bundle_files(bundle())
        names = [n for n, _ in files]
        self.assertIn("OpenRecomp-FGC/portable/pythonw.exe", names)
        self.assertIn("T4/tools/build_game.ps1", names)
        self.assertNotIn("START_HERE.txt", names)
        self.assertEqual(mi.bundle_version(files), "1.2.3")

    def test_refuses_game_files_traversal_and_foreign_folders(self):
        for name in ("OpenRecomp-FGC/game.iso", "T4/disc/SLUS_203.28", "OpenRecomp-FGC/x/EBOOT.BIN",
                     "OpenRecomp-FGC/a/../../evil.txt", "Other/readme.txt", "OpenRecomp-FGC/trail. /x"):
            with self.subTest(name=name), self.assertRaises(mi.InstallerError):
                mi.bundle_files(bundle(extra=[(name, b"x")]))

    def test_refuses_a_bundle_without_the_portable_runtime(self):
        with self.assertRaises(mi.InstallerError):
            mi.bundle_files(bundle(skip=("OpenRecomp-FGC/portable/pythonw.exe",)))


class FullSetupGamesTest(unittest.TestCase):
    """A full Setup carries each game's release files exactly as published, in bundled-games/<game>/."""

    def release(self, base, game, names):
        folder = Path(base) / game
        folder.mkdir()
        for name in names:
            (folder / name).write_bytes(name.encode("ascii") * 3)
        return folder

    def test_exact_release_files_taken_unchanged(self):
        with tempfile.TemporaryDirectory() as work:
            t5 = self.release(work, "a", ("T5DR-Online-1.2.0.zip", "SHA256SUMS", "SHA256SUMS.sig"))
            t4 = self.release(work, "b", ("OpenRecomp-Tekken4-v0.1.0.zip", "SHA256SUMS", "SHA256SUMS.sig"))
            files = dict(mi.game_files({"t5dr": t5, "t4": t4}))
        self.assertEqual(sorted(files), ["bundled-games/t4/OpenRecomp-Tekken4-v0.1.0.zip", "bundled-games/t4/SHA256SUMS",
                                         "bundled-games/t4/SHA256SUMS.sig", "bundled-games/t5dr/SHA256SUMS",
                                         "bundled-games/t5dr/SHA256SUMS.sig", "bundled-games/t5dr/T5DR-Online-1.2.0.zip"])
        self.assertEqual(files["bundled-games/t5dr/SHA256SUMS"], b"SHA256SUMS" * 3)

    def test_refuses_anything_but_a_release(self):
        cases = [("t5dr", ("T5DR-Online-1.2.0.zip", "SHA256SUMS")),                               # no signature
                 ("t5dr", ("T5DR-Online-1.2.0.zip", "SHA256SUMS", "SHA256SUMS.sig", "NOTES.md")),
                 ("t5dr", ("game.iso", "SHA256SUMS", "SHA256SUMS.sig")),
                 ("t4", ("T5DR-Online-1.2.0.zip", "SHA256SUMS", "SHA256SUMS.sig")),                 # wrong game's zip
                 ("t6", ("OpenRecomp-Tekken4-v0.1.0.zip", "SHA256SUMS", "SHA256SUMS.sig"))]
        for game, names in cases:
            with self.subTest(game=game, names=names), tempfile.TemporaryDirectory() as work:
                with self.assertRaises(mi.InstallerError):
                    mi.game_files({game: self.release(work, "x", names)})

    def test_release_zips_are_stored_not_compressed_again(self):
        blob = archive_of([("bundled-games/t4/x.zip", b"A" * 100_000), ("OpenRecomp-FGC/a.txt", b"A" * 100_000)])
        _header, files = mi.parse_setup(blob)
        self.assertEqual(dict(files)["bundled-games/t4/x.zip"], b"A" * 100_000)
        self.assertGreater(len(blob), 100_000)       # the zip stored, the text compressed
        self.assertLess(len(blob), 110_000)


def archive_of(files, version="0.9.0", program=b""):
    """The bytes of a Setup whose program is only `program` (append_archive without its checksum step)."""
    from unittest import mock
    with tempfile.TemporaryDirectory() as work, mock.patch.object(mi, "fix_checksum"):
        out = Path(work) / "setup.exe"
        out.write_bytes(program)
        mi.append_archive(out, files, mi.file_list(files, version))
        return out.read_bytes()


class ArchiveTest(unittest.TestCase):
    FILES = [("a/empty.txt", b""), ("a/small.txt", b"hello"), ("b/text.py", b"print('x')\n" * 5000),
             ("b/\u00e4\u30c6.txt", b"name"), ("c/random.bin", os.urandom(200_000))]

    def test_round_trip_and_checksums(self):
        blob = archive_of(self.FILES)
        header, back = mi.parse_setup(blob)
        self.assertEqual((header["version"], header["name"], header["files"]), ("0.9.0", "OpenRecomp-FGC", "5"))
        self.assertEqual(back, self.FILES)
        self.assertLess(len(blob), sum(len(d) for _, d in self.FILES))     # the text compresses, random is stored
        self.assertEqual(blob, archive_of(self.FILES))                      # the same files give the same archive

    def test_it_is_an_ordinary_zip_behind_the_program(self):
        listing = mi.file_list(self.FILES, "0.9.0")
        program = b"MZ" + b"\0" * 500 + hashlib.sha256(listing).hexdigest().encode() + b"\0" * 500
        blob = archive_of(self.FILES, program=program)
        self.assertTrue(blob.startswith(program + b"PK\3\4"))
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            self.assertEqual(z.namelist(), [mi.LIST_NAME] + [p for p, _ in self.FILES])
            self.assertIsNone(z.testzip())
            self.assertEqual(z.infolist()[0].header_offset, len(program))
            self.assertLessEqual({i.compress_type for i in z.infolist()}, {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED})
        self.assertEqual(mi.parse_setup(blob)[1], self.FILES)
        with self.assertRaises(mi.InstallerError):          # the program of another Setup
            mi.parse_setup(archive_of(self.FILES, program=b"MZ" + b"\0" * 500))

    def test_damaged_is_refused(self):
        blob = archive_of(self.FILES)
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            at = z.infolist()[-1].header_offset + 1000
        damaged = bytearray(blob)
        damaged[at] ^= 0xFF
        for bad in (bytes(damaged), blob[:-30], blob[:len(blob) // 2], b""):
            with self.assertRaises(mi.InstallerError):
                mi.parse_setup(bad)

    def test_a_file_that_is_not_in_the_list_is_refused(self):
        data = io.BytesIO(archive_of(self.FILES))
        with zipfile.ZipFile(data, "a") as z:
            z.writestr("extra.txt", "x")
        with self.assertRaises(mi.InstallerError):
            mi.parse_setup(data.getvalue())

    def test_setup_and_tool_agree_on_the_list(self):
        self.assertIn(f'LIST_NAME = "{mi.LIST_NAME}"', SETUP)
        self.assertIn('L"SETUP", RT_RCDATA', SETUP)
        self.assertIn("SETUP RCDATA", Path(mi.__file__).read_text(encoding="utf-8"))


class SetupSourceTest(unittest.TestCase):
    def test_every_language_has_every_text(self):
        count = len(re.search(r"enum Text \{(.*?)T_COUNT", SETUP, re.S).group(1).split(","))
        blocks = re.findall(r'\{L"(\w\w)", \{(.*?)\n    \}\},', SETUP, re.S)
        self.assertEqual([code for code, _ in blocks], ["en", "de", "es", "fr", "ja", "ko", "pt"])
        for code, body in blocks:
            texts = re.findall(r'^\s+L"(?:[^"\\]|\\.)*",$', body, re.M)
            self.assertEqual(len(texts), count - 1, code)

    def test_per_user_without_admin_rights(self):
        manifest = (ROOT / "tools" / "installer" / "setup.manifest").read_text(encoding="utf-8")
        self.assertIn('level="asInvoker"', manifest)
        self.assertIn("HKEY_CURRENT_USER, reg_key(UNINSTALL_KEY)", SETUP)
        self.assertNotIn("HKEY_LOCAL_MACHINE", SETUP)

    def test_the_window_installs_worker_thread_starts_com_for_the_shortcuts(self):
        # COM is per thread; the window's install runs on worker_main, not on wWinMain's thread (review F5).
        body = SETUP[SETUP.index("static DWORD WINAPI worker_main"):SETUP.index("static void browse")]
        self.assertLess(body.index("CoInitializeEx"), body.index("install("))
        self.assertIn("CoUninitialize", body)
        self.assertIn("could not make the Start menu shortcut", SETUP)

    def test_the_window_gets_the_workers_progress(self):
        # Up to 0.1.11 nobody set Progress::window: the bar and the status line stayed empty during the install.
        self.assertIn("g.pr.window = h;", SETUP[SETUP.index("case WM_CREATE:"):SETUP.index("case WM_CTLCOLORSTATIC")])

    def test_uninstall_keeps_games_and_saves(self):
        body = SETUP[SETUP.index("static void remove_settings"):SETUP.index("static std::vector<std::wstring> leftovers")]
        self.assertNotIn('L"installs"', body)
        self.assertIn('L"settings.json"', body)          # t4-source\<id>\settings.json only; save\ stays
        self.assertIn("is_game_entry(f)", SETUP[SETUP.index("static int uninstall"):])


@unittest.skipUnless(os.environ.get("OPENRECOMP_SETUP_BUILD_TEST") == "1", "set OPENRECOMP_SETUP_BUILD_TEST=1")
class BuildTest(unittest.TestCase):
    def test_compiles_the_uninstaller_without_warnings(self):
        with tempfile.TemporaryDirectory() as work:
            out = Path(work) / "Uninstall.exe"
            warnings = mi.compile_program(work, out, "0.1.0", description="test", filename="Uninstall.exe",
                                          icon=ROOT / "openrecomp" / "ui" / "assets" / "icon.ico")
            self.assertEqual(warnings, [])
            self.assertEqual(out.read_bytes()[:2], b"MZ")

    def test_a_failed_placement_puts_everything_back(self):
        """A real Setup (fake bundle), run silently with OPENRECOMP_SETUP_TEST_FAIL_AT: only failing runs, so no
        shortcut or Apps & Features entry is ever made on this PC (review installer-8d29372 finding 3)."""
        import subprocess
        import winreg

        def registered():
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                    r"Software\OpenRecomp-FGC-SetupTest\Software\OpenRecomp-FGC\Setup"):
                    return True
            except OSError:
                return False
        with tempfile.TemporaryDirectory() as work:
            work = Path(work)
            facts = mi.make(bundle(), work / "dist", log=lambda *a: None)
            self.assertEqual(facts["warnings"], [])
            setup = facts["setup"]
            # Never run a Setup without the failure hook: it would really install (shortcut, Apps & Features).
            for hook in ("OPENRECOMP_SETUP_TEST_FAIL_AT", "OPENRECOMP_SETUP_TEST_ROOT"):
                self.assertIn(hook.encode("utf-16-le"), Path(setup).read_bytes())

            def run(folder, fail_at):
                env = dict(os.environ, OPENRECOMP_SETUP_TEST_FAIL_AT=str(fail_at),
                           OPENRECOMP_SETUP_TEST_ROOT=str(work / "root"))
                return subprocess.run([setup, "/S", "/nostart", "/nodesktop", "/D=" + str(folder),
                                       "/log=" + str(work / "setup.log")], env=env, timeout=120).returncode

            # A first install that fails after two files: nothing of it stays (no files without a record).
            fresh = work / "fresh"
            self.assertEqual(run(fresh, 3), 2)
            left = [p for p in fresh.rglob("*")] if fresh.exists() else []
            self.assertEqual([p for p in left if p.is_file()], [])
            # An update that fails midway: every replaced file is the old one again, the record unchanged.
            old = work / "old"
            names = ["OpenRecomp-FGC/openrecomp/__init__.py", "OpenRecomp-FGC/openrecomp/app.py",
                     "OpenRecomp-FGC/portable/pythonw.exe", "OpenRecomp-FGC/portable/python312._pth"]
            for name in names:
                (old / name).parent.mkdir(parents=True, exist_ok=True)
                (old / name).write_text("old " + name, encoding="utf-8")
            record = "# OpenRecomp-FGC install record\nversion=1.0.0\ndesktop=0\n" + "".join(
                "file=" + name + "\n" for name in names)
            (old / "OpenRecomp-install.txt").write_text(record, encoding="utf-8")
            for fail_at in (1, 3, 5):
                with self.subTest(fail_at=fail_at):
                    self.assertEqual(run(old, fail_at), 2)
                    for name in names:
                        self.assertEqual((old / name).read_text(encoding="utf-8"), "old " + name)
                    self.assertEqual((old / "OpenRecomp-install.txt").read_text(encoding="utf-8"), record)
                    self.assertEqual(sorted(p.name for p in old.iterdir()), ["OpenRecomp-FGC", "OpenRecomp-install.txt"])
            self.assertFalse(registered())
            self.assertIn("could not place", (work / "setup.log").read_text(encoding="utf-8-sig"))


if __name__ == "__main__":
    unittest.main()
