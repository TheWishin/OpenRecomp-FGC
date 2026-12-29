"""tools/launcher_update_drill.py: arguments, release folders and every refusal; the inner script's own guard; the
stand-in GitHub on 127.0.0.1. Nothing here unpacks a release, starts a launcher or touches the registry for writing."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
SPEC = importlib.util.spec_from_file_location("launcher_update_drill", TOOLS / "launcher_update_drill.py")
drill = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(drill)


def release(folder, tag, launcher_sub=False):
    folder = Path(folder) / "launcher" if launcher_sub else Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for name in (f"OpenRecomp-{tag}.zip", "SHA256SUMS", "SHA256SUMS.sig"):
        (folder / name).write_bytes(b"x")
    return folder


def real_shell_folder(test, value):
    """These integration checks need an actual Windows user registry, absent in restricted test sessions."""
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, drill.SHELL_FOLDERS_KEY, 0, winreg.KEY_READ) as key:
            return winreg.QueryValueEx(key, value)[0]
    except (FileNotFoundError, PermissionError):
        test.skipTest("Windows HKCU Shell Folders unavailable; real user-folder protection was not verified")


class Base(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.old = release(self.root / "old", "v0.1.8")
        self.built = self.root / "built"
        release(self.built, "v0.1.9", launcher_sub=True)
        self.work = self.root / "runs" / "drill"

    def refused(self, work=None, old=None, built=None, folders=()):
        return drill.refusals(work or self.work, old or self.old, built or self.built, list(folders))


class ArgumentTests(Base):
    def test_old_built_and_work_are_required(self):
        for missing in ("--old-dir", "--built", "--work"):
            argv = {"--old-dir": "a", "--built": "b", "--work": "c"}
            argv.pop(missing)
            with self.subTest(missing=missing), contextlib.redirect_stderr(io.StringIO()), \
                    self.assertRaises(SystemExit):
                drill.parse_args([x for kv in argv.items() for x in kv])

    def test_switches(self):
        a = drill.parse_args(["--old-dir", "a", "--built", "b", "--work", "c", "--stable", "--interrupt"])
        self.assertEqual((a.old_dir, a.built, a.work, a.stable, a.interrupt, a.plan), ("a", "b", "c", True, True, False))
        a = drill.parse_args(["--old-dir", "a", "--built", "b", "--work", "c"])
        self.assertEqual((a.stable, a.interrupt), (False, False))

    def test_no_github_switches_left(self):
        text = (TOOLS / "launcher_update_drill.py").read_text(encoding="utf-8")
        for word in ("--tag", "--t4", "--local", "--cache", '"gh"', "api.github.com"):
            self.assertNotIn(word, text)

    def test_versions_in_order(self):
        order = ["v0.1.6", "v0.1.8", "v0.1.9-rc1", "v0.1.9", "v0.1.10-beta.2",
                 "v0.1.10-beta.10", "v0.1.10-rc.1", "v0.1.10"]
        self.assertEqual(sorted(reversed(order), key=drill.version_tuple), order)

    def test_release_folders(self):
        tag, files = drill.release_files(self.built)            # make_release.py's output: its launcher\ folder
        self.assertEqual(tag, "v0.1.9")
        self.assertEqual(Path(files["zip"]).name, "OpenRecomp-v0.1.9.zip")
        self.assertEqual(drill.release_files(self.old)[0], "v0.1.8")   # a flat folder of the three files
        (self.old / "SHA256SUMS.sig").unlink()
        tag, reason = drill.release_files(self.old)
        self.assertIsNone(tag)
        self.assertIn("SHA256SUMS.sig", reason)
        two = release(self.root / "two", "v0.1.8")
        (two / "OpenRecomp-v0.1.7.zip").write_bytes(b"x")
        self.assertIsNone(drill.release_files(two)[0])
        self.assertIsNone(drill.release_files(self.root / "missing")[0])

    def test_no_private_paths_in_the_tools(self):
        for name in ("launcher_update_drill.py", "launcher_update_drill_inner.py", "fake_github.py"):
            text = (TOOLS / name).read_text(encoding="utf-8").casefold()
            for word in ("tommy", "t4-night", "night-1205", "c:\\users\\", "d:\\"):
                self.assertNotIn(word, text, name)


class RefusalTests(Base):
    def test_a_new_folder_is_fine(self):
        self.assertEqual(self.refused(), [])
        self.work.mkdir(parents=True)                           # an empty one too
        self.assertEqual(self.refused(), [])

    def test_a_folder_that_is_not_empty(self):
        self.work.mkdir(parents=True)
        (self.work / "something.txt").write_text("x")
        self.assertTrue(any("not empty" in r for r in self.refused()))

    def test_a_file(self):
        self.work.parent.mkdir(parents=True)
        self.work.write_text("x")
        self.assertTrue(any("not a folder" in r for r in self.refused()))

    def test_a_drive_root(self):
        self.assertTrue(any("drive root" in r for r in self.refused(work=Path(self.root.anchor))))

    def test_inside_the_real_user_folders(self):
        for name in ("LocalAppData", "Roaming AppData", "Desktop", "Downloads"):
            with self.subTest(name=name):
                reasons = self.refused(folders=[(name, self.root / "runs")])
                self.assertTrue(any(f"inside the real {name} folder" in r for r in reasons), reasons)
                self.assertTrue(self.refused(folders=[(name, self.work)]))

    def test_the_real_folders_come_from_windows_not_only_the_environment(self):
        if os.name == "nt":
            for value in drill.SHELL_FOLDER_VALUES.values():
                real_shell_folder(self, value)
        found = drill.real_user_folders({"LOCALAPPDATA": str(self.root / "fake-local")})
        self.assertIn(("LocalAppData", (self.root / "fake-local").resolve()), found)
        if os.name == "nt":
            names = {name for name, _path in found}
            self.assertTrue({"LocalAppData", "Roaming AppData", "Desktop", "Downloads"} <= names)
            windows = [(name, Path(path).resolve()) for name, path in drill.windows_user_folders()]
            self.assertTrue({"LocalAppData", "Roaming AppData", "Desktop", "Downloads"} <= {n for n, _p in windows})
            for item in windows:
                self.assertIn(item, found)

    def test_expansion_uses_the_given_values_only(self):
        values = {"USERPROFILE": r"X:\real"}
        self.assertEqual(drill.expand_with(r"%USERPROFILE%\Desktop", values), r"X:\real\Desktop")
        self.assertEqual(drill.expand_with(r"%userprofile%\Desktop", values), r"X:\real\Desktop")
        self.assertIsNone(drill.expand_with(r"%HOMEDRIVE%\Desktop", values))        # unknown: never os.environ
        self.assertIsNone(drill.expand_with(r"%USERPROFILE\Desktop", values))
        self.assertEqual(drill.expand_with(r"Y:\plain", values), r"Y:\plain")

    def test_a_refusal_when_windows_names_no_folder(self):
        reasons = drill.refusals(self.work, self.old, self.built, [], windows_read=False)
        self.assertTrue(any("Windows did not say" in r for r in reasons), reasons)
        self.assertEqual(drill.refusals(self.work, self.old, self.built, []), [])

    @unittest.skipUnless(os.name == "nt", "Windows registry")
    def test_the_real_folders_hold_when_the_environment_is_redirected(self):
        """A drill started with USERPROFILE / LOCALAPPDATA / APPDATA pointing elsewhere (the known folders then fail)
        still knows the real folders from HKCU's Shell Folders and refuses a work folder inside them."""
        real_local = real_shell_folder(self, "Local AppData")
        probe = self.root / "probe-profile"
        env = {k: v for k, v in os.environ.items()}
        env.update(USERPROFILE=str(probe), HOME=str(probe), LOCALAPPDATA=str(probe / "AppData" / "Local"),
                   APPDATA=str(probe / "AppData" / "Roaming"), PYTHONDONTWRITEBYTECODE="1")
        work = os.path.join(real_local, "or-drill-probe-that-is-never-made")
        code = ("import importlib.util, json, sys; s = importlib.util.spec_from_file_location('d', sys.argv[1]); "
                "d = importlib.util.module_from_spec(s); s.loader.exec_module(d); w = d.windows_user_folders(); "
                "f = d.real_user_folders(windows=w); "
                "print(json.dumps(dict(folders=[[n, str(p)] for n, p in f], "
                "refusals=d.refusals(sys.argv[2], sys.argv[3], sys.argv[4], f, windows_read=bool(w)))))")
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(TOOLS / "launcher_update_drill.py"), work,
                            str(self.old), str(self.built)], env=env, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-800:])
        value = json.loads(r.stdout.strip().splitlines()[-1])
        folders = {(n, os.path.normcase(p)) for n, p in value["folders"]}
        self.assertIn(("LocalAppData", os.path.normcase(str(Path(real_local).resolve()))), folders)
        self.assertTrue(any("inside the real LocalAppData folder" in x for x in value["refusals"]), value)
        self.assertFalse(Path(work).exists())

    def test_inside_an_install_or_checkout(self):
        install = self.root / "runs"
        (install / "openrecomp").mkdir(parents=True)
        (install / "openrecomp" / "__init__.py").write_text("")
        self.assertTrue(any("inside an OpenRecomp install" in r for r in self.refused()))

    def test_inside_a_portable_install_or_its_update_folder(self):
        (self.root / "runs" / "portable").mkdir(parents=True)
        (self.root / "runs" / "portable" / "python.exe").write_bytes(b"")
        self.assertTrue(any("inside an OpenRecomp install" in r for r in self.refused()))
        work = self.root / "x" / "OpenRecomp-FGC.update" / "drill"
        self.assertTrue(any("inside an OpenRecomp install" in r for r in self.refused(work=work)))

    def test_beside_an_install_it_did_not_make(self):
        (self.root / "runs" / "OpenRecomp-FGC" / "openrecomp").mkdir(parents=True)
        (self.root / "runs" / "OpenRecomp-FGC" / "openrecomp" / "__init__.py").write_text("")
        self.assertTrue(any("did not make" in r for r in self.refused()))

    def test_setup_record_beside_or_inside(self):
        (self.root / "runs").mkdir(parents=True)
        (self.root / "runs" / "OpenRecomp-install.txt").write_text("# OpenRecomp-FGC install\n")
        self.assertTrue(any("Setup's record" in r for r in self.refused()))
        (self.root / "runs" / "OpenRecomp-install.txt").unlink()
        self.work.mkdir()
        (self.work / "OpenRecomp-install.txt").write_text("# OpenRecomp-FGC install\n")
        self.assertTrue(any("Setup's record" in r for r in self.refused()))

    def test_bad_release_folders(self):
        self.assertTrue(any(r.startswith("--old-dir") for r in self.refused(old=self.root / "nothing")))
        self.assertTrue(any(r.startswith("--built") for r in self.refused(built=self.root / "nothing")))

    def test_the_old_release_must_be_older(self):
        same = release(self.root / "same", "v0.1.9")
        self.assertTrue(any("not older" in r for r in self.refused(old=same)))
        newer = release(self.root / "newer", "v0.2.0")
        self.assertTrue(any("not older" in r for r in self.refused(old=newer)))

    def test_work_and_inputs_must_not_overlap(self):
        self.assertTrue(any("overlap" in r for r in self.refused(work=self.old / "drill")))
        self.assertTrue(any("overlap" in r for r in self.refused(work=self.root / "built")))


