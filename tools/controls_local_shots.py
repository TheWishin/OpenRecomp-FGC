"""Art-free local Controls fixtures from the real adapters with inert test readers.

Run with the repo Python: tools/controls_local_shots.py. Each invocation creates
its own profiles and captures under build/shots/controls-local. No install is
discovered or imported, and no game, input reader, account or network is used.
"""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
SIZES = ((1920, 1080), (1280, 720), (960, 540))
GAMES = ("t4", "t5dr")
MODES = ("one", "keyboard_controller", "controller_keyboard", "two_keyboards", "two_controllers")
LANGUAGES = ("en", "de", "fr", "es", "ja", "ko", "pt-BR")
HELP_NAMES = ("bindingsHelp", "bindingsKeyboardHelp", "bindingsOnlineHint")


def scene(game, mode, language, folder, pad_count=4):
    """Exercise each production controls adapter against a synthetic editor/reader."""
    from openrecomp.nav import Game, Nav
    from openrecomp import t4_controls_ini, t5_controls_ini
    from test_controls_adapter import Device, Slot
    from test_nav import Fake, manifest
    from test_t4_controls import T4Editable
    from test_t5_local_controls import Editor, Subject

    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    if game == "t4":
        adapter = T4Editable(str(folder))
        adapter.reader.connected = set(range(pad_count))
        keyboard = "t4:keyboard2" if mode == "two_keyboards" else "t4:keyboard"
    elif game == "t5dr":
        class T5Preview(Subject, Fake):
            pass

        class PreviewEditor(Editor):
            def sources(self, ref, target):
                if ref.kind == "xinput":
                    return list(t4_controls_ini.PAD_DEFAULT.get(target, ()))
                document = t5_controls_ini.Document(Path(self.path).read_text(encoding="utf-8"))
                return document._own_keys(ref.kind).get(target, [])

        (folder / "controls.ini").write_text("[keys1]\npreset = classic\n", encoding="utf-8")
        adapter = T5Preview(str(folder / "controls.ini"))
        adapter._controls_modules[0].ControlsEditor = PreviewEditor
        # These action names and masks describe button combinations, not game code.
        masks = {slot: 1 << index for index, slot in enumerate(t4_controls_ini.SLOT_IDS)}
        for combo in t4_controls_ini.COMBO_IDS:
            masks[combo] = sum(masks[part] for part in combo.split("+"))
        adapter._controls_modules[0].SLOTS = [Slot(slot, masks[slot]) for slot in t4_controls_ini.PAGE_SLOT_IDS]
        pad_port = 1 if mode == "keyboard_controller" else 0
        for number in range(pad_count):
            adapter.bus.devices.append(Device("xinput", "pad" + str(number), "Xbox controller " + str(number + 1),
                0, 0, min(3, pad_port + number), frozenset()))
        keyboard = "keys2" if mode == "two_keyboards" else "keys1"
    else:
        raise ValueError(game)
    title = "Tekken 4" if game == "t4" else "Tekken 5: Dark Resurrection"
    adapter.m = manifest(game, sections=("play", "settings"),
                         title=title, short="T4" if game == "t4" else "T5DR", accent="#BE7449")
    adapter.m["adapter"] = game
    adapter.controls_set_local_setup(mode)
    adapter.poll_binding()
    nav = Nav([Game(adapter.m, adapter)], language=language, reduced_motion=True, ui_sounds=False)
    nav.dry = True
    nav.screen = "hub"
    nav.sec[game] = "controls"
    nav.main_menu_visited = {game}
    nav._ctl_select(nav.game, keyboard)
    nav.focus[nav.key()] = next(i for i, row in enumerate(nav.items()) if row.get("id") == "ctl:local")
    return nav


def snapshot(nav):
    from tools.online_shots import strip_art
    view = nav.view()
    strip_art(view)
    return view


def descendants(parent):
    for child in parent.childItems():
        yield child
        yield from descendants(child)


