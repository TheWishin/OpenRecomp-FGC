# OpenRecomp-FGC on Linux and the Steam Deck

This is new. So far we have tested it on Ubuntu 24.04 with GE-Proton 11-20 and proton-cachyos 11.0: the launcher, installing
and building games, and playing them. That was a virtual machine without a real graphics card. Graphics cards, sound,
controllers and the Steam Deck are not tested yet, so please tell us how it goes, also when it works: **Report a problem**
in the launcher packs the logs for you.

You need Proton, which Steam installs for free. GE-Proton and proton-cachyos work, too. If Proton is missing, the start
script says so and offers to install it.

1. Download `OpenRecomp-v<version>-Linux-x64.tar.gz` and extract it to a folder in your home folder. Do not use the Setup on
   Linux: it installs into Proton's own hidden folder.
2. Open the folder `OpenRecomp-FGC` and start `play-on-linux.sh`: right-click it and choose "Run as a program", or type
   `bash play-on-linux.sh` in a terminal in that folder. The first start takes a minute.
3. Choose a game, press **Install**, choose your own disc copy and press **Build** once. Your Linux files are under drive
   `Z:` (your home folder is `Z:\home\<your name>`).

**Steam Deck and Steam:** in desktop mode, choose "Add a Non-Steam Game" in Steam and pick `play-on-linux.sh`. Do not
set a compatibility tool for it: the script does that itself.

**Menu entry:** `bash play-on-linux.sh --shortcut`

**It does not start, or the picture is wrong:** try another Proton. `bash play-on-linux.sh --list` shows what is there,
`bash play-on-linux.sh --use NAME` takes it from now on, `--use auto` goes back. `--reset` sets up Proton's folder again. `--stop` ends the
program if it hangs.
The log is `logs/linux-start.log`. If the window stays black or its text is missing, start it once with
`QSG_RHI_BACKEND=opengl bash play-on-linux.sh`, or as a last resort with `QT_QUICK_BACKEND=software` in the same place (slow).

## The games

| Game | On Linux |
|---|---|
| Tekken 5 Rollback, Tekken Tag Rollback | Install, build and play from the launcher. |
| Tekken 4 | The same. It needs Tekken 4 0.1.7 or newer: older versions build with PowerShell, which Proton does not have. |
| Tekken 5 DR Online | Its picture needs Direct3D 12, so the Proton version matters. A player's game stayed dark blue with GE-Proton and worked with proton-cachyos. |
| TAG2 PC | Its own launcher. Account and Ranked inside OpenRecomp-FGC need Windows. |

Online play uses the same programs as on Windows, so you can meet Windows players. Updates come through the launcher.
