r"""Launcher update drill: what a player on the previous OpenRecomp-FGC release gets when the new one comes out.
Offline only, from release files on this PC. Repository-only tool (docs/RELEASING.md "Update drill").

The previous release's zip is unpacked into a new scratch folder with its own user folders (LOCALAPPDATA, APPDATA,
USERPROFILE, TEMP, OPENRECOMP_HOME); it gets a player's settings, and ITS OWN updater (its own portable Python, its
built-in release key) installs the new release from a stand-in GitHub on 127.0.0.1 (tools/fake_github.py through
the launcher's test hook OPENRECOMP_RELEASES_TEST; no test key: the real signature must hold).

    python -I tools\launcher_update_drill.py --old-dir <old release files> --built <new release files> ^
        --work <new folder> [--stable] [--interrupt] [--plan]

--old-dir   a folder with the previous release's OpenRecomp-vX.Y.Z.zip, SHA256SUMS and SHA256SUMS.sig
--built     make_release.py's output folder (its launcher\ folder is used) or a folder with the same three files
--work      a new or empty folder for this run; everything the drill makes stays inside it
--stable    the new release is served as a normal release (players with Test versions off get it too);
            without it as a pre-release (only Test versions on)
--interrupt before the real update, three cut-off updates: the launcher killed half-way through the download, half-way
            through unpacking, and the update helper killed while it waits for the launcher to quit (apply.lock
            taken, nothing exchanged). After each: the old version is still there, the launcher starts again and is
            alive 25 s later, no lock is left; then the update runs to the end.
--plan      print the target paths and every refusal, change nothing

Safety: it refuses a work folder that exists and is not empty, anything inside the real LocalAppData, Roaming
AppData, Desktop or Downloads folder (as Windows records them: known folders and HKCU's Shell Folders, whatever the
environment says; on Windows it refuses to run when none of them can be read), a work folder inside an OpenRecomp
install or beside one it did not make, and a work folder with Setup's record (OpenRecomp-install.txt) in it or
beside it. It reads HKCU\<UNINSTALL_KEY> and
HKCU\<SETUP_KEY> (read only) before and after the run and fails when anything differs; it prints only "unchanged" or
"changed". It never runs Setup, never uses gh or the network, never starts a game. Exit 0 = every check passed."""
import argparse
import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
INNER = HERE / "launcher_update_drill_inner.py"
FAKE = HERE / "fake_github.py"
REPO = "TheWishin/OpenRecomp-FGC"
RELEASE_KEY_ID = "240b33a1229ca79b"        # the launcher's built-in release key (docs/RELEASE_KEYS.md)
PROGRAM_ITEMS = ("portable", "openrecomp", "games", "docs", "LICENSE", "README.md", "requirements.txt", "run.cmd",
                 "release.json")
UNINSTALL_KEY = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenRecomp-FGC"
SETUP_KEY = r"Software\OpenRecomp-FGC\Setup"
SETUP_RECORD = "OpenRecomp-install.txt"
MARKER = "LAUNCHER-UPDATE-DRILL.txt"
ZIP_NAME = re.compile(r"OpenRecomp-(v\d+\.\d+\.\d+(?:-[0-9A-Za-z.]+)?)\.zip")
SEED = dict(game_prereleases=True, language="de", text_size=110, reduced_motion=True)
ALIVE_AFTER = 25                           # s: a restarted launcher must still run after this
KNOWN_FOLDERS = {                          # SHGetKnownFolderPath ids (Windows expands them with this process's
    "LocalAppData": "{F1B32785-6FBA-4FCF-9D55-7B8E7F157091}",     # USERPROFILE: a redirected environment
    "Roaming AppData": "{3EB685DB-65F9-4CF6-A03A-E3EF65729F3D}",  # makes them fail, hence the registry below)
    "Desktop": "{B4BFCC3A-DB2C-424C-B029-7FE99A87C641}",
    "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
}
SHELL_FOLDERS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\Shell Folders"            # REG_SZ, expanded
USER_SHELL_FOLDERS_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"  # REG_EXPAND_SZ
VOLATILE_ENV_KEY = "Volatile Environment"  # the logon's own USERPROFILE / LOCALAPPDATA / APPDATA
SHELL_FOLDER_VALUES = {"LocalAppData": "Local AppData", "Roaming AppData": "AppData", "Desktop": "Desktop",
                       "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}"}


