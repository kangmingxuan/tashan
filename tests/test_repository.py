#!/usr/bin/env python3
"""Check the skills, links, and public-file hygiene of this repository."""

import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = sorted(path for path in (ROOT / "skills").iterdir() if path.is_dir())

# The Agent Skills specification, plus one Claude Code extension.
FRONTMATTER_KEYS = {
    "name", "description", "license", "compatibility", "metadata", "allowed-tools",
    "disable-model-invocation",
}
LEAKS = {
    "home path": re.compile(r"/(?:Users|home)/[A-Za-z0-9._-]+/|[A-Za-z]:\\Users\\\w"),
    "email address": re.compile(r"\b[\w.%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b"),
    "GitHub token": re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_\w{20,})"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
LINK = re.compile(r"\]\(([^)\s]+)\)")
SKILL_PATH = re.compile(r"`((?:references|scripts|assets)/[\w./-]+)`")


def repository_files():
    output = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        stdout=subprocess.PIPE, check=True,
    ).stdout.decode("utf-8")
    return [ROOT / name for name in output.split("\0") if name and (ROOT / name).is_file()]


def frontmatter(skill):
    text = (skill / "SKILL.md").read_text(encoding="utf-8")
    match = re.match(r"---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        raise AssertionError(f"{skill.name}: no frontmatter")
    fields = {}
    for line in match.group(1).splitlines():
        if not line.startswith((" ", "#")):
            key, _, value = line.partition(":")
            fields[key] = value.strip().strip("\"'")
    return fields


class RepositoryTests(unittest.TestCase):
    def test_skills_follow_the_specification(self):
        self.assertTrue(SKILLS, "no skill found")
        for skill in SKILLS:
            with self.subTest(skill=skill.name):
                fields = frontmatter(skill)
                self.assertEqual(set(fields) - FRONTMATTER_KEYS, set())
                self.assertEqual(fields.get("name"), skill.name)
                self.assertRegex(skill.name, r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z")
                self.assertLessEqual(len(skill.name), 64)
                self.assertTrue(1 <= len(fields.get("description", "")) <= 1024)
                self.assertLessEqual(len(fields.get("compatibility", "")), 500)

    def test_readme_lists_every_skill(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for skill in SKILLS:
            self.assertIn(f"(skills/{skill.name}/SKILL.md)", readme)

    def test_referenced_files_exist(self):
        for path in repository_files():
            if path.suffix != ".md":
                continue
            text = path.read_text(encoding="utf-8")
            targets = [
                (path.parent, link.split("#")[0]) for link in LINK.findall(text)
                if not re.match(r"[a-z]+:|#", link)
            ]
            for skill in SKILLS:
                if skill in path.parents:
                    targets += [(skill, name) for name in SKILL_PATH.findall(text)]
            for base, name in targets:
                with self.subTest(file=path.name, target=name):
                    self.assertTrue((base / name).exists())

    def test_files_are_clean(self):
        files = repository_files()
        self.assertTrue(files)
        for path in files:
            text = path.read_bytes().decode("utf-8")
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertNotIn("\r", text)
                self.assertTrue(text.endswith("\n"))
                # Report the kind of leak only. CI logs are public.
                found = [kind for kind, pattern in LEAKS.items() if pattern.search(text)]
                self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
