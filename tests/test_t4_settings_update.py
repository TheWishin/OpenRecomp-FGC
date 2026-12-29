"""T4's old launcher settings survive an exchange; inert files, no network or game."""
import json
import os
from pathlib import Path
import stat
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest import mock

from openrecomp import game_releases as gr


class LauncherSettingsUpdate(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory(dir=Path(__file__).parent)))
        self.root = self.temp / "T4"
        (self.root / "launcher").mkdir(parents=True)
        self.old = self.root / "launcher" / "settings.json"
        self.target = self.root / "settings.json"
        self.settings = b'{"resolution":"2560x1440","sound":false,"controls":{"p1":"pad"}}'
        self.old.write_bytes(self.settings)
        os.utime(self.old, ns=(2_000_000_000, 2_000_000_000))
        (self.root / gr.MARKER).write_text(json.dumps(dict(game="t4", version="0.1.6-beta")))
        self.offer = dict(version="0.1.7", tag="v0.1.7", zip=dict(size=1, sha256="fixture"))
        self.enterContext(mock.patch.dict(os.environ, OPENRECOMP_HOME=str(self.temp / "profile")))
        self.enterContext(mock.patch.object(gr, "processes_under", return_value=[]))
        self.enterContext(mock.patch.object(gr, "free_space", return_value=100_000_000_000))
        self.enterContext(mock.patch.object(gr, "verified_zip", side_effect=self.download))
        self.enterContext(mock.patch.object(gr, "unpack", side_effect=self.unpack))

    def download(self, src, offer, destination, **kwargs):
        path = Path(destination) / "release.zip"
        path.parent.mkdir(parents=True)
        path.write_bytes(b"inert archive")
        return str(path)

    def unpack(self, src, archive, destination, offer, **kwargs):
        new = Path(destination)
        (new / "launcher").mkdir(parents=True)
        (new / "launcher" / "core.py").write_text("# new inert launcher\n")
        return str(new)

    def update(self, game="t4", **kwargs):
        return gr.update_in_place(game, self.offer, str(self.root), keys=(), **kwargs)

    def test_old_launcher_settings_are_copied_before_it_is_exchanged(self):
        self.assertEqual(self.update()["version"], "0.1.7")
        self.assertEqual(self.target.read_bytes(), self.settings)
        self.assertFalse(self.old.exists())
        self.assertEqual(list(self.root.glob(".openrecomp-settings-*")), [])

    def test_no_old_settings_leaves_root_missing(self):
        self.old.unlink()
        self.update()
        self.assertFalse(self.target.exists())

    def test_no_old_launcher_folder_needs_no_migration(self):
        self.old.unlink()
        self.old.parent.rmdir()
        with self.assertNoLogs(gr.__name__, level="WARNING"):
            self.update()
        self.assertFalse(self.target.exists())

    def test_settings_at_the_size_limit_are_copied(self):
        contents = b'{"padding":"' + b"x" * (1_000_000 - 14) + b'"}'
        self.assertEqual(len(contents), 1_000_000)
        self.old.write_bytes(contents)
        self.update()
        self.assertEqual(self.target.read_bytes(), contents)

    def test_damaged_non_object_or_oversized_settings_are_not_copied(self):
        for contents in (b"broken", b"[]", b"\xff", b'{"padding":"' + b"x" * (1 << 20) + b'"}'):
            with self.subTest(size=len(contents)):
                self.old.write_bytes(contents)
                with self.assertLogs(gr.__name__, level="WARNING") as logs:
                    self.update(reinstall=True)
                self.assertEqual(len(logs.output), 1)
                self.assertFalse(self.target.exists())
                (self.root / "launcher").mkdir(exist_ok=True)

    def test_json_recursion_failure_is_logged_without_stopping_update(self):
        loads = json.loads
        def recursive(data, *args, **kwargs):
            if data == self.settings:
                raise RecursionError("inert JSON depth failure")
            return loads(data, *args, **kwargs)
        with mock.patch.object(gr.json, "loads", side_effect=recursive), \
                self.assertLogs(gr.__name__, level="WARNING") as logs:
            self.assertEqual(self.update()["version"], "0.1.7")
        self.assertEqual(len(logs.output), 1)
        self.assertFalse(self.target.exists())

    def test_newer_or_equal_root_settings_stay_untouched(self):
        for stamp in (2_000_000_000, 3_000_000_000):
            with self.subTest(stamp=stamp):
                self.target.write_bytes(b'{"sound":true}')
                os.utime(self.target, ns=(stamp, stamp))
                self.update(reinstall=True)
                self.assertEqual(self.target.read_bytes(), b'{"sound":true}')
                self.old.write_bytes(self.settings)
                os.utime(self.old, ns=(2_000_000_000, 2_000_000_000))

    def test_older_root_settings_are_replaced(self):
        self.target.write_bytes(b'{"sound":true}')
        os.utime(self.target, ns=(1_000_000_000, 1_000_000_000))
        self.update()
        self.assertEqual(self.target.read_bytes(), self.settings)

    def test_links_and_junctions_are_not_read_or_replaced(self):
        original = os.lstat
        for path, mode, attributes in ((self.old, stat.S_IFLNK, 0),
                                       (self.old, stat.S_IFREG, stat.FILE_ATTRIBUTE_REPARSE_POINT),
                                       (self.old, stat.S_IFDIR, 0),
                                       (self.old.parent, stat.S_IFDIR, stat.FILE_ATTRIBUTE_REPARSE_POINT),
                                       (self.root, stat.S_IFDIR, stat.FILE_ATTRIBUTE_REPARSE_POINT),
                                       (self.target, stat.S_IFDIR, 0),
                                       (self.target, stat.S_IFLNK, 0)):
            with self.subTest(path=path.name, mode=mode):
                def linked(name, *args, **kwargs):
                    if Path(name) == path:
                        return SimpleNamespace(st_mode=mode, st_file_attributes=attributes)
                    return original(name, *args, **kwargs)
                with mock.patch.object(gr.os, "lstat", side_effect=linked):
                    self.update(reinstall=True)
                self.assertFalse(self.target.exists())
                self.old.write_bytes(self.settings)

    def test_real_old_settings_symlink_is_not_copied(self):
        other = self.temp / "other-settings.json"
        other.write_bytes(self.settings)
        self.old.unlink()
        try:
            self.old.symlink_to(other)
        except OSError as e:
            self.skipTest(f"symlink creation unavailable: {e.winerror if hasattr(e, 'winerror') else e.errno}")
        self.update()
        self.assertFalse(self.target.exists())
        self.assertEqual(other.read_bytes(), self.settings)

    def test_failed_copy_logs_once_and_does_not_stop_update(self):
        self.target.write_bytes(b'{"sound":true}')
        os.utime(self.target, ns=(1_000_000_000, 1_000_000_000))
        replace = os.replace
        def denied(source, target):
            if Path(target) == self.target:
                raise PermissionError("inert denial")
            return replace(source, target)
        with mock.patch.object(gr.os, "replace", side_effect=denied), \
                self.assertLogs(gr.__name__, level="WARNING") as logs:
            self.assertEqual(self.update()["version"], "0.1.7")
        self.assertEqual(len(logs.output), 1)
        self.assertEqual(self.target.read_bytes(), b'{"sound":true}')
        self.assertEqual(list(self.root.glob(".openrecomp-settings-*")), [])

    def test_rollback_keeps_old_launcher_settings_unchanged(self):
        move = gr._move
        def denied(source, target, timeout=20.0):
            if Path(source).parent.name == "new":
                raise PermissionError("inert exchange denial")
            return move(source, target, timeout)
        with mock.patch.object(gr, "_move", side_effect=denied), self.assertRaises(gr.ReleaseError):
            self.update()
        self.assertEqual(self.old.read_bytes(), self.settings)
        self.assertEqual(self.target.read_bytes(), self.settings)
        self.assertEqual(gr.installed_version("t4", str(self.root)), "0.1.6-beta")

    def test_cancelled_update_never_copies_or_changes_old_settings(self):
        cancel = threading.Event()
        cancel.set()
        with self.assertRaises(gr.ReleaseError) as raised:
            self.update(cancel=cancel)
        self.assertEqual(raised.exception.key, "@setup.cancelled")
        self.assertEqual(self.old.read_bytes(), self.settings)
        self.assertFalse(self.target.exists())

    def test_t5dr_does_not_migrate_t4_launcher_settings(self):
        (self.root / "release.json").write_text('{"version":"0.1.6"}')
        self.update(game="t5dr")
        self.assertFalse(self.target.exists())


if __name__ == "__main__":
    unittest.main()