class Drill:
    def __init__(self):
        self.checks, self.facts, self.known = [], {}, []

    def check(self, name, ok, detail=""):
        self.checks.append(dict(check=name, ok=bool(ok), detail=str(detail)[:600]))
        print(("PASS  " if ok else "FAIL  ") + name + (("  -- " + str(detail)[:300]) if detail else ""), flush=True)
        return bool(ok)

    def gap(self, name, detail):
        """A known gap of the OLD release (its code cannot change any more): listed, not counted as a failure."""
        self.known.append(dict(check=name, detail=str(detail)[:600]))
        print("KNOWN " + name + "  -- " + str(detail)[:300], flush=True)


# ---------------------------------------------------------------------------------------------- arguments, safety
def parse_args(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--old-dir", required=True, help="the previous release's zip, SHA256SUMS, SHA256SUMS.sig")
    ap.add_argument("--built", required=True, help="the new release's files (make_release.py output or its launcher\\)")
    ap.add_argument("--work", required=True, help="a new or empty folder for this run")
    ap.add_argument("--stable", action="store_true", help="serve the new release as a normal release")
    ap.add_argument("--interrupt", action="store_true", help="cut-off updates first, then the real one")
    ap.add_argument("--plan", action="store_true", help="print targets and refusals only")
    return ap.parse_args(argv)


def version_tuple(tag):
    core, _, test = tag.lstrip("v").partition("-")
    identifiers = tuple((0, int(part), "") if part.isdigit() else (1, 0, part)
                        for part in test.split(".")) if test else ()
    return tuple(int(x) for x in core.split(".")) + (0 if test else 1, identifiers)


def release_files(folder):
    """(tag, {"zip", "SHA256SUMS", "SHA256SUMS.sig": path}) of a release folder, or (None, reason)."""
    folder = Path(folder)
    if (folder / "launcher").is_dir():
        folder = folder / "launcher"
    if not folder.is_dir():
        return None, f"{folder} is not a folder"
    zips = [p for p in folder.iterdir() if p.is_file() and ZIP_NAME.fullmatch(p.name)]
    if len(zips) != 1:
        return None, f"{folder} must hold exactly one OpenRecomp-vX.Y.Z.zip (found {len(zips)})"
    files = dict(zip=zips[0], SHA256SUMS=folder / "SHA256SUMS")
    files["SHA256SUMS.sig"] = folder / "SHA256SUMS.sig"
    missing = [n for n, p in files.items() if not p.is_file()]
    if missing:
        return None, f"{folder} has no " + ", ".join(missing)
    return ZIP_NAME.fullmatch(zips[0].name).group(1), files


def _known_folder(guid):
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                    ("Data4", ctypes.c_ubyte * 8)]
    parts = guid.strip("{}").split("-")
    tail = bytes.fromhex(parts[3] + parts[4])
    g = GUID(int(parts[0], 16), int(parts[1], 16), int(parts[2], 16), (ctypes.c_ubyte * 8)(*tail))
    out = ctypes.c_wchar_p()
    shell = ctypes.WinDLL("shell32")
    shell.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(GUID), wintypes.DWORD, wintypes.HANDLE,
                                           ctypes.POINTER(ctypes.c_wchar_p)]
    if shell.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)):
        return None
    try:
        return out.value
    finally:
        ctypes.WinDLL("ole32").CoTaskMemFree(out)


def _read_values(path):
    """{value name: (data, type)} of an HKCU key, read only ({} when it cannot be read)."""
    if os.name != "nt":
        return {}
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ) as key:
            count = winreg.QueryInfoKey(key)[1]
            return {name: (data, kind) for name, data, kind in (winreg.EnumValue(key, i) for i in range(count))}
    except OSError:
        return {}


def expand_with(text, values):
    """%NAME% replaced from `values` only (never from this process's environment); None when a name is unknown."""
    parts = text.split("%")
    if len(parts) % 2 == 0:
        return None
    out = []
    for i, part in enumerate(parts):
        if i % 2 == 0:
            out.append(part)
        else:
            value = {k.upper(): v for k, v in values.items()}.get(part.upper())
            if not value:
                return None
            out.append(value)
    return "".join(out)


