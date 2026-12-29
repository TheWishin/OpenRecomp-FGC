"""Local player setup uses the existing mouse, keyboard and controller row actions."""
from pathlib import Path
import re
import unittest

from openrecomp.nav import Game, Nav
from openrecomp import i18n
from test_controls_nav import ControlsFake


class LocalControlsFake(ControlsFake):
    def __init__(self):
        super().__init__()
        self.mode = "one"
        self.online_player = None
        self.custom_available = False
        self.confirm_custom = False
        self.refuse_keyboard = False

    def controls_local_setup(self):
        out = dict(mode=self.mode, online_hint="@controls.local.online_t4", custom_available=self.custom_available,
                   confirm_custom=self.confirm_custom, keys_help=dict(p1_directions="UP DOWN LEFT RIGHT",
                   p1_attacks="A S Z X", p2_directions="I K J L", p2_attacks="U O M PERIOD"))
        if self.m.get("adapter") != "t4":
            out["online_player"] = self.online_player
        return out

    def controls_set_local_setup(self, mode, confirmed=False):
        if self.running():
            raise RuntimeError("@controls.running")
        if mode == "two_keyboards" and self.refuse_keyboard:
            raise RuntimeError("@controls.keyboard_overlap")
        if confirmed:
            self.confirm_custom = False
            self.custom_available = True
        self.calls.append(("setup", mode))
        self.mode = mode
        self.online_player = None
        return True

    def controls_set_online_player(self, player):
        self.calls.append(("online_player", player))
        self.online_player = player
        return True

    def controls(self):
        return [dict(id="keyboard" + str(p), name="@controls.type.keyboard", type="keyboard", port=p,
                     slots=[dict(id="1", label="1", value="U" if p == 0 else "NUM4")]) for p in range(2)]


