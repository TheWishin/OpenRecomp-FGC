"""Player edits survive restoring a T5DR local-player setup."""
import unittest

from openrecomp.t5_controls_ini import Document, generate_keys


class LocalSetupHistory(unittest.TestCase):
    def test_repair_plan_replaces_aliased_keyboard_targets(self):
        for alias, target, source in (("LP", "1", "U"), ("2+1", "1+2", "O")):
            with self.subTest(alias=alias):
                saved = Document().setup("two_keyboards")
                document = Document(saved.replace("[general]\n", f"{alias}={source}\n[general]\n"))
                other = document._own_keys("keys1")
                blocked = {key for values in other.values() for key in values}
                self.assertTrue(blocked.intersection(key for values in document._own_keys("keys2").values()
                                                     for key in values))
                plan = generate_keys(blocked)
                for action, key in plan.items():
                    document.set("keys2", action, key)
                own = document._own_keys("keys2")
                self.assertEqual(own[target], [plan[target]])
                self.assertFalse(blocked.intersection(key for values in own.values() for key in values))
                self.assertEqual(document._own_keys("keys1"), other)

    def test_restoring_previous_setup_keeps_unrelated_hand_edits(self):
        original = ("[general]\nkeyboard=1\nkeyboard2=0\nmin_ports=2\nxinput=1\nlog=1\n"
                    "[port1]\ndevice=auto\n[port2]\ndevice=auto\n")
        saved = Document(original).setup("keyboard_controller")
        edited = saved.replace("xinput=1", "xinput=0 ; my reader").replace("log=1\n", "")
        edited += "; player note\n[future]\noption = keep\n"
        restored = Document(edited).setup("two_controllers")
        self.assertEqual(Document(restored).get("general", "xinput"), "0")
        self.assertEqual(Document(restored).get("general", "log"), "")
        self.assertIn("xinput=0 ; my reader\n", restored)
        self.assertIn("; player note\n[future]\noption = keep\n", restored)
        self.assertEqual(Document(restored).mode(), "two_controllers")

    def test_custom_restoration_keeps_comment_edits_on_existing_bindings(self):
        original = "[keys1]\n1 = F6 ; old note\n"
        saved = Document(original).setup("keyboard_controller")
        edited = saved.replace("F6 ; old note", "F6 ; new note")
        restored = Document(edited).setup("custom")
        self.assertIn("1 = F6 ; new note\n", restored)
        self.assertNotIn("old note", restored)

    def test_removing_generated_keys_keeps_added_comments_and_options(self):
        saved = Document().setup("two_keyboards")
        edited = saved.replace("[keys2]\n", "[keys2]\n; my keyboard note\nmacros = off\n")
        restored = Document(edited).setup("custom")
        self.assertIn("[keys2]\n; my keyboard note\nmacros = off\n", restored)
        self.assertEqual(Document(restored).get("keys2", "1"), "")

    def test_explicit_hand_edited_route_survives_custom_restoration(self):
        saved = Document("[port1]\ndevice = auto\n").setup("keyboard_controller")
        edited = saved.replace("device = none", "device = hid:3 ; chosen by hand")
        restored = Document(edited).setup("custom")
        self.assertEqual(Document(restored).get("port1", "device"), "hid:3")
        self.assertIn("; chosen by hand", restored)

    def test_restoration_keeps_a_comment_added_to_a_generated_heading(self):
        saved = Document().setup("keyboard_controller")
        edited = saved.replace("[port1]\n", "[port1] ; my device note\n")
        restored = Document(edited).setup("custom")
        self.assertIn("[port1] ; my device note\n", restored)
        self.assertEqual(Document(restored).get("port1", "device"), "")


if __name__ == "__main__":
    unittest.main()