def _registry_folders():
    """[(name, path)] from HKCU's Shell Folders (expanded by Windows) and User Shell Folders (expanded here with the
    logon's Volatile Environment, not with this process's environment)."""
    found = []
    shell = _read_values(SHELL_FOLDERS_KEY)
    user_shell = _read_values(USER_SHELL_FOLDERS_KEY)
    logon = {name: data for name, (data, _kind) in _read_values(VOLATILE_ENV_KEY).items() if isinstance(data, str)}
    for name, value in SHELL_FOLDER_VALUES.items():
        data = shell.get(value, (None, None))[0]
        if isinstance(data, str) and data and "%" not in data:
            found.append((name, data))
        data = user_shell.get(value, (None, None))[0]
        if isinstance(data, str) and data:
            data = expand_with(data, logon)
            if data:
                found.append((name, data))
    return found


def windows_user_folders():
    """[(name, path)] of the real player folders as Windows itself records them, whatever this process's environment
    says: the known folders plus HKCU's Shell Folders / User Shell Folders. Empty when none can be read."""
    if os.name != "nt":
        return []
    found = [(name, _known_folder(guid)) for name, guid in KNOWN_FOLDERS.items()]
    return [(name, path) for name, path in found + _registry_folders() if path]


def real_user_folders(environ=None, windows=None):
    """[(name, path)] of the player folders a drill must never touch: what Windows records (windows_user_folders) and
    what this process's environment says."""
    environ = os.environ if environ is None else environ
    found = list(windows_user_folders() if windows is None else windows)
    profile = environ.get("USERPROFILE") or environ.get("HOME")
    found += [("LocalAppData", environ.get("LOCALAPPDATA")), ("Roaming AppData", environ.get("APPDATA"))]
    if profile:
        found += [("Desktop", os.path.join(profile, "Desktop")), ("Downloads", os.path.join(profile, "Downloads"))]
    seen, result = set(), []
    for name, path in found:
        if path:
            p = Path(path).resolve()
            if (name, p) not in seen:
                seen.add((name, p))
                result.append((name, p))
    return result


def within(path, parent):
    path, parent = Path(path), Path(parent)
    return path == parent or parent in path.parents


def is_install(folder):
    """An OpenRecomp program folder (zip or Setup install) or a checkout of the launcher."""
    folder = Path(folder)
    return ((folder / "openrecomp" / "__init__.py").is_file() or (folder / "portable" / "python.exe").is_file()
            or folder.name.lower().endswith(".update"))


def refusals(work, old_dir, built, user_folders, windows_read=True):
    """Every reason not to run (empty = safe). Reads only. windows_read False = Windows did not say where the real
    user folders are (on Windows the drill then cannot know what it must not touch)."""
    reasons = []
    if not windows_read:
        reasons.append("Windows did not say where the real user folders are (known folders and HKCU Shell Folders "
                       "could not be read)")
    work = Path(work).resolve()
    if work.parent == work:
        reasons.append(f"--work {work} is a drive root")
    if work.exists() and not work.is_dir():
        reasons.append(f"--work {work} exists and is not a folder")
    elif work.is_dir() and any(work.iterdir()):
        reasons.append(f"--work {work} exists and is not empty")
    for name, folder in user_folders:
        if within(work, folder):
            reasons.append(f"--work {work} is inside the real {name} folder")
    for folder in (work, *work.parents):
        if is_install(folder):
            reasons.append(f"--work {work} is inside an OpenRecomp install or checkout ({folder})")
    for folder in (work, work.parent):
        if folder.is_dir() and is_install(folder / "OpenRecomp-FGC"):
            reasons.append(f"{folder} holds an OpenRecomp install this drill did not make")
        if (folder / SETUP_RECORD).exists():
            reasons.append(f"{folder} has Setup's record {SETUP_RECORD} (a Setup install's folder)")
    tags = {}
    for flag, folder in (("--old-dir", old_dir), ("--built", built)):
        tag, files = release_files(folder)
        if tag is None:
            reasons.append(f"{flag}: {files}")
            continue
        tags[flag] = tag
        source = Path(files["zip"]).resolve().parent
        if within(source, work) or within(work, source):
            reasons.append(f"{flag} {source} and --work {work} overlap")
    if len(tags) == 2 and version_tuple(tags["--old-dir"]) >= version_tuple(tags["--built"]):
        reasons.append(f"the old release {tags['--old-dir']} is not older than the built {tags['--built']}")
    return reasons


def registry_snapshot():
    """{key path: None (absent) | (values, subkeys)}, read only. Never printed."""
    if os.name != "nt":
        return {}
    import winreg
    snap = {}
    for path in (UNINSTALL_KEY, SETUP_KEY):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_READ) as key:
                subkeys, values, _modified = winreg.QueryInfoKey(key)
                found = sorted((name, repr(data), kind) for name, data, kind in
                               (winreg.EnumValue(key, i) for i in range(values)))
                snap[path] = (found, sorted(winreg.EnumKey(key, i) for i in range(subkeys)))
        except FileNotFoundError:
            snap[path] = None
    return snap


