"""The Qt side: one window, one QML scene, one Backend object between the scene and Nav."""
import argparse
import ctypes
import copy
import os
import queue
import sys
import threading
import time

from PySide6.QtCore import QObject, QTimer, Property, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent, QFont, QFontDatabase, QGuiApplication, QIcon, QWindow
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuick import QQuickWindow  # noqa: F401 -- so the scene's root comes back as a QQuickWindow

from . import adapters, file_dialog, game_kinds, i18n, launcher_prefs, manifest as mf, safety, stall, ui_sound, wine
from .nav import Game, Nav
from .nav_drawer import ONLINE_IDLE, lobby_activity, setup_activity
from .pad import HidPlayStationReader, Pads, PlayStationReader, XInputReader
from .update_service import UpdateService, exit_watchdog
from . import updater
from .app_game_setup import GameSetupBackend
from .adapters import other_launchers

UI_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ui")
KEYS = {Qt.Key_Up: "up", Qt.Key_Down: "down", Qt.Key_Left: "left", Qt.Key_Right: "right", Qt.Key_Return: "confirm", Qt.Key_Enter: "confirm",
        Qt.Key_Escape: "back", Qt.Key_Space: "play", Qt.Key_X: "x", Qt.Key_F: "social", Qt.Key_G: "switchGame", Qt.Key_Q: "prev", Qt.Key_E: "next",
        Qt.Key_PageUp: "chapterPrev", Qt.Key_PageDown: "chapterNext", Qt.Key_F8: "offers", Qt.Key_F7: "progress"}
KEYS = {int(k): v for k, v in KEYS.items()}   # by number: an unknown key (any layout's letter) is no ValueError
TICK_MS = 16
# Windows' CJK fonts first (unchanged order), then the Linux ones Wine/Proton list (make_engine)
CJK_FALLBACKS = ["Yu Gothic UI", "Malgun Gothic", "Noto Sans CJK JP", "Noto Sans CJK KR", "Source Han Sans",
                 "Noto Sans JP", "Noto Sans KR"]
CTRL, SHIFT, ALT = int(Qt.ControlModifier.value), int(Qt.ShiftModifier.value), int(Qt.AltModifier.value)
# Ctrl+letter edits by the letter Qt reports, the control character Windows types (Ctrl+V = \x16 on every layout) or,
# for a non-Latin layout's letter, the key's position (PC scan code): a Russian or Greek layout's Ctrl+V still pastes.
EDIT_LETTERS = {"paste": (int(Qt.Key_V), "\x16", 0x2F), "copy": (int(Qt.Key_C), "\x03", 0x2E),
                "cut": (int(Qt.Key_X), "\x18", 0x2D), "select_all": (int(Qt.Key_A), "\x01", 0x1E)}
EDIT_KEYS = {(int(Qt.Key_Insert), SHIFT): "paste", (int(Qt.Key_Insert), CTRL): "copy", (int(Qt.Key_Delete), SHIFT): "cut"}


def edit_shortcut(key, text, modifiers, scan):
    """-> "paste" / "copy" / "cut" / "select_all" / None for one key press."""
    modifiers = int(modifiers) & (CTRL | SHIFT | ALT)
    if (int(key), modifiers) in EDIT_KEYS:
        return EDIT_KEYS[(int(key), modifiers)]
    if not modifiers & CTRL or modifiers & ALT:   # Ctrl+Alt = AltGr: a typed character (@, {, ...)
        return None
    latin = int(Qt.Key_A) <= int(key) <= int(Qt.Key_Z)
    for edit, (letter, control, position) in EDIT_LETTERS.items():
        if int(key) == letter or text == control or (not latin and (int(scan) & 0xFF) == position):
            return edit
    return None


def click(nav, action, method, *args):
    """A mouse click on nav: the same menu sound as the pad's press (nav_sound.Sound.sounded)."""
    if isinstance(nav, Nav):
        nav.sounded(action, getattr(nav, method), *args)
    else:
        getattr(nav, method)(*args)


def real_audio():
    """Menu sounds reach the speakers only in a real window: never offscreen (tests) or with OPENRECOMP_UI_SOUND=0."""
    if os.environ.get("OPENRECOMP_UI_SOUND") == "0" or QGuiApplication.instance() is None:
        return False
    try:
        return QGuiApplication.platformName() not in ("offscreen", "minimal")
    except RuntimeError:
        return False


def system_reduced_motion():
    """Read Windows' client-area animation preference; never change it."""
    if os.name != "nt":
        return False
    try:
        enabled = ctypes.c_int(1)
        return bool(ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(enabled), 0)
                    and not enabled.value)
    except (AttributeError, OSError):
        return False


def native_picker_available():
    """The Explorer dialog needs a real Windows desktop: never offscreen (tests) or with OPENRECOMP_NATIVE_PICKER=0."""
    if os.name != "nt" or os.environ.get("OPENRECOMP_NATIVE_PICKER") == "0":
        return False
    try:
        return QGuiApplication.platformName() == "windows"
    except RuntimeError:
        return False


def picker_dirs(config):
    """The last folder per kind of file (".iso", ".pkg", ...) and for folders; anything else in the config is dropped."""
    dirs = config.get("picker_dirs")
    if not isinstance(dirs, dict):
        return {}
    return {k: v for k, v in dirs.items() if isinstance(k, str) and isinstance(v, str) and len(k) <= 16 and v}


SYSTEM_CJK_FILES = ("YuGothM.ttc", "YuGothR.ttc", "malgun.ttf", "meiryo.ttc", "msgothic.ttc")


def load_system_cjk_fonts(fonts_dir=None):
    """Language names (日本語, 한국어) must always show. When the font database lists none of the CJK families the
    substitution names (a window system that exposes no system fonts to Qt, a stripped Windows), load Windows' own
    Japanese and Korean fonts from its Fonts folder -- read at run time, never shipped -- and substitute those.
    -> the family names loaded (empty on a normal PC)."""
    have = set(QFontDatabase.families())
    if any(family in have for family in CJK_FALLBACKS):
        return []
    fonts_dir = fonts_dir or os.path.join(os.environ.get("WINDIR") or r"C:\Windows", "Fonts")
    loaded = []
    for name in SYSTEM_CJK_FILES:
        path = os.path.join(fonts_dir, name)
        if os.path.isfile(path):
            ident = QFontDatabase.addApplicationFont(path)
            loaded += [f for f in QFontDatabase.applicationFontFamilies(ident) if f not in loaded] if ident >= 0 else []
    if loaded:
        for family in ("Big Shoulders", "IBM Plex Sans"):
            QFont.insertSubstitutions(family, loaded)
    return loaded


