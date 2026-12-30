# SPDX-License-Identifier: MIT
"""From an empty library to a synthetic disc build and a stub window program."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ps2_fixtures as fx  # noqa: E402
from openrecomp import adapters, playtime, ps2_games
from openrecomp.adapters import ps2_core
from openrecomp.adapters.ps2 import PS2


BUILD = """
from pathlib import Path
import sys
import time

game, iso = sys.argv[2], Path(sys.argv[4])
assert sys.argv[1] == "--game" and sys.argv[3] == "--iso"
assert iso.is_file() and iso.stem == game
print("[1/2] check - Disc", flush=True)
print("PROGRESS 40 Running", flush=True)
mode = Path("mode").read_text()
if mode == "interrupt":
    time.sleep(60)
if mode.isdigit():
    sys.exit(int(mode))
out = Path("game")
out.mkdir(exist_ok=True)
(out / "game.dll").write_text("stub")
(out / "build_id.txt").write_text("0123456789abcdef")
print("BUILD OK")
"""

PLAYER = """
import json, os, sys
from pathlib import Path
assert sys.argv[1] == "--root" and sys.argv[3] == "--game"
assert Path(sys.argv[2]) == Path.cwd()
Path("started.json").write_text(json.dumps([sys.argv[4], os.getenv("PS2G_INTERNAL_RES"),
    os.getenv("PS2G_AUDIO_MUTE"), os.getenv("PS2G_CONTROLS"), os.getenv("PS2G_NET"),
    os.getenv("PS2G_FIGHT"), os.getenv("PS2G_LANG")]))
"""


def wait_for(predicate, seconds=60):
    until = time.monotonic() + seconds
    while not predicate():
        if time.monotonic() > until:
            raise AssertionError("Worker timed out")
        time.sleep(.02)


class PS2Flow(unittest.TestCase):
    def test_online_playtime(self):
        self.assertTrue(playtime.online_environment({"PS2G_NET": "host:7801"}))
        self.assertFalse(playtime.online_environment({"PS2G_FULLSCREEN": "1"}))

    def test_t5ps2(self):
        self.exercise("t5ps2")

    def test_tag1(self):
        self.exercise("tag1")

    def exercise(self, game):
        with tempfile.TemporaryDirectory() as temp, patch.dict(os.environ, OPENRECOMP_HOME=temp):
            home = Path(temp)
            manifest = next(m for m in ps2_games.manifests() if m["id"] == game)
            config = {"language": "de"}
            archive = home / "release.zip"
            with zipfile.ZipFile(archive, "w") as release:
                for name, text in fx.files(game, build=BUILD, player=PLAYER).items():
                    release.writestr(name, text)
            with patch("openrecomp.adapters.ps2_install.user_dir", return_value=temp):
                missing = adapters.make(manifest, config)
                self.assertFalse(missing.found())
                missing.set_source("folder", str(archive))
                wait_for(lambda: not missing.source_state()["running"])
                self.assertEqual(missing.source_state()["result"], "reload")
                adapter = adapters.make(manifest, config)
                self.assertIsInstance(adapter, PS2, adapter.problem)
                root = Path(adapter.root)
                self.assertFalse(adapter.ready())
                iso = home / (game + ".iso")
                fx.disc(iso, game, "damaged")
                adapter.set_source("iso", str(iso))
                wait_for(lambda: not adapter.source_state()["running"])
                self.assertFalse(adapter.source_state()["ok"])
                self.assertEqual(adapter.sources()[0]["note"]["_text"], "ps2.iso_refused")
                fx.disc(iso, game)
                adapter.set_source("iso", str(iso))
                wait_for(lambda: not adapter.source_state()["running"])
                self.assertTrue(adapter.source_state()["ok"], adapter.source_state())
                adapter.set_setting("resolution", "native")
                adapter.set_setting("sound", False)
                with patch.object(ps2_core, "portable_python", return_value=sys.executable):
                    self.build(adapter, root)
                again = adapters.make(manifest, config)
                self.assertTrue(again.ready())
                self.assertEqual(again.build_ready(), "")
                self.play(again, root, game)
                self.shared_folder(again, root, iso)
                fx.disc(iso, game, "damaged")
                self.assertEqual(again.build_ready()["_text"], "ps2.iso_refused")
                iso.unlink()
                self.assertEqual(again.build_ready()["_text"], "ps2.iso_gone")

    def shared_folder(self, adapter, root, iso):
        """The game's own launcher uses the same folder: its settings count here, and only one of the two runs or
        builds at a time; what a crash left behind blocks nothing."""
        file = root / "launcher" / "settings.json"
        document = json.loads(file.read_text())
        self.assertEqual(document["iso"], str(iso))
        file.write_text(json.dumps(dict(document, volume=20, extra="kept")))
        self.assertEqual({row["id"]: row["value"] for row in adapter.settings()}["volume"], 20)
        adapter.set_setting("show_fps", True)
        document = json.loads(file.read_text())
        self.assertEqual((document["volume"], document["show_fps"], document["extra"]), (20, True, "kept"))
        lock = root / "logs" / "run.lock"
        lock.write_text("4711 1 play")                      # left by a crash: its process is gone
        self.assertEqual(adapter.build_ready(), "")
        for busy, text in ((lock, "4711 alive"), (root / "logs" / "building", "")):
            busy.write_text(text)
            self.assertEqual(adapter.build_ready()["_text"], "ps2.in_use")
            with self.assertRaises(RuntimeError) as refused:
                adapter.start()
            self.assertEqual(refused.exception.args[0]["_text"], "ps2.in_use")
            busy.unlink()
        self.assertEqual(adapter.build_ready(), "")

    def build(self, adapter, root):
        mode = root / "mode"
        mode.write_text("interrupt")
        adapter.build_start()
        try:
            wait_for(lambda: adapter.build_state()["fraction"] == .4 or not adapter._building())
            self.assertTrue(adapter._building(), adapter.build_lines)
            self.assertEqual(adapter.build_step_no, (1, 2))
            with self.assertRaises(RuntimeError):
                adapter.build_start()
        finally:
            if adapter._building():
                adapter.build.proc.terminate()
                adapter.build.proc.wait(timeout=5)
        wait_for(lambda: not adapter._building())
        self.assertTrue(adapter.build.proc.stdout.closed)
        self.assertEqual(adapter.build_state()["result"], "@ps2.build_failed")
        for code, result in [("3", "space"), ("4", "cancelled"), ("0", "failed"), ("retry", "finished")]:
            mode.write_text(code)
            adapter.build_start()
            wait_for(lambda: not adapter._building())
            self.assertEqual(adapter.build_state()["result"], "@ps2.build_" + result, adapter.build_lines)
        self.assertEqual(adapter.build_state()["fraction"], 1.0)

    def play(self, adapter, root, game):
        adapter.playtime_store = Mock()
        program = ps2_core.player_command(str(root), game)
        with patch.object(ps2_core, "player_command", return_value=[sys.executable, "-I", *program]), \
                patch.dict(os.environ, PS2G_NET="stale", PS2G_FIGHT="stale"):
            self.assertGreater(adapter.start(), 0)
            adapter._run_waiter.join(45)
        self.assertFalse(adapter.running())
        adapter.playtime_store.watch.assert_called_once()
        self.assertFalse(adapter.playtime_store.watch.call_args.kwargs["online"])
        data = json.loads((root / "started.json").read_text())
        self.assertEqual(data, [game, "native", "1", adapter._t4c_path(), None, None, "de"])
        self.assertTrue(adapter.s["last_run"]["ok"])