# ---------------------------------------------------------------------------------------------- helpers
def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def sums_ok(files):
    listed = dict(reversed(line.split("  ", 1)) for line in
                  Path(files["SHA256SUMS"]).read_text("ascii").splitlines() if line)
    return listed.get(Path(files["zip"]).name) == sha256(files["zip"])


def unpack(zip_path, dest):
    dest = Path(dest).resolve()
    with zipfile.ZipFile(zip_path) as z:
        for m in z.infolist():
            target = (dest / m.filename).resolve()
            if dest not in target.parents and target != dest:
                raise SystemExit("bad path in the zip: " + m.filename)
        z.extractall(dest)


def child_env(work, base):
    """A player's environment inside --work: own user folders, Windows' own PATH only (no Python, no git)."""
    user = work / "user"
    env = {k: os.environ[k] for k in ("SystemRoot", "SystemDrive", "windir", "ComSpec", "PATHEXT", "ProgramData",
                                      "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE") if k in os.environ}
    system_root = os.environ.get("SystemRoot", r"C:\Windows")
    env.update(PATH=os.path.join(system_root, "System32") + ";" + system_root,
               USERNAME="drill", USERPROFILE=str(user), HOME=str(user), HOMEDRIVE=user.drive,
               HOMEPATH=str(user)[len(user.drive):],
               LOCALAPPDATA=str(user / "AppData" / "Local"), APPDATA=str(user / "AppData" / "Roaming"),
               TEMP=str(user / "AppData" / "Local" / "Temp"), TMP=str(user / "AppData" / "Local" / "Temp"),
               OPENRECOMP_HOME=str(user / "AppData" / "Local" / "OpenRecomp"),     # = the player's default place
               OR_DRILL_SCRATCH=str(work), QT_QPA_PLATFORM="offscreen", OPENRECOMP_UI_SOUND="0",
               OPENRECOMP_NO_GAME_CHECKS="1", OPENRECOMP_RELEASES_TEST=base)
    for key in ("LOCALAPPDATA", "APPDATA", "TEMP", "OPENRECOMP_HOME"):
        os.makedirs(env[key], exist_ok=True)
    return env


def inner_cmd(launcher, *args):
    script = str(INNER)
    return [str(launcher / "portable" / "python.exe"), "-B", "-c",
            "import runpy,sys; sys.argv=[%r]+sys.argv[1:]; runpy.run_path(%r, run_name='__main__')" % (script, script),
            *args]


def inner(launcher, env, log, *args, timeout=1800):
    """The inner script inside the install's own Python; returns its last JSON line (or {error})."""
    r = subprocess.run(inner_cmd(launcher, *args), cwd=str(launcher), env=env, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"\n=== {' '.join(args)} (exit {r.returncode})\n{r.stdout}\n{r.stderr}\n")
    lines = [line for line in r.stdout.splitlines() if line.startswith("{")]
    last = json.loads(lines[-1]) if lines else {}
    if r.returncode or not last.get("done"):
        last.setdefault("error", (r.stderr.strip().splitlines() or ["exit %d" % r.returncode])[-1])
    return last


class Held:
    """An inner command that stops at a point and waits to be killed: its JSON lines as they come."""

    def __init__(self, launcher, env, log, *args):
        self.args, self.log, self.lines = args, log, []
        self.err = open(Path(log).with_name("inner-held.err"), "a", encoding="utf-8")
        self.proc = subprocess.Popen(inner_cmd(launcher, *args), cwd=str(launcher), env=env, stdout=subprocess.PIPE,
                                     stderr=self.err, text=True, encoding="utf-8", errors="replace")
        self.queue = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for line in self.proc.stdout:
            self.queue.put(line)
        self.queue.put(None)

    def wait_for(self, key, timeout=900):
        """The first JSON line with `key` (or None when the command ended or the time ran out)."""
        end = time.time() + timeout
        while time.time() < end:
            try:
                line = self.queue.get(timeout=1)
            except queue.Empty:
                continue
            if line is None:
                return None
            self.lines.append(line.rstrip("\n"))
            if line.startswith("{"):
                value = json.loads(line)
                if key in value:
                    return value
        return None

    def close(self):
        try:
            self.proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            pass
        self.err.close()
        with open(self.log, "a", encoding="utf-8") as f:
            f.write(f"\n=== {' '.join(self.args)} (held, exit {self.proc.returncode})\n" + "\n".join(self.lines) + "\n")