def load_games(config):
    from .playtime import shared_store

    manifests, problems = mf.load_all()
    games = [Game(m, adapters.make(m, config)) for m in manifests]
    # A manifest game with "shelf": "found" shows only on a PC that has it (games/tag2.json: no tile for everyone),
    # unless its adapter says otherwise (TAG2: the player switched its tile on to install it)
    games = [g for g in games if g.m.get("shelf") != "found" or g.a.shelf_visible()]
    playtime_store = shared_store()
    for game in games:
        game.a.playtime_store = playtime_store
        # T4 Online may offer a T5DR remembered login (one account for both); each adapter decides what it reads.
        game.a.account_peers = tuple(other.a for other in games if other is not game)
    problems += [g.a.problem for g in games if g.a.problem]
    return games, problems


class Backend(QObject, GameSetupBackend):
    viewChanged = Signal()

    def __init__(self, launch_env=None, parent=None, windowed=False, direct=False):
        """direct: started with --offline GAME (the game starts at once: nothing may stand in front of it)."""
        super().__init__(parent)
        self.config = mf.load_config()
        self._library = None
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(200)
        self._save_timer.timeout.connect(self._flush_config)
        self._config_pending = False
        self._library_results = queue.Queue()
        self._library_work = None
        self._game_offers = {}
        self._game_updaters = {}
        games, problems = load_games(self.config)
        self._setup_init()
        self.choose_file = file_dialog.choose     # (owner, title, kind, filters, start) -> path; tests put a fake here
        self._native_queued = False
        self._native_open = False
        self.sounds = ui_sound.UiSounds(enabled=self.config.get("ui_sounds", ui_sound.DEFAULT_ON) is not False,
                                        volume=self.config.get("ui_sound_volume", ui_sound.DEFAULT_VOLUME),
                                        output=None if real_audio() else ui_sound.NullOutput())
        self.nav = Nav(games, on_quit=self._quit, install=self._install, launch_env=launch_env,
                       native_picker=native_picker_available(), picker_dirs=picker_dirs(self.config),
                       on_picker_dir=self._save_picker_dir,
                       online_prefs=self.config.get("online_prefs"), on_online_prefs=self._save_online_prefs,
                       language=self.config.get("language"), on_language=self._save_language,
                       last_game=self.config.get("last_game"), on_game=self._save_game,
                       fullscreen=self.config.get("fullscreen", True) and not windowed,
                       reduced_motion=self.config.get("reduced_motion", False), on_preferences=self._save_preferences,
                       text_size=self.config.get("text_size", 100), high_contrast=self.config.get("high_contrast", False),
                       on_accessibility=self._save_accessibility,
                       colours=self.config.get("colours"), on_colours=self._save_colours,
                       on_update_check=self._check_updates, on_update_install=self._install_update,
                       on_game_preview=self._preview_game, on_game_accept=self._accept_game,
                       on_game_remove=self._remove_game, on_game_update_check=self._check_game_update,
                       on_game_update_install=self._install_game_update,
                       ui_sounds=self.sounds.enabled, ui_sound_volume=self.sounds.volume, on_ui_sound=self._save_ui_sound,
                       **self._setup_kwargs())
        times = self.config.get("build_times")
        self.nav.build_history = {k: v for k, v in times.items() if isinstance(v, dict)} if isinstance(times, dict) else {}
        self.nav.on_build_history = self._save_build_history      # the Build page's "about N min left" next time
        self.nav.on_adapter_config = self._save_config            # e.g. the one-time T5DR folder notice
        self.nav.on_uninstall = self._uninstall                   # Settings > Uninstall OpenRecomp completely
        self.nav.on_launcher = self._launcher_action              # the launcher's own Settings page (nav_launcher.py)
        style = self.config.get("prompt_style")
        self.nav.prompt_style = style if style in launcher_prefs.PROMPT_STYLES else "auto"
        self.updates = UpdateService(busy=self._update_activity, quit=self._quit_for_update, ask_restart=True,
                                     lobby=self._in_lobby, programs=self._other_programs,
                                     log=lambda text: mf.log_line("launcher update: " + text),
                                     prereleases=lambda: bool(self.config.get("game_prereleases")))
        self.nav.on_update_test = self._take_test_update          # "up to date -- test version X available"
        self.nav.on_update_cancel = self._cancel_update           # Back / Esc / B / Cancel in the update window
        self.nav.on_update_apply = lambda: self.updates.apply()   # "Restart to finish"
        self._offered_update = False
        self._update_phase = "idle"
        if problems:
            self.nav.say(problems[0], 8)
        try:
            result = updater.update_result(self.updates.root)
        except (OSError, ValueError, TypeError):
            result = None
        try:                                                    # tidying up never hides the result
            updater.release_stale_lock(self.updates.root)       # a helper killed mid-way must not block updates
            updater.clean_finished(self.updates.root)
        except (OSError, ValueError, TypeError):
            pass
        status = result.get("status") if result else ""
        reason = result.get("reason") if result else ""
        reason = reason if reason in ("launcher_open", "program_open", "verify", "files", "other") else ""
        if result:                    # the helper's answer, with its reason, for a problem report
            version = result.get("version") if updater.version_key(result.get("version")) else ""
            mf.log_line("launcher update: the helper's result for %s: %s%s"
                        % (version or "?", status, " (%s)" % reason if reason else ""))
        if status == "updated" and result.get("version") == updater.local_version(self.updates.root):
            self.nav.say(i18n.message("updates.updated", version=i18n.literal(result["version"])), 8)
        elif status == "recovery_required":
            self.nav.say("@updates.recovery", 20)
        elif status in ("rolled_back", "unchanged") and direct:
            # --offline GAME: the game starts at once and nothing may block it, so only the message
            self.nav.say("@updates.rolled_back" if status == "rolled_back" else "@updates.failed", 12)
        elif status in ("rolled_back", "unchanged"):
            self.nav.update_failed_ask(status, reason)     # a dialog that stays: why, nothing changed, what now
        self.pads = None
        self._pad_root = None
        self._load_pads(games)
        self.window = None
        self._view = {}
        self._was_running = False
        self._was_building = False
        self._was_sourcing = False
        self._last_hero = {}
        self._last_status = {}
        self._last_build = {}
        self._last_prerequisites = {}
        self._system_reduced_motion = system_reduced_motion()
        self._slow = 0.0
        self._model_elapsed = 0.0
        wordmark = os.path.join(UI_DIR, "assets", "logo-wordmark.svg")
        self._wordmark = QUrl.fromLocalFile(wordmark).toString() if os.path.isfile(wordmark) else ""
        self.refresh()
        self.timer = QTimer(self)
        self.timer.setInterval(TICK_MS)
        self.timer.timeout.connect(self._tick)
        self.timer.start()
        self._background_timer = QTimer(self)
        self._background_timer.setInterval(250)
        self._background_timer.timeout.connect(self._background_tick)
        self.stall = stall.from_env()      # OPENRECOMP_STALL_LOG: log every time the window stood still
        if self.stall is not None:
            self._heart = QTimer(self)
            self._heart.setInterval(10)
            self._heart.timeout.connect(self.stall.beat)
            self._heart.start()

    @property
    def library(self):
        if self._library is None:
            from .game_library import Library
            self._library = Library(self.config)
        return self._library

    def _update_activity(self, allow_lobby=False, strict=False):
        """What a restart of the launcher would break right now, as a word for the log ("game:t4", "build:t5dr",
        "online:t4", "room:t5dr", "library", ...: a kind and a game id, never a name), or "" when nothing does.
        Logged in to a lobby is no activity (0.1.4 for game installs; 0.1.11 for the launcher's own update, which
        waited for ever behind a remembered login): only a request in flight, a search, a match, a game start or a
        lobby room is (nav_drawer.lobby_activity).
        allow_lobby: game installs/updates run in a lobby room too. strict: logged in counts (the uninstall)."""
        work = getattr(self, "_library_work", None)
        if work is not None:
            gid = work[2] if isinstance(work, tuple) and len(work) > 2 else ""
            return "library:" + gid if gid else "library"
        if getattr(self, "_setup_busy", lambda: False)():
            return setup_activity(getattr(getattr(self, "_setup", None), "state", {})) or "install"
        if self.nav.binding_active() or getattr(self.nav, "overlay", None) == "binding":
            gid = getattr(getattr(self.nav, "binding_game", None), "id", "")
            return "controls:" + gid if gid else "controls"
        for game in self.nav.games:
            adapter, gid = game.a, str(getattr(game, "id", ""))
            if adapter.running():
                return "game:" + gid
            if adapter.build_state().get("running"):
                return "build:" + gid
            if adapter.source_state().get("running"):
                return "import:" + gid
            if adapter.support_state().get("running"):
                return "report:" + gid
            online = lobby_activity(adapter.online_state(), allow_lobby, strict)
            if online:
                return online + ":" + gid
        return ""

    def _update_busy(self, allow_lobby=False, strict=False):
        return bool(Backend._update_activity(self, allow_lobby, strict))

    def _in_lobby(self):
        """Logged in to a game's lobby: an update that waited for a match asks again instead of restarting."""
        return any(g.a.online_state().get("phase", "offline") not in ONLINE_IDLE for g in self.nav.games)

    def _other_programs(self):
        """Other programs running from the launcher's own folder: a second window, one of its tools. A test run
        never walks the PC's processes (its own Python may live in the checkout): tests pass their own."""
        return () if safety.testing() else updater.running_programs(self.updates.root)

    def _quit_for_update(self):
        self._quit(for_update=True)

    def _quit(self, for_update=False):
        if getattr(self, "_save_timer", None) is not None and self._save_timer.isActive():
            self._flush_config()
        stores = {getattr(g.a, "playtime_store", None) for g in getattr(getattr(self, "nav", None), "games", [])}
        for store in stores - {None}:
            store.checkpoint()
        if for_update:
            # The helper is waiting. Protect the saves above, then cover even a hang in Qt shutdown.
            exit_watchdog()
        if self.window is not None:
            self.window.setProperty("allowClose", True)
        QGuiApplication.quit()

    registry = None                       # tests put a fake registry layer here (launcher_prefs.WinRegistry)
    folder_opener = None                  # ... and a fake "open this folder"

    def _launcher_action(self, action, value):
        """The launcher's own Settings page: "get" -> what it shows; "startup" (bool), "prompt_style" (str), "open_data".
        Only per-user things: the Run key of this user, config.json, the data folder."""
        if action == "get":
            return dict(startup=launcher_prefs.startup_enabled(self.registry) if launcher_prefs.available() or self.registry else None,
                        data_dir=launcher_prefs.data_dir(), prompt_style=self.nav.prompt_style)
        if action == "startup":
            ok = launcher_prefs.set_startup(bool(value), self.registry)
            if ok:
                self.config["start_with_windows"] = bool(value)
                self._save_config()
            return ok
        if action == "prompt_style":
            self.config["prompt_style"] = value if value in launcher_prefs.PROMPT_STYLES else "auto"
            self._save_config()
            return True
        if action == "open_data":
            return launcher_prefs.open_folder(launcher_prefs.data_dir(), self.folder_opener)
        return None

    def _uninstall(self, action, keep_saves):
        """"plan": what a complete uninstall removes (nothing touched); "run": do it and close the launcher. No
        settings are saved after that (they would make %LOCALAPPDATA%\\OpenRecomp again)."""
        from . import uninstall
        if action == "plan":
            return uninstall.plan(self.config)
        if self._update_busy(strict=True):          # as strict as ever: also not while only logged in to a lobby
            self.nav.say("@uninstall.busy", 8)
            return None
        self._uninstalled = True
        timer = getattr(self, "_save_timer", None)
        if timer is not None:
            timer.stop()
        self._config_pending = False
        if launcher_prefs.startup_enabled(self.registry):
            launcher_prefs.set_startup(False, self.registry)      # no Run entry left pointing at a removed launcher
        result = uninstall.execute(uninstall.plan(self.config), keep_saves=bool(keep_saves))
        if self.window is not None:
            self.window.setProperty("allowClose", True)
        QGuiApplication.quit()
        return result

    def _check_updates(self):
        if self.updates.state["phase"] == "idle" and self.nav.update_retry:
            self._auto_check_updates()      # Try again during startup waits for the game checks too
            return
        self.updates.quiet = False          # the player asked: a quiet check that still runs answers aloud too
        self.updates.check()

    def _auto_check_updates(self):
        """A few seconds after the start (with the games' check): an offer appears, nothing is said otherwise.
        While something else is busy (the games' own check started at the same moment, a build, an online
        match; not a lobby login alone) it waits and runs once that is over (_poll_updates)."""
        if self.updates.state.get("phase") != "idle":
            self._auto_update_pending = False
        elif self._update_busy():
            self._auto_update_pending = True
        else:
            self._auto_update_pending = False
            self.updates.check(quiet=not getattr(self.nav, "update_retry", False))

    def _take_test_update(self):
        if self.updates.take_test():
            self.nav.update_state = dict(self.updates.state)
            return True
        return False

    def _install_update(self):
        if not self.updates.install():
            self.nav.say("@updates.busy")
            return False
        return True

    def _cancel_update(self):
        return self.updates.cancel()

    def _poll_updates(self):
        if getattr(self, "_auto_update_pending", False):
            self._auto_check_updates()
        changed = self.updates.poll()
        state = dict(self.updates.state)
        if state != self.nav.update_state:
            changed = True                    # progress moves the window and the Quick access row
        self.nav.update_state = state
        phase = self.updates.state["phase"]
        if phase != self._update_phase:
            changed = True
            self._update_phase = phase
            if phase == "cancelled":
                self.nav.say("@updates.cancelled", 8)
            elif phase in ("current", "unconfigured", "error") and not self.updates.quiet:
                key = "failed" if phase == "error" else phase
                reason = self.updates.state.get("reason", "") if phase == "error" else ""
                self.nav.say({"network": "@updates.err_network", "verify": "@updates.err_verify",
                              "space": "@updates.err_space"}.get(reason, "@updates." + key), 8)
        wait = self.updates.state.get("wait", "") if phase == "waiting" else ""
        if wait != getattr(self, "_update_wait", ""):
            self._update_wait = wait
            if wait:                          # after "Restart now": it does not restart yet, and why
                self.nav.say("@updates.waiting_program" if wait == "program" else "@updates.waiting", 15)
                changed = True
        close = getattr(self.nav, "poll_update", None)
        if close is not None and close():
            changed = True
        # An update found in the background is a line on the home screen and in Quick access, never a dialog
        # that appears by itself (it asks when the player presses Update).
        return changed

    def _library_blocked(self):
        """A library job waits for builds, games, installs and searches; a lobby login alone does not (Nav.set_games
        keeps every unchanged game logged in)."""
        if getattr(self, "_setup_busy", lambda: False)():
            return True
        return not self.nav.can_reload_games()

    def _library_job(self, kind, operation, game_id=""):
        if self._library_work is not None or self._library_blocked():
            return "@library.busy"
        request = self.nav.library_request
        self._library_work = (kind, request, game_id)
        self.nav.library_busy = True

        def work():
            try:
                result, failed = operation(), False
            except Exception:  # noqa: BLE001 -- never expose local paths or network response text
                result, failed = None, True
            self._library_results.put((kind, request, game_id, result, failed))

        try:
            threading.Thread(target=work, daemon=True).start()
        except Exception:  # noqa: BLE001 -- a missing worker must leave navigation usable
            self._library_work = None
            self.nav.library_busy = False
            return "@library.failed"
        return "@library.loading"

    def _preview_game(self, source):
        from .game_library import local_game_folder
        if self._library_work is not None or self._library_blocked():
            return "@library.busy"
        known = local_game_folder(source, self.nav.games)
        if known is not None:
            manifest, root = known
            game = self.nav.game_by_id(manifest["id"])
            previous = copy.deepcopy(self.config)
            try:
                if game is None:
                    from .adapters.manifest_game import set_folder
                    message = set_folder(manifest, self.config, root)
                else:
                    message = game.a.set_source("folder", root)
                if message == "reload":
                    message = self._install(None)
                elif game is not None:
                    state = game.a.source_state()
                    if state.get("id") == "folder" and (state.get("running") or state.get("result")):
                        self.nav.source_checks[game.id] = game
            except Exception:  # noqa: BLE001 -- a failed folder check stays in the add-game flow
                self.config.clear()
                self.config.update(previous)
                message = "@library.failed"
            return dict(known_game=manifest["id"], message=message)
        return self._library_job("preview", lambda: self.library.preview(source))

    def _reload_library(self):
        games, problems = load_games(self.config)
        if not self.nav.set_games(games):
            return "@library.busy"
        self._load_pads(games)
        return problems[0] if problems else "@library.saved"

    def _accept_game(self, preview):
        if not self.nav.can_reload_games():
            return "@library.busy"
        try:
            self.library.accept(preview)
            self._game_offers.clear()
            self._game_updaters.clear()
            return self._reload_library()
        except Exception:  # noqa: BLE001 -- registration errors use the selected language
            return "@library.failed"

    def _remove_game(self, game_id):
        if not self.nav.can_reload_games():
            return "@library.busy"
        try:
            self.library.remove(game_id)
            self._game_offers.pop(game_id, None)
            self._game_updaters.pop(game_id, None)
            return self._reload_library()
        except Exception:  # noqa: BLE001 -- game folders and their data are never removed
            return "@library.failed"

    def _check_game_update(self, game_id):
        if self._library_work is not None:
            return "@library.busy"
        game = self.nav.game_by_id(game_id)
        if game is None or game.m.get("adapter") != "generic":
            return "@library.failed"
        manifest = copy.deepcopy(game.m)
        from .game_updates import GameUpdates
        service = GameUpdates(copy.deepcopy(self.config))
        self._game_updaters[game_id] = service
        return self._library_job("check", lambda: service.check(manifest), game_id)

    def _install_game_update(self, game_id):
        if self._library_work is not None:
            return "@library.busy"
        game = self.nav.game_by_id(game_id)
        offer = self._game_offers.get(game_id)
        if game is None or offer is None or game.m.get("adapter") != "generic":
            return "@library.failed"
        manifest = copy.deepcopy(game.m)
        service = self._game_updaters.get(game_id)
        if service is None:
            return "@library.failed"
        service.config = copy.deepcopy(self.config)

        def install():
            root = service.install(manifest, offer)
            return dict(root=root, version=offer["version"])

        return self._library_job("install", install, game_id)

    def _poll_library(self):
        try:
            kind, request, game_id, result, failed = self._library_results.get_nowait()
        except queue.Empty:
            return False
        self._library_work = None
        self.nav.library_busy = False
        if failed:
            self.nav.fail_game_request(request=request)
        elif kind == "preview":
            self.nav.complete_game_preview(result, request=request)
        elif kind == "check":
            if request == self.nav.library_request:
                self._game_offers[game_id] = result
                self.nav.complete_game_update(result, request=request)
        elif kind == "install":
            # Extraction is already complete in a separate version directory. Publish
            # the new root only on this thread, preserving unrelated live preferences.
            previous = copy.deepcopy(self.config)
            self.config.setdefault("roots", {})[game_id] = result["root"]
            self.config.setdefault("game_versions", {})[game_id] = result["version"]
            try:
                mf.save_config(self.config)
            except Exception:  # noqa: BLE001 -- keep the previous registration on save failure
                self.config.clear()
                self.config.update(previous)
                self.nav.say("@library.failed")
                return True
            try:
                self._game_offers.pop(game_id, None)
                self._game_updaters.pop(game_id, None)
                self.nav.say(self._reload_library())
            except Exception:  # noqa: BLE001 -- the saved registration must stay in sync with disk
                self.nav.say("@library.failed")
        return True

    def _save_config(self):
        timer = getattr(self, "_save_timer", None)
        if timer is not None:
            self._config_pending = True
            timer.start()
        else:
            Backend._flush_config(self)

    def _flush_config(self):
        if getattr(self, "_uninstalled", False):
            return
        timer = getattr(self, "_save_timer", None)
        if timer is not None:
            if not self._config_pending:
                return
            self._config_pending = False
            timer.stop()
        try:
            mf.save_config(self.config)
        except (OSError, ValueError):
            self.nav.say("@preferences.save_failed", 8)
            if timer is not None:
                self.refresh()

    def _save_language(self, language):
        self.config["language"] = language
        self._save_config()

    def _save_game(self, game_id):
        self.config["last_game"] = game_id
        self._save_config()

    def _save_build_history(self, game_id, history):
        times = self.config.get("build_times")
        self.config["build_times"] = dict(times if isinstance(times, dict) else {}, **{game_id: history})
        self._save_config()

    def _save_online_prefs(self, prefs):
        self.config["online_prefs"] = prefs
        self._save_config()

    def _save_picker_dir(self, key, folder):
        dirs = picker_dirs(self.config)
        dirs[key] = folder
        self.config["picker_dirs"] = dirs
        self._save_config()

    def _queue_native(self):
        """A mouse or keyboard press asked for a file: the Explorer dialog opens once this press is handled."""
        if self.nav.pending_native is None or self._native_queued or self._native_open:
            return
        self._native_queued = True
        QTimer.singleShot(0, self._run_native)

    def _run_native(self):
        self._native_queued = False
        request = self.nav.native_request()
        if request is None or self._native_open:
            return
        owner = 0
        try:
            owner = int(self.window.winId()) if self.window is not None else 0
        except (AttributeError, RuntimeError, TypeError, ValueError):
            owner = 0
        self.nav.release("confirm")
        self._native_open = True
        try:
            path = self.choose_file(owner, request["title"], request["kind"], request["filters"], request["start"])
        except Exception:  # noqa: BLE001 -- no dialog on this PC: the launcher's own list does the same job
            path = None
        finally:
            self._native_open = False
        if self.pads is not None:
            self.pads.suppress()          # a button held while the dialog was open is not a launcher press
        if path is None:
            self.nav.native_failed(request)
        else:
            self.nav._guard(self.nav.native_result, request, path)
        self.refresh()

    def _save_preferences(self, fullscreen, reduced_motion):
        self.config.update(fullscreen=fullscreen, reduced_motion=reduced_motion)
        self._save_config()
        if self.window is not None:
            changed = self.window.property("wantFull") != fullscreen
            self.window.setProperty("wantFull", fullscreen)
            if changed and not self.window.windowState() & Qt.WindowMinimized:
                self.window.showFullScreen() if fullscreen else self.window.showNormal()

    def _save_accessibility(self, text_size, high_contrast):
        self.config.update(text_size=text_size, high_contrast=bool(high_contrast))
        self._save_config()

    def _save_colours(self, colours):
        self.config.update(colours=colours)
        self._save_config()

    def _save_ui_sound(self, on, volume):
        self.config.update(ui_sounds=bool(on), ui_sound_volume=ui_sound.clean_volume(volume))
        self.sounds.configure(on, volume)
        self._save_config()

    def _sound_active(self):
        """Menu sounds only while the player looks at the launcher: its window in front, no game running."""
        if any(g.a.running() for g in self.nav.games):
            return False
        if self.window is None:
            return True
        try:
            return bool(self.window.isActive()) and not self.window.windowState() & Qt.WindowMinimized
        except (AttributeError, RuntimeError):
            return False

    def _play_sound(self):
        name = self.nav.take_sound()
        try:
            active = Backend._sound_active(self)
            game = getattr(self.nav, "game", None)
            self.sounds.set_theme(game.m.get("adapter", "") if game is not None else "")
            self.sounds.play(name, active=active)
        except Exception:  # noqa: BLE001 -- a sound never breaks the screen
            pass

    def _load_pads(self, games):
        t5 = next((g.a for g in games if g.id == "t5dr" and g.a.found()), None)
        root = os.path.normcase(os.path.realpath(t5.root)) if t5 is not None else ""
        if self.pads is not None:
            if root == self._pad_root:
                self.pads.suppress()
                return
            self.pads.forget()
        readers = [XInputReader(), HidPlayStationReader()]
        if t5 is not None:
            readers.append(PlayStationReader(t5.root))
        self.pads = Pads(readers)
        self._pad_root = root
        self.pads.suppress()

    def direct_offline(self, name=""):
        notice = self.nav.toast
        started = self.nav.direct_offline(name)
        if notice in ("@updates.failed", "@updates.rolled_back") and self.nav.toast != notice:
            self.nav.say(i18n.message("updates.home_join", hint=self.nav.toast, line=notice), 12)
        self.refresh()
        return started

    def _install(self, path):
        """path = a player's manifest; None = a game's folder was chosen. Both: load the games again."""
        if not self.nav.can_reload_games():
            return "@library.busy"
        message = ""
        if path:
            try:
                m = mf.install(path)
                message = i18n.message("manifest_installed", name=m["title"])
            except mf.ManifestError as e:
                return str(e)
        else:
            mf.save_config(self.config)
            message = "@folder_saved"
        games, problems = load_games(self.config)
        if not self.nav.set_games(games):
            return "@library.busy"
        self._load_pads(games)
        return problems[0] if problems else message

    @Property("QVariant", notify=viewChanged)
    def view(self):
        return self._view

    def refresh(self):
        self._copy_pending()
        if getattr(self.nav, "pending_url", None):
            self._open_pending()
        if getattr(self.nav, "pending_native", None) is not None:
            self._queue_native()
        if getattr(self, "sounds", None) is not None:
            Backend._play_sound(self)
        previous = getattr(self, "_view", None)
        self.nav.system_reduced_motion = getattr(self, "_system_reduced_motion", False)
        self._view = self.nav.view()
        self._view["gameRunning"] = any(g.a.running() for g in getattr(self.nav, "games", []))
        if getattr(self.nav, "pending_attention", False):
            self.nav.pending_attention = False
            Backend._offer_attention(self)
        if not hasattr(self, "_wordmark"):
            wordmark = os.path.join(UI_DIR, "assets", "logo-wordmark.svg")
            self._wordmark = QUrl.fromLocalFile(wordmark).toString() if os.path.isfile(wordmark) else ""
        self._view["wordmark"] = self._wordmark
        if self._view != previous:
            self.viewChanged.emit()
            Backend._announce_view(self, previous)

    def _offer_attention(self):
        """Flash an inactive launcher; the game keeps OS focus and its own notification panel."""
        window = getattr(self, "window", None)
        if window is None or any(g.a.running() for g in self.nav.games):
            return
        try:
            if not window.isActive():
                window.alert(0)
        except (AttributeError, RuntimeError):
            pass

    def _announce_view(self, previous):
        """One polite announcement for a result or phase; elapsed clocks and selection never speak."""
        window = getattr(self, "window", None)
        if window is None or not QAccessible.isActive():
            return
        before = previous or {}
        current = self._view
        message = current.get("toast") if current.get("toast") != before.get("toast") else ""
        online, old_online = current.get("online") or {}, before.get("online") or {}
        if not message and before and online.get("phase") and online.get("phase") != old_online.get("phase"):
            message = online.get("message") or (online.get("find") or {}).get("message") or online.get("title")
        if not message and online.get("phase") in ("error", "kicked", "result", "result_sent") and online.get("message") != old_online.get("message"):
            message = online.get("message")
        if not message:
            offers = current.get("globalOffers") or []
            old_ids = {row.get("identity") for row in before.get("globalOffers") or []}
            incoming_offer = next((row for row in offers if row.get("identity") not in old_ids), None)
            if incoming_offer:
                message = ". ".join(str(incoming_offer.get(key) or "") for key in ("title", "name", "rank"))
        if not message:
            incoming = (online.get("find") or {}).get("incoming") or {}
            old_incoming = (old_online.get("find") or {}).get("incoming") or {}
            if incoming.get("text") != old_incoming.get("text"):
                message = incoming.get("text")
        if not isinstance(message, str) or not message.strip():
            return
        event = QAccessibleAnnouncementEvent(window, message)
        event.setPoliteness(QAccessible.AnnouncementPoliteness.Polite)
        QAccessible.updateAccessibility(event)

    def _open_pending(self):
        """nav.pending_url (the OpenRecomp-FGC Discord) in the default browser."""
        url = getattr(self.nav, "pending_url", None)
        if not url:
            return
        self.nav.pending_url = None
        self.opened_urls = getattr(self, "opened_urls", []) + [url]      # (tests read it)
        if QGuiApplication.platformName() in ("offscreen", "minimal"):
            return                              # tests: never a real browser
        try:
            from PySide6.QtGui import QDesktopServices
            opened = QDesktopServices.openUrl(QUrl(url))
        except (ImportError, AttributeError, RuntimeError):
            opened = False
        if not opened:
            self.nav.say(i18n.message("community.open_failed", url=i18n.literal(url)), 10)

    def _copy_pending(self):
        text = getattr(self.nav, "pending_clipboard", None)
        if text is None:
            return
        self.nav.pending_clipboard = None
        try:
            QGuiApplication.clipboard().setText(text)
        except (AttributeError, RuntimeError):
            self.nav.say("@t4.tools.copy_failed")

    def _in_front(self):
        if self.window is None:
            return True
        if getattr(self, "_input_active", None) is not None:
            return self._input_active
        return (self.window.isVisible() and not self.window.windowState() & Qt.WindowMinimized
                and (self.window.isActive() or os.environ.get("OPENRECOMP_PAD_ALWAYS") == "1"))

    def _sync_timers(self):
        running = any(g.a.running() for g in self.nav.games)
        return_pad = any(game_kinds.return_chord(g.m) and g.a.running() for g in self.nav.games)
        visible = self.window is None or (self.window.isVisible() and not self.window.windowState() & Qt.WindowMinimized)
        self._input_active = visible and (self.window is None or self.window.isActive()
                                         or os.environ.get("OPENRECOMP_PAD_ALWAYS") == "1")
        if (not visible or running or self.window is not None and not self.window.isActive()) and getattr(self, "sounds", None):
            self.sounds.silence()
        foreground = return_pad or visible and not running
        self.timer.start() if foreground else self.timer.stop()
        self._background_timer.stop() if foreground else self._background_timer.start()

    def _background_tick(self):
        self._tick(0.25)
        self._sync_timers()

    def _tick(self, dt=None):
        now = time.monotonic()
        if dt is None:          # the real time since the last tick: holding a button takes as long on a slow PC as on a fast one
            dt = min(0.25, max(TICK_MS / 1000.0, now - (getattr(self, "_tick_at", None) or now)))
        self._tick_at = now
        running = any(g.a.running() for g in self.nav.games)
        if any(game_kinds.return_chord(g.m) and g.a.running() for g in self.nav.games):
            if self.pads.return_requested(dt):
                self.nav.act("returnGame", device=self.pads.kind)
        else:
            self.pads.reset_return()
        active = self._in_front() and not running
        if not active:
            self.nav.release("confirm")
        elapsed = getattr(self, "_model_elapsed", 0.1) + dt
        fast = bool(getattr(self.nav, "holding", None) or getattr(self.nav, "toast", ""))
        changed = False
        if elapsed >= 0.1 or fast:
            self._model_elapsed = 0.0
            changed = self.nav.tick(elapsed)
            changed = self._poll_updates() or changed
            if getattr(getattr(self, "updates", None), "applying", False):
                return          # the helper started: do not launch queued work or process another pad action
            if hasattr(self, "_poll_setup"):
                changed = self._poll_setup(elapsed) or changed
            if hasattr(self, "_poll_library"):
                changed = self._poll_library() or changed
        else:
            self._model_elapsed = elapsed
        running = any(g.a.running() for g in self.nav.games)
        active = active and not running
        capturing = self.nav.binding_active()
        if capturing:
            self.pads.suppress()
        changed = self.nav.poll_tools(active=active) or changed
        if active and not capturing:
            for action, edge in self.pads.poll():
                self.nav.pad_kind = self.pads.kind
                changed = True
                if edge == "down":
                    self.nav.act(action, device=self.pads.kind)
                    if self.nav.binding_active():
                        self.pads.suppress()
                        break
                else:
                    self.nav.release(action)
        elif not active:
            self.pads.forget()
        self._slow += dt
        if self._slow >= 0.5:                 # game ended, build moved on, a picture got ready
            self._slow = 0.0
            changed = self._slow_changes(running) or changed
        if changed:
            self.refresh()

    def _slow_changes(self, running):
        changed = False
        reduced_motion = system_reduced_motion()
        if reduced_motion != getattr(self, "_system_reduced_motion", False):
            self._system_reduced_motion = reduced_motion
            changed = True
        from .living_background import background_view
        game = getattr(self.nav, "game", None)
        if getattr(self.nav, "screen", "") == "start":
            ids = self.nav.tile_ids()
            game = self.nav.game_by_id(ids[min(self.nav.start_focus, len(ids) - 1)])
        scene = background_view(game.a, game.m.get("adapter", ""),
                                reduced_motion=getattr(self.nav, "reduced_motion", False) or reduced_motion) if game else {}
        if scene != getattr(self, "_view", {}).get("livingBackground", {}):
            changed = True
        if running != self._was_running:
            self._was_running = running
            changed = True
            if self.window is not None:
                if running:
                    self.window.showMinimized()
                else:
                    self.window.showFullScreen() if self.window.property("wantFull") else self.window.showNormal()
                    self.window.requestActivate()
        building = any(g.a.build_state()["running"] for g in self.nav.games if g.a.found())
        if building or building != self._was_building:
            self._was_building = building
            changed = True
        sourcing = any(g.a.source_state().get("running") for g in self.nav.games)
        if sourcing or sourcing != getattr(self, "_was_sourcing", False):
            self._was_sourcing = sourcing
            changed = True
        for g in self.nav.games:
            if getattr(g.a, "config_dirty", False):       # a verified ISO, a build to continue after a restart
                g.a.config_dirty = False
                self._save_config()
            # A short run, final build result or tool check can finish between polls.
            for method, cache_name in (("status", "_last_status"), ("build_state", "_last_build"),
                                       ("prerequisites", "_last_prerequisites"),
                                       ("prerequisite_install_state", "_last_tool_install")):
                cache = getattr(self, cache_name, None)
                if cache is None:
                    cache = {}
                    setattr(self, cache_name, cache)
                snapshot = getattr(g.a, method)()
                if snapshot != cache.get(g.id):
                    cache[g.id] = snapshot
                    changed = True
            playtime = getattr(g.a, "playtime", None)
            if playtime is not None:
                cache = self.__dict__.setdefault("_last_playtime", {})
                snapshot = playtime()
                snapshot = {**snapshot, **{key: int(snapshot.get(key, 0) // 60)
                                          for key in ("offline_seconds", "online_seconds")}}
                if snapshot != cache.get(g.id):
                    cache[g.id] = snapshot
                    changed = True
            hero = g.a.hero()
            if hero != self._last_hero.get(g.id):
                self._last_hero[g.id] = hero
                changed = True
        return changed

    # ---------------------------------------------------------------- from the scene
    @Slot()
    def requestQuit(self):
        self.nav.request_quit()
        self.refresh()

    @Slot(int, str, bool)
    def keyDown(self, key, text, repeat):
        Backend.keyPress(self, key, text, repeat, 0, 0)

    @Slot(int, str, bool, int, int)
    def keyPress(self, key, text, repeat, modifiers, scan):
        """A key of a real keyboard. modifiers/scan (the key's position) find Ctrl+V & co. on any layout."""
        action = KEYS.get(key)
        nav = self.nav
        if getattr(nav, "native_edit", ""):
            return                    # QML TextInput owns every physical key while focused, including IME preedit.
        if nav.overlay == "osk":
            if key in (Qt.Key_Return, Qt.Key_Enter):
                if not repeat:
                    nav.act("play", device="kb")
                    self.refresh()
                return
            edit = edit_shortcut(key, text, modifiers, scan)
            if edit:
                if not repeat or edit == "paste":
                    Backend.oskEdit(self, edit)
                return
            if modifiers & CTRL and not modifiers & ALT:
                return                    # Ctrl+F, Ctrl+X ...: never a typed letter or a launcher action here
            if key == Qt.Key_Backspace:
                nav.act("x", device="kb")
                self.refresh()
                return
            if text and text.isprintable() and key not in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape):
                nav.type_text(text)
                self.refresh()
                return
        if action is None:
            return
        if repeat and action not in ("up", "down", "left", "right"):
            return
        nav.act(action, device="kb")
        self.refresh()

    @Slot(str)
    def beginEdit(self, tid):
        self.nav.begin_edit(tid)
        self.refresh()

    @Slot(str, str)
    def editText(self, tid, text):
        self.nav.edit_text(tid, text)
        self.refresh()

    @Slot(str, bool)
    def finishEdit(self, tid, submit):
        self.nav.finish_edit(tid, submit)
        self.refresh()

    @Slot(str)
    def challengePlayer(self, player_id):
        self.nav.finish_edit(getattr(self.nav, "native_edit", ""))
        self.nav.device = "kb"
        self.nav.challenge_player(player_id)
        self.refresh()

    @Slot(str)
    def oskEdit(self, what):
        """paste / copy / cut / select_all in the on-screen keyboard's text (keys or its right-click menu)."""
        nav = self.nav
        if nav.overlay != "osk":
            return
        nav.device = "kb"
        if what == "paste":
            try:
                text = QGuiApplication.clipboard().text()
            except (AttributeError, RuntimeError):
                text = ""
            nav.paste_text(text)
        elif what in ("copy", "cut"):
            nav.osk_copy(cut=what == "cut")
        elif what == "select_all":
            nav.osk_select_all()
        self.refresh()

    @Slot(int, bool)
    def keyUp(self, key, repeat):
        if not repeat and KEYS.get(key) == "confirm":
            self.nav.release("confirm")
            self.refresh()

    @Slot(str)
    def press(self, action):
        self.nav.act(action, device="kb")
        if action == "confirm":
            self.nav.release("confirm")
        self.refresh()

    @Slot(str)
    def openProgress(self, jid):
        self.nav.device = "kb"
        click(self.nav, "confirm", "progress_open", jid)
        self.refresh()

    @Slot()
    def openHeaderProgress(self):
        self.nav.device = "kb"
        click(self.nav, "confirm", "header_progress_open")
        self.refresh()

    @Slot(str, bool)
    def respondOffer(self, identity, accept):
        from . import nav_feedback
        nav_feedback.click_global(self.nav, identity, accept)
        self.refresh()

    @Slot(int)
    def clickRow(self, i):
        self.nav.finish_edit(getattr(self.nav, "native_edit", ""))
        self.nav.device = "kb"
        click(self.nav, "confirm", "click_row", i)
        self.refresh()

    @Slot(int)
    def clickMainEntry(self, i):
        self.nav.finish_edit(getattr(self.nav, "native_edit", ""))
        self.nav.device = "kb"
        click(self.nav, "confirm", "click_main_entry", i)
        self.refresh()

    @Slot(str)
    def selectSettingsTab(self, tab):
        self.nav.device = "kb"
        self.nav.select_settings_tab(tab)
        self.refresh()

    @Slot(int)
    def focusOnlineRow(self, i):
        self.nav.finish_edit(getattr(self.nav, "native_edit", ""))
        self.nav.device = "kb"
        self.nav.focus_online_row(i)
        self.refresh()

    @Slot(int, int)
    def selectOnlineOption(self, i, option):
        self.nav.device = "kb"
        self.nav.select_online_option(i, option)
        self.refresh()

    @Slot(int)
    def clickTile(self, i):
        self.nav.device = "kb"
        click(self.nav, "confirm", "click_tile", i)
        self.refresh()

    @Slot(str)
    def clickTab(self, s):
        self.nav.finish_edit(getattr(self.nav, "native_edit", ""))
        self.nav.device = "kb"
        click(self.nav, ui_sound.CLICK_TAB, "click_tab", s)
        self.refresh()

    @Slot(str)
    def clickChapter(self, chapter):
        self.nav.finish_edit(getattr(self.nav, "native_edit", ""))
        self.nav.device = "kb"
        click(self.nav, ui_sound.CLICK_TAB, "click_chapter", chapter)
        self.refresh()

    @Slot()
    def clickPrimary(self):
        self.nav.device = "kb"
        click(self.nav, "confirm", "click_primary")
        self.refresh()

    @Slot(int)
    def clickCell(self, i):
        self.nav.device = "kb"
        click(self.nav, "confirm", "click_cell", i)
        self.refresh()

    @Slot(int)
    def clickEntry(self, i):
        self.nav.device = "kb"
        click(self.nav, "confirm", "click_entry", i)
        self.refresh()

    @Slot(int, int)
    def clickKey(self, r, c):
        self.nav.device = "kb"
        click(self.nav, "confirm", "click_key", r, c)
        self.refresh()


