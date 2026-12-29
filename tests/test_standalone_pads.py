"""Return-to-launcher chords use mocked native readers, never a connected pad or a game install."""
from types import SimpleNamespace
import unittest
from unittest import mock

from openrecomp import pad


class ReturnToLauncherChord(unittest.TestCase):
    def native(self, held):
        reader = pad.XInputReader.__new__(pad.XInputReader)
        reader.read = mock.Mock(return_value=held)
        reader.return_devices = lambda: {0} if {"BACK", "START"} <= reader.read() else set()
        return reader

    def test_chord_requires_two_seconds_and_fires_once_until_release(self):
        reader = self.native({"BACK", "START"})
        pads = pad.Pads([reader])
        self.assertFalse(pads.return_requested(1.0))
        self.assertFalse(pads.return_requested(0.9))
        self.assertTrue(pads.return_requested(0.1))
        self.assertFalse(pads.return_requested(2.0))
        self.assertEqual(pads.down["confirm"], float("inf"))
        reader.read.return_value = {"START"}
        self.assertFalse(pads.return_requested(0.1))
        reader.read.return_value = {"BACK", "START"}
        self.assertTrue(pads.return_requested(2.0))

    def test_two_controllers_cannot_combine_half_a_chord(self):
        pads = pad.Pads([self.native({"BACK"}), self.native({"START"})])
        self.assertFalse(pads.return_requested(3.0))

    def test_xinput_ports_cannot_combine_half_a_chord(self):
        def get(index, pointer):
            pointer._obj.pad.buttons = 0x20 if index == 0 else 0x10
            return 0 if index < 2 else 1167

        reader = pad.XInputReader.__new__(pad.XInputReader)
        reader.get = get
        self.assertEqual(reader.read(), {"BACK", "START"})
        self.assertFalse(pad.Pads([reader]).return_requested(3.0))

    def test_native_playstation_return_uses_both_buttons_on_one_device(self):
        reader = pad.HidPlayStationReader.__new__(pad.HidPlayStationReader)
        reader._devices = mock.Mock(return_value={0: {"BACK"}, 1: {"START"}})
        self.assertEqual(reader.return_devices(), set())
        reader._devices.return_value = {1: {"BACK", "START"}}
        self.assertEqual(reader.return_devices(), {1})

    def test_chord_hold_cannot_move_between_readers(self):
        first = self.native({"BACK", "START"})
        second = self.native(set())
        pads = pad.Pads([first, second])
        self.assertFalse(pads.return_requested(1.5))
        first.read.return_value = set()
        second.read.return_value = {"BACK", "START"}
        self.assertFalse(pads.return_requested(0.6))
        self.assertTrue(pads.return_requested(1.4))

    def test_chord_hold_cannot_move_between_xinput_ports(self):
        active_port = [0]

        def get(index, pointer):
            pointer._obj.pad.buttons = 0x30 if index == active_port[0] else 0
            return 0

        reader = pad.XInputReader.__new__(pad.XInputReader)
        reader.get = get
        pads = pad.Pads([reader])
        self.assertFalse(pads.return_requested(1.5))
        active_port[0] = 1
        self.assertFalse(pads.return_requested(0.6))
        self.assertTrue(pads.return_requested(1.4))

    def test_chord_hold_cannot_move_between_hid_devices(self):
        reader = pad.HidPlayStationReader.__new__(pad.HidPlayStationReader)
        reader._devices = mock.Mock(return_value={0: {"BACK", "START"}})
        pads = pad.Pads([reader])
        self.assertFalse(pads.return_requested(1.5))
        reader._devices.return_value = {1: {"BACK", "START"}}
        self.assertFalse(pads.return_requested(0.6))
        self.assertTrue(pads.return_requested(1.4))

    def test_game_return_never_polls_external_hid_or_generates_navigation_actions(self):
        external = pad.PlayStationReader.__new__(pad.PlayStationReader)
        external.read = mock.Mock(return_value={"BACK", "START"})
        pads = pad.Pads([external, self.native({"A"})])
        pads.poll = mock.Mock()
        self.assertFalse(pads.return_requested(3.0))
        external.read.assert_not_called()
        pads.poll.assert_not_called()

    def test_new_game_resets_partial_hold(self):
        pads = pad.Pads([self.native({"BACK", "START"})])
        self.assertFalse(pads.return_requested(1.5))
        pads.reset_return()
        self.assertFalse(pads.return_requested(0.6))

    def test_hid_return_chord_keeps_one_second_scan_cadence_while_navigation_is_paused(self):
        hid = SimpleNamespace(scan=mock.Mock(), pause=mock.Mock(), read=mock.Mock(return_value=[
            SimpleNamespace(key="one", pressed={"B9", "B10"})]))
        elapsed = [0.0]
        with mock.patch.object(pad.time, "monotonic", side_effect=lambda: elapsed[0]):
            reader = pad.HidPlayStationReader(hid)
            pads = pad.Pads([reader])
            requested = []
            for tick in range(125):
                elapsed[0] = tick * 0.016
                requested.append(pads.return_requested(0.016))
                pads.forget()
            self.assertEqual(sum(requested), 1)
            self.assertEqual(hid.scan.call_count, 2)
            hid.pause.assert_not_called()
            pads.reset_return()
            pads.forget()
            hid.pause.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