class LocalControlsNavigation(unittest.TestCase):
    def setUp(self):
        self.a = LocalControlsFake()
        self.nav = Nav([Game(self.a.m, self.a)], language="en")
        self.nav.screen = "hub"
        self.nav.sec[self.nav.game.id] = "controls"

    def focus(self, row):
        self.nav.focus[self.nav.key()] = next(i for i, it in enumerate(self.nav.items()) if it.get("id") == row)

    def test_setup_cycles_four_choices_and_swap_uses_one_backend_edit(self):
        row = self.nav.items()[0]
        self.assertEqual(row["id"], "ctl:local")
        self.assertEqual([v for v, _ in row["options"]], ["one", "mixed", "two_keyboards", "two_controllers"])
        self.focus("ctl:local")
        self.nav.act("right", device="xbox")
        self.assertEqual(self.a.calls, [("setup", "keyboard_controller")])
        self.focus("ctl:local_player1")
        self.nav.act("confirm", device="keyboard")
        self.assertEqual(self.a.calls[-1], ("setup", "controller_keyboard"))
        self.focus("ctl:local")
        self.nav.act("right", device="xbox")
        self.assertEqual(self.a.calls[-1], ("setup", "two_keyboards"))
        self.assertNotIn("ctl:local_player1", [row.get("id") for row in self.nav.items()])
        self.nav.act("confirm", device="xbox")
        self.assertEqual(self.a.calls[-1], ("setup", "two_controllers"))

    def test_mouse_cycles_setup_and_online_player(self):
        self.nav.click_row(0)
        self.assertEqual(self.a.calls, [("setup", "keyboard_controller")])
        index = next(i for i, row in enumerate(self.nav.items()) if row.get("id") == "ctl:online_player")
        self.nav.click_row(index)
        self.assertEqual(self.a.calls[-1], ("online_player", 0))
        self.nav.click_row(index)
        self.assertEqual(self.a.calls[-1], ("online_player", 1))

    def test_online_player_stays_automatic_until_a_player_is_selected(self):
        self.a.mode = "two_controllers"
        row = next(row for row in self.nav.items() if row.get("id") == "ctl:online_player")
        self.assertIsNone(row["current"])
        self.assertEqual(row["value"], "@controls.player.auto")
        self.assertEqual([value for value, _label in row["options"]], [None, 0, 1])
        self.focus("ctl:online_player")
        for expected in (0, 1, None):
            self.nav.act("right", device="xbox")
            self.assertEqual(self.a.calls[-1], ("online_player", expected))

    def test_custom_file_is_shown_and_first_change_applies_a_supported_choice(self):
        self.a.mode = "custom"
        row = self.nav.items()[0]
        self.assertEqual(row["value"], "@controls.local.custom")
        self.assertEqual(row["current"], "custom")
        self.focus("ctl:local")
        self.nav.act("left", device="keyboard")
        self.assertEqual(self.a.calls, [("setup", "two_controllers")])

    def test_two_keyboard_tabs_show_players_and_either_can_be_bound(self):
        self.a.mode = "two_keyboards"
        self.focus("ctl:local")
        view = self.nav.view()["bindingsPage"]
        self.assertEqual(len(view["tabs"]), 2)
        self.assertTrue(view["tabs"][0]["label"].startswith("P1"))
        self.assertTrue(view["tabs"][1]["label"].startswith("P2"))
        self.assertTrue(view["detail"]["keyboardHelp"])
        self.assertTrue(view["detail"]["onlineHint"])
        self.nav.act("chapterNext", device="xbox")
        self.focus("keyboard1:1")
        self.nav.act("confirm", device="xbox")
        self.assertEqual(self.a.calls[-1], ("bind", "keyboard1", "1"))
        self.assertTrue(self.nav.binding_active())

    def test_unused_keyboard_tab_keeps_its_player_and_marks_routing_inactive(self):
        pad = self.a.controls()[1]
        pad["active"] = False
        label = self.nav._ctl_tab_label(pad)
        self.assertEqual(label["_text"], "controls.tab_inactive")
        inner = label["_values"]["tab"]
        self.assertEqual(inner["_values"]["player"]["_values"]["n"], 2)

    def test_setup_respects_dry_run_and_running_game_guard(self):
        self.focus("ctl:local")
        self.nav.dry = True
        self.nav.act("right", device="xbox")
        self.assertEqual(self.a.calls, [])
        self.nav.dry = False
        self.a.is_running = True
        self.nav.act("right", device="xbox")
        self.assertEqual(self.a.calls, [])
        self.assertTrue(self.nav.view()["toast"])

    def test_initial_focus_is_on_a_device_not_on_the_setup(self):
        items = self.nav.items()
        self.assertNotEqual(items[self.nav.focus_index(items)].get("id"), "ctl:local")

    def test_explicit_online_choice_can_be_cleared_in_one_player(self):
        self.a.online_player = 1
        self.focus("ctl:online_player")
        self.nav.act("right", device="xbox")
        self.assertIsNone(self.a.online_player)
        self.assertNotIn("ctl:online_player", [row.get("id") for row in self.nav.items()])

    def test_tekken4_never_offers_an_online_player_row(self):
        self.a.m["adapter"] = "t4"
        for mode in ("one", "two_keyboards", "controller_keyboard"):
            self.a.mode = mode
            self.assertNotIn("ctl:online_player", [row.get("id") for row in self.nav.items()])

    def test_custom_replacement_asks_once_and_custom_remains_selectable(self):
        self.a.mode = "custom"
        self.a.confirm_custom = True
        self.focus("ctl:local")
        self.nav.act("right", device="xbox")
        self.assertEqual(self.a.calls, [])
        self.assertEqual(self.nav.confirm_kind, "controls_replace_custom")
        self.nav.act("right", device="xbox")
        self.nav.act("confirm", device="xbox")
        self.assertEqual(self.a.calls, [("setup", "one")])
        row = self.nav.items()[0]
        self.assertIn("custom", [value for value, _ in row["options"]])
        self.focus("ctl:local")
        self.nav.act("left", device="xbox")
        self.assertEqual(self.a.calls[-1], ("setup", "custom"))
        self.assertIsNone(self.nav.overlay)

    def test_unavailable_shared_keyboard_choice_is_skipped_with_all_inputs(self):
        for action in ("right", "confirm", "click"):
            with self.subTest(action=action):
                self.a.mode = "keyboard_controller"
                self.a.refuse_keyboard = True
                self.focus("ctl:local")
                if action == "click":
                    self.nav.click_row(0)
                else:
                    self.nav.act(action, device="xbox")
                self.assertEqual(self.a.mode, "two_controllers")
                self.assertTrue(self.nav.view()["toast"])

    def test_left_skips_an_unavailable_keyboard_choice_in_the_same_direction(self):
        self.a.mode = "two_controllers"
        self.a.refuse_keyboard = True
        self.focus("ctl:local")
        self.nav.act("left", device="xbox")
        self.assertEqual(self.a.mode, "keyboard_controller")
        self.assertEqual(self.nav.view()["toast"], i18n.text("en", "controls.local.skipped"))

    def test_cancel_or_default_confirm_on_custom_warning_never_writes(self):
        for action in ("back", "confirm"):
            with self.subTest(action=action):
                self.a.mode = "custom"
                self.a.confirm_custom = True
                self.a.calls.clear()
                self.focus("ctl:local")
                self.nav.act("right", device="xbox")
                self.assertEqual(self.nav.confirm_kind, "controls_replace_custom")
                self.nav.act(action, device="xbox")
                self.assertEqual(self.a.calls, [])
                self.assertEqual(self.a.mode, "custom")
                self.assertIsNone(self.nav.overlay)

    def test_reset_overlap_warns_and_repairs_only_after_the_player_accepts(self):
        self.a.mode = "two_keyboards"
        setup = self.a.controls_local_setup
        overlapping = [False]
        self.a.controls_local_setup = lambda: dict(setup(), keyboard_overlap=overlapping[0])

        def reset(pad):
            self.a.calls.append(("reset", pad))
            overlapping[0] = True
            return True

        def repair():
            self.a.calls.append(("repair",))
            overlapping[0] = False
            return True

        self.a.reset_controls = reset
        self.a.controls_fix_keyboard_overlap = repair
        self.nav._ask("controls_reset")
        self.nav.act("right", device="xbox")
        self.nav.act("confirm", device="xbox")
        self.assertEqual(self.nav.confirm_kind, "controls_fix_keyboard_overlap")
        self.assertIn(i18n.text("en", "controls.local.reset_overlap"), self.nav.view()["dialog"]["text"])
        self.assertNotIn(("repair",), self.a.calls)
        self.nav.act("right", device="xbox")
        self.nav.act("confirm", device="xbox")
        self.assertIn(("repair",), self.a.calls)
        self.assertFalse(overlapping[0])

    def test_file_keys_and_localized_names_are_only_shown_on_setup_rows(self):
        self.a.mode = "two_keyboards"
        for language, names in (("de", ("S1", "S2")), ("es", ("J1", "J2")),
                                ("ja", ("1P", "2P")), ("ko", ("1P", "2P"))):
            self.nav.language = language
            self.focus("ctl:local")
            help_text = self.nav.view()["bindingsPage"]["detail"]["keyboardHelp"]
            self.assertIn("A S Z X", help_text)
            for name in names:
                self.assertIn(name, help_text)
            self.focus("keyboard0:1")
            detail = self.nav.view()["bindingsPage"]["detail"]
            self.assertEqual(detail["keyboardHelp"], "")
            self.assertEqual(detail["onlineHint"], "")


