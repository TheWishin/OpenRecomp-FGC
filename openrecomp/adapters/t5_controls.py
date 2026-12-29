"""Controller editing delegated to the installed launcher's editor and device reader.

The Pad bindings page (nav_controls_page) reads rows from controls() and edits through begin_binding / accept_binding,
apply_preset, reset_controls, clear_binding, set_control_option and set_control_player. Every edit is the installed
editor's own (controls_edit.ControlsEditor), so controls.ini keeps exactly the format the game reads."""
import hashlib
import importlib.util
import inspect
import os
import sys
import time
from types import SimpleNamespace

from .. import controls_file, i18n, pad_glyphs, pad_presets, t5_controls_ini
from .base import add_path
from .t5_coexist import readonly_imports

CAPTURE_S = 5.0            # "Press a button": the countdown the page shows
HOLD_CANCEL_S = 1.0        # holding the controller's Back button this long cancels a capture or ends the input test
BACK_SOURCE = {"xinput": "B", "dinput": "B3"}     # the launcher's own Back (pad.py): B / Circle
MAX_PLAYERS = 7            # [port1] .. [port7]
TK_MODULES = ("tkinter", "tkinter.ttk", "tkinter.font", "tkinter.messagebox", "tkinter.filedialog",
              "tkinter.simpledialog", "tkinter.colorchooser", "tkinter.scrolledtext", "tkinter.constants")


class _TkStandIn(type(sys)):
    """A name-only tkinter for T5DR's Controls screen module: launcher/controls_ui.py (1.1.2+) imports tkinter (and
    t5lobby.theme / dialogs, which subclass tk.Canvas) at the top, but the two classes we use, DevicePoller and Capture,
    never touch Tk. Our own Python has no Tk, so without this the import failed and the Pad bindings entry vanished
    (player report 2026-11-06, T5DR 1.2.1). Every attribute is an inert class; nothing of it is ever drawn."""

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        value = type(name, (), {"__init__": lambda self, *a, **k: None})
        setattr(self, name, value)
        return value


class _tk_stand_in:
    """While T5DR's controls modules import: the real tkinter when it works, else _TkStandIn modules, which are taken
    out of sys.modules again afterwards (nothing else of the launcher ever sees them)."""

    def __enter__(self):
        self.before = None
        try:
            import tkinter  # noqa: F401
            import tkinter.font  # noqa: F401
            import tkinter.ttk  # noqa: F401
            return self
        except Exception:  # ImportError, or a tkinter without its Tcl/Tk DLLs
            pass
        self.before = {name: sys.modules.get(name) for name in TK_MODULES}
        for name in TK_MODULES:
            sys.modules[name] = _TkStandIn(name)
            if "." in name:
                parent, _, child = name.rpartition(".")
                setattr(sys.modules[parent], child, sys.modules[name])
        return self

    def __exit__(self, *exc):
        for name, module in (self.before or {}).items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module
        return False


class _KeyboardEdge:
    def __init__(self, edge, key):
        self.edge, self.key = edge, key

    def __getattr__(self, name):
        return getattr(self.edge, name)


