# SPDX-License-Identifier: MIT
"""What Tekken 4 and the PS2 games (ps2.py) do the same way: a game that is built on the player's PC from their own
disc image and started by this launcher.

Taken out of the Tekken 4 adapter (t4.py) as it was: one game process per PC behind a reservation, the wait for its
end, the disc image check on a worker (the same file stays verified while its path, size and time are the same), the
folder / zip row, and the build output's "[k/n] step - text" lines. Each game keeps what is its own: its core (the
object that knows the game's files and commands), its settings, its build command and its sentences.

The adapter supplies the disc and installation messages.
"""
import os
import re
import threading

from .. import disc_image, i18n
from .base import Adapter

STEP_RE = re.compile(r"^\[(\d+)/(\d+)\]\s+(\w+)\s+-\s+(.*)$")


def friendly_time(stamp):
    """2026-10-30 02:06:42 -> 30.10., 02:06"""
    if not isinstance(stamp, str):
        return "@never"
    m = re.match(r"\d{4}-(\d\d)-(\d\d) (\d\d:\d\d)", stamp or "")
    return f"{m.group(2)}.{m.group(1)}., {m.group(3)}" if m else "@never"


def iso_stamp(path):
    """(path, size, time) of a file, None when it cannot be read: what "the same file" means for a verified ISO."""
    try:
        info = os.stat(path)
        return os.path.normcase(os.path.abspath(path)), info.st_size, info.st_mtime_ns
    except OSError:
        return None


