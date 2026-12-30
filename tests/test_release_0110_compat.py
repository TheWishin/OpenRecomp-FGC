"""Exact old updater code against a loopback-only, inert 0.1.10 release."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock

from openrecomp import game_releases, game_updates, updater
import release_fixtures as rf
from test_release_updates import program, release_zip
from test_nav import Fake, manifest
from openrecomp.nav import Game, Nav

ROOT = Path(__file__).resolve().parents[1]


class NumericVersions(unittest.TestCase):
    def test_launcher_and_both_game_version_orders_cross_ten(self):
        order = ["v0.1.8", "v0.1.9", "v0.1.10-beta.2", "v0.1.10-beta.10", "v0.1.10"]
        for key in (updater.version_key, game_releases.version_key, game_updates._order):
            with self.subTest(key=key.__module__):
                self.assertEqual(sorted(reversed(order), key=key), order)

    def test_declining_nine_does_not_suppress_ten(self):
        adapter = Fake(manifest())
        nav = Nav([Game(adapter.m, adapter)], language="en")
        nav.update_state = dict(phase="available", version="v0.1.9", size=1, notes="")
        self.assertTrue(nav.offer_update())
        nav.act("confirm", device="xbox")  # No is the default.
        self.assertFalse(nav.offer_update())
        nav.update_state["version"] = "v0.1.10"
        self.assertTrue(nav.offer_update())
        self.assertEqual(nav.update_offered, "v0.1.10")


class HistoricalUpdater(unittest.TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, OPENRECOMP_TESTING="1", OPENRECOMP_TEST_DIRS=str(self.temp),
                                          OPENRECOMP_HOME=str(self.temp / "player-data")))
        self.assets = {}
        spec = {rf.LAUNCHER_REPO: []}
        for tag, prerelease in (("v0.1.9", False), ("v0.1.10", False),
                                ("v0.1.11-beta.10", True), ("v0.1.11-beta.2", True)):
            assets = rf.launcher_release_assets(tag, release_zip(tag))
            self.assets[tag] = assets
            folder = self.temp / tag
            folder.mkdir()
            paths = {}
            for name, data in assets.items():
                path = folder / name
                path.write_bytes(data)
                paths[name] = str(path)
            spec[rf.LAUNCHER_REPO].append(dict(tag=tag, prerelease=prerelease, files=paths))
        spec_path, port_path = self.temp / "spec.json", self.temp / "port.txt"
        spec_path.write_text(json.dumps(spec), encoding="utf-8")
        log = self.enterContext((self.temp / "fake.log").open("wb"))
        self.server = subprocess.Popen([sys.executable, "-B", str(ROOT / "tools/fake_github.py"),
                                        str(spec_path), str(port_path)], cwd=ROOT, stdout=log, stderr=log)
        self.addCleanup(self.stop_server)
        end = time.monotonic() + 30
        self.base = ""
        while not self.base and self.server.poll() is None and time.monotonic() < end:
            time.sleep(0.01)
            if port_path.exists():           # made first, written a moment later: an empty read is "not yet"
                self.base = port_path.read_text(encoding="ascii")
        self.assertTrue(self.base, "loopback fixture did not start")
        self.assertTrue(self.base.startswith("http://127.0.0.1:"))
        self.enterContext(mock.patch.dict(os.environ, OPENRECOMP_RELEASES_TEST=self.base,
                                          OPENRECOMP_RELEASES_TEST_KEY=rf.public_key().hex()))

    def stop_server(self):
        if self.server.poll() is None:
            self.server.terminate()
        self.server.wait(timeout=5)

    def historical(self, tag):
        result = subprocess.run(["git", "show", tag + ":openrecomp/updater.py"], cwd=ROOT,
                                capture_output=True, text=True, encoding="utf-8")
        if result.returncode:
            self.skipTest("historical tag unavailable in this checkout: " + tag)
        name = "historical_updater_" + tag.replace(".", "_")
        path = self.temp / (name + ".py")
        path.write_text(result.stdout, encoding="utf-8")
        spec = importlib.util.spec_from_file_location(name, path)
        module = importlib.util.module_from_spec(spec)
        self.enterContext(mock.patch.dict(sys.modules, {name: module}))
        spec.loader.exec_module(module)
        return module

    def probe(self, tag):
        u = self.historical(tag)
        root = self.temp / "installation" / u.ARCHIVE_TOP
        root.mkdir(parents=True)
        program(root, tag)
        home = self.temp / "player-data"
        home.mkdir()
        preserved = {home / "settings.json": b'{"language":"de","volume":17}',
                     home / "login.fixture": b"synthetic login marker, no account",
                     root.parent / "game-folder.fixture": b"synthetic game-registration marker, no game"}
        for path, data in preserved.items():
            path.write_bytes(data)
        self.assertLess(u.version_key("v0.1.9"), u.version_key("v0.1.10"))
        offer = u.check_release(root)
        self.assertEqual(offer["version"], "v0.1.10")
        self.assertEqual(u.check_release(root, prereleases=True)["version"], "v0.1.11-beta.10")
        stable, test = u.release_offers(root)
        self.assertEqual((stable["version"], test["version"]), ("v0.1.10", "v0.1.11-beta.10"))
        self.assertEqual(u.release_for(root, "0.1.10")["version"], "v0.1.10")
        channel = u.configured_channel()
        assets = self.assets["v0.1.10"]
        u.verify_signature(assets["SHA256SUMS.sig"], assets["SHA256SUMS"], offer, channel)
        with self.assertRaises(u.UpdateError):
            u.verify_signature(assets["SHA256SUMS.sig"], assets["SHA256SUMS"],
                               dict(offer, version="v0.1.11"), channel)
        with self.assertRaises(u.UpdateError):
            u.verify_signature(assets["SHA256SUMS.sig"], assets["SHA256SUMS"] + b"changed", offer, channel)
        cancel = threading.Event()

        def interrupt(step, done, total):
            if step == "unpack" and done:
                cancel.set()

        with self.assertRaises(u.UpdateCancelled):
            u.stage_update(root, offer, progress=interrupt, cancel=cancel)
        self.assertEqual(u.local_version(root), tag)
        staged = u.stage_update(root, offer)
        plan = u.prepare_update(root, staged)
        with mock.patch.object(u, "follow_setup"):
            with self.assertRaises(u.UpdateError):
                u.apply_plan(plan, wait=0, alive=lambda pid: True, processes=lambda where: [],
                             restart=lambda *args: self.fail("busy old launcher must not restart"))
            self.assertEqual(u.local_version(root), tag)

            def restart(where, marker=None):
                self.assertIsNotNone(marker)
                Path(marker["path"]).write_text(json.dumps(dict(token=marker["token"])))
                return SimpleNamespace(poll=lambda: None)

            self.assertTrue(u.apply_plan(plan, wait=1, alive=lambda pid: False,
                                         processes=lambda where: [], restart=restart))
        self.assertEqual(u.local_version(root), "v0.1.10")
        self.assertIsNone(u.check_release(root))
        self.assertFalse((u._work_root(root) / "apply.lock").exists())
        for path, data in preserved.items():
            self.assertEqual(path.read_bytes(), data)

    def test_exact_v019_updater_offers_stages_resumes_and_applies_v0110(self):
        self.probe("v0.1.9")

    def test_exact_v018_updater_offers_stages_resumes_and_applies_v0110(self):
        self.probe("v0.1.8")


if __name__ == "__main__":
    unittest.main()
