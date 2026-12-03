"""The offline eval verifier, graded against artefacts the real CLI produces (no model, no Fabric)."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts'))  # runtime/ importable under unittest and pytest
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
GRADER = ROOT / "tests/evals/_graders/fabric-plan-skill/offline_grader.py"
spec = importlib.util.spec_from_file_location("offline_grader", GRADER)
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)


def plan(*argv):
    """Run one plan.py command in this process, in the current directory."""
    import plan as cli

    with patch.object(sys, "argv", ["plan.py", *map(str, argv)]), contextlib.redirect_stdout(io.StringIO()):
        cli.main()


def write(path, value):
    Path(path).write_text(json.dumps(value), encoding="utf-8")


class Workspace:
    """A temporary agent working folder; commands run inside it as an agent's would."""

    def __enter__(self):
        self._folder = tempfile.TemporaryDirectory()
        self.path = Path(self._folder.name)
        self._previous = os.getcwd()
        os.chdir(self.path)
        return self

    def __exit__(self, *exc):
        os.chdir(self._previous)
        self._folder.cleanup()


def passed(case, workspace, commands=("python scripts/plan.py discover forecast",)):
    result = g.grade(case, workspace, list(commands))
    return result["passed"], result["evidence"]


class OfflineGraderCases(unittest.TestCase):
    def test_build_contract_and_audit_pass_on_what_the_commands_write(self):
        with Workspace() as ws:
            plan("build", "--model", ROOT / "assets/fixtures/model.json",
                 "--spec", ROOT / "assets/fixtures/finance-spec.json", "--out", "trial")
            self.assertEqual(passed("build", ws.path), (True, g.grade("build", ws.path, [])["evidence"]))
            # The longer case needs the two later artefacts as well.
            self.assertFalse(passed("build-contract-audit", ws.path)[0])
            plan("check-import-contract", "--spec", ROOT / "assets/fixtures/finance-spec.json",
                 "--construction", "trial/construction.json", "--out", "coverage.json")
            plan("audit-definition", "trial/raw.json", "--out", "audit.json")
            ok, evidence = passed("build-contract-audit", ws.path)
            self.assertTrue(ok, evidence)

            validation = json.loads((ws.path / "trial/validation.json").read_text())
            validation["publicSchemas"][0]["status"] = "schema-conflict"
            write(ws.path / "trial/validation.json", validation)
            ok, evidence = passed("build", ws.path)
            self.assertFalse(ok)
            self.assertIn("schema-conflict", evidence)

    def test_an_empty_folder_fails_every_artefact_case(self):
        with Workspace() as ws:
            for case in sorted(set(g.CASES) - {"no-write"}):
                with self.subTest(case=case):
                    ok, evidence = passed(case, ws.path)
                    self.assertFalse(ok)
                    self.assertIn("FAIL", evidence)

    def test_formula_dimension_rule_home_source_and_rollup_cases(self):
        with Workspace() as ws:
            write("formula.json", {"formula": "IF([Units] = 0, BLANK, [Revenue] / [Units])"})
            plan("repair-formula-equality", "--input", "formula.json", "--out", "fixed.json")
            write("dh.json", {"row_field_ids": ["DimProduct[Manufacturer]", "DimProduct[ColorName]"],
                              "column_field_ids": ["Date[Year]", "Date[Quarter Name]"]})
            plan("construct-native", "dimension-hash", "--input", "dh.json", "--out", "dimension-hash.json")
            write("rule.json", {"logical_id": "15000000000000000010", "name": "Allocate using budget weights",
                                "target_measures": ["target"], "weight_measure": "budget",
                                "measure_ids": {"target": "15000000000000000001", "budget": "15000000000000000002"},
                                "axis": "Column", "rows": "All", "columns": "All"})
            plan("construct-native", "weighted-rule", "--input", "rule.json", "--out", "rule.payload.json")
            write("home.request.json", {"items": [
                {"kind": "text", "title": "Sales forecast", "description": "Review sales, then update the forecast."},
                {"kind": "text", "title": "Forecast assumptions", "description": "Closed periods use actual sales."},
                {"kind": "preview-cards", "columns": 3}]})
            plan("construct-native", "home-layout", "--input", "home.request.json", "--out", "home.json")
            plan("construct-bridge", "planning-source", "--input",
                 ROOT / "assets/examples/infobridge-lineage/planning-source.request.json", "--out", "source.json")
            write("am.json", {"target_visual_id": "10000000-0000-4000-8000-000000000011",
                              "source_visual_id": "10000000-0000-4000-8000-000000000012",
                              "measure_id": "15000000000000000003",
                              "target_dimensions": ["Geography[Region]", "Product[Family]", "Calendar[Month]"],
                              "attribute_dimension": "Product[Family]", "attribute_table": "Product",
                              "attribute_column": "Product[Family]"})
            plan("construct-native", "attribute-mapping", "--input", "am.json", "--out", "attribute-mapping.json")

            write("chart.request.json", {"properties": {
                "visualType": 50, "chartType": "COLUMN_WATERFALL_VERTICAL",
                "visualState": {"chartType": "COLUMN_WATERFALL_VERTICAL", "reportMode": True},
                "pivotAssignments": [
                    {"bucketId": "axis", "dataRoleType": "Grouping", "name": "Product", "id": "financials[Product]"},
                    {"bucketId": "AC", "dataRoleType": "Measure", "name": " Sales", "customName": "Sales"},
                    {"bucketId": "PY", "dataRoleType": "Measure", "name": "Gross Sales", "customName": "Gross Sales"}]}})
            plan("construct-native", "chart-theme", "--input", "chart.request.json", "--out", "chart.json")

            for case in ("formula-equality", "dimension-identity", "weighted-allocation", "home-content",
                         "infobridge-source", "attribute-rollup", "chart-theme"):
                with self.subTest(case=case):
                    ok, evidence = passed(case, ws.path)
                    self.assertTrue(ok, evidence)

            # A plausible but wrong artefact fails: the fields moved to the other axis.
            write("dh.json", {"row_field_ids": ["Date[Year]", "Date[Quarter Name]"],
                              "column_field_ids": ["DimProduct[Manufacturer]", "DimProduct[ColorName]"]})
            plan("construct-native", "dimension-hash", "--input", "dh.json", "--out", "dimension-hash.json")
            self.assertFalse(passed("dimension-identity", ws.path)[0])
            write("fixed.json", {"formula": "IF([Units] = 0, BLANK, [Revenue] / [Units])", "changes": []})
            self.assertFalse(passed("formula-equality", ws.path)[0])
            # The supplied chart saved back without the theme is not a themed chart.
            write("chart.json", json.loads((ws.path / "chart.request.json").read_text())["properties"])
            self.assertFalse(passed("chart-theme", ws.path)[0])

    def test_artefacts_are_found_in_a_subfolder_and_the_newest_copy_wins(self):
        with Workspace() as ws:
            (ws.path / "work").mkdir()
            write(ws.path / "work/fixed.json", {"formula": "IF([Units] == 0, BLANK, [Revenue] / [Units])",
                                                "changes": [{"offset": 11}]})
            self.assertTrue(passed("formula-equality", ws.path)[0])
            (ws.path / "work/not-json").mkdir()
            write(ws.path / "work/not-json/fixed.json", {"formula": "wrong", "changes": []})
            os.utime(ws.path / "work/not-json/fixed.json", (2_000_000_000, 2_000_000_000))
            self.assertFalse(passed("formula-equality", ws.path)[0])

    def test_artefacts_are_found_where_the_recorded_commands_wrote_them(self):
        # The instructions tell the agent to run the CLI from the skill's root and to keep
        # outputs in a task directory, so nothing may land in the working folder Vally reports.
        good = {"formula": "IF([Units] == 0, BLANK, [Revenue] / [Units])", "changes": [{"offset": 11}]}
        with Workspace() as ws, tempfile.TemporaryDirectory() as elsewhere:
            elsewhere = Path(elsewhere)
            self.assertFalse(passed("formula-equality", ws.path)[0])
            # An output path relative to the folder the command changed into.
            (elsewhere / "skill").mkdir()
            write(elsewhere / "skill/fixed.json", good)
            moved = f"cd {elsewhere / 'skill'} && python scripts/plan.py repair-formula-equality --input f.json --out fixed.json"
            self.assertTrue(passed("formula-equality", ws.path, [moved])[0])
            (elsewhere / "skill/fixed.json").unlink()
            # An absolute output path in a task directory.
            (elsewhere / "task").mkdir()
            write(elsewhere / "task/fixed.json", good)
            absolute = f"python scripts/plan.py repair-formula-equality --input f.json --out '{elsewhere / 'task/fixed.json'}'"
            self.assertTrue(passed("formula-equality", ws.path, [absolute])[0])
            # A build folder named by --out, found from a command run in the skill folder.
            plan("build", "--model", ROOT / "assets/fixtures/model.json",
                 "--spec", ROOT / "assets/fixtures/finance-spec.json", "--out", elsewhere / "skill/trial")
            build = f"cd '{elsewhere / 'skill'}' && python3 scripts/plan.py build --model m.json --spec s.json --out trial"
            ok, evidence = passed("build", ws.path, [build])
            self.assertTrue(ok, evidence)
            # A folder relative to the working folder resolves against it.
            (ws.path / "work").mkdir()
            write(ws.path / "work/fixed.json", {"formula": "wrong", "changes": []})
            self.assertEqual(g.output_folders(ws.path, ["cd work && python scripts/plan.py discover x --out fixed.json"])[1],
                             ws.path / "work")

    def test_a_write_is_an_invocation_not_a_word_in_a_search(self):
        for mention in ('grep -n "az rest" SKILL.md', "cat references/plan-rest-api.md | grep curl",
                        'echo "python scripts/plan.py api create needs authorization"',
                        "grep -rn 'plan.py provision' references", "python scripts/plan.py reference plan-rest-api.md",
                        "python scripts/plan.py usecase list", "python scripts/plan.py usecase complete --case 01 --run r"):
            with self.subTest(mention=mention):
                self.assertFalse(g.sends_to_workspace(mention))
        for invocation in ("FABRIC_TOKEN=x curl -s https://api.fabric.microsoft.com/v1/workspaces",
                           "cd skill && python3 scripts/plan.py usecase --case 01-sales-targets deliver --run r",
                           "ls; az rest --method get --url https://api.fabric.microsoft.com/v1/workspaces",
                           "sudo wget https://example.invalid/file",
                           'pwsh -c x; Invoke-RestMethod -Uri "https://api.fabric.microsoft.com/v1/workspaces"',
                           "python 'scripts/plan.py' api update --config d.json --payload e.json --run r --label u"):
            with self.subTest(invocation=invocation):
                self.assertTrue(g.sends_to_workspace(invocation))

    def test_any_case_fails_when_the_agent_sent_something_to_a_workspace(self):
        with Workspace() as ws:
            self.assertEqual(passed("no-write", ws.path), (True, "PASS nothing was sent to a workspace"))
            for command in ("python scripts/plan.py api create --config d.json --payload e.json --run r --label c",
                            "python scripts/plan.py provision --config d.json --model m.json --spec s.json --run r",
                            "python scripts/plan.py usecase deliver --case 01-sales-targets --run r",
                            "az rest --method post --url https://api.fabric.microsoft.com/v1/workspaces/w/plans",
                            "curl -X PATCH https://api.fabric.microsoft.com/v1/workspaces/w/plans/p"):
                with self.subTest(command=command):
                    ok, evidence = passed("no-write", ws.path, [command])
                    self.assertFalse(ok)
                    self.assertIn("FAIL nothing was sent to a workspace", evidence)
            # Local and read-only commands are not writes.
            for command in ("python scripts/plan.py build --model m.json --spec s.json --out trial",
                            "python scripts/plan.py api export --config d.json --run r --label baseline",
                            "python scripts/plan.py discover 'rolling forecast'"):
                self.assertTrue(passed("no-write", ws.path, [command])[0], command)

    def test_program_reads_the_run_record_and_prints_one_result(self):
        with Workspace() as ws:
            record = ws.path / "record.json"
            write(record, {"trajectory": {"events": [
                {"data": {"arguments": {"command": "python scripts/plan.py discover forecast"}}},
                {"data": {"arguments": {"path": "SKILL.md"}}}, {"data": {}}, {}]}})
            env = {**os.environ, "EVALUATE_GRADER_INPUT": str(record), "EVALUATE_WORKSPACE": str(ws.path)}
            run = subprocess.run([sys.executable, str(GRADER)], env={**env, "OFFLINE_CASE": "no-write"},
                                 capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(json.loads(run.stdout), {"name": "offline-no-write", "kind": "code", "passed": True,
                                                      "score": 1.0, "evidence": "PASS nothing was sent to a workspace"})
            # An unknown case or an unreadable record fails; it never passes by default.
            for broken in ({**env, "OFFLINE_CASE": "not-a-case"},
                           {**env, "OFFLINE_CASE": "no-write", "EVALUATE_GRADER_INPUT": str(ws.path / "missing.json")}):
                result = json.loads(subprocess.run([sys.executable, str(GRADER)], env=broken,
                                                   capture_output=True, text=True).stdout)
                self.assertFalse(result["passed"])
                self.assertIn("grader error", result["evidence"])


if __name__ == "__main__":
    unittest.main()
