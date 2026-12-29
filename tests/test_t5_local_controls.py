"""Two local T5DR players, using only documented ini text and an inert reader."""
import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from openrecomp import t5_controls_ini as ini
from openrecomp.adapters.base import Adapter
from openrecomp.adapters.t5_controls import Controls
from test_controls_adapter import Device, Ref, Slot, Poller, Capture, PortMap


class LocalIni(unittest.TestCase):
    def test_every_choice_round_trips_from_the_runtime_file(self):
        for mode in ini.MODES:
            with self.subTest(mode=mode):
                text = ini.Document().setup(mode)
                self.assertEqual(ini.Document(text).mode(), mode)

    def test_missing_file_and_shipped_file_are_one_player_but_unusual_routes_are_custom(self):
        self.assertEqual(ini.Document().mode(), "one")
        self.assertEqual(ini.Document("[general]\nkeyboard = 1\nkeyboard2 = 2\n[keys2]\n; empty\n").mode(), "one")
        self.assertEqual(ini.Document("[port1]\ndevice = xinput:3\n").mode(), "custom")
        self.assertEqual(ini.Document("[general]\nkeyboard = invalid\n").mode(), "custom")

    def test_two_keyboard_defaults_have_no_shared_keys_including_menu_and_shoulders(self):
        document = ini.Document(ini.Document().setup("two_keyboards"))
        keys = [{source for _i, target, value in document.entries(section) if target != "preset"
                 for source in value.split()} for section in ("keys1", "keys2")]
        self.assertFalse(keys[0] & keys[1])
        self.assertIn("ENTER", keys[0])
        self.assertIn("NUMADD", keys[1])
        self.assertEqual(document.get("keys1", "1"), "U")
        self.assertEqual(document.get("keys2", "4"), "NUM2")

    def test_existing_bindings_comments_and_unrelated_options_are_kept(self):
        original = "; hello\r\n[general]\r\nlog = 2\r\n[keys1]\r\n1 = F6 ; my key\r\n[keys2]\r\n2 = F7\r\n[unknown]\r\nkeep = yes\r\n"
        text = ini.Document(original).setup("two_keyboards")
        self.assertIn("1 = F6 ; my key", text)
        self.assertIn("2 = F7", text)
        self.assertIn("log = 2\r\n", text)
        self.assertIn("[unknown]\r\nkeep = yes", text)
        self.assertIn("; hello", text)

    def test_explicit_overlap_is_refused_without_changing_document(self):
        document = ini.Document("[keys1]\n1 = F6\n[keys2]\n2 = F6\n")
        before = list(document.lines)
        with self.assertRaisesRegex(RuntimeError, "keyboard_overlap"):
            document.setup("two_keyboards")
        self.assertEqual(document.lines, before)

    def test_generated_keys_do_not_clash_with_other_players_own_key(self):
        text = ini.Document("[keys1]\n1 = NUM4\n").setup("two_keyboards")
        self.assertNotEqual(ini.Document(text).get("keys2", "1"), "NUM4")
        self.assertTrue(ini.Document(text).get("keys2", "1"))
        self.assertEqual(ini.Document(text).get("keys1", "1"), "NUM4")

    def test_stock_classic_file_uses_the_documented_two_keyboard_keysets(self):
        document = ini.Document("[keys1]\npreset = classic\n[keys2]\n; empty by default\n")
        document.setup("two_keyboards")
        self.assertEqual(document.get("keys1", "preset"), "tekken")
        self.assertEqual(document.get("keys2", "preset"), "numpad")
        for player, section in enumerate(("keys1", "keys2")):
            for target, source in ini.KEYSETS[player].items():
                self.assertEqual(document.get(section, target), source)

    def test_classic_with_explicit_keys_keeps_its_preset_and_bindings(self):
        document = ini.Document("[keys1]\npreset = classic\n1 = F6\n")
        document.setup("two_keyboards")
        self.assertEqual(document.get("keys1", "preset"), "classic")
        self.assertEqual(document.get("keys1", "1"), "F6")
        self.assertEqual(document.get("keys1", "UP"), "UP")

    def test_existing_preset_keeps_its_effective_keys(self):
        document = ini.Document("[keys1]\npreset = numpad\n")
        text = document.setup("two_keyboards")
        self.assertEqual(ini.Document(text).get("keys1", "preset"), "numpad")
        self.assertEqual(ini.Document(text).get("keys1", "1"), "NUM4")
        self.assertNotEqual(ini.Document(text).get("keys2", "1"), "NUM4")

    def test_unknown_preset_is_refused_and_explicit_alias_overlap_is_detected(self):
        with self.assertRaisesRegex(RuntimeError, "unsupported"):
            ini.Document("[keys1]\npreset = future\n").setup("two_keyboards")
        with self.assertRaisesRegex(RuntimeError, "keyboard_overlap"):
            ini.Document("[keys1]\nSTART = RETURN\n[keys2]\nSTART = ENTER\n").setup("two_keyboards")

    def test_duplicate_sections_are_custom_and_second_section_is_ignored(self):
        document = ini.Document("[general]\nkeyboard = 1\n[general]\nkeyboard = 2\n")
        self.assertEqual(document.keyboard_port("keys1"), 0)
        self.assertEqual(document.mode(), "custom")

    def test_existing_overlapping_keyboard_routes_are_custom(self):
        text = "[general]\nkeyboard=1\nkeyboard2=2\n[port1]\ndevice=none\n[port2]\ndevice=none\n"
        self.assertEqual(ini.Document(text + "[keys1]\n1=U\n[keys2]\n1=U\n").mode(), "custom")
        self.assertEqual(ini.Document(text).mode(), "custom")

    def test_section_without_trailing_newline_can_receive_the_choice(self):
        document = ini.Document("[general]")
        self.assertEqual(ini.Document(document.setup("two_controllers")).mode(), "two_controllers")

    def test_virtual_key_aliases_conflict_with_the_same_named_physical_key(self):
        for virtual, named in (("VK_0D", "ENTER"), ("VK_41", "A"), ("VK_64", "NUM4"),
                               ("VK_70", "F1"), ("VK_BA", "SEMICOLON")):
            with self.subTest(virtual=virtual, named=named):
                document = ini.Document(f"[keys1]\nSTART={virtual}\n[keys2]\nSTART={named}\n")
                with self.assertRaisesRegex(RuntimeError, "keyboard_overlap"):
                    document.setup("two_keyboards")

    def test_generated_keys_move_around_explicit_virtual_key_aliases(self):
        document = ini.Document("[keys1]\n1 = VK_64\n")
        document.setup("two_keyboards")
        self.assertEqual(document.get("keys1", "1"), "VK_64")
        self.assertNotEqual(document.get("keys2", "1"), "NUM4")
        self.assertTrue(document.get("keys2", "1"))
        for name, value in (("A", "VK_41"), ("NUM4", "VK_064"), ("F24", "VK_87"),
                            ("SEMICOLON", "VK_ba"), ("RCTRL", "VK_A3"), ("PGDN", "VK_22")):
            self.assertEqual(ini.Document.source(value), name)

    def test_reversed_numeric_combo_keeps_its_own_binding(self):
        document = ini.Document("[keys1]\n2+1 = F6\n")
        document.setup("two_keyboards")
        self.assertEqual(document.get("keys1", "2+1"), "F6")
        self.assertEqual(document.get("keys1", "1+2"), "")
        self.assertEqual(document.target("2+SQUARE+1"), "1+2")

    def test_leaving_shared_keyboard_restores_the_previous_keysets(self):
        original = "[keys1]\npreset = classic\n[keys2]\n; own comment\n"
        document = ini.Document(ini.Document(original).setup("two_keyboards"))
        document.setup("two_controllers")
        self.assertEqual(list(document.entries("keys1")), [(1, "preset", "classic")])
        self.assertEqual(list(document.entries("keys2")), [])


