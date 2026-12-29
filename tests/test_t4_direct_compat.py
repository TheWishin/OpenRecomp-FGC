"""OpenRecomp's Tekken 4 direct Host / Join against the Tekken 4 launcher's (tools/net_play.py).

The two launchers start the same game, so a player of each can meet by IP when the values the two GAMES compare
in their HELLO are the same: the port, TEKKEN4_NET_STRICT_HELLO and TEKKEN4_NET_DELAY_MATCH (only "1" turns them on),
TEKKEN4_NET_AUTO_VS (only "0" turns it off; on, the HELLO carries a fingerprint of TEKKEN4_NET_ROUNDS and the
native-name settings TEKKEN4_HUD_NAMES / TEKKEN4_HUD_PLATES), and the build id (both from the same build record).
The delay setting is compared only with DELAY_MATCH on; it is pinned anyway.

Pinned here: the environment OpenRecomp's direct start gives the game (fake core, nothing starts). With
OPENRECOMP_TEST_T4_TREE=<a Tekken 4 checkout> the test also reads that tree's tools/net_play.py as text (ast, no
import, nothing runs) and fails when one of those values differs from the Tekken 4 launcher's default.

Known and left (not compared by the games): TEKKEN4_NET_COALESCE is "0" here and "1" there (how the sender packs
its inputs). A source-test build (core.source_only) gets source_net_profile with TEKKEN4_NET_AUTO_VS "0": such a
build meets the Tekken 4 launcher only with its "Start at VS character select" box unticked.
"""
import ast
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from openrecomp.adapters import t4_online
from openrecomp.adapters.t4 import T4
from openrecomp.adapters.t4_online import DIRECT_CHECKS, source_net_profile
from test_t4_beta_network import Subject
from test_t4_beta_settings import MANIFEST, FakeCore

TREE = "OPENRECOMP_TEST_T4_TREE"
COMPARED = ("TEKKEN4_NET_STRICT_HELLO", "TEKKEN4_NET_DELAY_MATCH", "TEKKEN4_NET_AUTO_VS", "TEKKEN4_NET_ROUNDS",
            "TEKKEN4_HUD_NAMES", "TEKKEN4_HUD_PLATES")
# Inherited from the player's shell or an old session: none of these may reach a direct game.
STRAY = dict(TEKKEN4_NET_AUTO_VS="0", TEKKEN4_NET_ROUNDS="3", TEKKEN4_NET_STRICT_HELLO="1",
             TEKKEN4_NET_DELAY_MATCH="1", TEKKEN4_NET_PORT="7401", TEKKEN4_NET_DELAY="2", TEKKEN4_SOUND="1")


def game_reading(env):
    """What the game makes of an environment, for the values both games compare (runtime/tekken4_net.cpp start(),
    tekken4_rollback_overrides.cpp: AUTO_VS is on unless "0"; tekken4_rounds.h; tekken4_native_names.h)."""
    spec = env.get("TEKKEN4_NET", "")
    return dict(port=spec.rsplit(":", 1)[-1],
                strict_hello=env.get("TEKKEN4_NET_STRICT_HELLO") == "1",
                delay_match=env.get("TEKKEN4_NET_DELAY_MATCH") == "1",
                auto_vs=env.get("TEKKEN4_NET_AUTO_VS") != "0",
                rounds=env.get("TEKKEN4_NET_ROUNDS"),
                hud_names=env.get("TEKKEN4_HUD_NAMES"), hud_plates=env.get("TEKKEN4_HUD_PLATES"),
                delay=env.get("TEKKEN4_NET_DELAY") or "auto")


class OpenRecompDirectEnvironment:
    """OpenRecomp's direct start, end to end without a game: the adapter's extra environment, then the T4 adapter's
    launch environment (inherited TEKKEN4_NET_* removed, beta switches forced off)."""

    def __init__(self, case):
        self.case = case

    def extra(self, role, address="", online_player=None):
        with tempfile.TemporaryDirectory(dir=os.getcwd()) as folder, \
                mock.patch.object(t4_online, "SHIPPED_SERVERS", os.path.join(os.devnull, "servers.json")):
            a = Subject(folder)
            controls = Path(folder) / "controls.ini"
            if online_player is not None:
                from openrecomp.t4_controls_ini import Controls
                model = Controls(str(controls))
                model.set_local_setup("controller_keyboard")
                model.save()
                before = controls.read_bytes()
                a.m["adapter"] = "t4"
                a.controls_set_online_player(online_player)
            a.online_action("mode_direct")
            a.online_action(role)
            if address:
                a.set_text_value("online_address", address)
            verified = dict(paths=("runtime.fixture",), stamps=(("runtime.fixture", 1, 1),),
                            build="0123456789abcdef", checks=dict.fromkeys(DIRECT_CHECKS, True),
                            checked_at=time.monotonic(), run_dir=folder)
            with mock.patch.object(a, "_direct_stamp", side_effect=lambda p: (p, 1, 1)), \
                    mock.patch.object(a, "_online_game_check", return_value=""), \
                    mock.patch.object(a, "_direct_preflight", return_value=verified):
                a.online_action("check")
                a.online_poll()
                a.online_action("start_match")
                a.online_poll()
            self.case.assertEqual(len(a.starts), 1, "the direct start did not reach the game start")
            if online_player is not None:
                self.case.assertEqual(controls.read_bytes(), before, "online selection changed offline routing")
            return dict(a.starts[0])

    def launched(self, role, address="", online_player=None):
        extra = self.extra(role, address, online_player=online_player)
        core = FakeCore()
        with mock.patch("openrecomp.adapters.t4.save_config"), mock.patch("openrecomp.adapters.t4.threading.Thread"), \
                mock.patch.object(core, "game_env", return_value=dict(STRAY)):
            adapter = T4(MANIFEST, {}, "fake-root", core=core)
            adapter.hero = lambda: ""
            adapter._start(extra)
        self.case.assertIsNotNone(core.launched, "the T4 adapter did not launch")
        return extra, core.launched


