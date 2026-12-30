"""Transient download failures use bounded, cancellable retries, with inert responses only."""
import io
from pathlib import Path
import tempfile
import threading
import unittest
from unittest import mock
import urllib.error

from openrecomp import updater as u
import test_updater as fixtures


class Response(io.BytesIO):
    headers = {}


class DownloadRetry(unittest.TestCase):
    def setUp(self):
        self.channel = u.configured_channel()
        self.url = "https://github.com/" + self.channel.repository + "/releases/download/v0.1.10/file"

    def test_5xx_then_success_waits_and_logs_once(self):
        error = urllib.error.HTTPError(self.url, 504, "Gateway timeout", {}, None)
        with mock.patch.object(u, "_open", side_effect=[error, Response(b"complete")]) as opened, \
                mock.patch("openrecomp.manifest.log_line") as saved_log, \
                mock.patch.object(u.time, "sleep") as pause, self.assertLogs(u.__name__, "WARNING") as logs:
            self.assertEqual(u._download(self.url, self.channel, 100), b"complete")
        self.assertEqual(opened.call_count, 2)
        pause.assert_called_once_with(5)
        self.assertEqual(len(logs.output), 1)
        saved_log.assert_called_once_with("Launcher download retry 1/3 in 5 s (HTTPError).")

    def test_timeout_and_reset_have_three_growing_pauses_then_stop(self):
        for error in (TimeoutError("timeout"), ConnectionResetError("reset"),
                      urllib.error.URLError(TimeoutError("timeout"))):
            with self.subTest(error=type(error).__name__), \
                    mock.patch.object(u, "_open", side_effect=error) as opened, \
                    mock.patch.object(u.time, "sleep") as pause, self.assertLogs(u.__name__, "WARNING") as logs:
                with self.assertRaises(type(error)):
                    u._download(self.url, self.channel, 100)
                self.assertEqual(opened.call_count, 4)
                self.assertEqual([call.args[0] for call in pause.call_args_list], [5, 15, 30])
                self.assertEqual(len(logs.output), 3)

    def test_partial_destination_is_restarted_without_duplicate_bytes(self):
        class Broken(Response):
            def read(self, size=-1):
                if self.tell():
                    raise ConnectionResetError("reset after a chunk")
                return super().read(2)

        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "download"
            with mock.patch.object(u, "_open", side_effect=[Broken(b"old"), Response(b"new data")]), \
                    mock.patch.object(u.time, "sleep"), self.assertLogs(u.__name__, "WARNING"):
                self.assertEqual(u._download(self.url, self.channel, 100, destination=path), 8)
            self.assertEqual(path.read_bytes(), b"new data")

    def test_cancel_during_pause_never_opens_again(self):
        cancel = mock.Mock()
        cancel.is_set.return_value = False
        cancel.wait.return_value = True
        with mock.patch.object(u, "_open", side_effect=TimeoutError("timeout")) as opened, \
                self.assertLogs(u.__name__, "WARNING"), self.assertRaises(u.UpdateCancelled):
            u._download(self.url, self.channel, 100, cancel=cancel)
        opened.assert_called_once()
        cancel.wait.assert_called_once_with(5)

    def test_already_cancelled_does_not_connect(self):
        cancel = threading.Event()
        cancel.set()
        with mock.patch.object(u, "_open") as opened, self.assertRaises(u.UpdateCancelled):
            u._download(self.url, self.channel, 100, cancel=cancel)
        opened.assert_not_called()

    def test_cancel_reaches_the_checksum_and_signature_downloads(self):
        release = dict(version="v1.2.3", sums_url="sums", sig_url="sig", zip_url="zip", size=1, digest="0" * 64)
        cancel, seen = threading.Event(), []

        def download(url, channel, limit, destination=None, progress=None, cancel=None):
            seen.append((url, cancel))
            if url == "sig":
                raise u.UpdateCancelled()
            return b""
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(u, "_work_root", return_value=Path(folder) / "work"), \
                mock.patch.object(u, "_check_user_home"), mock.patch.object(u, "_download", side_effect=download), \
                self.assertRaises(u.UpdateCancelled):
            u.stage_update(Path(folder), release, self.channel, cancel=cancel)
        self.assertEqual(seen, [("sums", cancel), ("sig", cancel)])

    def test_4xx_size_policy_and_disk_errors_are_not_retried(self):
        errors = [urllib.error.HTTPError(self.url, code, "refused", {}, None) for code in (400, 403, 404, 429)]
        errors += [u.UpdateError("foreign redirect"), PermissionError("read only destination")]
        for error in errors:
            with self.subTest(error=type(error).__name__), \
                    mock.patch.object(u, "_open", side_effect=error) as opened, \
                    mock.patch.object(u.time, "sleep") as pause, self.assertRaises(type(error)):
                u._download(self.url, self.channel, 100)
            opened.assert_called_once()
            pause.assert_not_called()
        with mock.patch.object(u, "_open", return_value=Response(b"too large")) as opened, \
                mock.patch.object(u.time, "sleep") as pause, self.assertRaises(u.UpdateError):
            u._download(self.url, self.channel, 1)
        opened.assert_called_once()
        pause.assert_not_called()


