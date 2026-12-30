"""Update UI lifecycle with fake network, runtime and processes."""
import contextlib
import json
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from openrecomp import manifest, update_service
from openrecomp.update_service import UpdateService


class Service(unittest.TestCase):
    def setUp(self):
        self.api = mock.Mock()
        self.api.check_release.return_value = dict(version="v1.2.3", notes="Changes", size=42)
        self.api.stage_update.return_value = Path("fake-stage")
        self.api.prepare_update.return_value = Path("fake-plan")
        self.busy = False
        self.quit = mock.Mock()
        self.service = UpdateService("fake-install", api=self.api, busy=lambda: self.busy,
                                     quit=self.quit, worker=lambda fn: fn())

    def offer(self):
        self.service.check()
        self.assertEqual(self.service.state["phase"], "checking")
        self.service.poll()
        self.assertEqual(self.service.state["phase"], "available")

    def test_check_never_downloads_or_installs_without_confirmation(self):
        self.offer()
        self.api.stage_update.assert_not_called()
        self.api.launch_update.assert_not_called()
        self.quit.assert_not_called()
        self.assertEqual(self.service.state["size"], 42)

    def test_confirm_stages_and_launches_once_before_quitting(self):
        self.offer()
        self.assertTrue(self.service.install())
        self.api.launch_update.assert_not_called()
        self.service.poll()
        self.service.poll()
        self.api.stage_update.assert_called_once()
        self.api.prepare_update.assert_called_once_with(Path("fake-install"), Path("fake-stage"))
        self.api.launch_update.assert_called_once_with(Path("fake-install"), Path("fake-plan"))
        self.quit.assert_called_once()

    def test_busy_still_downloads_but_defers_the_helper_until_the_activity_ends(self):
        self.offer()
        self.busy = True
        self.assertTrue(self.service.install())          # the download needs no closed game; only the restart does
        self.service.poll()
        self.api.stage_update.assert_called_once()
        self.api.launch_update.assert_not_called()
        self.assertEqual(self.service.state["phase"], "waiting")
        self.busy = False
        self.service.poll()
        self.api.launch_update.assert_called_once()

    def test_busy_defers_helper_when_activity_starts_during_download(self):
        self.offer()
        self.assertTrue(self.service.install())
        self.busy = True
        self.service.poll()
        self.api.launch_update.assert_not_called()
        self.busy = False
        self.service.poll()
        self.api.launch_update.assert_called_once()

    def test_failed_stage_or_helper_keeps_launcher_open(self):
        for operation in ("stage_update", "prepare_update", "launch_update"):
            with self.subTest(operation=operation):
                self.setUp()
                getattr(self.api, operation).side_effect = OSError("private detail")
                self.offer()
                self.service.install()
                self.service.poll()
                self.assertEqual(self.service.state["phase"], "error")
                self.assertNotIn("private detail", repr(self.service.state))
                self.quit.assert_not_called()

    def test_unconfigured_check_fails_closed_with_localizable_state(self):
        error = RuntimeError("private detail")
        error.key = "updates_unconfigured"
        self.api.check_release.side_effect = error
        self.service.check()
        self.service.poll()
        self.assertEqual(self.service.state["phase"], "unconfigured")
        self.assertFalse(self.service.install())
        self.api.stage_update.assert_not_called()

    def test_duplicate_work_is_ignored(self):
        self.service.check()
        self.service.check()
        self.api.check_release.assert_called_once()
        self.service.poll()
        self.service.install()
        self.service.check()
        self.assertFalse(self.service.install())
        self.api.stage_update.assert_called_once()


