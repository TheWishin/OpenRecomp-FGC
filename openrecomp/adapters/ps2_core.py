# SPDX-License-Identifier: MIT
"""The PS2 games' folder as this launcher uses it: files, settings, the disc image check and the two commands.

A release folder also holds the game's own launcher. Its logic (`launcher\\ps2core.py`: settings, the player program's
PS2G_ variables, the quick disc check, the run lock) is used from there, as Tekken 4's own core is, so both launchers
start the same game with the same settings and never run or build in one folder at the same time. What this file adds:
sentences in this launcher's languages, the build id and release checks, and loading that module without letting the
two games share it.

It is the "core" the shared adapter code (recomp_game.py, t4_online.py, t4_controls.py) asks.
"""
import hashlib
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
import threading
import time

from .. import i18n, ps2_games
from .base import ProcessBuild
from .t5_coexist import readonly_imports

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
BUILD_ID = re.compile(r"[0-9a-f]{16}")
VOLUMES = (100, 80, 60, 40, 20, 0)
# The player program's exit codes that have a sentence of their own (0 and 7 are no failure).
EXIT_TEXT = {6: "ps2.exit_stuck", 13: "ps2.exit_graphics"}
# What the release's own core must have to be used at all.
NATIVE = ("DEFAULTS", "RESOLUTIONS", "RENDERERS", "ASPECTS", "FILTERS", "DELAYS", "load_settings", "save_settings",
          "game_env", "loading_text", "accept_iso", "iso_disc_id", "run_lock_holder", "take_run_lock",
          "release_run_lock", "active_build", "interrupted_build", "start_build", "close_build", "open_run_log",
          "cloud_only")
# Its on/off settings and the ones with a list of values, in the order of the Settings page.
SWITCHES = ("fullscreen", "vsync", "aa", "show_fps", "unlock_all", "sound")
LISTS = dict(resolution="RESOLUTIONS", renderer="RENDERERS", aspect="ASPECTS", filter="FILTERS", netcode="NETCODES",
             input_delay="DELAYS")
# What the run's log says about its start (no paths: the disc image stays the player's business).
LOGGED = ("PS2G_INTERNAL_RES", "PS2G_RENDERER", "PS2G_ASPECT", "PS2G_FULLSCREEN", "PS2G_AUDIO_MUTE")
ORDER = ("resolution", "renderer", "filter", "aspect", "aa", "volume", "fullscreen", "vsync", "sound", "show_fps",
         "unlock_all", "netcode", "input_delay")


def portable_python(root):
    """The release's own Python: the build needs no Python on the player's PC."""
    path = os.path.join(root, "python", "python.exe")
    return path if os.path.isfile(path) else ""


def player_command(root, game):
    """The player program with the two arguments its contract names; [] while it is not there."""
    exe = os.path.join(root, "bin", "runtime", "ps2play.exe")
    return [exe, "--root", root, "--game", game] if os.path.isfile(exe) else []


