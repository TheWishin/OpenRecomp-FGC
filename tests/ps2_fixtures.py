# SPDX-License-Identifier: MIT
"""A synthetic release folder of the two PS2 games: our own small stand-ins for the files the launcher asks, no game
program, no disc data."""
import json
from pathlib import Path

DISC = {"t5ps2": dict(serial="SLUS-21059", boot="SLUS_210.59", other={"SCES_532.02": "Tekken 5 (Europe, PAL)"}),
        "tag1": dict(serial="SLUS-20001", boot="SLUS_200.01", other={"SCES_500.01": "Tekken Tag Tournament (Europe, PAL)"})}

# The parts of the release's launcher\ps2core.py this launcher uses (ps2_core.NATIVE), as small as they can be. A disc
# image here is a text file: its boot name, "|" and ok / version / damaged.
CORE = r'''
import json, os, subprocess
from gameprofile import BOOT
GAME = os.environ["PS2L_GAME"]
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SETTINGS_PATH = os.path.join(HERE, "settings.json")
LOG_DIR = os.path.join(ROOT, "logs")
RUN_LOCK = os.path.join(LOG_DIR, "run.lock")
RESOLUTIONS = [("auto", "Auto"), ("native", "Native"), ("1080p", "1080p")]
RENDERERS = [("auto", "Auto"), ("vulkan", "Vulkan"), ("software", "Software (slow)")]
ASPECTS = ("4:3", "16:9")
FILTERS = ("sharp", "smooth")
NETCODES = ("rollback", "delay")
DELAYS = ("auto", "0", "1", "2", "3", "4")
DEFAULTS = dict(language="auto", iso="", resolution="auto", fullscreen=False, aspect="4:3", vsync=True, filter="sharp",
                aa=True, renderer="auto", show_fps=False, unlock_all=True, sound=True, volume=100, netcode="rollback",
                input_delay="auto", last_run=None)
ALIVE = {}


def load_settings():
    settings = dict(DEFAULTS)
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            settings.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    return settings


def save_settings(s):
    try:
        with open(SETTINGS_PATH, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    data.update({k: s.get(k, v) for k, v in DEFAULTS.items()})
    with open(SETTINGS_PATH + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f)
    os.replace(SETTINGS_PATH + ".tmp", SETTINGS_PATH)


def game_env(s):
    env = {k: v for k, v in os.environ.items() if not k.startswith("PS2G_")}
    env.update(PS2G_INTERNAL_RES=s["resolution"], PS2G_AUDIO_MUTE="0" if s["sound"] else "1", PS2G_LANG=s["language"],
               PS2G_CONTROLS=os.path.join(ROOT, "save", "controls.ini"), PS2G_ISO=s["iso"])
    return env


def loading_text(s, match):
    return ("match " if match else "start ") + s["language"]


def cloud_only(path):
    return False


def iso_disc_id(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        boot = f.read(64).partition("|")[0]
    return boot if boot.startswith("S") else None


def accept_iso(path):
    if not os.path.isfile(path):
        return False, "missing", "missing"
    if not path.lower().endswith(".iso"):
        return False, "no iso", "unreadable"
    with open(path, encoding="utf-8", errors="replace") as f:
        boot, _, state = f.read(64).partition("|")
    if boot != BOOT:
        return False, "other", "other" if boot.startswith("S") else "unreadable"
    return state == "ok", state, {"ok": "ok", "version": "version"}.get(state, "unreadable")


def run_lock_holder():
    try:
        with open(RUN_LOCK, encoding="ascii") as f:
            line = f.read().strip()
    except OSError:
        return ""
    return line if line.endswith(" alive") else ""          # a real one compares the process and its start time


def take_run_lock(pid, what):
    os.makedirs(LOG_DIR, exist_ok=True)
    with open(RUN_LOCK, "w", encoding="ascii") as f:
        f.write("%d %s" % (pid, what))


def release_run_lock():
    try:
        os.remove(RUN_LOCK)
    except OSError:
        pass


def active_build():
    return os.path.isfile(os.path.join(LOG_DIR, "building"))


def interrupted_build():
    return None


def start_build(cmd):
    if active_build() or run_lock_holder():
        raise BlockingIOError("in use")
    return subprocess.Popen(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)


def forget_compiling():
    with open(os.path.join(ROOT, "forgotten.txt"), "a") as f:
        f.write("x")


def close_build(proc):
    proc.stdout.close()


def open_run_log():
    os.makedirs(os.path.join(LOG_DIR, "launcher"), exist_ok=True)
    return open(os.path.join(LOG_DIR, "launcher", "last_run.log"), "wb")
'''

LOBBY = ("__init__", "client", "servers", "game", "fighters", "buildid", "proto")


def files(game, version="0.1.0-beta.1", build="# synthetic", player="stub", python="stub"):
    """{path in the release: text} of one release."""
    disc = DISC[game]
    out = {"tools/player/build_game.py": build, "bin/runtime/ps2play.exe": player, "python/python.exe": python,
           "launcher/ps2core.py": CORE, "launcher/gameprofile.py": "BOOT = %r\n" % disc["boot"],
           "launcher/disc_probe.py": "", "engine/readme.txt": "engine " + version,
           "games/" + game + "/profile.json": json.dumps(dict(id=game, disc=disc)),
           "release.json": json.dumps(dict(game=game, version=version, package="standalone"))}
    out.update(("lobby/ps2lobby/" + name + ".py", "") for name in LOBBY)
    return out


def write(root, game, **options):
    root = Path(root)
    for name, text in files(game, **options).items():
        path = root.joinpath(*name.split("/"))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def disc(path, game, state="ok", boot=""):
    """A stand-in disc image: ok, version (another pressing) or damaged; `boot` = another disc's name."""
    Path(path).write_text((boot or DISC[game]["boot"]) + "|" + state, encoding="utf-8")
    return Path(path)