class Editor:
    @classmethod
    def load(cls, path):
        self = cls()
        self.path = path
        self.calls = []
        self.document = ini.Document(Path(path).read_bytes().decode("latin-1") if Path(path).exists() else "")
        return self

    def controls(self):
        return self

    def sources(self, ref, target):
        return self.document.get(ref.kind, target).split()

    def table(self, ref):
        return SimpleNamespace(mask_of=lambda source: 0)

    def bind(self, ref, scope, target, sources):
        self.calls.append((ref.kind, target, sources))

    def save(self):
        pass


class Subject(Controls, Adapter):
    def __init__(self, path):
        super().__init__({"id": "t5dr", "adapter": "t5dr", "short": "T5DR"})
        self.busy = False
        self.bus = SimpleNamespace(devices=[Device("keys1", "keys1", "Keyboard", 0, 0, 0, frozenset())], edges=[], paused=0)
        ce = SimpleNamespace(ControlsEditor=Editor, DeviceRef=Ref, SCOPE_PORT="port", SCOPE_KIND="kind",
                             SLOTS=[Slot("1", 1), Slot("2", 2)], mask_text=str,
                             controls_path=lambda *_a: path)
        self._controls_modules = (ce, SimpleNamespace(DevicePoller=Poller, Capture=Capture),
                                 SimpleNamespace(PortMap=PortMap), SimpleNamespace(default_sources=lambda: [self.bus]))
        self.s = SimpleNamespace(out_dir=os.path.dirname(path), env_overrides=lambda: {})

    def running(self):
        return self.busy


