import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts'))  # runtime/ importable under unittest and pytest
import argparse
import contextlib
import io
import re
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
LINK = re.compile(r"\[[^]\n]*\]\(([^)\s]+)\)")
PLAN_COMMAND = re.compile(r"python (plan\.py [^`\n]*)")
# No shipped document may link outside the package, with one exception: SKILL.md links the two
# shared Fabric authentication sections by the path that resolves under skills/ in
# skills-for-fabric, whose quality gate blocks a skill that explains sign-in itself.
SHARED_AUTH_TARGETS = {
    'SKILL.md': {
        '../../common/COMMON-CORE.md#authentication--token-acquisition',
        '../../common/COMMON-CLI.md#authentication-recipes',
    },
}


def outside_root_links(document):
    for target in LINK.findall(document.read_text(encoding="utf-8")):
        url = urlsplit(target)
        if url.scheme or url.netloc or not url.path:
            continue
        path = (document.parent / unquote(url.path)).resolve()
        if path != ROOT and ROOT not in path.parents:
            yield target, path


def unapproved_outside_links():
    documents = sorted({ROOT / 'SKILL.md', ROOT / 'README.md',
                        *(ROOT / 'references').rglob('*.md')})
    for document in documents:
        approved = SHARED_AUTH_TARGETS.get(document.relative_to(ROOT).as_posix(), set())
        for target, path in outside_root_links(document):
            if target not in approved:
                yield document.relative_to(ROOT).as_posix(), target, path


class PackageLinkBoundary(unittest.TestCase):
    def test_relative_links_outside_package_require_exact_approval(self):
        with tempfile.TemporaryDirectory() as directory:
            document = Path(directory) / 'guide.md'
            document.write_text('[escape](../outside.md)\n', encoding='utf-8')
            outside = list(outside_root_links(document))
            self.assertEqual([target for target, _ in outside], ['../outside.md'])

    def test_shipped_markdown_links_stay_inside_the_package(self):
        self.assertEqual(list(unapproved_outside_links()), [])


def local_links(document):
    for target in LINK.findall(document.read_text(encoding="utf-8")):
        url = urlsplit(target)
        if not url.scheme and not url.netloc and url.path:
            path = (document.parent / unquote(url.path)).resolve()
            if path == ROOT or ROOT in path.parents:
                yield path


def heading_slug(heading):
    heading = re.sub(r"[`*_~]", "", heading.strip().lower())
    heading = re.sub(r"[^\w\s-]", "", heading, flags=re.UNICODE)
    return re.sub(r"\s", "-", heading)


class SkillReferences(unittest.TestCase):
    def test_token_guidance_links_the_shared_fabric_guidance(self):
        """Sign-in and token acquisition are linked, not restated; only this skill's own contract stays.

        skills-for-fabric blocks a SKILL.md that explains sign-in itself instead of linking the
        shared guidance, so the generic recipe lives there. Each document keeps what is specific
        to this skill: the variable a command reads and the audience the token is issued for.
        plan-cli may be named only as the owner of blank create and delete, never as a source of docs.
        """
        restated = re.compile(r"\baz login\b|get-access-token|--service-principal", re.I)
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("## Prerequisite Knowledge", skill)
        self.assertIn("(../../common/COMMON-CORE.md#authentication--token-acquisition)", skill)
        self.assertIn("(../../common/COMMON-CLI.md#authentication-recipes)", skill)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("common/COMMON-CLI.md#authentication-recipes)", readme)
        for document in (ROOT / "SKILL.md", ROOT / "README.md", ROOT / "references/plan-rest-api.md"):
            text = document.read_text(encoding="utf-8")
            with self.subTest(document=document.name):
                self.assertIn("FABRIC_TOKEN", text)
                self.assertIn("https://api.fabric.microsoft.com", text)
                self.assertNotIn("az account get-access-token", text)
                self.assertNotRegex(text, r"plan-cli/|sqldb-cli")
        for guide in [ROOT / "SKILL.md", *sorted((ROOT / "references").glob("*.md"))]:
            with self.subTest(guide=guide.name):
                self.assertNotRegex(guide.read_text(encoding="utf-8"), restated)
        # A guide is read on its own, so it names no document outside itself, shared or not.
        for guide in sorted((ROOT / "references").glob("*.md")):
            with self.subTest(guide=guide.name):
                self.assertNotRegex(guide.read_text(encoding="utf-8"), r"COMMON-(?:CORE|CLI)|\bcommon/")

    def test_guides_run_commands_instead_of_showing_python_to_write(self):
        # An agent told to import the runtime writes code that costs tokens and breaks when a
        # signature changes. A guide names the command that does the work; requests are JSON.
        # A call into the runtime is refused in a code block of any language, not only python.
        import ast

        names = {node.name for path in (ROOT / "scripts/runtime").glob("*.py")
                 for node in ast.parse(path.read_text(encoding="utf-8")).body
                 if isinstance(node, ast.FunctionDef) and not node.name.startswith("_")}
        runtime_call = re.compile(r"(?<![\w$-])(?:" + "|".join(sorted(map(re.escape, names), key=len, reverse=True)) + r")\s*\(")
        for guide in sorted((ROOT / "references").glob("*.md")):
            text = guide.read_text(encoding="utf-8")
            with self.subTest(guide=guide.name):
                self.assertNotRegex(text, r"(?m)^```(?:python|py)\b")
                self.assertNotRegex(text, r"(?m)^\s*(?:from runtime\b|import runtime\b)")
                for block in re.findall(r"(?ms)^```[^\n]*\n(.*?)^```", text):
                    self.assertNotRegex(block, runtime_call)

    def test_all_markdown_guides_are_one_hop_from_skill(self):
        guides = set((ROOT / "references").rglob("*.md"))
        links = set(local_links(ROOT / "SKILL.md"))
        self.assertEqual(guides - links, set())
        self.assertEqual({path for path in links if not path.exists()}, set())
        for guide in guides:
            with self.subTest(guide=guide.relative_to(ROOT)):
                self.assertEqual(guides.intersection(local_links(guide)) - {guide}, set())

    def test_long_references_have_contents_lists(self):
        for guide in sorted((ROOT / "references").glob("*.md")):
            text = guide.read_text(encoding="utf-8")
            if len(text.splitlines()) <= 100:
                continue
            with self.subTest(guide=guide.name):
                self.assertIn("## Contents", text)
                contents = text.split("## Contents", 1)[1].split("\n## ", 1)[0]
                links = LINK.findall(contents)
                headings = re.findall(r"(?m)^## (.+)$", text)
                self.assertTrue(links)
                self.assertTrue(all(target.startswith("#") for target in links))
                expected = [heading_slug(h) for h in headings if h != "Contents"]
                self.assertCountEqual([target[1:] for target in links], expected)

    def test_documented_plan_commands_parse(self):
        import plan

        parse = argparse.ArgumentParser.parse_args

        class Parsed(Exception):
            pass

        def parse_only(parser):
            parse(parser)
            raise Parsed

        documents = sorted((ROOT / "references").glob("*.md")) + [ROOT / "SKILL.md", ROOT / "README.md"]
        for document in documents:
            for line in PLAN_COMMAND.findall(document.read_text(encoding="utf-8")):
                argv = shlex.split(line.strip().rstrip("."))
                if "--help" in argv:
                    continue
                with self.subTest(document=document.name, command=line), \
                        patch.object(sys, "argv", argv), \
                        patch.object(argparse.ArgumentParser, "parse_args", parse_only), \
                        contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(Parsed):
                        plan.main()
