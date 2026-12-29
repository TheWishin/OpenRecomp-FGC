"""Local player routing and two editable keyboard layouts, using only temporary controls files."""
import unittest
from unittest.mock import patch

from openrecomp import t4_controls_ini as ini
from test_t4_controls import T4Editable
import tempfile
import os
from pathlib import Path


class LocalModel(unittest.TestCase):
    def test_one_and_two_controllers_keep_the_shipped_keyboard_and_second_pad(self):
        for mode in ("one", "two_controllers"):
            model = ini.Controls()
            model.set_local_setup(mode)
            self.assertTrue(model.players[0].keyboard)
            self.assertEqual(model.resolve({0, 1}), {0: 0, 1: 1})

    def test_setup_walk_restores_exact_text_including_comments_pins_and_both_key_sets(self):
        sources = ("; own defaults\r\n[player1]\r\ndevice = auto ; keyboard and first pad\r\n[player2]\r\ndevice = auto\r\n",
                   "; own setup\n[player1]\ndevice = keyboard+xinput:1 ; my pad\n[player1.keys]\n1 = U ; punch\n"
                   "[player2]\ndevice = xinput:0\n[player2.keys]\n1 = NUM4\n[player2.pad]\n3 = RB\n[future]\noption = kept\n")
        for source in sources:
            model = ini.Controls().parse(source)
            start = model.local_setup()
            for mode in (*ini.LOCAL_MODES, start):
                model.set_local_setup(mode)
                model = ini.Controls().parse(model.text())  # close/reopen after every choice
            self.assertEqual(model.text(), source)

    def test_swapping_the_keyboard_moves_its_effective_keys_and_returns_them(self):
        for source in ("", "[player1.keys]\n1 = G\nUP = UP\nLEFT = LEFT\nDOWN = DOWN\nRIGHT = RIGHT\n"):
            model = ini.Controls().parse(source)
            effective = model.effective(0, "keys")
            model.set_local_setup("keyboard_controller")
            model.set_local_setup("controller_keyboard")
            self.assertEqual(model.effective(1, "keys"), effective)
            model = ini.Controls().parse(model.text())
            model.set_local_setup("keyboard_controller")
            self.assertEqual(model.effective(0, "keys"), effective)
            model.set_local_setup("one")
            self.assertEqual(model.text(), source)

    def test_edited_generated_keys_are_kept_when_leaving_and_after_swapping_back(self):
        model = ini.Controls().parse("[player1.keys]\n1 = G\n")
        model.set_local_setup("controller_keyboard")
        model.bind(1, "keys", "1", ["B"])
        model = ini.Controls().parse(model.text())
        model.set_local_setup("one")
        self.assertEqual(model.sources(0, "keys", "1"), ["B"])

    def test_generated_player_uses_a_free_direction_and_attack_block(self):
        source = "[player1.keys]\nUP = UP\nDOWN = DOWN\nLEFT = LEFT\nRIGHT = RIGHT\n1 = A\n2 = S\n3 = Z\n4 = X\n"
        model = ini.Controls().parse(source)
        own = model.effective(0, "keys")
        model.set_local_setup("two_keyboards")
        self.assertEqual(model.effective(0, "keys"), own)
        directions = tuple(model.sources(1, "keys", slot)[0] for slot in ("UP", "DOWN", "LEFT", "RIGHT"))
        self.assertIn(directions, ini.DIRECTION_BLOCKS)
        attacks = tuple(model.sources(1, "keys", slot)[0] for slot in ("1", "2", "3", "4"))
        self.assertIn(attacks, ini.ATTACK_BLOCKS)
        used = [{key for keys in model.effective(p, "keys").values() for key in keys} for p in range(2)]
        self.assertFalse(used[0] & used[1])

    def test_existing_second_players_keys_are_kept_and_missing_first_player_gets_blocks(self):
        source = "[player2.keys]\nUP = UP\nDOWN = DOWN\nLEFT = LEFT\nRIGHT = RIGHT\n1 = NUM4\n2 = NUM5\n3 = NUM1\n4 = NUM2\n"
        model = ini.Controls().parse(source)
        own = model.effective(1, "keys")
        model.set_local_setup("two_keyboards")
        for slot in ("UP", "DOWN", "LEFT", "RIGHT", "1", "2", "3", "4"):
            self.assertEqual(model.sources(1, "keys", slot), own[slot])
        directions = tuple(model.sources(0, "keys", slot)[0] for slot in ("UP", "DOWN", "LEFT", "RIGHT"))
        self.assertIn(directions, ini.DIRECTION_BLOCKS)
        used = [{key for keys in model.effective(p, "keys").values() for key in keys} for p in range(2)]
        self.assertFalse(used[0] & used[1])
        model.set_local_setup("one")
        self.assertEqual(model.text(), source)

    def test_partial_directions_must_complete_a_compatible_whole_block(self):
        model = ini.Controls().parse("[player2.keys]\nUP = Q\n")
        before = model.text()
        with self.assertRaisesRegex(RuntimeError, "keyboard_overlap"):
            model.set_local_setup("two_keyboards")
        self.assertEqual(model.text(), before)
        model = ini.Controls().parse("[player2.keys]\nUP = T\n")
        model.set_local_setup("two_keyboards")
        self.assertEqual(tuple(model.sources(1, "keys", slot)[0] for slot in ("UP", "DOWN", "LEFT", "RIGHT")),
                         ("T", "G", "F", "H"))
        model = ini.Controls().parse("[player2.keys]\nUP = Q\nDOWN = R\nLEFT = F\nRIGHT = V\n")
        model.set_local_setup("two_keyboards")
        self.assertEqual(tuple(model.sources(1, "keys", slot)[0] for slot in ("UP", "DOWN", "LEFT", "RIGHT")),
                         ("Q", "R", "F", "V"))

    def test_old_one_route_is_read_but_selecting_one_enables_the_second_controller(self):
        source = "; keep me\n[player1]\ndevice = auto\n[player2]\ndevice = none\n"
        model = ini.Controls().parse(source)
        self.assertEqual(model.local_setup(), "one")
        self.assertIsNone(model.players[1].pad)
        model.set_local_setup("one")
        again = ini.Controls().parse(model.text())
        self.assertEqual(again.resolve({0, 1}), {0: 0, 1: 1})
        self.assertIn("; keep me", model.text())

    def test_each_choice_round_trips_the_runtime_routing(self):
        for mode in ini.LOCAL_MODES:
            with self.subTest(mode=mode):
                model = ini.Controls()
                model.set_local_setup(mode)
                again = ini.Controls().parse(model.text())
                self.assertEqual(again.local_setup(), mode)
                resolved = again.resolve({0, 1})
                if mode == "keyboard_controller":
                    self.assertEqual(resolved, {0: 1})
                elif mode == "controller_keyboard":
                    self.assertEqual(resolved, {0: 0})
                elif mode == "two_keyboards":
                    self.assertEqual(resolved, {})
                elif mode == "two_controllers":
                    self.assertEqual(resolved, {0: 0, 1: 1})

    def test_two_complete_key_sets_do_not_share_any_key(self):
        model = ini.Controls()
        model.set_local_setup("two_keyboards")
        used = [{s for sources in model.effective(p, "keys").values() for s in sources} for p in range(2)]
        self.assertFalse(used[0] & used[1])
        self.assertEqual(model.sources(0, "keys", "1"), ["U", "O"])
        self.assertEqual(model.sources(1, "keys", "1"), ["NUM4", "NUM6"])
        for player in range(2):
            self.assertTrue(all(model.sources(player, "keys", slot)
                                for slot in ("1", "2", "3", "4", "UP", "DOWN", "LEFT", "RIGHT", "START", "SELECT")))

    def test_custom_keys_and_pad_bindings_survive_all_choices(self):
        model = ini.Controls().parse("[player1.keys]\n1 = NUM4\n[player2.keys]\n2 = U\n[player2.pad]\n3 = RB\n")
        for mode in ini.LOCAL_MODES:
            model.set_local_setup(mode)
            self.assertEqual(model.sources(0, "keys", "1"), ["NUM4"])
            self.assertEqual(model.sources(1, "keys", "2"),
                             model.sources(0, "keys", "2") if mode == "controller_keyboard" else ["U"])
            self.assertEqual(model.sources(1, "pad", "3"), ["RB"])
        used = [{s for sources in model.effective(p, "keys").values() for s in sources} for p in range(2)]
        self.assertFalse(used[0] & used[1])

    def test_custom_device_routing_and_overlapping_keys_are_custom(self):
        model = ini.Controls().parse("[player1]\ndevice = none\n[player2]\ndevice = keyboard\n")
        self.assertEqual(model.local_setup(), "custom")
        model = ini.Controls().parse("[player1.keys]\n1 = U\n[player2.keys]\n1 = U\n")
        before = model.text()
        with self.assertRaisesRegex(RuntimeError, "controls.keyboard_overlap"):
            model.set_local_setup("two_keyboards")
        self.assertEqual(model.text(), before)

    def test_existing_keyboard_only_and_duplicate_pad_routes_are_recognized(self):
        model = ini.Controls().parse("[player1]\ndevice = keyboard\n[player2]\ndevice = none\n")
        self.assertEqual(model.local_setup(), "one")
        model = ini.Controls().parse("[player1]\ndevice = xinput:0\n[player2]\ndevice = xinput:0\n")
        self.assertEqual(model.local_setup(), "custom")
        model = ini.Controls().parse("[player1]\ndevice = xinput\n[player2]\ndevice = keyboard\n")
        self.assertEqual(model.local_setup(), "custom")  # P2 has no keys by default.