def read_json(path):
    try:
        with open(path, encoding="utf-8") as stream:
            doc = json.load(stream)
    except (OSError, ValueError, RecursionError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _stamp(path):
    try:
        info = os.stat(path)
        return f"{info.st_size}|{info.st_mtime_ns}"
    except OSError:
        return ""


def load_native(root, game):
    """The release's launcher\\ps2core.py under a name of its own, or None when it is missing or does not load.

    It imports two neighbours by their plain names; both are taken out of sys.modules again, so the other game's
    folder gets its own. Keyed by the files' size and time: after an update the same folder has a new module."""
    folder = os.path.join(os.path.realpath(root), "launcher")
    names = ("ps2core", "gameprofile", "disc_probe")
    files = [os.path.join(folder, name + ".py") for name in names]
    if not os.path.isfile(files[0]):
        return None
    key = "|".join([os.path.normcase(folder), game] + [_stamp(f) for f in files])
    alias = "_openrecomp_ps2core_" + hashlib.sha256(os.fsencode(key)).hexdigest()
    with readonly_imports():
        if alias in sys.modules:
            return sys.modules[alias]
        hidden = {name: sys.modules.pop(name, None) for name in names[1:]}
        previous = {name: os.environ.pop(name, None) for name in ("PS2L_GAME", "RECOMPLAUNCHER")}
        os.environ["PS2L_GAME"] = game
        sys.path.insert(0, folder)
        try:
            spec = importlib.util.spec_from_file_location(alias, files[0])
            module = importlib.util.module_from_spec(spec)
            sys.modules[alias] = module
            spec.loader.exec_module(module)
            missing = [name for name in NATIVE if not hasattr(module, name)]
            if missing:
                raise ImportError(missing[0])
            return module
        except Exception:  # noqa: BLE001 -- a folder whose launcher does not load is an incomplete folder
            sys.modules.pop(alias, None)
            return None
        finally:
            sys.path.remove(folder)
            for name, module in hidden.items():
                sys.modules.pop(name, None)
                if module is not None:
                    sys.modules[name] = module
            os.environ.pop("PS2L_GAME", None)
            for name, value in previous.items():
                if value is not None:
                    os.environ[name] = value


class Core:
    """One game in one folder. `root` is the release folder, `game` its id (t5ps2 / tag1)."""
    source_only = False

    def __init__(self, root, game):
        self.root = os.path.abspath(root)
        self.game = game
        self.profile = ps2_games.profile(game)
        self.SAVE_DIR = os.path.join(self.root, "save")
        self.LOG_DIR = os.path.join(self.root, "logs")
        self.GAME_DIR = os.path.join(self.root, "game")
        self.native = load_native(self.root, game)

    # ---------------------------------------------------------------- settings: the game's own file, both launchers
    def load_settings(self):
        if self.native is None:
            return dict(iso="", last_run={})
        settings = self.native.load_settings()
        settings.pop("_warning", None)
        if not settings.get("iso"):
            # A build made without a launcher records its disc beside the DLL.
            try:
                with open(os.path.join(self.GAME_DIR, "disc.txt"), encoding="utf-8") as stream:
                    iso = stream.read(32768).strip()
                if (os.path.isabs(iso) and not iso.startswith(("\\\\", "//"))
                        and iso.lower().endswith(".iso") and os.path.isfile(iso)):
                    settings["iso"] = iso
            except (OSError, ValueError):
                pass
        settings["last_run"] = settings.get("last_run") or {}
        return settings

    def save_settings(self, settings):
        if self.native is not None:
            self.native.save_settings(dict(settings, last_run=settings.get("last_run") or None))

    def choices(self, key):
        """[(value, the release's own English label)] of a setting, [] for one this release does not have."""
        if self.native is None or key not in self.native.DEFAULTS:
            return []
        if key in SWITCHES:
            return [(False, ""), (True, "")]
        if key == "volume":
            return [(v, f"{v}%") for v in VOLUMES]
        return [row if isinstance(row, tuple) else (row, row) for row in getattr(self.native, LISTS[key], ())]

    # ---------------------------------------------------------------- the release folder
    def game_profile(self):
        """The game's own profile file (the disc and the names of its other versions); {} when there is none."""
        return read_json(os.path.join(self.root, "games", self.game, "profile.json"))

    def release_version(self):
        version = read_json(os.path.join(self.root, "release.json")).get("version")
        return version[:40] if isinstance(version, str) and re.fullmatch(r"[0-9A-Za-z.+-]{1,40}", version) else ""

    def build_script(self):
        return os.path.join(self.root, "tools", "player", "build_game.py")

    def folder_problem(self):
        """What a release folder is missing for a build or a start ("" = complete)."""
        if self.native is None or not portable_python(self.root) or not os.path.isfile(self.build_script()):
            return "@ps2.folder_incomplete"
        return ""

    def build_id(self):
        """The 16 hex digits the build wrote (game\\build_id.txt), "" while there is no finished build."""
        try:
            with open(os.path.join(self.GAME_DIR, "build_id.txt"), encoding="ascii") as stream:
                raw = stream.read(65)
        except (OSError, ValueError):
            return ""
        text = raw.strip().lower()
        return text if len(raw) <= 64 and BUILD_ID.fullmatch(text) else ""

    def built(self):
        dll = os.path.join(self.GAME_DIR, "game.dll")
        try:
            return bool(self.build_id()) and os.path.isfile(dll) and os.path.getsize(dll) > 0
        except OSError:
            return False

    def find_runtime(self, settings=None):
        """(player program, "") when the game can start, else (None, why)."""
        command = player_command(self.root, self.game)
        if not command:
            return None, "@ps2.runtime_missing"
        if self.native is None:
            return None, "@ps2.folder_incomplete"
        if not self.built():
            return None, "@ps2.build_first"
        if settings is not None and not self.effective_iso(settings):
            return None, self.iso_missing(settings)
        return command[0], ""

    def play_problems(self, settings=None):
        _exe, why = self.find_runtime(settings)
        return [why] if why else []

    def outdated(self):
        """The release's own launcher says that an update changed what this game was built with (releases that can
        tell; our own update leaves a note for the others, game_releases.ps2_rebuild_required)."""
        check = getattr(self.native, "game_outdated", None)
        return bool(callable(check) and self.build_id() and check())

    # ---------------------------------------------------------------- one launcher at a time in this folder
    def in_use(self):
        """The game's own launcher plays or builds in this folder now. Its lock names a process and that process's
        start time, so one left by a crash or a power cut never blocks."""
        return bool(self.native and (self.native.run_lock_holder() or self.native.active_build()))

    def take_run_lock(self, pid):
        return self.native.take_run_lock(pid, "play")

    def release_run_lock(self):
        self.native.release_run_lock()

    # ---------------------------------------------------------------- the player's disc image
    def effective_iso(self, settings):
        iso = (settings or {}).get("iso") or ""
        return iso if isinstance(iso, str) and iso and os.path.isfile(iso) else ""

    def cloud_only(self, path):
        """The file's data is not on this PC (a OneDrive placeholder)."""
        return bool(self.native and self.native.cloud_only(path))

    @staticmethod
    def iso_missing(settings):
        """No disc image: none chosen yet, or the chosen one was moved, renamed or is on a drive that is not there."""
        saved = (settings or {}).get("iso") or ""
        return i18n.message("ps2.iso_gone", file=i18n.literal(os.path.basename(saved))) if saved else "@ps2.iso_choose_first"

    def _disc(self, key, **values):
        return i18n.message(key, disc=self.profile["disc"], serial=self.profile["serial"], **values)

    def refusal(self, reason=""):
        """Why the build's full check refused the disc: its last line names the reason."""
        return self._disc("ps2.iso_wrong" if reason in ("", "wrong_disc", "wrong_region", "not_iso", "packed", "bin_cue")
                          else "ps2.iso_other_copy")

    def verify_iso(self, path):
        """(True, "") for an image of this game's USA disc, else (False, why). The release's own quick check: the
        name in SYSTEM.CNF, the size and the game program's checksum. The build reads the whole disc (exit 2)."""
        if self.native is None:
            return False, "@ps2.folder_incomplete"
        path = os.fspath(path)
        ok, _english, kind = self.native.accept_iso(path)
        if ok:
            return True, ""
        if kind == "version":
            return False, self._disc("ps2.iso_other_copy")
        if kind == "missing":
            return False, i18n.message("ps2.iso_gone", file=i18n.literal(os.path.basename(path)))
        if path.lower().endswith(".bin"):       # an ISO already, on a drive that cannot give it a second name
            return False, "@disc_image.rename"
        if not path.lower().endswith(".iso"):
            return False, "@ps2.iso_not_iso"
        return False, self.other_disc(self.native.iso_disc_id(path))

    def wanted_disc(self):
        """(the disc's program, bytes of the ISO or 0): what a .cue/.bin must hold before it is converted."""
        size = getattr(getattr(self.native, "P", None), "iso_size", 0)
        return self.profile["boot"], size if isinstance(size, int) else 0

    def other_disc(self, found):
        """Why an image with the program `found` ("" or None = none was found) is not this game's disc."""
        if found and found != self.profile["boot"]:
            disc = self.game_profile().get("disc")
            other = (disc.get("other") if isinstance(disc, dict) else None) or {}
            name = other.get(found) if isinstance(other, dict) else ""
            serial = found.replace("_", "-").replace(".", "")
            if isinstance(name, str) and name:
                return self._disc("ps2.iso_other_disc", name=i18n.literal(name), found=i18n.literal(serial))
            return self._disc("ps2.iso_unknown_disc", found=i18n.literal(serial))
        return self._disc("ps2.iso_damaged" if found else "ps2.iso_not_game")

    # ---------------------------------------------------------------- the two commands
    def build_command(self, iso, force=False):
        python = portable_python(self.root)
        if not python or not os.path.isfile(self.build_script()):
            raise RuntimeError("@ps2.folder_incomplete")
        command = [python, "-I", "-X", "utf8", "-u", self.build_script(), "--game", self.game, "--iso", iso]
        return command + ["--force"] if force else command

    def game_env(self, settings, language="en", online=False):
        """The player program's environment for these settings: the release's own list, in this launcher's language."""
        settings = dict(settings, language=language)
        env = self.native.game_env(settings)
        env["PS2G_LOADING_TEXT"] = self.native.loading_text(settings, online)
        return env


class ReleaseBuild(ProcessBuild):
    """The build script, started by the release's own start_build(): below normal priority, in a job that ends with
    this launcher (closed or crashed: no compiler stays behind), and with the note that tells the game's own launcher
    about it."""

    def __init__(self, core, command, on_line=None):
        self.on_line = on_line or (lambda _line: None)
        self.code, self.cancelled = None, False
        self.core = core
        core.native.interrupted_build()              # forget the note of a build that was cut off
        self.proc = core.native.start_build(command)
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        with io.TextIOWrapper(self.proc.stdout, encoding="utf-8", errors="replace") as output:
            for line in output:
                self.on_line(line.rstrip("\r\n"))
        code = self.proc.wait()
        self.core.native.close_build(self.proc)
        self.code = code


class GameRun:
    """One run of the player program. Its output goes to the log both launchers use (logs\\launcher\\last_run.log, the
    run before it is kept), never to a pipe nobody reads. wait() gives the record the settings file keeps."""

    def __init__(self, core, command, env):
        self.core = core
        os.makedirs(core.SAVE_DIR, exist_ok=True)
        self._log = core.native.open_run_log()
        self.log_path = self._log.name
        head = " ".join(f"{name[5:].lower()}={env.get(name)}" for name in LOGGED)
        self._log.write(f"start {time.strftime('%Y-%m-%d %H:%M:%S')} {core.game} {head}\n----\n".encode("utf-8", "replace"))
        self._log.flush()
        self.started = time.time()
        self._start_clock = time.monotonic()
        self._stopped = False
        try:
            self.proc = subprocess.Popen(command, cwd=core.root, env=env, stdin=subprocess.DEVNULL,
                                         stdout=self._log, stderr=subprocess.STDOUT, creationflags=NO_WINDOW)
        except BaseException:
            self._log.close()
            raise
        core.take_run_lock(self.proc.pid)

    def stop(self):
        self._stopped = True
        if self.proc.poll() is None:
            try:
                self.proc.terminate()
            except OSError:
                pass

    def wait(self):
        code = self.proc.wait() & 0xFFFFFFFF
        if self._stopped:
            # Ended by us, maybe while it compiled a shader: the renderer must not take that for a crash of the driver.
            # (An older release does not have it; it plays without.)
            forget = getattr(self.core.native, "forget_compiling", None)
            if callable(forget):
                forget()
        try:
            self._log.close()
        except OSError:
            pass
        # 0 = closed normally; 7 = the window was closed during an online session (a quit, said by the lobby);
        # a stop asked by this launcher is no failure either.
        return dict(time=time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.started)), exit=code,
                    ok=code in (0, 7) or self._stopped, log=self.log_path, note="",
                    seconds=round(time.monotonic() - self._start_clock, 1))


def exit_text(record):
    """What the Play page says about the last run ("" when it ended well)."""
    if not record or record.get("ok") is not False:
        return ""
    code = record.get("exit")
    return "@" + EXIT_TEXT[code] if code in EXIT_TEXT else i18n.message("ps2.exit_code", code=code)