# ------------------------------------------------------------------------------------- the Tekken 4 launcher's side
def _strings(node):
    """'"A B C".split()' -> ["A", "B", "C"]."""
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "split"
            and isinstance(node.func.value, ast.Constant) and isinstance(node.func.value.value, str)
            and not node.args):
        return node.func.value.value.split()
    return None


def _default(call):
    return next((k.value for k in call.keywords if k.arg == "default"), None)


def read_net_play(text):
    """The Tekken 4 launcher's player profile, read from net_play.py's source (nothing imported or run):
    environment values player_environment() sets by default, and the defaults of -Port, -Delay and -Rounds."""
    tree = ast.parse(text)
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    if "player_environment" not in functions or "parser" not in functions:
        raise ValueError("net_play.py has no player_environment() / parser() any more")
    options = {}
    for node in ast.walk(functions["parser"]):
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "option" and len(node.args) >= 2 \
                and isinstance(node.args[1], ast.Constant):
            default = _default(node)
            options[node.args[1].value] = default.value if isinstance(default, ast.Constant) else default
        if isinstance(node, ast.For) and isinstance(node.iter, ast.Tuple):
            for pair in node.iter.elts:      # for name, default in (("Join", ""), ("Delay", "auto"), ...)
                if isinstance(pair, ast.Tuple) and len(pair.elts) == 2 and all(
                        isinstance(e, ast.Constant) for e in pair.elts):
                    options[pair.elts[0].value] = pair.elts[1].value
    words, env, cleared = {}, {}, set()
    body = functions["player_environment"]
    for node in ast.walk(body):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            names = _strings(node.value)
            if names is not None:
                words[node.targets[0].id] = names
            elif node.targets[0].id == "clear" and isinstance(node.value, ast.SetComp):
                listed = _strings(node.value.generators[0].iter) or []
                cleared |= {"TEKKEN4_NET_" + name for name in listed}
    # Only the profile's own block (if not a.UseInheritedProfile:) holds the defaults; the switches (-NoAutoVs,
    # -Rounds, -Sim) are not defaults.
    profile = next((node for node in body.body if isinstance(node, ast.If)
                    and "UseInheritedProfile" in ast.unparse(node.test)), None)
    if profile is None:
        raise ValueError("net_play.py's player profile block (if not a.UseInheritedProfile) was not found")
    for node in profile.body:
        call = node.value if isinstance(node, ast.Expr) else None
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "update"):
            continue
        for keyword in call.keywords:
            if isinstance(keyword.value, ast.Constant):
                env[keyword.arg] = keyword.value.value
        for arg in call.args:
            if isinstance(arg, ast.DictComp) and isinstance(arg.value, ast.Constant):
                source = arg.generators[0].iter
                names = words.get(source.id) if isinstance(source, ast.Name) else _strings(source)
                prefix = arg.key.left.value if isinstance(arg.key, ast.BinOp) and isinstance(
                    arg.key.left, ast.Constant) else None
                if names is None or prefix is None:
                    raise ValueError("net_play.py: a profile line could not be read: " + ast.unparse(arg))
                env.update({prefix + name: arg.value.value for name in names})
    for name in cleared:
        env.pop(name, None)
    return env, options


def their_reading(text):
    env, options = read_net_play(text)
    for name in ("Port", "Delay", "Rounds"):
        if name not in options:
            raise ValueError("net_play.py: the default of -" + name + " was not found")
    if options["Rounds"] is not None:
        env["TEKKEN4_NET_ROUNDS"] = str(options["Rounds"])
    env["TEKKEN4_NET"] = "host:" + str(options["Port"])
    env["TEKKEN4_NET_DELAY"] = options["Delay"]
    return env, game_reading(env)


