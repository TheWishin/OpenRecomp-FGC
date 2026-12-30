# SPDX-License-Identifier: MIT
"""The two PS2 games use separate controls and cleaned diagnostic archives."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ps2_fixtures as fx  # noqa: E402
from openrecomp import ps2_games, t4_controls_ini as ini
from openrecomp.adapters.ps2 import PS2


class PS2SupportTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, OPENRECOMP_HOME=str(home),
                                     OPENRECOMP_REPORT_SERVER="", OPENRECOMP_PS2_SERVER_T5PS2="",
                                     OPENRECOMP_PS2_SERVER_TAG1=""))
        self.games = []
        for manifest in ps2_games.manifests():
            root = home / manifest["id"]
            fx.write(root, manifest["id"])
            adapter = PS2(manifest, {}, str(root))
            adapter._t4c_reader = lambda: Mock(step=lambda: {0}, **{"name.return_value": "Pad"})
            self.games.append(adapter)
        self.assertEqual(len(self.games), 2)

    def test_controller_edits_stay_in_the_selected_game(self):
        for adapter in self.games:
            with self.subTest(game=adapter.m["id"]):
                self.assertTrue(adapter.controls_supported())
                self.assertEqual(adapter.controls_local_setup()["online_hint"], "@ps2.controls_online")
                pad = next(row for row in adapter.controls() if row["id"] == ini.PAD_ID + "0")
                self.assertEqual(pad["port"], 0)
                path = Path(adapter.root) / "save" / "controls.ini"
                self.assertFalse(path.exists())
                adapter.clear_binding(pad["id"], "1")
                adapter.controls_close()
                self.assertEqual(ini.Controls.load(path).sources(0, ini.KIND_PAD, "1"), [])
                with patch.object(adapter, "running", return_value=True), self.assertRaises(RuntimeError):
                    adapter.reset_controls(pad["id"])
                adapter.reset_controls(pad["id"])
                self.assertTrue(ini.Controls.load(path).sources(0, ini.KIND_PAD, "1"))

    def test_local_report_includes_build_identity_but_excludes_disc_and_match_details(self):
        for adapter in self.games:
            with self.subTest(game=adapter.m["id"]):
                root = Path(adapter.root)
                (root / "logs").mkdir()
                (root / "game").mkdir()
                (root / "game" / "build_id.txt").write_text("0123456789abcdef")
                adapter.s["iso"] = str(root.parent / "own-disc.iso")
                adapter.set_text_value("support_note", "Window closed")
                adapter.build_lines = ["Compiling own-disc.iso", "PS2G_NET_NAMES=Player One,Player Two"]
                (root / "logs" / "game.log").write_text("window initialized\nPS2G_NET_KEY=private-marker\n")
                (root / "logs" / "build_game.log").write_text("build finished")
                (root / "game" / "game.dll").write_text("never-included")
                with patch("openrecomp.adapters.t4_support.report_upload.upload") as upload:
                    adapter._support_work("report")
                    upload.assert_not_called()
                state = adapter.support_state()
                self.assertFalse(state["error"])
                self.assertEqual(state["report_label"], "@ps2.support.save")
                self.assertTrue(Path(state["report"]).name.startswith(adapter.m["id"] + "-report-"))
                with zipfile.ZipFile(state["report"]) as z:
                    data = "\n".join(z.read(name).decode() for name in z.namelist())
                    self.assertEqual(json.loads(z.read("build_identity.json"))["build_id"], "0123456789abcdef")
                for label in ("Window closed", adapter.m["title"], "window initialized", "build finished"):
                    self.assertIn(label, data)
                for label in ("Tekken 4", "own-disc.iso", "private-marker", "Player Two", "never-included"):
                    self.assertNotIn(label, data)

    def test_report_endpoint_uses_game_port_and_preserves_explicit_address(self):
        for adapter in self.games:
            game = adapter.m["id"]
            with self.subTest(game=game):
                adapter.config["ps2_lobby_server"] = {game: "127.0.0.1"}
                port = 7801 if game == "t5ps2" else 7811
                self.assertEqual(adapter._support_server(), ("127.0.0.1", port, "off", ""))
                adapter.config["ps2_lobby_server"][game] = "tls://127.0.0.1:9300"
                self.assertEqual(adapter._support_server(), ("127.0.0.1", 9300, "ca", ""))
                adapter.config["ps2_lobby_server"][game] = "Local"
                adapter._t4_listed_entries = lambda: {"Local": {"host": "127.0.0.1", "tls": "ca"}}
                self.assertEqual(adapter._support_server(), ("127.0.0.1", port, "ca", ""))