class Integration(unittest.TestCase):
    def test_pending_worker_phase_redraws_before_results_arrive(self):
        from openrecomp import app
        for phase in ("checking", "installing"):
            with self.subTest(phase=phase):
                backend = SimpleNamespace(updates=SimpleNamespace(state=dict(phase=phase), poll=lambda: False),
                                          nav=SimpleNamespace(update_state={}), _update_phase="idle")
                self.assertTrue(app.Backend._poll_updates(backend))
                self.assertEqual(backend.nav.update_state["phase"], phase)
                self.assertFalse(app.Backend._poll_updates(backend))

    def test_helper_failures_are_explained_after_restart(self):
        """0.1.11: an update that was not installed is a dialog that stays (FailedUpdateDialog below); only the
        broken restore, which has its own long message, and a start with --offline GAME keep a message."""
        from openrecomp import app, i18n
        for status, direct, key in (("recovery_required", False, "updates.recovery"),
                                    ("rolled_back", True, "updates.rolled_back"), ("unchanged", True, "updates.failed")):
            with self.subTest(status=status), started_backend(dict(status=status), direct=direct) as backend:
                self.assertEqual(backend.view["toast"], i18n.text("en", key))
                self.assertIsNone(backend.nav.overlay)

    def test_startup_acknowledges_only_after_scene_loaded_and_health_delay(self):
        from openrecomp import app
        backend = mock.Mock()
        backend.updates.root = Path("fake-install")
        backend.nav.fullscreen = False
        callbacks = []
        with mock.patch.object(app, "QGuiApplication"), mock.patch.object(app, "Backend", return_value=backend), \
                mock.patch.object(app, "make_engine") as engine, mock.patch.object(app, "QIcon"), \
                mock.patch.object(app.QTimer, "singleShot", side_effect=lambda delay, fn: callbacks.append((delay, fn))), \
                mock.patch.object(app.updater, "confirm_startup") as confirm, \
                mock.patch.object(app.ctypes, "windll", create=True):
            app.main([])
            engine.assert_called_once()
            confirm.assert_not_called()
            # no loud update check of its own: the quiet one runs with the game checks
            self.assertEqual([delay for delay, _fn in callbacks], [app.updater.CONFIRM_AFTER_MS])
            callbacks[0][1]()
            confirm.assert_called_once_with(Path("fake-install"))

    def test_automatic_check_at_start_is_quiet(self):
        """The start's check (with the game checks) says nothing when the launcher is up to date."""
        from openrecomp import app, app_game_setup
        updates = SimpleNamespace(state=dict(phase="idle"), quiet=False, poll=lambda: False)
        updates.check = mock.Mock(side_effect=lambda quiet=False: (setattr(updates, "quiet", quiet),
                                                                  updates.state.update(phase="current")))
        said = []
        backend = SimpleNamespace(updates=updates, _update_busy=lambda: False, _update_phase="idle",
                                  _offered_update=False,
                                  nav=SimpleNamespace(update_state={}, say=lambda *a: said.append(a)))
        backend._auto_check_updates = lambda: app.Backend._auto_check_updates(backend)
        backend._auto_check_updates()
        updates.check.assert_called_once_with(quiet=True)
        self.assertTrue(app.Backend._poll_updates(backend))
        self.assertEqual(said, [])
        self.assertGreater(app_game_setup.FIRST_CHECK_SECONDS, 0)
        app.Backend._check_updates(backend)                 # Quick access: the player asked, so it answers
        updates.state["phase"] = "checking"
        app.Backend._poll_updates(backend)
        updates.state["phase"] = "current"
        app.Backend._poll_updates(backend)
        self.assertEqual(said, [("@updates.current", 8)])

    def test_automatic_check_waits_for_the_games_check_started_with_it(self):
        """The games' check starts at the same moment and counts as busy: the launcher's check runs right after it."""
        from openrecomp import app
        updates = SimpleNamespace(state=dict(phase="idle"), quiet=False, poll=lambda: False)
        updates.check = mock.Mock(side_effect=lambda quiet=False: setattr(updates, "quiet", quiet))
        busy = [True]
        said = []
        backend = SimpleNamespace(updates=updates, _update_busy=lambda: busy[0], _update_phase="idle",
                                  _offered_update=False,
                                  nav=SimpleNamespace(update_state={}, say=lambda *a: said.append(a)))
        backend._auto_check_updates = lambda: app.Backend._auto_check_updates(backend)
        backend._auto_check_updates()
        app.Backend._poll_updates(backend)
        updates.check.assert_not_called()
        busy[0] = False
        app.Backend._poll_updates(backend)
        updates.check.assert_called_once_with(quiet=True)
        app.Backend._poll_updates(backend)
        updates.check.assert_called_once_with(quiet=True)       # once, not on every tick
        updates.state["phase"] = "current"
        app.Backend._poll_updates(backend)
        self.assertEqual(said, [])

    def test_failed_scene_does_not_arm_confirmation(self):
        from openrecomp import app
        with mock.patch.object(app, "QGuiApplication"), mock.patch.object(app, "Backend"), \
                mock.patch.object(app, "make_engine", side_effect=RuntimeError("fake QML failure")), \
                mock.patch.object(app, "QIcon"), mock.patch.object(app.QTimer, "singleShot") as timer, \
                mock.patch.object(app.ctypes, "windll", create=True):
            with self.assertRaises(RuntimeError):
                app.main([])
            timer.assert_not_called()

    def test_builtins_are_relocatable_and_t4_is_first(self):
        manifests, problems = manifest.load_all([manifest.BUILTIN_DIR])
        self.assertFalse(problems)
        self.assertEqual(manifests[0]["id"], "t4")
        self.assertTrue(all(not item["locations"] for item in manifests))

    def test_user_settings_live_in_override_not_install_or_working_folder(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"OPENRECOMP_HOME": tmp}):
            config = dict(language="ja", roots={"t4": "player-install"}, reduced_motion=True)
            manifest.save_config(config)
            self.assertEqual(manifest.load_config(), config)
            self.assertEqual(json.loads((Path(tmp) / "config.json").read_text()), config)
        with mock.patch.dict(os.environ, {"OPENRECOMP_HOME": "relative-player-data"}):
            self.assertTrue(os.path.isabs(manifest.user_dir()))


if __name__ == "__main__":
    unittest.main()



class TestVersionAndUpdateAllTests(unittest.TestCase):
    """0.1.4: "up to date -- test version X available" and Update all (install a launcher at or above X)."""

    class Api:
        def __init__(self):
            self.staged = []

        def check_release(self, root, prereleases=False):
            return None

        def release_offers(self, root):
            return None, dict(version="v0.1.4", notes="test", size=5, test=True)

        def release_for(self, root, minimum):
            return dict(version="v0.1.4", size=5, test=True) if minimum == "0.1.4" else None

        def stage_update(self, root, release, **_kw):
            self.staged.append(release["version"])
            return "staged"

        def prepare_update(self, root, staged):
            return "prepared"

        def launch_update(self, root, prepared):
            pass

    def service(self, api):
        from openrecomp.update_service import UpdateService
        return UpdateService(root=".", api=api, worker=lambda fn: fn(), quit=lambda: None)

    def test_current_names_a_newer_test_version_and_take_test_offers_it(self):
        s = self.service(self.Api())
        s.check()
        s.poll()
        self.assertEqual(s.state["phase"], "current")
        self.assertEqual(s.state["test_version"], "v0.1.4")
        self.assertTrue(s.take_test())
        self.assertEqual((s.state["phase"], s.state["version"]), ("available", "v0.1.4"))

    def test_install_for_installs_the_needed_version_without_a_question(self):
        api = self.Api()
        s = self.service(api)
        self.assertTrue(s.install_for("0.1.4"))
        s.poll()
        self.assertEqual(api.staged, ["v0.1.4"])

    def test_test_version_and_update_all_log_a_discovery_once(self):
        for take_test in (False, True):
            s = self.service(self.Api())
            lines = []
            s.log = lines.append
            if take_test:
                s.check()
                s.poll()
                self.assertTrue(s.take_test())
            self.assertTrue(s.install_for("0.1.4"))
            s.poll()
            self.assertEqual([line for line in lines if line.startswith("found ")], ["found v0.1.4"])

    def test_install_for_reports_an_error_when_no_release_is_new_enough(self):
        s = self.service(self.Api())
        self.assertTrue(s.install_for("0.1.5"))
        s.poll()
        self.assertEqual(s.state["phase"], "error")


