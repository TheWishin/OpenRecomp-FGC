#!/usr/bin/env python3
"""Measures shelf, settings, online page and match page of all four games in every language and at small windows.

No word may be broken in the middle and nothing may be cut. Synthetic states only, no game and no network.
    python tools/window_layout.py [--out FOLDER] [--languages de,ja] [--sizes 960x540] [--only REGEX]
Prints one line per place; with --out also writes the pictures.
"""
import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import online_shots  # noqa: E402  (offscreen Qt, sys.path for the fixtures)

from openrecomp import i18n, ps2_games  # noqa: E402
from openrecomp.nav import Game, Nav  # noqa: E402

SIZES = ((960, 540), (1280, 720))
GAMES = ("t5", "t4") + tuple(ps2_games.GAMES)
ONLINE = ("home", "lobby", "rooms", "friends", "searching", "challenge_incoming")
MATCH = ("matched", "starting", "playing", "result", "disconnect_retry")
STANDING = ("onlineCardDetail",)       # cards that a pad cannot scroll: what is below their edge is cut
ROWS = ("onlineChapters", "findOptionsViewport")      # short rows that show everything at once
WIDE = re.compile("[ᄀ-ᇿ　-ヿ㐀-鿿가-힯＀-￯]")
KOREAN = re.compile("[가-힯]")


def may_end(before, after):
    """May a line end between these two characters? Japanese lines end anywhere, all others only between words."""
    if before.isspace() or after.isspace() or before in "-–—/·|…":
        return True
    return bool(WIDE.match(before) or WIDE.match(after)) and not (KOREAN.match(before) and KOREAN.match(after))


def broken_words(item):
    """The places where this text's lines end in the middle of a word, e.g. "HAUPTMEN|Ü"."""
    from PySide6.QtGui import QTextLayout, QTextOption
    from PySide6.QtQml import QQmlProperty

    text = str(item.property("text") or "")
    if not text.strip() or (item.property("lineCount") or 0) < 2:
        return []
    font = item.property("font")
    drawn = QQmlProperty.read(item, "fontInfo.pixelSize")       # smaller than asked for where the text is made to fit
    if drawn:
        font.setPixelSize(int(drawn))
    width = item.width() - (item.property("leftPadding") or 0) - (item.property("rightPadding") or 0)
    found = []
    for paragraph in text.split("\n"):
        layout = QTextLayout(paragraph, font)
        option = QTextOption()
        option.setWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        layout.setTextOption(option)
        layout.beginLayout()
        while True:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width)
            at = line.textStart() + line.textLength()
            if 0 < at < len(paragraph) and not may_end(paragraph[at - 1], paragraph[at]):
                found.append(paragraph[max(0, at - 14):at] + "|" + paragraph[at:at + 6])
        layout.endLayout()
    return found


def items(root):
    """Everything visible below a window or an item."""
    for child in (root.contentItem() if hasattr(root, "contentItem") else root).childItems():
        if child.isVisible() and child.opacity() > 0:
            yield child
            yield from items(child)


def texts(window):
    for item in items(window):
        if (item.width() > 0 and item.height() > 0 and item.property("text") is not None
                and item.property("contentHeight") is not None
                and item.objectName() not in online_shots.DECORATIVE_CLIPPING):
            yield item


def measure(window):
    """[(reason, object name, text)] of everything broken or cut in this window."""
    out = [("broken-word", item.objectName(), place) for item in texts(window) for place in broken_words(item)]
    problems, elided = online_shots.geometry(window)
    out += [(p["reason"], p["name"], p["text"]) for p in problems]
    out += [("shortened", e["name"], e["text"]) for e in elided]
    for name in STANDING:
        for card in [i for i in items(window) if i.objectName() == name]:
            view = next((c for c in items(card) if c.property("contentY") is not None), None)
            if view and view.property("contentHeight") > view.height() + 2:
                out.append(("cut-below", name, f"{view.property('contentHeight') - view.height():.0f} below the card"))
    for row in [i for i in items(window) if i.objectName() in ROWS and i.property("contentWidth") > i.width() + 2]:
        out.append(("cut-right", row.objectName(), f"{row.property('contentWidth') - row.width():.0f} beside the row"))
    for view in [i for i in items(window) if i.objectName() == "shelfContent"]:      # scrolls, but ends below a whole line
        for line in [i for i in view.property("contentItem").childItems()[0].childItems() if i.isVisible()]:
            if line.y() < view.height() - 2 < line.y() + line.height() - 4:
                out.append(("half-line", "shelfContent", f"line at {line.y():.0f}"))
    return out


