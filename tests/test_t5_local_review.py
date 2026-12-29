"""Review regressions for the shared local-player controls file."""
import builtins
import itertools
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from openrecomp import t5_controls_ini as ini
from test_t5_local_controls import Subject

DIRECTIONS = (("UP", "DOWN", "LEFT", "RIGHT"), ("W", "S", "A", "D"),
              ("I", "K", "J", "L"), ("T", "G", "F", "H"), ("NUM8", "NUM5", "NUM4", "NUM6"))
ATTACKS = (("U", "I", "J", "K"), ("G", "H", "B", "N"), ("J", "K", "N", "M"),
           ("NUM4", "NUM5", "NUM1", "NUM2"), ("T", "Y", "G", "H"), ("E", "R", "D", "F"),
           ("Q", "W", "A", "S"))


class SharedRouting(unittest.TestCase):
    def test_canonical_routes_keep_local_player_two_and_keyboard_one(self):
        expected = {
            "one": (1, 0, "auto", "auto", "1"),
            "two_controllers": (1, 0, "auto", "auto", "2"),
            "keyboard_controller": (1, 0, "none", "auto", "2"),
            "controller_keyboard": (2, 0, "auto", "none", "2"),
            "two_keyboards": (1, 2, "none", "none", "2"),
        }
        for mode, values in expected.items():
            with self.subTest(mode=mode):
                document = ini.Document(ini.Document().setup(mode))
                actual = (document.keyboard_port("keys1") + 1, document.keyboard_port("keys2") + 1,
                          document.get("port1", "device"), document.get("port2", "device"),
                          document.get("general", "min_ports"))
                self.assertEqual(actual, values)
                self.assertEqual(document.mode(), mode)

    def test_reads_both_old_openrecomp_and_shared_editor_spellings(self):
        for text, mode in (
            ("[general]\nkeyboard=1\nkeyboard2=0\n[port2]\ndevice=none\n", "one"),
            ("[general]\nkeyboard=0\nkeyboard2=0\n", "two_controllers"),
            ("[general]\nkeyboard=1\nkeyboard2=0\nmin_ports=2\n", "two_controllers"),
        ):
            with self.subTest(text=text):
                self.assertEqual(ini.Document(text).mode(), mode)

    def test_selecting_a_legacy_choice_writes_the_shared_editor_schema(self):
        for original, mode, minimum in (
            ("[general]\nkeyboard=1\nkeyboard2=0\n[port2]\ndevice=none\n", "one", "1"),
            ("[general]\nkeyboard=0\nkeyboard2=0\n", "two_controllers", "2"),
        ):
            with self.subTest(mode=mode):
                self.assertEqual(ini.Document(original).mode(), mode)
                for first in (mode, "keyboard_controller"):
                    text = ini.Document(original).setup(first)
                    current = ini.Document(ini.Document(text).setup(mode))
                    self.assertEqual(current.keyboard_port("keys1"), 0)
                    self.assertEqual(current.keyboard_port("keys2"), -1)
                    self.assertEqual(current.get("port2", "device", "auto"), "auto")
                    self.assertEqual(current.get("general", "min_ports"), minimum)

    def test_provider_switches_are_never_added_or_overwritten(self):
        original = "[general]\nxinput = 0 ; avoid duplicate pads\ndinput=0\nhid=1\n"
        for mode in ini.MODES:
            with self.subTest(mode=mode):
                text = ini.Document(original).setup(mode)
                self.assertIn("xinput = 0 ; avoid duplicate pads\n", text)
                self.assertIn("dinput=0\n", text)
                self.assertIn("hid=1\n", text)
                blank = ini.Document(ini.Document().setup(mode))
                self.assertFalse(any(blank.get("general", key) for key in ("xinput", "dinput", "hid")))

    def test_every_setup_walk_restores_default_and_rich_custom_bytes_after_reopen(self):
        originals = (
            "; stock\r\n[general]\r\nkeyboard = 1\r\nkeyboard2 = 2\r\n[keys1]\r\npreset = classic\r\n[keys2]\r\n; empty\r\n",
            "; own controls\r\n[general]\r\nkeyboard=0\r\nkeyboard2=0\r\nxinput=0\r\n"
            "[port1]\r\ndevice = dinput:Hori ; fixed stick\r\nsocd=last\r\n[port2]\r\ndevice=xinput:1\r\n"
            "[keys1]\r\npreset=classic\r\n1=F6 ; own punch\r\n[keys2]\r\npreset=numpad\r\nUP=T\r\nDOWN=G\r\nLEFT=F\r\nRIGHT=H\r\n",
        )
        for original in originals:
            restore = ini.Document(original).mode()
            for order in itertools.permutations(ini.MODES, 3):
                with self.subTest(restore=restore, order=order):
                    text = original
                    for mode in order:
                        try:
                            text = ini.Document(text).setup(mode)
                        except RuntimeError as error:
                            self.assertIn("keyboard_overlap", str(error))
                    self.assertEqual(ini.Document(text).setup(restore).encode(), original.encode())

    def test_a_key_changed_after_generation_survives_leaving_shared_keyboard(self):
        original = "[keys1]\npreset=classic\n[keys2]\n"
        text = ini.Document(original).setup("two_keyboards")
        text = text.replace("1 = U\n", "1 = F6\n")
        restored = ini.Document(ini.Document(text).setup("one"))
        self.assertEqual(restored.get("keys1", "preset"), "classic")
        self.assertEqual(restored.get("keys1", "1"), "F6")
        self.assertFalse(restored.has_keys("keys2"))

    def test_utf8_bom_and_legacy_comment_bytes_survive_a_setup_walk(self):
        original = b"\xef\xbb\xbf; caf\xe9\r\n[general]\r\nkeyboard=1\r\nkeyboard2=0\r\n"
        text = original.decode("latin-1")
        for mode in ("two_keyboards", "two_controllers", "keyboard_controller", "one"):
            text = ini.Document(text).setup(mode)
        self.assertEqual(text.encode("latin-1"), original)

    def test_generated_directions_and_attacks_are_whole_free_blocks(self):
        # Classic player one's arrows and a single rebind must never produce B/C/E/F directions.
        for section, text in (("keys2", "[keys1]\npreset=classic\n1=F6\n"),
                              ("keys1", "[keys1]\n[keys2]\npreset=numpad\n1=F6\n")):
            with self.subTest(section=section):
                document = ini.Document(ini.Document(text).setup("two_keyboards"))
                keys = document._own_keys(section)
                self.assertIn(tuple(keys[target][0] for target in ("UP", "DOWN", "LEFT", "RIGHT")), DIRECTIONS)
                self.assertIn(tuple(keys[target][0] for target in ("1", "2", "3", "4")), ATTACKS)
                sets = [{key for values in document._own_keys(kind).values() for key in values} for kind in ("keys1", "keys2")]
                self.assertFalse(sets[0] & sets[1])

    def test_partial_second_player_keeps_own_keys_and_gets_complete_blocks(self):
        text = "[keys1]\n[keys2]\n1=NUM4\nUP=T\n"
        document = ini.Document(ini.Document(text).setup("two_keyboards"))
        self.assertEqual(document.get("keys2", "1"), "NUM4")
        self.assertEqual(document.get("keys2", "UP"), "T")
        for target in ("UP", "DOWN", "LEFT", "RIGHT", "1", "2", "3", "4", "START", "SELECT"):
            self.assertTrue(document._own_keys("keys2").get(target), target)
        self.assertIn(tuple(document._own_keys("keys2")[target][0] for target in ("UP", "DOWN", "LEFT", "RIGHT")), DIRECTIONS)
        sets = [{key for values in document._own_keys(kind).values() for key in values} for kind in ("keys1", "keys2")]
        self.assertFalse(sets[0] & sets[1])

    def test_incompatible_partial_directions_are_refused_but_complete_custom_directions_stay(self):
        original = "[keys1]\n[keys2]\nUP=Q\n"
        document = ini.Document(original)
        with self.assertRaisesRegex(RuntimeError, "keyboard_overlap"):
            document.setup("two_keyboards")
        self.assertEqual(document.render(), original)
        complete = original + "DOWN=E\nLEFT=R\nRIGHT=Y\n"
        current = ini.Document(ini.Document(complete).setup("two_keyboards"))
        self.assertEqual([current._own_keys("keys2")[key] for key in ("UP", "DOWN", "LEFT", "RIGHT")],
                         [["Q"], ["E"], ["R"], ["Y"]])

    def test_all_keysets_and_single_rebinds_can_generate_without_forbidden_keys(self):
        forbidden = {"ESC", "F2", "F3", "F10", "F11", *("F%d" % n for n in range(13, 25))}
        for plan in (ini.CLASSIC_KEYS, *ini.KEYSETS):
            for own in ("keys1", "keys2"):
                for target in ("UP", "1", "START"):
                    text = "[keys1]\n" if own == "keys2" else ""
                    text += f"[{own}]\n" + "".join(f"{key}={value}\n" for key, value in plan.items())
                    text += f"{target}=F6\n"
                    document = ini.Document(ini.Document(text).setup("two_keyboards"))
                    other = "keys1" if own == "keys2" else "keys2"
                    generated = document._own_keys(other)
                    directions = tuple(generated[key][0] for key in ("UP", "DOWN", "LEFT", "RIGHT"))
                    self.assertIn(directions, DIRECTIONS)
                    self.assertFalse(forbidden & {key for values in generated.values() for key in values})


