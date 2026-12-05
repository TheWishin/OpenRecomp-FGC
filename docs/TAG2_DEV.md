# TAG2 PC adapter: notes for developers (repository only)

This page is not in the release zip. The player page is [TAG2.md](TAG2.md).

Scope since 0.1.9: the adapter works only with a TAG2 PC that is already on the player's PC. OpenRecomp-FGC names
no place to get TAG2 PC, asks no repository, and downloads, unpacks or installs nothing of TAG2. No switch brings
any of that back. Not found = no tile (`"shelf": "found"` in `games/tag2.json`).

## Where the contract comes from

The adapter was written against the integration handover of TAG2's developer for TAG2 Launcher 0.16.33 / engine
package b49 (`README-INTEGRATION`, `LAUNCHER-API`, `BUILD-AND-VERIFY`, `tests/LaunchContract.cs`). The launcher
source in that handover is a reconstruction from the published binaries, not the original source; it was read as
documentation of the Core's public methods only. Nothing from it was run, compiled or copied into this
repository. `licences/tag2-launcher/` holds two notices of TAG2's own launcher (Oxanium font, Natural Earth map)
for reference; OpenRecomp-FGC ships neither that font nor that map, and the notices are not in the release zip.

## How it is built

| Part | What it does |
| --- | --- |
| `games/tag2.json` | Manifest v2: detection (`Tag2Launcher.exe` in a `TAG2*` folder beside the launcher, in Downloads or on the Desktop, or the chosen folder), the plain start of `Tag2Launcher.exe`, Stop, the Online note. No `updates` block. |
| `openrecomp/adapters/tag2.py` | `Tag2(ManifestGame)`: offline start through the Core, the four quick settings, the version read from `state.json` / `README.txt`, the not-found and not-built lines, the no-audio question, the live rows (off). |
| `openrecomp/adapters/tag2_ready.py` | Reads files only: whether `local/native/current.json` names an Entrypoint that exists, and whether MSVC 14.44+ and Windows SDK 10.0.26100+ are where TAG2's builder looks first. |
| `openrecomp/adapters/tag2_core.py` | Starts and talks to the host process; checks the Core's SHA-256 against `TRUSTED_CORES` first; loads it from a private copy under the launcher's data folder (the install's file is never held open). |
| `openrecomp/adapters/tag2_bridge/host.ps1` | Windows PowerShell 5.1: checks the hash again, loads the Core, compiles the bridge on the player's PC. |
| `openrecomp/adapters/tag2_bridge/Tag2Bridge.cs` | One JSON line in, one out; every step is a public method of the Core. |
| `openrecomp/audio_output.py` | Asks Windows for the default playback device (MMDevice API): True, False, or None when Windows cannot tell. |

- **Which Core**: only a Core whose SHA-256 is in `tag2_core.TRUSTED_CORES` (the Core of 0.16.33, unchanged in
  0.16.36). Any other Core: "not known to this launcher yet", the manifest's behaviour only (Start opens
  `Tag2Launcher.exe`), no quick settings. A new TAG2 version needs its hash added after the launch contract
  passed against it.
- **Requests**: `User-Agent: OpenRecomp-FGC/<version> (tag2-pc)` on every request the Core sends;
  `tag2_core.PRODUCT = "tag2-pc"` is the product name the Core reports to TAG2's own service, not a repository.
- **Without Windows PowerShell** (Linux, Steam Deck): manifest behaviour only.

## Rules the adapter keeps

- `account.dat` is TAG2's: written and read only by the Core (Windows-user DPAPI). The adapter only checks whether
  it exists; it never opens, copies, exports or shows it, a token or a session key.
- One request at a time; nothing is retried by itself; every request to TAG2's service follows a press.
- A refused saved sign-in (a newer sign-in elsewhere replaced it) is shown once as "sign in again".
- No file of the install is changed by our code; the Core writes what it always writes (`local/`).
- Nothing is invented: no command-line switch, setting or Ranked state beyond the Core's.

## The two test switches

