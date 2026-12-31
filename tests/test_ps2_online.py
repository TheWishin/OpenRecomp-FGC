# SPDX-License-Identifier: MIT
"""A client loaded from each synthetic game folder and a stub lobby that listens only on loopback."""
import json
import os
import queue
from pathlib import Path
import socketserver
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest import mock
from unittest.mock import Mock, patch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ps2_fixtures as fx  # noqa: E402
from openrecomp import i18n, ps2_games
from openrecomp.adapters import ps2_online
from openrecomp.adapters.ps2 import PS2


CLIENT = """
import json
import queue
import socket
from .proto import GAME

class LobbyClient:
    def __init__(self, server, build, **options):
        self.server, self.build = server, build
        self.events = queue.Queue()
        self.welcome = {}
        self.tls = False

    def connect(self):
        host, port = self.server.split(":")
        assert host == "127.0.0.1"
        self.sock = socket.create_connection((host, int(port)), timeout=5)
        self.stream = self.sock.makefile("rwb")

    def call(self, command, **fields):
        self.stream.write(json.dumps(dict(t=command, game=GAME, **fields)).encode() + b"\\n")
        self.stream.flush()
        return json.loads(self.stream.readline())

    def login_guest(self, name):
        reply = self.call("guest", name=name, build=self.build.build_id)
        self.me = reply["me"]
        self.offer = reply["offer"]
        return self.me

    def game_started(self, mid):
        self.call("started", match_id=mid)

    def game_playing(self, mid):
        self.call("playing", match_id=mid)

    def nat_fallback(self, mid):
        return self.call("fallback", match_id=mid).get("ok", False)

    def ready(self, accept):
        self.call("ready", accept=accept)

    def report_result(self, **fields):
        self.events.put(self.call("report", **fields))

    def rematch(self, **fields):
        self.events.put(self.call("rematch", **fields))

    def close(self):
        self.stream.close()
        self.sock.close()
"""

GAME = """
import json
from .proto import GAME

def game_env(ticket, delay, result_file):
    return {"PS2G_NET_DELAY": delay, "PS2G_NET": ticket.role + ":1234", "PS2G_FIGHT": ticket.fight,
            "PS2G_RESULT_FILE": result_file, "PS2G_NET_MATCH": ticket.match_id,
            "PS2G_NET_NAMES": "First|Second"}

def read_game_result(path, mid):
    with open(path) as stream:
        result = json.load(stream)
    return dict(winner=result["winner"] - 1, score=result["rounds"], frames=result["frames"])

def game_result_report(result):
    return dict(source="game", frames=result["frames"])

def end_report(end):
    return dict(source="disconnect", reason=end)

def read_session(path, mid):
    try:
        with open(path) as stream:
            data = json.load(stream)
    except (OSError, ValueError):
        return None, ""
    return None, data.get("end", "") if data.get("match") == mid else ""

def linked(status):
    return status.get("ping", -1) >= 0

def session_data(path, mid):
    try:
        with open(path) as stream:
            data = json.load(stream)
    except (OSError, ValueError):
        return {}
    return data if data.get("match") == mid else {}

def net_used(data):
    if data.get("netcode") not in ("rollback", "delay"):
        return {}
    out = dict(netcode=data["netcode"], delay=data["delay"])
    return dict(out, rollbacks=data["rollback"]["corrections"]) if "rollback" in data else out
"""

BUILD = """
from pathlib import Path
from .proto import GAME

class BuildInfo:
    @classmethod
    def from_out_dir(cls, root, release):
        obj = cls()
        obj.game = GAME
        obj.build_id = (Path(root) / "game" / "build_id.txt").read_text()
        return obj
"""

SERVERS = """
from types import SimpleNamespace

def load(user_dir):
    return [], []

def resolve(target, entries):
    return SimpleNamespace(tls='off', client_kwargs=lambda: dict(server=target))
"""

FIGHTERS = """
class Table:
    def selectable(self):
        return [dict(key="first", name="First"), dict(key="second", name="Second")]
"""