def lobby_adapter(online=None, running=False, build=False, source=False, support=False):
    """What the busy rule reads of a game's adapter."""
    return SimpleNamespace(running=lambda: running, build_state=lambda: dict(running=build),
                           source_state=lambda: dict(running=source), support_state=lambda: dict(running=support),
                           online_state=lambda: dict(online or dict(phase="offline")))


def shell(*adapters, binding=False, library=None, setup=False):
    """A backend as far as the busy rule reads it; the games are g0, g1, ..."""
    games = [SimpleNamespace(id="g%d" % index, a=a) for index, a in enumerate(adapters)]
    return SimpleNamespace(nav=SimpleNamespace(games=games, binding_active=lambda: binding), _library_work=library,
                           _setup_busy=lambda: setup)


LOGGED_IN = dict(phase="logged_in", busy=False, message="@online.logged_in")


@contextlib.contextmanager
def started_backend(result=None, games=(), direct=False, config=None):
    """The real Backend as the launcher's start makes it, without timers, pads or a real update folder."""
    from openrecomp import app
    with mock.patch.object(app.mf, "load_config", return_value=dict(config or {"language": "en"})), \
            mock.patch.object(app, "load_games", return_value=(list(games), [])), \
            mock.patch.object(app, "Pads"), mock.patch.object(app, "XInputReader"), mock.patch.object(app, "QTimer"), \
            mock.patch.object(app.updater, "update_result", return_value=result), \
            mock.patch.object(app.updater, "release_stale_lock"), mock.patch.object(app.updater, "clean_finished"):
        yield app.Backend(direct=True) if direct else app.Backend()


class LauncherActivity(unittest.TestCase):
    """R1: what holds the launcher's own update back is what a restart would break -- never a lobby login alone."""

    def test_only_being_logged_in_is_no_activity(self):
        from openrecomp import app
        me = shell(lobby_adapter(LOGGED_IN), lobby_adapter(LOGGED_IN))
        self.assertEqual(app.Backend._update_activity(me), "")
        self.assertFalse(app.Backend._update_busy(me))
        self.assertTrue(app.Backend._in_lobby(me))
        self.assertFalse(app.Backend._in_lobby(shell(lobby_adapter(), lobby_adapter(dict(phase="kicked")))))

    def test_everything_a_restart_would_break_still_holds_it(self):
        from openrecomp import app
        cases = [(shell(lobby_adapter(running=True)), "game:g0"), (shell(lobby_adapter(build=True)), "build:g0"),
                 (shell(lobby_adapter(source=True)), "import:g0"), (shell(lobby_adapter(support=True)), "report:g0"),
                 (shell(lobby_adapter(), library=object()), "library"), (shell(lobby_adapter(), setup=True), "install"),
                 (shell(lobby_adapter(), binding=True), "controls"),
                 (shell(lobby_adapter(), lobby_adapter(dict(LOGGED_IN, busy=True))), "online:g1"),      # a request in flight
                 (shell(lobby_adapter(dict(LOGGED_IN, room=dict(id="r1")))), "room:g0"),
                 (shell(lobby_adapter(dict(LOGGED_IN, community=dict(room=dict(id=7))))), "room:g0")]
        cases += [(shell(lobby_adapter(dict(phase=phase))), phase + ":g0")
                  for phase in ("searching", "matched", "starting", "playing", "result", "result_sent")]
        for me, word in cases:
            with self.subTest(word=word, online=me.nav.games[-1].a.online_state()):
                self.assertEqual(app.Backend._update_activity(me), word)
                self.assertTrue(app.Backend._update_busy(me))
                self.assertRegex(word, r"^[a-z_]+(:g[0-9])?$")           # a kind and a game id: never a name

    def test_wait_reasons_include_the_game_id_when_known(self):
        from openrecomp import app
        me = shell(setup=True)
        me._setup = SimpleNamespace(state={"t4": dict(phase="updating")})
        self.assertEqual(app.Backend._update_activity(me), "update:t4")
        me = shell(binding=True)
        me.nav.binding_game = SimpleNamespace(id="t5dr")
        self.assertEqual(app.Backend._update_activity(me), "controls:t5dr")
        me = shell(library=("remove", object(), "t4"))
        self.assertEqual(app.Backend._update_activity(me), "library:t4")

    def test_a_logged_in_lobby_with_no_room_object_is_not_a_room(self):
        from openrecomp import app
        for online in (dict(LOGGED_IN, room=None), dict(LOGGED_IN, room={}), dict(LOGGED_IN, community=dict(room=None)),
                       dict(LOGGED_IN, community=None)):
            with self.subTest(online=online):
                self.assertFalse(app.Backend._update_busy(shell(lobby_adapter(online))))

    def test_a_game_install_may_still_run_in_a_room_and_the_uninstall_stays_strict(self):
        from openrecomp import app, uninstall
        room = shell(lobby_adapter(dict(LOGGED_IN, room=dict(id="r1"))))
        self.assertFalse(app.Backend._update_busy(room, allow_lobby=True))
        self.assertTrue(app.Backend._update_busy(shell(lobby_adapter(dict(phase="searching"))), allow_lobby=True))
        me = shell(lobby_adapter(LOGGED_IN))
        self.assertTrue(app.Backend._update_busy(me, strict=True))
        said = []
        me.nav.say = lambda *a: said.append(a[0])
        me._update_busy = lambda **kw: app.Backend._update_busy(me, **kw)
        with mock.patch.object(uninstall, "plan") as plan, mock.patch.object(uninstall, "execute") as execute, \
                mock.patch.object(app, "QGuiApplication"):
            self.assertIsNone(app.Backend._uninstall(me, "run", False))
        self.assertEqual(said, ["@uninstall.busy"])
        plan.assert_not_called()
        execute.assert_not_called()

    def test_the_navigation_reads_the_same_rule(self):
        from openrecomp.nav_drawer import lobby_activity
        for online, word in ((LOGGED_IN, ""), (dict(phase="offline"), ""), (dict(phase="error"), ""),
                             (dict(phase="kicked"), ""), (dict(LOGGED_IN, busy=True), "online"),
                             (dict(phase="matched"), "matched"), (dict(phase="unknown"), "online"),
                             (dict(LOGGED_IN, room=dict(id=1)), "room")):
            with self.subTest(online=online):
                self.assertEqual(lobby_activity(online), word)
        self.assertEqual(lobby_activity(dict(LOGGED_IN, room=dict(id=1)), allow_lobby=True), "")
        self.assertEqual(lobby_activity(LOGGED_IN, strict=True), "online")


