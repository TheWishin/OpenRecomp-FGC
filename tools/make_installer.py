"""Build OpenRecomp-FGC-Setup-<version>.exe from a bundle zip (the one tools/make_test_bundle.ps1 makes).

The setup is our own small Windows program (tools/installer/setup.cpp), compiled here with the MSVC tools of
Visual Studio 2022 Build Tools: no installer framework, no packer, nothing downloaded. It carries the bundle's
OpenRecomp-FGC/ folder (and its T4/ source, when the bundle has one) as an ordinary zip archive behind the
program: "python -m zipfile -l <setup>", 7-Zip and every virus scanner can list and open it file by file. The
archive's first file, OpenRecomp-Setup.txt, names the SHA-256 of every other file, and the program itself holds
the SHA-256 of that list; Setup checks all of it before it places anything. The same program without the archive
is the uninstaller Setup writes into the install folder.

    python tools\\make_installer.py --bundle dist\\openrecomp-fgc-test-....zip [--out dist] [--version 0.1.0]
        [--game t5dr=<folder> --game t4=<folder> --name <Setup file name>]

A full Setup (--game) also carries each game's GitHub release files untouched (its zip, SHA256SUMS,
SHA256SUMS.sig) under bundled-games/<game>/; Setup unpacks them into its staging folder only and lets the
installed launcher install the chosen games with its own release checks (openrecomp/bundled_games.py).

The bundle's own scans (make_test_bundle) stay the gate for its content; this tool refuses the obvious game
file types again and never adds anything but the bundle's files and the uninstaller.
"""
import argparse
import ctypes
import hashlib
import io
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
import zlib

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "tools" / "installer"
LIST_NAME = "OpenRecomp-Setup.txt"       # setup.cpp LIST_NAME
UNINSTALL_EXE = "Uninstall OpenRecomp.exe"
# The launcher's picture in sizes from 16 to 128 pixels, for the Setup and the uninstaller. With the launcher's own icon
# file (one big compressed picture) half of the little uninstaller was picture data, which a virus scanner took for
# hidden content; with only the three smallest sizes another one suspected it. With this file no scanner reports either
# program (0.1.14).
PROGRAM_ICON = SRC / "program.ico"
LAUNCHER = "OpenRecomp-FGC"
GAMES = ("T4",)
MAX_FILES = 60_000                       # a zip without the zip64 extension
MAX_BYTES = 4_000_000_000
# Never in a setup, whatever the bundle says (its own scan is the real gate).
REFUSED_SUFFIXES = (".iso", ".pkg", ".rap", ".elf", ".self", ".sprx", ".bin", ".img", ".rif", ".edat", ".sdat",
                    ".mcd", ".ps2", ".bios", ".key", ".pem")
