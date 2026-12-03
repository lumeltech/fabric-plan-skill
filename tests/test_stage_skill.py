"""What ships is the skill folder alone; everything else stays in this repository."""
import contextlib
import importlib.util
import io
import json
import re
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("stage_skill", ROOT / "tests/stage_skill.py")
stager = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stager)

NAME = stager.skill_name()
RELATIVE_LINK = re.compile(r"\]\((?!https?://|#|mailto:)([^)\s#]+)")
# The two shared Fabric authentication documents resolve in a skills repository, beside skills/.
SHARED = {"../../common/COMMON-CORE.md", "../../common/COMMON-CLI.md"}


class StagedSkillFolder(unittest.TestCase):
    def test_skill_folder_holds_only_what_an_agent_uses(self):
        with tempfile.TemporaryDirectory() as out:
            skill = stager.stage(out)
            self.assertEqual(skill, Path(out) / "skills" / NAME)
            self.assertEqual({p.name for p in skill.iterdir()}, {"SKILL.md", "references", "scripts", "assets"})
            self.assertEqual({p.name for p in Path(out).iterdir()}, {"skills", "common"})
            staged = {p.relative_to(skill).as_posix() for p in skill.rglob("*") if p.is_file()}
            # Repository material never rides along: tests, CI, release notes, manifests, the README.
            self.assertEqual([n for n in staged if re.match(r"(tests|\.github|\.changeset)/|README|LICENSE$|apm\.yml", n)], [])
            for needed in ("scripts/plan.py", "scripts/runtime/transport.py", "scripts/runtime/public_routes.json",
                           "assets/catalog/module-routing.json", "assets/schemas/manifest.json",
                           "scripts/vendor/lzutf8/LICENSE.txt", "assets/THIRD-PARTY-NOTICES.md"):
                self.assertIn(needed, staged)
            self.assertEqual(stager.check(skill), [])

    def test_staged_instructions_link_only_inside_the_folder_or_to_shared_guidance(self):
        with tempfile.TemporaryDirectory() as out:
            skill = stager.stage(out)
            targets = set(RELATIVE_LINK.findall((skill / "SKILL.md").read_text(encoding="utf-8")))
            self.assertTrue(SHARED <= targets)
            for target in sorted(targets):
                with self.subTest(link=target):
                    self.assertTrue((skill / target).is_file())
            self.assertEqual(
                {name.relative_to(ROOT).as_posix() for name in (ROOT / "common").rglob("*.md")},
                set(stager.shared_guidance()),
            )

    def test_staged_files_match_the_working_tree_byte_for_byte(self):
        # Pinned schemas and the vendored library are checked by hash at run time.
        with tempfile.TemporaryDirectory() as out:
            skill = stager.stage(out)
            for path in (p for p in skill.rglob("*") if p.is_file()):
                self.assertEqual(path.read_bytes(), (ROOT / path.relative_to(skill)).read_bytes(), path.name)
            for name in stager.shared_guidance():
                staged = Path(out) / name
                self.assertTrue(staged.is_file())
                self.assertEqual(staged.read_bytes(), (ROOT / name).read_bytes())

    def test_evals_stage_beside_the_skill_never_inside_it(self):
        with tempfile.TemporaryDirectory() as out:
            skill = stager.stage(out, with_evals=True)
            evals = Path(out) / "tests/evals"
            for suite in (NAME, NAME + "-fulleval", NAME + "-connected"):
                self.assertTrue((evals / suite / "eval.yaml").is_file(), suite)
            self.assertTrue((evals / "_graders" / NAME / "connected_grader.py").is_file())
            # Developer settings and the local guide stay behind.
            self.assertEqual(sorted(p.name for p in evals.iterdir()),
                             sorted(["_graders", NAME, NAME + "-connected", NAME + "-fulleval"]))
            self.assertFalse((skill / "tests").exists())
            self.assertEqual(stager.check(skill), [])

    def test_restaging_replaces_a_stale_skill_folder(self):
        with tempfile.TemporaryDirectory() as out:
            stale = stager.stage(out) / "references" / "left-over.md"
            stale.write_text("stale", encoding="utf-8")
            stager.stage(out)
            self.assertFalse(stale.exists())

    def test_check_reports_strays_bytecode_and_forbidden_literals(self):
        with tempfile.TemporaryDirectory() as out:
            skill = stager.stage(out)
            (skill / "tests").mkdir()
            (skill / "tests" / "notes.md").write_text("run the " + "Val" + "ly evals", encoding="utf-8")
            (skill / "scripts" / "__pycache__").mkdir()
            (skill / "scripts" / "__pycache__" / "plan.cpython-311.pyc").write_bytes(b"\0")
            problems = stager.check(skill)
            self.assertIn("unexpected entry in the skill folder: tests", problems)
            self.assertTrue(any(p.startswith("bytecode in the skill folder") for p in problems))
            self.assertTrue(any("forbidden literal" in p and "tests/notes.md" in p for p in problems))

    def test_target_repository_policy_supplies_the_forbidden_literals(self):
        with tempfile.TemporaryDirectory() as out:
            policy = Path(out) / stager.POLICY
            policy.parent.mkdir(parents=True)
            policy.write_text(json.dumps({"globalForbiddenLiterals": [{"literal": "Internal-Host.example"}]}))
            self.assertEqual(stager.forbidden_literals(out), ("internal-host.example",))
            skill = stager.stage(out)
            self.assertEqual(stager.check(skill, stager.forbidden_literals(out)), [])
            (skill / "references" / "runtime-guide.md").write_text("see internal-host.example", encoding="utf-8")
            self.assertEqual(stager.check(skill, stager.forbidden_literals(out)),
                             ["forbidden literal 'internal-host.example' in references/runtime-guide.md"])
        with tempfile.TemporaryDirectory() as out:
            self.assertEqual(stager.forbidden_literals(out), stager.LOCAL_FORBIDDEN)
            policy = Path(out) / stager.POLICY
            policy.parent.mkdir(parents=True)
            policy.write_text(json.dumps({"globalForbiddenLiterals": [{"literal": "Shared-Secret"}]}))
            skill = stager.stage(out)
            (Path(out) / "common" / "COMMON-CORE.md").write_text("Shared-Secret", encoding="utf-8")
            self.assertEqual(
                stager.check(skill, stager.forbidden_literals(out)),
                ["forbidden literal 'shared-secret' in common/COMMON-CORE.md"],
            )

    def test_command_line_stages_and_reports(self):
        with tempfile.TemporaryDirectory() as out, contextlib.redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(stager.main(["--out", out, "--with-evals"]), 0)
            self.assertIn("staged", printed.getvalue())
            self.assertTrue((Path(out) / "skills" / NAME / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
