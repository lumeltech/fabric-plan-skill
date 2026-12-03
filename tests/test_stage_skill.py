"""What ships is the skill folder alone; everything else stays in this repository."""
import contextlib
import fnmatch
import importlib.util
import io
import json
import os
import re
import subprocess
import sys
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
# How shipped text and code name an asset: a path under assets/, or the runtime's ASSETS / '...'.
ASSET_PATH = re.compile(r"assets/(?:catalog|schemas|fixtures|examples)/[A-Za-z0-9_./*-]*|assets/[A-Za-z0-9_-]+\.(?:json|md)")
RUNTIME_ASSET = re.compile(r"ASSETS ?/ ?['\"]([^'\"]+)['\"]")


def named_assets(skill):
    """Asset paths that the staged instructions, guides, catalog, CLI, runtime or examples name."""
    sources = [skill / "SKILL.md", *skill.glob("references/*.md"), *skill.glob("assets/catalog/*.json"),
               *skill.glob("assets/*.md"), *skill.glob("assets/examples/**/*.py"),
               *(path for path in skill.glob("scripts/**/*")
                 if path.suffix in (".py", ".cjs") and "vendor" not in path.parts)]
    names = set()
    for source in sources:
        text = source.read_text(encoding="utf-8", errors="replace")
        names.update(match.rstrip("/.,;:)") for match in ASSET_PATH.findall(text))
        names.update("assets/" + match.rstrip("/") for match in RUNTIME_ASSET.findall(text))
    return names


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
                           "scripts/vendor/lzutf8/LICENSE.txt", "assets/THIRD-PARTY-NOTICES.md",
                           "assets/CONTRIBUTION.md"):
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
            # The whole copy is staged, with the licence and source note that must travel with it.
            self.assertEqual(
                {name.relative_to(ROOT).as_posix() for name in (ROOT / "common").rglob("*") if name.is_file()},
                set(stager.shared_guidance()),
            )
            for notice in ("common/LICENSE", "common/README.md"):
                self.assertIn(notice, stager.shared_guidance())
            self.assertIn("Microsoft Corporation", (ROOT / "common/LICENSE").read_text(encoding="utf-8"))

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

    def test_only_assets_that_shipped_text_or_code_names_are_staged(self):
        # Examples and fixtures ship when a command reads them or a guide, the catalog or SKILL.md
        # names them. Anything else serves the unit tests and stays in this repository, listed
        # under repository-only-assets. Both directions are checked, so the list cannot go stale.
        with tempfile.TemporaryDirectory() as out:
            skill = stager.stage(out)
            names = named_assets(skill)
            staged = sorted(p.relative_to(skill).as_posix() for p in skill.glob("assets/**/*") if p.is_file())
            example_folders = {str(Path(name).parent) for name in names
                               if name.endswith(".py") and name.startswith("assets/examples/")}

            def named(asset):
                return (any(asset == name or asset.startswith(name + "/") or fnmatch.fnmatchcase(asset, name)
                            for name in names)
                        # an example script reads the files beside it
                        or str(Path(asset).parent) in example_folders)

            unnamed = [a for a in staged if a.startswith(("assets/examples/", "assets/fixtures/")) and not named(a)]
            self.assertEqual(unnamed, [], "named nowhere in what ships: list it under repository-only-assets")
            missing = sorted(name for name in names if "*" not in name and not (skill / name).exists())
            self.assertEqual(missing, [], "named in what ships but not staged")
        tracked = set(stager.working_files(["assets/"]))
        for entry in stager.manifest()["classification"]["repository-only-assets"]:
            with self.subTest(entry=entry):
                self.assertTrue(any(name.startswith(entry) if entry.endswith("/") else fnmatch.fnmatchcase(name, entry)
                                    for name in tracked), "entry matches no file")

    def test_the_staged_skill_runs_without_the_rest_of_the_repository(self):
        # What ships must work on its own: the CLI, the bundled samples the instructions name, and
        # every example script a guide tells the agent to run.
        with tempfile.TemporaryDirectory() as out, tempfile.TemporaryDirectory() as work:
            skill = stager.stage(out)
            env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}

            def run(*argv):
                done = subprocess.run([sys.executable, *map(str, argv)], cwd=work, env=env, capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr[-600:])
                return done.stdout

            plan = skill / "scripts/plan.py"
            run(plan, "build", "--model", skill / "assets/fixtures/model.json",
                "--spec", skill / "assets/fixtures/finance-spec.json", "--out", "trial")
            self.assertTrue((Path(work) / "trial/envelope.json").is_file())
            self.assertIn("Local discovery only", run(plan, "discover", "rolling forecast"))
            self.assertEqual(len(json.loads(run(plan, "usecase", "list"))), 5)
            self.assertIn("# Build and inspect", run(plan, "reference", "runtime-guide.md"))
            scripts = sorted(name for name in named_assets(skill) if name.endswith(".py"))
            self.assertEqual(scripts, ["assets/examples/infobridge-lineage/build.py",
                                       "assets/examples/onelake-linked-values/build.py",
                                       "assets/examples/powertable-lookups/build.py"])
            for index, script in enumerate(scripts):
                run(skill / script, f"example-{index}")
                self.assertTrue(any((Path(work) / f"example-{index}").iterdir()), script)

    def checkout(self, folder, *, ownership=True, sibling=True):
        """A minimal skills repository: shared guidance, another skill and evals of its own."""
        files = {
            "common/COMMON-CORE.md": "upstream core, newer than this repository's copy\n",
            "common/COMMON-CLI.md": "upstream cli\n",
            "common/ONLY-UPSTREAM.md": "a shared document this repository has no copy of\n",
            "plugins/fabric-skills/.github/plugin/plugin.json": '{"skills": ["./skills/other-cli"]}\n',
            "tests/evals/other-cli/eval.yaml": "name: other\n",
            "tests/evals/_graders/other-cli/verify.py": "print('other')\n",
            "README.md": "the repository's own readme\n",
        }
        if ownership:
            files[".github/skill-ownership.yml"] = "skills: {}\n"
        if sibling:
            files["skills/other-cli/SKILL.md"] = "---\nname: other-cli\n---\n"
        for name, text in files.items():
            path = Path(folder) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return {name: (Path(folder) / name).read_bytes() for name in files}

    def test_staging_into_a_skills_repository_writes_only_the_skill_and_its_evals(self):
        # A contribution must not edit files the repository's maintainers own. Its shared guidance
        # in particular: overwriting it would revert upstream changes for every skill.
        ours = (f"skills/{NAME}/", f"tests/evals/{NAME}", f"tests/evals/_graders/{NAME}/")
        for marks in ({"ownership": True, "sibling": True}, {"ownership": True, "sibling": False},
                      {"ownership": False, "sibling": True}):
            with self.subTest(**marks), tempfile.TemporaryDirectory() as out:
                before = self.checkout(out, **marks)
                self.assertTrue(stager.is_skills_repository(out))
                skill = stager.stage(out, with_evals=True)
                after = {p.relative_to(out).as_posix(): p for p in Path(out).rglob("*") if p.is_file()}
                for name, content in before.items():
                    self.assertEqual(after[name].read_bytes(), content, name)
                self.assertEqual([name for name in after if name not in before and not name.startswith(ours)], [])
                self.assertTrue((skill / "SKILL.md").is_file())
                # The two shared links resolve against the repository's own copy.
                self.assertTrue((skill / "../../common/COMMON-CORE.md").resolve().is_file())
                # That copy is the maintainers' to check: a literal there is not this tool's finding.
                (Path(out) / "common/ONLY-UPSTREAM.md").write_text("run the " + "Val" + "ly evals", encoding="utf-8")
                self.assertEqual(stager.check(skill), [])

    def test_a_standalone_folder_gets_the_shared_guidance_and_restaging_refreshes_it(self):
        with tempfile.TemporaryDirectory() as out:
            self.assertFalse(stager.is_skills_repository(out))
            stager.stage(out)
            core = Path(out) / "common/COMMON-CORE.md"
            core.write_text("edited after staging", encoding="utf-8")
            # Its only skill is this one, so it is still a standalone folder and the copy is ours.
            self.assertFalse(stager.is_skills_repository(out))
            stager.stage(out)
            self.assertEqual(core.read_bytes(), (ROOT / "common/COMMON-CORE.md").read_bytes())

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
            self.assertIn("staged the shared guidance beside it", printed.getvalue())
            self.assertTrue((Path(out) / "skills" / NAME / "SKILL.md").is_file())
        with tempfile.TemporaryDirectory() as out, contextlib.redirect_stdout(io.StringIO()) as printed:
            self.checkout(out)
            self.assertEqual(stager.main(["--out", out, "--with-evals"]), 0)
            self.assertIn("left the repository's own common/ untouched", printed.getvalue())
            self.assertIn("ownership entry", printed.getvalue())


if __name__ == "__main__":
    unittest.main()