class WhileLoggedIn(unittest.TestCase):
    """R2: the quiet check, the game-setup places that need the launcher's update and the rebuild run while the
    player is only logged in to a lobby."""

    def test_the_automatic_check_runs_while_logged_in_and_waits_for_a_match(self):
        from openrecomp import app
        me = shell(lobby_adapter(LOGGED_IN))
        me.updates = SimpleNamespace(state=dict(phase="idle"), check=mock.Mock())
        me._update_busy = lambda **kw: app.Backend._update_busy(me, **kw)
        app.Backend._auto_check_updates(me)
        me.updates.check.assert_called_once_with(quiet=True)
        self.assertFalse(me._auto_update_pending)
        match = shell(lobby_adapter(dict(phase="playing")))
        match.updates = SimpleNamespace(state=dict(phase="idle"), check=mock.Mock())
        match._update_busy = lambda **kw: app.Backend._update_busy(match, **kw)
        app.Backend._auto_check_updates(match)
        match.updates.check.assert_not_called()
        self.assertTrue(match._auto_update_pending)

    def test_update_all_and_the_remembered_rebuild_run_while_logged_in(self):
        from openrecomp import app, app_game_setup as ags
        me = shell(lobby_adapter(LOGGED_IN))
        me._update_busy = lambda **kw: app.Backend._update_busy(me, **kw)
        me.updates = SimpleNamespace(install_for=mock.Mock(return_value=True), state=dict(phase="idle"))
        me.config = {}
        with mock.patch.object(ags.mf, "save_config"):
            self.assertTrue(ags.GameSetupBackend._setup_update_all(me, "g0", "0.1.11"))
        me.updates.install_for.assert_called_once_with("0.1.11")
        built = []
        me.config = dict(pending_build="g0")
        me._queued_update, me._setup_started = "", True
        game = SimpleNamespace(a=SimpleNamespace(found=lambda: True))
        me.nav.game_by_id = lambda gid: game
        me.nav.setup_auto_build = built.append
        with mock.patch.object(ags.mf, "save_config"):
            ags.GameSetupBackend._run_queued_and_pending(me)
        self.assertEqual(built, ["g0"])


