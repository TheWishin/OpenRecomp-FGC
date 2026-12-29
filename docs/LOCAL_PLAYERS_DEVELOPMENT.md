# Local-player controls: implementation checks

The player guide is [LOCAL_PLAYERS.md](LOCAL_PLAYERS.md). This page stays in the
repository rather than the player package.

Tekken 4 writes `[player1]` / `[player2]` device routing and separate
`[player1.keys]` / `[player2.keys]` mappings. The launcher supplies `TEKKEN4_CONTROLS`.
The shipped route leaves the second controller available to local player 2.
`TEKKEN4_NET_PAD` is a host-device selector, not a local-player selector; the
launcher never supplies it. Online uses the configured player 1 devices.

Tekken 5: DR shares its `controls.ini` with the installed launcher's editor.
Standard routes use `[general] keyboard`, `keyboard2`, `min_ports` and the
`[port1]` / `[port2]` device fields. One player uses keyboard 1, keyboard2 off,
both devices auto and min_ports 1. Two controllers keeps keyboard 1 and both
devices auto, with min_ports 2. Mixed mode reserves the keyboard's device as none
and leaves the controller's device auto, with min_ports 2. Two keyboard players
uses keyboard 1 and keyboard2 2, both devices none and min_ports 2. Setup choices
never enable providers that the player disabled.

Only the Online player row explicitly selects `T5_NET_PADPORT=1` or `2`.
Automatic supplies neither value, and every local setup change resets it.

Regression checks cover both launchers' readers, reversible setup walks with
comments and custom keys, swaps, direction/attack blocks, conflicts, file locks,
cache invalidation, catalog names, and art-free QML pages with four pad fixtures.
Use temporary homes for every run. The controls page capture helper uses inert
devices and no game artwork; it is not a screenshot of a running game or an
installed launcher.

Before release, check both games offline with a real shared keyboard, keyboard
and controller in both orders, and two controllers. Check capture, resetting,
swapping and simultaneous input. Online device behavior needs isolated two-PC
acceptance; synthetic devices and page pictures do not prove it.

Native reader safety is checked in a child process with a 20-second timeout.
Launcher navigation uses XInput and read-only HID. Old T5DR reader factories
containing WinMM are bypassed: only their XInput, HID and keyboard sources are
constructed. No legacy joystick enumeration is allowed under `openrecomp/`.