class LocalAdapter(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.adapter = T4Editable(self.tmp.name)

    def test_custom_routing_asks_once_backs_up_once_and_remains_selectable(self):
        path = Path(self.adapter._t4c_path())
        path.parent.mkdir(parents=True)
        source = b'; my stick\r\n[player1]\r\ndevice = keyboard+xinput:1\r\n[player2]\r\ndevice = xinput:0\r\n'
        path.write_bytes(source)
        self.assertTrue(self.adapter.controls_local_setup()["confirm_custom"])
        with self.assertRaisesRegex(RuntimeError, "replace_custom"):
            self.adapter.controls_set_local_setup("one")
        self.assertEqual(path.read_bytes(), source)
        self.adapter.controls_set_local_setup("one", confirmed=True)
        backup = Path(str(path) + ".bak")
        self.assertEqual(backup.read_bytes(), source)
        self.assertTrue(self.adapter.controls_local_setup()["custom_available"])
        self.adapter.controls_set_local_setup("two_controllers")
        self.adapter.controls_set_local_setup("custom")
        self.assertEqual(path.read_bytes(), source)
        self.assertEqual(backup.read_bytes(), source)
        self.adapter.controls_close()
        self.assertFalse(self.adapter.controls_local_setup()["confirm_custom"])
        self.adapter.controls_set_local_setup("one")
        self.adapter.controls_set_local_setup("custom")
        self.assertEqual(path.read_bytes(), source)

    def test_files_that_are_not_utf8_still_open_and_reload(self):
        path = Path(self.adapter._t4c_path())
        path.parent.mkdir(parents=True)
        source = b'; f\xfcr den Stick\r\n[player1]\r\ndevice = keyboard+xinput:1\r\n'       # an ANSI editor's umlaut
        path.write_bytes(source)
        Path(str(path) + ".bak").write_bytes(source)
        self.assertEqual(self.adapter.controls_local_setup()["mode"], "custom")
        path.write_bytes(source + b'[player2]\r\ndevice = xinput:0\r\n; \xe4\r\n')
        os.utime(path, ns=(4_000_000_000, 4_000_000_000))
        self.assertEqual(self.adapter.controls_local_setup()["mode"], "custom")

    def test_session_reads_once_reloads_changed_file_and_keeps_last_state_on_lock(self):
        path = Path(self.adapter._t4c_path())
        path.parent.mkdir(parents=True)
        path.write_text("[player1.keys]\n1 = G\n", encoding="utf-8")
        self.adapter.controls()
        real_open = open
        with patch("builtins.open", wraps=real_open) as reads:
            for _ in range(10):
                self.adapter.controls()
                self.adapter.controls_local_setup()
            self.assertEqual(reads.call_count, 0)
        path.write_text("[player1.keys]\n1 = B\n", encoding="utf-8")
        os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 1000000))
        with patch("builtins.open", side_effect=PermissionError("temporarily held")):
            self.assertEqual(self.adapter.slot(ini.KEYBOARD_ID, "1")["sources"], ["G"])
        self.assertEqual(self.adapter.slot(ini.KEYBOARD_ID, "1")["sources"], ["B"])

    def test_reset_reports_keyboard_overlap_and_fix_preserves_other_player(self):
        self.adapter.controls_set_local_setup("two_keyboards")
        before = self.adapter._t4c_open()["model"].effective(1, "keys")
        self.adapter.reset_controls(ini.KEYBOARD_ID)
        self.assertTrue(self.adapter.controls_local_setup()["keyboard_overlap"])
        self.adapter.controls_fix_keyboard_overlap()
        self.assertFalse(self.adapter.controls_local_setup()["keyboard_overlap"])
        self.assertEqual(self.adapter._t4c_open()["model"].effective(1, "keys"), before)

    def test_overlap_fix_is_refused_while_game_runs(self):
        self.adapter.controls_set_local_setup("two_keyboards")
        self.adapter.reset_controls(ini.KEYBOARD_ID)
        before = self.adapter.file()
        self.adapter.is_running = True
        with self.assertRaisesRegex(RuntimeError, "controls.running"):
            self.adapter.controls_fix_keyboard_overlap()
        self.assertEqual(self.adapter.file(), before)

    def test_setup_is_one_save_and_current_file_is_detected_without_writing(self):
        with patch.object(ini.Controls, "save", autospec=True, wraps=ini.Controls.save) as save:
            self.assertEqual(self.adapter.controls_local_setup()["mode"], "one")
            self.assertEqual(save.call_count, 0)
        original = ini.Controls.save
        calls = []

        def recording(model, path=None):
            calls.append(model.text())
            return original(model, path)

        with patch.object(ini.Controls, "save", recording):
            self.adapter.controls_set_local_setup("two_keyboards")
        self.assertEqual(len(calls), 1)
        self.adapter.controls_close()
        self.assertEqual(self.adapter.controls_local_setup()["mode"], "two_keyboards")

    def test_second_keyboard_binding_and_input_test_are_independent(self):
        self.assertEqual(self.adapter.capture(ini.KEYBOARD2_ID, "1", {"F5"})["state"], "ready")
        self.adapter.accept_binding()
        model = ini.Controls.load(self.adapter._t4c_path())
        self.assertEqual(model.sources(1, "keys", "1"), ["F5"])
        self.assertEqual(model.sources(0, "keys", "1"), ["LEFT", "Z", "NUM0"])
        self.adapter.reader.keys.clear()
        self.adapter.begin_input_test(ini.KEYBOARD2_ID)
        self.adapter.reader.keys.add("F5")
        self.assertEqual(self.adapter.controls_input(ini.KEYBOARD2_ID)["lit"], ["1"])

    def test_running_game_rejects_setup_and_failed_save_keeps_old_file(self):
        self.adapter.controls_set_local_setup("keyboard_controller")
        before = self.adapter.file()
        self.adapter.is_running = True
        with self.assertRaisesRegex(RuntimeError, "controls.running"):
            self.adapter.controls_set_local_setup("two_keyboards")
        self.adapter.is_running = False
        with patch.object(ini.Controls, "save", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                self.adapter.controls_set_local_setup("two_keyboards")
        self.assertEqual(self.adapter.file(), before)
        self.assertEqual(self.adapter.controls_local_setup()["mode"], "keyboard_controller")


if __name__ == "__main__":
    unittest.main()