class T4DirectEnvironment(unittest.TestCase):
    def setUp(self):
        self.direct = OpenRecompDirectEnvironment(self)

    def test_host_and_join_environment_is_pinned(self):
        for role, address, spec in (("host", "", "host:7400"), ("join", "192.0.2.9", "join:192.0.2.9:7400")):
            with self.subTest(role=role):
                extra, env = self.direct.launched(role, address)
                self.assertEqual(extra["TEKKEN4_NET"], spec)
                self.assertEqual(env["TEKKEN4_NET"], spec)
                self.assertEqual(env["TEKKEN4_NET_DELAY"], "auto")
                self.assertEqual(env["TEKKEN4_NET_STRICT_HELLO"], "0")
                self.assertEqual(env["TEKKEN4_NET_DELAY_MATCH"], "0")
                self.assertEqual(env["TEKKEN4_NET_PORT"], "0")
                self.assertEqual(env["TEKKEN4_NET_COALESCE"], "0")       # known: the Tekken 4 launcher sends "1"
                for name in ("TEKKEN4_NET_AUTO_VS", "TEKKEN4_NET_ROUNDS", "TEKKEN4_HUD_NAMES", "TEKKEN4_HUD_PLATES"):
                    self.assertNotIn(name, env, name)
                self.assertEqual(env["TEKKEN4_SOUND"], "1")             # the player's own settings stay
                self.assertEqual(game_reading(env), dict(port="7400", strict_hello=False, delay_match=False,
                                                         auto_vs=True, rounds=None, hud_names=None, hud_plates=None,
                                                         delay="auto"))

    def test_port_is_the_tekken_4_launchers(self):
        self.assertEqual(t4_online.T4Direct.direct_port, 7400)

    def test_old_local_player_choice_is_not_sent_for_either_direct_role(self):
        for role, address in (("host", ""), ("join", "127.0.0.1")):
            with self.subTest(role=role):
                extra, env = self.direct.launched(role, address, online_player=1)
                self.assertNotIn("TEKKEN4_NET_PAD", extra)
                self.assertNotIn("TEKKEN4_NET_PAD", env)

    def test_source_test_builds_turn_start_at_vs_off(self):
        """Known, left as it is: only a source-test build differs from the Tekken 4 launcher's default."""
        self.assertEqual(source_net_profile({})["TEKKEN4_NET_AUTO_VS"], "0")

    def test_reader_follows_the_launchers_profile(self):
        sample = '''
def parser():
    ap = PlayerParser(description=__doc__)
    for name, default in (("Join", ""), ("Delay", "auto")):
        option(ap, name, default=default)
    option(ap, "Port", type=integer_range(1, 65535), default=7400)
    option(ap, "Rounds", type=integer_range(1, 5), default=None)
    return ap

def player_environment(a, inherited):
    env = dict(inherited)
    if not a.UseInheritedProfile:
        off = "STRICT_HELLO DELAY_MATCH".split()
        env.update({"TEKKEN4_NET_" + name: "0" for name in off})
        env.update({"TEKKEN4_NET_" + name: "1" for name in "TIMESYNC EARLY".split()})
        env.update(TEKKEN4_NET_MAXPRED="8", TEKKEN4_NET_AUTO_VS="1")
        clear = {"TEKKEN4_NET_" + name for name in "SIM ROUNDS".split()}
    if a.NoAutoVs:
        env["TEKKEN4_NET_AUTO_VS"] = "0"
    if a.Rounds is not None:
        env["TEKKEN4_NET_ROUNDS"] = str(a.Rounds)
    return env
'''
        env, reading = their_reading(sample)
        self.assertEqual(env["TEKKEN4_NET_STRICT_HELLO"], "0")
        self.assertEqual(env["TEKKEN4_NET_TIMESYNC"], "1")
        self.assertEqual(env["TEKKEN4_NET_AUTO_VS"], "1")
        self.assertEqual(reading, dict(port="7400", strict_hello=False, delay_match=False, auto_vs=True, rounds=None,
                                       hud_names=None, hud_plates=None, delay="auto"))
        changed, _ = their_reading(sample.replace('default=None)', 'default=3)').replace(
            'TEKKEN4_NET_AUTO_VS="1"', 'TEKKEN4_NET_AUTO_VS="0"'))
        self.assertEqual((game_reading(changed)["rounds"], game_reading(changed)["auto_vs"]), ("3", False))
        with self.assertRaises(ValueError):
            their_reading("def parser():\n    pass\n")


@unittest.skipUnless(os.environ.get(TREE), TREE + " names a Tekken 4 checkout to compare with")
class AgainstTheTekken4Launcher(unittest.TestCase):
    def test_both_games_compare_the_same_values(self):
        path = Path(os.environ[TREE]) / "tools" / "net_play.py"
        self.assertTrue(path.is_file(), str(path) + " is missing")
        theirs_env, theirs = their_reading(path.read_text(encoding="utf-8-sig"))
        for role, address in (("host", ""), ("join", "192.0.2.9")):
            _extra, ours_env = OpenRecompDirectEnvironment(self).launched(role, address)
            ours = game_reading(ours_env)
            with self.subTest(role=role):
                self.assertEqual(ours, theirs, "OpenRecomp's direct game and the Tekken 4 launcher's would refuse "
                                               "each other; theirs: " + repr({k: theirs_env.get(k) for k in COMPARED}))
        print("T4_DIRECT_COMPAT values=%s (coalesce here %s, not compared)" % (
            sorted(theirs.items()), ours_env.get("TEKKEN4_NET_COALESCE")))


if __name__ == "__main__":
    unittest.main()
