"""0.1.9: the Online card's Direct connection row (Host / Join without a lobby server), driven with fake adapters.

The direct page is reachable from the card's footer and, as before, from Settings > Advanced. Back returns to where
it was opened from. No game, no network.
"""
import unittest

from openrecomp import i18n
from openrecomp.nav import Game, Nav
import test_online_nav as online_fakes
from test_t4_lobby_entry import LobbyModes


class Labelled(LobbyModes):
    """Any adapter that offers a direct page names it itself (a later game: "Play by IP")."""

    def __init__(self):
        super().__init__("labelled")
        self.snapshot["capabilities"].update(direct_available=True, direct_label="@online.status")


class Stubborn(LobbyModes):
    """The adapter refuses to leave direct mode (a check or a match still runs)."""

    def online_action(self, action):
        if action == "mode_lobby":
            self.calls.append(("online", action))
            return
        super().online_action(action)


class DirectEntry(unittest.TestCase):
    choose = online_fakes.OnlineNavigation.choose

    def setUp(self):
        self.use(LobbyModes())

    def use(self, adapter):
        self.a = adapter
        self.gid = adapter.m["id"]
        self.nav = Nav([Game(adapter.m, adapter)], language="en")
        self.nav.screen = "hub"
        self.nav.sec[self.gid] = "online"

    def row(self, iid):
        return next((row for row in self.nav.items() if row.get("id") == iid), None)

    def focused(self):
        items = self.nav.items()
        return items[self.nav.focus_index(items)].get("id")

    # ------------------------------------------------------------ the row
    def test_row_is_a_footer_link_of_the_login_card(self):
        row = self.row("mode_direct")
        self.assertEqual(row["region"], "login")
        self.assertEqual((row["label"], row["hint"], row["verb"]), ("@t4.direct_advanced", "@t4.direct_hint", "@open"))
        self.assertFalse(row["disabled"])
        footer = self.nav.view()["online"]["footer"]
        self.assertIn(i18n.text("en", "t4.direct_advanced"), [link["label"] for link in footer])
        for language in i18n.LANGUAGES:
            with self.subTest(language=language):
                self.assertTrue(i18n.text(language, "t4.direct_advanced"))
                self.assertTrue(i18n.text(language, "t4.direct_hint"))

    def test_row_is_absent_without_the_capability(self):
        self.use(LobbyModes("t5dr"))
        self.assertIsNone(self.row("mode_direct"))
        self.assertNotIn("mode_direct", [link.get("label") for link in self.nav.view()["online"]["footer"]])

    def test_row_is_shown_after_an_error_and_a_kick(self):
        for phase in ("error", "kicked"):
            with self.subTest(phase=phase):
                self.a.snapshot["phase"] = phase
                self.assertFalse(self.row("mode_direct")["disabled"])

    def test_row_is_gone_while_logged_in_searching_or_in_a_match(self):
        for phase in ("logged_in", "searching", "cancelling", "connecting", "matched", "playing", "result"):
            with self.subTest(phase=phase):
                self.a.snapshot["phase"] = phase
                self.assertIsNone(self.row("mode_direct"))
                self.assertFalse(self.nav._direct_entry_item(self.nav.game, self.a.online_state())["run"])

    def test_row_is_disabled_while_busy_or_a_game_runs(self):
        for busy, running in ((True, False), (False, True)):
            with self.subTest(busy=busy, running=running):
                self.a.snapshot["busy"] = busy
                self.a.is_running = running
                row = self.row("mode_direct")
                self.assertTrue(row["disabled"])
                self.assertIsNone(row["run"])
                self.assertEqual(row["verb"], "")
                self.choose("mode_direct")
                self.assertEqual(self.a.calls, [])
                self.assertFalse(self.a.online_state()["capabilities"].get("direct_ip"))
        self.a.snapshot["busy"], self.a.is_running = False, False
        self.assertFalse(self.row("mode_direct")["disabled"])

    # ------------------------------------------------------------ open and back
    def test_open_from_the_card_and_back_lands_on_the_row(self):
        self.choose("mode_direct")
        self.assertEqual(self.a.calls, [("online", "mode_direct")])
        self.assertEqual(self.nav.section(), "online")
        self.assertIn("host", [row.get("id") for row in self.nav.items()])
        self.assertNotIn(self.gid, getattr(self.nav, "direct_from_settings", set()))
        self.assertEqual(self.row("direct_back")["label"], "@online_ui.login_back")
        self.nav.act("back", device="xbox")
        self.assertEqual(self.a.calls[-2:], [("online", "disconnect"), ("online", "mode_lobby")])
        self.assertEqual((self.nav.screen, self.nav.section()), ("hub", "online"))
        self.assertEqual(self.nav.view()["online"]["layout"], "login")
        self.assertEqual(self.focused(), "mode_direct")
        self.nav.act("down", device="xbox")       # the landing happens once: the pad moves on from there
        self.assertNotEqual(self.focused(), "mode_direct")

    def back_prompt(self):
        label = next(p["label"] for p in self.nav.view()["prompts"] if p.get("action") == "back")
        keys = ("games", "online_ui.login_back", "back")
        return next(("@" + key for key in keys if i18n.text("en", key) == label), label)

    def test_the_b_prompt_names_where_back_goes(self):
        self.assertEqual(self.back_prompt(), "@games")
        self.choose("mode_direct")                                    # from the card: back to the login card
        self.assertEqual(self.back_prompt(), "@online_ui.login_back")
        self.nav.act("back", device="xbox")
        self.nav.sec[self.gid] = "settings"
        self.choose("mode_direct")                                    # from Settings > Advanced: back there
        self.assertEqual(self.back_prompt(), "@back")
        self.nav.act("back", device="xbox")
        self.assertEqual(self.nav.section(), "settings")

    def test_back_row_on_the_page_does_the_same(self):
        self.choose("mode_direct")
        self.choose("direct_back")
        self.assertEqual(self.a.calls[-2:], [("online", "disconnect"), ("online", "mode_lobby")])
        self.assertEqual(self.nav.section(), "online")
        self.assertEqual(self.focused(), "mode_direct")

    def test_open_from_settings_still_returns_to_settings(self):
        self.nav.sec[self.gid] = "settings"
        row = self.row("mode_direct")
        self.assertEqual((row["settingsGroup"], row["label"]), ("advanced", "@t4.direct_advanced"))
        self.choose("mode_direct")
        self.assertEqual(self.nav.section(), "online")
        self.assertEqual(self.row("direct_back")["label"], "@t4.direct_back")
        self.nav.act("back", device="xbox")
        self.assertEqual(self.nav.section(), "settings")
        self.assertEqual(self.a.calls[-2:], [("online", "disconnect"), ("online", "mode_lobby")])

    def test_each_opening_remembers_its_own_way_back(self):
        self.a.snapshot["capabilities"]["lobby_available"] = True
        self.nav.sec[self.gid] = "settings"
        self.choose("mode_direct")
        self.choose("mode_lobby")                 # the page's own "lobby" row: the card again
        self.assertEqual(self.nav.view()["online"]["layout"], "login")
        self.choose("mode_direct")                # now from the card
        self.nav.act("back", device="xbox")
        self.assertEqual(self.nav.section(), "online")
        self.assertEqual(self.focused(), "mode_direct")
        self.nav.sec[self.gid] = "settings"
        self.choose("mode_direct")                # and from Settings again
        self.nav.act("back", device="xbox")
        self.assertEqual(self.nav.section(), "settings")

    def test_a_refused_switch_back_keeps_the_direct_page(self):
        self.use(Stubborn())
        self.choose("mode_direct")
        self.nav.act("back", device="xbox")
        self.assertEqual(self.a.calls[-2:], [("online", "disconnect"), ("online", "mode_lobby")])
        self.assertIn("host", [row.get("id") for row in self.nav.items()])
        self.assertEqual(self.nav.screen, "hub")

    def test_an_adapter_that_starts_in_direct_mode_goes_back_to_the_games(self):
        self.a.snapshot["capabilities"]["direct_ip"] = True
        self.assertEqual(self.row("direct_back")["label"], "@t4.direct_back")
        self.nav.act("back", device="xbox")
        self.assertEqual(self.nav.screen, "start")
        self.assertEqual(self.a.calls, [("online", "disconnect")])

    # ------------------------------------------------------------ other adapters
    def test_an_adapter_names_its_own_direct_page(self):
        self.use(Labelled())
        self.assertEqual(self.row("mode_direct")["label"], "@online.status")
        self.nav.sec[self.gid] = "settings"
        row = self.row("mode_direct")
        self.assertEqual((row["label"], row["detail"]["title"]), ("@online.status", "@online.status"))
        self.nav.sec[self.gid] = "online"
        self.choose("mode_direct")
        self.assertEqual(self.a.calls, [("online", "mode_direct")])
        self.nav.act("back", device="xbox")
        self.assertEqual(self.focused(), "mode_direct")

    def test_an_adapter_gives_its_own_hint_and_t4s_hint_stays_t4s(self):
        """CD2: a text shown for a game comes from that game's adapter (T4's 'run the checks' never for another)."""
        adapter = Labelled()
        adapter.snapshot["capabilities"].update(direct_hint="@online.status")
        self.use(adapter)
        row = self.row("mode_direct")
        self.assertEqual((row["hint"], row["detail"]["lead"]), ("@online.status", "@online.status"))
        self.use(LobbyModes())
        row = self.row("mode_direct")
        self.assertEqual((row["hint"], row["detail"]["lead"]), ("@t4.direct_hint", "@t4.direct_hint"))

    def test_session_kind_pages_go_to_the_session_builder(self):
        seen = []

        def session(g, state):
            seen.append((g.id, state["capabilities"]["direct_kind"]))
            return [dict(kind="action", id="online_status", label="@online.status", hint="", detail={})]

        self.nav._session_direct_items = session
        self.a.snapshot["capabilities"].update(direct_ip=True, direct_kind="session")
        self.assertEqual([row.get("id") for row in self.nav.items()], ["online_status"])
        self.assertEqual(seen[-1], (self.gid, "session"))
        self.a.snapshot["capabilities"]["direct_kind"] = "checks"
        self.assertIn("check", [row.get("id") for row in self.nav.items()])


if __name__ == "__main__":
    unittest.main()
