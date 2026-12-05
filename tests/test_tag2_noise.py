"""TAG2 says each thing once (0.1.9, CD2): the causes of repeated warnings are gone.

1. The no-audio question is asked once per launcher session; again only after a start saw an audio output.
2. "This TAG2 version is not known ..." is said in one place: the tile status, not also as the Online section's
   first row.
3. Texts shown while a game's file or folder is added come from that game's adapter (adding_text / checking_text);
   only the Tekken 4 adapter names Tekken 4.
4. Core.close() leaves nothing behind: host waited for (or ended and waited for), readers joined, every pipe closed.
5. The Build page's link mechanism is gone; a missing TAG2 tile (test switch) says the adapter's missing_hint and
   confirm opens the folder picker.

No process of TAG2, no network: a Core that records requests, fake host processes, or a plain Python child.
"""
import gc
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import warnings
import weakref
from pathlib import Path
from unittest import mock

from openrecomp import i18n, manifest as mf
from openrecomp.adapters import base, tag2_core
from openrecomp.adapters.base import Adapter, Missing
from openrecomp.adapters.t4 import T4
from openrecomp.adapters.tag2 import Tag2
from openrecomp.adapters.tag2_core import Call, Core, CoreError
from openrecomp.nav import Game, Nav
from test_nav import Fake, manifest

WINDOWS = os.name == "nt" and os.path.isfile(tag2_core.powershell())
T4_TEXTS = ("@t4.installing", "@iso.checking")


def en(key):
    """nav.view() is already in the player's language."""
    return i18n.localize(key, "en")


