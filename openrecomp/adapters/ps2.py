# SPDX-License-Identifier: MIT
"""Disc, build and play actions for both PS2 releases."""
import os
import re
import threading

from . import ps2_core, ps2_install
from .launch_guard import LaunchGuard
from .ps2_online import PS2Online
from .ps2_support import PS2Support
from .recomp_game import RecompGame, friendly_time
from .. import game_kinds, i18n, ps2_games
from ..game_releases import clear_rebuild, ps2_rebuild_required

LABELS = {("resolution", "auto"): "@resolution.auto", ("resolution", "native"): "@ps2.native",
          ("renderer", "auto"): "@resolution.auto", ("renderer", "software"): "@ps2.software",
          ("filter", "sharp"): "@ps2.sharp", ("filter", "smooth"): "@ps2.smooth", ("aspect", "16:9"): "@ps2.stretched",
          ("netcode", "rollback"): "@ps2.netcode_rollback", ("netcode", "delay"): "@ps2.netcode_delay",
          ("input_delay", "auto"): "@resolution.auto", ("input_delay", "0"): "@delay.zero",
          ("input_delay", "1"): "@delay.one", ("input_delay", "2"): "@delay.two"}
# setting -> (label, hint, lead); sentences Tekken 4 already has are used from there
TEXTS = {"aa": ("@aa", "@ps2.aa_hint", ""), "netcode": ("@ps2.netcode", "@ps2.netcode_hint", ""),
         "input_delay": ("@input_delay", "@ps2.delay_hint", ""),
         "unlock_all": ("@unlock_all", "@unlock_all.hint", "@unlock_all.lead"),
         "fullscreen": ("@ps2.fullscreen", "@fullscreen.hint", "@fullscreen.lead"),
         "vsync": ("@ps2.vsync", "@vsync.hint", "@vsync.lead"),
         "aspect": ("@ps2.aspect", "@ps2.aspect_hint", ""), "resolution": ("@ps2.resolution", "@resolution.hint", ""),
         "show_fps": ("@ps2.fps", "", "")}