def real_settings(game, folder):
    """The settings of the real adapters (their words in every language), over stand-in release files."""
    from openrecomp.adapters.ps2 import PS2
    from openrecomp.adapters.t4 import T4
    from openrecomp.adapters.t5dr import RES_NAMES, T5DR
    if game in ps2_games.GAMES:
        import ps2_fixtures
        manifest = next(m for m in ps2_games.manifests() if m["id"] == game)
        ps2_fixtures.write(Path(folder) / game, game)
        return PS2(manifest, {}, str(Path(folder) / game)).settings()
    if game == "t4":
        core = SimpleNamespace(RESOLUTIONS=[("auto", "Auto", 1), ("1080p", "1920 x 1080 (3x)", 1)])
        graphics = dict(aa="auto", hud="auto", anisotropic="auto", aspect="auto")
        return T4.settings(SimpleNamespace(core=core, s={}, config={}, _graphics_values=lambda: graphics,
                                           _intro_audio_delay=lambda: 0, _net_diagnostics=lambda: False))
    more = ("replay_names", "spectators", "spectators_ranked", "auto_spectate")
    values = dict(display="borderless", internal_res=next(iter(RES_NAMES)), vsync=True, shadows=True, effects=True,
                  stage_blur=True, input_delay="auto", training="frames", practice=False, mute=False, replays=True,
                  unlock_stages=True, unlock_items=False, unlock_jinpachi=False, always_left=False, screen_side="dealt", replay_dir="",
                  **dict.fromkeys(more, False))
    fake = SimpleNamespace(core=SimpleNamespace(INTERNAL_RES_LABELS=RES_NAMES, DEFAULTS=dict(values),
                                                SCREEN_SIDES=dict(dealt=0, left=0, right=0)), s=values, config={})
    for name in ("_input_delay_options", "_screen_sides", "_screen_side_setting"):
        setattr(fake, name, getattr(T5DR, name).__get__(fake))
    for name in ("_unlocks", "unlocked", "_unlock_settings"):       # the page's own rows, with the single unlocks open
        setattr(fake, name, getattr(T5DR, name).__get__(fake))
    return T5DR.settings(fake)


def shelf_nav(language, ready=True):
    """All four games and the free place on one shelf."""
    from openrecomp.adapters.base import Missing
    games = []
    for game in GAMES:
        adapter = online_shots.SyntheticOnline(game)
        games.append(Game(adapter.m, adapter if ready else Missing(adapter.m)))
    nav = Nav(games, language=language)
    nav.dry, nav.device, nav.pad_kind, nav.reduced_motion, nav.screen = True, "xbox", "xbox", True, "start"
    return nav


def scenes(language, folder):
    """(name, nav) of every state of one language with the pad's prompts, and of every page with the keyboard's.
    The nav is shown before the next one is asked for."""
    pages = set()
    for name, nav in pad_scenes(language, folder):
        yield name, nav
        page = name if not name.startswith("settings-") else "-".join(name.split("-")[:2])
        if page not in pages:
            pages.add(page)
            nav.device = "kb"
            yield name + "-kb", nav
            nav.device = "xbox"


def pad_scenes(language, folder):
    for ready in (True, False):
        nav = shelf_nav(language, ready)
        for n in range(len(nav.view()["shelf"]["tiles"])):
            nav.start_focus = n
            yield f"shelf{'' if ready else '-new'}-{n}", nav
    for game in GAMES:
        nav = online_shots.scene(game, "settings", language)
        rows = real_settings(game, folder)
        nav.game.a.settings = lambda rows=rows: rows
        for n, item in enumerate(nav.items()):
            if item.get("kind") != "heading":
                nav.focus[nav.key()] = n
                yield f"settings-{game}-{item.get('id')}", nav
        for chapter in ONLINE + MATCH:
            yield f"{'match' if chapter in MATCH else 'online'}-{game}-{chapter}", online_shots.scene(game, chapter, language)


