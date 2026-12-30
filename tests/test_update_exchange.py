"""0.1.11: a launcher is there to start at (almost) every moment of its update, a second start during the update steps
aside, and a new launcher the player closes early counts as started. Fake programs in a temp folder, no network."""
import json
import os
from pathlib import Path
import subprocess
import sys
import shutil
import time
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from openrecomp import i18n
from openrecomp import updater as u
from tests import test_interrupted_states as base

ROOT = Path(__file__).resolve().parent.parent


class Cut(BaseException):
    """The PC goes off: nothing of the helper runs any more."""


class Fixture(base.SelfUpdateHelperKilled):
    def program(self, folder, version):
        super().program(folder, version)
        for item in ("docs/a.md", "games/a.json", "LICENSE", "README.md", "requirements.txt"):
            (folder / item).parent.mkdir(exist_ok=True)
            (folder / item).write_text("fixture " + version, encoding="utf-8")

    def missing(self):
        return [item for item in u.PROGRAM_ITEMS if not (self.root / item).exists()]

    def versions(self):
        return {(self.root / item).read_text(encoding="utf-8") for item in u.REQUIRED_ITEMS[:-1]}

    def run_helper(self, plan, move=os.replace, confirm=True, sleep=lambda s: None):
        def restart(root, marker=None):
            if marker and confirm:
                Path(marker["path"]).write_text(json.dumps(dict(token=marker["token"])), encoding="utf-8")
            return mock.Mock(poll=lambda: None if confirm else 1)
        return u.apply_plan(plan, wait=5, alive=lambda pid: False, processes=lambda root: [], restart=restart, move=move, sleep=sleep)


for _name in [n for n in dir(Fixture) if n.startswith("test_")]:
    setattr(Fixture, _name, None)           # its tests run in their own module


class TheExchange(Fixture):
    def test_the_program_is_never_missing_more_than_the_one_item_on_its_way(self):
        seen = []

        def move(source, target):
            os.replace(source, target)
            seen.append(self.missing())
        for confirm in (True, False):                       # the way there, and there and back
            seen.clear()
            plan = self.plan(("aa" if confirm else "bb") * 12, "v1.2.3" if confirm else "v1.2.4")
            if confirm:
                self.run_helper(plan, move)
            else:
                with self.assertRaises(u.UpdateError):
                    self.run_helper(plan, move, confirm=False)
            self.assertEqual([m for m in seen if len(m) > 1], [])
            self.assertEqual(sum("portable" in m for m in seen), 1 if confirm else 2)      # one move long, each way
            self.assertEqual(u.local_version(self.root), "v1.2.3")

    def test_portable_goes_after_everything_that_can_be_busy_and_the_version_file_last(self):
        order = []

        def move(source, target):
            if Path(target).parent == self.root:
                order.append(Path(target).name)
            os.replace(source, target)
        self.run_helper(self.plan("aa" * 12, "v1.2.3"), move)
        self.assertEqual(order[-2:], ["portable", "release.json"])
        self.assertEqual(set(order), set(u.PROGRAM_ITEMS))
        self.assertEqual(set(u.SWAP_ORDER), set(u.PROGRAM_ITEMS))
        self.assertEqual((u.BACK_ORDER[0], u.BACK_ORDER[-1]), ("release.json", "portable"))

    def test_nothing_is_missing_while_the_helper_waits_for_a_busy_file(self):
        """The checker's case: a file held open made the helper wait ~2 s with `portable` already gone."""
        for name, number in zip(u.PROGRAM_ITEMS, range(10, 30)):
            for side in ("old", "new"):
                with self.subTest(item=name, side=side):
                    version, plan = u.local_version(self.root), self.plan(f"{number}{'ab' if side == 'old' else 'cd'}" * 6, "v9.0.0")
                    waits, busy = [], (self.root if side == "old" else plan.parent / "new") / name

                    def move(source, target):
                        if Path(source) == busy:
                            error = PermissionError(13, "fake: in use")
                            error.winerror = 32
                            raise error
                        os.replace(source, target)
                    with self.assertRaises(u.UpdateError):
                        self.run_helper(plan, move, sleep=lambda s: waits.append(self.missing()))
                    self.assertGreaterEqual(len(waits), 3)
                    self.assertEqual([m for m in waits if m], [])
                    self.assertEqual((self.missing(), u.local_version(self.root), len(self.versions())), ([], version, 1))
                    self.assertEqual(u.update_result(self.root)["status"], "rolled_back")

    def test_power_cut_at_every_move_is_repaired_by_the_next_update(self):
        """After any cut the version file still names the old version (so the update is offered again) until all new
        files are in; the next helper puts the old ones back first."""
        moves = 2 * len(u.PROGRAM_ITEMS)
        for cut in range(1, moves + 1):
            with self.subTest(cut=cut):
                for left in (self.root, u._work_root(self.root)):
                    shutil.rmtree(left, ignore_errors=True)
                self.program(self.root, "v1.0.0")
                done = []

                def move(source, target):
                    if len(done) == cut:
                        raise Cut()
                    os.replace(source, target)
                    done.append(target)
                first = self.plan("aa" * 12, "v1.2.3")
                if cut < moves:
                    with self.assertRaises(Cut):
                        self.run_helper(first, move)
                    self.assertLessEqual(len(self.missing()), 1)
                    self.assertNotEqual(u.local_version(self.root), "v1.2.3")
                else:
                    with mock.patch.object(u, "_write_result", side_effect=Cut()), self.assertRaises(Cut):
                        self.run_helper(first, move)
                lock = self.lock
                self.assertTrue(lock.is_dir())
                (lock / u.LOCK_OWNER).write_text(json.dumps(dict(pid=2 ** 31 - 5, started=1)), encoding="utf-8")   # it is dead
                self.assertIsNone(u.installing(self.root))                          # the player can start what is there
                self.assertTrue(self.run_helper(self.plan("bb" * 12, "v1.2.4")))
                self.assertEqual((self.missing(), self.versions(), u.local_version(self.root)), ([], {"fixture v1.2.4"}, "v1.2.4"))
                self.assertFalse(lock.exists())