class AdapterSafety(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / "controls.ini"
        self.adapter = Subject(str(self.path))

    def test_custom_requires_one_confirmation_and_one_backup_then_restores_exactly(self):
        original = b"; own stick\r\n[general]\r\nkeyboard=0\r\n[port1]\r\ndevice=dinput:Hori\r\n"
        self.path.write_bytes(original)
        self.assertTrue(self.adapter.controls_local_setup()["confirm_custom"])
        with self.assertRaisesRegex(RuntimeError, "replace_custom"):
            self.adapter.controls_set_local_setup("one")
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(self.path.with_suffix(".ini.bak").exists())
        self.adapter.controls_set_local_setup("two_controllers", confirmed=True)
        self.assertEqual(self.path.with_suffix(".ini.bak").read_bytes(), original)
        self.assertTrue(self.adapter.controls_local_setup()["custom_available"])
        self.adapter.controls_set_local_setup("custom")
        self.assertEqual(self.path.read_bytes(), original)
        self.assertFalse(self.adapter.controls_local_setup()["confirm_custom"])
        self.adapter.controls_set_local_setup("one")
        self.assertEqual(self.path.with_suffix(".ini.bak").read_bytes(), original)

    def test_all_setups_clear_online_port_and_one_automatic_has_no_hint(self):
        for mode in (*ini.MODES, "custom"):
            with self.subTest(mode=mode):
                self.adapter.controls_set_online_player(1)
                self.adapter.controls_set_local_setup(mode, confirmed=True)
                self.assertEqual(self.adapter.controls_online_env(), {})
                self.assertIsNone(self.adapter.controls_online_selection())
        self.adapter.controls_set_local_setup("one", confirmed=True)
        self.assertEqual(self.adapter.controls_local_setup()["online_hint"], "")

    def test_many_views_reuse_one_document_and_refresh_after_file_stat_changes(self):
        self.path.write_text("[general]\nkeyboard=1\nkeyboard2=0\n", encoding="ascii")
        self.adapter.controls_local_setup()
        with mock.patch("builtins.open", wraps=builtins.open) as opened:
            for _ in range(50):
                self.adapter.controls_local_setup()
                self.adapter.controls()
            self.assertEqual(opened.call_count, 0)
        self.path.write_text("[general]\nkeyboard=1\nkeyboard2=0\nmin_ports=2\n", encoding="ascii")
        self.assertEqual(self.adapter.controls_local_setup()["mode"], "two_controllers")

    def test_locked_file_keeps_last_good_state(self):
        self.adapter.controls_set_local_setup("two_keyboards")
        old = self.adapter.controls_local_setup()
        with mock.patch("openrecomp.adapters.t5_controls.os.stat", side_effect=PermissionError("held")):
            self.assertEqual(self.adapter.controls_local_setup(), old)
            self.adapter.controls()
        self.path.write_text("[general]\nkeyboard=0\n", encoding="ascii")
        with mock.patch("builtins.open", side_effect=PermissionError("held")):
            self.assertEqual(self.adapter.controls_local_setup(), old)

    def test_unused_second_keyboard_is_marked_without_blocking_binding(self):
        self.adapter.controls_set_local_setup("one")
        row = next(row for row in self.adapter.controls() if row["id"] == "keys2")
        self.assertTrue(row["unused"])
        self.assertFalse(row["active"])
        self.assertFalse(row["disabled"])
        self.adapter.begin_binding("keys2", "1")

    def test_reset_overlap_can_be_fixed_without_changing_the_other_player(self):
        self.adapter.controls_set_local_setup("two_keyboards")
        text = self.path.read_text()
        doc = ini.Document(text)
        keep = doc._own_keys("keys1")
        doc.set("keys2", "1", "U")
        # Simulate the installed editor resetting/rebinding a keyboard player.
        marker = text.splitlines(keepends=True)[0]
        self.path.write_text(marker + doc.render())
        self.assertTrue(self.adapter.controls_local_setup()["keyboard_overlap"])
        self.adapter.controls_fix_keyboard_overlap()
        self.assertFalse(self.adapter.controls_local_setup()["keyboard_overlap"])
        self.assertEqual(ini.Document(self.path.read_text())._own_keys("keys1"), keep)

    def test_overlap_fix_is_refused_while_the_game_runs(self):
        self.adapter.controls_set_local_setup("two_keyboards")
        before = self.path.read_bytes()
        self.adapter.busy = True
        with self.assertRaisesRegex(RuntimeError, "controls.running"):
            self.adapter.controls_fix_keyboard_overlap()
        self.assertEqual(self.path.read_bytes(), before)


class OtherLauncherReader(unittest.TestCase):
    def test_every_setup_is_recognized_by_both_launchers(self):
        source = os.environ.get("OPENRECOMP_T5_CONTROLS_SOURCE")
        if not source:
            self.skipTest("set OPENRECOMP_T5_CONTROLS_SOURCE to opt in to the external T5DR source check")
        other = Path(source)
        if not (other / "launcher/controls_edit.py").exists():
            self.skipTest("the selected T5DR source has no launcher/controls_edit.py")
        script = """
import json, pathlib, sys, tempfile
root = pathlib.Path(sys.argv[1])
sys.path[:0] = [str(root / 'launcher'), str(root / 'lobby')]
import controls_edit
modes = json.loads(sys.stdin.read())
out, written = {}, {}
choices = {'one': ('one', 0), 'two_controllers': ('controllers', 0),
           'keyboard_controller': ('mixed', 0), 'controller_keyboard': ('mixed', 1),
           'two_keyboards': ('keyboard', 0)}
for mode, text in modes.items():
    out[mode] = controls_edit.ControlsEditor(text).detect_players()
    editor = controls_edit.ControlsEditor()
    editor.apply_players(*choices[mode])
    written[mode] = editor.doc.render()
print(json.dumps(dict(read=out, write=written)))
"""
        texts = {mode: ini.Document().setup(mode) for mode in ini.MODES}
        result = subprocess.run([sys.executable, "-c", script, str(other)], input=json.dumps(texts),
                                text=True, capture_output=True, timeout=20, check=True)
        expected = {"one": ["one", 0], "keyboard_controller": ["mixed", 0],
                    "controller_keyboard": ["mixed", 1], "two_keyboards": ["keyboard", 0],
                    "two_controllers": ["controllers", 0]}
        exchanged = json.loads(result.stdout)
        self.assertEqual(exchanged["read"], expected)
        for mode, text in exchanged["write"].items():
            self.assertEqual(ini.Document(text).mode(), mode)
        for mode, text in texts.items():
            self.assertEqual(ini.Document(text).mode(), mode)


if __name__ == "__main__":
    unittest.main()
