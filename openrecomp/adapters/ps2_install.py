# SPDX-License-Identifier: MIT
"""Add or update a PS2 game from its release zip or folder (the same code as Tekken 4's: release_install.py).

An update is a new folder: the new release is unpacked and checked completely before anything points at it, so a
launcher closed in the middle, a crash or a power cut leaves the old version working. Only a new extraction gets
copies of the player's saves. Selecting an existing folder never changes its contents.
"""
import json
import os
from pathlib import Path
import shutil

from . import release_install
from .base import expand_locations
from .. import ps2_games, safety
from ..manifest import user_dir

MAX_ARCHIVE = 4_000_000_000
MAX_UNPACKED = 12_000_000_000
MAX_FILES = 100_000
MARKERS = (("tools", "player", "build_game.py"),)
RELEASE_FILES = MARKERS + (("python", "python.exe"), ("bin", "runtime", "ps2play.exe"))


def _is_install(game, root):
    root = Path(root)
    if not all(root.joinpath(*parts).is_file() for parts in MARKERS):
        return False
    try:
        with (root / "games" / game / "profile.json").open(encoding="utf-8") as stream:
            profile = json.load(stream)
    except (OSError, ValueError):
        return False
    return isinstance(profile, dict) and profile.get("id") == game


class Layout(release_install.Layout):
    """A release of one PS2 game: its profile (games/<id>/profile.json) and the build script."""
    texts = "ps2"
    stale_pending_seconds = 15 * 60      # a cut-off unpack older than this is removed before the next one

    def __init__(self, game, previous=None):
        self.game = game
        self.previous = previous

    def limits(self):
        return MAX_ARCHIVE, MAX_UNPACKED, MAX_FILES

    def home(self):
        return user_dir()

    def is_install(self, root):
        return _is_install(self.game, root)

    def archive_roots(self, checked):
        names = {parts for entry, parts in checked if not entry.is_dir()}
        tail = ("games", self.game, "profile.json")
        roots = set()
        for parts in names:
            if len(parts) in (3, 4) and parts[-3:] == tail:
                prefix = parts[:-3]
                if all(prefix + marker in names for marker in RELEASE_FILES):
                    roots.add(prefix)
        return roots

    def prepare(self, root):
        if not self.is_install(root):
            raise ValueError(self.text("install_invalid"))
        if self.previous:
            carry_saves(Path(self.previous) / "save", root / "save")
            settings = Path(self.previous) / "launcher" / "settings.json"      # its own launcher's, and ours
            if settings.is_file() and not settings.is_symlink() and (root / "launcher").is_dir():
                shutil.copy2(settings, root / "launcher" / "settings.json")


def layout(game):
    return Layout(game)


def default_root(game):
    """The game's folder beside the launcher's program folder (a test run: the sandbox's)."""
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    return os.path.join(safety.launcher_parent(here), ps2_games.profile(game)["folder"])


def install_root(game, path):
    return release_install.install_root(layout(game), path)


def root_candidates(game, path):
    return release_install.root_candidates(layout(game), path)


def find_root(manifest, config):
    """ONE folder for Play, Build and Online. The folder the player chose is the only one used when it is set;
    without a choice: the manifest's folders, then the game's folder beside this launcher."""
    game = manifest["id"]
    chosen = (config.get("roots") or {}).get(game)
    if chosen:
        return install_root(game, chosen) if isinstance(chosen, str) else None
    for path in expand_locations(manifest.get("locations", [])) + [default_root(game)]:
        root = install_root(game, path)
        if root:
            return root
    return None


def configured_problem(manifest, config):
    """The chosen folder, when it is set but is not an install of this game ("" otherwise)."""
    chosen = (config.get("roots") or {}).get(manifest["id"])
    return chosen if isinstance(chosen, str) and chosen and not install_root(manifest["id"], chosen) else ""


def carry_saves(source, target):
    """A failed copy aborts the update. The source and the previously registered release stay intact."""
    if not source.is_dir() or source.is_symlink() or source.is_junction():
        return
    for item in source.iterdir():
        if item.is_symlink() or item.is_junction() or item.name.endswith((".tmp", ".lock")):
            continue
        dest = target / item.name
        if item.is_dir():
            carry_saves(item, dest)
        elif item.is_file():
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dest)


def install_source(manifest, config, path):
    """Validate and register the chosen release folder or zip ("reload" when it is now the game's folder)."""
    if not ps2_games.is_game(manifest):
        return "@ps2.install_invalid"
    release = Layout(manifest["id"], find_root(manifest, config))
    return release_install.install_source(release, manifest, config, path)