class LocalAdapter(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(dir=os.getcwd())
        self.addCleanup(self.folder.cleanup)
        self.path = os.path.join(self.folder.name, "controls.ini")
        self.adapter = Subject(self.path)

    def test_online_hint_stops_claiming_last_pressed_after_explicit_player_choice(self):
        self.assertEqual(self.adapter.controls_local_setup()["online_hint"], "")
        self.adapter.controls_set_online_player(0)
        self.assertEqual(self.adapter.controls_local_setup()["online_hint"], "@controls.local.online_t5")

    def test_choice_writes_once_and_existing_file_is_detected_on_reopen(self):
        from openrecomp import controls_file
        with mock.patch.object(controls_file, "atomic_write", wraps=controls_file.atomic_write) as save:
            self.assertTrue(self.adapter.controls_set_local_setup("two_keyboards"))
        self.assertEqual(save.call_count, 1)
        self.assertEqual(Subject(self.path).controls_local_setup()["mode"], "two_keyboards")

    def test_both_keyboard_rows_are_bindable_and_capture_the_same_physical_reader(self):
        self.adapter.controls_set_local_setup("two_keyboards")
        rows = {row["id"]: row for row in self.adapter.controls()}
        self.assertEqual([(rows[key]["kind"], rows[key]["port"]) for key in ("keys1", "keys2")],
                         [("keys1", 0), ("keys2", 1)])
        self.assertEqual(rows["keys1"]["slots"][0]["value"], "U")
        self.assertEqual(rows["keys2"]["slots"][0]["value"], "NUM4")
        self.adapter.begin_binding("keys2", "1")
        self.adapter.bus.edges = [SimpleNamespace(key="keys1", source="F6", at=123)]
        capture = self.adapter._controls_session["capture"]
        capture.result = ("ok", "F6")
        self.adapter.poll_binding()
        self.assertEqual(capture.edges[0].key, "keys2")
        self.assertEqual(capture.edges[0].at, 123)
        self.adapter.accept_binding()
        self.assertEqual(self.adapter._controls_session["editor"].calls, [("keys2", "1", ["F6"])])

    def test_disabled_second_keyboard_can_be_bound_before_enabling(self):
        self.adapter.controls_set_local_setup("one")
        rows = {row["id"]: row for row in self.adapter.controls()}
        self.assertEqual(rows["keys2"]["port"], -1)
        self.assertFalse(rows["keys2"]["disabled"])
        self.adapter.begin_binding("keys2", "1")
        self.assertEqual(self.adapter._controls_session["pending"]["dev"].kind, "keys2")

    def test_choice_is_refused_while_game_runs(self):
        self.adapter.busy = True
        with self.assertRaisesRegex(RuntimeError, "controls.running"):
            self.adapter.controls_set_local_setup("two_keyboards")
        self.assertFalse(os.path.exists(self.path))

    def test_conflict_leaves_file_unchanged(self):
        Path(self.path).write_text("[keys1]\n1 = F6\n[keys2]\n2 = F6\n")
        before = Path(self.path).read_bytes()
        with self.assertRaisesRegex(RuntimeError, "keyboard_overlap"):
            self.adapter.controls_set_local_setup("two_keyboards", confirmed=True)
        self.assertEqual(Path(self.path).read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
