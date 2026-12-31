# SPDX-License-Identifier: MIT
"""The PS2 games' Online page: Tekken 4's lobby flow (t4_online.py) with the lobby client of the game's own folder.

The games' lobby is made from Tekken 4's (their contract), so the flow, the match hand-over and the result file are
T4Online's code. What differs is here: the client is `<game folder>\\lobby\\ps2lobby` (never this launcher's
vendored Tekken 4 client), each game has its own settings file, server list and port, there is no Direct IP mode and
no rematch question inside the game, and the game gets its match as PS2G_ variables from the client's own
`game.py: game_env()`.

The client is loaded under a name of its own per game, so the two games (two folders, or one folder serving both)
never share a module: it must import its own parts relatively, as Tekken 4's client does.
"""
import hashlib
import importlib
import importlib.util
import os
import sys
import tempfile
import time

from .t4_online import T4Online
from .ps2_core import read_json
from .t5_online import SERVERS_FORMAT, entry_tls, readonly_imports
from .. import i18n
from ..manifest import user_dir

PACKAGE = "ps2lobby"
T4_SERVERS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vendor", "servers.json")
# The waits of the game's own launcher (its direct_driver.py), so both sides of a match give up at the same time. The
# game connects first and loads the fight afterwards (20 to 30 s, longer on a slow PC): its ping says whether the two
# games hear each other, never the time until the fight.
LINK_WAIT = 40.0             # s since the game's first status without an answer: ask for the relay
RETRY_WAIT = 8.0             # s for the relay's match to come
LOAD_LIMIT = 90.0            # s to reach the fight while the games do not hear each other
STALL_LIMIT = 150.0          # s without a new frame while they do (the game waits up to 120 s for a slower PC)
END_TEXT = {"peer_quit": "@online.peer_quit", "peer_gone": "@online.peer_timeout", "timeout": "@online.peer_timeout",
            "build_mismatch": "@online.game_build_mismatch"}


def _proven(reader, path, match, game):
    """Older clients also accept a missing proof flag. Only the lockstep engine may score a fight."""
    data = read_json(path)
    if (data.get("end") == "finished" and data.get("match") == match
            and data.get("game", game) == game and data.get("match_result_proven") is True):
        return reader(path, match)


def _server_entries(path):
    """A servers.json as {name: entry}; {} for a missing, damaged or foreign file."""
    entries = {}
    doc = read_json(path)
    servers = doc.get("servers") if doc.get("format") == SERVERS_FORMAT else None
    for entry in servers[:100] if isinstance(servers, list) else []:
        if isinstance(entry, dict) and str(entry.get("host") or "").strip():
            name = str(entry.get("name") or entry.get("host")).strip()[:64]
            entries.pop(name, None)
            entries[name] = entry
    return entries


def _load_package(alias, folder):
    """Import <folder>/ps2lobby as `alias` (its own entry in sys.modules) and return the package."""
    init = os.path.join(folder, PACKAGE, "__init__.py")
    spec = importlib.util.spec_from_file_location(alias, init,
                                                  submodule_search_locations=[os.path.join(folder, PACKAGE)])
    if spec is None or spec.loader is None:
        raise RuntimeError("@online.client_missing")
    module = importlib.util.module_from_spec(spec)
    sys.modules[alias] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(alias, None)
        raise
    return module


