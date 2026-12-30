"""Per-game main menu. Entries route to existing pages without starting a search."""
from . import i18n, nav_playtime

MAIN_LABELS = dict(ranked="@main_menu.ranked", quick="@main_menu.quick", lobby="@main_menu.lobby",
                   rooms="@main_menu.rooms", friend="@main_menu.friend", practice="@main_menu.practice",
                   offline="@main_menu.offline", replays="@main_menu.replays", leaderboard="@main_menu.leaderboard",
                   build="@main_menu.build", settings="@main_menu.settings", controls="@main_menu.controls",
                   support="@main_menu.support", games="@main_menu.games")


class MainMenu:
    def has_main_menu(self, g=None):
        return (g or self.game).m.get("adapter") in ("t4", "t5dr", "ps2")

    def open_main_menu(self, g=None):
        g = g or self.game
        self.screen = "hub"
        self.main_menu_game = g.id
        self.main_menu_chat = False
        self.main_menu_options = False
        self.ranked_page = ""
        self.__dict__.setdefault("main_menu_visited", set()).add(g.id)

    def _main_entries(self, g):
        state = g.a.online_state()
        caps = state.get("capabilities") or {}
        entries = []
        def add(key, section, chapter="", item=""):
            if section in self.sections(g) or section == "games":
                entries.append(dict(id=key, label=MAIN_LABELS[key],
                                    section=section, chapter=chapter, item=item))
        online = "online" in self.sections(g)
        if online:
            if caps.get("ranked", g.m.get("adapter") == "t5dr"):
                add("ranked", "online")
            add("quick", "online", item="search_casual")
            add("lobby", "online", "lobby")
            add("rooms", "online", "rooms")
            if caps.get("friends", g.m.get("adapter") == "t5dr"):
                add("friend", "online", "friends")
        if any(it.get("id") == "practice" for it in g.a.settings()):
            add("practice", "settings", item="practice")
        add("offline", "play")
        add("replays", "replays")
        if online and caps.get("leaderboard", g.m.get("adapter") == "t5dr"):
            add("leaderboard", "online", "leaderboard")
        add("build", "build")
        add("settings", "settings")
        add("controls", "controls")
        add("support", "support")
        add("games", "games")
        for entry in entries:
            entry["group"] = "@section.online" if entry["id"] in ("ranked", "quick", "lobby", "rooms", "friend") else (
                "@section.play" if entry["id"] in ("practice", "offline", "replays", "leaderboard") else "@arcade.more")
        return entries

    def _open_main_entry(self, entry):
        g = self.game
        if entry["id"] == "ranked" and not g.a.online_state().get("account"):
            self.say("@online_density.needs_account")
            return
        self.main_menu_game = ""
        self.ranked_page = ""
        if entry["section"] == "games":
            self.screen = "start"
            return
        if entry["id"] == "ranked":
            self.open_ranked(g)
            return
        self.sec[g.id] = entry["section"]
        if entry["section"] == "online":
            if entry["chapter"]:
                self.click_chapter(entry["chapter"])
            elif entry["item"]:
                items = self.items()
                self.focus[self.key()] = next((n for n, it in enumerate(items)
                                               if it.get("id") == entry["item"]), 0)
        elif entry["item"] == "practice":
            # Practice tools are an existing game setting, separate from launching offline.
            items = self.items()
            self.focus[self.key()] = next((n for n, it in enumerate(items)
                                           if it.get("id") == "practice"), 0)

    def _main_menu(self, action):
        from .nav_lobby_chat import available
        items = self.items()
        option_ids = ("online_input_delay", "netext_online_feel")
        options = [n for n, row in enumerate(items) if row.get("id") in option_ids and row.get("kind") == "cycler" and not row.get("disabled")]
        options.sort(key=lambda n: option_ids.index(items[n]["id"]))
        if action == "play" and options:
            self.main_menu_options = not getattr(self, "main_menu_options", False)
            self.main_menu_chat = False
            if self.main_menu_options:
                self.focus[self.key()] = options[0]
            return
        if getattr(self, "main_menu_options", False):
            index = self.focus_index(items)
            if action == "back":
                self.main_menu_options = False
            elif action in ("up", "down") and options:
                position = options.index(index) if index in options else 0
                self.focus[self.key()] = options[max(0, min(len(options) - 1, position + (-1 if action == "up" else 1)))]
            elif action in ("confirm", "left", "right") and index in options:
                self._cycle(items[index], -1 if action == "left" else 1)
            return
        if available(self.game.a.online_state()):
            items = self.items()
            i = self.focus_index(items)
            if action in ("x", "right") and not getattr(self, "main_menu_chat", False):
                self.main_menu_chat = True
                if not self.__dict__.get("chat_open", {}).get(self.game.id, True):
                    self._chat_set_open(self.game, True)
                    items = self.items()
                self.focus[self.key()] = next((n for n, it in enumerate(items)
                    if it.get("id") in ("online_private_chat", "online_chat")), i)
                return
            if getattr(self, "main_menu_chat", False):
                if action in ("back", "left", "x"):
                    self.main_menu_chat = False
                elif action in ("up", "down"):
                    visible = self._visible_chat_rows(items, i)
                    pos = visible.index(i) if i in visible else 0
                    if visible:
                        self.focus[self.key()] = visible[max(0, min(len(visible) - 1, pos + (-1 if action == "up" else 1)))]
                elif action == "confirm" and items:
                    self._activate(items[i])
                return
        entries = self._main_entries(self.game)
        index = min(getattr(self, "main_menu_focus", 0), len(entries) - 1)
        if action in ("up", "prev", "down", "next"):
            self.main_menu_focus = max(0, min(len(entries) - 1,
                index + (-1 if action in ("up", "prev") else 1)))
        elif action == "confirm":
            self._open_main_entry(entries[index])
        elif action == "back":
            self.main_menu_game = ""
            self.screen = "start"
        elif action == "switchGame":
            self._select_game(self.games[(self.games.index(self.game) + 1) % len(self.games)])
            self.open_main_menu()

    def click_main_entry(self, index):
        if self.overlay or getattr(self, "main_menu_game", "") != self.game.id:
            return
        entries = self._main_entries(self.game)
        if 0 <= index < len(entries):
            self.main_menu_focus = index
            self._guard(self._open_main_entry, entries[index])

    def _view_main_menu(self, v, g):
        state = g.a.online_state()
        me = state.get("me") or {}
        entries = self._main_entries(g)
        selected = min(getattr(self, "main_menu_focus", 0), len(entries) - 1)
        for index, entry in enumerate(entries):
            entry.update(index=index, focused=index == selected)
            entry["groupStart"] = index == 0 or entries[index - 1]["group"] != entry["group"]
            if entry["id"] in ("ranked", "quick"):
                entry["subtitle"] = "@online_ui.ranked_note" if entry["id"] == "ranked" else "@online_ui.quick_note"
                if entry["id"] == "ranked" and not state.get("account"):
                    entry.update(disabled=True, subtitle="@online_density.needs_account")
                if state.get("phase") in ("searching", "cancelling"):
                    from . import nav_feedback
                    receipt = next((r for action, r in nav_feedback.records(self, g.id).items()
                                    if action.startswith("search_") and r.get("kind") in ("pending", "waiting")), {})
                    ranked = receipt.get("action") == "search_ranked" or state.get("message") == "@online.searching_ranked"
                    if (entry["id"] == "ranked") == ranked:
                        seconds = int(max(0, receipt.get("age", 0)))
                        entry["label"] = "@feedback.cancelling" if state["phase"] == "cancelling" else "@online_density.search_ranked" if ranked else "@online_density.search_casual"
                        entry["subtitle"] = f"{seconds // 60}:{seconds % 60:02}"
        connected = state.get("phase") not in (None, "", "offline", "error", "kicked")
        friends = sum(friend.get("status") == "online" for friend in state.get("friends") or [])
        notifications = len(state.get("friend_incoming") or []) + len(state.get("open_challenges") or [])
        v["mainMenu"] = dict(show=True, title=i18n.literal(g.m["title"]),
            playtime=nav_playtime.summary(g, self.language),
            kicker="@main_menu.title", entries=entries, selected=selected,
            status="@main_menu.online" if connected else "@main_menu.connection_offline",
            player=i18n.literal(me.get("name") or state.get("username") or ""),
            activity=i18n.message("main_menu.activity", players=len(state.get("players") or []),
                                  friends=friends, notifications=notifications),
            hint="@main_menu.hint")
        from .nav_common import uri
        from .player_main import choose_main
        roster = g.a.fighters()
        main = choose_main(me)
        if not main:
            label = g.a.main_fighter()
            main = next((f["key"] for f in roster if label and label in (f["key"], f["name"])), "")
        ordered = sorted(roster, key=lambda f: f["key"] != main)
        recent = g.a.recent_results()[:5]
        profile = state.get("profile") or {}
        own_name = str(me.get("name") or state.get("name") or "").casefold()
        if not recent and own_name and str(profile.get("name") or "").casefold() == own_name:
            recent = ["W" if row.get("result") == "win" else "L" for row in profile.get("history") or []
                      if row.get("result") in ("win", "loss") and row.get("status") in (None, "confirmed")][:5]
        v["mainMenu"]["fighters"] = [dict(key=f["key"], name=i18n.literal(f["name"]), image=uri(g.a.fighter_image(f["key"])))
                                       for f in ordered[:3]]
        v["mainMenu"].update(main=i18n.literal(g.a.fighter_label(main)) if main else "",
                              mainLabel="@fighter.main", friendsOnline=friends,
                              rankPlate=uri(g.a.rank_plate(me["tier"])) if me.get("tier") is not None else "",
                              recentResults=self._cells(recent), recentLabel="@recent_sets")
        v["mainMenu"]["rank"] = self._rank_label(me) if me else ""
        v["hint"] = "@main_menu.hint"
        from .nav_lobby_chat import available
        if available(state):
            items = self.items()
            focused = self.focus_index(items) if getattr(self, "main_menu_options", False) else -1
            if focused >= 0:
                v["hint"] = items[focused].get("hint") or "@main_menu.hint"
            v["mainMenu"]["delayOptions"] = [self._btn(items, n, focused) for n, row in enumerate(items)
                if row.get("id") in ("online_input_delay", "netext_online_feel")]
            v["online"].update(chatDocked=True, chat=self._view_chat(g, state, items,
                self.focus_index(items) if getattr(self, "main_menu_chat", False) else -1))
        v["prompts"] = [self.prompt("confirm", "@open"), self.prompt("back", "@games"),
                        self.prompt("social", "@quick_access"), self.prompt("switchGame", "@switch_game")]
        if available(state):
            v["prompts"].insert(2, self.prompt("x", "@community_ui.chat_short"))
            if v["mainMenu"].get("delayOptions"):
                v["prompts"].insert(2, self.prompt("play", "@arcade.options"))
