"""Register the player's T4 install; archives stay in the player's data folder.

The work itself is release_install.py's (shared with the PS2 games); this module says what a T4 release looks like."""
from pathlib import Path

from . import release_install
from ..manifest import user_dir

MAX_ARCHIVE = 8_000_000_000
MAX_UNPACKED = 16_000_000_000
MAX_FILES = 100_000
_BAD_NAME = release_install._BAD_NAME
_DEVICES = release_install._DEVICES

SOURCE_TOOLS = ("tools/build_game.ps1", "tools/iso_extract.py", "tools/net_preflight.ps1")
SOURCE_DIRS = ("config", "runtime", "patches")


def source_root(path):
    """Recognize the source-only test catalog, which has no native launcher."""
    root = Path(path)
    return (all((root / name).is_file() for name in SOURCE_TOOLS)
            and all((root / name).is_dir() for name in SOURCE_DIRS))


def _is_install(root):
    return (root / "launcher" / "t4core.py").is_file() or source_root(root)


class _Layout(release_install.Layout):
    """A T4 release: T4's own launcher core (launcher/t4core.py), or the source-only test catalog. The limits, the
    user folder and the recognizers are read from this module each time, so a test that replaces one is obeyed."""
    game = "t4"
    texts = "t4"

    def limits(self):
        return MAX_ARCHIVE, MAX_UNPACKED, MAX_FILES

    def home(self):
        return user_dir()

    def is_install(self, root):
        return _is_install(root)

    def archive_roots(self, checked):
        roots = {parts[:-2] for entry, parts in checked
                 if not entry.is_dir() and len(parts) in (2, 3) and parts[-2:] == ("launcher", "t4core.py")}
        names = {parts for entry, parts in checked if not entry.is_dir()}
        for parts in names:
            if len(parts) not in (2, 3) or parts[-2:] != ("tools", "build_game.ps1"):
                continue
            prefix = parts[:-2]
            if (all(prefix + tuple(name.split("/")) in names for name in SOURCE_TOOLS)
                    and all(any(name[:len(prefix) + 1] == prefix + (folder,) for name in names)
                            for folder in SOURCE_DIRS)):
                roots.add(prefix)
        return roots


LAYOUT = _Layout()


def root_candidates(path):
    """An install itself, or T4 installs directly inside an enclosing folder."""
    return release_install.root_candidates(LAYOUT, path)


def install_root(path):
    """An install itself, or the sole T4 install directly inside an enclosing folder."""
    return release_install.install_root(LAYOUT, path)


def _members(archive):
    return release_install.members(LAYOUT, archive)


def unpack_install(path):
    """Validate the entire zip before writing, then publish an isolated extraction atomically."""
    return release_install.unpack_install(LAYOUT, path)


def install_source(manifest, config, path):
    """No import or game start here: only validate/register the player's chosen source."""
    return release_install.install_source(LAYOUT, manifest, config, path)
