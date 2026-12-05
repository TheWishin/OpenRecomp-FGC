"""0.1.9: the generic direct session page (Play by IP: Host, Join, play again), driven by a fake adapter.

The page is drawn from the adapter's snapshot (DESIGN_PL 4.2): phase, busy, role, message, direct{title, actions,
rows, help} and the capabilities direct_ip / direct_kind "session". Every row the player confirms goes to
online_action(id); Back leaves the way the Direct connection row came. Texts from the other PC are shown as
literals only. No game, no network.
"""
import unittest

from openrecomp import i18n
from openrecomp.nav import Game, Nav
from openrecomp.nav_online_layout import SESSION_ACTIONS, session_direct, session_text
import test_online_nav as online_fakes
from test_t4_lobby_entry import LobbyModes

ACTIONS_BY_PHASE = {
    "idle": ["host", "join"],
    "waiting": ["cancel_match"],
    "connecting": ["cancel_match"],
    "starting": ["cancel_match"],
    "playing": ["stop_match"],
    "ended": ["again", "leave"],
    "error": ["host", "join"],
}
BUSY = ("waiting", "connecting", "starting", "playing")


class Session(LobbyModes):
    """A game whose direct mode is a Play by IP session (the T5DR adapter fills the same snapshot)."""

    def __init__(self):
        super().__init__("t5dr")
        self.snapshot["capabilities"].update(direct_available=True, direct_label="@direct.title",
                                             direct_kind="session", lobby_available=True)
        self.texts["online_address"] = ""
        self.set_phase("idle")

    def set_phase(self, phase, **more):
        direct = dict(title="@direct.title", actions=list(ACTIONS_BY_PHASE[phase]), rows=[], help=[])
        direct.update(more.pop("direct", {}))
        self.direct = direct
        self.session = dict(phase=phase, busy=phase in BUSY, role=more.pop("role", ""),
                            message=more.pop("message", "@direct.s.idle"), direct=direct)
        self.session.update(more)

    def online_state(self):
        state = super().online_state()
        if state["capabilities"].get("direct_ip"):
            state.update(self.session)
        return state