class RestartRules(unittest.TestCase):
    """R3, R4, R7: when the downloaded update restarts the launcher, and what it waits for."""

    def setUp(self):
        self.api = mock.Mock()
        self.api.check_release.return_value = dict(version="v1.2.3", notes="", size=42)
        self.api.stage_update.return_value = Path("fake-stage")
        self.api.prepare_update.return_value = Path("fake-plan")
        self.activity, self.lobby, self.others, self.looks, self.clock, self.lines = "", False, [], [], [100.0], []
        self.quit = mock.Mock()

        def programs():
            self.looks.append(self.clock[0])
            return list(self.others)
        self.service = UpdateService("fake-install", api=self.api, busy=lambda: self.activity, quit=self.quit,
                                     worker=lambda fn: fn(), ask_restart=True, lobby=lambda: self.lobby,
                                     programs=programs, log=self.lines.append, now=lambda: self.clock[0])

    def ready(self):
        self.service.check()
        self.service.poll()
        self.assertTrue(self.service.install())
        self.service.poll()
        self.assertEqual(self.service.state["phase"], "ready")

    def test_restart_now_while_logged_in_restarts_at_once(self):
        self.lobby = True
        self.ready()
        self.assertTrue(self.service.apply())
        self.service.poll()
        self.api.launch_update.assert_called_once_with(Path("fake-install"), Path("fake-plan"))
        self.quit.assert_called_once()

    def test_after_a_match_it_restarts_by_itself_when_not_in_a_lobby(self):
        self.ready()
        self.activity = "game:t4"
        self.service.apply()
        self.service.poll()
        self.assertEqual((self.service.state["phase"], self.service.state["wait"]), ("waiting", "activity"))
        self.api.launch_update.assert_not_called()
        self.activity = ""
        self.service.poll()
        self.api.launch_update.assert_called_once()
        self.quit.assert_called_once()

    def test_after_a_match_in_a_lobby_it_asks_once_more_instead_of_throwing_the_player_out(self):
        self.ready()
        self.activity, self.lobby = "online:t5dr", True
        self.service.apply()
        self.service.poll()
        self.assertEqual(self.service.state["phase"], "waiting")
        self.activity = ""
        self.assertTrue(self.service.poll())
        self.assertEqual((self.service.state["phase"], self.service.state["again"], self.service.state["wait"]),
                         ("ready", 1, ""))
        for _ in range(50):
            self.assertFalse(self.service.poll())                       # it stays ready: nothing restarts by itself
        self.api.launch_update.assert_not_called()
        self.assertTrue(self.service.apply())                           # the player says Restart now again
        self.service.poll()
        self.api.launch_update.assert_called_once()

    def test_another_program_of_the_launcher_folder_holds_the_restart_and_it_goes_on_by_itself(self):
        self.ready()
        self.others = [4242]
        self.service.apply()
        self.assertTrue(self.service.poll())
        self.assertEqual((self.service.state["phase"], self.service.state["wait"]), ("waiting", "program"))
        self.api.launch_update.assert_not_called()
        self.quit.assert_not_called()
        for _ in range(200):                                            # the app's timer: many polls in two seconds
            self.clock[0] += 0.016
            self.assertFalse(self.service.poll())
        self.assertLessEqual(len(self.looks), 3)                        # looked at most every two seconds
        self.others = []
        self.clock[0] += update_service.PROGRAM_LOOK
        self.service.poll()
        self.api.launch_update.assert_called_once()
        self.quit.assert_called_once()

    def test_a_look_that_fails_never_keeps_the_update_from_starting(self):
        self.ready()
        self.service.programs = mock.Mock(side_effect=OSError("fake process list failure"))
        self.service.apply()
        self.service.poll()
        self.api.launch_update.assert_called_once()

    def test_the_program_look_runs_only_right_before_the_restart(self):
        self.ready()
        for _ in range(20):
            self.clock[0] += 5
            self.service.poll()
        self.assertEqual(self.looks, [])                                # not while it waits for the player's answer
        self.activity = "build:t4"
        self.service.apply()
        for _ in range(20):
            self.clock[0] += 5
            self.service.poll()
        self.assertEqual(self.looks, [])                                # and not while a build runs

    def test_the_log_has_one_line_per_step_and_none_per_poll(self):
        self.ready()
        self.activity = "game:t4"
        self.service.apply()
        for _ in range(100):
            self.service.poll()
        self.activity = ""
        self.others = [1]
        for _ in range(100):
            self.service.poll()
        self.others = []
        self.clock[0] += 60
        self.service.poll()
        self.assertEqual(self.lines, ["found v1.2.3", "v1.2.3: downloaded and checked", "v1.2.3: restart asked for",
                                      "v1.2.3: the restart waits for game:t4",
                                      "v1.2.3: the restart waits for another program of the launcher folder",
                                      "v1.2.3: helper started, the launcher closes"])

    def test_a_failed_check_and_a_helper_that_cannot_start_are_logged_without_details(self):
        self.api.check_release.side_effect = OSError("C:/Users/someone/private detail")
        self.service.check()
        self.service.poll()
        self.api.check_release.side_effect = None
        self.ready()
        self.api.launch_update.side_effect = OSError("C:/Users/someone/private detail")
        self.service.apply()
        self.service.poll()
        self.assertEqual(self.service.state["phase"], "error")
        self.assertEqual([line for line in self.lines if "failed" in line or "could not" in line],
                         ["check failed (unknown)", "the helper could not be started (unknown)"])
        self.assertNotIn("someone", repr(self.lines))


class ExitWatchdog(unittest.TestCase):
    """R8: once the helper is started the launcher must really end; a normal quit is never cut short."""

    def test_the_watchdog_ends_the_process_only_after_its_time(self):
        import threading
        gate, left = threading.Event(), []
        thread = update_service.exit_watchdog(seconds=30, leave=left.append, sleep=lambda seconds: gate.wait(5))
        self.assertTrue(thread.daemon)
        self.assertEqual(left, [])
        gate.set()
        thread.join(5)
        self.assertEqual(left, [0])
        self.assertEqual(update_service.EXIT_SECONDS, 30.0)

    def test_a_test_run_never_ends_its_own_process(self):
        with mock.patch.object(update_service.os, "_exit") as leave:
            thread = update_service.exit_watchdog(seconds=0, sleep=lambda seconds: None)
            thread.join(5)
            self.assertFalse(thread.is_alive())
            leave.assert_not_called()

    def test_the_settings_are_flushed_before_the_watchdog_is_armed_and_a_normal_quit_never_arms_it(self):
        from openrecomp import app
        order = []
        timer = SimpleNamespace(isActive=lambda: True)
        store = mock.Mock()
        store.checkpoint.side_effect = lambda: order.append("playtime")
        game = SimpleNamespace(a=SimpleNamespace(playtime_store=store))
        me = SimpleNamespace(_save_timer=timer, _flush_config=lambda: order.append("flush"),
                             nav=SimpleNamespace(games=[game]), window=None)
        me._quit = lambda **kw: app.Backend._quit(me, **kw)
        with mock.patch.object(app, "exit_watchdog", side_effect=lambda: order.append("watchdog")), \
                mock.patch.object(app, "QGuiApplication") as qt:
            qt.quit.side_effect = lambda: order.append("quit")
            app.Backend._quit_for_update(me)
            self.assertEqual(order, ["flush", "playtime", "watchdog", "quit"])
            order.clear()
            me._quit()
            self.assertEqual(order, ["flush", "playtime", "quit"])

    def test_no_queued_install_or_pad_action_starts_after_the_helper(self):
        with started_backend() as backend:
            backend.pads = mock.Mock()
            def start_helper():
                backend.updates.applying = True
                return True
            with mock.patch.object(backend, "_poll_updates", side_effect=start_helper), \
                    mock.patch.object(backend, "_poll_setup") as setup, mock.patch.object(backend, "_in_front", return_value=True):
                backend._tick(0.2)
            setup.assert_not_called()
            backend.pads.poll.assert_not_called()

    def test_the_real_backend_quits_for_the_update_through_the_watchdog_way(self):
        with started_backend() as backend:
            self.assertEqual(backend.updates.quit, backend._quit_for_update)
            self.assertEqual(backend.nav.on_quit, backend._quit)        # the player's own Quit: the normal way


