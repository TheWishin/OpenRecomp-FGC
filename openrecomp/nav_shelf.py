"""Game shelf input, layout, and selection."""
import os

from . import manifest as mf
from . import game_kinds, i18n, nav_playtime, ps2_games
from .nav_common import FULL_SHELF, GAP, SCREEN_W, SECTION_TITLES, SPINE_GAME, SPINE_SLOT, WIDE, WIDE_LEAST, badge, uri

BUSY_TEXT = "@progress.installing"


def source_busy_text(adapter, sid):
    """What a game's pages say while its chosen file or folder is added or checked: the game's own text
    (adapters/base.py adding_text / checking_text), never another game's."""
    if sid == "folder":
        text = getattr(adapter, "adding_text", "")
    else:
        text = getattr(adapter, "checking_text", "")
    return text if isinstance(text, str) and text else BUSY_TEXT


def missing_hint(adapter):
    """The game's own line for a tile or Build page whose game is not on this PC ("" = the launcher's own)."""
    hint = getattr(adapter, "missing_hint", "")
    return hint if isinstance(hint, str) else ""


class Shelf:
    def tile_ids(self):
        ids = [g.id for g in self.games]
        free = 1 if len(ids) >= FULL_SHELF else max(1, mf.TOTAL_SLOTS - len(ids))      # one is enough beside many games
        slots, index = [], 0
        while len(slots) < free:
            slot = f"slot{index}"
            if slot not in ids:
                slots.append(slot)
            index += 1
        return ids + slots

    def game_by_id(self, gid):
        return next((g for g in self.games if g.id == gid), None)

    def _folder_source(self, g):
        if not g.a.found():
            return next((s for s in g.a.sources() if s.get("kind") in ("folder", "file_or_folder")), None)
        return None

    # A game that is only logged in to its lobby (in the lobby, no search, no match) does not hold up a library change:
    # adding or removing a game or choosing a folder keeps every unchanged game's adapter and so its login; only a game
    # whose registration changed is logged out (owner: adding a game logged every game out of Online).
    RELOAD_ONLINE_IDLE = ("", "offline", "error", "kicked", "logged_in")

    def _reload_busy(self):
        if getattr(self, "library_busy", False):
            return True
        for g in self.games:
            if (g.a.running() or g.a.build_state().get("running") or g.a.source_state().get("running")
                    or g.a.support_state().get("running")):
                return True
            online = g.a.online_state()
            if online.get("busy") or online.get("phase", "offline") not in self.RELOAD_ONLINE_IDLE:
                return True
        return False

    def can_reload_games(self):
        return not self.library_busy and not self.binding_game and not self._reload_busy()

    @staticmethod
    def _same_game(old, new):
        """The same registration: same adapter kind, manifest, game folder (a real one), settings source and whether the
        game is there (then the old adapter, its login and its lobby connection stay)."""
        def key(g):
            settings = getattr(g.a, "s", None)
            return (type(g.a), g.m, g.a.root, getattr(settings, "source_path", None)
                    if not isinstance(settings, dict) else None, bool(g.a.found()))
        try:
            if not (isinstance(getattr(old.a, "root", None), str) and old.a.root):
                return False                      # no folder to compare: made anew, as always
            return old.id == new.id and key(old) == key(new)
        except Exception:  # noqa: BLE001 -- an odd adapter is simply made anew
            return False

    def set_games(self, games):
        if not self.can_reload_games():
            self.say("@library.busy")
            return False
        kept = {}
        for g in games:
            old = self.game_by_id(g.id)
            if old is not None and self._same_game(old, g):
                kept[g.id] = old
        games = [kept.get(g.id, g) for g in games]
        if kept:
            for game in games:
                # T4 Online may offer a T5DR remembered login: the peers are the adapters that stay
                game.a.account_peers = tuple(other.a for other in games if other is not game)
        if not self.dry:
            try:
                for g in self.games:
                    if kept.get(g.id) is g:
                        continue
                    if getattr(g.a, "online_supported", lambda: False)():
                        g.a.online_close()
            except Exception:  # noqa: BLE001 -- keep a client tracked if its cleanup failed
                self.say("@library.busy")
                return False
        if self.controls_game:
            self.controls_game.a.controls_close()
            self.controls_game = None
        keep = self.game.id if self.game else None
        self._cancel_hold()
        self.overlay = None
        self.picker = self.osk = self.pending_native = None
        self.support_game = self.support_snapshot = None
        self.games = games
        self.game = self.game_by_id(keep) or (games[0] if games else None)
        for gid in list(self.online_rows):
            if gid not in kept:
                del self.online_rows[gid]
        self.start_focus = min(self.start_focus, len(self.tile_ids()) - 1)
        if self.game is None:
            self.screen = "start"
        return True

    def _start(self, a):
        ids = self.tile_ids()
        if a == "left":
            self.start_focus = max(0, self.start_focus - 1)
        elif a == "right":
            self.start_focus = min(len(ids) - 1, self.start_focus + 1)
        elif a in ("up", "down"):
            scroll = self.__dict__.setdefault("shelf_scroll", {})
            tid = ids[self.start_focus]
            scroll[tid] = max(0, min(1000, scroll.get(tid, 0) + (1 if a == "down" else -1)))
        elif a == "next":                  # RB / E: the launcher's own settings (also first in Quick access)
            self.open_launcher_settings()
        elif a == "switchGame":
            if self.games:
                self._select_game(self.games[(self.start_focus + 1) % len(self.games)])
        elif a == "back":
            self.request_quit()
        else:
            g = self.game_by_id(ids[self.start_focus])
            if g is None:
                if a == "confirm":
                    if self.on_game_preview:
                        self._ask("library_source")
                    else:
                        self._open_picker("manifest", "@choose_manifest", [".json"], [mf.BUILTIN_DIR, os.path.expanduser("~\\Downloads")], "file")
            elif a == "confirm":
                self._select_game(g)
                if g.a.source_state().get("running"):
                    self.say(source_busy_text(g.a, g.a.source_state().get("id")))
                    return
                source = self._folder_source(g)
                if not g.a.found() and self._setup_supported(g):
                    # Build offers both ways in: install a release or choose an existing folder.
                    self.screen = "hub"
                    self.sec[g.id] = "build"
                    self.focus[g.id + ":build"] = 0
                elif source:
                    self._open_source_picker(source, source.get("title") or "@onboarding.choose_folder")
                else:
                    self.screen = "hub"
                    if self.has_main_menu(g) and g.a.ready():
                        self.open_main_menu(g)
            elif a == "x" and self.setup_update_needed(g):
                self._select_game(g)
                self.setup_offer_update(g)
            elif a == "x" and g.m.get("schema_version") == 1 and g.m.get("adapter") == "generic":
                self._select_game(g)
                self.library_game = g.id
                self._ask("library_manage")
            elif a == "x" and self.launcher_update_line():
                self.launcher_update_action()
            elif a == "play":
                self._select_game(g)
                self.start_game(g)

    def _view_start(self, v):
        ids = self.tile_ids()
        widths = [SPINE_GAME if self.game_by_id(i) else SPINE_SLOT for i in ids]
        focus = min(self.start_focus, len(ids) - 1)
        others = sum(w + GAP for j, w in enumerate(widths) if j != focus)
        # a little narrower when that shows every tile whole (four games and the free place), else the row scrolls
        wide = SCREEN_W - others if SCREEN_W - others >= WIDE_LEAST else WIDE
        total = wide + others
        before = sum(widths[j] + GAP for j in range(focus))
        x = -max(0, min(total - SCREEN_W, before - (SCREEN_W - wide) // 2))
        tiles = []
        for j, tid in enumerate(ids):
            g = self.game_by_id(tid)
            foc = j == focus
            t = dict(id=tid, focused=foc, w=wide if foc else widths[j], free=g is None,
                     scrollStep=self.__dict__.get("shelf_scroll", {}).get(tid, 0) if foc else 0)
            if g:
                st = g.a.status()
                ready = g.a.ready()
                missing = not g.a.found()
                update = self.setup_update_needed(g)
                required = update and self._setup(g.id).get("required")
                status = "@ui.shelf.update_required" if required else "@ui.shelf.update" if update else "@ready" if ready else "@ui.shelf.build_needed"
                t.update(badge=badge(g), num=i18n.literal(g.m["numeral"]), name=i18n.literal(g.m["title"]), subtitle=i18n.literal(g.m["subtitle"]) if foc else st["status"], accent=g.accent, hero=uri(g.a.hero()),
                         ready=ready, status=status, statusKind="update" if update else "ready" if ready else "build", play="@play", playG=self.glyph("play", True),
                         playtime=nav_playtime.summary(g, self.language),
                         rows=[dict(k="@status", v=st["status"]), dict(k="@version", v=st["version"]), dict(k="@section.online", v=st["players"]), dict(k="@last_played", v=st["last"])],
                         results=self._cells(g.a.recent_results()), empty="@no_sets", sections=["@" + SECTION_TITLES[s] for s in g.m["sections"]],
                         bar="@onboarding.choose_folder" if self._folder_source(g) else ("@open" if ready else "@go_build"))
                if missing and self._folder_source(g) and not any(game.a.found() for game in self.games):
                    t["subtitle"] = "@onboarding.title" if foc else st["status"]
                    t["empty"] = "@onboarding.source"
                if game_kinds.ps2(g.m):
                    t["ps2Art"] = g.id if ps2_games.landscapes() else ""
                if missing and game_kinds.recomp(g.m) and self._folder_source(g):
                    t["empty"] = game_kinds.text(g.m, "onboarding_source")
                if missing and g.a.source_state().get("running"):
                    t["bar"] = source_busy_text(g.a, g.a.source_state().get("id"))
                if missing and self._setup_supported(g) and not g.a.source_state().get("running"):
                    t["bar"] = "@setup.tile_bar"
                if self.setup_update_needed(g):
                    t["update"] = "@setup.badge_needed" if self._setup(g.id).get("required") else "@setup.badge_available"
            else:
                t.update(badge="", num="+", name="@free_slot" if not foc else "@add_recomp", subtitle="@another_game" if foc else "", accent="#ECE9E1", hero="",
                         rows=[dict(k="@name_colour", v="@manifest"), dict(k="@sections", v="@manifest"), dict(k="@build_exe", v="@manifest")],
                         results=[], empty="@manifest_screens", sections=[], bar="@library.add" if self.on_game_preview else "@choose_manifest")
            tiles.append(t)
        v["shelf"] = dict(tiles=tiles, x=x, w=total)
        g = self.game_by_id(ids[focus])
        if g:
            ready = g.a.ready()
            missing = not g.a.found()
            v["hint"] = "@onboarding.hint" if missing and self._folder_source(g) and not any(game.a.found() for game in self.games) else g.a.status()["detail"]
            if missing and game_kinds.recomp(g.m) and self._folder_source(g):
                v["hint"] = game_kinds.text(g.m, "onboarding_hint")
            if missing and missing_hint(g.a):
                v["hint"] = missing_hint(g.a)          # the game says itself what is missing (TAG2: not found)
            source = g.a.source_state()
            if missing and source.get("running"):
                v["hint"] = source_busy_text(g.a, source.get("id"))
            elif missing and source.get("result") and source["result"] != "reload":
                v["hint"] = source["result"]
            setup_missing = missing and self._setup_supported(g)
            v["prompts"] = [self.prompt("confirm", "@setup.tile_bar" if setup_missing else ("@onboarding.choose_folder" if self._folder_source(g) else ("@open" if ready else "@go_build"))), self.prompt("right", "@choose_game")]
            if ready:
                v["prompts"].append(self.prompt("play", "@play"))
            if self.setup_update_needed(g):
                needed = self._setup(g.id).get("required")
                v["hint"] = "@setup.update_needed_hint" if needed else "@setup.update_hint"
                v["prompts"].append(self.prompt("x", "@setup.update"))
            elif missing and self._setup_supported(g) and not source.get("running") and not source.get("result"):
                v["hint"] = "@setup.tile_hint"
            if g.m.get("schema_version") == 1 and g.m.get("adapter") == "generic":
                v["prompts"].append(self.prompt("x", "@library.manage"))
            line = self.launcher_update_line()
            if line:
                # A small "update available" line for the launcher itself, and the one action that does it
                v["hint"] = i18n.message("updates.home_join", hint=v["hint"], line=line)
                if not any(p.get("action") == "x" for p in v["prompts"]):
                    v["prompts"].append(self.prompt("x", "@setup.update"))
            v["prompts"] += [self.prompt("switchGame", "@switch_game"), self.prompt("social", "@quick_access"), self.prompt("back", "@quit")]
        else:
            v["hint"] = "@onboarding.empty" if not self.games else "@manifest_hint"
            v["prompts"] = [self.prompt("confirm", "@library.add" if self.on_game_preview else "@choose_manifest"), self.prompt("right", "@choose_game"), self.prompt("social", "@quick_access"), self.prompt("back", "@quit")]

    def click_tile(self, index):
        self._cancel_hold()
        if self.start_focus == index:
            self.act("confirm")
        else:
            self.start_focus = index