def make_engine(backend, full):
    # Windows supplies these CJK fonts; Qt falls back to them when a catalog needs them. Under Wine/Proton (Linux,
    # Steam Deck) there are none of them: Wine lists the Linux fonts instead, where Noto Sans CJK / Source Han Sans
    # carry the glyphs (SteamOS ships Noto). Families a PC does not have are skipped, so Windows is unchanged.
    for family in ("Big Shoulders", "IBM Plex Sans"):
        QFont.insertSubstitutions(family, CJK_FALLBACKS)
    for name in os.listdir(os.path.join(UI_DIR, "fonts")):
        if name.lower().endswith(".ttf"):
            QFontDatabase.addApplicationFont(os.path.join(UI_DIR, "fonts", name))
    load_system_cjk_fonts()
    engine = QQmlApplicationEngine()
    engine.setInitialProperties({"backend": backend, "wantFull": full})
    engine.load(QUrl.fromLocalFile(os.path.join(UI_DIR, "Main.qml")))
    if not engine.rootObjects():
        raise RuntimeError("The interface could not be loaded.")
    backend.window = engine.rootObjects()[0]
    if isinstance(backend.window, QWindow):
        if full:
            backend.window.showFullScreen()
        else:
            backend.window.show()
        backend.window.visibilityChanged.connect(backend._sync_timers)
        backend.window.activeChanged.connect(backend._sync_timers)
        backend._sync_timers()
    return engine