def geometry(window):
    """Check complete help text and report its actual output pixel size."""
    from PySide6.QtCore import QPointF
    records, problems = [], []
    summary = next((item for item in descendants(window.contentItem())
                    if item.objectName() == "bindingsSummary" and item.isVisible()), None)
    for item in descendants(window.contentItem()):
        name = item.objectName()
        if name in ("bindingsSlot", "bindingsSetting"):
            row = item.parentItem().property("l")
            if hasattr(row, "toVariant"):
                row = row.toVariant()
            if isinstance(row, dict) and row.get("focused"):
                viewport = item.parentItem().parentItem().parentItem()
                a = item.mapToItem(viewport, QPointF(0, 0))
                b = item.mapToItem(viewport, QPointF(item.width(), item.height()))
                if a.y() < -1 or b.y() > viewport.height() + 1:
                    problems.append(dict(name=name, reason="focused-row-clipped"))
        if name == "bindingsInput":
            for child in item.childItems():
                if child.isVisible() and child.property("text"):
                    if child.y() < -1 or child.y() + child.height() > item.height() + 1:
                        problems.append(dict(name=name, reason="input-text-clipped"))
        if name == "bindingsTab" and item.property("activeTab"):
            viewport = item.parentItem()
            while viewport is not None and viewport.objectName() != "bindingsTabViewport":
                viewport = viewport.parentItem()
            if viewport is not None:
                a = item.mapToItem(viewport, QPointF(0, 0))
                b = item.mapToItem(viewport, QPointF(item.width(), item.height()))
                if a.x() < -1 or b.x() > viewport.width() + 1:
                    problems.append(dict(name=name, reason="active-tab-clipped"))
        if name not in (*HELP_NAMES, "bindingsDetailTitle", "bindingsRowLabel", "bindingsRowValue", "bindingsTabLabel", "bindingsTabType"):
            continue
        if not item.isVisible() or not item.property("text"):
            continue
        start = item.mapToScene(QPointF(0, 0))
        end = item.mapToScene(QPointF(item.width(), item.height()))
        unit = item.mapToScene(QPointF(1, 0))
        font_size = item.property("font").pixelSize() * abs(unit.x() - start.x()) * window.devicePixelRatio()
        record = dict(name=name, text=item.property("text"), x=start.x(), y=start.y(),
                      width=end.x() - start.x(), height=end.y() - start.y(), font_px=round(font_size, 2),
                      truncated=bool(item.property("truncated")))
        records.append(record)
        if name in HELP_NAMES:
            if summary is not None:
                summary_start = summary.mapToScene(QPointF(0, 0))
                if end.y() > summary_start.y() - 1:
                    problems.append(dict(name=name, reason="help-overlaps-summary"))
            if record["truncated"] or item.property("contentHeight") > item.height() + 1:
                problems.append(dict(name=name, reason="help-truncated"))
            if item.property("contentWidth") > item.width() + 1:
                problems.append(dict(name=name, reason="help-too-wide"))
            if font_size < 17.9:
                problems.append(dict(name=name, reason="help-too-small", font_px=record["font_px"]))
            ancestor = item.parentItem()
            while ancestor is not None:
                if ancestor.clip():
                    a = item.mapToItem(ancestor, QPointF(0, 0))
                    b = item.mapToItem(ancestor, QPointF(item.width(), item.height()))
                    if a.x() < -1 or a.y() < -1 or b.x() > ancestor.width() + 1 or b.y() > ancestor.height() + 1:
                        problems.append(dict(name=name, reason="help-clipped", ancestor=ancestor.objectName()))
                ancestor = ancestor.parentItem()
        if name == "bindingsTabType":
            viewport = item.parentItem().parentItem()
            a = item.mapToItem(viewport, QPointF(0, 0))
            b = item.mapToItem(viewport, QPointF(item.width(), item.height()))
            if a.y() < -1 or b.y() > viewport.height() - 3:
                problems.append(dict(name=name, reason="tab-type-clipped"))
    return dict(text=records, problems=problems)