def processes(work):
    """[(pid, command line)] of every process whose program lives under the drill's work folder. A plain string
    compare (no wildcards: [ ] are legal in folder names); a failed listing stops the drill (SystemExit), it never
    reads as 'no process'."""
    prefix = str(work).rstrip("\\") + "\\"
    script = ("$p = '%s'; Get-CimInstance Win32_Process | "
              "? { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($p, [StringComparison]::OrdinalIgnoreCase) } | "
              "%% { '{0}|{1}' -f $_.ProcessId, $_.CommandLine }" % prefix.replace("'", "''"))
    r = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True)
    if r.returncode:
        raise SystemExit("the process list failed (PowerShell exit %d): %s"
                         % (r.returncode, (r.stderr.strip().splitlines() or [""])[-1][:300]))
    return [tuple(line.split("|", 1)) for line in r.stdout.splitlines() if "|" in line]


def kill_all(work, drill=None):
    """Only processes whose program file lies inside --work (the scratch install's Pythons)."""
    try:
        found = processes(work)
    except SystemExit as stop:
        if drill is None:
            raise
        drill.check("the drill's processes could be listed to close them", False, stop)
        return
    for pid, _line in found:
        subprocess.run(["taskkill", "/F", "/T", "/PID", pid], capture_output=True)


def tree(folder, items=None, caches=False):
    """{relative path: sha256}; without Python's caches unless asked."""
    found = {}
    folder = Path(folder)
    for top in (items or [p.name for p in folder.iterdir()]):
        base = folder / top
        paths = [base] if base.is_file() else [p for p in base.rglob("*") if p.is_file()]
        for p in paths:
            if caches or ("__pycache__" not in p.parts and p.suffix != ".pyc"):
                found[p.relative_to(folder).as_posix()] = sha256(p)
    return found


