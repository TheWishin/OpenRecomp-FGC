"""Damaged optional setup notes cannot prevent editing the actual controls."""
import base64
import copy
import json
import unittest

from openrecomp import t4_controls_ini as t4, t5_controls_ini as t5


class SetupNotes(unittest.TestCase):
    def test_t5_ignores_invalid_history_and_keeps_actual_bindings(self):
        for value in ([], None, "notes", 1,
                      dict(original="", applied="", mode="unknown")):
            with self.subTest(value=value):
                marker = base64.b64encode(json.dumps(value).encode()).decode()
                actual = "[keys1]\n1 = F6 ; keep this key\n"
                document = t5.Document("; openrecomp-local-players " + marker + "\n" + actual)
                self.assertIsNone(document.history)
                self.assertIn(actual, document.setup("keyboard_controller"))
                self.assertEqual(document.get("keys1", "1"), "F6")

    def test_t4_ignores_invalid_history_and_keeps_actual_bindings(self):
        model = t4.Controls().parse("[player1.keys]\n1 = F6 ; keep this key\n")
        model.set_local_setup("keyboard_controller")
        valid = model._history
        invalid = [dict(text="", expected=[]), dict(valid, expected=[{}, {}]),
                   dict(valid, mode="unknown"), dict(valid, keyboard=9),
                   dict(valid, rendered=[]), dict(valid, edits={"9:keys:1": ["F6"]})]
        damaged = copy.deepcopy(valid)
        damaged["expected"][0]["maps"]["keys"]["1"] = 1
        invalid.append(damaged)
        damaged = copy.deepcopy(valid)
        damaged["expected"][0].pop("pad")
        invalid.append(damaged)
        for value in invalid:
            with self.subTest(value=value):
                actual = "[player1.keys]\n1 = F6 ; keep this key\n"
                model = t4.Controls().parse(actual + t4.HISTORY_PREFIX + json.dumps(value) + "\n")
                self.assertIsNone(model._history)
                model.set_local_setup("keyboard_controller")
                self.assertEqual(model.sources(0, "keys", "1"), ["F6"])
                self.assertIn("; keep this key", model.text())


if __name__ == "__main__":
    unittest.main()
