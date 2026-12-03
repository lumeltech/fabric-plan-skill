import json
import re
import sys
import unittest
from pathlib import Path

import yaml


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))  # runtime/ importable under unittest and pytest


class EnterpriseMetadataTests(unittest.TestCase):
    def test_apm_manifest_matches_skill_front_matter(self):
        manifest = (ROOT / "apm.yml").read_text(encoding="utf-8")
        self.assertNotIn("gen_apm_manifests", manifest)
        self.assertIn("name: fabric-plan-skill\n", manifest)
        self.assertIn("version: 1.0.0\n", manifest)
        self.assertIn("author: Lumel Technologies Inc.\n", manifest)
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        front = skill.split("---")[1]
        metadata = yaml.safe_load(front)
        manifest_metadata = yaml.safe_load(manifest)
        self.assertEqual(manifest_metadata["name"], metadata["name"])
        self.assertTrue(
            metadata["description"].startswith(manifest_metadata["description"]),
            "the manifest description must not drift from the SKILL.md trigger text",
        )

    def test_description_fits_the_bundle_startup_budget(self):
        # Only name and description load at startup, and skills-for-fabric blocks a bundle whose
        # startup metadata passes 16,000 characters (165 of framing a skill plus each
        # description). Measured on 2 Dec 2026, the fabric-skills bundle stood at 15,547 without
        # this skill, which leaves 288 characters for this description. Re-measure with that
        # repository's quality checker before raising the figure. A `Triggers:` keyword list is
        # legacy there and spends the same budget, so the routing cues stay in the prose.
        description = yaml.safe_load((ROOT / "SKILL.md").read_text(encoding="utf-8").split("---")[1])[
            "description"
        ]
        self.assertLessEqual(len(description), 288)
        self.assertNotRegex(description, r"(?i)\btriggers?:")
        for cue in ("Fabric Planning", "(Plan)", "semantic model", "plan-cli", "powerbi-report-cli"):
            self.assertIn(cue, description)

    def test_skill_name_has_one_source(self):
        # The name in the SKILL.md front matter is the skill's folder name in a skills repository
        # and the value of the telemetry header. The transport reads it from there, so renaming
        # the skill is one edit plus the documents and folders this test names.
        from runtime import transport

        name = yaml.safe_load((ROOT / "SKILL.md").read_text(encoding="utf-8").split("---")[1])["name"]
        self.assertEqual(transport.FABRIC_SKILL_NAME, name)
        self.assertEqual(yaml.safe_load((ROOT / "apm.yml").read_text(encoding="utf-8"))["name"], name)
        self.assertEqual(json.loads((ROOT / "package-manifest.json").read_text())["package"], name)
        for document in [ROOT / "SKILL.md", *sorted((ROOT / "references").glob("*.md"))]:
            stated = re.findall(r"x-ms-fabric-skill[:=]\s*`?([A-Za-z0-9-]+)", document.read_text(encoding="utf-8"))
            with self.subTest(document=document.name):
                self.assertEqual(set(stated) - {name}, set())
        for suite in (name, name + "-fulleval"):
            self.assertTrue((ROOT / "tests/evals" / suite / "eval.yaml").is_file(), suite)

    def test_tool_versions_have_one_source(self):
        # The eval runner pins the Vally version once; the workflows read it from there. The
        # Python and Node.js floors SKILL.md states are the versions the workflows install.
        runner = (ROOT / "tests/run-evals.sh").read_text(encoding="utf-8")
        self.assertEqual(len(re.findall(r'(?m)^VALLY_VERSION="\d[\d.]*"$', runner)), 1)
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        python_floor = re.search(r"Python (\d+\.\d+)\+", skill)[1]
        node_floor = re.search(r"Node\.js (\d+)\+", skill)[1]
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"Python {python_floor} or later", readme)
        self.assertIn(f"Node.js {node_floor} or later", readme)
        for workflow in sorted((ROOT / ".github/workflows").glob("*.yml")):
            text = workflow.read_text(encoding="utf-8")
            with self.subTest(workflow=workflow.name):
                self.assertNotRegex(text, r"vally-cli@\d")
                self.assertEqual(set(re.findall(r'python-version: "([\d.]+)"', text)) - {python_floor}, set())
                self.assertEqual(set(re.findall(r'node-version: "(\d+)"', text)) - {node_floor}, set())

    def test_apm_manifest_is_lf_only(self):
        self.assertNotIn(b"\r\n", (ROOT / "apm.yml").read_bytes())

    def test_public_changeset_describes_user_visible_addition(self):
        changeset = (ROOT / ".changeset/PR-DRAFT-fabric-plan-skill.md").read_text(
            encoding="utf-8"
        )
        self.assertTrue(changeset.startswith("audience: public\n"))
        self.assertIn("### Added\n", changeset)
        self.assertIn("**`fabric-plan-skill`**", changeset)
        # A public fragment is copied word for word into public release notes, so it describes
        # what a user sees and names no internal machinery, module or size figure.
        internal_terms = re.compile(
            r"\bvally\b|\bevals?\b|eval\.yaml|\bgraders?\b|\bstimul(?:us|i)\b|\bpytest\b|\bunittest\b"
            r"|\btests?/|\.github/|scripts/|quality_checker|coverage_enforcement|(?-i:\bCI\b)"
            r"|\bruntime\.[a-z_]+|\b\d[\d,]* (?:modules|lines|subcommands)\b",
            re.I,
        )
        self.assertNotRegex(changeset, internal_terms)
        # One pair for the pull request: the public fragment and an internal sibling for the rest.
        self.assertEqual(
            sorted(path.name for path in (ROOT / ".changeset").glob("*.md")),
            ["PR-DRAFT-fabric-plan-skill-internal.md", "PR-DRAFT-fabric-plan-skill.md"],
        )
        sibling = (ROOT / ".changeset/PR-DRAFT-fabric-plan-skill-internal.md").read_text(encoding="utf-8")
        self.assertTrue(sibling.startswith("audience: internal\n"))

    def test_skill_has_guidance_and_examples_sections(self):
        skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        for heading in ("## Prerequisite Knowledge", "## Must/Prefer/Avoid", "### MUST DO", "### PREFER",
                        "### AVOID", "## Examples", "## Mode selection",
                        "## Terminal write -- the step you must not skip"):
            self.assertIn(heading, skill)
        # The terminal-write table names the one state-changing call of each writing mode.
        terminal = skill.split("## Terminal write -- the step you must not skip")[1].split("\n## ")[0]
        for call in ("`provision`", "`api create`", "`api update`", "None"):
            self.assertIn(call, terminal)
        self.assertIn("x-ms-fabric-skill: fabric-plan-skill", skill)
        self.assertIn("public Fabric APIs", skill)
        self.assertIn("explicit write authorization", skill)
        self.assertIn("belong to plan-cli", skill)
        self.assertIn("python scripts/plan.py build", skill)

    EVAL_SUITES = ("fabric-plan-skill", "fabric-plan-skill-fulleval", "fabric-plan-skill-connected")
    # The grader types the skills-for-fabric structure gate requires on every stimulus.
    LAYER_0 = {"skill-invocation", "completed", "output-not-matches", "wall-time", "token-budget",
               "tool-call-count", "turn-count", "error-count"}

    def eval_spec(self, suite):
        return yaml.safe_load((ROOT / "tests/evals" / suite / "eval.yaml").read_text(encoding="utf-8"))

    def test_fulleval_tags_cover_suite_and_every_stimulus(self):
        spec = self.eval_spec("fabric-plan-skill-fulleval")
        expected = {"type": "fulleval", "plan": "fabric-plan-skill"}
        self.assertEqual(spec["tags"], expected)
        # One stimulus per capability group, about a dozen, with a multi-turn session among them.
        self.assertGreaterEqual(len(spec["stimuli"]), 12)
        self.assertTrue(any(len(stimulus.get("turns", [])) >= 2 for stimulus in spec["stimuli"]))
        for stimulus in spec["stimuli"]:
            with self.subTest(stimulus=stimulus["name"]):
                # No tier and no skill tag: the full eval runs only in its own suite.
                self.assertEqual(stimulus["tags"], expected)

    def test_every_eval_stimulus_carries_all_three_grader_layers(self):
        # skills-for-fabric blocks a stimulus that stays at Layer 0. Each one also needs a
        # tool-calls grader (Layer 1) and a program verifier (Layer 2). Its exemption fields are
        # not used here, because the pinned Vally version rejects stimulus fields it does not know.
        import importlib.util

        location = ROOT / "tests/evals/_graders/fabric-plan-skill/offline_grader.py"
        module_spec = importlib.util.spec_from_file_location("offline_grader", location)
        offline = importlib.util.module_from_spec(module_spec)
        module_spec.loader.exec_module(offline)
        graders_folder = [{"src": "../_graders/fabric-plan-skill", "dest": "tests/evals/_graders/fabric-plan-skill"}]
        for suite in self.EVAL_SUITES:
            spec = self.eval_spec(suite)
            names = [stimulus["name"] for stimulus in spec["stimuli"]]
            self.assertEqual(len(names), len(set(names)), suite)
            self.assertEqual(spec["grading_environment"]["files"], graders_folder, suite)
            for stimulus in spec["stimuli"]:
                types = {grader["type"] for grader in stimulus["graders"]}
                with self.subTest(suite=suite, stimulus=stimulus["name"]):
                    self.assertEqual(self.LAYER_0 - types, set())
                    self.assertTrue(types & {"output-matches", "output-contains"})
                    self.assertIn("tool-calls", types)
                    self.assertIn("program", types)
                    self.assertEqual({"l0_exempt", "l1l2_exempt", "l2_exempt"} & set(stimulus), set())
                    self.assertNotEqual("prompt" in stimulus, "turns" in stimulus)
                    # A grader type without a weight would not count toward the score.
                    self.assertEqual(types - set(spec["scoring"]["weights"]), set())
                    for grader in stimulus["graders"]:
                        if grader["type"] != "program":
                            continue
                        script = ROOT / grader["config"]["args"][0]
                        self.assertTrue(script.is_file(), script)
                        if script.name == "offline_grader.py":
                            self.assertIn(grader["config"]["env"]["OFFLINE_CASE"], offline.CASES)

    def test_required_eval_commands_are_commands_the_catalog_advertises(self):
        # A Layer 1 matcher that names a command nobody can run would fail every trial.
        catalog = json.loads((ROOT / "assets/catalog/module-routing.json").read_text(encoding="utf-8"))
        commands = [action["command"] for action in catalog["actions"].values() if action["command"]]
        commands.append("python scripts/plan.py provision --config d.json --model m.json --spec s.json --run r")
        for suite in self.EVAL_SUITES:
            for stimulus in self.eval_spec(suite)["stimuli"]:
                for grader in stimulus["graders"]:
                    for matcher in (grader.get("config") or {}).get("required", []) if grader["type"] == "tool-calls" else []:
                        with self.subTest(suite=suite, stimulus=stimulus["name"], command=matcher["command"]):
                            self.assertTrue(any(re.search(matcher["command"], command) for command in commands))


if __name__ == "__main__":
    unittest.main()
