"""Online input selects either local player's routed devices without changing offline bindings."""
import unittest

from openrecomp.adapters.base import Adapter


class OnlineLocalPlayer(unittest.TestCase):
    def test_optional_setup_and_repair_actions_are_declared_on_the_screen_interface(self):
        adapter = Adapter(dict(id="generic", adapter="generic"))
        with self.assertRaisesRegex(RuntimeError, "controls.unsupported"):
            adapter.controls_set_local_setup("one", confirmed=True)
        with self.assertRaisesRegex(RuntimeError, "controls.unsupported"):
            adapter.controls_fix_keyboard_overlap()

    def test_choice_is_per_game_and_survives_a_new_adapter(self):
        config = {}
        t4 = Adapter(dict(id="t4", adapter="t4"), config)
        t5 = Adapter(dict(id="t5dr", adapter="t5dr"), config)
        self.assertEqual(t4.controls_online_env(), {})
        self.assertEqual(t5.controls_online_env(), {})
        t4.controls_set_online_player(1)
        self.assertEqual(t4.controls_online_env(), {})
        self.assertEqual(t5.controls_online_env(), {})
        t5.controls_set_online_player(1)
        self.assertEqual(t5.controls_online_env(), {"T5_NET_PADPORT": "2"})
        reopened = Adapter(dict(id="t5dr", adapter="t5dr"), config)
        self.assertEqual(reopened.controls_online_player(), 1)
        reopened.controls_set_online_player(0)
        self.assertEqual(reopened.controls_online_env(), {"T5_NET_PADPORT": "1"})
        self.assertEqual(t5.controls_online_player(), 0)
        reopened.controls_set_online_player(None)
        self.assertIsNone(reopened.controls_online_selection())
        self.assertEqual(reopened.controls_online_env(), {})
        self.assertEqual(t5.controls_online_env(), {})

    def test_tekken4_discards_earlier_test_versions_saved_choice(self):
        config = dict(controls_online_player={"t4": 1, "t5dr": 1})
        adapter = Adapter(dict(id="t4", adapter="t4"), config)
        self.assertTrue(adapter.config_dirty)
        self.assertNotIn("t4", config["controls_online_player"])
        self.assertEqual(config["controls_online_player"]["t5dr"], 1)
        self.assertIsNone(adapter.controls_online_selection())
        self.assertEqual(adapter.controls_online_env(), {})

    def test_invalid_or_running_edits_leave_the_choice_alone(self):
        adapter = Adapter(dict(id="t5dr", adapter="t5dr"))
        adapter.controls_set_online_player(1)
        for player in (-1, 2, "1", True):
            with self.subTest(player=player), self.assertRaises(RuntimeError):
                adapter.controls_set_online_player(player)
            self.assertEqual(adapter.controls_online_player(), 1)
        adapter.running = lambda: True
        with self.assertRaisesRegex(RuntimeError, "controls.running"):
            adapter.controls_set_online_player(0)
        self.assertEqual(adapter.controls_online_player(), 1)

    def test_invalid_saved_settings_preserve_runtime_input_rule(self):
        for saved in (None, "bad", [], {"t5dr": True}, {"t5dr": -1}, {"t5dr": 7}):
            with self.subTest(saved=saved):
                adapter = Adapter(dict(id="t5dr", adapter="t5dr"), dict(controls_online_player=saved))
                self.assertEqual(adapter.controls_online_player(), 0)
                self.assertEqual(adapter.controls_online_env(), {})


if __name__ == "__main__":
    unittest.main()
