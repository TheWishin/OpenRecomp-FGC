# SPDX-License-Identifier: MIT
"""Controller paths for both PS2 games, using only synthetic adapter state."""
import tempfile
import unittest

from openrecomp import ps2_games
from openrecomp.adapters.base import Adapter, Missing
from openrecomp.nav import Game, Nav


class Installed(Adapter):
    built = True
    playing = False

    def found(self):
        return True

    def ready(self):
        return self.built

    def running(self):
        return self.playing

    def stop(self):
        self.playing = False

    def controls_supported(self):
        return True

    def support_available(self):
        return True

    def settings(self):
        return [dict(id=sid, label="@ps2.volume", options=[(False, "@off"), (True, "@on")], value=True)
                for sid in ("show_fps", "netcode", "volume")]

    def sources(self):
        return [dict(id="iso", kind="file", exts=[".iso"], dirs=[], label="@ps2.choose_iso", value="", ok=True, hint=""),
                dict(id="folder", kind="file_or_folder", exts=[".zip"], dirs=[], label="@game_folder", value="", ok=True, hint="")]

    def build_ready(self):
        return ""

    def build_state(self):
        return dict(super().build_state(), result="@ps2.build_finished" if self.built else "")


class PS2Navigation(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.picker_dirs = {".zip": folder, "folder": folder}
        self.games = ps2_games.manifests()
        self.assertEqual({m["id"] for m in self.games}, {"tag1", "t5ps2"})

    def test_controller_install_and_update(self):
        for manifest in self.games:
            with self.subTest(game=manifest["id"]):
                nav = Nav([Game(manifest, Missing(manifest))], language="en", picker_dirs=self.picker_dirs)
                self.asked = []
                nav.on_setup = lambda *call: self.asked.append(call)
                view = nav.view()
                self.assertEqual(view["shelf"]["tiles"][0]["ps2Art"], manifest["id"])
                self.assertEqual(view["shelf"]["tiles"][0]["bar"], "Install or choose folder")
                nav.act("confirm")
                self.assertEqual(nav.section(), "build")
                self.assertEqual([row["id"] for row in nav.items()], ["game_setup", "folder", "folder:zip"])
                main = nav.view()["build"]["main"]
                self.assertEqual(main["button"]["index"], 0)
                self.assertEqual(main["title"], "Install " + ps2_games.profile(manifest["id"])["name"])
                nav.act("confirm")
                self.assertEqual(self.asked, [("check", manifest["id"], True)])
                nav.setup_waiting = False
                nav._ask("setup_none")             # not public yet: a sentence and the way with an own folder
                dialog = nav.view()["dialog"]
                self.assertIn(ps2_games.profile(manifest["id"])["name"] + " is not published yet", dialog["text"])
                nav.act("back")
                nav.act("down")
                nav.act("down")
                nav.act("confirm")
                self.assertEqual(nav.overlay, "picker")
                self.assertEqual(nav.picker["exts"], [".zip"])
                nav.act("back")
                nav.act("up")
                nav.act("confirm")
                self.assertEqual(nav.picker["kind"], "file_or_folder")
                nav.act("back")
                old = nav.game
                old.a._source_state = dict(id="folder", running=True, result="", ok=False)
                main = nav.view()["build"]["main"]
                self.assertEqual(main["tone"], "work")
                self.assertNotIn("download", main["stepLine"].lower())
                old.a._source_state["running"] = False
                game = Game(manifest, Installed(manifest))
                game.a.built = False
                nav.install = lambda _: "@folder_saved" if nav.set_games([game]) else "@library.busy"
                self.assertTrue(nav._reload_source(old))
                self.assertIs(nav.game, game)
                self.assertEqual(nav.items()[nav.focus_index(nav.items())]["id"], "iso")
                self.assertEqual(nav.view()["build"]["cards"][0]["id"], "files")
                nav.focus_next_build_step(game)
                self.assertEqual(nav.items()[nav.focus_index(nav.items())]["id"], "build")
                game.a.built = True
                self.assertEqual(nav.view()["build"]["main"]["tone"], "done")
                self.assertNotIn("online_setup", [row["id"] for row in nav.items() if "id" in row])

    def test_controller_settings_menu_and_return(self):
        for manifest in self.games:
            with self.subTest(game=manifest["id"]):
                game = Game(manifest, Installed(manifest))
                nav = Nav([game], language="en", picker_dirs=self.picker_dirs)
                nav.on_setup = lambda *call: None
                nav.act("confirm")
                page = nav.view()
                self.assertEqual(page["gameTheme"], manifest["id"])
                self.assertTrue(page["mainMenu"]["show"])
                entries = [entry["id"] for entry in page["mainMenu"]["entries"]]
                for action in ("lobby", "offline", "settings", "controls", "support"):
                    self.assertIn(action, entries)
                for _ in range(entries.index("settings")):
                    nav.act("down")
                nav.act("confirm")
                self.assertEqual(nav.section(), "settings")
                rows = nav.items()
                groups = {row["id"]: row["settingsGroup"] for row in rows if "id" in row}
                self.assertEqual(groups["show_fps"], "display")
                self.assertEqual(groups["volume"], "audio")
                self.assertEqual(groups["netcode"], "online")
                self.assertEqual(next(row["note"] for row in rows if row.get("settingsGroup") == "online"), "@ps2.online_note")
                self.assertEqual((groups["game_updates"], groups["test_versions"]), ("updates", "updates"))
                self.assertNotIn("mode_direct", groups)
                game.a.playing = True
                nav.act("returnGame")
                self.assertFalse(game.a.playing)
                self.assertEqual(nav.section(), "play")
                self.assertIn(manifest["short"], nav.view()["hint"])

    def test_ticket_delay_does_not_offer_a_local_override(self):
        for manifest in self.games:
            game = Game(manifest, Installed(manifest))
            game.a.online_supported = lambda: True
            game.a.online_state = lambda: dict(phase="logged_in", capabilities=dict(lobby=True))
            nav = Nav([game], language="en")
            nav.dry = True
            nav._go(game, "online")
            self.assertNotIn("online_input_delay", [item.get("id") for item in nav._items_online(game)])

    def test_team_picker_is_atomic_and_back_goes_to_lead(self):
        for manifest in self.games:
            with self.subTest(game=manifest["id"]):
                game = Game(manifest, Installed(manifest))
                nav = Nav([game], language="en")
                choices = []
                game.a.fighters = lambda: [dict(key=key, name=key.upper(), image="") for key in ("a", "b", "c")]
                game.a.chosen_fighter = lambda: "random"
                game.a.set_fighter = choices.append
                nav._open_fighters()
                nav.act("right")
                nav.act("confirm")
                if game.id == "tag1":
                    self.assertEqual(nav.overlay, "fighters")
                    self.assertFalse(choices)
                    self.assertNotIn("a", [row["key"] for row in nav._fighter_list()])
                    self.assertIn("partner", nav.view()["fighterTitle"].lower())
                    nav.act("back")
                    self.assertEqual(nav.grid_focus, 1)
                    nav.act("back")
                    self.assertFalse(choices)
                    nav._open_fighters()
                    nav.act("right")
                    nav.act("confirm")
                    nav.act("right")
                    nav.act("confirm")
                    self.assertEqual(choices, ["a+b"])
                else:
                    self.assertEqual(choices, ["a"])
                self.assertIsNone(nav.overlay)
