"""Offline checks for the standalone Plan skill and its newer authoring helpers."""

import copy
from pathlib import Path
import re
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import plan_bridge
import plan_chart
import plan_grid_cf
import plan_grid_display
import plan_home
import plan_planning
import plan_planning_parts
import plan_sheet


def envelope(parts=None):
    documents = {
        "definition.json": {"workloadItemName": "Sales", "sheets": []},
        "planProperties.json": {"properties": {"keep": "value"}},
    }
    documents.update(parts or {})
    return {"definition": {"parts": [plan_chart._encode(path, doc) for path, doc in documents.items()]}}


def parts(body):
    return {part["path"]: part["payload"] for part in body["definition"]["parts"]}


class StandaloneSkillTests(unittest.TestCase):
    def test_all_markdown_file_links_resolve_inside_the_checkout(self):
        files = [ROOT / "README.md", ROOT / "SKILL.md", *sorted((ROOT / "references").rglob("*.md"))]
        links = 0
        for file in files:
            for target in re.findall(r"\[[^\]\n]+\]\(([^)\s]+)(?:\s+[^)]*)?\)", file.read_text(encoding="utf-8")):
                if target.startswith(("https://", "http://", "mailto:", "#")):
                    continue
                path = target.split("#", 1)[0]
                if path:
                    links += 1
                    with self.subTest(file=file.relative_to(ROOT), target=target):
                        self.assertTrue((file.parent / path).is_file())
        self.assertGreater(links, 0)

    def test_home_writes_only_plan_properties_and_hides_without_losing_content(self):
        original = envelope()
        original["source"] = {"workspace": "workspace", "plan": "plan"}
        spec = {"items": [
            {"kind": "text", "title": "Forecast", "description": "Review targets."},
            {"kind": "cards", "columns": 3},
        ]}
        ids = iter(f"00000000-0000-4000-8000-{n:012d}" for n in range(1, 10))
        body, report = plan_home.set_home(original, spec, lambda: next(ids))
        self.assertEqual({path for path in parts(body) if parts(body)[path] != parts(original)[path]},
                         {"planProperties.json"})
        self.assertEqual(body["source"], original["source"])
        self.assertEqual([item["type"] for item in report["home"]], ["text", "cards"])
        self.assertTrue(plan_home.check_home(body, copy.deepcopy(body))["verified"])

        hidden, _ = plan_home.show_home(body, False)
        self.assertEqual(plan_home.read_home(hidden)["home"], report["home"])
        self.assertIs(plan_home.read_home(hidden)["show"], False)
        self.assertTrue(plan_home.check_home(hidden, copy.deepcopy(hidden))["verified"])

    def test_empty_sheets_and_planning_parts_are_built_offline(self):
        original = envelope()
        ids = iter(f"00000000-0000-4000-8000-{n:012d}" for n in range(1, 10))
        body, report = plan_sheet.add_sheets(original, {"sheets": [
            {"type": "intelligence", "name": "Review"},
            {"type": "planning", "name": "Budget"},
        ]}, lambda: next(ids))
        self.assertEqual([sheet["name"] for sheet in report["added"]], ["Review", "Budget"])
        self.assertEqual(parts(body)["planProperties.json"], parts(original)["planProperties.json"])
        self.assertEqual(plan_chart._decode(original["definition"]["parts"][0])["sheets"], [])
        self.assertEqual([sheet["displayName"] for sheet in plan_chart._decode(body["definition"]["parts"][0])["sheets"]],
                         ["Review", "Budget"])
        added = set(parts(body)) - set(parts(original))
        self.assertTrue(any(path.endswith("/writeback.json") for path in added))
        self.assertTrue(any(path.endswith("/properties.json") for path in added))

    def test_info_bridge_is_read_only_and_detects_a_changed_part(self):
        original = envelope()
        self.assertIn("this definition has no InfoBridge part", plan_bridge.read_bridge(original)["summary"])
        self.assertTrue(plan_bridge.check_bridge(original)["ok"])
        with_bridge = envelope({plan_bridge.BRIDGE_PATH: {**plan_bridge.EMPTY, "future": "keep"}})
        self.assertTrue(plan_bridge.check_bridge(with_bridge, with_bridge)["unchangedFromBase"])
        changed = envelope({plan_bridge.BRIDGE_PATH: {**plan_bridge.EMPTY, "future": "different"}})
        check = plan_bridge.check_bridge(changed, with_bridge)
        self.assertFalse(check["ok"])
        self.assertIn(f"{plan_bridge.BRIDGE_PATH} differs from the base definition", check["problems"])

    def test_saved_views_keep_all_and_open_the_requested_view(self):
        state = {"rowDimensions": [{"id": "1", "label": "Region", "externalKey": "Geo[Region]"}]}
        props = {"properties": {"visualState": state}}
        report = plan_planning.plan_grid_views.set_views(state, props, None, {
            "views": [{"name": "Regional", "rows": ["Region"]}],
            "active": "Regional",
        }, lambda: "2")
        self.assertEqual(report["added"], ["Regional"])
        self.assertEqual([view["name"] for view in report["views"]], ["All", "Regional"])
        self.assertTrue(report["views"][1]["opens"])
        self.assertEqual(state["pivot"]["active_id"], "2")

    def test_conditional_formatting_repair_copies_only_the_missing_rule_store(self):
        rule = {"name": "rule-1", "displayName": "Revenue alert"}
        state = {"cfProps": {"rules": [rule]}, "jet_cfProps": {"rules": [], "other": "kept"}}
        report = plan_grid_cf.repair_rules(state, True)
        self.assertEqual((report["from"], report["to"]), ("cfProps", "jet_cfProps"))
        self.assertEqual(state["jet_cfProps"], {"rules": [rule], "other": "kept"})
        self.assertIsNot(state["jet_cfProps"]["rules"][0], rule)
        self.assertTrue(plan_grid_cf.compare(state)["inStep"])

    def test_planning_display_loads_the_bundled_arial_metrics(self):
        metrics = plan_grid_display.load_metrics()
        self.assertGreater(metrics["regular"]["W"], metrics["regular"]["i"])
        props = {"properties": {"visualState": {}}}
        plan_grid_display.set_typography(props, {"font": "Arial", "size": 15})
        styles = props["properties"]["visualState"]["globalStyles"]
        self.assertEqual((styles["fontFamily"], styles["fontSize"]), ("Arial", "15"))

    def test_inserted_row_addition_is_explicitly_refused(self):
        with self.assertRaisesRegex(plan_chart.ChartSpecError, "adding inserted rows is not supported"):
            plan_planning_parts.add_rows(envelope(), {"sheet": "Budget", "rows": [{"name": "Other"}]})


if __name__ == "__main__":
    unittest.main()
