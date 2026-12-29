"""What the npm package (pi) carries, from package.json's `files`, and the Agent Plugins manifest (Hermes).

  python3 tests/test_package.py     # plain Python: reads the files, needs neither npm nor KiCad

The skills link to files in docs/ and library/. A checkout has them all; the npm package has only what `files` names,
so a skill that gains a link, or a new skill, would reach pi's users broken without a word.
"""
import json
import os
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = json.loads((ROOT / "package.json").read_text())
SKILLS = sorted(p.parent for p in (ROOT / "skills").glob("*/SKILL.md"))


def prose(text):
    """The text without fenced blocks and code spans, whose links are examples."""
    return re.sub(r"`[^`\n]*`", "", re.sub(r"^```.*?^```", "", text, flags=re.M | re.S))


def packed(path):
    rel = path.relative_to(ROOT).as_posix()
    return any(rel == f or (f.endswith("/") and rel.startswith(f)) for f in PACKAGE["files"])


class Package(unittest.TestCase):
    def test_files_exist(self):
        for f in PACKAGE["files"]:
            self.assertTrue((ROOT / f).exists(), f)

    def test_every_skill_is_declared(self):
        self.assertEqual(sorted(PACKAGE["pi"]["skills"]), [p.relative_to(ROOT).as_posix() for p in SKILLS])

    def test_links_resolve_inside_the_package(self):
        pages = [p for p in ROOT.glob("**/*.md") if packed(p)]
        self.assertGreater(len(pages), len(SKILLS))
        links = 0
        for page in pages:
            for link in re.findall(r"\]\(([^)#\s]+)", prose(page.read_text())):
                if re.match(r"[a-z]+:", link):
                    continue
                links += 1
                target = Path(os.path.normpath(page.parent / link))
                with self.subTest(page=page.relative_to(ROOT).as_posix(), link=link):
                    self.assertTrue(target.is_file(), "no such file")
                    self.assertTrue(packed(target), "not in package.json's files")
        self.assertGreater(links, 0)

    def test_files_named_in_prose_are_packed(self):
        """The skills also name the kit's own files without a link: "this kit's `docs/CONVENTIONS.md`"."""
        for page in (ROOT / "skills").glob("*/*.md"):
            for name in re.findall(r"`((?:docs|library)/[A-Z-]+\.md)`", page.read_text()):
                with self.subTest(page=page.relative_to(ROOT).as_posix(), name=name):
                    self.assertTrue(packed(ROOT / name), "not in package.json's files")


class AgentPlugin(unittest.TestCase):
    def test_manifest(self):
        m = json.loads((ROOT / "plugin.json").read_text())
        self.assertEqual(m["$schema"], "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json")
        self.assertEqual(m["name"], PACKAGE["name"])
        self.assertNotIn("version", m, "release.py doesn't write this one; the commit is the version")


if __name__ == "__main__":
    unittest.main()
