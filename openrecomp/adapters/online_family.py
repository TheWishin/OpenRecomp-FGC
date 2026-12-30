# SPDX-License-Identifier: MIT
"""Which lobby rules a game's online side follows.

Tekken 4's lobby (its own server, rounds chosen per challenge, no T5DR feature modules) is also the model of the
PS2 games' lobby (made from it), so they answer as Tekken 4 does wherever the lobby code asks "is this Tekken 4?".
"""


def t4_family(owner):
    return getattr(owner, "online_game", None) == "t4" or getattr(owner, "online_family", None) == "t4"
