"""Wine / Proton (Linux, Steam Deck): what the launcher must know there. docs/LINUX_STEAM_DECK.md.

play-on-linux.sh starts the launcher there: linux_start() answers it. Old Tekken 4 releases (before 0.1.7) build with
PowerShell scripts. Windows always has PowerShell; Wine and Proton ship only a stand-in powershell.exe that does not run
scripts. Under Wine the launcher asks PowerShell once whether it answers and otherwise says so (@t4.no_powershell)
instead of starting a script that cannot run. On Windows nothing here starts a process: powershell_works() is True at once.
"""
import ctypes
import os
import subprocess

START = "play-on-linux.sh"

NO_WINDOW = 0x08000000 if os.name == "nt" else 0
PROBE = "Write-Output ('or' + 'ps' + 'ok')"      # the answer is not in the command line itself
_cache = {}


def wine_version(ntdll=None):
    """'10.0' when this process runs under Wine or Proton (ntdll exports wine_get_version only there), else None.
    `ntdll`: a stand-in (tests)."""
    if ntdll is None:
        if "wine" in _cache:
            return _cache["wine"]
        if os.name != "nt":
            _cache["wine"] = None
            return None
    try:
        get = (ntdll or ctypes.WinDLL("ntdll")).wine_get_version
        get.restype = ctypes.c_char_p
        found = (get() or b"?").decode("ascii", "replace")
    except (AttributeError, OSError, ValueError):
        found = None
    if ntdll is None:
        _cache["wine"] = found
    return found


def powershell_works(run=None, wine=None):
    """True when PowerShell can run scripts here. Asked only under Wine (once, 20 s at most); `run`/`wine`: tests."""
    if not (wine if wine is not None else wine_version()):
        return True
    if run is None and "powershell" in _cache:
        return _cache["powershell"]
    try:
        result = (run or subprocess.run)(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", PROBE],
                                         stdin=subprocess.DEVNULL, capture_output=True, text=True, errors="replace",
                                         timeout=20, creationflags=NO_WINDOW)
        works = "orpsok" in (result.stdout or "")
    except (OSError, subprocess.SubprocessError):
        works = False
    if run is None:
        _cache["powershell"] = works
    return works


def fonts():
    """Arial for Windows' message boxes and file window: Proton turns the missing "Segoe UI" into Times New Roman."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, r"Software\Wine\Fonts\Replacements") as key:
        for name in ("Segoe UI", "Segoe UI Light", "Segoe UI Semibold", "Segoe UI Symbol"):
            try:
                now = winreg.QueryValueEx(key, name)[0]
            except OSError:
                now = ""
            if now in ("", "Times New Roman"):
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, "Arial")


def unix_path(path, kernel=None):
    """The Linux name of a file: Wine's own answer, because its drive letters can lead anywhere. None without one."""
    ask = getattr(kernel or ctypes.WinDLL("kernel32"), "wine_get_unix_file_name", None)
    if ask is None:
        return None
    ask.argtypes, ask.restype = [ctypes.c_wchar_p], ctypes.c_void_p
    name = ask(os.path.abspath(path))
    return ctypes.string_at(name).decode("utf-8", "surrogateescape") if name else None


def linux_start(root, run=subprocess.Popen, version=wine_version, set_fonts=fonts, unix=unix_path):
    """Under Wine or Proton: tell play-on-linux.sh that the launcher came up, and keep that script current and startable
    (it is beside the launcher's own folders, which an update exchanges). True there, False on Windows.
    Nothing in here may keep the launcher from opening."""
    if not version():
        return False
    script = os.path.join(root, START)
    for step in (set_fonts, lambda: _mark(root), lambda: _renew(root, script),
                 lambda: _startable(root, unix(script), run)):
        try:
            step()
        except OSError:
            pass
    return True


def _mark(root):
    os.makedirs(os.path.join(root, "logs"), exist_ok=True)
    with open(os.path.join(root, "logs", "linux-opened"), "w"):
        pass


def _renew(root, script):
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "linux", START), "rb") as stream:
        own = stream.read()
    if os.path.isfile(script):
        with open(script, "rb") as stream:
            if stream.read() == own:
                return
    # A running script keeps its old file: bash reads on in it while the new one takes the name.
    with open(script + ".new", "wb") as stream:
        stream.write(own)
    os.replace(script + ".new", script)


def _startable(root, script, run):
    if script:      # its Linux name: a Linux program does not get the current folder of the one that starts it
        run(["start.exe", "/unix", "/bin/chmod", "755", script], cwd=root, stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