class SessionPage(unittest.TestCase):
    choose = online_fakes.OnlineNavigation.choose

    def setUp(self):
        self.a = Session()
        self.gid = self.a.m["id"]
        self.nav = Nav([Game(self.a.m, self.a)], language="en")
        self.nav.screen = "hub"
        self.nav.sec[self.gid] = "online"
        self.choose("mode_direct")                       # from the Online card, as a player opens it
        self.a.calls.clear()

    def ids(self):
        return [row.get("id") for row in self.nav.items()]

    def row(self, iid):
        return next((row for row in self.nav.items() if row.get("id") == iid), None)

    def shown(self, language="en"):
        self.nav.language = language
        return self.nav.view()

    def focused(self):
        items = self.nav.items()
        return items[self.nav.focus_index(items)].get("id")

    # ------------------------------------------------------------ the contract
    def test_the_seam_picks_the_session_page(self):
        self.assertTrue(session_direct(self.a.online_state()))
        self.assertEqual(self.ids(), ["online_status", "host", "online_address", "join", "mode_lobby", "direct_back"])
        self.assertNotIn("check", self.ids())            # not Tekken 4's checks page
        self.assertEqual(SESSION_ACTIONS, ("host", "join", "cancel_match", "stop_match", "again", "leave"))

    def test_every_phase(self):
        expected = {
            "idle": ["online_status", "host", "online_address", "join", "mode_lobby", "direct_back"],
            "waiting": ["online_status", "cancel_match", "online_address", "direct_back"],
            "connecting": ["online_status", "cancel_match", "online_address", "direct_back"],
            "starting": ["online_status", "cancel_match", "online_address", "direct_back"],
            "playing": ["online_status", "stop_match", "online_address", "direct_back"],
            "ended": ["online_status", "again", "leave", "online_address", "mode_lobby", "direct_back"],
            "error": ["online_status", "host", "online_address", "join", "mode_lobby", "direct_back"],
        }
        for phase, ids in expected.items():
            with self.subTest(phase=phase):
                self.a.set_phase(phase, message="@direct.s.host_wait")
                self.assertEqual(self.ids(), ids)
                card = self.shown()["online"]
                self.assertEqual(card["layout"], "card")
                self.assertEqual(card["title"], "Play by IP")
                self.assertEqual(card["message"], "Waiting for your friend. Tell them your address.")
                self.assertEqual(card["error"], phase == "error")
                self.assertIsNone(card["connection"])     # not the lobby's match card
                self.assertIsNone(card["primary"])

    def test_starting_keeps_the_session_title_and_message(self):
        self.a.set_phase("starting", message=i18n.message("direct.s.starting", name=i18n.literal("Bo"), ms=48,
                                                          delay=2))
        card = self.shown()["online"]
        self.assertEqual(card["title"], "Play by IP")
        self.assertEqual(card["message"], "Starting the match against Bo: ping 48 ms, input delay 2 frames.")
        self.assertNotIn("backdrop", card)

    def test_status_row_with_role_and_value_rows(self):
        rows = [dict(k="@direct.row.address", v=i18n.literal("203.0.113.5")),
                dict(k="@direct.row.ping", v=i18n.message("online_ui.ping_ms", ping=31), accent=True)]
        self.a.set_phase("waiting", role="host", direct=dict(rows=rows))
        status = self.row("online_status")["detail"]["rows"]
        self.assertEqual(status[0], dict(k="@direct.row.role", v="@direct.role_host"))
        self.assertEqual([r["k"] for r in status[1:]], ["@direct.row.address", "@direct.row.ping"])
        self.assertEqual([r["accent"] for r in status[1:]], [False, True])
        self.assertEqual(self.ids()[-3:], ["direct:0", "direct:1", "direct_back"])
        shown = self.shown()["online"]
        lines = {line["id"]: line for line in shown["lines"]}
        self.assertEqual((lines["direct:0"]["label"], lines["direct:0"]["value"]), ("Your address", "203.0.113.5"))
        self.assertEqual(lines["direct:1"]["value"], "31 ms")
        self.assertIn(dict(k="Role", v="Host", accent=False), shown["detail"]["rows"])
        self.a.set_phase("waiting", role="join")
        self.assertEqual(self.row("online_status")["detail"]["rows"][0]["v"], "@direct.role_join")

    def test_help_rows(self):
        help_lines = ["@direct.s.ports_working", i18n.message("direct.s.lan", lan=i18n.literal("192.168.1.20")), None, ""]
        self.a.set_phase("waiting", role="host", direct=dict(help=help_lines))
        self.assertEqual([i for i in self.ids() if i.startswith("help:")], ["help:0", "help:1"])
        lines = {line["id"]: line for line in self.shown()["online"]["lines"]}
        self.assertEqual(lines["help:0"]["label"], "Asking your router to open the ports...")
        self.assertEqual(lines["help:1"]["label"], "In the same home network your friend types: 192.168.1.20")
        self.assertIsNone(self.row("help:0").get("run"))  # information only

    # ------------------------------------------------------------ busy
    def test_busy_locks_host_join_and_the_address(self):
        self.a.set_phase("waiting", role="host")
        self.a.direct["actions"] = ["host", "join", "cancel_match"]   # even if an adapter lists them
        for iid in ("host", "join", "online_address"):
            with self.subTest(iid=iid):
                row = self.row(iid)
                self.assertTrue(row["disabled"])
                self.assertIsNone(row["run"])
                self.assertEqual(row["verb"], "")
        self.assertFalse(self.row("cancel_match")["disabled"])
        self.assertIsNone(self.row("mode_lobby"))
        for iid in ("host", "join", "online_address"):
            self.choose(iid)
        self.assertEqual(self.a.calls, [])
        self.assertNotEqual(self.nav.overlay, "osk")      # no keyboard for the address while busy
        lines = {line["id"]: line for line in self.shown()["online"]["lines"]}
        self.assertTrue(lines["online_address"]["disabled"])
        self.a.set_phase("idle")
        lines = {line["id"]: line for line in self.shown()["online"]["lines"]}
        self.assertEqual(lines["online_address"]["kind"], "field")

    def test_busy_flag_alone_also_locks(self):
        self.a.set_phase("idle", busy=True)
        self.assertTrue(self.row("host")["disabled"])
        self.assertTrue(self.row("online_address")["disabled"])
        self.assertIsNone(self.row("mode_lobby"))

    # ------------------------------------------------------------ actions
    def test_every_action_goes_to_online_action(self):
        for phase, actions in (("idle", ["host", "join"]), ("waiting", ["cancel_match"]),
                               ("playing", ["stop_match"]), ("ended", ["again", "leave"])):
            for iid in actions:
                with self.subTest(phase=phase, action=iid):
                    self.a.set_phase(phase)
                    self.a.calls.clear()
                    self.choose(iid)
                    self.assertEqual(self.a.calls, [("online", iid)])

    def test_unknown_or_repeated_actions_are_not_shown(self):
        self.a.set_phase("idle")
        self.a.direct["actions"] = ["join", "start_match", "join", "check", "rm -rf", 7, None, "host"]
        ids = self.ids()
        self.assertEqual(ids[:4], ["online_status", "online_address", "join", "host"])   # the adapter's order
        for iid in ("start_match", "check", "rm -rf"):
            self.assertNotIn(iid, ids)

    def test_no_actions_still_gives_the_address_and_back(self):
        self.a.set_phase("idle")
        self.a.direct["actions"] = []
        self.assertEqual(self.ids(), ["online_status", "online_address", "mode_lobby", "direct_back"])

    def test_labels(self):
        self.a.set_phase("waiting", role="host")
        self.assertEqual(self.row("cancel_match")["label"], "@direct.stop_hosting")
        self.a.set_phase("connecting", role="join")
        self.assertEqual(self.row("cancel_match")["label"], "@cancel")
        self.a.set_phase("playing")
        self.assertEqual(self.row("stop_match")["label"], "@online.stop_match")
        self.a.set_phase("ended")
        self.assertEqual((self.row("again")["label"], self.row("leave")["label"]), ("@direct.again", "@direct.leave"))
        self.a.set_phase("idle")
        self.assertEqual((self.row("host")["label"], self.row("join")["label"]), ("@direct.host", "@direct.join"))
        self.assertEqual(self.row("online_address")["label"], "@direct.address")
        self.assertEqual(self.row("mode_lobby")["label"], "@direct.lobby")

    def test_the_address_field_edits_the_text_value(self):
        self.a.set_phase("idle")
        self.a.texts["online_address"] = "203.0.113.5:7810"
        row = self.row("online_address")
        self.assertEqual(row["verb"], "@change")
        self.assertEqual(i18n.localize(row["value"], "en"), "203.0.113.5:7810")
        self.assertEqual(i18n.localize(row["detail"]["rows"][0]["v"], "en"), "203.0.113.5:7810")
        self.choose("online_address")                    # the pad opens the on-screen keyboard for it
        self.assertEqual((self.nav.overlay, self.nav.osk["tid"]), ("osk", "online_address"))
        self.assertEqual(self.nav.osk["text"], "203.0.113.5:7810")

    def test_mode_lobby_row(self):
        self.a.set_phase("idle")
        self.choose("mode_lobby")
        self.assertEqual(self.a.calls, [("online", "mode_lobby")])
        self.assertIn("login_guest", self.ids())         # back on the login card
        self.choose("mode_direct")
        self.a.snapshot["capabilities"]["lobby_available"] = False
        self.assertNotIn("mode_lobby", self.ids())

    # ------------------------------------------------------------ Back
    def test_back_from_the_card(self):
        self.assertEqual(self.row("direct_back")["label"], "@online_ui.login_back")
        self.nav.act("back", device="xbox")
        self.assertEqual(self.a.calls, [("online", "disconnect"), ("online", "mode_lobby")])
        self.assertEqual(self.nav.view()["online"]["layout"], "login")
        self.assertEqual(self.focused(), "mode_direct")

    def test_back_row_while_busy_disconnects(self):
        self.a.set_phase("playing")
        self.choose("direct_back")
        self.assertEqual(self.a.calls, [("online", "disconnect"), ("online", "mode_lobby")])
        self.assertIn("login_guest", self.ids())

    def test_back_from_settings(self):
        self.nav.act("back", device="xbox")
        self.nav.sec[self.gid] = "settings"
        self.choose("mode_direct")
        self.assertEqual(self.row("direct_back")["label"], "@direct.back")
        self.nav.act("back", device="xbox")
        self.assertEqual(self.nav.section(), "settings")

    # ------------------------------------------------------------ the other PC's text
    def test_text_from_the_other_pc_is_only_ever_a_literal(self):
        evil = "{name} @cancel {0}"
        self.a.set_phase("playing", message=i18n.message("direct.s.playing", name="@cancel"),
                         direct=dict(title="Free Play!!", rows=[dict(k="@direct.row.opponent", v="@cancel"),
                                                                 dict(k="@direct.row.opponent", v=evil),
                                                                 dict(k=evil, v="x"),
                                                                 dict(k="@not.a.key", v="x"),
                                                                 "junk"],
                                     help=["@cancel", evil, i18n.message("direct.s.left", name=evil),
                                           i18n.message("no.such.key", name="x"), ["list"], 12]))
        shown = self.shown()
        card = shown["online"]
        self.assertEqual(card["message"], "Playing against @cancel.")
        self.assertEqual(card["title"], "Free Play!!")    # a plain string is shown as it is, never as a key
        lines = {line["id"]: line for line in card["lines"]}
        self.assertEqual(lines["direct:0"]["value"], "Cancel")   # our own catalog reference
        self.assertEqual(lines["direct:1"]["value"], evil)
        self.assertNotIn("direct:2", lines)               # a label that is not ours is dropped
        self.assertEqual([lines[k]["label"] for k in sorted(lines) if k.startswith("help:")],
                         ["Cancel", evil, evil + " left. The session is over.", "12"])
        self.assertEqual(session_text(evil), i18n.literal(evil))
        self.assertEqual(session_text("@not.a.key"), i18n.literal("@not.a.key"))
        self.assertEqual(session_text(dict(_text="direct.s.left", _values=dict(name="@cancel"))),
                         i18n.message("direct.s.left", name=i18n.literal("@cancel")))
        self.assertEqual(session_text(True), "")
        self.assertEqual(session_text(None), "")

    def test_the_page_in_every_language(self):
        self.a.set_phase("ended", role="join",
                         message=i18n.message("direct.s.result_won", mine=2, theirs=1, name=i18n.literal("Bo")),
                         direct=dict(rows=[dict(k="@direct.row.opponent", v=i18n.literal("Bo"))],
                                     help=["@direct.s.ports_shared"]))
        for language in i18n.LANGUAGES:
            with self.subTest(language=language):
                card = self.shown(language)["online"]
                self.assertEqual(card["title"], i18n.text(language, "direct.title"))
                self.assertIn("Bo", card["message"])
                self.assertIn("2", card["message"])
                labels = [line["label"] for line in card["lines"]]
                for key in ("direct.again", "direct.leave", "direct.address", "direct.lobby"):
                    self.assertIn(i18n.text(language, key), labels)
                self.assertNotIn("@", " ".join(str(label) for label in labels))


if __name__ == "__main__":
    unittest.main()
