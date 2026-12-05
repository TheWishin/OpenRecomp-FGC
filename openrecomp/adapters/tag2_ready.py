"""TAG2 PC that is already on the player's PC: what the install still needs before it can play (read only).

OpenRecomp names, downloads, unpacks and installs nothing of TAG2 (docs/TAG2.md). Nothing here is started:
readiness() only reads files -- whether the install has a built game (TAG2's own record local/native/current.json)
and whether the Microsoft C++ tools TAG2's builder needs (MSVC 14.44+, Windows SDK 10.0.26100+) are in their usual
places. Building stays in TAG2's own launcher.
"""
import json
import os
from pathlib import Path
import re

MSVC_MIN = (14, 44, 0)
SDK_MIN = (10, 0, 26100, 0)


# ------------------------------------------------------------------------------------------------ what is missing
def built(root):
    """TAG2's own record of the built game (local/native/current.json) names an Entrypoint that exists."""
    try:
        with open(Path(root) / "local" / "native" / "current.json", "rb") as stream:
            raw = stream.read(65537)
        record = json.loads(raw.decode("utf-8-sig")) if len(raw) <= 65536 else {}
    except (OSError, ValueError, UnicodeError):
        return False
    entry = record.get("Entrypoint") if isinstance(record, dict) else None
    return isinstance(entry, str) and bool(entry) and os.path.isfile(entry)


def _version(name, pattern):
    return tuple(int(p) for p in name.split(".")) if re.fullmatch(pattern, name) else None


def _msvc_ok(folder):
    v = _version(folder.name, r"14\.\d+\.\d+")
    return (v is not None and v >= MSVC_MIN
            and all((folder / p).is_file() for p in ("include/vcruntime.h", "include/vector", "lib/x64/msvcrt.lib",
                                                     "lib/x64/msvcprt.lib")))


def _sdk_ok(kit):
    include = kit / "Include"
    try:
        names = [p.name for p in include.iterdir() if p.is_dir()]
    except OSError:
        return False
    for name in names:
        v = _version(name, r"10\.0\.\d+\.\d+")
        if (v is not None and v >= SDK_MIN
                and all((include / name / p).is_file() for p in ("um/Windows.h", "ucrt/stdio.h", "shared/sdkddkver.h"))
                and all((kit / "Lib" / name / p).is_file() for p in ("um/x64/kernel32.lib", "ucrt/x64/ucrt.lib"))):
            return True
    return False


def _registry_kits():
    try:
        import winreg
    except ImportError:
        return []
    out = []
    for flags in (getattr(winreg, "KEY_WOW64_64KEY", 0), getattr(winreg, "KEY_WOW64_32KEY", 0)):
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows Kits\Installed Roots", 0,
                                winreg.KEY_READ | flags) as key:
                out.append(Path(winreg.QueryValueEx(key, "KitsRoot10")[0]))
        except OSError:
            pass
    return out


def build_tools(env=None, registry=_registry_kits):
    """True when MSVC 14.44+ and Windows SDK 10.0.26100+ are where TAG2's builder looks first (read only).
    False does not prove they are missing (Visual Studio can live elsewhere): TAG2's own check decides."""
    env = os.environ if env is None else env
    bases = [Path(env.get(k) or d) for k, d in (("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                                                ("ProgramFiles", r"C:\Program Files"))]
    msvc = [Path(env["VCToolsInstallDir"])] if env.get("VCToolsInstallDir") else []
    for base in bases:
        vs = base / "Microsoft Visual Studio"
        try:
            years = [y for y in vs.iterdir() if y.is_dir()]
        except OSError:
            continue
        for year in years:
            try:
                editions = [e for e in year.iterdir() if e.is_dir()]
            except OSError:
                continue
            for edition in editions:
                tools = edition / "VC" / "Tools" / "MSVC"
                try:
                    msvc.extend(t for t in tools.iterdir() if t.is_dir())
                except OSError:
                    pass
    if not any(_msvc_ok(folder) for folder in msvc):
        return False
    kits = ([Path(env["WindowsSdkDir"])] if env.get("WindowsSdkDir") else []) + [b / "Windows Kits" / "10" for b in bases]
    return any(_sdk_ok(kit) for kit in kits + list(registry()))


def readiness(root, *, tools=build_tools):
    """dict(built, tools): tools is None when the game is built (the tools are only needed for a build)."""
    if built(root):
        return dict(built=True, tools=None)
    return dict(built=False, tools=bool(tools()))
