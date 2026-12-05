"""0.1.9: README.md and the shipped player pages point only at files the zip really carries.

The release zip leaves out the developer pages, CHANGELOG.md and every picture (decision CD3: the logo files are in
`t4_test_bundle.OMITTED_BRANDING`). A relative link, `src` or `srcset` to such a file is a dead link on the player's
PC, so those point at the repository by full URL. This test reads the real files: README.md and every name in
`package_release.SOURCE_GROUPS["docs"]`.
"""
import importlib.util
from pathlib import Path, PurePosixPath
import posixpath
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = ("https://github.com/TheWishin/OpenRecomp-FGC/blob/main/",
              "https://raw.githubusercontent.com/TheWishin/OpenRecomp-FGC/main/")


def _module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


package = _module("shipped_links_package", ROOT / "tools" / "package_release.py")
bundle = _module("shipped_links_bundle", ROOT / "tools" / "t4_test_bundle.py")

FENCE = re.compile(r"^(```|~~~).*?^\1[^\n]*$", re.M | re.S)
CODE_SPAN = re.compile(r"`[^`\n]*`")
INLINE = re.compile(r"\]\(\s*(<[^>]*>|[^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")
REFERENCE = re.compile(r"^\s{0,3}\[[^\]]+\]:\s*(<[^>]*>|\S+)", re.M)
SRC = re.compile(r"""\bsrc\s*=\s*["']([^"']*)["']""", re.I)
SRCSET = re.compile(r"""\bsrcset\s*=\s*["']([^"']*)["']""", re.I)
SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")


def shipped_files():
    """What the launcher zip carries from the source tree (beside the runtime), as repository paths."""
    names = set(package.SOURCE_FILES) - set(bundle.OMITTED_BRANDING)
    names.update(("run.cmd", "requirements.txt"))
    return names


def checked_pages():
    return ["README.md"] + ["docs/" + name for name in package.SOURCE_GROUPS["docs"]]


def targets(text):
    """Every link, src and srcset target of a Markdown page (code blocks and code spans are not links)."""
    text = CODE_SPAN.sub("", FENCE.sub("", text))
    found = [m.group(1) for m in INLINE.finditer(text)]
    found += [m.group(1) for m in REFERENCE.finditer(text)]
    found += [m.group(1) for m in SRC.finditer(text)]
    for m in SRCSET.finditer(text):
        found += [candidate.split()[0] for candidate in m.group(1).split(",") if candidate.split()]
    return [t[1:-1] if t.startswith("<") and t.endswith(">") else t for t in found]


def local_target(page, target):
    """The repository path a relative target names from `page`, or None for a URL or an anchor of the page."""
    if not target or target.startswith("#") or SCHEME.match(target) or target.startswith("//"):
        return None
    path = target.split("#", 1)[0].split("?", 1)[0]
    if not path:
        return None
    if path.startswith("/"):
        return posixpath.normpath(path.lstrip("/"))
    return posixpath.normpath(posixpath.join(str(PurePosixPath(page).parent), path))


def dead_links(pages, read, shipped):
    """(page, target) for each relative target that is not in `shipped`."""
    dead = []
    for page in pages:
        for target in targets(read(page)):
            local = local_target(page, target)
            if local is not None and local not in shipped:
                dead.append((page, target))
    return dead


def read(page):
    return (ROOT / page).read_text(encoding="utf-8")


class ShippedLinks(unittest.TestCase):
    def test_every_relative_link_src_and_srcset_is_in_the_zip(self):
        self.assertEqual(dead_links(checked_pages(), read, shipped_files()), [])

    def test_the_checked_pages_are_the_shipped_ones(self):
        for page in checked_pages():
            with self.subTest(page=page):
                self.assertIn(page, package.SOURCE_FILES)
                self.assertTrue((ROOT / page).is_file())
        self.assertEqual(len(checked_pages()), 1 + len(package.SOURCE_GROUPS["docs"]))

    def test_the_readme_logo_is_not_a_picture_the_zip_leaves_out(self):
        text = read("README.md")
        pictures = [t for t in targets(text) if t.lower().endswith((".svg", ".png", ".jpg", ".ico"))]
        self.assertTrue(pictures)
        for target in pictures:
            with self.subTest(target=target):
                self.assertTrue(target.startswith(REPOSITORY[1]), target)

    def test_full_repository_links_name_files_that_exist(self):
        prefix = re.compile("|".join(re.escape(p) for p in REPOSITORY))
        seen = 0
        for page in checked_pages():
            for target in targets(read(page)):
                m = prefix.match(target)
                if not m:
                    continue
                seen += 1
                path = target[m.end():].split("#", 1)[0]
                with self.subTest(page=page, target=target):
                    self.assertTrue((ROOT / path).is_file(), path)
        self.assertGreater(seen, 0)

    def test_the_check_finds_dead_links(self):
        pages = {
            "README.md": '<img src="openrecomp/ui/assets/logo-wordmark.svg">\n'
                         '<source srcset="openrecomp/ui/assets/icon.svg 1x, openrecomp/ui/assets/logo-mark.svg 2x">\n'
                         "[log](CHANGELOG.md) [ok](docs/TAG2.md) [ok2](docs/UPDATES.md#top) [web](https://x.example/a.md)\n"
                         "[split\ntext](docs/PACKAGING.md) `[code](docs/HAND_CHECK.md)`\n"
                         "```\n[fenced](docs/RELEASING.md)\n```\n[ref]: docs/ADD_YOUR_GAME.md\n",
            "docs/INSTALLING.md": "[keys](RELEASE_KEYS.md) [up](../LICENSE) [self](#here) [sib](T4_ONLINE.md)\n",
        }
        dead = dead_links(list(pages), pages.__getitem__, shipped_files())
        self.assertEqual(sorted(dead), sorted([
            ("README.md", "openrecomp/ui/assets/logo-wordmark.svg"),
            ("README.md", "openrecomp/ui/assets/icon.svg"),
            ("README.md", "openrecomp/ui/assets/logo-mark.svg"),
            ("README.md", "CHANGELOG.md"),
            ("README.md", "docs/PACKAGING.md"),
            ("README.md", "docs/ADD_YOUR_GAME.md"),
            ("docs/INSTALLING.md", "RELEASE_KEYS.md"),
        ]))


if __name__ == "__main__":
    unittest.main()