class RecompGame(Adapter):
    """The shared machinery. A subclass sets `core` (find_runtime, effective_iso, verify_iso, save_settings, the run
    lock) and `s` (its settings), and gives: _start(extra_env), _building(), _online_work_active(), region_problem(),
    _new_launch_guard(), _game_process_running(image) and _install_source()."""
    iso_prefix = "iso."
    work_busy = "@t4.work_busy"
    install_failed = "@t4.install_failed"
    net_env = ""                     # the environment variable that marks an online start ("TEKKEN4_NET")
    iso_config_key = ""              # launcher config: {install folder: [path, size, time]} of the verified ISO

    # ---------------------------------------------------------------- hooks
    def _new_launch_guard(self):
        """The reservation that keeps a second game process of this game off this PC (launch_guard.LaunchGuard)."""
        raise NotImplementedError

    def _game_process_running(self, image):
        """True / False, or None when Windows could not say (t5_online.game_process_running)."""
        raise NotImplementedError

    def _install_source(self):
        """install_source(manifest, config, path) of this game's release layout."""
        raise NotImplementedError

    # ---------------------------------------------------------------- playing
    def start(self, extra_env=None):
        with self._play_lock:
            if self._source_state["running"] or self._building():
                raise RuntimeError(self.work_busy)
            if self._online_work_active() and not (extra_env or {}).get(self.net_env):
                raise RuntimeError("@online.game_running")
            proc = getattr(self.run, "proc", None)
            if callable(getattr(proc, "poll", None)) and self.running():
                raise RuntimeError("@online.game_running")
            previous = getattr(self, "_launch_guard", None)
            if previous is not None and proc is not None and proc.poll() is not None:
                previous.release()
            reservation = self._new_launch_guard().acquire()
            started = False
            try:
                exe, _why = self.core.find_runtime(self.s)
                if not exe:
                    raise RuntimeError("@online.build_required")
                active = self._game_process_running(os.path.basename(exe))
                if active is None:
                    raise RuntimeError("@online.process_unknown")
                if active:
                    raise RuntimeError("@online.game_running")
                pid = self._start(extra_env)
                started = True
                self._launch_guard = reservation
                run = self.run
                reservation.watch(lambda: self._launch_active(run))
            except Exception:
                run = self.run
                proc = getattr(run, "proc", None)
                try:
                    active = callable(getattr(proc, "poll", None)) and self._launch_active(run)
                except Exception:
                    active = True
                if active:
                    if started:
                        try:
                            run.stop()
                        except Exception:  # noqa: BLE001 -- preserve the handle for another stop
                            pass
                    self._launch_guard = reservation
                    try:
                        reservation.watch(lambda: self._launch_active(run))
                    except Exception:  # noqa: BLE001 -- an unwatched reservation must stay held
                        pass
                else:
                    reservation.release()
                raise
            return pid

    def _launch_active(self, run):
        active = run.proc.poll() is None
        # A failed waiter cannot release the native lock; do so only after confirmed exit.
        if not active and getattr(self, "_unwaited_run", None) is run:
            with self._settings_lock:
                if self._unwaited_run is run:
                    self.core.release_run_lock()
                    self._unwaited_run = None
        return active

    def _wait(self, run):
        try:
            record = run.wait()
        finally:
            self.core.release_run_lock()
        with self._settings_lock:
            self.s["last_run"] = record
            self.core.save_settings(self.s)

    def running(self):
        return bool(self.run and self.run.proc and self._launch_active(self.run))

    def stop(self):
        if self.run:
            self.run.stop()
            if getattr(self, "_unwaited_run", None) is self.run:
                self._launch_active(self.run)

    # ---------------------------------------------------------------- the player's files: ISO and game folder
    def _save_pending(self):
        """What workers found goes into the launcher's config here, on the window's thread (nav asks build_state
        there). The file itself is written by the launcher (config_dirty -> Backend), never by the adapter: an
        adapter made in a test must not touch the player's real config.json."""
        if getattr(self, "_iso_save_pending", None):
            key, stamp = self._iso_save_pending
            self._iso_save_pending = None
            saved = self.config.get(self.iso_config_key)
            self.config[self.iso_config_key] = dict(saved if isinstance(saved, dict) else {}, **{key: stamp})
            self.config_dirty = True

    def _remembered_iso(self):
        """An ISO this launcher verified before stays verified while it is the same file (path, size, time): a
        restart (for example after installing the build tools) must not send the player back to choosing it."""
        try:
            iso = self.core.effective_iso(self.s) or ""
        except Exception:  # noqa: BLE001 -- unknown = check again
            return None
        saved = (self.config.get(self.iso_config_key) or {}).get(os.path.normcase(os.path.abspath(self.root)))
        stamp = self._iso_stamp(iso) if iso else None
        if stamp is not None and isinstance(saved, list) and [stamp[0], stamp[1], stamp[2]] == saved:
            return stamp
        return None

    def set_source(self, sid, path):
        if self._source_state["running"]:
            return self.adding_text if self._source_state["id"] == "folder" else self.checking_text
        if self._online_work_active() or self.running() or self._building():
            return self.work_busy
        if sid == "folder":
            self._source_state = dict(running=True, result="", id=sid, ok=False)
            try:
                self._source_thread = threading.Thread(target=self._replace_install, args=(path,), daemon=True)
                self._source_thread.start()
            except Exception:  # noqa: BLE001 -- keep source selection available if the worker cannot start
                self._source_state = dict(running=False, result=self.install_failed, id=sid, ok=False)
                return self.install_failed
            return self.adding_text
        self.iso_note = self.checking_text
        self._source_state = dict(running=True, result="", id=sid, ok=False)
        try:
            self._source_thread = threading.Thread(target=self._check_iso, args=(path,), daemon=True)
            self._source_thread.start()
        except Exception as error:  # noqa: BLE001 -- do not strand the source row in Checking
            self.iso_note = self.message(self.iso_prefix + "check_failed", error=str(error) or error.__class__.__name__)
            self._source_state = dict(running=False, result=self.iso_note, id=sid, ok=False)
            return self.iso_note
        return self.checking_text

    def _replace_install(self, path):
        try:
            result = self._install_source()(self.m, self.config, path)
        except Exception:  # noqa: BLE001 -- the registration result is shown by the source picker
            result = self.install_failed
        self._source_state = dict(running=False, result=result, id="folder", ok=result == "reload")

    @staticmethod
    def _iso_stamp(path):
        return iso_stamp(path)

    def _converting(self, done, total):
        percent = done * 100 // max(1, total)
        if percent != self._source_state.get("percent"):
            self.iso_note = self.message("disc_image.converting", percent=percent)
            self._source_state = dict(self._source_state, percent=percent)

    def _as_iso(self, path):
        """A .cue or .bin becomes an ISO in the game folder's "disc" (updates keep it); any other file is itself.
        Another disc is refused before anything is written."""
        if not disc_image.convertible(path):
            return path
        boot, size = self.core.wanted_disc()
        found = disc_image.probe(path)[0]
        if boot and found and found != boot:
            raise disc_image.DiscImageError("not_disc", boot=found)
        self._converting(0, 1)
        iso = disc_image.to_iso(path, os.path.join(self.root, "disc"), size, self._converting)
        self.iso_note = self.checking_text
        self._source_state = dict(self._source_state, percent=100)
        return iso

    def _disc_image_problem(self, error):
        if error.kind == "not_disc":
            reason = self.core.other_disc(error.boot) if error.boot else "@disc_image.not_disc"
            return self.message(self.iso_prefix + "refused", error=reason)
        return self.message("disc_image." + error.kind, file=i18n.literal(str(error)), mb=error.needed // 1_000_000 + 1)

    def _drop_refused(self, iso, chosen):
        """The ISO made from a refused copy goes again; the player's file and the ISO in use never do."""
        try:
            if iso != chosen and os.path.isfile(iso) and iso != self.core.effective_iso(self.s) \
                    and disc_image.inside(iso, os.path.join(self.root, "disc")):
                os.unlink(iso)
        except OSError:
            pass                        # it is only in the way of nothing; the next good copy replaces it

    def _check_iso(self, path):
        accepted = False
        try:
            region, chosen = self.region_problem(), path
            if not region:
                path = self._as_iso(path)
            before = self._iso_stamp(path)
            ok, reason = (False, region) if region else self.core.verify_iso(path)
            if not ok:
                self._drop_refused(path, chosen)
                result = self.message(self.iso_prefix + "refused", error=reason)
            elif before is None or before != self._iso_stamp(path):
                result = "@" + self.iso_prefix + "changed"
            else:
                with self._settings_lock:
                    settings = dict(self.s, iso=path)
                    self.core.save_settings(settings)
                    self.s["iso"] = path
                self._verified_iso = before
                self._iso_save_pending = (os.path.normcase(os.path.abspath(self.root)), list(before))
                accepted = True
                result = "@" + self.iso_prefix + "confirmed"
        except disc_image.DiscImageError as error:
            result = self._disc_image_problem(error)
        except Exception as error:  # noqa: BLE001 -- verifier or storage failures remain visible in Build
            result = self.message(self.iso_prefix + "check_failed", error=str(error) or error.__class__.__name__)
        self.iso_note = result
        self._source_state = dict(running=False, result=result, id="iso", ok=accepted)

    def source_state(self):
        self._save_pending()
        return dict(self._source_state)

    # ---------------------------------------------------------------- build output
    def _on_line(self, line):
        self.build_lines = (self.build_lines + [line])[-40:]
        if line.lstrip().startswith("FAILED at step "):
            # The script repeats its output tail after this diagnostic.
            self.build_error = line.strip()
        m = STEP_RE.match(line)
        if m:
            n, total, name = int(m.group(1)), int(m.group(2)), m.group(3)
            if self.build_step:
                self.build_done[self.build_step] = True
            self.build_step = name
            self.build_step_no = (n, total)