class ApplyRetry(unittest.TestCase):
    setUp = fixtures.UpdaterTests.setUp
    staged = fixtures.UpdaterTests.staged
    transaction = fixtures.UpdaterTests.transaction

    def confirmed(self, root, marker=None):
        import json
        if marker:
            Path(marker["path"]).write_text(json.dumps(dict(token=marker["token"])))
        return mock.Mock()

    def test_short_process_inspection_race_recovers_in_the_same_attempt(self):
        path, _ = self.transaction()
        processes = mock.Mock(side_effect=[OSError("process exited during inspection"), [], []])
        with mock.patch.object(u, "configured_channel", return_value=self.channel):
            self.assertTrue(u.apply_plan(path, wait=1, alive=lambda pid: False, processes=processes,
                                         restart=self.confirmed, sleep=mock.Mock()))
        self.assertEqual(u.local_version(self.root), "v1.2.3")
        self.assertFalse((path.parent.parent / "apply.lock").exists())

    def test_process_that_appears_during_verification_is_waited_for(self):
        path, _ = self.transaction()
        processes = mock.Mock(side_effect=[[], [12345], []])
        with mock.patch.object(u, "configured_channel", return_value=self.channel):
            self.assertTrue(u.apply_plan(path, wait=1, alive=lambda pid: False, processes=processes,
                                         restart=self.confirmed, sleep=mock.Mock()))
        self.assertEqual(u.local_version(self.root), "v1.2.3")

    def test_windows_sharing_violation_retries_without_restarting_old_launcher(self):
        path, _ = self.transaction()
        calls, pauses = [], []
        error = PermissionError("temporary sharing violation")
        error.winerror = 32

        def move(source, target):
            calls.append(source.name)
            if len(calls) == 1:
                raise error
            u.os.replace(source, target)

        restart = mock.Mock(side_effect=self.confirmed)
        with mock.patch.object(u, "configured_channel", return_value=self.channel):
            self.assertTrue(u.apply_plan(path, wait=1, alive=lambda pid: False, processes=lambda root: [],
                                         restart=restart, move=move, sleep=pauses.append))
        self.assertEqual(calls[:2], ["run.cmd", "run.cmd"])         # nothing left its place before the retry
        self.assertTrue(pauses)
        self.assertEqual(restart.call_count, 1)
        self.assertEqual((self.root / "settings.json").read_text(), "player settings")

    def test_persistent_windows_lock_stops_after_five_pauses_and_keeps_settings(self):
        path, _ = self.transaction()
        error = PermissionError("persistent sharing violation")
        error.winerror = 32
        move, pause = mock.Mock(side_effect=error), mock.Mock()
        with mock.patch.object(u, "configured_channel", return_value=self.channel), self.assertRaises(u.UpdateError):
            u.apply_plan(path, wait=1, alive=lambda pid: False, processes=lambda root: [],
                         restart=self.confirmed, move=move, sleep=pause)
        self.assertEqual(move.call_count, 6)
        self.assertEqual([call.args[0] for call in pause.call_args_list], [0.25, 0.5, 1.0, 2.0, 4.0])
        self.assertEqual(u.local_version(self.root), "v1.0.0")
        self.assertEqual((self.root / "settings.json").read_text(), "player settings")
        self.assertFalse((path.parent.parent / "apply.lock").exists())


class ProcessScan(unittest.TestCase):
    def test_a_process_without_an_image_path_is_skipped_whether_it_exited_or_lives(self):
        """0.1.11: Windows gives no image path for some of its own live processes ("Registry", "Memory Compression",
        "Secure System") that an administrator's launcher can open. The helper gave up on them ("unchanged") and
        every update of such a player failed. None of them runs a file of the launcher's folder: skipped."""
        for code in (0, 259):
            with self.subTest(exit_code=code):
                kernel, psapi = mock.Mock(), mock.Mock()
                def enumerate_processes(pids, capacity, size):
                    pids[0] = 321
                    u.ctypes.cast(size, u.ctypes.POINTER(u.ctypes.c_ulong))[0] = u.ctypes.sizeof(u.ctypes.c_ulong)
                    return 1
                def exit_code(handle, output):                      # 259 = still running
                    u.ctypes.cast(output, u.ctypes.POINTER(u.ctypes.c_ulong))[0] = code
                    return 1
                psapi.EnumProcesses.side_effect = enumerate_processes
                kernel.OpenProcess.return_value = 900
                kernel.QueryFullProcessImageNameW.return_value = 0
                kernel.GetExitCodeProcess.side_effect = exit_code
                with mock.patch.object(u.os, "name", "nt"), \
                        mock.patch.object(u.ctypes, "WinDLL", side_effect=lambda name, **kw: psapi if name == "psapi" else kernel,
                                          create=True):
                    self.assertEqual(u._install_processes(Path.cwd()), [])
                kernel.CloseHandle.assert_called_once_with(900)

    def test_a_program_of_the_folder_is_still_found_beside_a_process_without_an_image_path(self):
        root = Path.cwd()
        images = {321: None, 322: str(root / "runtime" / "pythonw.exe"), 323: str(root.parent / "elsewhere" / "tool.exe")}
        kernel, psapi = mock.Mock(), mock.Mock()

        def enumerate_processes(pids, capacity, size):
            for index, pid in enumerate(images):
                pids[index] = pid
            u.ctypes.cast(size, u.ctypes.POINTER(u.ctypes.c_ulong))[0] = len(images) * u.ctypes.sizeof(u.ctypes.c_ulong)
            return 1

        def image(handle, flags, buffer, count):
            if images[handle] is None:
                return 0
            buffer.value = images[handle]
            return 1
        psapi.EnumProcesses.side_effect = enumerate_processes
        kernel.OpenProcess.side_effect = lambda access, inherit, pid: pid
        kernel.QueryFullProcessImageNameW.side_effect = image
        with mock.patch.object(u.os, "name", "nt"), \
                mock.patch.object(u.ctypes, "WinDLL", side_effect=lambda name, **kw: psapi if name == "psapi" else kernel,
                                  create=True):
            self.assertEqual(u._install_processes(root), [322])
            self.assertEqual(u.running_programs(root), [322])
        self.assertEqual(kernel.CloseHandle.call_count, 6)                  # every handle is closed, both scans


if __name__ == "__main__":
    unittest.main()
