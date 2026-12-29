"""Tekken 4's Pad bindings page, editable like T5DR's: pick the device, select an action, press the new button (X clears),
presets. It edits controls.ini in the game's save folder, which the T4 runtime reads (PS2Recomp patch
99-ps2xRuntime-pad-bindings; format and model: openrecomp/t4_controls_ini.py). The game has to be closed while editing.

Rows are devices, like the page's other games: a keyboard layout for each player, and one row per XInput pad found.
Which player a pad plays as is stored in the file (`device =` lines) and chosen with the page's "Plays as" setting; its
bindings of the player it plays. DirectInput pads (DualShock without DS4Windows/Steam, generic pads) keep the game's fixed
layout and have no row.

Tekken 4 on the PS2: 1 = left punch = Square, 2 = right punch = Triangle, 3 = left kick = Cross, 4 = right kick = Circle.
"""
import os
import time
import shutil

from .. import pad_glyphs, t4_controls_ini as ini
from ..t4_pad_reader import Reader, pad_name

PLAYER_PAD_ID = ini.PLAYER_PAD_ID
CAPTURE_S = 5.0            # "Press a button": the countdown the page shows
HOLD_CANCEL_S = 1.0        # holding the pad's Back button (B) this long cancels a capture or ends the input test
LABELS = {"1": "@controls.slot.1", "2": "@controls.slot.2", "3": "@controls.slot.3", "4": "@controls.slot.4",
          "START": "@controls.slot.START", "SELECT": "@controls.slot.SELECT", "UP": "@controls.slot.UP",
          "DOWN": "@controls.slot.DOWN", "LEFT": "@controls.slot.LEFT", "RIGHT": "@controls.slot.RIGHT"}


