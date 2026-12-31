"""0.1.9 zip contents: the start texts name the real start file, BUNDLE.txt only in the T4 zip, COMMANDS.txt.

Inert fixtures in a temporary folder outside the checkout; no runtime, no build, no launcher, no network.
"""
import importlib.util
from pathlib import Path
import re
import sys
import tempfile
import types
import unittest
from unittest import mock
import zipfile


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools import make_release  # noqa: E402
from openrecomp import updater  # noqa: E402

SPEC = importlib.util.spec_from_file_location("test_zip_contents_019_bundle", ROOT / "tools/t4_test_bundle.py")
bundle = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bundle)


def produced_start_texts(version="v0.1.9"):
    """Exactly the bytes make_release.make() hands to the launcher zip and Setup (make_release.py, `start = ...`)."""
    plain = version[1:]
    return (make_release.START_HERE.format(version=version, plain=plain).encode("utf-8"),
            make_release.START_HIER.format(version=version, plain=plain).encode("utf-8"))


class StartTexts(unittest.TestCase):
    def test_the_start_texts_name_run_cmd_with_a_backslash_and_hold_no_carriage_return(self):
        for name, data in zip(("START_HERE.txt", "START_HIER.txt"), produced_start_texts()):
            with self.subTest(name=name):
                text = data.decode("utf-8")
                self.assertNotIn("\r", text)          # 0.1.8: "OpenRecomp-FGC" + carriage return + "un.cmd"
                self.assertIn("OpenRecomp-FGC\\run.cmd", text)
                step = [line for line in text.split("\n") if line.startswith("2. ")]
                self.assertEqual(len(step), 1, text)
                self.assertIn("OpenRecomp-FGC\\run.cmd", step[0])
                for line in text.split("\n"):
                    self.assertFalse(any(ord(c) < 0x20 and c != "\t" for c in line), repr(line))

    def test_the_named_start_file_exists_in_the_launcher_program_folder(self):
        here, _ = produced_start_texts()
        self.assertIn("run.cmd", make_release.LAUNCHER_ITEMS)
        self.assertIn("run.cmd", updater.REQUIRED_ITEMS)
        self.assertIn(updater.ARCHIVE_TOP + "\\run.cmd", here.decode("utf-8"))


class LinuxDownload(unittest.TestCase):
    """The tar.gz for Linux: every file of the launcher zip plus the start script, which the zip must not have beside
    run.cmd (the updater of 0.1.12 and older refuses new names there)."""

    def test_the_archive_is_the_zip_plus_the_start_script(self):
        import tarfile
        with tempfile.TemporaryDirectory() as temp:
            package = Path(temp, "OpenRecomp-v0.1.13.zip")
            files = {f"{updater.ARCHIVE_TOP}/run.cmd": b"@echo off\r\n", "START_HERE.txt": b"read me\n",
                     f"{updater.ARCHIVE_TOP}/openrecomp/linux/play-on-linux.sh": b"#!/bin/bash\n"}
            with zipfile.ZipFile(package, "w") as archive:
                for name, data in files.items():
                    archive.writestr(name, data)
            name = make_release.make_linux(package, Path(temp))
            self.assertEqual(name, "OpenRecomp-v0.1.13-Linux-x64.tar.gz")
            script = f"{updater.ARCHIVE_TOP}/play-on-linux.sh"
            with tarfile.open(Path(temp, name)) as archive:
                got = {info.name: (archive.extractfile(info).read(), info.mode) for info in archive if info.isfile()}
            self.assertEqual({k: v[0] for k, v in got.items() if k != script}, files)
            self.assertEqual(got[script], ((ROOT / "openrecomp/linux/play-on-linux.sh").read_bytes(), 0o755))
            with zipfile.ZipFile(package, "a") as archive:
                archive.writestr(script, b"twice")
            Path(temp, name).unlink()
            with self.assertRaises(ValueError):
                make_release.make_linux(package, Path(temp))

    def test_the_zip_keeps_to_the_names_older_updaters_take(self):
        self.assertTrue(set(make_release.LAUNCHER_ITEMS) <= set(updater.PROGRAM_ITEMS))
        self.assertNotIn("play-on-linux.sh", updater.PROGRAM_ITEMS)
        self.assertIn("play-on-linux.sh", make_release.START_HERE)
        self.assertIn("play-on-linux.sh", make_release.START_HIER)


