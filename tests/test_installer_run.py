"""Real Setup programs with a small made-up bundle, run silently in a test place.

OPENRECOMP_SETUP_TEST_ROOT puts the shortcut folders into the test's folder and the registry entries under
Software\\OpenRecomp-FGC-SetupTest: the shortcuts, the Apps & Features entry and the settings of the person who
runs this are never touched. Needs Visual Studio's C++ tools: set OPENRECOMP_SETUP_BUILD_TEST=1.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import make_installer as mi  # noqa: E402

TEST_KEY = r"Software\OpenRecomp-FGC-SetupTest"
OWN = r"Software\OpenRecomp-FGC\Setup"
APPS = r"Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenRecomp-FGC"
APP = "OpenRecomp-FGC/"


def registry(key, name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def make_bundle(path, version, extra):
    files = {APP + "portable/pythonw.exe": b"MZ not a program " + version.encode(), APP + "portable/python312._pth": b".",
             APP + "openrecomp/app.py": b"print('" + version.encode() + b"')\n" * 900,
             APP + "openrecomp/__init__.py": f'__version__ = "{version}"\n'.encode(),
             APP + "openrecomp/über テ.txt": b"name", APP + "random.dat": os.urandom(300_000)}
    files.update(extra)
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
    return files


@unittest.skipUnless(os.environ.get("OPENRECOMP_SETUP_BUILD_TEST") == "1", "set OPENRECOMP_SETUP_BUILD_TEST=1")
class RunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.base = Path(temp.name)
        cls.real = [registry(OWN, "InstallLocation"), registry(APPS, "InstallLocation"), registry(APPS, "DisplayVersion")]
        cls.files, cls.setup = {}, {}
        for version, extra in (("1.0.0", {APP + "openrecomp/old.py": b"old", APP + "gone/x.py": b"x"}),
                               ("1.1.0", {APP + "openrecomp/new.py": b"new" * 100, "T4/tools/build_game.ps1": b"# t4"})):
            cls.files[version] = make_bundle(cls.base / "b.zip", version, extra)
            facts = mi.make(cls.base / "b.zip", cls.base / version, log=lambda *a: None)
            assert facts["warnings"] == [], facts["warnings"]
            cls.setup[version] = Path(facts["setup"])
        for hook in ("ROOT", "FREE", "ROOM", "CANCEL_AT", "FAIL_AT"):
            assert ("OPENRECOMP_SETUP_TEST_" + hook).encode("utf-16-le") in cls.setup["1.1.0"].read_bytes(), hook

    @classmethod
    def tearDownClass(cls):
        now = [registry(OWN, "InstallLocation"), registry(APPS, "InstallLocation"), registry(APPS, "DisplayVersion")]
        assert now == cls.real, "the real registry entries changed"

    def setUp(self):
        subprocess.run(["reg", "delete", "HKCU\\" + TEST_KEY, "/f"], capture_output=True)
        self.addCleanup(subprocess.run, ["reg", "delete", "HKCU\\" + TEST_KEY, "/f"], capture_output=True)
        self.work = Path(tempfile.mkdtemp(dir=self.base))
        for name in ("root/start menu", "root/desktop", "tmp", "home"):
            (self.work / name).mkdir(parents=True)
        self.folder = self.work / "Spiele äß テスト" / "OpenRecomp"

    def run_setup(self, setup, *args, folder=None, exe=None, **hooks):
        env = dict(os.environ, OPENRECOMP_SETUP_TEST_ROOT=str(self.work / "root"), OPENRECOMP_HOME=str(self.work / "home"),
                   TEMP=str(self.work / "tmp"), TMP=str(self.work / "tmp"))
        env.update({"OPENRECOMP_SETUP_TEST_" + k: str(v) for k, v in hooks.items()})
        cmd = [str(exe or self.setup.get(setup, setup)), "/S", "/log=" + str(self.work / "setup.log")]
        if exe is None:
            cmd += ["/nostart"] + (["/D=" + str(folder or self.folder)] if folder != "default" else [])
        return subprocess.run(cmd + list(args), env=env, timeout=120).returncode

    def log(self):
        return (self.work / "setup.log").read_text(encoding="utf-8-sig")

    def tree(self, folder=None):
        folder = folder or self.folder
        return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()} \
            if folder.exists() else {}

    def check(self, version, folder=None, extra=()):
        tree = self.tree(folder)
        for name, data in self.files[version].items():
            self.assertEqual(tree.get(name), data, name)
        self.assertEqual(set(tree) - set(self.files[version]),
                         {"OpenRecomp-install.txt", mi.UNINSTALL_EXE} | set(extra))
        self.assertIn(f"version={version}\n", tree["OpenRecomp-install.txt"].decode("utf-8"))

    def test_install_update_uninstall(self):
        self.assertEqual(self.run_setup("1.0.0", "/desktop"), 0)
        self.check("1.0.0")
        self.assertTrue((self.work / "root/start menu/OpenRecomp-FGC.lnk").is_file())
        self.assertTrue((self.work / "root/desktop/OpenRecomp-FGC.lnk").is_file())
        self.assertEqual(registry(TEST_KEY + "\\" + APPS, "DisplayVersion"), "1.0.0")
        self.assertEqual(registry(TEST_KEY + "\\" + OWN, "InstallLocation"), str(self.folder))
        (self.folder / "mine.txt").write_text("mine")
        self.assertEqual(self.run_setup("1.1.0", folder=self.work / "other"), 2)       # one install per user
        # the registered folder is the default; a Setup that was ended from outside left its folder behind
        stale, own = self.folder / ".setup-4294967290", self.folder / ".setup-mine"
        for d in (stale / ".old", own):
            d.mkdir(parents=True)
            (d / "x").write_bytes(b"x")
        self.assertEqual(self.run_setup("1.1.0", folder="default"), 0)
        self.assertFalse(stale.exists())
        self.check("1.1.0", extra=("mine.txt", ".setup-mine/x"))
        self.assertFalse((self.folder / "OpenRecomp-FGC/gone").exists())
        self.assertEqual(registry(TEST_KEY + "\\" + APPS, "DisplayVersion"), "1.1.0")
        shutil.rmtree(own)
        self.assertEqual(self.run_setup(None, "/keepsettings", exe=self.folder / mi.UNINSTALL_EXE), 0)
        end = time.time() + 30
        while (self.folder / mi.UNINSTALL_EXE).exists() and time.time() < end:
            time.sleep(0.2)
        self.assertEqual(set(self.tree()), {"mine.txt", "T4/tools/build_game.ps1"})     # a game is never removed
        self.assertIsNone(registry(TEST_KEY + "\\" + OWN, "InstallLocation"))
        self.assertEqual(list((self.work / "root").rglob("*.lnk")), [])

    def test_default_folder_and_no_desktop(self):
        self.assertEqual(self.run_setup("1.1.0", "/nodesktop", folder="default"), 0)
        self.check("1.1.0", self.work / "root/programs/OpenRecomp")
        self.assertEqual(list((self.work / "root/desktop").iterdir()), [])

    def test_damaged_cut_off_or_signed(self):
        self.assertEqual(self.run_setup("1.0.0"), 0)
        before = self.tree()
        good = self.setup["1.1.0"].read_bytes()
        with zipfile.ZipFile(self.setup["1.1.0"]) as z:
            entries = {i.filename: i.header_offset for i in z.infolist()}
        program = entries[mi.LIST_NAME]

        def flip(at):
            data = bytearray(good)
            data[at] ^= 0x20
            return bytes(data)
        bad = {"stored file": flip(entries[APP + "random.dat"] + 2000), "deflated file": flip(entries[APP + "openrecomp/app.py"] + 90),
               "file list": flip(program + 100), "directory": flip(len(good) - 100), "cut off": good[:-50_000],
               "only the program": good[:program], "one byte short": good[:-1]}
        other = self.setup["1.0.0"].read_bytes()
        with zipfile.ZipFile(self.setup["1.0.0"]) as z:
            other = other[:z.infolist()[0].header_offset]
        if len(other) == program:
            bad["archive of another setup"] = other + good[program:]
        for name, data in bad.items():
            with self.subTest(name):
                exe = self.work / "bad.exe"
                exe.write_bytes(data)
                self.assertEqual(self.run_setup(exe), 2)
                self.assertEqual(self.tree(), before)
                self.assertNotIn("not installed", self.log())           # never taken for the uninstaller
        exe = self.work / "signed.exe"
        exe.write_bytes(good + os.urandom(12_000))
        self.assertEqual(self.run_setup(exe), 0)
        self.check("1.1.0")

    def test_disk_cancel_and_running_program(self):
        self.assertEqual(self.run_setup("1.1.0", FREE=60 << 20), 0)         # just enough
        self.check("1.1.0")
        subprocess.run(["reg", "delete", "HKCU\\" + TEST_KEY, "/f"], capture_output=True)
        shutil.rmtree(self.folder)
        for hooks, code in ((dict(FREE=20 << 20), 2), (dict(ROOM=200_000), 2), (dict(CANCEL_AT=4), 1)):
            with self.subTest(hooks):
                self.assertEqual(self.run_setup("1.0.0", **hooks), code)
                self.assertEqual(self.tree(), {})
        self.assertEqual(self.run_setup("1.0.0"), 0)
        before = self.tree()
        for hooks, code in ((dict(FREE=20 << 20), 2), (dict(ROOM=200_000), 2), (dict(CANCEL_AT=4), 1), (dict(FAIL_AT=4), 2)):
            with self.subTest(hooks, update=True):
                self.assertEqual(self.run_setup("1.1.0", **hooks), code)
                self.assertEqual(self.tree(), before)
        # a program of the install still runs
        busy = self.folder / "OpenRecomp-FGC" / "busy.exe"
        shutil.copyfile(Path(os.environ["SystemRoot"]) / "System32" / "ping.exe", busy)
        ping = subprocess.Popen([str(busy), "-n", "60", "127.0.0.1"], stdout=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            time.sleep(0.5)
            self.assertEqual(self.run_setup("1.1.0"), 3)
        finally:
            ping.kill()
            ping.wait()
        busy.unlink()
        self.assertEqual(self.tree(), before)
        self.assertEqual(self.run_setup("1.1.0"), 0)
        self.check("1.1.0")

    def test_a_long_folder_works_or_is_refused_cleanly(self):
        folder = self.work / ("long folder " * 9).strip() / ("name " * 20).strip() / "OpenRecomp"
        code = self.run_setup("1.0.0", folder=folder)
        if code == 0:
            self.check("1.0.0", Path("\\\\?\\" + str(folder)))
        else:                       # Windows without long paths
            self.assertEqual(code, 2)
            self.assertEqual(self.tree(Path("\\\\?\\" + str(folder))), {})
        print("long folder (%d characters): exit %d" % (len(str(folder)), code), file=sys.stderr)


if __name__ == "__main__":
    unittest.main()
