"""The Backend's side of installing and updating games (Qt-free; app.Backend mixes it in)."""
import os
import subprocess
import sys

from . import manifest as mf
from .nav_game_setup import SETUP_GAMES

FIRST_CHECK_SECONDS = 3.0


class GameSetupBackend:
    def _setup_init(self):
        self._setup = None
        self._queued_update = ""
        self._setup_clock = 0.0
        self._setup_started = os.environ.get("OPENRECOMP_NO_GAME_CHECKS") == "1"     # tests: no automatic network check

    @property
    def setup(self):
        if self._setup is None:
            from .game_setup import GameSetup
            self._setup = GameSetup(self.config)
        return self._setup

    @setup.setter
    def setup(self, value):
        self._setup = value

    def _shutdown_setup(self):
        if self._setup is not None:
            self._setup.shutdown()

    def _setup_kwargs(self):
        return dict(on_setup=self._setup_action, game_prereleases=bool(self.config.get("game_prereleases")),
                    on_prereleases=self._save_prereleases)

    def _save_prereleases(self, on):
        self.config["game_prereleases"] = bool(on)
        self._save_config()
        self._setup_check_all(force=True)
        updates = getattr(self, "updates", None)          # the launcher's own test versions follow the switch
        if updates is not None and updates.state.get("phase") in ("idle", "current", "available", "error"):
            self._offered_update = False
            updates.check(quiet=True)

    def _setup_root(self, gid):
        game = self.nav.game_by_id(gid)
        return game.a.setup_root() if game is not None else None

    def _setup_check_all(self, force=False):
        for gid in SETUP_GAMES:
            root = self._setup_root(gid)
            if root:
                self.setup.check(gid, root, force=force)
            elif force and self.setup.state.get(gid, {}).get("phase") not in (None, "idle"):
                # A game not installed whose install offer was already looked up (Test versions switched since):
                # its offer follows the new channel now, not after a restart. Never looked up = asked when opened.
                self.setup.check(gid, None, force=True)

    def _setup_busy(self):
        return self._setup is not None and self._setup.busy()

    def _setup_action(self, action, gid, arg):
        """Nav -> work. Returns what Nav needs right away (a bool or a dict)."""
        if action == "check":
            return self.setup.check(gid, self._setup_root(gid), force=bool(arg))
        if action == "check_all":
            self._setup_check_all(force=True)
            return True
        if action == "default_parent":
            from .game_setup import default_parent
            return default_parent()
        if action == "space":
            return self.setup.space(gid, arg)
        if action == "allow_new":
            self._setup_new_roots = {gid: set(arg)}
            return True
        if action == "use_existing":
            game = self.nav.game_by_id(gid)
            if game is None or arg not in game.a.existing_installs(getattr(self.nav, "setup_parent", "")):
                self.nav.say("@t5.install_incomplete_python", 12)
                return False
            return self._setup_attach(gid, arg)
        if action == "install":
            if self._update_busy(allow_lobby=True) or self._setup_root(gid):
                return False
            game = self.nav.game_by_id(gid)
            allowed = getattr(self, "_setup_new_roots", {}).get(gid, set())
            if game is not None and any(root not in allowed for root in game.a.existing_installs(arg)):
                return False
            self._setup_new_roots = {}
            return self.setup.install(gid, arg)
        if action in ("update", "reinstall"):
            root = self._setup_root(gid)
            if not root or self._update_busy(allow_lobby=True):
                return False
            if gid == "t5dr":
                self.nav.close_online(only="t5dr")   # the borrowed lobby client must not run during the exchange
            if action == "reinstall":
                return self.setup.update(gid, root, reinstall=True)
            return self.setup.update(gid, root)
        if action == "cancel":
            self.setup.cancel(gid)
            return True
        if action == "queue_update":
            # Something runs (game, build, online match): the update starts by itself when it ends
            if not self._setup_root(gid):
                return False
            self._queued_update = gid
            self.nav.setup_queued = gid
            return True
        if action == "unqueue":
            self._queued_update = ""
            self.nav.setup_queued = ""
            return True
        if action == "update_with_launcher":
            return self._setup_update_with_launcher(gid)
        if action == "pending_build":
            self.config["pending_build"] = gid
            try:
                mf.save_config(self.config)
            except (OSError, ValueError):
                self.config.pop("pending_build", None)
                return False
            return True
        if action == "attach":
            return self._setup_attach(gid, arg)
        if action == "reload":
            self.nav.say(self._reload_library())
            self.setup.check(gid, self._setup_root(gid), force=True)
            return True
        if action == "restart":
            return self._setup_restart()
        if action == "update_all":
            return self._setup_update_all(gid, str(arg or ""))
        return False

    def _setup_update_all(self, gid, launcher):
        """Update all (0.1.4): this game release needs OpenRecomp-FGC `launcher`. The launcher updates itself first
        (stable if that version is out, else the test version) and, after its restart, the game update starts by
        itself (pending_game_update, _resume_game_update)."""
        updates = getattr(self, "updates", None)
        if updates is None or not launcher or self._update_busy():
            return False
        self.config["pending_game_update"] = dict(game=gid, launcher=launcher)
        try:
            mf.save_config(self.config)
        except (OSError, ValueError):
            self.config.pop("pending_game_update", None)
            return False
        if not updates.install_for(launcher):
            self.config.pop("pending_game_update", None)
            return False
        return True

    def _setup_update_with_launcher(self, gid):
        """One Update for everything: the launcher's own update is downloaded first (progress, then "Restart to
        finish"); the game update (gid) is remembered and continues by itself after the restart."""
        updates = getattr(self, "updates", None)
        if updates is None or updates.state.get("phase") != "available":
            return False
        self.config["pending_game_update"] = dict(game=gid, launcher=str(updates.state.get("version", "")))
        try:
            mf.save_config(self.config)
        except (OSError, ValueError):
            self.config.pop("pending_game_update", None)
            return False
        if not self._install_update():
            self.config.pop("pending_game_update", None)
            return False
        return True

    def _run_queued_and_pending(self):
        """After a game, build or match ended: the queued game update starts; after a restart the build a game
        update asked for starts. Nothing here opens a dialog."""
        changed = False
        if self._queued_update and not self._update_busy(allow_lobby=True):
            gid, self._queued_update = self._queued_update, ""
            self.nav.setup_queued = ""
            root = self._setup_root(gid)
            if root and self.setup.update(gid, root):
                self.nav.say("@setup.queued_start", 10)
            changed = True
        gid = self.config.get("pending_build")
        if gid and self._setup_started and not self._update_busy():
            game = self.nav.game_by_id(gid)
            if game is not None and game.a.found():
                self.config.pop("pending_build", None)
                try:
                    mf.save_config(self.config)
                except (OSError, ValueError):
                    pass
                self.nav.setup_auto_build(gid)
                changed = True
        return changed

    def _resume_game_update(self):
        """After Update all restarted the launcher: start the game update the player already asked for, once its
        check says it can (this launcher is new enough now). Dropped when the launcher is still too old."""
        pending = self.config.get("pending_game_update")
        if not isinstance(pending, dict) or self._setup is None:
            return False
        if getattr(self.nav, "update_failure", None):
            return False        # keep the game queued for the next restart after a failed launcher update
        gid = pending.get("game")
        st = self.setup.state.get(gid) or {}
        if st.get("phase") != "ready":
            return False
        self.config.pop("pending_game_update", None)
        try:
            mf.save_config(self.config)
        except (OSError, ValueError):
            pass
        if st.get("needs_launcher") or not st.get("available") or self._update_busy(allow_lobby=True):
            return False
        root = self._setup_root(gid)
        if not root or not self.setup.update(gid, root):
            return False
        self.nav.setup_game = gid
        self.nav.setup_cancelling = False
        self.nav._ask("setup_progress")
        return True

    def _setup_attach(self, gid, root):
        previous = dict(self.config)
        roots = dict(self.config.get("roots") or {})
        self.config["roots"] = roots
        game = self.nav.game_by_id(gid)
        from .known_installs import remember
        remember(self.config, gid, root, roots.get(gid) or "", getattr(getattr(game, "a", None), "root", "") or "")
        roots[gid] = root
        if gid == "t5dr":
            self.config.pop("t5dr_settings_copy", None)
        try:
            mf.save_config(self.config)
        except (OSError, ValueError):
            self.config.clear()
            self.config.update(previous)
            self.nav.say("@preferences.save_failed", 8)
            return False
        message = self._reload_library()
        self.nav.say(message)
        if message not in ("@library.saved", "@folder_saved", "@t5.folder_old"):
            return False
        self.nav.setup_installed(gid)
        return True

    def _setup_restart(self):
        """After a T5DR update the borrowed T5DR modules are the old ones: start this launcher again."""
        launcher = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        command = [sys.executable, "-B", "-m", "openrecomp", *sys.argv[1:]]
        flags = 0
        if os.name == "nt":
            flags = 0x00000008 | 0x00000200          # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        try:
            subprocess.Popen(command, cwd=launcher, creationflags=flags, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except OSError:
            self.nav.say("@setup.restart_failed", 12)
            return False
        self._quit()
        return True

    def _poll_setup(self, dt):
        changed = False
        if not self._setup_started:
            self._setup_clock += dt
            if self._setup_clock >= FIRST_CHECK_SECONDS:
                self._setup_started = True
                self._setup_check_all()
                for game in getattr(self.nav, "games", ()):      # manifest games: their release check, once
                    check = getattr(game.a, "check_updates", None)
                    if callable(check):
                        try:
                            check()
                        except Exception:  # noqa: BLE001 -- a manifest game's check never stops the launcher
                            pass
                auto = getattr(self, "_auto_check_updates", None)    # the launcher's own release, same moment
                if callable(auto):
                    auto()
        if getattr(self, "_setup", None) is None:
            return changed
        for gid in SETUP_GAMES:
            game = self.nav.game_by_id(gid)
            seen = getattr(game.a, "lobby_release", None) if game is not None and game.a.found() else None
            if callable(seen):
                try:
                    data = seen()
                except Exception:  # noqa: BLE001 -- the online client is the game's own code
                    data = None
                if data and self.setup.note_lobby(gid, data, self._setup_root(gid)):
                    changed = True
        events = self.setup.poll()
        if self.config.get("pending_game_update") and self._resume_game_update():
            changed = True
        if (self._queued_update or self.config.get("pending_build")) and self._run_queued_and_pending():
            changed = True
        views = {gid: self.setup.view(gid) for gid in SETUP_GAMES}
        if views != self.nav.setup_state:
            self.nav.setup_state = views
            changed = True
        if events:
            changed = self.nav.poll_setup(events) or True
        elif self.setup.busy():
            changed = self.nav.poll_setup([]) or changed
        return changed