class Fixture(unittest.TestCase):
    """A tiny launcher tree; the two source scanners are replaced (tests/test_t4_test_bundle.py does the same)."""

    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="or-zip019-")))
        self.root = self.temp / "src"
        for name, data in (("LICENSE", b"launcher license"), ("run.cmd", b"@echo off\r\n"),
                           ("requirements.txt", b"PySide6-Essentials==6.8.2.1\n"),
                           ("openrecomp/app.py", b"pass\n")):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        selected = {name: self.root / name for name in ("LICENSE", "openrecomp/app.py")}
        scanner = types.SimpleNamespace(
            source_entries=mock.Mock(return_value=[("LICENSE", b"T4 license"), ("tools/net_play.ps1", b"# source\n")]),
            scan_entries=mock.Mock(side_effect=lambda entries: entries))
        self.enterContext(mock.patch.object(bundle.package, "source_files", return_value=selected))
        self.enterContext(mock.patch.object(bundle, "load_t4_scanner", return_value=scanner))
        self.note = ["OpenRecomp-FGC v0.1.9 (abcdef123456)", "T4 source 123456abcdef (USA SLUS-20328)"]

    def names(self, t4, dist):
        archive, _ = bundle.create_bundle(self.root, (self.root / "t4") if t4 else None, dist=self.temp / dist,
                                          note=self.note, terms=[], start=None if t4 else produced_start_texts(),
                                          release=bundle.release_manifest("v0.1.9", "stable"))
        with zipfile.ZipFile(archive) as result:
            return result.namelist(), {n: result.read(n) for n in result.namelist() if "/" not in n}


class BundleTextOnlyInTheT4Zip(Fixture):
    def test_the_launcher_zip_has_no_bundle_txt(self):
        names, loose = self.names(t4=False, dist="launcher")
        self.assertNotIn("BUNDLE.txt", names)
        self.assertEqual(sorted(loose), ["START_HERE.txt", "START_HIER.txt"])
        self.assertEqual(loose["START_HERE.txt"], produced_start_texts()[0])
        self.assertIn("OpenRecomp-FGC/run.cmd", names)
        self.assertEqual(set(make_release.LOOSE), set(loose))

    def test_the_t4_zip_keeps_bundle_txt_with_the_notes(self):
        names, loose = self.names(t4=True, dist="t4")
        self.assertIn("BUNDLE.txt", names)
        text = loose["BUNDLE.txt"].decode("utf-8")
        for line in self.note:
            self.assertIn(line, text)
        self.assertIn(bundle.STARTER, names)
        # BUNDLE.txt is public in the T4 zip: no test wording, no pinned T5DR version (T5DR installs in the launcher).
        self.assertTrue(text.startswith("OpenRecomp-FGC + Tekken 4 (build notes)\n"))
        self.assertIn("Tekken 5 > Install", text)
        self.assertNotIn("test bundle", text.casefold())
        self.assertIsNone(re.search(r"T5DR-Online-\d", text))

    def test_the_parts_list_bundle_txt_only_for_the_t4_zip(self):
        launcher = [n for n, _ in bundle._launcher_part(self.root, {}, self.note, None, None)]
        both = [n for n, _ in bundle._launcher_part(self.root, {}, self.note, None, None, starter=True)]
        self.assertNotIn("BUNDLE.txt", launcher)
        self.assertIn("BUNDLE.txt", both)

    def test_the_updater_still_accepts_an_older_launcher_zip_with_bundle_txt(self):
        self.assertIn("BUNDLE.txt", updater.LOOSE_FILES)
        self.assertNotIn("BUNDLE.txt", make_release.LOOSE)


class CommandsText(unittest.TestCase):
    def text(self):
        return make_release.commands(Path(r"D:\out"), "v0.1.9", "v0.1.6-beta", ["a.zip"], ["t.zip"],
                                     "a" * 40, "b" * 40, True)

    def test_commands_push_the_branch_that_holds_the_commit_not_main(self):
        lines = self.text().splitlines()
        self.assertNotIn("git -C <OpenRecomp-FGC checkout> push origin main", lines)
        self.assertIn("git -C <OpenRecomp-FGC checkout> push origin <the branch that holds the commit>", lines)
        self.assertIn("git -C <OpenRecomp-FGC checkout> push origin v0.1.9", lines)
        push = [i for i, line in enumerate(lines) if " push origin " in line]
        self.assertEqual(len(push), 2)
        self.assertIn("<the branch that holds the commit>", lines[push[0]])    # the branch before the tag
        self.assertTrue(any("aaaaaaaaaaaa" in line for line in lines[:push[0]]))


if __name__ == "__main__":
    unittest.main()