REFUSED_NAMES = ("eboot.bin", "param.sfo", "slus_203.28")
REQUIRED = (f"{LAUNCHER}/portable/pythonw.exe", f"{LAUNCHER}/portable/python312._pth", f"{LAUNCHER}/openrecomp/app.py")
VERSION_RE = re.compile(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?\Z")
BUNDLE_DIR = "bundled-games"             # setup.cpp GAMES_DIR
BUNDLE_GAMES = ("t5dr", "t4")            # setup.cpp GAME_IDS
BUNDLE_ZIPS = {"t5dr": re.compile(r"T5DR-Online-\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?\.zip\Z"),
               "t4": re.compile(r"OpenRecomp-Tekken4-v\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?\.zip\Z")}


class InstallerError(Exception):
    pass


# ------------------------------------------------------------------------------------------------ payload
def bundle_files(bundle):
    """[(relative path, bytes)] of the launcher and the T4 source in a bundle zip; refuses anything odd."""
    files = []
    seen = set()
    with zipfile.ZipFile(bundle) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_FILES:
            raise InstallerError("The bundle has too many files.")
        for entry in entries:
            name = entry.filename
            if entry.is_dir():
                continue
            parts = PurePosixPath(name).parts
            mode = entry.external_attr >> 16
            if (not parts or name.startswith("/") or "\\" in name or ":" in name
                    or any(p in ("", ".", "..") or p != p.rstrip(". ") for p in parts)
                    or entry.flag_bits & 1 or (mode and (mode & 0o170000) not in (0, 0o100000))):
                raise InstallerError(f"Unexpected path in the bundle: {name!r}")
            if parts[0] not in (LAUNCHER,) + GAMES:
                if len(parts) == 1:
                    continue                    # START_HERE.txt and friends: the setup explains itself
                raise InstallerError(f"Unexpected folder in the bundle: {parts[0]!r}")
            low = name.casefold()
            if low.endswith(REFUSED_SUFFIXES) or PurePosixPath(low).name in REFUSED_NAMES:
                raise InstallerError(f"Refused a game-like file in the bundle: {name!r}")
            if low in seen:
                raise InstallerError(f"Duplicate path in the bundle: {name!r}")
            seen.add(low)
            files.append((name, archive.read(entry)))
    missing = [r for r in REQUIRED if r.casefold() not in seen]
    if missing:
        raise InstallerError("The bundle has no launcher with its portable runtime: missing " + ", ".join(missing))
    return sorted(files, key=lambda item: item[0].casefold())


def game_files(games):
    """[(bundled-games/<game>/<name>, bytes)] for {game: folder with exactly its release zip, SHA256SUMS, .sig}."""
    files = []
    for game, folder in sorted((games or {}).items()):
        if game not in BUNDLE_GAMES:
            raise InstallerError(f"Unknown bundled game {game!r} (expected one of {', '.join(BUNDLE_GAMES)}).")
        names = sorted(p.name for p in Path(folder).iterdir())
        zips = [n for n in names if BUNDLE_ZIPS[game].fullmatch(n)]
        if len(zips) != 1 or set(names) != {zips[0], "SHA256SUMS", "SHA256SUMS.sig"}:
            raise InstallerError(f"{folder}: expected exactly the {game} release zip, SHA256SUMS and SHA256SUMS.sig, "
                                 f"found {names}")
        for name in names:
            files.append((f"{BUNDLE_DIR}/{game}/{name}", (Path(folder) / name).read_bytes()))
    return files


def file_list(files, version, name="OpenRecomp-FGC"):
    """The text of OpenRecomp-Setup.txt: what Setup unpacks, in the archive's order, with every SHA-256."""
    lines = [f"# {name} Setup {version}: the files in this archive and their SHA-256.",
             f"name={name}", f"version={version}", f"files={len(files)}"]
    for path, data in files:
        if "\n" in path or "\r" in path:
            raise InstallerError(f"Unexpected path: {path!r}")
        lines.append(f"{hashlib.sha256(data).hexdigest()}  {path}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def append_archive(setup, files, listing, progress=None):
    """Write the zip archive behind the program; every offset counts from the start of the whole file."""
    unpacked = 0
    with open(setup, "r+b") as out:
        out.seek(0, os.SEEK_END)
        with zipfile.ZipFile(out, "w", allowZip64=False) as archive:
            for index, (path, data) in enumerate([(LIST_NAME, listing)] + files):
                # deflate only where it helps: not for a bundled release zip, pictures or empty files
                packed = (len(zlib.compress(data, 6)) < len(data) * 0.98
                          if data and not path.startswith(BUNDLE_DIR + "/") else False)
                entry = zipfile.ZipInfo(path, (2020, 1, 1, 0, 0, 0))      # the same files: the same archive
                entry.create_system = 0
                entry.external_attr = 0x20
                archive.writestr(entry, data, zipfile.ZIP_DEFLATED if packed else zipfile.ZIP_STORED, 9)
                if index:
                    unpacked += len(data)
                if progress and index % 200 == 0:
                    progress(index, len(files))
        out.seek(0, os.SEEK_END)
        if out.tell() >= MAX_BYTES:
            raise InstallerError("The setup is too large for a zip archive without zip64.")
    fix_checksum(setup)
    return unpacked


def fix_checksum(program):
    """The checksum in the program's header counts the whole file: set it again after the archive was added."""
    old, new = ctypes.c_uint32(), ctypes.c_uint32()
    if ctypes.WinDLL("imagehlp").MapFileAndCheckSumW(str(program), ctypes.byref(old), ctypes.byref(new)):
        raise InstallerError("Could not compute the program's checksum.")
    with open(program, "r+b") as out:
        out.seek(0x3C)
        header = int.from_bytes(out.read(4), "little")
        out.seek(header + 24 + 64)
        out.write(new.value.to_bytes(4, "little"))


def parse_setup(setup):
    """(header, [(path, bytes)]) of a Setup program (or of the bytes of one) after the checks Setup itself makes."""
    source = io.BytesIO(setup) if isinstance(setup, (bytes, bytearray)) else setup
    try:
        with zipfile.ZipFile(source) as archive:
            entries = archive.infolist()
            if not entries or entries[0].filename != LIST_NAME:
                raise InstallerError("not a setup: its archive does not begin with " + LIST_NAME)
            listing = archive.read(entries[0])
            files = [(entry.filename, archive.read(entry)) for entry in entries[1:]]
            start = entries[0].header_offset
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as error:
        raise InstallerError(f"damaged setup: {error}") from None
    header, sums = {}, []
    for line in listing.decode("utf-8").splitlines():
        if re.match(r"[0-9a-f]{64}  ", line):
            sums.append((line[66:], line[:64]))
        elif "=" in line and not line.startswith("#"):
            header.update([line.split("=", 1)])
    if sums != [(path, hashlib.sha256(data).hexdigest()) for path, data in files] or header.get("files") != str(len(files)):
        raise InstallerError("the setup's files are not the ones in its list (checksum mismatch)")
    if start:                   # an archive alone (tests) has no program in front
        program = bytes(setup[:start]) if isinstance(setup, (bytes, bytearray)) else Path(setup).open("rb").read(start)
        if hashlib.sha256(listing).hexdigest().encode("ascii") not in program:
            raise InstallerError("the program does not belong to its file list (checksum mismatch)")
    return header, files


# ------------------------------------------------------------------------------------------------ compiling
def vcvars():
    vswhere = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not vswhere.is_file():
        raise InstallerError("vswhere.exe not found: install Visual Studio 2022 Build Tools (C++).")
    found = subprocess.run([str(vswhere), "-latest", "-products", "*", "-requires",
                            "Microsoft.VisualStudio.Component.VC.Tools.x86.x64", "-property", "installationPath"],
                           capture_output=True, text=True, check=False).stdout.strip().splitlines()
    for base in found:
        bat = Path(base) / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
        if bat.is_file():
            return bat
    raise InstallerError("No MSVC x64 tools found (Visual Studio 2022 Build Tools, Desktop development with C++).")


RC = """#include <winver.h>
1 ICON "{icon}"
1 24 "{manifest}"
{setup}
VS_VERSION_INFO VERSIONINFO
 FILEVERSION {v1},{v2},{v3},0
 PRODUCTVERSION {v1},{v2},{v3},0
 FILEFLAGSMASK 0x3fL
 FILEFLAGS 0x0L
 FILEOS VOS_NT_WINDOWS32
 FILETYPE VFT_APP
 FILESUBTYPE 0x0L
BEGIN
  BLOCK "StringFileInfo"
  BEGIN
    BLOCK "040904b0"
    BEGIN
      VALUE "CompanyName", "OpenRecomp-FGC project"
      VALUE "FileDescription", "{description}"
      VALUE "FileVersion", "{version}"
      VALUE "InternalName", "{internal}"
      VALUE "LegalCopyright", "MIT licence. Contains no game data."
      VALUE "OriginalFilename", "{filename}"
      VALUE "ProductName", "OpenRecomp-FGC"
      VALUE "ProductVersion", "{version}"
    END
  END
  BLOCK "VarFileInfo"
  BEGIN
    VALUE "Translation", 0x409, 1200
  END
END
"""


def compile_program(work, out, version, *, listing=None, description, filename, icon):
    """setup.cpp -> out (.exe). With listing (file_list): the Setup (append_archive follows), else the uninstaller."""
    work = Path(work)
    nums = (re.findall(r"\d+", version.split("-")[0]) + ["0", "0", "0"])[:3]
    manifest = work / "setup.manifest"
    manifest.write_bytes((SRC / "setup.manifest").read_bytes().replace(b"\r\n", b"\n"))
    rc = work / (out.stem.replace(" ", "_") + ".rc")
    slash = lambda p: str(p).replace("\\", "/")  # noqa: E731
    mark = work / "setup.mark"
    if listing is not None:
        mark.write_bytes(hashlib.sha256(listing).hexdigest().encode("ascii") + b"\n")
    rc.write_text(RC.format(icon=slash(icon), manifest=slash(manifest),
                            setup=f'SETUP RCDATA "{slash(mark)}"' if listing is not None else "",
                            v1=nums[0], v2=nums[1], v3=nums[2], version=version, description=description,
                            internal=out.stem, filename=filename), encoding="utf-8")
    res = rc.with_suffix(".res")
    obj = work / "setup.obj"
    built = work / ("linked_" + out.stem.replace(" ", "_") + ".exe")
    # /Brepro: the same source gives the same bytes, so the file a virus scan saw is the file that ships.
    # The uninstaller carries only its own half: with the unpacking code but nothing to unpack, two scanners took it
    # for a program that hides something (0.1.13). C4505 = the functions left out.
    only = "/DUNINSTALL_ONLY /wd4505 " if listing is None else ""
    cmd = (f'call "{vcvars()}" >nul && rc.exe /nologo /fo "{res}" "{rc}" && '
           f'cl.exe /nologo /c /O2 /MT /GS /guard:cf /Brepro /W4 /EHsc /std:c++17 /utf-8 /DUNICODE /D_UNICODE {only}'
           f'"{SRC / "setup.cpp"}" /Fo"{obj}" && '
           f'link.exe /nologo /OUT:"{built}" /SUBSYSTEM:WINDOWS /MANIFEST:NO /INCREMENTAL:NO /DYNAMICBASE '
           f'/NXCOMPAT /GUARD:CF /RELEASE /Brepro /OPT:REF /OPT:ICF "{obj}" "{res}"')
    result = subprocess.run(cmd, shell=True, capture_output=True, text=True, errors="replace", check=False)
    if result.returncode != 0 or not built.is_file():
        raise InstallerError("Compiling the setup failed:\n" + result.stdout + result.stderr)
    warnings = [line for line in result.stdout.splitlines() if ": warning " in line]
    shutil.copy2(built, out)
    return warnings


def bundle_version(files):
    text = next((data.decode("utf-8") for path, data in files if path == f"{LAUNCHER}/openrecomp/__init__.py"), "")
    match = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    return match.group(1) if match else "0.0.0"


def make(bundle, out_dir, version=None, log=print, games=None, name=None):
    """games: {game: release folder} for a full Setup; name: the Setup's file name (default the launcher-only one)."""
    files = bundle_files(bundle) + game_files(games)
    version = version or bundle_version(files)
    if not VERSION_RE.match(version):
        raise InstallerError(f"--version {version!r}: expected MAJOR.MINOR.PATCH")
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    setup = out_dir / (name or f"OpenRecomp-FGC-Setup-{version}.exe")
    with tempfile.TemporaryDirectory(prefix="orsetup-") as work:
        work = Path(work)
        uninstaller = work / "Uninstall_OpenRecomp.exe"
        warnings = compile_program(work, uninstaller, version, description="OpenRecomp-FGC Uninstall",
                                   filename=UNINSTALL_EXE, icon=PROGRAM_ICON)
        files.append((UNINSTALL_EXE, uninstaller.read_bytes()))
        files.sort(key=lambda item: item[0].casefold())
        log(f"packing {len(files)} files...")
        listing = file_list(files, version)
        warnings += compile_program(work, setup, version, listing=listing, description="OpenRecomp-FGC Setup",
                                    filename=setup.name, icon=PROGRAM_ICON)
        program = setup.stat().st_size
        unpacked = append_archive(setup, files, listing, progress=lambda i, n: log(f"  {i}/{n}"))
    digest = hashlib.sha256(setup.read_bytes()).hexdigest()
    (out_dir / (setup.name + ".sha256")).write_text(f"{digest} *{setup.name}\n", encoding="ascii")
    facts = dict(setup=str(setup), version=version, files=len(files), unpacked_bytes=unpacked,
                 payload_bytes=setup.stat().st_size - program, setup_bytes=setup.stat().st_size, sha256=digest,
                 t4=any(path.startswith("T4/") for path, _ in files), warnings=warnings,
                 games=sorted({path.split("/")[1] for path, _ in files if path.startswith(BUNDLE_DIR + "/")}))
    for key, value in facts.items():
        log(f"{key}: {value}")
    return facts


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--bundle", required=True, help="the bundle zip (OpenRecomp-FGC/ and optional T4/)")
    parser.add_argument("--out", default=str(ROOT / "dist"))
    parser.add_argument("--version", default=None, help="default: the launcher's __version__ in the bundle")
    parser.add_argument("--game", action="append", default=[], metavar="GAME=FOLDER",
                        help="a full Setup: that game's release files (zip, SHA256SUMS, SHA256SUMS.sig)")
    parser.add_argument("--name", default=None, help="the Setup's file name")
    args = parser.parse_args(argv)
    try:
        games = dict(item.split("=", 1) for item in args.game)
        make(args.bundle, args.out, args.version, games=games, name=args.name)
    except (InstallerError, OSError, ValueError, zipfile.BadZipFile) as error:
        print(f"make_installer: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