class Window:
    """One launcher window that shows one synthetic state after the other."""

    def __init__(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QFontDatabase, QGuiApplication
        from PySide6.QtQml import QQmlApplicationEngine
        from openrecomp.app import UI_DIR
        from test_ui_loads import FakeBackend

        self.app = QGuiApplication.instance() or QGuiApplication([])
        for font in (Path(UI_DIR) / "fonts").glob("*.ttf"):
            QFontDatabase.addApplicationFont(str(font))
        for name in ("malgun.ttf", "malgunbd.ttf", "YuGothM.ttc", "YuGothB.ttc"):       # what the players' Windows shows
            font = Path(os.environ.get("SystemRoot", "C:/Windows")) / "Fonts" / name    # for Korean and Japanese
            if font.is_file():
                QFontDatabase.addApplicationFont(str(font))
        self.backend = FakeBackend(shelf_nav("en"))
        self.engine, self.warnings = QQmlApplicationEngine(), []
        self.engine.warnings.connect(lambda ws: self.warnings.extend(w.toString() for w in ws))
        self.engine.setInitialProperties(dict(backend=self.backend, wantFull=False))
        self.engine.load(QUrl.fromLocalFile(str(Path(UI_DIR) / "Main.qml")))
        self.win = self.engine.rootObjects()[0]
        self.win.show()

    def show(self, nav, size):
        from test_ui_loads import spin, wait_pages
        self.win.setWidth(size[0])
        self.win.setHeight(size[1])
        self.backend.nav = nav
        self.backend._v = online_shots.snapshot(nav)
        self.backend.viewChanged.emit()
        wait_pages(self.win)
        spin(25)

    def close(self):
        self.win.setProperty("allowClose", True)
        self.win.close()
        del self.win
        del self.engine


def run(languages=i18n.LANGUAGES, sizes=SIZES, out=None, only=""):
    """({(size, language, scene): problems}, QML warnings, number of states); pictures below `out`."""
    found, window, shown = {}, Window(), 0
    with tempfile.TemporaryDirectory() as folder:
        for language in languages:
            for name, nav in scenes(language, folder):
                if only and not re.search(only, name):
                    continue
                for size in sizes:
                    window.show(nav, size)
                    shown += 1
                    problems = measure(window.win)
                    if problems:
                        found[f"{size[0]}x{size[1]}", language, name] = problems
                    if out:
                        picture = Path(out) / f"{size[0]}x{size[1]}" / language / (re.sub(r"\W+", "_", name) + ".png")
                        picture.parent.mkdir(parents=True, exist_ok=True)
                        window.win.grabWindow().save(str(picture))
    warnings = list(window.warnings)
    window.close()
    return found, warnings, shown


def places(found):
    """{(reason, object, text): [where, ...]}: the same text on ten pages is one place."""
    out = {}
    for where, problems in found.items():
        for problem in problems:
            out.setdefault(problem, []).append("/".join(where))
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out")
    p.add_argument("--languages", default=",".join(i18n.LANGUAGES))
    p.add_argument("--sizes", default=",".join(f"{w}x{h}" for w, h in SIZES))
    p.add_argument("--only", default="", help="regular expression for the scene's name")
    a = p.parse_args()
    found, warnings, shown = run(a.languages.split(","), [tuple(map(int, s.split("x"))) for s in a.sizes.split(",")],
                                 a.out, a.only)
    listed = places(found)
    for (reason, name, text), where in sorted(listed.items()):
        print(json.dumps([reason, name, text[:70], len(where), where[0]], ensure_ascii=False))
    print(shown, "states,", len(listed), "places,", len(warnings), "warnings", *warnings[:5])
    return 1 if listed or warnings else 0


if __name__ == "__main__":
    sys.exit(main())
