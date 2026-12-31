"""0.1.9: the zip ships the player pages only; the developer pages stay in the repository."""
from pathlib import Path
import unittest

from tools import package_release as package


ROOT = Path(__file__).resolve().parents[1]
PLAYER_PAGES = ("INSTALLING.md", "GAME_SETUP.md", "UPDATES.md", "T4_ONLINE.md", "T5DR_ONLINE.md",
                "T5DR_COEXISTENCE.md", "TAG2.md", "LOCAL_PLAYERS.md", "LINUX_STEAM_DECK.md")
DEVELOPER_PAGES = ("PACKAGING.md", "INSTALLER.md", "RELEASING.md", "RELEASE_KEYS.md", "HAND_CHECK.md",
                   "ADD_A_GAME.md", "ADD_YOUR_GAME.md", "T4_FIRST_RUN.md", "LOCAL_PLAYERS_DEVELOPMENT.md")


class ShippedDocs(unittest.TestCase):
    def test_docs_group_is_exactly_the_player_pages(self):
        self.assertEqual(sorted(package.SOURCE_GROUPS["docs"]), sorted(PLAYER_PAGES))
        shipped = {name for name in package.SOURCE_FILES if name.startswith("docs/")}
        self.assertEqual(shipped, {"docs/" + name for name in PLAYER_PAGES})

    def test_developer_pages_stay_in_the_repository_only(self):
        for name in DEVELOPER_PAGES:
            with self.subTest(name=name):
                self.assertNotIn("docs/" + name, package.SOURCE_FILES)
                self.assertTrue((ROOT / "docs" / name).is_file())

    def test_the_real_tree_selects_the_player_pages_and_nothing_else_from_docs(self):
        selected = package.source_files(ROOT)
        self.assertEqual({name for name in selected if name.startswith("docs/")},
                         {"docs/" + name for name in PLAYER_PAGES})
        for name in PLAYER_PAGES:
            self.assertTrue((ROOT / "docs" / name).is_file(), name)

    def test_player_pages_name_the_starter_the_release_has(self):
        """No release carries an OpenRecomp.exe (zip: OpenRecomp-FGC\\run.cmd; Setup: its shortcut and Uninstall
        OpenRecomp.exe); the shipped pages, the README, the changelog and the Steam / T4 walks must not send a
        player to it, and the installation page carries no owner-only release notes."""
        from tools import make_release
        self.assertIn("run.cmd", make_release.LAUNCHER_ITEMS)
        names = ["README.md", "CHANGELOG.md", "docs/LINUX_STEAM_DECK.md", "docs/T4_FIRST_RUN.md"]
        names += ["docs/" + name for name in PLAYER_PAGES]
        for name in names:
            with self.subTest(name=name):
                raw = (ROOT / name).read_bytes()
                self.assertNotRegex(raw, rb"\r(?!\n)")                     # no "\r" eaten into a carriage return
                text = raw.decode("utf-8").replace("Uninstall OpenRecomp.exe", "")
                self.assertNotIn("OpenRecomp.exe", text)
        installing = (ROOT / "docs" / "INSTALLING.md").read_text(encoding="utf-8")
        self.assertIn("OpenRecomp-FGC\\run.cmd", installing)
        for owner_only in ("Owner decisions before a release", "No release binary or zip was built",
                           "A Sunday release depends", "This release candidate is"):
            self.assertNotIn(owner_only, installing)

    def test_readme_known_issues_are_the_changelogs(self):
        """README says its known issues are 'the same list as in the changelog': the 0.1.9 points are all there."""
        readme = " ".join((ROOT / "README.md").read_text(encoding="utf-8").split())
        changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8").split("\n## v0.1.8", 1)[0]
        known = " ".join(changelog.split("### Known issues", 1)[1].split())
        for phrase in ("not with a real game start", 'still says "Ready" on its tile',
                       "launcher's Host / Join", "HON-MARU", "two-PC test", "1770"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, known)
                self.assertIn(phrase, readme)
        add_your_game = (ROOT / "docs" / "ADD_YOUR_GAME.md").read_text(encoding="utf-8")
        self.assertNotIn("until its author supplies the repository", add_your_game)

    def test_docs_stays_a_program_item_for_the_updater(self):
        import sys
        sys.path.insert(0, str(ROOT))
        from openrecomp import updater
        self.assertIn("docs", updater.PROGRAM_ITEMS)
        from tools import make_release
        self.assertIn("docs", make_release.LAUNCHER_ITEMS)


if __name__ == "__main__":
    unittest.main()