class StartedAgain(Fixture):
    def lock_of(self, pid, **more):
        self.lock.mkdir(parents=True, exist_ok=True)
        owner = dict(dict(pid=pid, started=u.pid_started(pid), transaction="aa" * 12), **more)
        (self.lock / u.LOCK_OWNER).write_text(json.dumps(owner), encoding="utf-8")

    def test_only_a_living_helper_at_work_stops_a_start(self):
        plan = self.plan("aa" * 12, "v1.2.3")
        self.assertIsNone(u.installing(self.root))
        helper = self.child("hang()\n")
        self.lock_of(helper.real_pid)
        self.assertEqual(u.installing(self.root), plan.parent)
        for name in (u.CONFIRM_ENV, u.RESTART_ENV):                     # started by the helper itself
            with mock.patch.dict(os.environ, {name: "1"}):
                self.assertIsNone(u.installing(self.root))
        for done in ("confirmed.json", "result.json"):                  # the helper is done, only tidying up
            (plan.parent / done).write_text("{}", encoding="utf-8")
            self.assertIsNone(u.installing(self.root))
            (plan.parent / done).unlink()
        self.assertIsNone(u.installing(self.root, now=time.time() + u.STALE_LOCK_AFTER + 1))
        self.lock_of(helper.real_pid, started=1)                        # the pid belongs to another program now
        self.assertIsNone(u.installing(self.root))
        self.lock_of(os.getpid())
        self.assertIsNone(u.installing(self.root))
        for text in ("", "{}", "[]", '{"pid": "x"}'):                   # no usable record: never in the way
            (self.lock / u.LOCK_OWNER).write_text(text, encoding="utf-8")
            self.assertIsNone(u.installing(self.root))
        self.lock_of(helper.real_pid)
        self.kill(helper)
        self.assertIsNone(u.installing(self.root))
        self.assertTrue(u.release_stale_lock(self.root))                # cleaned up as before

    def test_the_sentence_is_shown_from_the_update_folder_and_the_start_ends(self):
        plan = self.plan("aa" * 12, "v1.2.3")
        spawn = mock.Mock()
        self.assertFalse(u.hold_start(self.root, spawn))
        spawn.assert_not_called()
        helper = self.child("hang()\n")
        self.lock_of(helper.real_pid)
        self.assertTrue(u.hold_start(self.root, spawn))
        command, how = spawn.call_args.args[0], spawn.call_args.kwargs
        self.assertEqual(Path(command[0]), plan.parent / "runner" / "portable" / "pythonw.exe")
        self.assertEqual(command[-3:-1], ["--notice", str(plan.parent)])
        self.assertIn(command[-1], [i18n.text(code, "updates.being_installed") for code in i18n.LANGUAGES])
        self.assertEqual(Path(how["cwd"]), plan.parent / "runner")
        self.assertTrue(u.hold_start(self.root, mock.Mock(side_effect=OSError("fake"))))    # no sentence, but out of the way
        self.kill(helper)

    def test_the_real_start_ends_at_once_without_loading_qt(self):
        package = self.root / "openrecomp"
        shutil.rmtree(package)
        shutil.copytree(ROOT / "openrecomp", package, ignore=shutil.ignore_patterns("ui", "__pycache__", "adapters"))
        (package / "app.py").write_text("raise SystemExit(77)    # the launcher itself\n", encoding="utf-8")
        self.plan("aa" * 12, "v1.2.3")
        env = dict(os.environ, OPENRECOMP_TESTING="1")

        def start():
            return subprocess.run([sys.executable, "-B", "-m", "openrecomp"], cwd=self.root, env=env, timeout=60,
                                  capture_output=True)
        self.assertEqual(start().returncode, 77)
        helper = self.child("hang()\n")
        self.lock_of(helper.real_pid)
        done = start()
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.kill(helper)
        self.assertEqual(start().returncode, 77)

    def test_every_launcher_the_helper_starts_may_start(self):
        for marker in (None, dict(path="x", token="y")):
            with mock.patch.object(u.subprocess, "Popen") as popen:
                u._restart(self.root, marker)
            self.assertEqual(popen.call_args.kwargs["env"][u.RESTART_ENV], "1")

    def test_the_sentence_goes_when_the_launcher_is_about_to_open(self):
        transaction = self.plan("aa" * 12, "v1.2.3").parent
        self.lock.mkdir()
        self.assertFalse(u._notice_over(transaction, u.NOTICE_SHOWN + 1))
        self.assertTrue(u._notice_over(transaction, u.NOTICE_MAX))
        (transaction / "new" / "release.json").unlink()                     # the last file is in its place
        self.assertFalse(u._notice_over(transaction, 1))                    # long enough to read it
        self.assertTrue(u._notice_over(transaction, u.NOTICE_SHOWN))

    def test_the_sentence_in_every_language(self):
        texts = {code: i18n._catalog(code).get("updates.being_installed", "") for code in i18n.LANGUAGES}
        self.assertEqual(len(set(texts.values())), len(i18n.LANGUAGES))
        for code, text in texts.items():
            self.assertTrue(10 < len(text) < 120, code)