class OtherPrograms(unittest.TestCase):
    """R7: what the launcher asks before it quits for its update."""

    def test_the_backend_asks_the_updater_for_programs_of_its_own_folder(self):
        from openrecomp import app
        me = SimpleNamespace(updates=SimpleNamespace(root=Path("fake-install")))
        with mock.patch.object(app.safety, "testing", return_value=False), \
                mock.patch.object(app.updater, "running_programs", return_value=[77]) as scan:
            self.assertEqual(app.Backend._other_programs(me), [77])
        scan.assert_called_once_with(Path("fake-install"))
        with mock.patch.object(app.updater, "running_programs") as scan:
            self.assertEqual(list(app.Backend._other_programs(me)), [])     # a test run never walks the PC's processes
        scan.assert_not_called()

    def test_running_programs_is_the_helpers_own_scan_without_this_process(self):
        from openrecomp import updater
        with mock.patch.object(updater, "_install_processes", return_value=[5]) as scan:
            self.assertEqual(updater.running_programs("fake-install"), [5])
        scan.assert_called_once_with("fake-install")

    def test_the_wait_is_said_in_words_and_once(self):
        from openrecomp import app, i18n
        said = []
        updates = SimpleNamespace(state=dict(phase="waiting", wait="program"), quiet=False, poll=lambda: False)
        me = SimpleNamespace(updates=updates, _update_phase="ready", _auto_update_pending=False,
                             nav=SimpleNamespace(update_state={}, say=lambda *a: said.append(a[0])))
        for _ in range(5):
            app.Backend._poll_updates(me)
        self.assertEqual(said, ["@updates.waiting_program"])
        self.assertIn("still open", i18n.text("en", "updates.waiting_program"))
        # a program without a window (one that hangs) cannot be closed by hand: the text says what helps then
        self.assertIn("If you cannot find it, restart the PC.", i18n.text("en", "updates.waiting_program"))
        updates.state.update(wait="activity")
        app.Backend._poll_updates(me)
        self.assertEqual(said, ["@updates.waiting_program", "@updates.waiting"])


