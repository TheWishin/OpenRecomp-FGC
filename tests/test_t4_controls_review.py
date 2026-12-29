"""Regressions from the independent review of reversible local-player layouts."""
import unittest

from openrecomp import t4_controls_ini as ini


class LocalReview(unittest.TestCase):
    def test_keyboard_edits_follow_the_original_second_player_after_swapping_back(self):
        model = ini.Controls().parse("[player1]\ndevice = xinput\n[player2]\ndevice = keyboard\n"
                                     "[player2.keys]\n1 = NUM4\n")
        model.set_local_setup("keyboard_controller")
        model.bind(0, "keys", "1", ["F6"])
        model = ini.Controls().parse(model.text())
        model.set_local_setup("controller_keyboard")
        self.assertEqual(model.sources(1, "keys", "1"), ["F6"])
        model = ini.Controls().parse(model.text())
        model.set_local_setup("keyboard_controller")
        self.assertEqual(model.sources(0, "keys", "1"), ["F6"])

    def test_two_keyboards_keeps_explicit_stick_click_keys_in_a_partial_layout(self):
        model = ini.Controls().parse("[player2.keys]\nL3 = F6\nR3 = F7\n")
        model.set_local_setup("two_keyboards")
        model = ini.Controls().parse(model.text())
        self.assertEqual(model.sources(1, "keys", "L3"), ["F6"])
        self.assertEqual(model.sources(1, "keys", "R3"), ["F7"])
        used = [{key for sources in model.effective(player, "keys").values() for key in sources}
                for player in range(2)]
        self.assertFalse(used[0] & used[1])

    def test_switching_modes_keeps_comments_and_unknown_fields_edited_after_selection(self):
        source = ("; source note\n[player1]\ndevice = keyboard+xinput:1\n[player2]\ndevice = xinput:0\n"
                  "[player1.keys]\n1 = G ; original comment\n[future]\nvalue = before\n")
        model = ini.Controls().parse(source)
        model.set_local_setup("keyboard_controller")
        lines = model.text().splitlines(keepends=True)
        metadata = "".join(line for line in lines if line.startswith(ini.HISTORY_PREFIX))
        document = "".join(line for line in lines if not line.startswith(ini.HISTORY_PREFIX))
        edited = (document.replace("; source note", "; revised note")
                  .replace("; original comment", "; revised binding comment")
                  .replace("value = before", "value = after")
                  .replace("[player1.keys]\n", "[player1.keys]\nfuture_axis = kept\n"))
        edited += "[future.more]\nsetting = retained\n" + metadata
        model = ini.Controls().parse(edited)
        for mode in ("controller_keyboard", "two_controllers", "custom"):
            model.set_local_setup(mode)
            model = ini.Controls().parse(model.text())
            for note in ("; revised note", "; revised binding comment", "future_axis = kept",
                         "value = after", "[future.more]\nsetting = retained"):
                self.assertIn(note, model.text())
        self.assertEqual(model.players[0].pad, 1)
        self.assertEqual(model.players[1].pad, 0)
        self.assertEqual(model.sources(0, "keys", "1"), ["G"])


if __name__ == "__main__":
    unittest.main()