class MainTests(Base):
    def main(self, *extra, folders=(), windows=(("Desktop", Path("Z:/not-a-real-desktop")),)):
        argv = ["--old-dir", str(self.old), "--built", str(self.built), "--work", str(self.work), *extra]
        out = io.StringIO()
        with mock.patch.object(drill, "windows_user_folders", return_value=list(windows)), \
                mock.patch.object(drill, "real_user_folders", return_value=list(folders)), \
                mock.patch.object(drill, "registry_snapshot", side_effect=AssertionError("must not run")), \
                contextlib.redirect_stdout(out):
            code = drill.main(argv)
        return code, out.getvalue()

    @unittest.skipUnless(os.name == "nt", "Windows only")
    def test_refused_when_windows_names_no_user_folder(self):
        code, text = self.main(windows=())
        self.assertEqual(code, 2)
        self.assertIn("Windows did not say", text)
        self.assertFalse(self.work.exists())

    def test_plan_prints_every_target_first_and_changes_nothing(self):
        code, text = self.main("--plan")
        self.assertEqual(code, 0)
        self.assertFalse(self.work.exists())
        for target in (self.work, self.work / "install" / "OpenRecomp-FGC", self.work / "user",
                       self.work / "report.json"):
            self.assertIn(str(target), text)
        self.assertIn("read only, values never printed", text)
        self.assertIn("plan only", text)

    def test_a_refusal_stops_before_anything_is_made(self):
        code, text = self.main(folders=[("LocalAppData", self.root)])
        self.assertEqual(code, 2)
        self.assertIn("REFUSED", text)
        self.assertFalse(self.work.exists())
        self.assertLess(text.index("target:"), text.index("REFUSED"))