class FailedUpdateAtStart(unittest.TestCase):
    """R9, R10: the start after an update that was not installed."""

    def test_a_dialog_that_stays_says_why_and_that_nothing_was_changed(self):
        from openrecomp import i18n
        cases = ((dict(status="unchanged", version="v0.1.11", reason="launcher_open"), "did not close in time"),
                 (dict(status="unchanged", version="v0.1.11", reason="program_open"), "was still open"),
                 (dict(status="unchanged", version="v0.1.11", reason="verify"), "changed or removed"),
                 (dict(status="unchanged", version="v0.1.11", reason="other"), "The update could not start."),
                 (dict(status="unchanged", version="v0.1.11"), "The update could not start."),      # an older helper
                 (dict(status="unchanged", version="v0.1.11", reason="unknown"), "The update could not start."),
                 (dict(status="unchanged", version="v0.1.11", reason="files"), "files could not be replaced"),
                 (dict(status="rolled_back", version="v0.1.11", reason="files"), "files could not be replaced"),
                 (dict(status="rolled_back", version="v0.1.11"), "previous launcher was put back"))
        for result, words in cases:
            with self.subTest(result=result), started_backend(result) as backend:
                nav = backend.nav
                self.assertEqual((nav.overlay, nav.confirm_kind), ("dialog", "update_failed"))
                dialog = nav.view()["dialog"]
                text = i18n.localize(dialog["text"], "en")
                self.assertIn(words, text)
                self.assertIn("Nothing was changed.", text)
                self.assertIn("download the Setup from the release page and run it", text)
                self.assertIn("games, login and settings stay", text)
                self.assertNotIn("Users", text)
                self.assertEqual([i18n.localize(o["label"], "en") for o in dialog["options"]],
                                 ["Try again", "Open download page", "Close"])
                for _ in range(40):                                     # it is not a message: time does not close it
                    backend._poll_updates()
                    nav.tick(1.0)
                self.assertEqual((nav.overlay, nav.confirm_kind), ("dialog", "update_failed"))

    def test_the_result_and_its_reason_are_in_the_launchers_log(self):
        from openrecomp import app
        with mock.patch.object(app.mf, "log_line") as log:
            with started_backend(dict(status="unchanged", version="v0.1.11", reason="program_open")):
                pass
            with started_backend(dict(status="rolled_back", version="v0.1.11")):
                pass
            with started_backend(dict(status="rolled_back", version="v0.1.11", reason="files")):
                pass
            with started_backend(dict(status="unchanged", version="invalid", reason="untrusted")):
                pass
        self.assertEqual([call.args[0] for call in log.call_args_list],
                         ["launcher update: the helper's result for v0.1.11: unchanged (program_open)",
                          "launcher update: the helper's result for v0.1.11: rolled_back",
                          "launcher update: the helper's result for v0.1.11: rolled_back (files)",
                          "launcher update: the helper's result for ?: unchanged"])

    def test_the_choices_work_by_controller_keyboard_and_mouse(self):
        from openrecomp import launcher_page
        result = dict(status="unchanged", version="v0.1.11", reason="launcher_open")
        with started_backend(result) as backend:                        # controller: Try again is the first choice
            nav = backend.nav
            nav.on_update_check = mock.Mock()
            nav.act("confirm", device="xbox")
            nav.on_update_check.assert_called_once()
            self.assertTrue(nav.update_retry)
            nav.update_state = dict(phase="available", version="v0.1.12", notes="", size=5)
            self.assertTrue(nav.poll_update())                          # the release is found: the offer opens by itself
            self.assertEqual((nav.overlay, nav.confirm_kind, nav.update_retry), ("dialog", "update", False))
        with started_backend(result) as backend:                        # keyboard: right, then Enter
            nav = backend.nav
            nav.act("right", device="kb")
            nav.act("confirm", device="kb")
            self.assertEqual(nav.pending_url, "https://github.com/TheWishin/OpenRecomp-FGC/releases/latest")
            self.assertEqual(nav.pending_url, launcher_page.RELEASES_LATEST_URL)
            nav.pending_url = None                                      # nothing here opens a browser
            self.assertIsNone(nav.overlay)
        with started_backend(result) as backend:                        # mouse: a click on Close
            nav = backend.nav
            nav.on_update_check = mock.Mock()
            nav.click_entry(2)
            self.assertIsNone(nav.overlay)
            self.assertFalse(getattr(nav, "pending_url", ""))
            nav.on_update_check.assert_not_called()
        with started_backend(result) as backend:                        # Back closes it
            nav = backend.nav
            nav.act("left", device="xbox")                              # wraps to Close; Back is the same
            self.assertEqual(nav.exit_focus, 2)
            nav.act("back", device="xbox")
            self.assertIsNone(nav.overlay)

    def test_retry_during_startup_game_checks_waits_and_then_opens_the_offer(self):
        with started_backend(dict(status="unchanged")) as backend:
            api = mock.Mock()
            api.check_release.return_value = dict(version="v1.2.3", notes="", size=42)
            backend.updates.api, backend.updates.worker = api, lambda fn: fn()
            backend.nav.setup_state = {"t4": dict(phase="checking")}
            with mock.patch.object(backend, "_setup_busy", return_value=True):
                backend._auto_check_updates()
                backend.nav.act("confirm", device="xbox")
                backend._poll_updates()
                self.assertTrue(backend.nav.update_retry)
                api.check_release.assert_not_called()
            backend.nav.setup_state = {}
            backend._poll_updates()
            api.check_release.assert_called_once()
            self.assertFalse(backend.updates.quiet)
            self.assertEqual((backend.nav.overlay, backend.nav.confirm_kind), ("dialog", "update"))

    def test_combined_game_update_does_not_replace_the_failure_question(self):
        pending = dict(game="t4", launcher="v1.2.3")
        with started_backend(dict(status="rolled_back"), config=dict(pending_game_update=pending)) as backend:
            backend._setup = mock.Mock(state={"t4": dict(phase="ready", available=True)})
            with mock.patch.object(backend, "_setup_root", return_value="game"), mock.patch("openrecomp.manifest.save_config"):
                self.assertFalse(backend._resume_game_update())
            backend._setup.update.assert_not_called()
            self.assertEqual(backend.config["pending_game_update"], pending)
            self.assertEqual((backend.nav.overlay, backend.nav.confirm_kind), ("dialog", "update_failed"))

    def test_direct_start_keeps_the_update_notice_with_the_game_feedback(self):
        for status in ("rolled_back", "unchanged"):
            with started_backend(dict(status=status), direct=True) as backend:
                notice = backend.view["toast"]
                self.assertFalse(backend.direct_offline("unavailable"))
                self.assertIn(notice, backend.view["toast"])
                self.assertIn("unavailable", backend.view["toast"])
                self.assertIsNone(backend.nav.overlay)

    def test_try_again_says_the_answer_of_the_check_that_already_runs(self):
        result = dict(status="unchanged", version="v0.1.11", reason="other")
        with started_backend(result) as backend:
            api = mock.Mock()
            api.check_release.return_value = None
            api.release_offers.return_value = (None, None)
            held = []
            backend.updates.api, backend.updates.worker = api, held.append
            backend.updates.check(quiet=True)                           # the start's quiet check is on its way
            backend._poll_updates()
            backend.nav.act("confirm", device="xbox")                   # Try again
            self.assertFalse(backend.updates.quiet)
            held.pop()()
            backend._poll_updates()
            self.assertEqual(backend.nav.toast, "@updates.current")     # said: the player asked