class LocalControlsLayout(unittest.TestCase):
    def test_local_setup_catalog_entries_keep_their_unicode_text(self):
        for language in i18n.LANGUAGES:
            catalog = i18n.catalog(language)
            keys = [key for key in i18n.catalog("en") if key.startswith("controls.local.")]
            keys.append("controls.keyboard_overlap")
            self.assertGreaterEqual(len(keys), 18)
            for key in keys:
                with self.subTest(language=language, key=key):
                    text = catalog[key]
                    self.assertNotIn("\ufffd", text)
                    if key not in ("controls.local.player1", "controls.local.reset_overlap"):
                        self.assertNotIn("?", text)

    def test_setup_help_wraps_without_losing_words(self):
        source = (Path(__file__).parents[1] / "openrecomp/ui/BindingsPage.qml").read_text(encoding="utf-8")
        for name in ("bindingsHelp", "bindingsKeyboardHelp", "bindingsOnlineHint"):
            item = re.search(r'Text\s*\{[^{}]*objectName:\s*"' + name + r'"[^{}]*\}', source).group()
            self.assertIn("wrapMode: Text.Wrap", item)
            self.assertIn("textFormat: Text.PlainText", item)
            self.assertNotIn("elide:", item)
            self.assertNotIn("maximumLineCount:", item)
        self.assertIn("contentWidth: tabs.width", source)
        self.assertIn("Qt.callLater(tabViewport.reveal)", source)
        self.assertNotIn("scale: Math.min(1", source)
        self.assertNotIn("onBChanged", source)


if __name__ == "__main__":
    unittest.main()