class T4Controls:
    """controls_supported() / controls() and the edits of the Pad bindings page, on controls.ini."""

    # ---------------------------------------------------------------- hooks (tests replace them)
    def _t4c_path(self):
        """controls.ini in the game's save folder (the folder the game runs in): the runtime's default, and what the
        launcher also hands it as TEKKEN4_CONTROLS."""
        return os.path.join(self.core.SAVE_DIR, ini.FILE_NAME)

    def _t4c_reader(self):
        return Reader()

    def _t4c_clock(self):
        return time.monotonic()

    def controls_supported(self):
        return True

    def _t4c_open(self):
        session = getattr(self, "_t4c_session", None)
        if session is None:
            reader = self._t4c_reader()
            session = dict(model=ini.Controls.load(self._t4c_path()), reader=reader, slots=set(reader.step()),
                           pending=None, state=dict(state="idle"), active=True)
            try:
                with open(self._t4c_path() + ".bak", encoding="utf-8", errors="replace", newline="") as stream:
                    session["confirmed_custom"] = stream.read() == session["model"]._source_text
            except OSError:
                session["confirmed_custom"] = False
            self._t4c_session = session
            session["stamp"] = self._t4c_stamp()
        else:
            stamp = self._t4c_stamp()
            if stamp is not None and stamp != session.get("stamp"):
                try:
                    with open(self._t4c_path(), encoding="utf-8", errors="replace", newline="") as stream:
                        model = ini.Controls(self._t4c_path()).parse(stream.read())
                except FileNotFoundError:
                    model = ini.Controls(self._t4c_path())
                except OSError:
                    return session
                session["model"], session["stamp"] = model, stamp
        return session

    def _t4c_stamp(self):
        try:
            stat = os.stat(self._t4c_path())
            return stat.st_size, stat.st_mtime_ns
        except FileNotFoundError:
            return (0, 0)
        except OSError:
            return None

    # ---------------------------------------------------------------- what the page shows
    def _t4c_label(self, slot):
        if slot in ini.COMBO_TARGETS and len(ini.COMBO_TARGETS[slot]) > 2:
            return self.message("controls.slot.combo", keys=slot)        # "1+2+3+4 together": the names would not fit
        if slot in ini.COMBO_TARGETS:
            label = None
            for part in ini.COMBO_TARGETS[slot]:
                one = self._t4c_label(part)
                label = one if label is None else self.message("controls.slot.join", a=label, b=one)
            return label
        return LABELS.get(slot) or self.message("controls.slot.ps2", name=slot)

    def _t4c_device(self, session, pad_id):
        """(kind, player or None, XInput slot or None) of a row; RuntimeError("@controls.disconnected") if it is gone."""
        model = session["model"]
        if pad_id in (ini.KEYBOARD_ID, ini.KEYBOARD2_ID):
            return ini.KIND_KEYS, (0 if pad_id == ini.KEYBOARD_ID else 1), None
        if isinstance(pad_id, str) and pad_id.startswith(PLAYER_PAD_ID) and pad_id[len(PLAYER_PAD_ID):] in ("1", "2"):
            player = int(pad_id[len(PLAYER_PAD_ID):]) - 1       # a player whose pad is not plugged in: editable, not live
            if player not in model.resolve(session["slots"]).values():
                return ini.KIND_PAD, player, None
            raise RuntimeError("@controls.disconnected")
        if isinstance(pad_id, str) and pad_id.startswith(ini.PAD_ID) and pad_id[len(ini.PAD_ID):].isdigit():
            slot = int(pad_id[len(ini.PAD_ID):])
            if slot in session["slots"]:
                return ini.KIND_PAD, model.resolve(session["slots"]).get(slot), slot
        raise RuntimeError("@controls.disconnected")

    def _t4c_row(self, session, pad_id, kind, player, name, slot=None):
        model = session["model"]
        device_kind = ini.DEVICE_KEYS if kind == ini.KIND_KEYS else ini.DEVICE_PAD
        dtype = pad_glyphs.device_type(device_kind)
        shown = 0 if player is None else player          # an unassigned device shows player 1's bindings, read only
        slots = []
        order = [(s, g) for s, g, _t in ini.SLOTS if g == "attack"] + [(c, "macro") for c in ini.COMBO_IDS]             + [(s, g) for s, g, _t in ini.SLOTS if g != "attack"]
        for slot_id, group in order:
            sources = model.plain_sources(shown, kind, slot_id) if slot_id in ini.SLOT_IDS                 else model.sources(shown, kind, slot_id)
            slots.append(dict(id=slot_id, label=self._t4c_label(slot_id), group=group, sources=sources,
                              value=" / ".join(sources) or "@controls.unbound",
                              glyphs=[pad_glyphs.glyph(dtype, s) for s in sources],
                              text=" / ".join(pad_glyphs.glyph_text(dtype, s) for s in sources)))
        if kind == ini.KIND_KEYS:
            pinned = player
        else:
            pinned = model.pinned_player(slot)
        return dict(id=pad_id, name=name, port=-1 if player is None else player, kind=device_kind, type=dtype,
                    label=self.message("controls.pad", port=shown + 1, name=name) if player is not None
                    else self.message("controls.unassigned", name=name),
                    slots=slots, disabled=player is None,
                    features=dict(test=slot is not None or kind == ini.KIND_KEYS, clear=True, reset=True, presets=True,
                                  options=False,
                                  player=slot is not None and slot < 4),
                    presets=ini.presets_for(kind), preset=model.current_preset(shown, kind), player=pinned)

    def controls(self):
        session = self._t4c_open()
        model, slots = session["model"], session["slots"]
        resolved = model.resolve(slots)
        rows = [self._t4c_row(session, pad_id, ini.KIND_KEYS, player, "@controls.t4_keyboard")
                for player, pad_id in enumerate((ini.KEYBOARD_ID, ini.KEYBOARD2_ID))]
        for row in rows:
            row["active"] = model.players[row["port"]].keyboard
        for slot in sorted(slots):
            rows.append(self._t4c_row(session, ini.PAD_ID + str(slot), ini.KIND_PAD, resolved.get(slot),
                                      getattr(session["reader"], "name", pad_name)(slot),
                                      slot))
        if slots:       # a player without a pad still has bindings: a tab to edit them (P2 before the second pad comes)
            for player in range(ini.PLAYERS):
                if player not in resolved.values():
                    rows.append(self._t4c_row(session, PLAYER_PAD_ID + str(player + 1), ini.KIND_PAD, player,
                                              "@controls.t4_pad_none"))
        if not slots:
            row = self._t4c_row(session, ini.NO_PAD_ID, ini.KIND_PAD, None, "@controls.t4_pad_none")
            row.update(features={}, presets=[], preset=ini.PRESET_DEFAULT, player=None, label="@controls.t4_pad_none")
            rows.append(row)
        rows.sort(key=lambda r: r["port"] if r["port"] >= 0 else 9)     # P1's tabs, then P2's (stable)
        return rows

    def controls_local_setup(self):
        self.controls_online_selection()       # discard the obsolete online-player choice from earlier versions
        session = self._t4c_open()
        model = session["model"]
        used = [{source for sources in model.effective(p, ini.KIND_KEYS).values() for source in sources} for p in range(2)]
        return dict(mode=model.local_setup(), online_hint="@controls.local.online_t4",
                    custom_available=model.custom_available(),
                    confirm_custom=model.local_setup() == "custom" and not model.custom_available()
                    and not session.get("confirmed_custom"),
                    keyboard_overlap=all(p.keyboard for p in model.players) and bool(used[0] & used[1]),
                    keys_help={"p%d_%s" % (p + 1, group): " ".join(
                        "/".join(model.plain_sources(p, ini.KIND_KEYS, slot)) or "—" for slot in slots)
                        for p in range(2) for group, slots in (("directions", ("UP", "LEFT", "DOWN", "RIGHT")),
                                                                  ("attacks", ("1", "2", "3", "4")))})

    def controls_set_local_setup(self, mode, confirmed=False):
        if self.running():
            raise RuntimeError("@controls.running")
        session = self._t4c_open()
        if session["model"].local_setup() == "custom" and not session["model"].custom_available() and mode != "custom":
            if not confirmed and not session.get("confirmed_custom"):
                raise RuntimeError("@controls.local.replace_custom")
            path = self._t4c_path()
            if os.path.isfile(path) and not os.path.exists(path + ".bak"):
                shutil.copyfile(path, path + ".bak")
            session["confirmed_custom"] = True
        self.cancel_binding()
        self._t4c_write(session, lambda model: model.set_local_setup(mode))
        return True

    # ---------------------------------------------------------------- the live strip and the input test
    def _t4c_held(self, session, kind, slot):
        return session["reader"].keys_held() if kind == ini.KIND_KEYS else session["reader"].pad_held(slot)

    def controls_input(self, pad_id):
        """Held bindings: dict(lit=[slot ids], notation). A pad is read whenever the page asks (the live strip); the
        keyboard only while the input test runs (it is a global key state, never read just because the page is open)."""
        session = getattr(self, "_t4c_session", None)
        if session is None:
            return dict(lit=[], notation="")
        pending = session["pending"]
        if pending and pending.get("test") and pending["pad"] == pad_id:
            kind, player, devslot = pending["kind"], pending["player"], pending["devslot"]
        else:
            try:
                kind, player, devslot = self._t4c_device(session, pad_id)
            except RuntimeError:
                return dict(lit=[], notation="")
            if kind != ini.KIND_PAD or player is None or devslot is None:
                return dict(lit=[], notation="")
        held = self._t4c_held(session, kind, devslot)
        model = session["model"]
        lit = [slot for slot in ini.SLOT_IDS if held & set(model.sources(player, kind, slot))]
        names = [ini.PS2_BUTTON.get(slot, slot) for slot in lit]
        lit += [c for c in ini.COMBO_IDS if held & set(model.sources(player, kind, c))]
        return dict(lit=lit, notation=pad_glyphs.notation(names))

    def begin_input_test(self, pad_id):
        session = self._t4c_open()
        self.poll_binding()
        kind, player, slot = self._t4c_device(session, pad_id)
        if player is None or kind == ini.KIND_PAD and slot is None:
            raise RuntimeError("@controls.disconnected")
        session["pending"] = dict(pad=pad_id, test=True, kind=kind, player=player, devslot=slot, back_since=None,
                                  baseline=set())
        session["state"] = dict(state="test")

    # ---------------------------------------------------------------- capture
    def _t4c_editable(self, pad_id, any_port=False):
        if self.running():
            raise RuntimeError("@controls.running")
        session = self._t4c_open()
        kind, player, slot = self._t4c_device(session, pad_id)
        if player is None and not any_port:
            raise RuntimeError("@controls.disconnected")
        return session, kind, player, slot

    def begin_binding(self, pad_id, slot_id):
        session, kind, player, slot = self._t4c_editable(pad_id)
        if slot_id not in ini.PAGE_SLOT_IDS:
            raise ValueError("@controls.unsupported")
        if kind == ini.KIND_PAD and slot is None:
            raise RuntimeError("@controls.disconnected")        # no pad plays as this player yet
        self.poll_binding()
        now = self._t4c_clock()
        session["pending"] = dict(pad=pad_id, slot=slot_id, kind=kind, player=player, devslot=slot, deadline=now + CAPTURE_S,
                                  baseline=set(self._t4c_held(session, kind, slot)), back_since=None)
        session["state"] = dict(state="waiting", left=CAPTURE_S)

    def poll_binding(self, active=True):
        session = getattr(self, "_t4c_session", None)
        if session is None:
            if not active:
                return dict(state="idle")
            session = self._t4c_open()
        session["active"] = bool(active)
        if not active:
            self._t4c_pause(session)
            return dict(session["state"])
        now = self._t4c_clock()
        session["slots"] = set(session["reader"].step())
        pending = session["pending"]
        if pending is None:
            return dict(session["state"])
        try:
            kind, player, slot = self._t4c_device(session, pending["pad"])
        except RuntimeError:
            session["pending"] = None
            session["state"] = dict(state="disconnected")
            return dict(session["state"])
        if player != pending["player"]:
            session["pending"] = None
            session["state"] = dict(state="disconnected")
            return dict(session["state"])
        held = self._t4c_held(session, kind, slot)
        back = kind == ini.KIND_PAD and "B" in held
        if pending.get("test"):
            if back:
                pending["back_since"] = pending["back_since"] if pending["back_since"] is not None else now
                if now - pending["back_since"] >= HOLD_CANCEL_S:
                    session["pending"] = None
                    session["state"] = dict(state="cancelled")
                    return dict(session["state"])
            else:
                pending["back_since"] = None
            session["state"] = dict(state="test", back=pending["back_since"] is not None)
            return dict(session["state"])
        if pending.get("holding"):
            return self._t4c_holding(session, pending, held, now)
        if now >= pending["deadline"]:
            session["pending"] = None
            session["state"] = dict(state="timeout")
            return dict(session["state"])
        pending["baseline"] &= held                   # a button held when the capture began counts once it is let go
        pressed = held - pending["baseline"]
        if not pressed:
            session["state"] = dict(state="waiting", left=max(0.0, pending["deadline"] - now))
        elif len(pressed) > 1:
            pending["baseline"] = set(held)
            session["state"] = dict(state="multi")
        else:
            source = next(iter(pressed))
            pending["source"] = source
            if kind == ini.KIND_KEYS and source in ini.GAME_KEYS:
                session["pending"] = None
                session["state"] = dict(state="game_key", source=source)
            elif kind == ini.KIND_KEYS and source == "ESC":
                session["pending"] = None             # Esc is the launcher's own Back: it cancels instead of binding
                session["state"] = dict(state="cancelled")
            elif kind == ini.KIND_PAD and source == "B":
                pending["holding"] = True             # B is the pad's Back: a short tap binds B, one second cancels
                pending["back_since"] = now
                session["state"] = dict(state="waiting", left=0.0, holding=True)
            else:
                self._t4c_captured(session, pending)
        return dict(session["state"])

    def _t4c_holding(self, session, pending, held, now):
        if "B" in held and now - pending["back_since"] >= HOLD_CANCEL_S:
            session["pending"] = None
            session["state"] = dict(state="cancelled")
        elif "B" in held:
            session["state"] = dict(state="waiting", left=0.0, holding=True)
        else:
            pending.pop("holding")
            self._t4c_captured(session, pending)
        return dict(session["state"])

    def _t4c_captured(self, session, pending):
        """A button was chosen: ready, or a conflict naming the action(s) that have it and what the old owner would get."""
        model, source, slot = session["model"], pending["source"], pending["slot"]
        player, kind = pending["player"], pending["kind"]
        others = [o for o in model.holders(player, kind, source) if o != slot]
        if not others:
            session["state"] = dict(state="ready", source=source)
            return
        state = dict(state="conflict", source=source, conflicts=[self._t4c_label(o) for o in others])
        given = [s for s in model.sources(player, kind, slot) if s != source]
        pending.pop("swap_slot", None)
        combo = slot in ini.COMBO_TARGETS or others[0] in ini.COMBO_TARGETS
        if len(others) == 1 and given and not combo:
            pending["swap_slot"], pending["given"] = others[0], given
            state["swap"] = dict(slot=self._t4c_label(others[0]), sources=given)
        session["state"] = state

    def accept_binding(self, swap=True):
        """Saves the captured button. With `swap`, the action that had it gets this action's old button."""
        if self.running():
            raise RuntimeError("@controls.running")
        session = self._t4c_open()
        pending = session["pending"]
        if pending is None or "source" not in pending or pending.get("test"):
            raise RuntimeError("@controls.disconnected")
        player, kind, slot, source = pending["player"], pending["kind"], pending["slot"], pending["source"]
        other, given = pending.get("swap_slot"), pending.get("given") or []

        def change(model):
            if slot in ini.COMBO_TARGETS:
                model.bind_combo(player, kind, slot, [source])
                return
            model.set_plain(player, kind, slot, [source])
            model.release(player, kind, source, keep=slot)
            if swap and other is not None:
                kept = model.sources(player, kind, other)
                model.set_plain(player, kind, other, kept + [s for s in given if s not in kept])

        self._t4c_write(session, change)
        session["pending"] = None
        session["state"] = dict(state="done")

    def cancel_binding(self):
        session = getattr(self, "_t4c_session", None)
        if session is not None:
            session["pending"] = None
            session["state"] = dict(state="idle")

    def _t4c_write(self, session, change):
        """Runs `change(model)` and saves. On any failure the model is read from the file again (its old bindings)."""
        try:
            change(session["model"])
            session["model"].save()
            session["model"] = ini.Controls(self._t4c_path()).parse(session["model"].text())
            session["stamp"] = self._t4c_stamp()
        except Exception:
            session["model"] = ini.Controls.load(self._t4c_path())
            self.cancel_binding()
            raise

    # ---------------------------------------------------------------- whole-device edits
    def clear_binding(self, pad_id, slot_id):
        session, kind, player, _slot = self._t4c_editable(pad_id)
        if slot_id not in ini.PAGE_SLOT_IDS:
            raise ValueError("@controls.unsupported")
        if slot_id in ini.COMBO_TARGETS:
            self._t4c_write(session, lambda model: model.clear_combo(player, kind, slot_id))
        else:
            self._t4c_write(session, lambda model: model.set_plain(player, kind, slot_id, []))

    def reset_controls(self, pad_id):
        session, kind, player, _slot = self._t4c_editable(pad_id)
        self._t4c_write(session, lambda model: model.reset(player, kind))
        if kind == ini.KIND_KEYS:
            session["reset_keyboard_player"] = player

    def controls_fix_keyboard_overlap(self):
        if self.running():
            raise RuntimeError("@controls.running")
        session = self._t4c_open()
        player = session.get("reset_keyboard_player", 1)
        self._t4c_write(session, lambda model: model._local_keys((0, 1), generate=player))
        return True

    def apply_preset(self, pad_id, preset_id):
        session, kind, player, _slot = self._t4c_editable(pad_id)
        if preset_id not in {pid for pid, _label in ini.presets_for(kind)}:
            raise ValueError("@controls.unsupported")
        self._t4c_write(session, lambda model: model.apply_preset(player, kind, preset_id))

    def set_control_player(self, pad_id, port):
        """This device plays as player `port` (0-based); None: the game's own order again."""
        session, kind, _player, slot = self._t4c_editable(pad_id, any_port=True)
        if port not in (None, 0, 1):
            raise ValueError("@controls.unsupported")
        if kind == ini.KIND_KEYS:
            # Keyboard rows identify a player's own bindings; the local setup chooses which are enabled.
            if port != _player:
                raise ValueError("@controls.unsupported")
        else:
            self._t4c_write(session, lambda model: model.assign_pad(slot, port))

    @staticmethod
    def _t4c_pause(session):
        pause = getattr(session["reader"], "pause", None)
        if callable(pause):
            pause()

    def controls_close(self):
        session = getattr(self, "_t4c_session", None)
        if session is not None:
            self._t4c_pause(session)
        self._t4c_session = None