class ProcessTests(unittest.TestCase):
    def test_the_work_path_is_compared_without_wildcards(self):
        calls = []

        def fake_run(cmd, **_kw):
            calls.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "12|x.exe\n", "")
        with mock.patch.object(drill.subprocess, "run", fake_run):
            self.assertEqual(drill.processes(Path(r"D:\w\b[1]")), [("12", "x.exe")])
        script = calls[0][-1]
        self.assertNotIn("-like", script)
        self.assertIn("StartsWith", script)
        self.assertIn(r"'D:\w\b[1]\'", script)

    def test_a_failed_listing_is_never_no_process(self):
        with mock.patch.object(drill.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 1, "", "boom")), \
                self.assertRaises(SystemExit):
            drill.processes(Path(r"D:\w\a[b"))
        d = drill.Drill()
        with mock.patch.object(drill.subprocess, "run",
                               return_value=subprocess.CompletedProcess([], 1, "", "boom")), \
                contextlib.redirect_stdout(io.StringIO()):
            drill.kill_all(Path(r"D:\w\a[b"), d)
        self.assertFalse(d.checks[-1]["ok"])

    @unittest.skipUnless(os.name == "nt", "PowerShell")
    def test_brackets_in_a_real_listing(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        try:
            found = drill.processes(Path(temp.name) / "a[b")
        except SystemExit as error:
            if "HRESULT 0x80041003" not in str(error):
                raise
            self.skipTest("WMI process enumeration denied (0x80041003); real drill process guard was not verified")
        self.assertEqual(found, [])
        self.assertEqual(drill.processes(Path(temp.name) / "b[1]"), [])

    def test_i3_kills_only_a_helper_found_inside_the_work_folder(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        update_dir = Path(temp.name) / "upd"
        (update_dir / "apply.lock").mkdir(parents=True)

        class FakeHeld:
            lines = []

            def __init__(self, _launcher, _env, _log, *args):
                self.args = args

            def wait_for(self, key, timeout=0):
                if self.args[0] == "update-hold":
                    return {"helper_pid": 4242} if key == "helper_pid" else {"held": True}
                return {"held": "x"}

            def close(self):
                pass
        killed = []

        def fake_run(cmd, **_kw):
            killed.append(cmd)
            return subprocess.CompletedProcess(cmd, 0, "", "")
        d = drill.Drill()
        with mock.patch.object(drill, "Held", FakeHeld), mock.patch.object(drill, "processes", return_value=[]), \
                mock.patch.object(drill, "kill_all"), mock.patch.object(drill, "restart"), \
                mock.patch.object(drill, "installed_version", return_value="v0.1.8"), \
                mock.patch.object(drill.time, "sleep"), mock.patch.object(drill.subprocess, "run", fake_run), \
                contextlib.redirect_stdout(io.StringIO()):
            drill.interruptions(d, Path(temp.name), Path(temp.name), update_dir, {}, Path(temp.name) / "log",
                                "v0.1.8", "v0.1.9", True)
        self.assertEqual([c for c in killed if "taskkill" in c], [])


class RegistryTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "Windows registry")
    def test_reads_both_keys_and_never_writes(self):
        import winreg
        opened = []
        real = winreg.OpenKey

        def spy(root, path, reserved=0, access=winreg.KEY_READ):
            opened.append((path, access))
            return real(root, path, reserved, access)
        with mock.patch.object(winreg, "OpenKey", spy):
            first, second = drill.registry_snapshot(), drill.registry_snapshot()
        self.assertEqual(set(first), {drill.UNINSTALL_KEY, drill.SETUP_KEY})
        self.assertEqual(first, second)
        self.assertTrue(opened and all(access == winreg.KEY_READ for _path, access in opened))


class InnerGuardTests(unittest.TestCase):
    def run_inner(self, **env_changes):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("OR_DRILL", "OPENRECOMP_RELEASES"))}
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env.update(OPENRECOMP_HOME=os.path.join(temp.name, "home"), PYTHONDONTWRITEBYTECODE="1",
                   PYTHONPATH=str(ROOT), **env_changes)          # the install's ._pth puts its folder on the path
        r = subprocess.run([sys.executable, "-B", str(TOOLS / "launcher_update_drill_inner.py"), "info"], cwd=ROOT,
                           env=env, capture_output=True, text=True, timeout=120)
        lines = r.stdout.strip().splitlines()
        self.assertTrue(lines, r.stderr[-800:])
        return r.returncode, json.loads(lines[-1])

    def test_refuses_without_a_scratch_folder(self):
        code, value = self.run_inner()
        self.assertEqual(code, 9)
        self.assertIn("outside the drill's scratch folder", value["error"])

    def test_refuses_a_launcher_outside_the_scratch_folder(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        code, value = self.run_inner(OR_DRILL_SCRATCH=temp.name)
        self.assertEqual(code, 9)
        self.assertIn("launcher is outside", value["error"])


class FakeGitHubTests(unittest.TestCase):
    def test_serves_listed_releases_on_loopback_only(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        payload = folder / "OpenRecomp-v0.1.9.zip"
        payload.write_bytes(b"zip bytes")
        spec = {drill.REPO: [dict(tag="v0.1.8", files={}),
                             dict(tag="v0.1.9", prerelease=True, files={payload.name: str(payload)})]}
        (folder / "spec.json").write_text(json.dumps(spec), encoding="utf-8")
        proc = subprocess.Popen([sys.executable, "-I", "-B", str(TOOLS / "fake_github.py"), str(folder / "spec.json"),
                                 str(folder / "port")], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(proc.wait)
        self.addCleanup(proc.kill)
        for _ in range(200):
            if (folder / "port").exists() and (folder / "port").read_text():
                break
            self.assertIsNone(proc.poll(), "the stand-in GitHub ended early")
            time.sleep(0.1)
        base = (folder / "port").read_text()
        self.assertTrue(base.startswith("http://127.0.0.1:"))
        no_proxy = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with no_proxy.open(f"{base}/repos/{drill.REPO}/releases", timeout=10) as r:
            listed = json.loads(r.read())
        self.assertEqual([x["tag_name"] for x in listed], ["v0.1.9", "v0.1.8"])
        self.assertTrue(listed[0]["prerelease"])
        with no_proxy.open(f"{base}/repos/{drill.REPO}/releases/latest", timeout=10) as r:
            self.assertEqual(json.loads(r.read())["tag_name"], "v0.1.8")
        with no_proxy.open(listed[0]["assets"][0]["browser_download_url"], timeout=10) as r:
            self.assertEqual(r.read(), b"zip bytes")


if __name__ == "__main__":
    unittest.main()
