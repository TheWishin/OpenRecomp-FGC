# Making a release (launcher and Tekken 4)

One command makes every file of an OpenRecomp-FGC release and of the matching Tekken 4 release. It uploads,
pushes and tags nothing.

## Before

* The launcher commit is final, `openrecomp/__init__.py` `__version__` is the new version without `v`, the
  checkout has no uncommitted changes, and the commit carries the tag (`git tag vX.Y.Z`).
* The portable runtime is fetched and verified once: `powershell -NoProfile -File
  tools\fetch_portable_runtime.ps1` (pinned archives, see [PACKAGING.md](PACKAGING.md)), or pass
  `--runtime/--runtime-cache` of a verified one.
* Visual Studio 2022 Build Tools (C++) for Setup.exe ([INSTALLER.md](INSTALLER.md)).
* The two private key files ([RELEASE_KEYS.md](RELEASE_KEYS.md)).
* The Tekken 4 source commit (US line, SLUS-20328) in a Tekken4Recomp checkout.

## The command

```
python tools\make_release.py --version v0.1.0 --t4-tag v0.1.0 ^
    --t4-repo <Tekken4Recomp checkout> --t4-ref <T4 commit> ^
    --launcher-key <keys>\openrecomp-release\openrecomp-fgc-release.key ^
    --t4-key <keys>\tekken4-release\tekken4-release.key [--out <folder>]
```

`--rehearsal` builds from an untagged commit for a dry run (the notes then say "do not publish").
`--t4-stable` marks the T4 release as a full release in the printed commands (default: pre-release).

Output (default `dist\release-<version>`, never overwritten):

| Folder | Files | GitHub release |
| --- | --- | --- |
| `launcher\` | `OpenRecomp-vX.Y.Z.zip`, `OpenRecomp-FGC-Setup-X.Y.Z.exe`, `SHA256SUMS`, `SHA256SUMS.sig` (+ `NOTES.md`) | tag `vX.Y.Z` of TheWishin/OpenRecomp-FGC |
| `t4\` | `OpenRecomp-Tekken4-<tag>.zip`, `SHA256SUMS`, `SHA256SUMS.sig` (+ `NOTES.md`) | `<tag>` of TheWishin/Tekken4Recomp |

plus `COMMANDS.txt` (the `gh` commands for both releases) and `release-facts.json` (commits, sizes, SHA-256).

### With the games inside: `--full`

```
python tools\make_release.py ... --full --t5dr-release <folder> [--t4-release <folder>]
```

adds `OpenRecomp-FGC-Full-Setup-X.Y.Z.exe` to `launcher\` (and to its signed `SHA256SUMS`): the same Setup with
Tekken 5 DR Online and Tekken 4 inside. `--t5dr-release` is a folder with exactly T5DR's published release files
(`T5DR-Online-<v>.zip`, `SHA256SUMS`, `SHA256SUMS.sig`, downloaded from its GitHub release). Tekken 4's are the ones
this run makes in `t4\`, or exactly the files in `--t4-release` (an already published T4 release). The files go
into Setup unchanged; Setup's checkboxes "Tekken 5 DR" and "Tekken 4" (both on) let the installed launcher install
them with its own release checks ([INSTALLER.md](INSTALLER.md) "Full Setup"). Before the full Setup is kept, the
tool checks T5DR's signature with the launcher's built-in key, scans its zip for this PC's private words, installs
both games from exactly those files the way Setup's launcher does and checks that the launcher finds them, and
checks the full Setup's payload: the launcher zip's folder + the six release files, byte for byte, nothing else.
It stays below GitHub's 2 GiB limit per file (about 300 MB with T5DR 1.2.0 and T4 0.1.0). The small Setup and
the zip stay as they are; updates afterwards still come per game from their own repositories.

What it does: exports the tagged launcher commit and the T4 commit with `git -c core.autocrlf=false archive`
(the committed bytes); builds the launcher zip (`OpenRecomp-FGC/` with `release.json`) and the T4 zip (the
same launcher + `T4/`) with the bundle scanners (source catalogs, pinned runtime, this PC's private words);
builds Setup.exe from the launcher zip; writes and signs both `SHA256SUMS`; then checks everything the way a
player's launcher does, with the keys built into it: signature, checksums, every path of the program folder,
`release.json`, Setup's payload = the zip's folder, the T4 zip's `T4/` folder through the game installer's own
unpack. Any failure removes the half-made files.

## Release order

Every step works on the files of the step before; a commit after the candidate repeats everything from the
candidate on (the zip is not reproducible: the files that were signed and drilled are the files to publish).

1. **Last commit.** The full suite from the checkout root with a development Python (never a packaged
   `portable\python.exe`): `python -B -m unittest discover -s tests`.
2. **Candidate.** `make_release.py ... --unsigned --rehearsal --skip-matrix --out <candidate>` with
   `OPENRECOMP_RELEASE_TESTS=1`; unpack its launcher zip into a new folder and leave that folder untouched until
   the signed build has run (the packager fingerprints it again).
3. **Player matrix** on exactly that candidate ([PLAYER_MATRIX.md](PLAYER_MATRIX.md)), always with
   `--timeout 300` and its own empty `--heavy-lock-dir` and `--scratch` folders outside the checkout.
4. **Signed build**: the command above with `--matrix-report <matrix run>\report.json` (and `--rehearsal` while
   the commit has no tag: such output says "do not publish").
5. **Update drill** on the signed files, offline ("Update drill" below): one run with `--stable`, one with
   `--interrupt`; both must end with `LAUNCHER UPDATE DRILL PASS` and both registry keys `unchanged`. Then
   `tools/update_drill.py` (the T5DR coexistence check, a different tool).
6. **Publishing** (below): pre-release first, latest only after the owner's check.

## Update drill

`tools/launcher_update_drill.py` is what a player on the previous release gets when the new one comes out. It
needs no network and no `gh`: the previous release's three files and the new signed ones are on this PC.

```
python -I tools\launcher_update_drill.py --old-dir <previous release files> ^
    --built <make_release output> --work <new folder> --stable
