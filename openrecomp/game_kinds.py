# SPDX-License-Identifier: MIT
"""What the screens ask about a game's kind, in one place (no Qt, no adapter imports).

Tekken 4 was the first game that is installed from its release zip (or folder) and built on the player's PC from
their own disc image. The two PS2 games of ps2_games.py work the same way, so the screens ask `recomp(m)` where they
used to ask "is this Tekken 4?", and take their sentences from `text(m, key)`: Tekken 4's own catalog text for
Tekken 4 (unchanged), the same sentence with the game's name for the others.
"""
from . import i18n

T4 = "t4"
PS2 = "ps2"
RECOMP = (T4, PS2)


def kind(m):
    return m.get("adapter") if isinstance(m, dict) else None


def recomp(m):
    """A game that comes as a release zip or folder plus the player's ISO and is built here (Tekken 4 and its kind)."""
    return kind(m) in RECOMP


def ps2(m):
    return kind(m) == PS2


def return_chord(m):
    """The launcher listens for View + Menu held two seconds while this game runs, and closes it."""
    return kind(m) in RECOMP


def text(m, key, **values):
    """Tekken 4: "@t4.<key>" as before (a message when it has values). The PS2 games: "ps2.<key>" with their name."""
    if kind(m) == T4:
        return i18n.message("t4." + key, **values) if values else "@t4." + key
    return i18n.message("ps2." + key, name=i18n.literal(m["short"]), **values)