def confirm_on_close(app, backend):
    """An update counts as started when the player closes the new launcher themselves (Exit, the window's X, Windows log
    off), however early -- once its window has been on the screen. A crash, a killed process or a start that never
    showed the window writes nothing: the update helper then puts the old version back."""
    if not os.environ.get(updater.CONFIRM_ENV):
        return None
    seen = []
    timer = QTimer(app)
    timer.setInterval(100)

    def look():
        window = backend.window
        if isinstance(window, QWindow) and (window.isExposed() or window.visibility() == QWindow.Visibility.Minimized):
            seen.append(True)
            timer.stop()
    timer.timeout.connect(look)
    timer.start()
    app.aboutToQuit.connect(lambda: seen and updater.confirm_startup(backend.updates.root))
    return timer


def controls_style():
    """The Basic style for Qt Quick Controls, asked of Qt itself. As an environment variable
    (QT_QUICK_CONTROLS_STYLE) every game started from here inherited it: a game gets the environment its own
    launcher gives it, nothing of this one's. A style the player set in the environment stays."""
    if os.environ.get("QT_QUICK_CONTROLS_STYLE"):
        return False
    try:
        from PySide6.QtQuickControls2 import QQuickStyle
        QQuickStyle.setStyle("Basic")
    except ImportError:                 # a Qt without that module: the variable, until the window is loaded
        os.environ["QT_QUICK_CONTROLS_STYLE"] = "Basic"
        return True
    return False