def installed_version(launcher):
    try:
        return json.loads((launcher / "release.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return None                                         # in the middle of the exchange


# ---------------------------------------------------------------------------------------------- the run
def main(argv=None):
    a = parse_args(argv)
    work, old_dir, built = Path(a.work).resolve(), Path(a.old_dir).resolve(), Path(a.built).resolve()
    windows = windows_user_folders()
    folders = real_user_folders(windows=windows)
    old_tag, old_files = release_files(old_dir)
    new_tag, new_files = release_files(built)
    print("target: work folder (everything is made here)  ", work, flush=True)
    print("target: scratch install                         ", work / "install" / "OpenRecomp-FGC")
    print("target: update workspace                        ", work / "install" / "OpenRecomp-FGC.update")
    print("target: scratch user folders                    ", work / "user")
    print("target: report                                  ", work / "report.json")
    print("read:   old release", old_tag or "?", "        ", old_files.get("zip") if old_tag else old_dir)
    print("read:   new release", new_tag or "?", "        ", new_files.get("zip") if new_tag else built)
    print("read:   HKCU\\" + UNINSTALL_KEY + " and HKCU\\" + SETUP_KEY + " (read only, values never printed)")
    print("kills:  only processes whose program file lies inside the work folder", flush=True)
    reasons = refusals(work, old_dir, built, folders, windows_read=bool(windows) or os.name != "nt")
    for reason in reasons:
        print("REFUSED " + reason, flush=True)
    if reasons:
        return 2
    if a.plan:
        print("plan only: nothing was changed", flush=True)
        return 0
    drill = Drill()
    work.mkdir(parents=True, exist_ok=True)
    (work / MARKER).write_text("Made by tools/launcher_update_drill.py; everything in this folder is scratch.\n",
                               encoding="utf-8")
    registry_before = registry_snapshot()
    drill.facts.update(old=old_tag, new=new_tag, stable=a.stable, interrupt=a.interrupt,
                       started=time.strftime("%Y-%m-%d %H:%M:%S"))
    server = []
    try:
        run(a, drill, work, old_tag, old_files, new_tag, new_files, folders, server)
    except SystemExit as stop:
        drill.check("the drill ran to its end", False, stop)
    finally:
        kill_all(work, drill)
        for p in server:
            p.kill()
            p.wait(timeout=30)
        after = registry_snapshot()
        for path in (UNINSTALL_KEY, SETUP_KEY):
            same = registry_before.get(path) == after.get(path)
            print(f"registry HKCU\\{path}: " + ("unchanged" if same else "changed"), flush=True)
            drill.check(f"R the registry key HKCU\\{path} is unchanged", same)
        drill.facts["ok"] = bool(drill.checks) and all(c["ok"] for c in drill.checks)
        (work / "report.json").write_text(json.dumps(dict(facts=drill.facts, checks=drill.checks, known=drill.known),
                                                     indent=1), encoding="utf-8")
        failed = [c["check"] for c in drill.checks if not c["ok"]]
        print("\nLAUNCHER UPDATE DRILL %s %s -> %s%s  (%d checks, %d failed, %d known gaps of %s)  report: %s" % (
            "PASS" if drill.facts["ok"] else "FAIL", old_tag, new_tag, " (interrupted first)" if a.interrupt else "",
            len(drill.checks), len(failed), len(drill.known), old_tag, work / "report.json"), flush=True)
    return 0 if drill.facts["ok"] else 1


def start_server(work, old_tag, old_files, new_tag, new_files, stable, server):
    def listed(files):
        return {Path(files["zip"]).name: str(files["zip"]), "SHA256SUMS": str(files["SHA256SUMS"]),
                "SHA256SUMS.sig": str(files["SHA256SUMS.sig"])}
    spec = {REPO: [dict(tag=old_tag, prerelease="-" in old_tag, files=listed(old_files)),
                   dict(tag=new_tag, prerelease=not stable, files=listed(new_files))]}
    (work / "fake.json").write_text(json.dumps(spec, indent=1), encoding="utf-8")
    server.append(subprocess.Popen([sys.executable, "-I", "-B", str(FAKE), str(work / "fake.json"),
                                    str(work / "fake.port")], stdout=open(work / "fake.log", "w"),
                                   stderr=subprocess.STDOUT))
    for _ in range(600):
        if (work / "fake.port").exists() and (work / "fake.port").read_text().strip():
            return (work / "fake.port").read_text().strip()
        if server[0].poll() is not None:
            break
        time.sleep(0.5)
    raise SystemExit("the stand-in GitHub did not start (fake.log)")


def run(a, drill, work, old_tag, old_files, new_tag, new_files, folders, server):
    check = drill.check
    log = work / "inner.log"
    check(f"0 the old release's zip ({old_tag}) matches its SHA256SUMS", sums_ok(old_files))
    check(f"0 the built release's zip ({new_tag}) matches its SHA256SUMS", sums_ok(new_files))

    # ------------------------------------------------------------------ 1. the player's old launcher
    unpack(old_files["zip"], work / "install")
    launcher = work / "install" / "OpenRecomp-FGC"
    update_dir = launcher.with_name(launcher.name + ".update")
    if not (launcher / "portable" / "python.exe").is_file() or (work / "install" / SETUP_RECORD).exists():
        raise SystemExit("the old zip did not give a zip install with its own Python")
    base = start_server(work, old_tag, old_files, new_tag, new_files, a.stable, server)
    env = child_env(work, base)
    home = Path(env["OPENRECOMP_HOME"])

    i = inner(launcher, env, log, "info")
    check(f"1 the unpacked launcher runs with its own Python and says {old_tag}", i.get("version") == old_tag and
          os.path.normcase(i.get("python", "")).startswith(os.path.normcase(str(launcher))),
          i.get("error") or i.get("version"))
    check("1 it asks the stand-in server on this PC", i.get("api") == base, i.get("api"))
    check(f"1 only the built-in release key is trusted ({RELEASE_KEY_ID})", i.get("keys") == [RELEASE_KEY_ID],
          i.get("keys"))
    old_recovers = bool(i.get("has_release_stale_lock"))
    drill.facts["old_releases_stale_lock"] = old_recovers

    c = inner(launcher, env, log, "check")
    if a.stable:
        check(f"2 a player with Test versions off is offered {new_tag}",
              (c.get("stable_offer") or {}).get("version") == new_tag, c)
    else:
        check("2 a player with Test versions off is offered nothing (pre-release)",
              c.get("done") and c.get("stable_offer") is None, c)
    s = inner(launcher, env, log, "seed", json.dumps(SEED))
    seeded = s.get("config") or {}
    check("2 settings written by the old launcher (Test versions on, language, text size, motion)",
          all(seeded.get(k) == v for k, v in SEED.items()), s.get("error") or seeded)
    (home / "drill-canary").mkdir(exist_ok=True)
    (home / "drill-canary" / "login.bin").write_bytes(os.urandom(4096))
    home_before = tree(home)
    c = inner(launcher, env, log, "check")
    check(f"2 with Test versions on the old launcher is offered {new_tag}",
          (c.get("test_offer") or {}).get("version") == new_tag, c.get("error") or c)
    g = inner(launcher, env, log, "sigcheck")
    check("2 the offered release's signature is valid with the built-in key; a changed checksum file or version is "
          "refused", g.get("signature") == "valid" and g.get("key_id") == RELEASE_KEY_ID
          and g.get("changed_refused") == 2, g)
    check("2 the offered zip is the built one", g.get("zip_digest") == sha256(new_files["zip"]), g.get("zip_digest"))

    # ------------------------------------------------------------------ 3. cut-off updates (--interrupt)
    if a.interrupt:
        interruptions(drill, work, launcher, update_dir, env, log, old_tag, new_tag, old_recovers)

    # ------------------------------------------------------------------ 4. the launcher update itself
    up = inner(launcher, env, log, "update", new_tag)
    check(f"4 the old launcher downloaded, verified and staged {new_tag} and started its update helper",
          up.get("done"), up.get("error") or up)
    deadline, version = time.time() + 300, old_tag
    while up.get("done") and time.time() < deadline:
        version = installed_version(launcher) or version
        if version == new_tag:
            break
        time.sleep(1)
    check(f"4 the program folder now is {new_tag}", version == new_tag, version)
    results = {}
    deadline = time.time() + 150
    while version == new_tag and time.time() < deadline:     # the new launcher confirms after 15 s, then the result
        results = {p.parent.name[:8]: json.loads(p.read_text(encoding="utf-8"))
                   for p in update_dir.glob("*/result.json")}
        if any(r.get("status") == "updated" for r in results.values()):
            break
        time.sleep(2)
    check("4 the helper's result: updated (the new launcher confirmed a healthy start)",
          any(r.get("status") == "updated" and r.get("version") == new_tag for r in results.values()), results)
    time.sleep(10)
    alive = [line for _pid, line in processes(work) if "-m openrecomp" in line]
    check("4 the new launcher is still running 10 s later (started as portable\\pythonw.exe -B -m openrecomp)",
          any("pythonw.exe" in line.lower() for line in alive), alive)
    kill_all(work)
    time.sleep(2)

    # ------------------------------------------------------------------ 5. after the update
    i = inner(launcher, env, log, "info")
    check(f"5 the updated launcher's own Python runs its code and says {new_tag}", i.get("version") == new_tag,
          i.get("error") or i.get("version"))
    after = i.get("config") or {}
    check("5 settings kept (Test versions, language, text size, motion)",
          all(after.get(k) == v for k, v in SEED.items()), after)
    lost = sorted(k for k in seeded if k not in after or after[k] != seeded[k])
    check("5 no setting of the old config changed or disappeared", not lost, lost)
    home_after = tree(home)
    changed = sorted(k for k, v in home_before.items() if home_after.get(k) != v and k != "config.json")
    check("5 the player's other files in the data folder are untouched", not changed, changed)
    with zipfile.ZipFile(new_files["zip"]) as z:
        want = {n[len("OpenRecomp-FGC/"):]: hashlib.sha256(z.read(n)).hexdigest() for n in z.namelist()
                if n.startswith("OpenRecomp-FGC/") and not n.endswith("/")}
    have = tree(launcher, PROGRAM_ITEMS, caches=True)
    diff = sorted(set(want) ^ set(have)) + sorted(k for k in want if k in have and want[k] != have[k])
    check(f"5 the installed program is exactly the signed zip's OpenRecomp-FGC folder ({len(want)} files, nothing "
          f"left of {old_tag})", not diff, diff[:12])
    c = inner(launcher, env, log, "check")
    check("5 the updated launcher is offered nothing further",
          c.get("done") and not c.get("stable_offer") and not c.get("test_offer"), c.get("error") or c)
    stuck = [p.name for p in update_dir.glob("*.lock")]
    check("5 no update lock left", not stuck, stuck)
    drill.facts["update_folders_left"] = sorted(p.name for p in update_dir.iterdir()) if update_dir.is_dir() else []

    texts = []
    for p in (*work.glob("*.log"), *work.glob("*.err")):
        texts.append(p.read_text(encoding="utf-8", errors="replace").casefold())
    hits = sorted({name for name, folder in folders for t in texts if str(folder).casefold() in t})
    check("7 no path of the real user folders in any output", not hits, hits)
    kill_all(work)
    time.sleep(1)
    leftover = processes(work)
    check("7 no process of the drill left", not leftover, leftover)


def restart(drill, work, launcher, env, label):
    """The player starts the launcher again: it must still run ALIVE_AFTER seconds later."""
    with open(work / "launcher-restarts.log", "ab") as f:
        proc = subprocess.Popen([str(launcher / "portable" / "pythonw.exe"), "-B", "-m", "openrecomp"],
                                cwd=str(launcher), env=env, stdout=f, stderr=f)
    time.sleep(ALIVE_AFTER)
    alive = proc.poll() is None
    drill.check(f"{label} the launcher started again and is alive {ALIVE_AFTER} s later", alive,
                "" if alive else f"exit {proc.returncode}")
    kill_all(work)
    try:
        proc.wait(timeout=30)
    except subprocess.TimeoutExpired:
        pass
    time.sleep(1)


def unchanged(drill, launcher, update_dir, old_tag, label, helper=False):
    """The old program is untouched: its version, no backup (nothing moved); before a helper, no helper plan."""
    drill.check(f"{label} the program folder is still {old_tag}", installed_version(launcher) == old_tag,
                installed_version(launcher))
    found = list(update_dir.glob("*/backup")) + ([] if helper else list(update_dir.glob("*/plan.json")))
    drill.check(f"{label} nothing was exchanged (no backup" + ("" if helper else ", no helper plan") + ")",
                not found, [p.parent.name[:8] + "/" + p.name for p in found])


def interruptions(drill, work, launcher, update_dir, env, log, old_tag, new_tag, old_recovers):
    check = drill.check
    lock = update_dir / "apply.lock"
    for label, phase in (("I1", "download"), ("I2", "unpack")):
        held = Held(launcher, env, log, "stage-hold", phase, new_tag)
        h = held.wait_for("held")
        check(f"{label} the update was stopped half-way through its {phase}", h is not None,
              (h or {}).get("held") or held.lines[-1:])
        kill_all(work)
        held.close()
        check(f"{label} no update lock after the launcher was killed mid-{phase}", not lock.exists())
        unchanged(drill, launcher, update_dir, old_tag, label)
        restart(drill, work, launcher, env, label)
        check(f"{label} still {old_tag} and no lock after the restart",
              installed_version(launcher) == old_tag and not lock.exists())

    held = Held(launcher, env, log, "update-hold", new_tag)
    started = held.wait_for("helper_pid")
    pid = str((started or {}).get("helper_pid") or "")
    deadline = time.time() + 120
    while pid and not lock.is_dir() and time.time() < deadline:
        time.sleep(0.2)
    waiting = held.wait_for("held", timeout=30) is not None
    check("I3 the helper started, took apply.lock and waits for the launcher to quit",
          bool(pid) and lock.is_dir() and waiting, started or held.lines[-1:])
    time.sleep(2)
    helper = [line for p, line in processes(work) if p == pid]
    check("I3 the helper is a process inside the scratch install's update folder (--apply)",
          bool(helper) and "--apply" in helper[0], helper)
    if helper:                                      # only the PID just found inside the work folder
        subprocess.run(["taskkill", "/F", "/T", "/PID", pid], capture_output=True)
    time.sleep(2)
    check("I3 the helper is gone after the kill", pid not in [p for p, _line in processes(work)])
    check("I3 apply.lock is left behind by the killed helper", lock.is_dir())
    unchanged(drill, launcher, update_dir, old_tag, "I3", helper=True)
    kill_all(work)                                          # the old launcher (the holding inner Python) quits
    held.close()
    restart(drill, work, launcher, env, "I3")
    check(f"I3 still {old_tag} after the restart", installed_version(launcher) == old_tag,
          installed_version(launcher))
    if old_recovers:
        check("I3 no lock left: the restarted launcher released the dead helper's apply.lock", not lock.exists())
    elif lock.exists():
        drill.gap("I3 the restarted launcher leaves the dead helper's apply.lock",
                  f"{old_tag} has no release_stale_lock (added in v0.1.7); its next update would be refused. "
                  "Done here what docs/UPDATES.md tells such a player: all launcher and helper processes closed, "
                  "the empty apply.lock removed")
        try:
            lock.rmdir()                                    # only an empty folder; the work folder's own
        except OSError as error:
            check("I3 the empty apply.lock could be removed as docs/UPDATES.md says", False, error)
    else:
        check("I3 no lock left after the restart", True)


if __name__ == "__main__":
    sys.exit(main())
