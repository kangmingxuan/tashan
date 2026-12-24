#!/usr/bin/env python3
"""Check the skills, links, and public-file hygiene of this repository."""

import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS = sorted(path for path in (ROOT / "skills").iterdir() if path.is_dir())
INSTRUCTIONS = sorted((ROOT / "instructions").glob("*.md"))
NAME = re.compile(r"\A[a-z0-9]+(?:-[a-z0-9]+)*\Z")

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
# What a copied AGENTS.md file cannot follow. The checks cover common Markdown forms
# outside code blocks. Review catches rare forms.
CODE_BLOCK = re.compile(r"(?ms)^\s*(```|~~~).*?^\s*\1")
INLINE_CODE = re.compile(r"`[^`\n]+`")
DEPENDENCIES = {
    "import": re.compile(r"(?m)^\s*(?:(?:[-*+]|\d+[.)])\s+)?@[\w~.-]*[/.][\w~/.-]+"),
    "relative link": re.compile(r"\]\(\s*<?(?![a-z]+:|#)[^)\s<>]"),
    "relative reference": re.compile(r"(?m)^\s*\[[^\]]+\]:\s*<?(?![a-z]+:|#)[^\s<>]"),
}
CHINESE = re.compile(r"[\u3400-\u9fff]")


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
                # Boolean checks keep frontmatter text out of the failure output.
                self.assertTrue(set(fields) <= FRONTMATTER_KEYS, "unknown frontmatter key")
                self.assertTrue(fields.get("name") == skill.name, "name differs from the directory")
                self.assertRegex(skill.name, NAME)
                self.assertLessEqual(len(skill.name), 64)
                self.assertTrue(1 <= len(fields.get("description", "")) <= 1024)
                self.assertLessEqual(len(fields.get("compatibility", "")), 500)

    def test_readme_lists_every_skill(self):
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        for skill in SKILLS:
            with self.subTest(skill=skill.name):
                # A boolean check keeps the README text out of the failure output.
                self.assertTrue(f"(skills/{skill.name}/SKILL.md)" in readme)

    def test_instructions_are_self_contained(self):
        self.assertTrue(INSTRUCTIONS, "no AGENTS.md file found")
        for path in INSTRUCTIONS:
            text = path.read_text(encoding="utf-8")
            prose = INLINE_CODE.sub("", CODE_BLOCK.sub("", text))
            with self.subTest(file=path.name):
                self.assertRegex(path.stem, NAME)
                # Report the kind of problem only. CI logs are public.
                found = [kind for kind, pattern in DEPENDENCIES.items() if pattern.search(prose)]
                if CHINESE.search(text):
                    found.append("Chinese text")
                self.assertEqual(found, [])

    def test_readme_lists_every_instruction_file(self):
        rows = [line for line in (ROOT / "README.md").read_text(encoding="utf-8").splitlines()
                if line.startswith("|")]
        for path in INSTRUCTIONS:
            with self.subTest(file=path.name):
                link = re.compile(rf"\]\((?:\./)?instructions/{re.escape(path.name)}\)")
                self.assertTrue(any(link.search(row) for row in rows))

    def test_referenced_files_exist(self):
        for path in repository_files():
            # The self-containment check covers the links of published AGENTS.md files.
            if path.suffix != ".md" or path in INSTRUCTIONS:
                continue
            text = path.read_text(encoding="utf-8")
            targets = [
                (path.parent, link.split("#")[0]) for link in LINK.findall(text)
                if not re.match(r"[a-z]+:|#", link)
            ]
            for skill in SKILLS:
                if skill in path.parents:
                    targets += [(skill, name) for name in SKILL_PATH.findall(text)]
            # Name a missing target by its position only. CI logs are public.
            for number, (base, name) in enumerate(targets, 1):
                with self.subTest(file=path.name, link=number):
                    try:
                        found = (base / name).exists()
                    except OSError:  # For example, a name that is too long.
                        found = False
                    self.assertTrue(found)

    def test_files_are_clean(self):
        files = repository_files()
        self.assertTrue(files)
        for path in files:
            text = path.read_bytes().decode("utf-8")
            with self.subTest(file=str(path.relative_to(ROOT))):
                self.assertFalse("\r" in text, "carriage return")
                self.assertTrue(text.endswith("\n"))
                # Report the kind of leak only. CI logs are public.
                found = [kind for kind, pattern in LEAKS.items() if pattern.search(text)]
                self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main()
