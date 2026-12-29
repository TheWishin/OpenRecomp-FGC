# Tekken Tag Tournament 2 (TAG2 PC)

TAG2 PC is a PC version of Tekken Tag Tournament 2 made by other developers. It is not part of OpenRecomp-FGC.
OpenRecomp-FGC can start a TAG2 PC that is **already on your PC**. It does not get, install, build or update
TAG2 PC, and it contains no TAG2 file.

## When the TAG2 tile shows

The tile shows only when the launcher finds TAG2 PC on this PC. It looks for a folder whose name starts with
`TAG2` and that holds `Tag2Launcher.exe`:

- beside the OpenRecomp-FGC folder,
- in your Downloads folder,
- on your Desktop.

TAG2 PC is somewhere else and there is no tile: choose **Add a recomp > Add a game > Local folder**, then choose
your TAG2 PC folder. It must hold `Tag2Launcher.exe`, either directly or in a folder one level inside it (as made
by Windows' **Extract all**). The folder can have any name. The TAG2 tile appears as soon as the folder is accepted.

The launcher remembers that folder for the next start, in the same setting as TAG2 > Build > **Game folder**.
When the tile shows, TAG2 > Build > **Game folder** can switch it to another folder that holds `Tag2Launcher.exe`. If the saved
folder is later moved, deleted or disconnected, it no longer counts as a found install and the tile is hidden.
Use **Local folder** again to select its new location. No TAG2 PC on this PC: no tile, and nothing else changes.

## Playing

- **Start game** (Play) starts TAG2 offline through TAG2's own launcher code: its shader step, its settings, its
  start options. The game opens in its own window.
- **Game's own launcher** (Play) opens TAG2's own launcher.
- **Stop** asks the game to close. It is ended after 5 seconds, or at once on a second Stop.
- **Quick settings** (Play): skip startup intros, graphics backend, internal resolution, VSync. They are saved
  by TAG2's own launcher code, so TAG2's launcher shows the same values.

## Lines you may see

- **"Not built yet."** TAG2 PC needs its game built once, in TAG2's own launcher (Updates > Build game), with
  your own TAG2 Xbox 360 ISO and the matching Title Update. When the Microsoft C++ build tools TAG2 needs were
  not found, the line says so: TAG2's launcher can install them (Updates > Install build tools).
- **"This TAG2 version is not known to this launcher yet."** This launcher knows the launcher code of one TAG2
  version (0.16.33, also used by 0.16.36). With any other version, Start game opens TAG2's own launcher and the
  quick settings are not shown. Everything else works as before.
- **"Windows has no audio output right now."** TAG2 can close with an error right after starting when Windows
  has no speakers or headphones. Before a start without an audio output the launcher asks **Start anyway?**
  once per launcher session; after you said yes it asks again only when an audio output was there in between.
  The start itself is not changed.

## Online

The Online section has one row: **Play online (the game's own online mode)**. It opens TAG2's own launcher. TAG2's
launcher signs you in and finds matches; rooms are made in the game's Online menu. OpenRecomp-FGC sends nothing
to TAG2's online service.

## What stays in TAG2's own launcher

Updates, building the game, repair, sign-in, online play and Ranked, controllers and keyboard, and the player
name. Do not let two launchers update or build the same TAG2 folder at the same time.

## Linux and Steam Deck

Start game opens TAG2's own launcher; the quick settings are not shown (they need Windows PowerShell).

## Your account

Your TAG2 sign-in (`account.dat` in TAG2's folder) stays TAG2's. OpenRecomp-FGC never opens, copies or shows it.