class PS2(PS2Support, PS2Online, RecompGame):
    work_busy = "@ps2.work_busy"
    install_failed = "@ps2.install_failed"
    iso_prefix = "ps2.iso_"
    net_env = "PS2G_NET"
    adding_text = "@ps2.installing"
    checking_text = "@ps2.iso_checking"

    def __init__(self, manifest, config, root):
        super().__init__(manifest, config)
        self.root = root
        self.online_game = manifest["id"]
        self.profile = ps2_games.profile(self.online_game)
        self.online_port = self.profile["port"]
        self.iso_config_key = self.online_game + "_iso_verified"
        self.core = ps2_core.Core(root, self.online_game)
        self._settings_stamp = self._file_stamp()
        self.s = self.core.load_settings()
        self._play_lock = threading.RLock()
        self._settings_lock = threading.RLock()
        self.run = self.build = None
        self._source_state = dict(running=False, result="", id="iso", ok=False)
        self._verified_iso = self._remembered_iso()
        self._refused_iso = None
        self.iso_note = ""
        self._reset_build()

    def found(self):
        return True

    def release_version(self):
        return self.core.release_version()

    def folder_problem(self):
        return self.core.folder_problem()

    def region_problem(self):
        return ""

    # ---------------------------------------------------------------- one settings file, two launchers
    def _file_stamp(self):
        path = getattr(self.core.native, "SETTINGS_PATH", "")
        return ps2_core._stamp(path) if path else ""

    def _sync(self):
        """The game's own launcher changed the settings since: use them. Called before every read for a page, a start
        and a change, so neither launcher writes over the other's choice."""
        with self._settings_lock:
            stamp = self._file_stamp()
            if stamp != self._settings_stamp:
                self._settings_stamp = stamp
                iso = self.s.get("iso")
                self.s = self.core.load_settings()
                if self.s.get("iso") != iso:
                    self._verified_iso = self._remembered_iso()

    def _store(self, **changes):
        with self._settings_lock:
            self._sync()
            self.core.save_settings(dict(self.s, **changes))
            self.s.update(changes)
            self._settings_stamp = self._file_stamp()

    def _wait(self, run):
        try:
            record = run.wait()
        finally:
            self.core.release_run_lock()
        self._store(last_run=record)

    def problems(self):
        problems = self.core.play_problems(self.s)
        if self._rebuild_required():
            problems.insert(0, "@setup.build_again")     # updated: the built game is the old code
        return problems

    def _rebuild_required(self):
        return ps2_rebuild_required(self.online_game, self.root) or self.core.outdated()

    def ready(self):
        return not self.problems()

    def status(self):
        self._sync()
        problems = self.problems()
        last = self.s["last_run"]
        release = self.release_version()
        return dict(status="@not_built" if problems else "@ready", folder=self.root, release=release,
                    version=release or self.profile["serial"], players="@lobby",
                    last=friendly_time(last.get("time")),
                    detail=problems[0] if problems else ps2_core.exit_text(last) or "@ready")

    def _online_work_active(self):
        return getattr(self, "_online_phase", "") in ("checking", "checked", "starting", "playing")

    def fullscreen_env(self):
        return {"PS2G_FULLSCREEN": "1"}

    def _new_launch_guard(self):
        return LaunchGuard("ps2play")  # Both games use the same player executable.

    def _game_process_running(self, image):
        """The run lock of this folder, not the program's name: the two games (and a second folder) share that name,
        and both launchers write the lock."""
        return self.core.in_use()

    def _install_source(self):
        return ps2_install.install_source

    def _in_use_text(self):
        return self.message("ps2.in_use", name=i18n.literal(self.m["short"]))

    def start(self, extra_env=None):
        with self._play_lock:
            self._sync()
            if not self.running() and self.core.in_use():
                raise RuntimeError(self._in_use_text())
            if self._rebuild_required():
                raise RuntimeError("@setup.build_again")
            return super().start(extra_env)

    def _start(self, extra_env=None):
        env = self.core.game_env(self.s, i18n.normalize(self.config.get("language")),
                                 online=bool((extra_env or {}).get(self.net_env)))
        env.update(extra_env or {})
        command = ps2_core.player_command(self.root, self.online_game)
        self.run = run = ps2_core.GameRun(self.core, command, env)
        try:
            self._track_playtime(lambda: run.proc.poll() is None, process=run.proc, extra_env=extra_env)
            self._run_waiter = threading.Thread(target=self._wait, args=(run,), daemon=True)
            self._run_waiter.start()
        except Exception:
            run.stop()
            raise
        return run.proc.pid

    def settings(self):
        """The release's own settings (its lists, its file), with this launcher's words. A setting this release does
        not have has no row."""
        self._sync()
        rows = []
        for key in ps2_core.ORDER:
            choices = self.core.choices(key)
            if not choices:
                continue
            if key in ps2_core.SWITCHES:
                options = [(False, "@off"), (True, "@on")]
            else:
                options = [(value, self._option_label(key, value, name)) for value, name in choices]
                current = self.s.get(key)
                if key == "volume" and current not in [value for value, _label in options]:
                    options = sorted(options + [(current, f"{current}%")], reverse=True)   # set in the other launcher
            label, hint, lead = TEXTS.get(key, ("@ps2." + key, "", ""))
            rows.append(dict(id=key, label=label, options=options, value=self.s[key], hint=hint, lead=lead))
        return rows

    def _option_label(self, key, value, name):
        if (key, value) in LABELS:
            return LABELS[key, value]
        return self.message("t5.delay_frames", count=value) if key == "input_delay" else name

    def quick_settings(self):
        return ["resolution", "fullscreen"]

    def set_setting(self, sid, value):
        if self._online_work_active():
            raise RuntimeError("@ps2.work_busy")
        if any(type(value) is type(choice) and value == choice for choice, _label in self.core.choices(sid)):
            self._store(**{sid: value})

    def set_source(self, sid, path):
        self._sync()
        return super().set_source(sid, path)

    def sources(self):
        iso = self.core.effective_iso(self.s)
        busy = self._source_state["running"]
        result = self._source_state["result"] if self._source_state["id"] == "folder" else ""
        return [
            dict(id="iso", label=self.profile["disc"], value=os.path.basename(iso) or "@missing",
                 ok=self._iso_verified(), kind="file", title="@ps2.choose_iso", exts=[".iso", ".cue", ".bin"],
                 dirs=[os.path.dirname(iso), self.root], hint=self.profile["serial"], note=self.iso_note, busy=busy),
            dict(id="folder", label=game_kinds.text(self.m, "folder_row"), value=self.root,
                 ok=not self.folder_problem(), kind="file_or_folder", exts=[".zip"],
                 title=game_kinds.text(self.m, "choose_game_folder"), dirs=[os.path.dirname(self.root)],
                 hint=game_kinds.text(self.m, "folder_change_hint"), note="" if result == "reload" else result, busy=busy),
        ]

    def _iso_verified(self):
        """The disc image passed the quick check (it reads a few megabytes). One chosen in the game's own launcher is
        checked here the first time it is seen; one that is only in the cloud is not (reading would download it)."""
        iso = self.core.effective_iso(self.s)
        stamp = self._iso_stamp(iso) if iso else None
        if stamp is None:
            return False
        if self._verified_iso != stamp and self._refused_iso != stamp and not self.core.cloud_only(iso):
            ok, why = self.core.verify_iso(iso)
            if ok:
                self._verified_iso = stamp
            else:
                self._refused_iso, self.iso_note = stamp, self.message("ps2.iso_refused", error=why)
        return self._verified_iso == stamp

    def _building(self):
        return bool(self.build and self.build.running())

    def build_ready(self):
        if self._source_state["running"]:
            return self.adding_text if self._source_state["id"] == "folder" else self.checking_text
        if self._online_work_active() or self.running() or self._building():
            return self.work_busy
        problem = self.folder_problem()
        if problem:
            return problem
        if self.core.in_use():
            return self._in_use_text()
        self._sync()
        if self._iso_verified():
            return ""
        return (self.iso_note or "@ps2.iso_choose_first") if self.core.effective_iso(self.s) \
            else self.core.iso_missing(self.s)

    def _reset_build(self):
        self.build = None
        self.build_lines = []
        self.build_error = self.build_step = self.last_result = ""
        self.build_step_no = (0, 0)
        self.build_done = {}
        self._fraction = 0.0
        self._build_ok = False
        self._build_word = ""

    def _on_line(self, line):
        super()._on_line(line)
        progress = re.match(r"PROGRESS (\d{1,3})\b", line)
        if progress:
            self._fraction = min(99, int(progress[1])) / 100
        failed = re.match(r"BUILD FAILED (\w+)\s*$", line)
        if failed:
            self._build_word = failed[1]
        if line.strip():
            self._build_ok = line.strip() == "BUILD OK"

    def build_start(self, force=False):
        with self._play_lock:
            problem = self.build_ready()
            if problem:
                raise RuntimeError(problem)
            self._reset_build()
            cmd = self.core.build_command(self.core.effective_iso(self.s), force=force)
            try:
                self.build = ps2_core.ReleaseBuild(self.core, cmd, on_line=self._on_line)
            except BlockingIOError as error:
                raise RuntimeError(self._in_use_text()) from error
            except OSError as error:
                self.last_result = "@ps2.build_failed"
                raise RuntimeError(self.last_result) from error

    def build_cancel(self):
        if self._building():
            self.build.cancel()

    def build_state(self):
        self._save_pending()
        running = self._building()
        if self.build and not running and not self.last_result:
            code = self.build.code
            if self.build.cancelled or code == 4:
                self.last_result = "@ps2.build_cancelled"
            elif code == 0 and self._build_ok and self.core.built():
                clear_rebuild(self.online_game, self.root)
                self.last_result = "@ps2.build_finished"
                self._fraction = 1.0
                if getattr(self, "_online_message", "") == "@online.build_required":
                    self._online_phase, self._online_message = "offline", "@online.offline"
            elif code == 2:
                self._refused_iso, self._verified_iso = self._verified_iso, None
                saved = self.config.get(self.iso_config_key)
                if isinstance(saved, dict):
                    saved.pop(os.path.normcase(os.path.abspath(self.root)), None)
                self.config_dirty = True
                self.last_result = self.core.refusal(self._build_word)
                self.iso_note = self.message("ps2.iso_refused", error=self.last_result)
            else:
                self.last_result = "@ps2.build_space" if code == 3 else "@ps2.build_failed"
        state = dict(running=running, fraction=self._fraction, title=self.build_step or "@ps2.building",
                     steps=[], result=self.last_result, line=self.build_lines[-1] if self.build_lines else "",
                     lines=self.build_lines[-14:], phase="build" if running else "",
                     failed="build" if self.last_result and self.last_result != "@ps2.build_finished" else "")
        if self.build_step_no[1]:
            state["step_no"] = list(self.build_step_no)
        return state