class SceneWindow:
    def __init__(self, nav):
        from PySide6.QtCore import Qt, QUrl
        from PySide6.QtGui import QFontDatabase, QGuiApplication
        from PySide6.QtQml import QQmlApplicationEngine

        self.app = QGuiApplication.instance() or QGuiApplication([])
        from test_ui_loads import FakeBackend, wait_pages
        for font in (ROOT / "openrecomp/ui/fonts").glob("*.ttf"):
            QFontDatabase.addApplicationFont(str(font))
        self.warnings = []
        self.backend = FakeBackend(nav)
        self.backend._v = snapshot(nav)
        self.engine = QQmlApplicationEngine()
        self.engine.warnings.connect(lambda messages: self.warnings.extend(w.toString() for w in messages))
        initial = dict(backend=self.backend, wantFull=False)
        if self.app.platformName() == "windows":
            available = self.app.primaryScreen().availableGeometry()
            initial.update(width=min(1920, available.width() - 32), height=min(1080, available.height() - 48))
        self.engine.setInitialProperties(initial)
        self.engine.load(QUrl.fromLocalFile(str(ROOT / "openrecomp/ui/Main.qml")))
        if not self.engine.rootObjects():
            raise RuntimeError("No synthetic scene: " + repr(self.warnings))
        self.window = self.engine.rootObjects()[0]
        if self.app.platformName() == "windows":
            self.window.setFlags(self.window.flags() | Qt.WindowDoesNotAcceptFocus | Qt.Tool)
        self.window.show()
        wait_pages(self.window)

    def publish(self, nav, width, height):
        from test_ui_loads import spin, wait_pages
        self.backend.nav = nav
        self.backend._v = snapshot(nav)
        self.backend.viewChanged.emit()
        self.window.setWidth(width)
        self.window.setHeight(height)
        wait_pages(self.window)
        spin(40)
        return geometry(self.window)

    def close(self):
        self.window.setProperty("allowClose", True)
        self.window.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--platform", choices=("offscreen", "windows"), default="offscreen",
                        help="Windows uses the installed fonts, including Japanese and Korean fallback.")
    parser.add_argument("--scale", type=float, choices=(1, 1.25, 1.5, 2), default=1)
    args = parser.parse_args(argv)
    out = (args.output or ROOT / "build/shots/controls-local" / datetime.now().strftime("%Y%m%d-%H%M%S-%f")).resolve()
    out.relative_to(ROOT / "build")
    out.mkdir(parents=True, exist_ok=True)
    profiles = Path(tempfile.mkdtemp(prefix="profiles-", dir=out))
    for name in ("OPENRECOMP_HOME", "APPDATA", "LOCALAPPDATA", "USERPROFILE", "HOME", "TEMP", "TMP"):
        value = profiles / name.lower()
        value.mkdir()
        os.environ[name] = str(value)
    os.environ.update(OPENRECOMP_TESTING="1", QT_QPA_PLATFORM=args.platform, QT_SCALE_FACTOR=str(args.scale),
                      QT_QUICK_BACKEND="software", QML_DISABLE_DISK_CACHE="1")
    os.environ.setdefault("QT_QPA_FONTDIR", str(ROOT / "openrecomp/ui/fonts"))
    try:
        from PySide6.QtCore import QtMsgType, qInstallMessageHandler
    except ImportError:
        parser.exit(2, "PySide6 from requirements.txt is required for synthetic Controls captures.\n")
    messages = []
    old_handler = qInstallMessageHandler(lambda kind, _context, message: messages.append(message)
        if kind in (QtMsgType.QtWarningMsg, QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg) else None)
    records = []
    skipped_sizes = []
    renderer = None
    try:
        for game in GAMES:
            for language in LANGUAGES:
                for mode in MODES:
                    nav = scene(game, mode, language, profiles / "fixtures" / game / language / mode)
                    if renderer is None:
                        renderer = SceneWindow(nav)
                    for width, height in SIZES:
                        if args.platform == "windows":
                            available = renderer.app.primaryScreen().availableGeometry()
                            if width > available.width() - 32 or height > available.height() - 48:
                                if [width, height] not in skipped_sizes:
                                    skipped_sizes.append([width, height])
                                continue
                        layout = renderer.publish(nav, width, height)
                        path = out / game / language / f"{mode}-{width}x{height}.png"
                        path.parent.mkdir(parents=True, exist_ok=True)
                        capture = renderer.window.grabWindow()
                        if not capture.save(str(path)):
                            raise RuntimeError("Capture failed: " + str(path))
                        records.append(dict(game=game, language=language, mode=mode, width=width, height=height,
                                            pixel_width=capture.width(), pixel_height=capture.height(),
                                            device_pixel_ratio=renderer.window.devicePixelRatio(),
                                            path=path.relative_to(ROOT).as_posix(), **layout))
                    nav.game.a.controls_close()
    finally:
        if renderer is not None:
            renderer.close()
        qInstallMessageHandler(old_handler)
    warnings = list(dict.fromkeys(messages + (renderer.warnings if renderer is not None else [])))
    report = dict(captures=records, warnings=warnings, platform=args.platform, scale=args.scale,
                  skipped_sizes=skipped_sizes,
                  limitations=["Synthetic adapters and readers; no physical pads or game execution."])
    (out / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(str(out / "report.json"))
    print(f"{len(records)} captures; {len(warnings)} warnings; {sum(len(record['problems']) for record in records)} layout problems")
    return 1 if warnings or any(record["problems"] for record in records) else 0


if __name__ == "__main__":
    raise SystemExit(main())
