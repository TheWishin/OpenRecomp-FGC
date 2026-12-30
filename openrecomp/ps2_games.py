# SPDX-License-Identifier: MIT
"""Tekken 5 (PS2) and Tekken Tag Tournament: two games on one engine, built on the player's PC from their own disc.

Their tiles need no file in games/: the two manifests are made here. Their releases come from GitHub like the other
games' (game_releases.SOURCES), and each also has a launcher of its own in its folder: the same game either way.

What the launcher knows before a game is installed is only what a tile and a sentence need (PROFILES). Everything
else is read from the game's own folder when it is there (its `games/<id>/profile.json`, build script, player
program and lobby client): openrecomp/adapters/ps2.py.

`t5ps2` is Tekken 5 for the PS2. It is never T5DR (Tekken 5: Dark Resurrection, PS3), which is another game here.
"""
from pathlib import Path

ADAPTER = "ps2"
LANDSCAPES = Path(__file__).with_name("ui") / "assets"

# id -> what a tile, a sentence and a folder search need. `folder` is the release zip's folder name, `stub` the
# start program in it, `serial` the only disc the game is built from, `port` the lobby's default port.
PROFILES = {
    "t5ps2": dict(name="Tekken 5 Rollback", short="Tekken 5 Rollback", subtitle="Tekken 5, PS2 (USA)", numeral="5",
                  accent="#E8A33D", order=22, serial="SLUS-21059", disc="Tekken 5 (USA)", boot="SLUS_210.59",
                  folder="Tekken5Rollback", stub="Tekken 5 Rollback.exe", port=7801, team=1),
    "tag1": dict(name="Tekken Tag Rollback", short="Tekken Tag Rollback", subtitle="Tekken Tag Tournament, PS2 (USA)",
                 numeral="TAG", accent="#4FC3A1", order=24, serial="SLUS-20001", disc="Tekken Tag Tournament (USA)",
                 boot="SLUS_200.01", folder="TekkenTagRollback", stub="Tekken Tag Rollback.exe", port=7811, team=2),
}
GAMES = tuple(PROFILES)


def landscapes():
    """The two landscapes behind the tiles are there. The release has no picture files: its tiles show the number."""
    return all((LANDSCAPES / name).is_file() for name in ("ps2-summit.svg", "ps2-crossing.svg"))


def profile(game_id):
    return PROFILES[game_id]


def is_game(manifest):
    """A manifest of one of the two games (never a player's own file that only names their id)."""
    return isinstance(manifest, dict) and manifest.get("adapter") == ADAPTER and manifest.get("id") in PROFILES


def manifests():
    """The two tiles' manifests, in the shape manifest.validate() gives a launcher file."""
    out = []
    for game_id, p in PROFILES.items():
        out.append(dict(id=game_id, order=p["order"], title=p["name"], subtitle=p["subtitle"], platform="PS2",
                        short=p["short"], numeral=p["numeral"], accent=p["accent"], adapter=ADAPTER,
                        source=f"PS2 ISO ({p['serial']})", locations=[],
                        sections=["play", "online", "build", "settings"]))
    return out
