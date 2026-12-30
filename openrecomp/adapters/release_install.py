# SPDX-License-Identifier: MIT
"""Register a game the player has as a release folder or zip; archives stay in the player's data folder.

The shared part of Tekken 4's install (t4_install.py) and of the PS2 games' (ps2_install.py): a Layout says how one
game's release is recognized and which texts it uses; everything else is the same code -- the whole zip is checked
before anything is written, the extraction is isolated and published with one rename, nothing of the game is
imported or started.
"""
import hashlib
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tempfile
import time
import zipfile

_BAD_NAME = re.compile(r'[<>:"|?*\x00-\x1f\\]')
_DEVICES = {"con", "prn", "aux", "nul", "conin$", "conout$"}
_DEVICES.update(f"{prefix}{n}" for prefix in ("com", "lpt") for n in range(10))
_DEVICES.update(prefix + n for prefix in ("com", "lpt") for n in ("¹", "²", "³"))


class Layout:
    """One game's release: how its folder is recognized, where its zips are unpacked and which texts it speaks."""
    game = ""                   # the folder under <user>/installs
    texts = ""                  # catalog prefix: "@<texts>.zip_invalid", ".zip_too_large", ".install_invalid", ...
    stale_pending_seconds = 0   # > 0: a "pending-*" folder older than this (a cut-off unpack) is removed first

    def text(self, key):
        return "@" + self.texts + "." + key

    def limits(self):
        """(largest archive, largest unpacked size, most files)"""
        raise NotImplementedError

    def home(self):
        """The launcher's user folder (manifest.user_dir())."""
        raise NotImplementedError

    def is_install(self, root):
        raise NotImplementedError

    def archive_roots(self, checked):
        """The folders inside a zip that are an install: a set of path-part tuples ((), ("T4",), ...)."""
        raise NotImplementedError

    def prepare(self, root):
        """Optional checks and migration inside a new, unpublished release."""


def root_candidates(layout, path):
    """An install itself, or installs directly inside an enclosing folder."""
    root = Path(path)
    if layout.is_install(root):
        return [str(root.resolve())]
    if not root.is_dir():
        return []
    return [str(child.resolve()) for child in root.iterdir() if child.is_dir() and layout.is_install(child)]


def install_root(layout, path):
    """An install itself, or the sole install directly inside an enclosing folder."""
    roots = root_candidates(layout, path)
    return roots[0] if len(roots) == 1 else None


def members(layout, archive):
    _max_archive, max_unpacked, max_files = layout.limits()
    entries = archive.infolist()
    if len(entries) > max_files or sum(entry.file_size for entry in entries) > max_unpacked:
        raise ValueError(layout.text("zip_too_large"))
    seen, files, parents, checked = set(), set(), set(), []
    for entry in entries:
        name = entry.filename
        parts = PurePosixPath(name).parts
        mode = entry.external_attr >> 16
        if (not parts or entry.orig_filename != name or name.startswith("/") or "//" in name or "." in name.split("/")
                or any(p in (".", "..") or _BAD_NAME.search(p) or p.endswith((" ", "."))
                       or p.split(".")[0].casefold() in _DEVICES for p in parts)
                or entry.flag_bits & 1 or entry.external_attr & 0x400
                or stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)):
            raise ValueError(layout.text("zip_invalid"))
        key = "/".join(parts).casefold()
        if key in seen or any("/".join(parts[:n]).casefold() in files for n in range(1, len(parts))):
            raise ValueError(layout.text("zip_invalid"))
        if not entry.is_dir() and key in parents:
            raise ValueError(layout.text("zip_invalid"))
        seen.add(key)
        parents.update("/".join(parts[:n]).casefold() for n in range(1, len(parts)))
        if not entry.is_dir():
            files.add(key)
        checked.append((entry, parts))
    roots = layout.archive_roots(checked)
    if len(roots) != 1:
        raise ValueError(layout.text("install_invalid"))
    prefix = next(iter(roots))
    if any(parts[:len(prefix)] != prefix for _entry, parts in checked):
        raise ValueError(layout.text("zip_invalid"))
    return checked, prefix


def _drop_stale_pending(layout, parent):
    """An unpack that was cut off (the launcher closed, a crash, the power) leaves its "pending-*" folder: nothing
    points at it, so an old one only costs disk space. Removed before the next unpack; a young one may be another
    launcher window at work."""
    if not layout.stale_pending_seconds:
        return
    now = time.time()
    try:
        children = list(parent.iterdir())
    except OSError:
        return
    for child in children:
        try:
            if (re.fullmatch(r"pending-[a-z0-9_]{8}", child.name) and child.is_dir()
                    and not child.is_symlink() and not child.is_junction()
                    and now - child.stat().st_mtime > layout.stale_pending_seconds):
                shutil.rmtree(child, ignore_errors=True)
        except OSError:
            continue


def unpack_install(layout, path):
    """Validate the entire zip before writing, then publish an isolated extraction atomically."""
    max_archive, max_unpacked, _max_files = layout.limits()
    path = Path(path)
    if path.stat().st_size > max_archive:
        raise ValueError(layout.text("zip_too_large"))
    with path.open("rb") as source:
        digest = hashlib.file_digest(source, "sha256").hexdigest()
        source.seek(0)
        with zipfile.ZipFile(source) as archive:
            entries, prefix = members(layout, archive)
            parent = Path(layout.home()) / "installs" / layout.game
            parent.mkdir(parents=True, exist_ok=True)
            dest = parent / digest
            if dest.exists() or dest.is_symlink():
                root = dest.joinpath(*prefix)
                if dest.is_symlink() or not layout.is_install(root):
                    raise ValueError(layout.text("install_invalid"))
                return str(root)
            _drop_stale_pending(layout, parent)
            stage = Path(tempfile.mkdtemp(prefix="pending-", dir=parent))
            try:
                written = 0
                for entry, parts in entries:
                    target = stage.joinpath(*parts)
                    if entry.is_dir():
                        target.mkdir(parents=True, exist_ok=True)
                        continue
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(entry) as data, target.open("xb") as out:
                        count = 0
                        while chunk := data.read(1024 * 1024):
                            count += len(chunk)
                            written += len(chunk)
                            if count > entry.file_size or written > max_unpacked:
                                raise ValueError(layout.text("zip_too_large"))
                            out.write(chunk)
                        if count != entry.file_size:
                            raise ValueError(layout.text("zip_invalid"))
                layout.prepare(stage.joinpath(*prefix))
                if dest.exists():
                    raise ValueError(layout.text("install_busy"))
                stage.rename(dest)
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
            return str(dest.joinpath(*prefix))


def install_source(layout, manifest, config, path):
    """No import or game start here: only validate/register the player's chosen source."""
    try:
        if Path(path).is_file() and Path(path).suffix.casefold() == ".zip":
            root = unpack_install(layout, path)
        else:
            root = install_root(layout, path)
        if not root:
            return layout.text("install_invalid")
    except ValueError as error:
        message = str(error)
        return message if message in tuple(layout.text(key) for key in (
            "zip_too_large", "zip_invalid", "install_invalid", "install_busy")) else layout.text("zip_invalid")
    except (OSError, zipfile.BadZipFile, RuntimeError):
        return layout.text("install_failed")
    from ..known_installs import remember
    remember(config, manifest["id"], root, (config.get("roots") or {}).get(manifest["id"]) or "")
    config.setdefault("roots", {})[manifest["id"]] = root
    return "reload"
