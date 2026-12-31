# Launcher installation

The release zip and Setup include their own Python 3.12 and PySide6 (`OpenRecomp-FGC\portable\`); players install
nothing else. Setup: run it, then start **OpenRecomp-FGC** from the Start menu (or the desktop shortcut). Zip:
extract the whole zip to a writable folder and open `OpenRecomp-FGC\run.cmd`. In a source checkout without
`portable\`, the same `run.cmd` creates `.venv` on its first start.

For the owner/colleague T4 test bundle, the maintainer instead runs
`tools\make_t4_test_bundle.ps1` once in Windows PowerShell. It downloads and
checks the pinned portable runtime before assembling the source test ZIP.
Extract the entire test ZIP, keep `OpenRecomp-FGC/` beside `T4/`, and double-click
`OpenRecomp-FGC/run.cmd`. Its `portable/` runtime needs no separate installation
or first-start dependency download. The source-checkout fallback in `run.cmd`
still creates `.venv` when no portable runtime is present. It starts like the
release zip; see [PACKAGING.md](https://github.com/TheWishin/OpenRecomp-FGC/blob/main/docs/PACKAGING.md) and the German
[test-bundle walk](https://github.com/TheWishin/OpenRecomp-FGC/blob/main/docs/T4_FIRST_RUN.md).

Tekken 4 is a beta: offline play plus online through a T4 lobby
server using the shared T5DR login, lobby, rooms, chat and challenge screens. Online
opens login even when the shipped **T4 Online** server entry is a placeholder; enter
the server address there. T5DR Online accounts log in when the server shares those accounts;
guests can also play. Ranked requires an account and a server that enables it.
The result is reported automatically by supported games, followed by rematch or return
to the lobby. Direct IP or VPN is **Direct connection (LAN / no server)**: a link at the bottom
of the Online login card, and still under Settings > Advanced; it is selected only for the current
launcher session.
See [T4_ONLINE.md](T4_ONLINE.md) for the handoff limits and controller walk.
T5DR's Online section uses its installed lobby client; the
old T5DR Online launcher remains available. See [T5DR_ONLINE.md](T5DR_ONLINE.md)
for its controller screens and acceptance checks.

The starter sets `OPENRECOMP_HOME` to the per-user local application data folder's
`OpenRecomp` directory unless the player already supplies an override. Configuration, game
manifests, locally extracted T4 installs and player-created pictures belong there. Keep an
override outside the launcher program directories. Updating replaces only launcher program
items and preserves that user directory and registered external game installs.

On Linux and the Steam Deck there is a download of its own; see [Linux and Steam Deck](LINUX_STEAM_DECK.md).

## First start and T4

No installed game is required to open the launcher. T4 is the first shelf item. Select it
with the D-pad and confirm to open the folder picker. Browse the drive and folder rows with
the pad. Inside the player's own T4 release folder, choose **Use this folder** (translated
in the player's language), or select its original release `.zip`. The adapter looks for
`launcher/t4core.py`, either directly or inside one enclosing release folder.

## Straight into the game: `--offline`

`--offline` starts the game played last, offline and in fullscreen, at once: no main menu, no Online page, nothing to
click. `--offline t5dr` or `--offline t4` names the game. Zip: `OpenRecomp-FGC\run.cmd --offline` (in a shortcut to
`run.cmd`, put it after `run.cmd` in the **Target**). Setup's **OpenRecomp-FGC** shortcut: add it at the end of the
**Target**, after `-B -m openrecomp`. As a Steam non-Steam game that starts `portable\pythonw.exe`, the **Launch
options** are `%command% -B -m openrecomp --offline`. The launcher stays
open behind the game. When the game cannot start yet (not built, an update running), the launcher shows the page
that fixes it instead, and a controller works there like everywhere else.

Without the option everything is reachable by controller alone as well (Xbox pads, and PlayStation pads read
directly over USB or Bluetooth): choose the game, then **Offline** or one of the Online entries, then **Play**.

## Choosing files and folders

Every place that asks for a file or folder (Tekken 4 game folder, T4 ISO, T5DR package `.pkg`
and licence `.rap`, a game's own files, game and replay folders, a manifest) opens the
normal Windows Explorer dialog at once when it was clicked or chosen with the keyboard. The
file dialogs name what they want ("Choose your Tekken 4 USA disc image (ISO)", first filter
"Tekken 4 disc image (*.iso)", then **All files**; the same for the T5DR package and licence).
The Tekken 4 game folder opens the Windows folder dialog; a T4 release downloaded as one `.zip`
has its own Build row, **I have a release zip**. Each kind of file remembers its own last folder
(the last ISO folder, the last package folder, the last game folder); without one a file dialog
opens in Downloads and a folder setting at its current folder. A controller gets the
launcher's own list instead (it shows folders and release zips together); X there opens
Explorer at the list's folder. Whichever was used, the chosen path is checked the same way: a
file of another type is refused with a message, exactly as the list never offers it. Where
Windows cannot open the dialog the list opens instead; `OPENRECOMP_NATIVE_PICKER=0` always
uses the list. The folders are kept as `picker_dirs` in the launcher's config.

## Typing, copy and paste

Text fields (names, passwords, server addresses, chat) take a real keyboard as well as the
on-screen keys. Ctrl+V and Shift+Insert paste, Ctrl+C / Ctrl+Insert copy, Ctrl+X /
Shift+Delete cut and Ctrl+A marks the whole text (the next letter, paste or Delete replaces
it); there is no cursor, so copy and cut take the whole text. A right click on the text
opens **Paste** (and **Copy**). The shortcuts work on any keyboard layout, Cyrillic or Greek
included (the key's letter, the control character Windows sends or the key's position).
A password field takes a paste but never gives its text to the clipboard. A paste is one
line of at most 256 characters; a copied line's end is dropped.

A chosen zip is checked before extraction and extracted under `OPENRECOMP_HOME`, never into
the launcher. An installed T4 is used in place. The adapter loads that install's own launcher
core at runtime; OpenRecomp does not supply a game, an ISO, a build, keys or game pictures.
If T4 still needs to be built from the player's own copy, its Build section explains the
requirements through the installed core. Registration itself never builds or starts a game.

Selecting the first T5DR install refreshes the PlayStation controller reader immediately.
If a different T5DR install's native modules are already loaded, selecting another install
can require restarting OpenRecomp. Origin checks refuse to reuse modules from the old
install; native modules are not unloaded. The old controller reader is paused and removed
instead of continuing to read from the previous install.

The pad's Quick access button opens launcher preferences and **Check for launcher updates**.
An update offer shows its version, archive bytes and release-note preview. **No** is selected
initially. Choosing **Install and restart** downloads and verifies the release and hands off
to a separate helper. Games, builds, support work and online sessions must be closed before
installation. Confirmation requires QML to load and its event loop to reach the 15-second
timer; this is a limited startup check, not a test of every workflow. A missing confirmation
attempts rollback to the prior version. See [UPDATES.md](UPDATES.md) for recovery limits.