class PS2Online(T4Online):
    online_package = PACKAGE
    online_family = "t4"                 # the lobby rules of Tekken 4's lobby (online_family.t4_family)
    online_direct_ip = False             # no Direct IP mode: the lobby is the only way to a match
    online_server_env = ""
    online_rounds = 3                    # casual rounds until the player chooses, as in the game's own launcher

    # ---------------------------------------------------------------- the game's own launcher on this PC
    @property
    def other_launcher_game(self):
        return self.online_game

    def _other_native_logs_in(self):
        return True                      # the same lobby and accounts: one login at a time

    def _other_kick_message(self):
        key = super()._other_kick_message()
        if key == "@other_launcher.kicked_native":
            return i18n.message("other_launcher.kicked_native_game", name=i18n.literal(self.core.profile["name"]))
        return key

    # ---------------------------------------------------------------- where this game's online files are
    def online_cfg_path(self):
        return os.path.join(user_dir(), "online-" + self.online_game + ".json")

    def _online_lobby_dir(self):
        return os.path.join(self.root, "lobby")

    def _online_servers_dir(self):
        return os.path.join(user_dir(), self.online_game + "-online")

    def _online_user_servers_dir(self):
        return self._online_servers_dir()

    def _t4_set_mode(self, mode):
        return None

    def _t4_ingame_offered(self):
        return False                     # the rematch question inside the game is Tekken 4's own

    def _t4_listed_entries(self):
        """Entries of this game's server lists (the release's lobby/servers.json, then the player's), by name."""
        entries = self._t4_release_entries()
        for name, entry in _server_entries(os.path.join(self._online_servers_dir(), "servers.json")).items():
            entries.pop(name, None)
            entries[name] = entry
        return entries

    def _t4_explicit_server(self):
        """OPENRECOMP_PS2_SERVER_<ID> (tests, organizers), else the launcher config's ps2_lobby_server[<id>]."""
        saved = self.config.get("ps2_lobby_server")
        configured = (os.environ.get("OPENRECOMP_PS2_SERVER_" + self.online_game.upper(), "").strip()
                      or str((saved if isinstance(saved, dict) else {}).get(self.online_game) or "").strip())
        return configured[:256]

    def _t4_shared_host(self):
        """The accounts are Tekken 5 DR's and Tekken 4's (one account, ranks per game), so a remembered login of
        those may log in here, by Tekken 4's rule: only at a server of the release's own list that uses TLS, marked
        "shared_login" -- or, while the list says nothing about it, on the machine Tekken 4's list marks so."""
        entry = self._t4_release_entries().get(self._online_fields["online_server"].strip())
        if not entry or entry.get("shared_login") is False or entry_tls(entry) not in ("ca", "pin"):
            return ""
        if entry_tls(entry) == "pin" and not str(entry.get("fingerprint") or "").strip():
            return ""
        host = str(entry.get("host") or "").strip().lower()
        if entry.get("shared_login"):
            return entry["shared_login"].strip().lower() if isinstance(entry["shared_login"], str) else host
        own = _server_entries(T4_SERVERS)
        return host if any(e.get("shared_login") is True and str(e.get("host")).strip().lower() == host
                           for e in own.values()) else ""

    def _t4_release_entries(self):
        return _server_entries(os.path.join(self._online_lobby_dir(), "servers.json"))

    # ---------------------------------------------------------------- the client of the game's own folder
    def _online_import_name(self):
        # A new release may be loaded while the previous client is closing.
        folder = os.path.normcase(os.path.realpath(self._online_lobby_dir()))
        return "_openrecomp_ps2lobby_" + self.online_game + "_" + hashlib.sha256(os.fsencode(folder)).hexdigest()

    def _import_client(self, alias, lobby):
        # profile.py reads this once. Bind it before proto, buildid and client import its constants.
        # Use the same lock that serializes read-only imports across all adapters.
        with readonly_imports():
            previous = os.environ.get("PS2L_GAME")
            os.environ["PS2L_GAME"] = self.online_game
            try:
                if alias not in sys.modules:
                    _load_package(alias, lobby)
                return {name: importlib.import_module(alias + "." + name)
                        for name in ("client", "buildid", "servers", "proto", "game")}
            except Exception:
                for name in list(sys.modules):
                    if name == alias or name.startswith(alias + "."):
                        sys.modules.pop(name, None)
                raise
            finally:
                if previous is None:
                    os.environ.pop("PS2L_GAME", None)
                else:
                    os.environ["PS2L_GAME"] = previous

    def _online_modules(self):
        if not hasattr(self, "_online_api"):
            lobby = self._online_lobby_dir()
            package_root = os.path.normcase(os.path.realpath(os.path.join(lobby, PACKAGE)))

            def local(module):
                origin = getattr(module, "__file__", None)
                try:
                    return (isinstance(origin, str) and os.path.commonpath(
                        (package_root, os.path.normcase(os.path.realpath(origin)))) == package_root)
                except ValueError:
                    return False

            if not os.path.isfile(os.path.join(lobby, PACKAGE, "__init__.py")):
                raise RuntimeError("@online.client_missing")
            alias = self._online_import_name()
            try:
                parts = self._import_client(alias, lobby)
            except Exception:  # noqa: BLE001 -- a client that does not load is a missing client, with its way out
                raise RuntimeError("@online.client_missing") from None
            if not all(local(module) for module in parts.values()):
                raise RuntimeError("@online.client_missing")
            proto = parts["proto"]
            if getattr(proto, "PROTO_VERSION", None) != 1:
                raise RuntimeError("@online.client_missing")
            if getattr(proto, "GAME", None) != self.online_game:
                raise RuntimeError("@online.client_missing")
            if not callable(getattr(parts["game"], "game_env", None)):
                raise RuntimeError("@online.client_missing")
            api = dict(client=parts["client"].LobbyClient, build=parts["buildid"].BuildInfo, servers=parts["servers"],
                       game_env=parts["game"].game_env)
            reader = getattr(parts["game"], "read_game_result", None)
            report = getattr(parts["game"], "game_result_report", None)
            if not callable(reader) or not callable(report) or not all(
                    callable(getattr(parts["game"], name, None)) for name in ("end_report", "read_session", "linked")):
                raise RuntimeError("@online.client_missing")
            api["game_result"] = (lambda path, match: _proven(reader, path, match, self.online_game), report)
            api.update(game_end=parts["game"].end_report, session=parts["game"].read_session, linked=parts["game"].linked)
            hud = getattr(parts["game"], "hud_env", None)
            api["hud_env"] = hud if callable(hud) else None
            for name in ("net_used", "session_data"):        # since the games' first release with rollback
                part = getattr(parts["game"], name, None)
                api[name] = part if callable(part) else None
            self._online_api = api
        return self._online_api

    def _online_build(self, api):
        """The lobby identity: the build's own id file (game\\build_id.txt), read by the client's own code."""
        if not self.ready() or not self.core.build_id():
            raise RuntimeError("@online.build_required")
        try:
            info = api["build"].from_out_dir(self.root, self._t4_release())
            if info.game == self.online_game and info.build_id == self.core.build_id():
                return info
        except (OSError, ValueError):
            raise RuntimeError("@online.build_required") from None
        raise RuntimeError("@online.client_missing")

    def _t4_release(self):
        return self.core.release_version() or "dev"

    def _t4_build_note(self, player):
        if isinstance(player, dict) and not self._online_same_build(player):
            return "@online.game_build_mismatch"

    def fighters(self):
        # The installed client normalizes profile IDs and knows which entries can be selected.
        # Never import an installed package just to draw the shelf.
        if not hasattr(self, "_online_api"):
            return []
        if not hasattr(self, "_ps2_roster"):
            try:
                with readonly_imports():
                    table = importlib.import_module(self._online_import_name() + ".fighters").Table()
                self._ps2_roster = [dict(key=f["key"], name=f["name"], image="") for f in table.selectable()]
            except (ImportError, OSError, AttributeError, KeyError, TypeError, ValueError):
                self._ps2_roster = []
        return list(self._ps2_roster)

    def _valid_pick(self, key):
        if key == "random":
            return True
        parts = key.split("+") if isinstance(key, str) else []
        picks = [k for k in parts if k != "random"]
        return (len(parts) == self.profile["team"] and len(set(picks)) == len(picks)
                and set(picks).issubset({row["key"] for row in self.fighters()}))

    def fighter_label(self, key):
        roster = {f["key"]: f["name"] for f in self.fighters()}
        return " + ".join(roster.get(k, k) for k in (key or "").split("+"))

    def chosen_fighter(self):
        picks = self.config.get("ps2_fighters")
        pick = picks.get(self.online_game) if isinstance(picks, dict) else None
        return pick if self._valid_pick(pick) else "random"

    def set_fighter(self, key):
        if getattr(self, "_online_character_locked", False):
            raise RuntimeError("@online.character_locked")
        if self._valid_pick(key):
            picks = self.config.get("ps2_fighters")
            self.config["ps2_fighters"] = dict(picks if isinstance(picks, dict) else {}, **{self.online_game: key})
            self.config_dirty = True
            self._ps2_keep_fighter()

    FIGHTER_PHASES = ("logged_in", "searching", "result", "result_sent")

    def _ps2_keep_fighter(self):
        """The lobby knows a fighter only as long as the connection lasts, and a challenge, an invite and a room carry
        none: after a new login a player with Bryan saved got a random fighter (players' report, 2026-12-31). So the
        saved one is sent after every login, and after a pick that came while another request was on its way."""
        client = getattr(self, "_online_client", None)
        if (client is None or self._online_busy or self._online_phase not in self.FIGHTER_PHASES
                or not callable(getattr(client, "set_char", None))):
            return
        key = self.chosen_fighter()
        if getattr(client, "openrecomp_fighter", None) == key:
            return

        def work():
            try:
                return client.set_char(key)
            except Exception as error:  # noqa: BLE001 -- a refusal (a ranked set keeps its fighters) stops nothing
                if self._online_transport_error(error):
                    raise
                return None
        client.openrecomp_fighter = key
        self._online_submit("set_char", work)

    def online_poll(self):
        changed = super().online_poll()
        self._ps2_keep_fighter()
        return changed

    def _online_game_check(self):
        """As Tekken 4's, but by this folder's own run lock (ps2.PS2._game_process_running says why)."""
        self._online_reap_owned()
        if getattr(self, "_online_owned_run", None) is not None or self.running() or self.core.in_use():
            return "@online.game_running"
        return "" if self.core.find_runtime(self.s)[0] else "@online.build_required"

    # ---------------------------------------------------------------- lobby -> game
    def _online_game_env(self, ticket):
        if ticket.role not in ("host", "join") or not ticket.fight:
            raise RuntimeError("@online.refused")
        api = self._online_modules()
        self._t4_result_sent, self._t4_result_stop_at = False, None
        self._t4_ingame = None
        # A fresh control directory also isolates a relay retry with the same match id.
        os.makedirs(self.core.LOG_DIR, exist_ok=True)
        self._ps2_session = tempfile.mkdtemp(prefix="match-", dir=self.core.LOG_DIR)
        path = os.path.join(self._ps2_session, "result.json")
        self._t4_result_path = path
        env = dict(api["game_env"](ticket, delay=self.s.get("input_delay", "auto"), result_file=path))
        self._ps2_watch = dict(seen=None, frame=None, moved=time.monotonic(), linked=False, retry_until=None)
        self._ps2_net = {}
        self._online_match.pop("net_row", None)
        if self.core.choices("netcode"):         # the two games agree on one: input delay when either player chose it
            env["PS2G_NET_ROLLBACK"] = "0" if self.s.get("netcode") == "delay" else "1"
        if env.get("PS2G_FIGHT") != ticket.fight or not env.get("PS2G_NET"):
            raise RuntimeError("@online.refused")
        env.update(PS2G_RESULT_FILE=path, PS2G_CTL_DIR=self._ps2_session, PS2G_NET_DIR=self._ps2_session)
        if api.get("hud_env"):
            you = getattr(self, "_t4_you", None) or dict(self._online_me or {}, name=self._online_name)
            for key, value in api["hud_env"](ticket.slot, you, ticket.opponent, True).items():
                env.setdefault(key, value)
        return {str(key): str(value) for key, value in env.items()}

    def _ps2_net_said(self, data):
        """What the game says it plays with (netcode, input delay), for the match page, the result and the report."""
        reader = self._online_modules().get("net_used")
        net = reader(data) if reader else {}
        if not net or net == self._ps2_net:
            return False
        self._ps2_net = net
        frames, ms = net["delay"], f"{net['delay'] * 16.7:.0f}"
        self._online_match["net_row"] = dict(k="@ps2.netcode_used", v=i18n.message(
            "ps2.net_line", netcode="@rollback" if net["netcode"] == "rollback" else "@ps2.netcode_delay",
            delay=i18n.message("ps2.net_frame", ms=ms) if frames == 1
            else i18n.message("ps2.net_frames", count=frames, ms=ms)))
        return True

    def _ps2_net_log(self, end):
        """logs/net.log for the problem report, as the game's own launcher writes it: no names, no addresses."""
        net = self._ps2_net
        delay = f"input delay {net['delay']} frames" if net else "input delay unknown"
        rollbacks = net.get("rollbacks", "unknown" if net.get("netcode") != "delay" else 0)
        try:
            with open(os.path.join(self.core.LOG_DIR, "net.log"), "w", encoding="utf-8") as stream:
                stream.write(f"netcode {net.get('netcode', 'unknown')}, {delay}, rollbacks {rollbacks}\n"
                             f"setting: {self.s.get('netcode', 'delay')}, delay {self.s.get('input_delay', 'auto')}; "
                             f"connection {self._online_ticket.path}, end: {end}\n")
        except OSError:
            pass

    def _online_read_evidence(self):
        status = read_json(os.path.join(self._ps2_session, "status.json"))
        if status.get("match") != self._online_ticket.match_id:
            return
        if self._ps2_net_said(status):
            self._ps2_net_log("running")
        watch, now = self._ps2_watch, time.monotonic()
        if watch["seen"] is None:
            watch["seen"] = now
        if status.get("frame") != watch["frame"]:
            watch["frame"], watch["moved"] = status.get("frame"), now
        if status.get("phase") in ("fight", "round_over", "match_over"):
            self._online_playing = True
        if self._online_playing or self._online_modules()["linked"](status):
            self._online_connected = True
        if type(status.get("frame")) is int:
            self._online_evidence["frames"] = max(self._online_evidence["frames"], status["frame"])

    def _t4_game_result_poll(self):
        sent = getattr(self, "_t4_result_sent", False)
        changed = super()._t4_game_result_poll()
        if getattr(self, "_t4_result_sent", False) and not sent:
            self._ps2_net_end("finished")
        return changed

    def _ps2_net_end(self, end):
        reader = self._online_modules().get("session_data")
        if reader:
            self._ps2_net_said(reader(self._t4_result_path, self._online_ticket.match_id))
        self._ps2_net_log(end)

    def _online_poll_playing(self, changed):
        """The running match, by the rules of the game's own launcher. A finished fight was already reported
        (_t4_game_result_poll); here is everything that ends without one -- it is reported too, never asked."""
        before = self._ps2_net
        self._online_read_evidence()
        changed = changed or self._ps2_net != before
        if getattr(self, "_t4_result_sent", False):
            return changed
        api, now, watch = self._online_modules(), time.monotonic(), self._ps2_watch
        client, ticket = self._online_client, self._online_ticket
        mid = ticket.match_id
        run = self.run
        running = run is not None and run.proc.poll() is None
        _result, end = api["session"](self._t4_result_path, mid)
        for flag, sent, action in ((self._online_connected, "_online_started_sent", "game_started"),
                                   (self._online_playing, "_online_playing_sent", "game_playing")):
            if flag and not getattr(self, sent, False):
                setattr(self, sent, True)
                self._online_submit(action, lambda: getattr(client, action)(mid))
                return True
        if not self._online_connected and not self._online_fallback and ticket.path != "relay" and (
                end == "timeout" or (running and not end and watch["seen"] is not None
                                     and now - watch["seen"] >= LINK_WAIT)):
            self._online_fallback = True
            watch["retry_until"] = now + RETRY_WAIT
            self._online_message = "@online.connection_fallback"
            self._online_submit("nat_fallback", lambda: client.nat_fallback(mid))
            return True
        if watch["retry_until"] is not None and not self._online_playing and now < watch["retry_until"]:
            return changed
        if end:
            return self._ps2_report_end("invalid_result" if end == "finished" else end)
        if not running:
            code = getattr(getattr(run, "proc", None), "returncode", None)
            return self._ps2_report_end("quit" if code == 7 or getattr(run, "_stopped", False) else "no_result")
        if not self._online_playing and (now - watch["moved"] >= STALL_LIMIT if self._online_connected
                                         else now - self._online_started_at >= LOAD_LIMIT):
            return self._ps2_report_end("timeout")
        return changed

    def _ps2_report_end(self, end):
        """A match without a finished fight: the lobby hears why, this game is closed a little later (the opponent's
        may still need its last inputs)."""
        client, mid = self._online_client, self._online_ticket.match_id
        reason = self._online_modules()["game_end"](end)
        self._ps2_net_end(end)
        self._t4_result_sent = True
        self._t4_result_stop_at = time.monotonic() + 5.0
        self._online_result_message = END_TEXT.get(end, "@online.result_sent")
        self._online_submit("result_game", lambda: client.report_result(winner=None, match_id=mid, **reason))
        return True

    def _online_completion(self, action, value, error):
        if action == "nat_fallback" and (error or not value) and not self._online_transport_error(error):
            self._ps2_watch["retry_until"] = 0.0          # no relay for this match: the next poll says how it ended
            return True
        return super()._online_completion(action, value, error)

    def online_state(self):
        state = super().online_state()
        if state.get("message") == "@t4.online_setup_hint":
            state["message"] = i18n.message("ps2.online_setup_hint", name=i18n.literal(self.core.profile["name"]))
        elif state.get("message") == "@t4.lobby_no_server":
            state["message"] = i18n.message("ps2.lobby_no_server", name=i18n.literal(self.core.profile["name"]))
        elif state.get("message") == "@online.logged_in" and (state.get("challenge_preferences") or {}).get("stage_arcade"):
            state["message"] = "@ps2.logged_in_old_games"       # players looked for "Tekken 3" and did not find it
        state["capabilities"].update(direct_available=False, t4_lobby=False, ps2_lobby=True)
        return state