python -I tools\launcher_update_drill.py --old-dir <previous release files> ^
    --built <make_release output> --work <another new folder> --interrupt
```

* `--old-dir`: `OpenRecomp-vX.Y.Z.zip`, `SHA256SUMS`, `SHA256SUMS.sig` of the release players have now (as
  published). `--built`: the output folder of `make_release.py` (its `launcher\` is used) or a folder with the new
  release's three files. Only the launcher; no Tekken 4 part.
* It unpacks the old zip into `<work>\install`, gives it its own user folders under `<work>\user`, and lets the
  old launcher's own Python and built-in key find, verify, download, stage and apply the new release from a
  stand-in GitHub on 127.0.0.1 (`tools/fake_github.py`, the launcher's test hook `OPENRECOMP_RELEASES_TEST`; no
  test key, so the real signature must hold). The inner part (`tools/launcher_update_drill_inner.py`) runs inside
  the scratch install's own Python and calls only the launcher's own updater.
* Checks: both zips match their `SHA256SUMS`; the old launcher says its version, asks only the stand-in and
  trusts only the built-in key; who is offered the release (with `--stable` every player, without it only Test
  versions on); signature valid, a changed checksum file or version refused, the offered zip is the built one; the
  helper exchanges the program, the new launcher confirms a healthy start (`updated`) and still runs 10 s later;
  settings and the player's other files kept; the installed program is exactly the signed zip's folder; nothing
  further offered; no `apply.lock` left; no real user folder named in any output; no process left.
* `--interrupt` first cuts the update off three times: the launcher killed half-way through the download, then
  half-way through unpacking, then the update helper killed while it waits for the launcher to quit (`apply.lock`
  taken, nothing exchanged). After each the old version is still there, nothing was exchanged, the launcher
  starts again and still runs 25 s later, and no lock is left (the restarted launcher releases a dead helper's
  lock; launchers before v0.1.7 cannot, which the drill lists as a known gap of the old release and then does
  what [UPDATES.md](UPDATES.md) tells such a player). Then the real update runs with every check above.
* Safety: it prints every target path first and refuses a work folder that exists and is not empty, anything
  inside the real LocalAppData, Roaming AppData, Desktop or Downloads folder (as Windows records them: known
  folders and HKCU's Shell Folders, whatever the environment says; it refuses to run when Windows names none of
  them), a work folder inside an OpenRecomp install, checkout or update folder or beside an install it
  did not make, and a folder with Setup's record `OpenRecomp-install.txt` in it or beside it (only then would the
  updater write Setup's registry keys). It reads `HKCU\Software\Microsoft\Windows\CurrentVersion\Uninstall\OpenRecomp-FGC`
  and `HKCU\Software\OpenRecomp-FGC\Setup` before and after (read only) and fails when anything differs; it
  prints only `unchanged` or `changed`. It kills only processes whose program file lies inside the work folder.
  It never runs Setup and never starts a game. `--plan` prints the targets and refusals and changes nothing.
* Output: one `PASS` / `FAIL` / `KNOWN` line per check, the two registry lines and
  `LAUNCHER UPDATE DRILL PASS|FAIL`; `<work>\report.json`, `<work>\inner.log`. Exit 0 = every check passed.
  It starts launchers (offscreen, sound off): run it where heavy jobs run, one at a time.

## Publishing

1. Push the launcher commit and its tag (the branch that holds the commit), then run the
   `gh release create ... --draft` lines from `COMMANDS.txt` (the launcher release is created as a draft
   pre-release).
2. VirusTotal check of `OpenRecomp-FGC-Setup-X.Y.Z.exe` (unsigned program).
3. Publish the draft as a **pre-release** first. Launchers offer a pre-release only to players with Quick access ->
   Test versions on; the owner tests it. Only after the owner's OK is it marked as the latest release: from then
   on every launcher is offered it. (A plain `vX.Y.Z` is offered to everyone only while it is the published latest;
   a test build is tagged `vX.Y.Z-<test>` and stays a pre-release.)
4. Tekken 4: TheWishin/Tekken4Recomp needs at least one commit on `main` (a README is enough; the T4 source
   travels in the zip, the release notes name its commit). Create the release from `COMMANDS.txt`
   (`--target main`) and publish it. While Tekken 4 is in beta (`SOURCES["t4"].beta`), launchers offer its
   published pre-releases to everyone; drafts never.
5. Check (read only): `gh api repos/TheWishin/OpenRecomp-FGC/releases/latest` names the tag and the four files;
   a launcher of the previous version offers the update a few seconds after its start.

The first launcher release (v0.1.0) has no predecessor that updates to it: players install it with Setup or
the zip. Every later release is offered to them in the launcher.