class RecordingCore:
    def __init__(self, problem=""):
        self.why = problem
        self.requests = []
        self.calls = []
        self.on_event = None

    def problem(self):
        return self.why

    def request(self, op, **fields):
        self.requests.append((op, fields))
        call = Call(op)
        self.calls.append(call)
        return call

    def call(self, op, timeout=30, **fields):
        raise CoreError("error", "not here")

    def close(self):
        pass


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        patcher = mock.patch.dict(os.environ, {"OPENRECOMP_HOME": str(self.base / "home"),
                                               "USERPROFILE": str(self.base / "profile"),
                                               "OPENRECOMP_TAG2_ONLINE": "1", "OPENRECOMP_TAG2_SHELF": "0"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.m = next(m for m in mf.load_all()[0] if m["id"] == "tag2")
        self.core = RecordingCore()

    def found(self):
        root = self.base / "profile" / "Downloads" / "TAG2-PC"
        (root / "local").mkdir(parents=True)
        (root / "Tag2Launcher.exe").write_bytes(b"x")
        a = Tag2(dict(self.m, adapter="tag2"), {}, core=self.core, popen=mock.Mock())
        a.build_tools = lambda: True
        self.assertTrue(a.found())
        return a

    def missing(self, config=None):
        a = Tag2(dict(self.m, adapter="tag2"), config if config is not None else {"tag2": {"show": True}},
                 core=self.core, popen=mock.Mock())
        self.assertFalse(a.found())
        return a

    def nav(self, a):
        game = Game(self.m, a)
        return Nav([game], language="en"), game

    def finish(self):
        self.core.calls[-1].finish(error=CoreError("error", "x"))


# ---------------------------------------------------------------- 1. the no-audio question
class NoAudioQuestion(Case):
    def setUp(self):
        super().setUp()
        self.a = self.found()
        self.a.audio_output = lambda: False
        self.nav_, self.game = self.nav(self.a)

    def start_anyway(self):
        self.nav_.start_game(self.game)
        self.assertEqual((self.nav_.overlay, self.nav_.confirm_kind), ("dialog", "start_warning"))
        self.nav_.act("right")
        self.nav_.act("confirm")
        self.assertIsNone(self.nav_.overlay)
        self.a.section_poll()
        self.finish()
        self.a.section_poll()

    def test_asked_once_per_session_after_start_anyway(self):
        self.start_anyway()
        self.assertEqual(len(self.core.requests), 1)
        for _ in range(3):                                   # Play again and again: no question
            self.nav_.start_game(self.game)
            self.assertIsNone(self.nav_.overlay)
            self.finish()
            self.a.section_poll()
        self.assertEqual(len(self.core.requests), 4)
        self.assertEqual(self.a.start_warning("tag2_play_online"), "")    # the online starts too
        self.assertEqual(self.a.start_warning("tag2_ranked"), "")

    def test_no_is_not_remembered(self):
        for _ in range(2):
            self.nav_.start_game(self.game)
            self.assertEqual(self.nav_.confirm_kind, "start_warning")
            self.nav_.act("confirm")                         # No is in focus
            self.assertIsNone(self.nav_.overlay)
        self.assertEqual(self.core.requests, [])

    def test_asked_again_after_an_audio_output_was_seen(self):
        self.start_anyway()
        self.a.audio_output = lambda: True                   # headphones plugged in: a start without the question
        self.nav_.start_game(self.game)
        self.assertIsNone(self.nav_.overlay)
        self.finish()
        self.a.section_poll()
        self.a.audio_output = lambda: False                  # gone again: asked again, once
        self.nav_.start_game(self.game)
        self.assertEqual(self.nav_.confirm_kind, "start_warning")

    def test_windows_cannot_tell_keeps_the_answer(self):
        self.start_anyway()
        self.a.audio_output = lambda: None
        self.assertEqual(self.a.start_warning("start"), "")
        self.a.audio_output = lambda: False
        self.assertEqual(self.a.start_warning("start"), "")


# ---------------------------------------------------------------- 2. "version not known" once
class VersionNotKnownOnce(Case):
    def test_said_by_the_tile_only(self):
        self.core.why = "@tag2.core_unknown"
        a = self.found()
        self.assertEqual(a.status()["detail"], "@tag2.core_unknown")
        rows = a.online_items()
        self.assertEqual([r.get("id") for r in rows], ["own"])
        self.assertNotIn("@tag2.core_unknown", json.dumps(rows))
        nav, game = self.nav(a)
        online = json.dumps(nav._items_online(game), default=str)
        self.assertNotIn("@tag2.core_unknown", online)


# ---------------------------------------------------------------- 3. texts while a game folder is added
class Adding(Fake):
    def __init__(self, m, sid):
        super().__init__(m, is_ready=False)
        self.sid = sid

    def found(self):
        return False

    def sources(self):
        return [dict(id="folder", label="@game_folder", value="@missing", ok=False, kind="folder", exts=[], dirs=[],
                     hint="@folder_hint"),
                dict(id="iso", label="@your_files", value="@missing", ok=False, kind="file", exts=[".iso"], dirs=[],
                     hint="@folder_hint")]

    def source_state(self):
        return dict(running=True, result="", id=self.sid, ok=False)


class T4Adding(Adding):
    adding_text, checking_text = T4.adding_text, T4.checking_text


class AddingTexts(Case):
    def pages(self, a):
        game = Game(a.m, a)
        nav = Nav([game], language="en")
        nav.act("confirm", device="xbox")                    # the tile while it adds: the toast
        toast = nav.toast
        shelf = nav.view()
        rows = nav._items_build_rows(game)
        return dict(toast=en(toast), bar=shelf["shelf"]["tiles"][0]["bar"], hint=shelf["hint"],
                    rows={r["id"]: (r.get("value"), r.get("hint"), r["detail"]["lead"]) for r in rows if r.get("id")})

    def test_another_game_never_shows_tekken_4s_text(self):
        for sid in ("folder", "iso"):
            with self.subTest(sid=sid):
                page = self.pages(Adding(manifest("g", sections=("play", "build")), sid))
                self.assertEqual((page["toast"], page["bar"], page["hint"]), (en("@progress.installing"),) * 3)
                self.assertEqual(page["rows"][sid], ("@progress.installing",) * 3)
                shown = json.dumps(page, ensure_ascii=False)
                for key in T4_TEXTS:
                    self.assertNotIn(key, shown)
                    self.assertNotIn(en(key), shown)

    def test_tekken_4_shows_what_it_showed(self):
        page = self.pages(T4Adding(manifest("t4", adapter="t4"), "folder"))
        self.assertEqual((page["toast"], page["bar"], page["hint"]), (en("@t4.installing"),) * 3)
        self.assertEqual(page["rows"]["folder"], ("@t4.installing",) * 3)
        page = self.pages(T4Adding(manifest("t4", adapter="t4"), "iso"))
        self.assertEqual(page["toast"], en("@iso.checking"))
        self.assertEqual(page["rows"]["iso"], ("@iso.checking",) * 3)

    def test_the_texts_are_the_adapters(self):
        self.assertEqual((Adapter.adding_text, Adapter.checking_text), ("@progress.installing",) * 2)
        self.assertEqual((T4.adding_text, T4.checking_text), T4_TEXTS)
        self.assertEqual((Tag2.adding_text, Tag2.checking_text), ("@progress.installing",) * 2)
        t4 = Missing(manifest("t4", adapter="t4"), {})
        self.assertEqual((t4.adding_text, t4.checking_text), T4_TEXTS)        # a T4 folder added before it is found
        other = Missing(manifest("g"), {})
        self.assertEqual((other.adding_text, other.checking_text), ("@progress.installing",) * 2)
        source = Path(base.__file__).read_text(encoding="utf-8")
        self.assertNotIn('"@t4.installing"', source)
        self.assertNotIn('"@iso.checking"', source)
        for name in ("nav_sections.py", "nav_shelf.py", "nav_build.py"):
            text = (Path(base.__file__).parents[1] / name).read_text(encoding="utf-8")
            self.assertNotIn("@t4.installing", text, name)
            self.assertNotIn("@iso.checking", text, name)

    def test_the_neutral_text_is_in_every_catalog(self):
        for code in i18n.LANGUAGES:
            self.assertIn("progress.installing", i18n.catalog(code), code)


# ---------------------------------------------------------------- 5. no link mechanism; the missing tile
class MissingTile(Case):
    def test_no_build_links_anywhere(self):
        self.assertFalse(hasattr(Adapter, "build_links"))
        self.assertFalse(hasattr(self.missing(), "build_links"))
        root = Path(base.__file__).parents[1]
        for name in ("nav_sections.py", "nav_shelf.py", "nav_build.py", "adapters/base.py", "adapters/tag2.py"):
            text = (root / name).read_text(encoding="utf-8")
            self.assertNotIn("build_links", text, name)
            self.assertNotIn("Get TAG2", text, name)
            self.assertNotIn("_open_link", text, name)

    def test_the_tile_and_the_build_page_say_not_found_and_offer_the_folder(self):
        a = self.missing()
        nav, game = self.nav(a)
        view = nav.view()
        self.assertEqual(view["hint"], en("@tag2.not_found"))
        self.assertEqual(view["shelf"]["tiles"][0]["bar"], en("@onboarding.choose_folder"))
        self.assertEqual(view["prompts"][0]["label"], en("@onboarding.choose_folder"))
        nav.screen = "hub"
        nav.sec[game.id] = "build"
        rows = nav._items_build(game)
        self.assertEqual([r.get("id") for r in rows if r.get("kind") != "heading"], ["folder"])
        self.assertFalse(any(r.get("link") for r in rows))
        page = nav.view()["build"]
        card = next(c for c in page["cards"] if c["id"] == "game")
        self.assertEqual(card["text"],
                         "TAG2 PC was not found on this PC. If you have it, choose the folder that holds Tag2Launcher.exe.")
        nav2, _game = self.nav(self.missing())
        nav2.act("confirm", device="xbox")                    # the tile: the folder picker, nothing to open or get
        self.assertEqual(nav2.overlay, "picker")
        self.assertEqual((nav2.picker["target"], nav2.picker["kind"]), ("source:folder", "folder"))
        self.assertIsNone(getattr(nav2, "pending_url", None))

    def test_play_and_online_of_a_missing_install_offer_nothing_that_cannot_work(self):
        a = self.missing()
        nav, game = self.nav(a)
        self.assertNotIn("native", [r.get("id") for r in nav._items_play(game)])   # no TAG2 launcher to open
        online = nav._items_online(game)
        self.assertNotIn("tag2_core", [r.get("id") for r in online])
        self.assertNotIn("@tag2.core_missing", json.dumps(online, default=str))
        found = self.found()
        nav, game = self.nav(found)
        self.assertIn("native", [r.get("id") for r in nav._items_play(game)])      # a found one keeps it

    def test_other_games_keep_their_own_hint(self):
        nav, _game = self.nav(Missing(manifest("g", sections=("play", "build")), {}))
        self.assertEqual(nav.view()["hint"], en("@onboarding.hint"))


# ---------------------------------------------------------------- 4. Core.close() leaves nothing behind
class Sink:
    def __init__(self, on_close=None):
        self.closed = False
        self.lines = []
        self.on_close = on_close

    def write(self, data):
        if self.closed:
            raise ValueError("closed")
        self.lines.append(data)

    def flush(self):
        pass

    def close(self):
        if not self.closed:
            self.closed = True
            if self.on_close:
                self.on_close()


class SlowPipe:
    """A host pipe whose end reaches the reader only `lag` seconds after the process ended."""

    def __init__(self, ended, lag):
        self.ended, self.lag, self.closed = ended, lag, False

    def __iter__(self):
        self.ended.wait(30)
        time.sleep(self.lag)
        return iter(())

    def close(self):
        self.closed = True


class FakeHost:
    def __init__(self, obeys_quit, lag=0.4):
        self.ended = threading.Event()
        self.returncode = None
        self.killed = False
        self.waited_after_end = False
        self.stdin = Sink(on_close=self.end if obeys_quit else None)
        self.stdout = SlowPipe(self.ended, lag)
        self.stderr = SlowPipe(self.ended, lag)
        self.args = ["fake-host"]

    def end(self):
        self.returncode = 1
        self.ended.set()

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        if not self.ended.wait(30 if timeout is None else timeout):
            raise subprocess.TimeoutExpired("fake-host", timeout)
        self.waited_after_end = True
        return self.returncode

    def kill(self):
        self.killed = True
        self.end()


@unittest.skipUnless(WINDOWS, "Core.start() needs Windows PowerShell to be present (nothing of it is run here)")
class CoreClose(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = os.path.join(self.tmp.name, "TAG2-PC")
        os.makedirs(self.root)
        dll = os.path.join(self.root, tag2_core.CORE_FILE)
        with open(dll, "wb") as stream:
            stream.write(b"not a real Core; never loaded")
        self.trusted = {tag2_core.sha256_file(dll)[0]: "test"}
        self.hosts = []

    def core(self, popen):
        core = Core(self.root, trusted=self.trusted, popen=popen, cache=os.path.join(self.tmp.name, "cache"))
        core.CLOSE_WAIT = 2
        return core

    def fake(self, obeys_quit):
        def popen(command, **_kwargs):
            self.hosts.append(FakeHost(obeys_quit))
            return self.hosts[-1]
        return popen

    def assertLeftNothing(self, core, host):
        self.assertTrue(host.stdin.closed)
        self.assertTrue(host.stdout.closed)
        self.assertTrue(host.stderr.closed)
        self.assertTrue(host.waited_after_end)
        self.assertEqual(getattr(core, "readers", []), [])
        self.assertIsNone(core.proc)

    def test_a_host_that_quits(self):
        core = self.core(self.fake(obeys_quit=True))
        before = set(threading.enumerate())
        core.start()
        readers = [t for t in threading.enumerate() if t not in before]
        self.assertEqual(len(readers), 2)
        core.close()
        host = self.hosts[0]
        self.assertFalse(host.killed)
        self.assertEqual(host.stdin.lines, [b'{"op": "quit"}\n'])
        self.assertLeftNothing(core, host)
        self.assertFalse(any(r.is_alive() for r in readers))

    def test_a_host_that_does_not_quit_is_ended_and_waited_for(self):
        core = self.core(self.fake(obeys_quit=False))
        core.CLOSE_WAIT = 1                                  # longer than the pipes' lag, shorter than the old 5 s
        before = set(threading.enumerate())
        core.start()
        readers = [t for t in threading.enumerate() if t not in before]
        core.close()
        host = self.hosts[0]
        self.assertTrue(host.killed)
        self.assertLeftNothing(core, host)
        self.assertFalse(any(r.is_alive() for r in readers))

    def test_a_host_that_already_ended(self):
        core = self.core(self.fake(obeys_quit=False))
        before = set(threading.enumerate())
        core.start()
        readers = [t for t in threading.enumerate() if t not in before]
        self.hosts[0].end()                                  # it went away by itself
        core.close()
        self.assertLeftNothing(core, self.hosts[0])
        self.assertFalse(any(r.is_alive() for r in readers))
        core.close()                                         # twice: nothing to do

    @staticmethod
    def end_if_alive(ref):
        proc = ref()
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait(10)

    def test_a_real_child_leaves_no_resource_warning(self):
        script = os.path.join(self.tmp.name, "stubborn.py")
        with open(script, "w", encoding="ascii") as stream:
            stream.write('import time\nprint(\'{"event": "ready"}\', flush=True)\nwhile True:\n    time.sleep(1)\n')
        started = []
        python = getattr(sys, "_base_executable", "") or sys.executable    # no venv launcher in between

        def popen(command, **kwargs):
            started.append(subprocess.Popen([python, "-I", script], **kwargs))
            self.addCleanup(self.end_if_alive, weakref.ref(started[-1]))      # a failed run leaves no child
            return started[-1]
        core = self.core(popen)
        core.CLOSE_WAIT = 1
        with warnings.catch_warnings(record=True) as seen:
            warnings.simplefilter("always", ResourceWarning)
            before = set(threading.enumerate())
            core.start()
            self.assertTrue(core.ready.wait(20))
            readers = [t for t in threading.enumerate() if t not in before]
            core.close()                                     # ignores quit: ended, then waited for
            proc = started[-1]
            self.assertIsNotNone(proc.returncode)
            self.assertTrue(proc.stdin.closed and proc.stdout.closed and proc.stderr.closed)
            self.assertFalse(any(r.is_alive() for r in readers))
            del proc
            started.clear()
            gc.collect()
        self.assertEqual([str(w.message) for w in seen if issubclass(w.category, ResourceWarning)], [])

    @staticmethod
    def end_pid_file(path):
        try:
            with open(path, encoding="ascii") as stream:
                pid = int(stream.read().strip() or 0)
        except (OSError, ValueError):
            return
        if pid:
            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)

    def test_a_game_that_inherited_the_pipes_does_not_hold_close(self):
        """The host quits but a program it started (TAG2) inherited its stdout / stderr: close() returns at once
        (the readers get READER_WAIT together, not CLOSE_WAIT each) and the game is not waited for."""
        pid_file = os.path.join(self.tmp.name, "child.pid")
        script = os.path.join(self.tmp.name, "host.py")
        python = getattr(sys, "_base_executable", "") or sys.executable
        with open(script, "w", encoding="ascii") as stream:
            stream.write(
                "import subprocess, sys\n"
                f"child = subprocess.Popen([{python!r}, '-I', '-c', 'import time; time.sleep(60)'], close_fds=False)\n"
                f"open({pid_file!r}, 'w').write(str(child.pid))\n"
                "print('{\"event\": \"ready\"}', flush=True)\n"
                "for line in sys.stdin:\n"
                "    if 'quit' in line:\n"
                "        break\n")
        self.addCleanup(self.end_pid_file, pid_file)
        started = []

        def popen(command, **kwargs):
            started.append(subprocess.Popen([python, "-I", script], **kwargs))
            self.addCleanup(self.end_if_alive, weakref.ref(started[-1]))
            return started[-1]
        core = self.core(popen)
        core.CLOSE_WAIT = 5
        core.start()
        self.assertTrue(core.ready.wait(20))
        begun = time.monotonic()
        core.close()
        took = time.monotonic() - begun
        self.assertIsNotNone(started[-1].returncode)          # the host itself has ended
        self.assertLess(took, core.READER_WAIT + 3)           # was 2 x CLOSE_WAIT (10 s) with the game alive
        self.assertTrue(started[-1].stdin.closed)


if __name__ == "__main__":
    unittest.main()
