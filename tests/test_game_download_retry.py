"""Transient game-release transport failures retry without relaxing verification."""
import hashlib
import io
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
from unittest import mock

from openrecomp import game_releases as gr, manifest as mf


class Reply(io.BytesIO):
    def __init__(self, data):
        super().__init__(data)
        self.headers = {"Content-Length": str(len(data))}


class GameDownloadRetry(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.destination = str(self.folder / "download")
        self.source = gr.SOURCES["t4"]
        self.payload = b"inert transport fixture"
        self.sleep = self.enterContext(mock.patch.object(gr.time, "sleep"))

    def download(self, opener, **kwargs):
        return gr.download(self.source, "unused-by-fake-opener", self.destination,
                           limit=1024, opener=opener, **kwargs)

    def test_server_error_then_success_retries_once_and_logs_no_private_url(self):
        opener = mock.Mock(side_effect=[urllib.error.HTTPError(
            "https://private.invalid/token", 504, "private server text", {}, None), Reply(self.payload)])
        with mock.patch.object(mf, "log_line") as saved_log, \
                self.assertLogs("openrecomp.game_releases", level="WARNING") as lines:
            result = self.download(opener, expect=len(self.payload))
        self.assertEqual(result, hashlib.sha256(self.payload).hexdigest())
        self.assertEqual(Path(self.destination).read_bytes(), self.payload)
        self.assertFalse(Path(self.destination + ".part").exists())
        self.assertEqual(opener.call_count, 2)
        self.sleep.assert_called_once_with(5)
        self.assertEqual(len(lines.output), 1)
        self.assertNotIn("private", lines.output[0])
        saved_log.assert_called_once()
        self.assertEqual(saved_log.call_args.args, ("Game download retry 1/3 in 5 s (HTTPError).",))

    def test_repeated_transient_errors_stop_after_three_growing_pauses(self):
        opener = mock.Mock(side_effect=TimeoutError("not copied into retry log"))
        with self.assertLogs("openrecomp.game_releases", level="WARNING") as lines:
            with self.assertRaises(gr.ReleaseError) as raised:
                self.download(opener)
        self.assertEqual(raised.exception.key, "@setup.err_network")
        self.assertEqual(opener.call_count, 4)
        self.assertEqual(self.sleep.call_args_list, [mock.call(5), mock.call(15), mock.call(30)])
        self.assertEqual(len(lines.output), 3)
        self.assertFalse(Path(self.destination + ".part").exists())

    def test_connection_reset_mid_read_restarts_from_zero(self):
        first = Reply(b"incomplete")
        first.read = mock.Mock(side_effect=[b"partial", ConnectionResetError("reset")])
        opener = mock.Mock(side_effect=[first, Reply(self.payload)])
        self.download(opener, expect=len(self.payload))
        self.assertEqual(Path(self.destination).read_bytes(), self.payload)
        self.assertEqual(opener.call_count, 2)
        self.assertTrue(first.closed)

    def test_wrapped_timeout_retries(self):
        opener = mock.Mock(side_effect=[urllib.error.URLError(TimeoutError()), Reply(self.payload)])
        self.download(opener)
        self.assertEqual(opener.call_count, 2)
        self.sleep.assert_called_once_with(5)

    def test_client_error_refused_url_and_disk_error_never_retry(self):
        for error in (urllib.error.HTTPError("unused", 404, "missing", {}, None),
                      gr.ReleaseError("@setup.err_foreign"), PermissionError("read-only")):
            with self.subTest(kind=type(error).__name__):
                self.sleep.reset_mock()
                opener = mock.Mock(side_effect=error)
                with self.assertRaises(gr.ReleaseError):
                    self.download(opener)
                self.assertEqual(opener.call_count, 1)
                self.sleep.assert_not_called()

    def test_size_mismatch_and_size_limit_never_retry(self):
        for limit, expect in ((1024, len(self.payload) + 1), (1, None)):
            with self.subTest(limit=limit, expect=expect):
                opener = mock.Mock(return_value=Reply(self.payload))
                with self.assertRaises(gr.ReleaseError):
                    gr.download(self.source, "unused", self.destination, limit=limit,
                                expect=expect, opener=opener)
                self.assertEqual(opener.call_count, 1)
                self.sleep.assert_not_called()
                self.assertFalse(Path(self.destination + ".part").exists())

    def test_cancel_during_pause_stops_without_another_request(self):
        cancel = mock.Mock(spec=threading.Event)
        cancel.is_set.return_value = False
        cancel.wait.return_value = True
        opener = mock.Mock(side_effect=TimeoutError())
        with self.assertRaises(gr.ReleaseError) as raised:
            self.download(opener, cancel=cancel)
        self.assertEqual(raised.exception.key, "@setup.cancelled")
        self.assertEqual(opener.call_count, 1)
        cancel.wait.assert_called_once_with(5)
        self.sleep.assert_not_called()

    def test_already_cancelled_never_opens_connection(self):
        cancel = threading.Event()
        cancel.set()
        opener = mock.Mock(return_value=Reply(self.payload))
        with self.assertRaises(gr.ReleaseError) as raised:
            self.download(opener, cancel=cancel)
        self.assertEqual(raised.exception.key, "@setup.cancelled")
        opener.assert_not_called()


if __name__ == "__main__":
    unittest.main()