class ReportReplay(unittest.TestCase):
    """R13: the report, with the real classes. A remembered login has logged the player in to both lobbies; the
    update is found, downloaded and ready; "Restart now" starts the helper and the launcher quits. On 0.1.10 the
    restart was never even asked, and after the player asked for it the update waited for ever."""

    def games(self):
        from test_game_setup_nav import Game5
        from openrecomp.nav import Game
        made = []
        for gid in ("t5dr", "t4"):
            adapter = Game5(gid)
            adapter.online_state = lambda: dict(phase="logged_in", busy=False, remember=True, message="@online.logged_in")
            made.append(Game(adapter.m, adapter))
        return made

    def test_logged_in_to_two_lobbies_the_update_downloads_asks_and_restarts(self):
        from openrecomp import app
        api = mock.Mock()
        api.check_release.return_value = dict(version="v0.1.11", notes="", size=42)
        api.stage_update.return_value = Path("fake-stage")
        api.prepare_update.return_value = Path("fake-plan")
        lines = []
        with started_backend(games=self.games()) as backend, mock.patch.object(app, "QGuiApplication") as qt, \
                mock.patch.object(app, "exit_watchdog", create=True) as watchdog, \
                mock.patch.object(app.mf, "log_line", side_effect=lines.append):
            nav, updates = backend.nav, backend.updates
            updates.api, updates.worker = api, (lambda fn: fn())
            self.assertEqual([g.a.online_state()["phase"] for g in nav.games], ["logged_in", "logged_in"])
            backend._auto_check_updates()                               # the start's quiet check: not put off
            self.assertEqual(updates.state["phase"], "checking")
            backend._poll_updates()
            self.assertEqual(updates.state["phase"], "available")
            self.assertIsNone(nav.overlay)                              # a line on the home screen, no dialog
            nav._check_update()                                         # "Check for launcher updates" -> the offer
            self.assertEqual((nav.overlay, nav.confirm_kind), ("dialog", "update"))
            nav.act("right", device="xbox")
            nav.act("confirm", device="xbox")                           # Install and restart
            backend._poll_updates()
            self.assertEqual(updates.state["phase"], "ready")
            self.assertEqual((nav.overlay, nav.confirm_kind), ("dialog", "update_restart"))    # asked while logged in
            api.launch_update.assert_not_called()
            nav.act("right", device="xbox")
            nav.act("confirm", device="xbox")                           # Restart now
            for _ in range(1000):                                       # the report: it never restarted
                backend._poll_updates()
                if api.launch_update.called:
                    break
            api.launch_update.assert_called_once_with(updates.root, Path("fake-plan"))
            qt.quit.assert_called_once()                                # the launcher quits ...
            watchdog.assert_called_once_with()                          # ... and makes sure it really ends
            self.assertNotEqual(updates.state["phase"], "waiting")
        self.assertEqual(lines, ["launcher update: found v0.1.11", "launcher update: v0.1.11: downloaded and checked",
                                 "launcher update: v0.1.11: restart asked for",
                                 "launcher update: v0.1.11: helper started, the launcher closes"])

    def test_later_keeps_it_ready_and_is_not_asked_again_until_the_player_opens_it(self):
        api = mock.Mock()
        api.check_release.return_value = dict(version="v0.1.11", notes="", size=42)
        api.stage_update.return_value = Path("fake-stage")
        api.prepare_update.return_value = Path("fake-plan")
        with started_backend(games=self.games()) as backend:
            nav, updates = backend.nav, backend.updates
            updates.api, updates.worker = api, (lambda fn: fn())
            updates.check()
            backend._poll_updates()
            self.assertTrue(backend._install_update())
            backend._poll_updates()
            self.assertEqual(nav.confirm_kind, "update_restart")
            nav.act("confirm", device="xbox")                           # Later (the first choice)
            self.assertIsNone(nav.overlay)
            for _ in range(200):
                backend._poll_updates()
            self.assertIsNone(nav.overlay)                              # not asked again by itself
            self.assertEqual(updates.state["phase"], "ready")
            nav._check_update()                                         # the player opens it
            self.assertEqual(nav.confirm_kind, "update_restart")
            nav.act("back", device="xbox")                              # Later again
            for _ in range(200):
                backend._poll_updates()
            self.assertIsNone(nav.overlay)                              # 0.1.10 asked once more here
            api.launch_update.assert_not_called()

    def test_restart_now_during_a_match_waits_and_asks_once_more_when_the_match_is_over(self):
        api = mock.Mock()
        api.check_release.return_value = dict(version="v0.1.11", notes="", size=42)
        api.stage_update.return_value = Path("fake-stage")
        api.prepare_update.return_value = Path("fake-plan")
        games = self.games()
        with started_backend(games=games) as backend:
            nav, updates = backend.nav, backend.updates
            updates.api, updates.worker = api, (lambda fn: fn())
            games[0].a.online_state = lambda: dict(phase="playing", busy=False)
            updates.check()
            backend._poll_updates()
            self.assertTrue(backend._install_update())
            backend._poll_updates()
            self.assertEqual(updates.state["phase"], "ready")
            self.assertIsNone(nav.overlay)                              # never over a match
            nav._check_update()                                         # the player opens it during the match
            nav.act("right", device="xbox")
            nav.act("confirm", device="xbox")                           # Restart now
            backend._poll_updates()
            self.assertEqual((updates.state["phase"], updates.state["wait"]), ("waiting", "activity"))
            self.assertEqual(nav.toast, "@updates.waiting")
            games[0].a.online_state = lambda: dict(phase="logged_in", busy=False)      # the match is over
            backend._poll_updates()
            self.assertEqual(updates.state["phase"], "ready")
            self.assertEqual((nav.overlay, nav.confirm_kind), ("dialog", "update_restart"))    # asked once more
            api.launch_update.assert_not_called()
            nav.act("back", device="xbox")                              # Later
            for _ in range(200):
                backend._poll_updates()
            self.assertIsNone(nav.overlay)
            api.launch_update.assert_not_called()