Neither has a place in the launcher's screens; both are for tests and hand checks.

| Switch | Effect |
| --- | --- |
| `OPENRECOMP_TAG2_SHELF=1` or `"tag2": {"show": true}` in `config.json` | The tile shows without an install. It says "TAG2 PC was not found on this PC" and offers the folder picker; nothing to download. |
| `OPENRECOMP_TAG2_ONLINE=1` or `"tag2": {"online": true}` in `config.json` | The live rows: sign in / create account, Play online, the Ranked team, Search Ranked, Cancel, Ranked record, Use another account. Never tried against TAG2's live service. Never switch it on against an install that holds someone's `account.dat`: a sign-in from another installation invalidates the saved one. |

## Tests

From the repository root, with the repository's own `.venv` (never an installed launcher's Python):

    .venv\Scripts\python.exe -B -m unittest discover -s tests -p "test_tag2_*.py"

| Module | What |
| --- | --- |
| `tests/test_tag2_adapter.py` | The adapter with a recording Core: no process, no network. |
| `tests/test_tag2_local_only.py` | No `updates` block, no request ever built, the version from `state.json` / `README.txt`, one folder row (a `.zip` refused), not found = hidden or `tag2.not_found`, none of the removed texts. |
| `tests/test_tag2_ready.py` | The not-built and build-tools lines, read from files only. |
| `tests/test_tag2_bridge.py` | The real host with a stand-in Core (`tests/fixtures/tag2_stand_in_core.cs`, our own file with the Core's public names), a "service" on 127.0.0.1 and a sleeping Python as the "game". Plus the launch contract (below). |
| `tests/test_tag2_noise.py` | Each thing said once: the no-audio question once per session, "version not known" only on the tile, a game's own text while its folder is added, `Core.close()` leaves no pipe or process. |
| `tests/test_tag2_pages_quiet.py` | The QML pages the TAG2 tile uses (shelf, hub, Play / Online / Build rows, cycler and question dialog), loaded with TAG2-shaped snapshots: no QML warning. |

**Launch contract**: the 96 argument / environment cases and the 540p guards of the handover's
`tests/LaunchContract.cs`, on the bridge's `start_info`. With the stand-in they always run. Against a real Core:
set `OPENRECOMP_TAG2_CORE` to a copy of an install's `Tag2.Launcher.Core.dll`. The test copies it into an empty
temporary root and only constructs start settings; nothing is started. Expected stderr line:
`LAUNCH_CONTRACT cases=96 core=published`.

No test signs in to TAG2's service, searches a match or submits a result.

## Driving the pages by hand

An offscreen launcher (`QT_QPA_PLATFORM=offscreen`, `OPENRECOMP_TESTING=1`, own `OPENRECOMP_HOME`, `TEMP`,
`USERPROFILE`, `nav.dry = True`) pointed at a skeleton TAG2 folder shows every TAG2 screen without starting
anything. The skeleton: `Tag2Launcher.exe` as a text file (detection only checks that it exists), a copy of the
Core, `state.json` and `README.txt`, a `local/launcher-settings.json` and a `local/native/current.json` written by
hand whose Entrypoint is a text file inside the skeleton. Never copy a real `current.json` (it names the built
game: one confirm on Start would run it) and never `account.dat`. Replace `Tag2.start`, `Tag2.open_native`,
`ManifestGame.start`, `Core.start` and `Core.request` with functions that raise before the first key.

## Before a release

1. Launch contract against the Core of the TAG2 version the release is for: 96/96, `core=published`.
2. The `test_tag2_*` modules green.
3. The pages driven offscreen in at least two languages through: found and built; found, not built; found with
   an unknown Core; not found with `OPENRECOMP_TAG2_SHELF=1`; not found without it (no tile). No QML warning on
   stderr, no start or request recorded.
4. Not done so far and needs people: live checks of the online rows with two test accounts, a real start with
   sound, a hand check of every row with a controller, an antivirus check of the PowerShell host, whether the
   bridge should be precompiled and signed, and TAG2's developer confirming the integration for the release.