def main(argv=None):
    ap = argparse.ArgumentParser(prog="openrecomp-fgc", description="OpenRecomp-FGC: Launcher for all your Recomps")
    ap.add_argument("--windowed", action="store_true", help="in a window instead of fullscreen")
    ap.add_argument("--offline", nargs="?", const="", default=None, metavar="GAME",
                    help="start a game offline in fullscreen at once (t5dr, t4 or another game's id; "
                         "without a name: the game played last)")
    args = ap.parse_args(argv)
    if updater.hold_start(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))):      # again: the helper may have begun meanwhile
        return 0
    os.environ.pop(updater.RESTART_ENV, None)       # only for this start; no game inherits it
    wine.linux_start(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))      # nothing on Windows
    style_variable = controls_style()
    app = QGuiApplication(sys.argv[:1])
    app.setApplicationName("OpenRecomp-FGC")
    icon = os.path.join(UI_DIR, "assets", "icon.ico")
    if os.path.isfile(icon):
        app.setWindowIcon(QIcon(icon))
    if os.name == "nt":      # the taskbar shows this program's icon, not python's
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("TheWishin.OpenRecompFGC")
    # Another launcher of the same game (its own launcher, another OpenRecomp window): the Online note (one at a time)
    other_launchers.enable()
    backend = Backend(windowed=args.windowed, direct=args.offline is not None)
    confirm_on_close(app, backend)
    app.aboutToQuit.connect(backend.nav.close_online)
    app.aboutToQuit.connect(other_launchers.DETECTOR.disable)
    app.aboutToQuit.connect(backend._shutdown_setup)      # an install/update stops or finishes before the exit
    app.aboutToQuit.connect(backend._flush_config)
    app.aboutToQuit.connect(backend.sounds.close)
    engine = make_engine(backend, full=backend.nav.fullscreen)
    if style_variable:                  # Qt has read it: no game inherits it
        os.environ.pop("QT_QUICK_CONTROLS_STYLE", None)
    # A broken QML scene must never acknowledge an update. The old helper owns rollback.
    QTimer.singleShot(updater.CONFIRM_AFTER_MS, lambda: updater.confirm_startup(backend.updates.root))
    if args.offline is not None:        # the window is up first: whatever stands in the way is shown on it
        QTimer.singleShot(0, lambda: backend.direct_offline(args.offline))
    # The launcher's own update check runs with the game checks a few seconds after the start (quiet unless an
    # update is there: app_game_setup._poll_setup -> _auto_check_updates), never here.
    code = app.exec()
    del engine
    return code