class ClosedEarly(Fixture):
    def run_close(self, shown=True, env=True):
        """The start of a new launcher, closed by the player at once; True when the update was confirmed."""
        from PySide6.QtCore import QObject, Signal
        from PySide6.QtGui import QGuiApplication, QWindow
        from openrecomp import app
        running = QGuiApplication.instance() or QGuiApplication([])

        class App(QObject):
            aboutToQuit = Signal()
        fake, window = App(), QWindow()
        backend = mock.Mock(window=None)
        backend.updates.root = self.root
        marker = self.plan("aa" * 12, "v1.2.3").parent / "confirmed.json"
        values = {u.CONFIRM_ENV: json.dumps(dict(path=str(marker), token="a" * 64))} if env else {}
        with mock.patch.dict(os.environ, values):
            app.confirm_on_close(fake, backend)
            backend.window = window
            if shown:
                window.show()
            end = time.monotonic() + (5 if shown else 0.5)
            while time.monotonic() < end and not (shown and window.isExposed()):
                running.processEvents()
                time.sleep(0.01)
            end = time.monotonic() + 0.3
            while time.monotonic() < end:
                running.processEvents()
                time.sleep(0.01)
            self.assertFalse(marker.exists())               # a crash now leaves no word: the old version comes back
            window.close()
            fake.aboutToQuit.emit()
        return marker.exists()

    def test_a_normal_close_after_the_window_was_shown_counts_as_started(self):
        self.assertTrue(self.run_close())

    def test_a_start_that_never_showed_its_window_does_not(self):
        self.assertFalse(self.run_close(shown=False))

    def test_a_normal_start_has_nothing_to_confirm(self):
        self.assertFalse(self.run_close(env=False))

    def test_the_helper_takes_the_word_of_a_launcher_that_is_gone_a_moment_later(self):
        def restart(root, marker=None):
            def poll():                             # it closes between the helper's two looks
                Path(marker["path"]).write_text(json.dumps(dict(token=marker["token"])), encoding="utf-8")
                return 0
            return mock.Mock(poll=poll)
        self.assertTrue(u.apply_plan(self.plan("aa" * 12, "v1.2.3"), wait=5, alive=lambda pid: False,
                                     processes=lambda root: [], restart=restart))
        self.assertEqual(u.local_version(self.root), "v1.2.3")


if __name__ == "__main__":
    unittest.main()
