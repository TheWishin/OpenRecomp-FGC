"""The player's side of tools/launcher_update_drill.py. Runs INSIDE a scratch OpenRecomp-FGC install's own portable
Python (cwd = its OpenRecomp-FGC folder), started by the drill with a scratch OPENRECOMP_HOME / LOCALAPPDATA / APPDATA /
USERPROFILE / TEMP. Uses only the installed launcher's own code: updater.check_release -> stage_update ->
prepare_update -> launch_update (the real helper). Prints JSON lines; the last line of every command has "done".

Refuses to run when the launcher, its code or its data folder is not inside OR_DRILL_SCRATCH, or when a test switch
that changes the player's code path (OPENRECOMP_TESTING, OPENRECOMP_RELEASES_TEST_KEY) is set.

Commands:
  info | check | sigcheck | seed JSON | update [VERSION]
  stage-hold PHASE [VERSION]   stage the offered release and stop half-way through PHASE (download / unpack) until
                               the drill kills this process (a PC switched off mid-download or mid-unpack)
  update-hold [VERSION]        what "update" does, then stay alive: the helper waits for this launcher to quit
                               while the drill kills the helper (apply.lock taken, nothing exchanged yet)"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

HOLD_SECONDS = 240


def out(**k):
    print(json.dumps(k, default=str), flush=True)


root = Path.cwd().resolve()
scratch = Path(os.environ["OR_DRILL_SCRATCH"]).resolve() if os.environ.get("OR_DRILL_SCRATCH") else None
import openrecomp                                   # noqa: E402  (the install's own code: python312._pth has "..")
from openrecomp import manifest as mf               # noqa: E402
code = Path(openrecomp.__file__).resolve().parents[1]
home = Path(mf.user_dir()).resolve()
for what, path in (("launcher", root), ("code", code), ("home", home)):
    if scratch is None or scratch not in path.parents:
        out(error=f"{what} is outside the drill's scratch folder")
        sys.exit(9)
if code != root:
    out(error="the imported launcher is not the one in the current folder")
    sys.exit(9)
for name in ("OPENRECOMP_TESTING", "OPENRECOMP_RELEASES_TEST_KEY"):
    if os.environ.get(name):
        out(error=name + " is set: the drill runs the player's code path with the built-in keys only")
        sys.exit(9)

from openrecomp import updater as u                 # noqa: E402

cmd, args = (sys.argv[1], sys.argv[2:]) if len(sys.argv) > 1 else ("", [])


def short(offer):
    return None if not offer else {k: offer.get(k) for k in ("version", "tag", "test", "prerelease", "size", "digest")
                                   if k in offer}


def startup():
    """What the launcher does at its start (app.py): show the last result, release a dead helper's lock (0.1.7+),
    remove finished update folders."""
    release = getattr(u, "release_stale_lock", None)
    out(step="startup", result=u.update_result(root), has_release_stale_lock=release is not None,
        stale_lock_released=release(root) if release else None, cleaned=u.clean_finished(root))


def offered(wanted):
    rel = u.check_release(root, prereleases=True)
    out(step="offer", offered=short(rel))
    if not rel:
        out(done=False, error="no update offered")
        sys.exit(3)
    if wanted and rel["version"] != wanted:
        out(done=False, error="another version is offered", offered=rel["version"])
        sys.exit(3)
    return rel


def hold(what):
    out(held=what, pid=os.getpid())
    end = time.monotonic() + HOLD_SECONDS
    while time.monotonic() < end:                  # the drill kills this process here
        time.sleep(0.2)
    out(done=False, error="the drill did not stop " + what)
    sys.exit(4)


if cmd == "info":
    out(done=True, version=u.local_version(root), python=sys.executable, api=u.api_root(),
        keys=[hashlib.sha256(bytes.fromhex(k)).hexdigest()[:16] for k in u.configured_channel().public_keys],
        has_release_stale_lock=hasattr(u, "release_stale_lock"), config=mf.load_config())
elif cmd == "seed":                     # settings a player has: written by the launcher's own save_config
    cfg = mf.load_config()
    cfg.update(json.loads(args[0]))
    mf.save_config(cfg)
    out(done=True, config=mf.load_config())
elif cmd == "check":                    # what this launcher is offered: stable player / Test versions on
    stable = u.check_release(root, prereleases=False)
    test = u.check_release(root, prereleases=True)
    out(done=True, version=u.local_version(root), stable_offer=short(stable), test_offer=short(test),
        game_prereleases=bool(mf.load_config().get("game_prereleases")))
elif cmd == "sigcheck":                 # the offered release's signature: good with the built-in key, bad when changed
    rel = u.check_release(root, prereleases=True)
    ch = u.configured_channel()
    sums = u._download(rel["sums_url"], ch, 1 << 20)
    sig = u._download(rel["sig_url"], ch, 1 << 20)
    u.verify_signature(sig, sums, rel, ch)
    refused = 0
    for bad_sums, bad_rel in ((sums + b" ", rel), (sums, dict(rel, version="v9.9.9"))):
        try:
            u.verify_signature(sig, bad_sums, bad_rel, ch)
        except u.UpdateError:
            refused += 1
    out(done=True, version=rel["version"], key_id=json.loads(sig).get("key_id"), signature="valid",
        changed_refused=refused, sums_sha256=hashlib.sha256(sums).hexdigest(), zip_digest=rel["digest"])
elif cmd == "stage-hold":               # stage-hold download|unpack [VERSION]
    phase = args[0] if args else ""
    if phase not in ("download", "unpack"):
        out(done=False, error="stage-hold needs download or unpack")
        sys.exit(2)
    startup()
    rel = offered(args[1] if len(args) > 1 else "")

    def progress(step, done, total):
        if step == phase and total and done * 2 >= total:
            hold(f"{phase} at {done} of {total} bytes")

    u.stage_update(root, rel, progress=progress)
    out(done=False, error=f"staging ended without passing half of {phase}")
    sys.exit(4)
elif cmd in ("update", "update-hold"):  # the launcher's own update, then this "launcher" quits like the real one
    startup()
    rel = offered(args[0] if args else "")
    staged = u.stage_update(root, rel)               # download, signature, checksum, GitHub digest, every path
    out(step="staged")
    plan = u.prepare_update(root, staged)
    helper = u.launch_update(root, plan)
    out(done=True, helper_pid=helper.pid, plan=str(plan), offered=rel["version"])
    if cmd == "update-hold":
        hold("the helper waits for this launcher")
else:
    out(error="unknown command " + cmd)
    sys.exit(2)