class Lobby(socketserver.StreamRequestHandler):
    def handle(self):
        for line in self.rfile:
            req = json.loads(line)
            self.server.messages.append(req)
            reply = {}
            if req["t"] == "guest":
                reply = dict(me=dict(name=req["name"], guest=True),
                             offer=dict(t="match_found", match="one", opponent=dict(name="Other")))
            elif req["t"] == "report":
                reply = dict(t="match_result", match=req["match_id"], status="confirmed", rematch_window=10)
            elif req["t"] == "fallback":
                reply = dict(ok=self.server.relay)
            elif req["t"] == "rematch":
                reply = dict(t="match_found", match="two", origin="rematch", ready_check=False, rematch_of="one")
            self.wfile.write(json.dumps(reply).encode() + b"\n")


class Subject(PS2):
    def _online_submit(self, action, work):
        self._online_busy = True
        self._online_results.put((self._online_generation, action, work(), None))

    def _online_stop_submit(self, work):
        work()

    def start(self, extra_env=None):
        self.env = extra_env
        proc = Mock()
        proc.poll.return_value = None
        self.run = SimpleNamespace(proc=proc, stop=lambda: setattr(proc.poll, "return_value", 0))
        return 123


class OnlineTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, PS2L_GAME="unrelated",
                                     OPENRECOMP_HOME=str(self.home / "home")))

    def adapter(self, game, port=1):
        manifest = next(m for m in ps2_games.manifests() if m["id"] == game)
        root = self.home / game
        fx.write(root, game)
        package = root / "lobby" / "ps2lobby"
        for name, body in dict(__init__="", client=CLIENT, servers=SERVERS, game=GAME, fighters=FIGHTERS,
                               buildid=BUILD, proto='import os\nGAME = os.environ["PS2L_GAME"]\nPROTO_VERSION = 1').items():
            (package / (name + ".py")).write_text(body, encoding="utf-8")
        (root / "game").mkdir(exist_ok=True)
        (root / "game" / "game.dll").write_text("fixture")
        (root / "game" / "build_id.txt").write_text("0123456789abcdef")
        fx.disc(root / "disc.iso", game)
        server = f"127.0.0.1:{port}"
        self.enterContext(patch.dict(os.environ, {"OPENRECOMP_PS2_SERVER_" + game.upper(): server}))
        a = Subject(manifest, dict(), str(root))
        a.s["iso"] = str(root / "disc.iso")
        self.addCleanup(self.drop_modules, a._online_import_name())
        self.addCleanup(a.online_close)
        return a

    @staticmethod
    def drop_modules(alias):
        for name in list(sys.modules):
            if name == alias or name.startswith(alias + "."):
                sys.modules.pop(name)

    def test_separate_installed_clients_and_picks(self):
        t5, tag = self.adapter("t5ps2"), self.adapter("tag1")
        self.assertNotEqual(t5.online_cfg_path(), tag.online_cfg_path())
        self.assertFalse(t5.online_state()["capabilities"]["direct_available"])
        self.assertFalse(hasattr(t5, "_online_api"))
        for game in (tag, t5, tag):
            self.assertEqual(game._online_build(game._online_modules()).game, game.online_game)
            self.assertEqual(os.environ["PS2L_GAME"], "unrelated")
        tag.set_fighter("first+second")
        tag.set_fighter("first+first")
        self.assertEqual(tag.chosen_fighter(), "first+second")
        self.assertEqual(tag.fighter_label(tag.chosen_fighter()), "First + Second")
        self.assertEqual(t5.chosen_fighter(), "random")
        t5.set_fighter("second")
        self.assertEqual(t5.chosen_fighter(), "second")

    def test_the_lobby_always_knows_the_saved_fighter(self):
        # Players' report, 2026-12-31: Bryan saved, a new login, a challenge -- and a random fighter in the fight.
        class Client:
            def __init__(self, error=None):
                self.sent, self.error, self.events = [], error, queue.Queue()

            def set_char(self, key):
                self.sent.append(key)
                if self.error:
                    raise self.error

        def settle(game):
            for _ in range(200):
                game.online_poll()
                if not game._online_busy:
                    return
                time.sleep(.01)
            self.fail("the request never came back")

        t5 = self.adapter("t5ps2")
        t5._online_modules()
        t5.set_fighter("second")                                  # picked before any login
        t5.online_poll()
        first = Client()
        t5._online_client, t5._online_phase = first, "connecting"
        t5.online_poll()
        self.assertEqual(first.sent, [])                          # not before the login is through
        t5._online_phase = "logged_in"
        settle(t5)
        settle(t5)
        self.assertEqual(first.sent, ["second"])                  # once, without a new pick
        t5._online_busy = True                                    # another request is on its way
        t5.set_fighter("first")
        self.assertEqual(first.sent, ["second"])
        t5._online_busy = False
        settle(t5)
        self.assertEqual(first.sent, ["second", "first"])
        t5._online_phase = "playing"
        t5.set_fighter("second")
        t5._ps2_keep_fighter()
        self.assertEqual(first.sent, ["second", "first"])         # a running game is left alone
        again = Client(RuntimeError("locked"))
        t5._online_client, t5._online_phase = again, "logged_in"
        settle(t5)
        settle(t5)
        self.assertEqual(again.sent, ["second"])                  # a new connection: sent again; a refusal stops nothing
        self.assertEqual(t5._online_phase, "logged_in")
        t5._online_client = None

    def test_old_games_are_named_after_the_login_and_a_challenge_has_three_rounds(self):
        # Players' report, 2026-12-31: "cannot find the Tekken 3 option"; the games' own launchers play to 3 rounds.
        from openrecomp.adapters import t5_challenges
        t5 = self.adapter("t5ps2")
        t5._online_modules()
        t5._online_init()
        self.assertEqual(t5._t5_challenge_prefs["rounds"], 3)
        t5._online_phase, t5._online_message = "logged_in", "@online.logged_in"
        self.assertEqual(t5.online_state()["message"], "@online.logged_in")      # a client without the old games
        with mock.patch.object(t5_challenges, "_stages", return_value=["arcade_tekken3"]), \
                mock.patch.object(t5_challenges, "_stage_arcade", return_value=True):
            self.assertEqual(t5.online_state()["message"], "@ps2.logged_in_old_games")
            t5._online_message = "@online.lobby_updated"
            self.assertEqual(t5.online_state()["message"], "@online.lobby_updated")

    def test_loopback_t5(self):
        self.exercise("t5ps2", "0,2,4,2,60,0,1")

    def test_loopback_tag(self):
        self.exercise("tag1", "0+1,2+3,4,2,60,0+1,1+0")

    def exercise(self, game, fight):
        with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Lobby) as server:
            server.daemon_threads = True
            server.messages, server.relay = [], False
            thread = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
            thread.start()
            try:
                a = self.adapter(game, server.server_address[1])
                a.set_text_value("online_name", "Beta")
                a.online_action("login_guest")
                a.online_poll()
                self.assertEqual(a.online_state()["phase"], "logged_in")
                client = a._online_client
                client.events.put(client.offer)
                a.online_poll()
                self.assertEqual(a.online_state()["phase"], "matched")
                a.online_action("start_match")
                a.online_poll()
                for mid, role in (("one", "host"), ("two", "join")):
                    ticket = SimpleNamespace(match_id=mid, role=role, slot=int(role == "join"), fight=fight,
                                             path="direct", ranked=False, opponent=dict(name="Other"))
                    client.events.put(dict(t="match_start", ticket=ticket))
                    a.online_poll()
                    a.online_poll()
                    self.assertEqual(a.online_state()["phase"], "playing")
                    self.assertEqual(a.env["PS2G_FIGHT"], fight)
                    self.assertEqual(a.env["PS2G_NET_MATCH"], mid)
                    self.assertEqual(a.env["PS2G_NET"], role + ":1234")
                    path = Path(a.env["PS2G_RESULT_FILE"])
                    self.assertEqual(path.parent, Path(a.env["PS2G_CTL_DIR"]))
                    self.assertEqual(path.parent, Path(a.env["PS2G_NET_DIR"]))
                    self.assertFalse(path.exists())
                    data = dict(match=mid, end="finished", rounds=[0, 2], winner=2, frames=180)
                    if mid == "two":
                        path.write_text(json.dumps(dict(match=mid, end="timeout")))
                        for _ in range(3):       # no answer yet: the relay is asked for first
                            a.online_poll()
                        self.assertEqual(server.messages[-1]["reason"], "timeout")
                        break
                    for bad in (dict(data, match="other"),
                                dict(data, match="other", match_result_proven=True)):
                        path.write_text(json.dumps(bad))
                        a.online_poll()
                        self.assertEqual(server.messages[-1]["t"], "ready")
                    path.write_text(json.dumps(dict(data, match_result_proven=True)))
                    a.online_poll()
                    a.online_poll()
                    self.assertEqual(a.online_state()["phase"], "result_sent")
                    self.assertEqual(server.messages[-1]["winner"], 1)
                    self.assertEqual(server.messages[-1]["score"], [0, 2])
                    a.online_action("rematch")
                    a.online_poll()
                    a.online_poll()
                self.assertEqual([msg["t"] for msg in server.messages],
                                 ["guest", "ready", "report", "rematch", "fallback", "report"])
                self.assertEqual({msg["game"] for msg in server.messages}, {game})
            finally:
                server.shutdown()
                thread.join(timeout=5)

    # ---------------------------------------------------------------- how a match without a result ends
    def playing(self, game, server, path="direct"):
        a = self.adapter(game, server.server_address[1])
        a.set_text_value("online_name", "Beta")
        a.online_action("login_guest")
        a.online_poll()
        a._online_client.events.put(a._online_client.offer)
        a.online_poll()
        a.online_action("start_match")
        a.online_poll()
        self.start(a, path)
        return a

    def start(self, a, path):
        ticket = SimpleNamespace(match_id="one", role="host", slot=0, fight="0,1,2", path=path, ranked=False,
                                 opponent=dict(name="Other"))
        a._online_client.events.put(dict(t="match_start", ticket=ticket))
        a.online_poll()
        a.online_poll()
        self.assertEqual(a.online_state()["phase"], "playing")

    def status(self, a, **fields):
        Path(a.env["PS2G_CTL_DIR"], "status.json").write_text(json.dumps(dict(match="one", phase="loading", ping=-1, **fields)
                                                                          if "ping" not in fields else
                                                                          dict(match="one", **{"phase": "loading", **fields})))

    def lobby(self, work):
        with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Lobby) as server:
            server.daemon_threads = True
            server.messages, server.relay = [], False
            thread = threading.Thread(target=server.serve_forever, args=(.01,), daemon=True)
            thread.start()
            try:
                work(server)
            finally:
                server.shutdown()
                thread.join(timeout=5)

    def test_the_match_shows_the_netcode_the_game_says_it_uses(self):
        def work(server):
            a = self.playing("tag1", server)
            self.assertEqual(a.env["PS2G_NET_ROLLBACK"], "1")              # the default
            self.assertNotIn("net_row", a.online_state()["match"])        # the game has not said it yet
            self.status(a, frame=1, netcode="rollback", delay=2)
            self.assertTrue(a.online_poll())
            said = lambda: i18n.localize(a.online_state()["match"]["net_row"], "en")
            self.assertEqual(said(), dict(k="Netcode", v="Rollback · 2 frames (33 ms)"))
            self.status(a, frame=2, netcode="delay", delay=1)              # the opponent chose input delay
            a.online_poll()
            self.assertEqual(said()["v"], "Input delay · 1 frame (17 ms)")
            Path(a.env["PS2G_RESULT_FILE"]).write_text(json.dumps(dict(
                match="one", game="tag1", end="finished", match_result_proven=True, rounds=[2, 0], winner=1, frames=9,
                netcode="rollback", delay=2, rollback=dict(corrections=7))))
            for _ in range(4):
                a.online_poll()
            log = Path(a.core.LOG_DIR, "net.log").read_text(encoding="utf-8")
            self.assertTrue(log.startswith("netcode rollback, input delay 2 frames, rollbacks 7\n"), log)
            self.assertIn("end: finished", log)
            self.assertFalse("Beta" in log or "127.0.0.1" in log)
            a.s["netcode"] = "delay"                                       # counts from the next match
            ticket = SimpleNamespace(match_id="two", role="host", slot=0, fight="0,1,2", path="direct")
            self.assertEqual(a._online_game_env(ticket)["PS2G_NET_ROLLBACK"], "0")
            with patch.object(a.core, "choices", return_value=[]):         # a release without the setting
                self.assertNotIn("PS2G_NET_ROLLBACK", a._online_game_env(ticket))
        self.lobby(work)

    def test_a_slow_load_is_no_lost_connection(self):
        """The games hear each other (a ping) long before the fight: no relay is asked for, the match goes on."""
        def work(server):
            a = self.playing("t5ps2", server)
            with patch("openrecomp.adapters.ps2_online.time.monotonic") as clock:
                clock.return_value = 1000.0
                a._online_started_at, a._ps2_watch["moved"] = 1000.0, 1000.0
                self.status(a, frame=1, ping=20)
                a.online_poll()
                a.online_poll()
                self.assertEqual(server.messages[-1]["t"], "started")
                clock.return_value = 1100.0
                a.online_poll()
                self.assertEqual(server.messages[-1]["t"], "started")
                self.status(a, frame=2, ping=20, phase="fight")
                a.online_poll()
                a.online_poll()
                self.assertEqual(server.messages[-1]["t"], "playing")
                self.assertEqual(a.env["PS2G_NET_DELAY"], "auto")
        self.lobby(work)

    def test_no_link_asks_for_the_relay_then_says_so(self):
        for relay in (True, False):
            def work(server):
                server.relay = relay
                a = self.playing("t5ps2" if relay else "tag1", server)
                with patch("openrecomp.adapters.ps2_online.time.monotonic") as clock:
                    clock.return_value = 1000.0
                    a._online_started_at, a._ps2_watch["moved"] = 1000.0, 1000.0
                    self.status(a, frame=0)
                    a.online_poll()
                    clock.return_value = 1039.0
                    a.online_poll()
                    self.assertEqual(server.messages[-1]["t"], "ready")
                    clock.return_value = 1041.0
                    a.online_poll()
                    self.assertEqual(server.messages[-1]["t"], "fallback")
                    if relay:
                        first = a.env["PS2G_CTL_DIR"]
                        a.online_poll()
                        self.start(a, "relay")
                        self.assertNotEqual(a.env["PS2G_CTL_DIR"], first)
                        self.assertEqual([m["t"] for m in server.messages].count("fallback"), 1)
                    else:
                        clock.return_value = 1091.0
                        a.online_poll()
                        a.online_poll()
                        self.assertEqual((server.messages[-1]["t"], server.messages[-1]["reason"]), ("report", "timeout"))
            with self.subTest(relay=relay):
                self.lobby(work)

    def test_a_closed_window_is_reported_without_asking_who_won(self):
        for code, stopped, reason in ((7, False, "quit"), (1, True, "quit"), (3, False, "no_result")):
            def work(server):
                a = self.playing("tag1" if code == 1 else "t5ps2", server)
                a.run._stopped = stopped
                a.run.proc.poll.return_value = a.run.proc.returncode = code
                for _ in range(3):
                    a.online_poll()
                self.assertEqual(server.messages[-1]["reason"], reason)
                self.assertIsNone(server.messages[-1]["winner"])
                self.assertEqual(a.online_state()["phase"], "result_sent")
            with self.subTest(code=code):
                self.lobby(work)
                for folder in ("t5ps2", "tag1"):
                    if (self.home / folder).exists():
                        (self.home / folder).rename(self.home / f"{folder}-{code}")

    def test_only_an_approved_pinned_server_of_the_release_borrows_the_shared_login(self):
        a = self.adapter("t5ps2")
        a._online_init()
        lobby = next(e["host"] for e in json.loads(Path(ps2_online.T4_SERVERS).read_text(encoding="utf-8"))["servers"]
                     if e.get("shared_login") is True)
        a.account_peers = [Mock(online_account_sessions=lambda: [
            dict(host=lobby, name="Player", token="secret", saved=5)])]
        entry = dict(name="Beta", host=lobby, port=7801, tls="pin", fingerprint="ab" * 32)
        cases = ((entry, True), (dict(entry, shared_login=False), False), (dict(entry, tls="off"), False),
                 (dict(entry, fingerprint=""), False), (dict(entry, host="127.0.0.9"), False),
                 (dict(entry, host="127.0.0.9", shared_login=lobby), True))
        for doc, shared in cases:
            with self.subTest(doc=doc):
                (Path(a.root) / "lobby" / "servers.json").write_text(json.dumps(dict(format="t5dr-servers/1", servers=[doc])))
                a._online_fields["online_server"] = "Beta"
                self.assertEqual(bool(a._t4_shared_lookup()), shared)
                a._online_fields["online_server"] = lobby + ":7801"
                self.assertIsNone(a._t4_shared_lookup())
