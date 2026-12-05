"""config.json written by other tools: a UTF-8 BOM (Windows PowerShell 5.1's Set-Content -Encoding utf8) and
whole numbers saved as text. Temporary launcher data folder only."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openrecomp import manifest as mf, ui_sound

BOM = b"\xef\xbb\xbf"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name) / "home"
        self.home.mkdir()
        self.enterContext(mock.patch.dict(os.environ, {"OPENRECOMP_HOME": str(self.home)}))
        self.enterContext(mock.patch.object(mf, "_logged", set()))
        self.path = self.home / "config.json"

    def log(self):
        log = self.home / mf.LOG_FILE
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []


class Bom(Case):
    def test_a_file_with_a_bom_is_read_as_it_is(self):
        data = {"language": "de", "t4_intro_audio_delay_ms": 1770, "roots": {"t4": "C:/T4"}}
        self.path.write_bytes(BOM + json.dumps(data).encode("utf-8"))
        self.assertEqual(mf.load_config(), data)
        self.assertEqual(mf.load_config(), data)
        lines = self.log()
        self.assertEqual(len(lines), 1)                     # one line, not one per read
        self.assertIn("BOM", lines[0])

    def test_saving_over_a_bom_file_keeps_its_values_and_writes_no_bom(self):
        self.path.write_bytes(BOM + json.dumps({"language": "fr", "fullscreen": True}).encode("utf-8"))
        cfg = mf.load_config()
        cfg["ui_sounds"] = False
        mf.save_config(cfg)
        raw = self.path.read_bytes()
        self.assertFalse(raw.startswith(BOM))
        self.assertEqual(json.loads(raw.decode("utf-8")), {"language": "fr", "fullscreen": True, "ui_sounds": False})

    def test_a_broken_file_gives_defaults_one_log_line_and_stays_as_it_is(self):
        self.path.write_bytes(b'{"language": "de",')
        self.assertEqual(mf.load_config(), {})
        self.assertEqual(self.path.read_bytes(), b'{"language": "de",')
        self.assertEqual(len(self.log()), 1)
        self.assertIn("not valid JSON", self.log()[0])
        with self.assertRaises(ValueError):                 # never overwritten by a save of the defaults
            mf.save_config({})
        self.assertEqual(self.path.read_bytes(), b'{"language": "de",')

    def test_no_file_is_no_log_line(self):
        self.assertEqual(mf.load_config(), {})
        self.assertEqual(self.log(), [])


class WholeNumbers(Case):
    def test_text_that_is_a_whole_number_in_range_counts(self):
        for value, expected in ((1770, 1770), ("1770", 1770), (" 900 ", 900), ("+5", 5), ("0", 0)):
            with self.subTest(value=value):
                self.assertEqual(mf.config_int({"k": value}, "k", 0, 5000, -1), expected)
        self.assertEqual(self.log(), [])

    def test_anything_else_is_the_default_with_one_log_line_per_value(self):
        for value in ("17x0", "1770.5", "²", "", "-1", "5001", 5001, True, 1770.0, [1770], {"ms": 1}):
            with self.subTest(value=value):
                self.assertEqual(mf.config_int({"k": value}, "k", 0, 5000, -1), -1)
        self.assertEqual(mf.config_int({"k": "17x0"}, "k", 0, 5000, -1), -1)
        lines = self.log()
        self.assertEqual(len(lines), 11)                    # the repeated "17x0" is not logged again
        self.assertTrue(all("config.json: k = " in line for line in lines))
        self.assertEqual(mf.config_int({}, "k", 0, 5000, -1), -1)    # not set: nothing to say
        self.assertEqual(len(self.log()), 11)

    def test_the_ui_sound_volume_as_text(self):
        self.assertEqual(ui_sound.clean_volume("80"), ui_sound.clean_volume(80))
        self.assertEqual(ui_sound.clean_volume("loud"), ui_sound.DEFAULT_VOLUME)
        self.assertEqual(len(self.log()), 1)
        self.assertEqual(ui_sound.clean_volume(None), ui_sound.DEFAULT_VOLUME)
        self.assertEqual(len(self.log()), 1)


if __name__ == "__main__":
    unittest.main()
