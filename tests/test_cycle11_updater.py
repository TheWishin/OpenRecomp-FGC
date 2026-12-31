"""Release inventory and completed recovery remain compatible with updates."""
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
import zipfile

from openrecomp import updater as u
from tools import package_release as package


CHANNEL = u.Channel("example/OpenRecomp", "12345", "audit-channel", ("01" * 32,))


class PackageInventoryTests(unittest.TestCase):
    def test_updater_accepts_every_packaged_source_file(self):
        raw = io.BytesIO()
        with zipfile.ZipFile(raw, "w") as archive:
            for name in sorted(package.SOURCE_FILES):
                archive.writestr(u.ARCHIVE_TOP + "/" + name, b"inert audit fixture")
        raw.seek(0)
        with zipfile.ZipFile(raw) as archive:
            members = u._archive_members(archive, "v1.2.3")
        self.assertEqual({"/".join(parts) for _info, parts in members}, package.SOURCE_FILES)


class RestartFailureTests(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(tempfile.TemporaryDirectory(dir=Path(__file__).parent))
        self.root = Path(temp) / "install"
        self.staged = u._work_root(self.root) / "transaction" / "new"
        self.staged.mkdir(parents=True)
        for root, version in ((self.root, "v1.0.0"), (self.staged, "v1.2.3")):
            for item in u.REQUIRED_ITEMS:
                path = root / item
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("inert audit fixture", encoding="utf-8")
            (root / "release.json").write_text(json.dumps(dict(
                project=u.PROJECT, channel=CHANNEL.name, version=version)), encoding="utf-8")
        self.plan = self.staged.parent / "plan.json"
        self.plan.write_text(json.dumps(dict(root=str(self.root), staged=str(self.staged),
            version="v1.2.3", channel=CHANNEL.name, pid=123, token="a" * 64)), encoding="utf-8")
        self.enterContext(mock.patch.object(u, "configured_channel", return_value=CHANNEL))
        self.enterContext(mock.patch.object(u, "_verify_staged"))
        self.enterContext(mock.patch.dict(os.environ, OPENRECOMP_HOME=str(Path(temp) / "player-data")))

    def assert_recovery(self, status):
        self.assertEqual(u.local_version(self.root), "v1.0.0")
        for item in u.REQUIRED_ITEMS:
            self.assertTrue((self.root / item).is_file())
        self.assertFalse((u._work_root(self.root) / "apply.lock").exists())
        self.assertEqual(u.update_result(self.root)["status"], status)

    def test_preflight_restart_failure_releases_unchanged_installation(self):
        restart = mock.Mock(side_effect=OSError("inert restart denial"))
        move = mock.Mock()
        with self.assertRaises(u.UpdateError) as error:
            u.apply_plan(self.plan, wait=0, alive=lambda _pid: False,
                         processes=mock.Mock(side_effect=OSError("inert inspection failure")),
                         restart=restart, move=move)
        self.assertTrue(error.exception.safe_to_unlock)
        restart.assert_called_once_with(self.root)
        move.assert_not_called()
        self.assert_recovery("unchanged")

    def test_restart_failure_after_complete_rollback_releases_installation(self):
        restart = mock.Mock(side_effect=OSError("inert restart denial"))
        with self.assertRaises(u.UpdateError) as error:
            u.apply_plan(self.plan, wait=0, alive=lambda _pid: False,
                         processes=lambda _root: [], restart=restart)
        self.assertTrue(error.exception.safe_to_unlock)
        self.assertEqual(restart.call_count, 2)
        self.assertIn("path", restart.call_args_list[0].args[1])
        self.assertEqual(restart.call_args_list[1], mock.call(self.root))
        self.assert_recovery("rolled_back")

    def deny_result_writes(self):
        original = Path.write_text
        def write(path, *args, **kwargs):
            if path.name == "result.json":
                raise OSError("inert result write denial")
            return original(path, *args, **kwargs)
        self.enterContext(mock.patch.object(Path, "write_text", autospec=True, side_effect=write))

    def test_result_write_failure_still_restarts_unchanged_installation(self):
        self.deny_result_writes()
        restart, move = mock.Mock(), mock.Mock()
        with self.assertRaises(u.UpdateError) as error:
            u.apply_plan(self.plan, wait=0, alive=lambda _pid: False,
                         processes=mock.Mock(side_effect=OSError("inert inspection failure")),
                         restart=restart, move=move)
        self.assertTrue(error.exception.safe_to_unlock)
        restart.assert_called_once_with(self.root)
        move.assert_not_called()
        self.assertEqual(u.local_version(self.root), "v1.0.0")
        self.assertFalse((u._work_root(self.root) / "apply.lock").exists())
        self.assertIsNone(u.update_result(self.root))

    def test_result_write_failure_still_restarts_completed_rollback(self):
        self.deny_result_writes()
        restart = mock.Mock(side_effect=OSError("inert restart denial"))
        with self.assertRaises(u.UpdateError) as error:
            u.apply_plan(self.plan, wait=0, alive=lambda _pid: False,
                         processes=lambda _root: [], restart=restart)
        self.assertTrue(error.exception.safe_to_unlock)
        self.assertEqual(restart.call_count, 2)
        self.assertEqual(restart.call_args_list[1], mock.call(self.root))
        self.assertEqual(u.local_version(self.root), "v1.0.0")
        for item in u.REQUIRED_ITEMS:
            self.assertTrue((self.root / item).is_file())
        self.assertFalse((u._work_root(self.root) / "apply.lock").exists())
        self.assertIsNone(u.update_result(self.root))

    def test_result_write_failure_keeps_healthy_confirmed_update(self):
        self.deny_result_writes()
        proc = mock.Mock()
        def restart(root, marker=None):
            Path(marker["path"]).write_text(json.dumps(dict(token=marker["token"])), encoding="utf-8")
            return proc
        restart_call = mock.Mock(side_effect=restart)
        self.assertTrue(u.apply_plan(self.plan, wait=1, alive=lambda _pid: False,
                                     processes=lambda _root: [], restart=restart_call))
        restart_call.assert_called_once()
        proc.terminate.assert_not_called()
        self.assertEqual(u.local_version(self.root), "v1.2.3")
        self.assertFalse((u._work_root(self.root) / "apply.lock").exists())
        self.assertIsNone(u.update_result(self.root))

    def test_result_write_failure_keeps_lock_for_incomplete_recovery(self):
        self.deny_result_writes()
        def move(source, target):
            if source.parent.name == "backup":
                raise OSError("inert restoration denial")
            os.replace(source, target)
        restart = mock.Mock(side_effect=OSError("inert restart denial"))
        with self.assertRaises(u.UpdateError) as error:
            u.apply_plan(self.plan, wait=0, alive=lambda _pid: False,
                         processes=lambda _root: [], restart=restart, move=move)
        self.assertFalse(error.exception.safe_to_unlock)
        self.assertTrue((u._work_root(self.root) / "apply.lock").is_dir())
        self.assertEqual(u.local_version(self.staged.parent / "backup"), "v1.0.0")
        restart.assert_called_once()
        self.assertIsNone(u.update_result(self.root))


class OwnDriveTests(RestartFailureTests):
    """Linux: Steam's runtime can show the launcher's folder as a drive of its own. Nothing moves from there to the
    folder beside it (Windows error 17), so the update is staged inside the launcher's folder. Every case of
    RestartFailureTests runs here once more with that folder."""

    def setUp(self):
        real, self.wine, self.apart = os.rename, True, True

        def rename(source, target):
            if self.apart and Path(source).parent != Path(target).parent:
                raise OSError(18, "Not same device", str(source), 17)
            return real(source, target)
        self.enterContext(mock.patch.dict(u._apart, clear=True))
        self.enterContext(mock.patch.object(u, "_under_wine", side_effect=lambda: self.wine))
        self.enterContext(mock.patch.object(u.os, "rename", rename))
        super().setUp()
        # The fixture staged beside a folder that did not exist yet: now it does, and the answer is the one inside it.
        u._apart.clear()
        os.replace(self.staged.parent.parent, u._work_root(self.root))
        self.staged = u._work_root(self.root) / "transaction" / "new"
        self.plan = self.staged.parent / "plan.json"
        self.plan.write_text(json.dumps(dict(json.loads(self.plan.read_text(encoding="utf-8")), staged=str(self.staged))), encoding="utf-8")

    def test_an_update_is_staged_and_exchanged_inside_the_launcher_folder(self):
        self.assertEqual(u._work_root(self.root), self.root / ".update")
        moved = []

        def move(source, target):
            moved.append((source, target))
            self.assertIn(self.root, Path(target).parents, "nothing leaves the launcher's folder")
            os.replace(source, target)

        def restart(root, marker=None):
            with mock.patch.dict(os.environ, {u.CONFIRM_ENV: json.dumps(marker)}):
                self.assertTrue(u.confirm_startup(root))
            return mock.Mock(poll=mock.Mock(return_value=None))
        with mock.patch.object(u, "follow_setup"):
            self.assertTrue(u.apply_plan(self.plan, alive=lambda pid: False, processes=lambda root: [],
                                         restart=restart, move=move, sleep=lambda s: None))
        self.assertTrue(moved)
        self.assertEqual(u.local_version(self.root), "v1.2.3")
        self.assertEqual(u.update_result(self.root)["status"], "updated")

    def test_the_folder_beside_is_used_where_files_can_be_moved_there(self):
        beside = self.root.with_name("install.update")
        self.apart = False
        u._apart.clear()
        self.assertEqual(u._work_root(self.root), beside)
        self.apart = True
        self.assertEqual(u._work_root(self.root), beside, "one answer for the whole run")
        self.assertEqual([p.name for p in self.root.parent.iterdir()], ["install"], "the trial leaves nothing")
        self.assertFalse([p for p in self.root.iterdir() if p.name.startswith(".update-")])

    def test_windows_never_tries(self):
        u._apart.clear()
        self.wine = False
        with mock.patch.object(Path, "touch", side_effect=AssertionError("tried")):
            self.assertEqual(u._work_root(self.root), self.root.with_name("install.update"))



if __name__ == "__main__":
    unittest.main()