class Controls:
    def _controls_import(self, name, path):
        path = os.path.realpath(path)
        cached = sys.modules.get(name)
        if cached is not None:
            if not self._controls_origin(cached, path):
                raise ImportError("@controls.unsupported")
            return cached
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            with readonly_imports():
                spec.loader.exec_module(module)
        except Exception:
            sys.modules.pop(name, None)
            raise
        return module

    def _controls_api(self):
        if hasattr(self, "_controls_modules"):
            return self._controls_modules
        self._controls_modules = None
        launcher = os.path.join(self.root, "launcher")
        if not all(os.path.isfile(os.path.join(launcher, name)) for name in ("controls_edit.py", "controls_ui.py")):
            return None
        try:
            add_path(os.path.join(self.root, "lobby"))
            add_path(launcher)
            names = ("t5lobby", "t5lobby.padmap", "t5lobby.padnav", "controls_edit", "controls_ui")
            paths = (os.path.join(self.root, "lobby", "t5lobby", "__init__.py"),
                     os.path.join(self.root, "lobby", "t5lobby", "padmap.py"),
                     os.path.join(self.root, "lobby", "t5lobby", "padnav.py"),
                     os.path.join(launcher, "controls_edit.py"), os.path.join(launcher, "controls_ui.py"))
            for name, path in zip(names, paths):
                module = sys.modules.get(name)
                if module is not None and not self._controls_origin(module, path):
                    return None
            modules = []
            with _tk_stand_in():
                for name, path in zip(names, paths):
                    module = self._controls_import(name, path)
                    if not self._controls_origin(module, path):
                        return None
                    modules.append(module)
            _package, pm, pn, ce, ui = modules
            required = ((ce, ("DeviceRef", "controls_path", "mask_text")),
                        (ce.ControlsEditor, ("load", "controls", "sources", "table", "bind", "save")),
                        (ui.DevicePoller, ("step", "drain")), (ui.Capture, ("update",)),
                        (pm.PortMap, ("update",)), (pn, ("default_sources",)))
            if not all(callable(getattr(owner, name, None)) for owner, attrs in required for name in attrs):
                return None
            if not ce.SLOTS or not ce.SCOPE_PORT or not all(slot.key and slot.mask for slot in ce.SLOTS):
                return None
            self._controls_modules = (ce, ui, pm, pn)
        except Exception:  # optional installed modules must never prevent the launcher from opening
            return None
        return self._controls_modules

    @staticmethod
    def _controls_origin(module, path):
        return os.path.normcase(os.path.realpath(getattr(module, "__file__", ""))) == os.path.normcase(os.path.realpath(path))

    def controls_supported(self):
        return self._controls_api() is not None

    def _controls_open(self):
        if getattr(self, "_controls_session", None) is not None:
            return self._controls_session
        api = self._controls_api()
        if api is None:
            raise RuntimeError("@controls.unsupported")
        ce, ui, pm, pn = api
        env = self.s.env_overrides()
        path = ce.controls_path(self.s.out_dir, env)       # the file T5DR's own launcher edits and the game reads
        self._controls_migrate(path)
        editor = ce.ControlsEditor.load(path)
        session = dict(editor=editor, ports=pm.PortMap(editor.controls()), active=True,
                       capture=None, pending=None, state=dict(state="idle"), devices={})
        session["poller"] = ui.DevicePoller(self._controls_sources(pn), foreground=lambda: session["active"],
                                            controls=lambda: session["editor"].controls())
        session["checked"] = time.monotonic()
        self._controls_session = session
        return session

    def _controls_migrate(self, path):
        """OpenRecomp's own copy (before 0.1.7) goes into the shared file once; a failure never blocks the page."""
        legacy = getattr(self.s, "legacy_controls_paths", None)
        if not legacy:
            return
        try:
            self.controls_migration = controls_file.migrate(path, legacy)       # what was moved (for a log or a test)
        except Exception as error:  # noqa: BLE001 -- the private copy stays where it is, and is tried again next time
            self.controls_migration = [error]

    def _controls_refresh(self, session, now):
        """Stat the shared file; a locked file keeps the last complete editor and routing."""
        if session["pending"] is None:
            self._local_document(session)

    @staticmethod
    def _controls_sources(pn):
        """The installed reader's pads, and the keyboard too where that reader can read it (T5DR 1.1.2+)."""
        if hasattr(pn, "WinMMSource"):
            # Older T5DR readers include a driver that can terminate the process during enumeration.
            # Construct only their XInput, HID and keyboard sources; never call that default factory.
            env = os.environ
            sources = []
            fake = env.get("T5_PAD_FILE")
            if fake and callable(getattr(pn, "FileSource", None)):
                sources.append(pn.FileSource(fake))
            if os.name == "nt" and (not fake or env.get("T5_PAD_DEVICES") == "1"):
                xi = pn.XInputSource()
                sources.extend((xi, pn.HidSource(env=env, xinput_present=lambda: bool(xi.slots))))
                keyboard = getattr(pn, "KeyboardSource", None)
                if callable(keyboard):
                    sources.append(keyboard())
            return sources
        try:
            if "keyboard" in inspect.signature(pn.default_sources).parameters:
                return pn.default_sources(keyboard=True)
        except (TypeError, ValueError):
            pass
        return pn.default_sources()

    def _local_document(self, session):
        path = session["editor"].path
        cached = session.get("local_document")
        try:
            try:
                info = os.stat(path)
                stamp = (info.st_mtime_ns, info.st_size)
            except FileNotFoundError:
                stamp = None
            if cached is not None and session.get("local_stamp") == stamp:
                return cached
            if cached is None and hasattr(session["editor"], "disk_bytes"):
                data = session["editor"].disk_bytes or b""
            else:
                try:
                    with open(path, "rb") as stream:
                        data = stream.read()
                except FileNotFoundError:
                    data = b""
            document = t5_controls_ini.Document(data.decode("latin-1"))
            if cached is not None:
                editor = self._controls_modules[0].ControlsEditor.load(path)
                if data and getattr(editor, "disk_bytes", data) is None:
                    return cached
                session["editor"] = editor
            session.update(local_document=document, local_stamp=stamp, local_bytes=data)
            return document
        except OSError:
            return cached if cached is not None else t5_controls_ini.Document()

    def controls_local_setup(self):
        session = self._controls_open()
        document = self._local_document(session)
        mode = document.mode()
        selection = self.controls_online_selection()
        hint = "" if mode == "one" and selection is None else "@controls.local.online_t5"
        history = document.history
        overlap = False
        if document.keyboard_port("keys1") >= 0 and document.keyboard_port("keys2") >= 0:
            try:
                sets = [{key for values in document._own_keys(section).values() for key in values}
                        for section in ("keys1", "keys2")]
                overlap = bool(sets[0] & sets[1])
            except RuntimeError:
                pass
        remembered = self.config.get("controls_custom_confirmed", {})
        signature = hashlib.sha256(session.get("local_bytes", b"")).hexdigest()
        confirmed = session.get("custom_confirmed", False) or (isinstance(remembered, dict) and remembered.get(self.m["id"]) == signature)
        return dict(mode=mode, online_hint=hint, online_player=selection,
                    custom_available=mode == "custom" or bool(history and history["mode"] == "custom"),
                    confirm_custom=mode == "custom" and history is None and not confirmed,
                    keys_help=document.keyboard_help(), keyboard_overlap=overlap)

    def controls_set_local_setup(self, mode, confirmed=False):
        if self.running():
            raise RuntimeError("@controls.running")
        session = self._controls_open()
        document = self._local_document(session)
        custom = document.mode() == "custom" and document.history is None
        if custom and mode != "custom" and not confirmed and self.controls_local_setup()["confirm_custom"]:
            raise RuntimeError("@controls.local.replace_custom")
        document = t5_controls_ini.Document(document.serialized())
        text = document.setup(mode)
        if custom and confirmed:
            session["custom_confirmed"] = True
            remembered = self.config.get("controls_custom_confirmed", {})
            remembered = dict(remembered) if isinstance(remembered, dict) else {}
            remembered[self.m["id"]] = hashlib.sha256(session.get("local_bytes", b"")).hexdigest()
            self.config["controls_custom_confirmed"] = remembered
            self.config_dirty = True
        path = session["editor"].path
        if custom and mode != "custom":
            try:
                with open(path + ".bak", "xb") as stream:
                    stream.write(session.get("local_bytes", b""))
            except FileExistsError:
                pass
        controls_file.atomic_write(path, text.encode("latin-1"))
        session["editor"] = self._controls_modules[0].ControlsEditor.load(path)
        session.pop("local_document", None)
        self._local_document(session)
        self.cancel_binding()
        self.controls_set_online_player(None)
        self.poll_binding()
        return True

    def controls_fix_keyboard_overlap(self):
        if self.running():
            raise RuntimeError("@controls.running")
        session = self._controls_open()
        document = self._local_document(session)
        player = session.get("reset_keyboard", "keys2")
        other = "keys1" if player == "keys2" else "keys2"
        blocked = {key for values in document._own_keys(other).values() for key in values}
        plan = t5_controls_ini.generate_keys(blocked)
        document.set(player, "preset", "tekken" if player == "keys1" else "numpad")
        for target, source in plan.items():
            document.set(player, target, source)
        path = session["editor"].path
        if document.history:
            document.history["applied"] = document.render()
        text = document.serialized()
        controls_file.atomic_write(path, text.encode("latin-1"))
        session["editor"] = self._controls_modules[0].ControlsEditor.load(path)
        session.pop("local_document", None)
        self._local_document(session)
        return True

    def _keyboard_devices(self, session, devices):
        """Both sections share one physical keyboard reader; each keeps its own binding scope."""
        devices = list(devices)
        keyboard = next((dev for dev in devices if str(dev.kind).startswith("keys")), None)
        if keyboard is None:
            return devices
        present = {dev.kind for dev in devices}
        for kind in ("keys1", "keys2"):
            if kind not in present:
                devices.append(SimpleNamespace(kind=kind, key=kind, name=keyboard.name, vid=0, pid=0, slot=None))
                session.setdefault("keyboard_alias", {})[kind] = keyboard.key
        return devices

    def _keyboard_port(self, session, dev):
        if not str(dev.kind).startswith("keys"):
            return session["ports"].port.get(dev.key, -1)
        return self._local_document(session).keyboard_port(dev.kind)

    @staticmethod
    def _binding_port(dev, port):
        return (1 if dev.kind == "keys2" else 0) if str(dev.kind).startswith("keys") and port < 0 else port

    @staticmethod
    def _held(session, key):
        alias = session.get("keyboard_alias", {}).get(key, key)
        return session["poller"].held.get(alias)

    # ---------------------------------------------------------------- what the page shows
    @classmethod
    def _control_label(cls, key):
        """An action's name: 1 = Left punch, 1+2 = Left punch + Right punch, L1 = PS3 L1 button."""
        parts = key.split("+")
        if len(parts) > 1 and all(p in ("1", "2", "3", "4") for p in parts):
            label = cls._control_label(parts[0])
            for p in parts[1:]:
                label = i18n.message("controls.slot.join", a=label, b=cls._control_label(p))
            return label
        return {"1": "@controls.slot.1", "2": "@controls.slot.2", "3": "@controls.slot.3", "4": "@controls.slot.4",
                "START": "@controls.slot.START", "SELECT": "@controls.slot.SELECT", "UP": "@controls.slot.UP",
                "DOWN": "@controls.slot.DOWN", "LEFT": "@controls.slot.LEFT", "RIGHT": "@controls.slot.RIGHT"}.get(key) or (
            i18n.message("controls.slot.combo", keys=key) if "+" in key else
            i18n.message("controls.slot.ps3", name=key) if key in ("L1", "R1", "L2", "R2", "L3", "R3") else key)

    @staticmethod
    def _slot_group(slot):
        group = getattr(slot, "group", "")
        if group:
            return group
        key = slot.key
        return ("attack" if key in ("1", "2", "3", "4") else "macro" if "+" in key
                else "dir" if key in ("UP", "DOWN", "LEFT", "RIGHT") else "menu")

    @staticmethod
    def _scope(ce, ref):
        """A keyboard player has one section ([keys1]); a pad's edits go to its player's section ([port1.xinput])."""
        if str(ref.kind).startswith("keys"):
            return getattr(ce, "SCOPE_KIND", "kind")
        return ce.SCOPE_PORT

    def _ref(self, session, key):
        dev = session["devices"].get(key)
        if dev is None:
            return None, None
        port = self._binding_port(dev, self._keyboard_port(session, dev))
        return dev, self._controls_modules[0].DeviceRef(dev.kind, port, dev.vid, dev.pid)

    def _editable(self, key, any_port=False):
        """(session, device, ref) of a connected controller that has a player (`any_port`: or none yet); the game
        must not run."""
        if self.running():
            raise RuntimeError("@controls.running")
        session = self._controls_open()
        dev, ref = self._ref(session, key)
        if dev is None or ref.port < 0 and not any_port:
            raise RuntimeError("@controls.disconnected")
        return session, dev, ref

    def _features(self, session, ref):
        ce = self._controls_modules[0]
        editor = session["editor"]
        pads = not str(ref.kind).startswith("keys")
        return dict(test=True, clear=callable(getattr(editor, "clear", None)), reset=callable(getattr(editor, "reset", None)),
                    presets=callable(getattr(editor, "apply_recipe", None)) and bool(getattr(ce, "RECIPE_BY_ID", None)),
                    options=pads and callable(getattr(editor, "set_port_option", None))
                    and callable(getattr(editor, "socd_of", None)) and callable(getattr(editor, "stick_of", None)),
                    player=callable(getattr(editor, "assign_port" if pads else "assign_keyboard", None)))

    def _presets(self, session, dev, ref):
        """[(id, label)] of pad_presets.PRESETS that the installed editor can apply to this controller."""
        ce = self._controls_modules[0]
        recipes = getattr(ce, "RECIPE_BY_ID", None) or {}
        out = []
        for pid, label, plan in pad_presets.PRESETS:
            step = pad_presets.step(plan, ref.kind)
            if step is None:
                continue
            kind, what = step
            if kind == "recipe" and (what not in recipes or ref.kind not in recipes[what].specs
                                     or not callable(getattr(session["editor"], "apply_recipe", None))):
                continue
            if kind in ("reset", "lines") and not callable(getattr(session["editor"], "reset", None)):
                continue
            out.append((pid, label))
        return out

    def _current_preset(self, session, ref):
        """The preset the controller's bindings equal now, or "custom"."""
        editor = session["editor"]
        for pid, _label, plan in pad_presets.PRESETS:
            step = pad_presets.step(plan, ref.kind)
            if step and step[0] == "lines":
                if all(list(editor.sources(ref, key)) == list(srcs) for key, srcs in pad_presets.LINES[step[1]]):
                    return pid
        detect = getattr(editor, "detect_recipe", None)
        recipe = detect(ref) if callable(detect) else None
        return pad_presets.RECIPE_PRESET.get(recipe, "custom") if recipe else "custom"

    def _pinned(self, session, dev, ref):
        editor = session["editor"]
        if str(ref.kind).startswith("keys"):
            pinned = getattr(editor, "keyboard_pinned", None)
            return pinned(ref.kind) if callable(pinned) else None
        pinned = getattr(editor, "pinned", None)
        if not callable(pinned):
            return None
        spec = pad_presets.device_spec(dev).lower()
        for p in range(MAX_PLAYERS):
            if str(pinned(p) or "").strip().lower() == spec:
                return p
        return None

    def controls(self):
        session = getattr(self, "_controls_session", None)
        if session is None:
            return []
        ce = self._controls_modules[0]
        self._local_document(session)
        editor = session["editor"]
        rows = []
        for key, dev in session["devices"].items():
            port = self._keyboard_port(session, dev)
            ref = ce.DeviceRef(dev.kind, self._binding_port(dev, port), dev.vid, dev.pid)
            dtype = pad_glyphs.device_type(dev.kind, dev.vid, dev.pid)
            slots = []
            for slot in ce.SLOTS:
                sources = list(editor.sources(ref, slot.key))
                slots.append(dict(id=slot.key, label=self._control_label(slot.key), group=self._slot_group(slot),
                                  value=" / ".join(sources) or "@controls.unbound", sources=sources,
                                  glyphs=[pad_glyphs.glyph(dtype, s) for s in sources],
                                  text=" / ".join(pad_glyphs.glyph_text(dtype, s) for s in sources)))
            row = dict(id=key, name=dev.name, port=port, kind=dev.kind, type=dtype,
                       label=self.message("controls.pad", port=ref.port + 1, name=dev.name)
                       if port >= 0 else self.message("controls.unassigned", name=dev.name),
                       slots=slots, active=port >= 0, unused=port < 0 and str(dev.kind).startswith("keys"), disabled=port < 0 and not str(dev.kind).startswith("keys"), features={}, presets=[], preset="custom", player=None)
            try:
                features = self._features(session, ref)
                row.update(features=features, presets=self._presets(session, dev, ref) if features["presets"] else [],
                           preset=self._current_preset(session, ref), player=self._pinned(session, dev, ref))
                if features["options"] and ref.port >= 0:
                    row["options"] = dict(socd=editor.socd_of(ref.port), stick=editor.stick_of(ref.port))
            except Exception:  # noqa: BLE001 -- an older editor without these helpers keeps plain binding
                pass
            rows.append(row)
        return rows

    def controls_input(self, pad_id):
        """Held bindings before the game's stick/SOCD filtering: dict(lit=[slot ids], notation)."""
        session = getattr(self, "_controls_session", None)
        if session is None:
            return dict(lit=[], notation="")
        dev, ref = self._ref(session, pad_id)
        if dev is None:
            return dict(lit=[], notation="")
        ce, _ui, pm, _pn = self._controls_modules
        held = set(self._held(session, pad_id) or ())
        if not held:
            return dict(lit=[], notation="")
        editor = session["editor"]
        lit = [slot.key for slot in ce.SLOTS if held & set(editor.sources(ref, slot.key))]
        table = editor.table(ref)
        mask = 0
        for source in held:
            mask |= table.mask_of(source) or 0
        names = [name for name, bit in (getattr(pm, "PS3_BIT", None) or {}).items() if mask & bit]
        return dict(lit=lit, notation=pad_glyphs.notation(names))

    # ---------------------------------------------------------------- capture
    def begin_binding(self, pad_id, slot_id):
        if self.running():
            raise RuntimeError("@controls.running")
        session = self._controls_open()
        self.poll_binding()
        ce, ui, _pm, _pn = self._controls_modules
        dev = session["devices"].get(pad_id)
        port = self._binding_port(dev, self._keyboard_port(session, dev)) if dev is not None else -1
        if dev is None or port < 0:
            raise RuntimeError("@controls.disconnected")
        if slot_id not in {slot.key for slot in ce.SLOTS}:
            raise ValueError("@controls.unsupported")
        session["poller"].drain()
        now = time.monotonic()
        session["capture"] = ui.Capture(now, timeout_s=CAPTURE_S, held=self._held(session, pad_id))
        session["pending"] = dict(pad=pad_id, slot=slot_id, dev=ce.DeviceRef(dev.kind, port, dev.vid, dev.pid),
                                  deadline=now + CAPTURE_S)
        session["state"] = dict(state="waiting", left=CAPTURE_S)

    def begin_input_test(self, pad_id):
        """The input test: nothing is captured or written; holding Back for HOLD_CANCEL_S ends it."""
        session = self._controls_open()
        self.poll_binding()
        if pad_id not in session["devices"]:
            raise RuntimeError("@controls.disconnected")
        session["poller"].drain()
        session["capture"] = None
        session["pending"] = dict(pad=pad_id, test=True, back_since=None)
        session["state"] = dict(state="test")

    def _back_held(self, pending, kind, held, now):
        """Seconds the controller's own Back button (B / Circle) has been held, or -1 when it is up."""
        back = BACK_SOURCE.get(kind)
        if back is None or back not in (held or ()):
            pending["back_since"] = None
            return -1.0
        if pending.get("back_since") is None:
            pending["back_since"] = now
        return now - pending["back_since"]

    def poll_binding(self, active=True):
        session = getattr(self, "_controls_session", None)
        if session is None:
            if not active or not self.controls_supported():
                return dict(state="idle")
            session = self._controls_open()
        session["active"] = bool(active)
        poller = session["poller"]
        now = time.monotonic()
        poller.step(now)
        if not active:
            poller.drain()
            return session["state"]
        self._controls_refresh(session, now)
        devices = self._keyboard_devices(session, poller.devices)
        session["devices"] = {dev.key: dev for dev in devices}
        session["ports"].update(poller.devices, session["editor"].controls())
        edges = poller.drain()
        for alias, original in session.get("keyboard_alias", {}).items():
            edges += [_KeyboardEdge(edge, alias) for edge in list(edges) if edge.key == original]
        pending = session["pending"]
        if pending is not None and pending.get("test"):
            dev = session["devices"].get(pending["pad"])
            if dev is None:
                session["pending"] = None
                session["state"] = dict(state="disconnected")
            elif self._back_held(pending, dev.kind, self._held(session, pending["pad"]), now) >= HOLD_CANCEL_S:
                session["pending"] = None
                session["state"] = dict(state="cancelled")
            else:
                session["state"] = dict(state="test", back=pending.get("back_since") is not None)
            return dict(session["state"])
        if pending is not None:
            dev = session["devices"].get(pending["pad"])
            ref = pending["dev"]
            if dev is None or self._binding_port(dev, self._keyboard_port(session, dev)) != ref.port or (dev.kind, dev.vid, dev.pid) != (ref.kind, ref.vid, ref.pid):
                session["capture"] = session["pending"] = None
                session["state"] = dict(state="disconnected")
        pending = session["pending"]
        if pending is not None and pending.get("holding"):
            return self._holding(session, pending, self._held(session, pending["pad"]) or (), now)
        if session["capture"] is not None:
            if now >= pending["deadline"]:
                session["capture"] = session["pending"] = None
                session["state"] = dict(state="timeout")
                return dict(session["state"])
            result = session["capture"].update(now, [edge for edge in edges if edge.key == pending["pad"]],
                                                held=self._held(session, pending["pad"]))
            if result is None:
                session["state"] = dict(state="waiting", left=max(0.0, pending["deadline"] - now))
                return dict(session["state"])
            state, source = result
            if state == "ok" and self._rest_source(pending["dev"], source):
                state = "multi"            # a PlayStation trigger's resting end is never a press (the editor refuses it)
            if state == "ok":
                pressed = getattr(session["capture"], "first", None)
                session["capture"] = None
                pending["source"] = source
                game_keys = getattr(self._controls_modules[0], "GAME_KEYS", None) or {}
                if str(pending["dev"].kind).startswith("keys") and source in game_keys:
                    session["pending"] = None
                    session["state"] = dict(state="game_key", source=source)
                elif source == BACK_SOURCE.get(pending["dev"].kind) and source in (self._held(session, pending["pad"]) or ()):
                    pending["holding"] = True
                    pending["back_since"] = pressed if isinstance(pressed, (int, float)) and pressed <= now else now
                    return self._holding(session, pending, self._held(session, pending["pad"]) or (), now)
                else:
                    self._captured(session, pending)
            elif state == "multi":
                ui = self._controls_modules[1]
                session["capture"] = ui.Capture(now, timeout_s=max(0.0, pending["deadline"] - now),
                                                 held=self._held(session, pending["pad"]))
                session["state"] = dict(state="multi")
            else:
                session["capture"] = session["pending"] = None
                session["state"] = dict(state="timeout")
        return dict(session["state"])

    def _rest_source(self, ref, source):
        pm = self._controls_modules[2]
        rest, is_ps = getattr(pm, "PS_REST_SOURCES", ()), getattr(pm, "is_ps_pad", None)
        return source in rest and callable(is_ps) and bool(is_ps(ref.kind, ref.vid, ref.pid))

    def _holding(self, session, pending, held, now):
        """Back went down: let go quickly and it is the new button; hold it and the capture is cancelled."""
        if pending["source"] in held and now - pending["back_since"] >= HOLD_CANCEL_S:
            session["capture"] = session["pending"] = None
            session["state"] = dict(state="cancelled")
        elif pending["source"] not in held:
            pending.pop("holding")
            self._captured(session, pending)
        else:
            session["state"] = dict(state="waiting", left=0.0, holding=True)
        return dict(session["state"])

    def _captured(self, session, pending):
        """A button was chosen: ready, or a conflict naming the action that has it and the button that one gets."""
        ce = self._controls_modules[0]
        source = pending["source"]
        editor = session["editor"]
        old = editor.table(pending["dev"]).mask_of(source)
        target = next(slot.mask for slot in ce.SLOTS if slot.key == pending["slot"])
        others = [slot.key for slot in ce.SLOTS if slot.mask == old and old != target]
        conflicts = [self._control_label(key) for key in others]
        if old and old != target and not conflicts:
            conflicts = [ce.mask_text(old)]
        if not conflicts:
            session["state"] = dict(state="ready", source=source)
            return
        state = dict(state="conflict", source=source, conflicts=conflicts)
        given = [s for s in editor.sources(pending["dev"], pending["slot"]) if s != source]
        if len(others) == 1 and given:
            pending["swap"], pending["given"] = others[0], given
            state["swap"] = dict(slot=self._control_label(others[0]), sources=given)
        session["state"] = state

    def _controls_write(self, session, change):
        """Run `change(editor)` and save into the shared controls.ini (atomic, tried again while the game or an
        antivirus holds the file). If the other launcher changed the file since we read it, read it again and make
        the same change on top; on any other failure the editor is loaded again from the file."""
        ce = self._controls_modules[0]
        path = session["editor"].path
        changed = getattr(ce, "FileChanged", None)
        for attempt in (0, 1):
            try:
                change(session["editor"])
                controls_file.save_with_retry(session["editor"])
                session.pop("local_document", None)
                self._local_document(session)
                return
            except Exception as error:
                session["editor"] = ce.ControlsEditor.load(path)
                if attempt == 0 and changed is not None and isinstance(error, changed):
                    continue
                self.cancel_binding()
                raise

    def accept_binding(self, swap=True):
        """Save the captured button. With `swap`, the action that had it gets this action's old button."""
        if self.running():
            raise RuntimeError("@controls.running")
        session = self._controls_open()
        self.poll_binding()
        pending = session["pending"]
        if pending is None or "source" not in pending:
            raise RuntimeError("@controls.disconnected")
        scope = self._scope(self._controls_modules[0], pending["dev"])

        def change(editor):
            editor.bind(pending["dev"], scope, pending["slot"], [pending["source"]])
            other = pending.get("swap")
            if swap and other is not None:
                kept = [s for s in editor.sources(pending["dev"], other) if s != pending["source"]]
                editor.bind(pending["dev"], scope, other, kept + [s for s in pending["given"] if s not in kept])

        self._controls_write(session, change)
        session["capture"] = session["pending"] = None
        session["state"] = dict(state="done")

    def cancel_binding(self):
        session = getattr(self, "_controls_session", None)
        if session is not None:
            session["capture"] = session["pending"] = None
            session["state"] = dict(state="idle")
            session["poller"].drain()

    # ---------------------------------------------------------------- whole-controller edits
    def clear_binding(self, pad_id, slot_id):
        session, _dev, ref = self._editable(pad_id)
        ce = self._controls_modules[0]
        if slot_id not in {slot.key for slot in ce.SLOTS} or not callable(getattr(session["editor"], "clear", None)):
            raise ValueError("@controls.unsupported")
        self._controls_write(session, lambda editor: editor.clear(ref, self._scope(ce, ref), slot_id))

    def reset_controls(self, pad_id):
        session, _dev, ref = self._editable(pad_id)
        if not callable(getattr(session["editor"], "reset", None)):
            raise ValueError("@controls.unsupported")
        self._controls_write(session, lambda editor: editor.reset(ref))
        if str(ref.kind).startswith("keys"):
            session["reset_keyboard"] = ref.kind

    def apply_preset(self, pad_id, preset_id):
        session, dev, ref = self._editable(pad_id)
        if preset_id not in {pid for pid, _label in self._presets(session, dev, ref)}:
            raise ValueError("@controls.unsupported")
        plan = next(plan for pid, _label, plan in pad_presets.PRESETS if pid == preset_id)
        kind, what = pad_presets.step(plan, ref.kind)
        scope = self._scope(self._controls_modules[0], ref)

        def change(editor):
            if kind == "recipe":
                editor.apply_recipe(ref, scope, what)
                return
            editor.reset(ref)
            if kind == "lines":
                for key, sources in pad_presets.LINES[what]:
                    editor.bind(ref, scope, key, list(sources))

        self._controls_write(session, change)

    def set_control_option(self, pad_id, key, value):
        """`[portN] socd` / `stick` of this controller's player."""
        session, _dev, ref = self._editable(pad_id)
        if str(ref.kind).startswith("keys") or not callable(getattr(session["editor"], "set_port_option", None)):
            raise ValueError("@controls.unsupported")
        self._controls_write(session, lambda editor: editor.set_port_option(ref.port, key, value))

    def set_control_player(self, pad_id, port):
        """This controller plays as player `port` (0-based); None: the game's own order again."""
        session, dev, ref = self._editable(pad_id, any_port=True)
        if str(ref.kind).startswith("keys"):
            self._controls_write(session, lambda editor: editor.assign_keyboard(ref.kind, port))
        else:
            self._controls_write(session, lambda editor: editor.assign_port(pad_presets.device_spec(dev), port))

    def controls_close(self):
        session = getattr(self, "_controls_session", None)
        if session is not None:
            self.poll_binding(active=False)
            self._controls_session = None
