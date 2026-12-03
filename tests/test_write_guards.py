import copy
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from runtime.codec import pack, save
from runtime.forecast import forecast_config
from runtime.paths import ASSETS
from runtime.transport import Client, HttpError, plan_operation
from runtime.validate import Invalid, SchemaGap, Schemas, validate_plan
from test_runtime import built


def planning_visual(raw):
    sheet = raw["definition.json"]["sheets"][0]
    visual = sheet["workloadItemEntityVisuals"][0]
    prefix = f"sheets/{sheet['recordGuid']}/visuals/{visual['visualId']}/"
    return sheet, visual, prefix


def data_input(raw):
    path = next(path for path in raw if path.endswith("/dataInput.json"))
    column = next(
        column for column in raw[path]["columns"]
        if "DataInput" in column["columnMeta"]["measure_type"]
    )
    return raw[path], column


class SchemaGuardTests(unittest.TestCase):
    def test_schema_checksum_mismatch_is_refused(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "schemas"
            shutil.copytree(ASSETS / "schemas", root)
            manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
            downloaded = next(item for item in manifest["schemas"] if item["status"] == "downloaded")
            path = root / downloaded["file"]
            path.write_bytes(path.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                Schemas(root)

    def test_invalid_schema_node_is_refused(self):
        with self.assertRaises(SchemaGap):
            Schemas()._check({}, "not-a-schema", "https://example.invalid", "$")

    def test_missing_transitive_schema_is_refused(self):
        with self.assertRaisesRegex(SchemaGap, "Missing transitive schema"):
            Schemas()._check({}, {"$ref": "https://missing.invalid/schema.json"},
                             "https://example.invalid", "$")

    def test_scalar_equality_uses_value_equality(self):
        schemas = Schemas()
        schemas._check("same", {"const": "same"}, "https://example.invalid", "$")
        with self.assertRaises(Invalid):
            schemas._check("different", {"const": "same"}, "https://example.invalid", "$")

    def test_list_equality_compares_members(self):
        schemas = Schemas()
        schemas._check(["same", {"nested": 1}],
                       {"const": ["same", {"nested": 1}]},
                       "https://example.invalid", "$")
        with self.assertRaises(Invalid):
            schemas._check(["different"], {"const": ["same"]},
                           "https://example.invalid", "$")

    def test_mixed_type_equality_uses_value_equality(self):
        schemas = Schemas()
        with self.assertRaises(Invalid):
            schemas._check([], {"const": "not-a-list"}, "https://example.invalid", "$")

    def test_unknown_schema_type_is_refused(self):
        with self.assertRaisesRegex(SchemaGap, "Unsupported type"):
            Schemas()._check({}, {"type": "unknown"}, "https://example.invalid", "$")

    def test_unimplemented_schema_format_is_refused(self):
        with self.assertRaisesRegex(SchemaGap, "Unimplemented format"):
            Schemas()._check("a@example.invalid", {"format": "email"},
                             "https://example.invalid", "$")


class PlanGuardTests(unittest.TestCase):
    def test_missing_sheets_or_model_url_is_refused(self):
        for mutate in (
            lambda raw: raw["definition.json"].update(sheets=[]),
            lambda raw: raw["definition.json"]["semanticModelReference"].pop("url"),
        ):
            raw = built()["raw"]
            mutate(raw)
            with self.subTest(mutate=mutate), self.assertRaisesRegex(ValueError, "Missing sheets/model URL"):
                validate_plan(raw)

    def test_duplicate_sheet_is_refused(self):
        raw = built()["raw"]
        sheets = raw["definition.json"]["sheets"]
        sheets.append(copy.deepcopy(sheets[0]))
        with self.assertRaisesRegex(ValueError, "Duplicate sheet"):
            validate_plan(raw)

    def test_missing_sheet_companion_is_refused(self):
        raw = built()["raw"]
        sheet = raw["definition.json"]["sheets"][0]
        del raw[f"sheets/{sheet['recordGuid']}/sheet.json"]
        with self.assertRaisesRegex(ValueError, "Missing sheet companion"):
            validate_plan(raw)

    def test_multiple_visual_owners_are_refused(self):
        raw = built()["raw"]
        sheets = raw["definition.json"]["sheets"]
        sheets[1]["workloadItemEntityVisuals"].append(
            copy.deepcopy(sheets[0]["workloadItemEntityVisuals"][0]))
        with self.assertRaisesRegex(ValueError, "Multiple visual owners"):
            validate_plan(raw)

    def test_missing_visual_properties_are_refused(self):
        raw = built()["raw"]
        _, _, prefix = planning_visual(raw)
        del raw[prefix + "properties.json"]
        with self.assertRaisesRegex(ValueError, "Missing visual properties"):
            validate_plan(raw)

    def test_measure_on_semantic_grouping_axis_is_refused(self):
        raw = built()["raw"]
        _, _, prefix = planning_visual(raw)
        properties = raw[prefix + "properties.json"]["properties"]
        properties["pivotAssignments"].append(
            {"bucketId": "rows", "columnType": "Measure"})
        with self.assertRaisesRegex(ValueError, "semantic grouping dimension"):
            validate_plan(raw)

    def test_input_owner_mismatch_is_refused(self):
        raw = built()["raw"]
        _, column = data_input(raw)
        column["visualId"] = "another-visual"
        with self.assertRaisesRegex(ValueError, "identity/owner mismatch"):
            validate_plan(raw)

    def test_missing_aggregation_registration_is_refused(self):
        raw = built()["raw"]
        _, _, prefix = planning_visual(raw)
        _, column = data_input(raw)
        state = raw[prefix + "properties.json"]["properties"]["visualState"]
        del state["aggregation_config"]["measure_aggregation"][column["measureGuid"]]
        with self.assertRaisesRegex(ValueError, "Missing aggregation registration"):
            validate_plan(raw)

    def test_incomplete_axis_aggregation_is_refused(self):
        raw = built()["raw"]
        _, _, prefix = planning_visual(raw)
        _, column = data_input(raw)
        state = raw[prefix + "properties.json"]["properties"]["visualState"]
        aggregation = state["aggregation_config"]["measure_aggregation"]
        aggregation[column["measureGuid"]].pop("column")
        with self.assertRaisesRegex(ValueError, "Incomplete axis aggregation"):
            validate_plan(raw)

    def test_missing_format_registration_is_refused(self):
        raw = built()["raw"]
        _, _, prefix = planning_visual(raw)
        _, column = data_input(raw)
        state = raw[prefix + "properties.json"]["properties"]["visualState"]
        del state["formatConfig"]["measure"][column["measureGuid"]]
        with self.assertRaisesRegex(ValueError, "Missing format registration"):
            validate_plan(raw)

    def test_unresolved_formula_reference_is_refused(self):
        raw = built()["raw"]
        _, column = data_input(raw)
        column["columnMeta"]["measure_type"] = {
            "Formula": {"formula": "M_9999999999999999999 * 2"}}
        with self.assertRaisesRegex(ValueError, "Unresolved formula/gate"):
            validate_plan(raw)

    def test_missing_context_binding_is_refused(self):
        raw = built()["raw"]
        _, column = data_input(raw)
        column.pop("boundToFilterContext", None)
        with self.assertRaisesRegex(ValueError, "Context binding mismatch"):
            validate_plan(raw)

    def test_inverted_static_bounds_are_refused(self):
        raw = built()["raw"]
        _, column = data_input(raw)
        number = column["columnMeta"]["measure_type"]["DataInput"]["column_type"]["Number"]
        number["min_value"] = {"Static": 200}
        number["max_value"] = {"Static": 100}
        with self.assertRaisesRegex(ValueError, "Minimum exceeds maximum"):
            validate_plan(raw)

    def test_unresolved_forecast_measure_reference_is_refused(self):
        raw = built()["raw"]
        path = next(path for path in raw if path.endswith("/dataInput.json"))
        column = raw[path]["columns"][0]
        measure = column["measureGuid"]
        config = forecast_config(
            {"actuals": measure, "start": "2026-11-01", "end": "2027-12-31", "timezone": "UTC"},
            {measure: measure}, {measure: "Native"}, columns=["Calendar[Year]"])
        config["closed_period_config"]["method"] = {"LinkToMeasure": "9999999999999999999"}
        column["columnMeta"]["measure_type"] = {"Forecast": config}
        column["boundToFilterContext"] = 10
        with self.assertRaisesRegex(ValueError, "Unresolved Forecast measure reference"):
            validate_plan(raw)

    def test_missing_powertable_companion_is_refused(self):
        raw = built()["raw"]
        sheet, _, _ = planning_visual(raw)
        sheet["workloadItemEntityVisuals"].append(
            {"visualId": "powertable", "visualType": "POWERTABLE", "isEmbedded": False})
        raw[f"sheets/{sheet['recordGuid']}/visuals/powertable/properties.json"] = {"properties": {}}
        with self.assertRaisesRegex(ValueError, "Missing PowerTable companion"):
            validate_plan(raw)

    def test_blank_powertable_sheet_is_refused(self):
        raw = built()["raw"]
        raw["definition.json"]["sheets"].append({
            "recordGuid": "blank-power-table",
            "displayName": "Blank Master",
            "sheetType": "POWERTABLE",
            "isHidden": False,
            "workloadItemEntityVisuals": [],
        })
        raw["sheets/blank-power-table/sheet.json"] = {"properties": {}}
        with self.assertRaisesRegex(ValueError, "configured source visual"):
            validate_plan(raw)

    def test_embedded_visual_without_source_owner_is_refused(self):
        raw = built()["raw"]
        sheet, _, _ = planning_visual(raw)
        sheet["workloadItemEntityVisuals"].append(
            {"visualId": "missing-owner", "visualType": "PLANNING", "isEmbedded": True})
        with self.assertRaisesRegex(ValueError, "Embedded source owner unresolved"):
            validate_plan(raw)


class CliWriteGuardTests(unittest.TestCase):
    def run_api(self, action, config, payload):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            destination = root / "destination.json"
            save(destination, {
                "apiBase": "https://api.fabric.microsoft.com/v1",
                "tokenEnvironment": "TEST_TOKEN",
                "workspaceId": "w",
                **config,
            })
            payload_path = root / "payload.json"
            save(payload_path, payload)
            argv = [
                "scripts/plan.py", "api", action, "--config", str(destination),
                "--payload", str(payload_path), "--run", str(root / "run"), "--label", action,
            ]
            with patch.dict(os.environ, {"TEST_TOKEN": "mock-secret"}, clear=False), \
                    patch.object(sys, "argv", argv), \
                    patch("runtime.transport.Client",
                          side_effect=AssertionError("guard allowed transport construction")), \
                    patch("runtime.transport.plan_operation",
                          side_effect=AssertionError("guard allowed plan operation")):
                import plan
                with self.assertRaises(ValueError) as refused:
                    plan.main()
                return str(refused.exception)

    def test_write_actions_require_a_nonempty_payload(self):
        for action in ("create", "update"):
            with self.subTest(action=action):
                self.assertEqual(
                    self.run_api(action, {
                        "authorizedMutation": True, "baselineSha256": "reviewed", "name": "Plan",
                    }, {}),
                    "Full reviewed payload required",
                )

    def test_write_actions_validate_the_payload_before_transport(self):
        invalid = {"definition": {"parts": []}}
        for action in ("create", "update"):
            with self.subTest(action=action):
                self.assertIn("Definition parts empty/missing", self.run_api(action, {
                    "authorizedMutation": True, "baselineSha256": "reviewed", "name": "Plan",
                }, invalid))

    def test_valid_create_still_requires_mutation_authorization(self):
        self.assertEqual(self.run_api("create", {"name": "Plan"}, pack(built()["raw"])),
                         "Set authorizedMutation only from current user-authorized scope")

    def test_write_actions_refuse_schema_conflicts_and_gaps_before_transport(self):
        for action in ("create", "update"):
            for kind in ("conflict", "gap"):
                raw = built()["raw"]
                if kind == "conflict":
                    raw["definition.json"]["sheets"][0]["workloadItemEntityVisuals"][0]["visualType"] = "UNKNOWN_VISUAL"
                else:
                    raw["planProperties.json"]["$schema"] = "https://example.invalid/unbundled-schema.json"
                with self.subTest(action=action, kind=kind):
                    message = self.run_api(action, {
                        "authorizedMutation": True, "baselineSha256": "reviewed", "name": "Plan",
                    }, pack(raw))
                    self.assertIn("PUBLIC_SCHEMA_VALIDATION", message)
                    self.assertIn("enum mismatch" if kind == "conflict" else "Schema not bundled", message)

    def test_write_actions_allow_reviewed_extensions_and_preserve_uncovered_parts(self):
        import plan
        raw = built()["raw"]
        raw["retained-extension.json"] = {"unrecognized": {"keep": True}}
        payload = pack(raw)
        for action in ("create", "update"):
            with self.subTest(action=action), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                save(root / "destination.json", {
                    "apiBase": "https://api.fabric.microsoft.com/v1",
                    "tokenEnvironment": "TEST_TOKEN", "workspaceId": "w", "planId": "p",
                    "name": "Plan", "authorizedMutation": True, "baselineSha256": "reviewed",
                })
                save(root / "payload.json", payload)
                argv = [
                    "scripts/plan.py", "api", action, "--config", str(root / "destination.json"),
                    "--payload", str(root / "payload.json"), "--run", str(root / "run"), "--label", action,
                ]
                with patch.object(sys, "argv", argv), \
                        patch("runtime.transport.Client") as client, \
                        patch("runtime.transport.plan_operation",
                              return_value={"status": 200, "body": {"id": "p"}}) as operation:
                    plan.main()
                operation.assert_called_once_with(
                    client.return_value, "w", action, "p", payload, "Plan",
                    label=action, baseline_hash="reviewed",
                )

    def test_update_still_requires_fresh_baseline_hash(self):
        self.assertEqual(self.run_api("update", {
            "planId": "p", "authorizedMutation": True,
        }, pack(built()["raw"])), "Update requires expected fresh baseline envelope hash")


class TransportGuardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = patch.dict(os.environ, {"TEST_TOKEN": "mock-secret"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        self.calls = []

    def client(self, responses):
        def adapter(method, url, headers, body):
            self.calls.append((method, url, body))
            item = responses.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        return Client("https://api.fabric.microsoft.com/v1", "TEST_TOKEN",
                      journal=self.tmp.name, adapter=adapter, sleep=lambda seconds: None)

    def test_missing_token_is_refused(self):
        client = self.client([])
        with patch.dict(os.environ, {}, clear=True), \
                self.assertRaisesRegex(ValueError, "Set TEST_TOKEN"):
            client.request("GET", "/workspaces/w/plans")

    def test_credential_in_url_is_refused(self):
        client = self.client([])
        with self.assertRaisesRegex(ValueError, "Credential in URL"):
            client.request("GET", "/workspaces/w/plans?access_token=mock-secret")

    def test_mutation_without_journal_label_is_refused(self):
        client = self.client([])
        with self.assertRaisesRegex(ValueError, "requires stable journal label"):
            client.request("POST", "/workspaces/w/plans/p/updateDefinition", {})

    def test_unsafe_journal_label_is_refused(self):
        client = self.client([])
        with self.assertRaisesRegex(ValueError, "Unsafe journal label"):
            client.request("GET", "/workspaces/w/plans", label="../escape")

    def test_journal_label_cannot_be_reused_for_another_request(self):
        client = self.client([
            {"status": 200, "headers": {}, "body": {"id": "one"}},
            {"status": 200, "headers": {}, "body": {"id": "two"}},
        ])
        client.request("GET", "/workspaces/w/plans", label="read")
        with self.assertRaisesRegex(ValueError, "reused for different request"):
            client.request("GET", "/workspaces/w/plans/p", label="read")
        self.assertEqual(len(self.calls), 1)

    def test_read_retry_budget_is_bounded(self):
        client = self.client([{"status": 429, "headers": {}, "body": {}} for _ in range(4)])
        with self.assertRaises(HttpError):
            client.request("GET", "/workspaces/w/plans")
        self.assertEqual(len(self.calls), 4)

    def test_response_containing_the_credential_is_refused(self):
        client = self.client([{"status": 200, "headers": {}, "body": {"value": "mock-secret"}}])
        with self.assertRaisesRegex(RuntimeError, "Response contained credential"):
            client.request("GET", "/workspaces/w/plans")

    def test_202_without_location_or_operation_id_is_refused(self):
        client = self.client([])
        with self.assertRaisesRegex(ValueError, "202 missing Location and operation ID"):
            client.finish({"status": 202, "headers": {}, "body": None}, "missing")
        self.assertEqual(self.calls, [])

    def test_pagination_loop_is_refused(self):
        route = "/workspaces/w/plans"
        response = {"status": 200, "headers": {},
                    "body": {"value": [], "continuationUri": route}}
        client = self.client([copy.deepcopy(response), copy.deepcopy(response)])
        with self.assertRaisesRegex(ValueError, "Pagination loop"):
            client.paged(route)
        self.assertEqual(len(self.calls), 1)

    def test_continuation_token_without_uri_is_refused(self):
        client = self.client([{"status": 200, "headers": {},
                               "body": {"value": [], "continuationToken": "next"}}])
        with self.assertRaisesRegex(ValueError, "requires endpoint-specific parameter adapter"):
            client.paged("/workspaces/w/plans")

    def test_create_requires_name_and_full_definition(self):
        class NoRequest:
            def request(self, *args, **kwargs):
                raise AssertionError("Invalid create reached the transport")
        for kwargs in ({"name": None, "definition": {}}, {"name": "New", "definition": None}):
            with self.subTest(kwargs=kwargs), self.assertRaisesRegex(ValueError, "Name and full definition required"):
                plan_operation(NoRequest(), "w", "create", label="create", **kwargs)

    def test_plan_id_is_required_for_item_operations(self):
        class NoRequest:
            def request(self, *args, **kwargs):
                raise AssertionError("Missing plan ID reached the transport")
        for kind in ("get", "export", "update"):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "planId required"):
                plan_operation(NoRequest(), "w", kind, definition={}, baseline_hash="reviewed")

    def test_update_requires_reviewed_baseline(self):
        class NoRequest:
            def request(self, *args, **kwargs):
                raise AssertionError("Missing baseline reached the transport")
        with self.assertRaisesRegex(ValueError, "Update requires the reviewed definition hash"):
            plan_operation(NoRequest(), "w", "update", "p", definition={})


class DestinationAndModelGuardTests(unittest.TestCase):
    """The api command's preflight guards refuse each malformed destination before any request."""

    BASE = {"apiBase": "https://api.fabric.microsoft.com/v1", "tokenEnvironment": "TEST_TOKEN", "workspaceId": "w"}

    def test_destination_must_be_an_object_with_its_api_base_and_token_variable(self):
        from runtime.transport import validate_destination

        for config, message in (
                (["not", "an", "object"], "must be a JSON object"),
                ({**self.BASE, "apiBase": None}, "needs apiBase"),
                ({**self.BASE, "tokenEnvironment": "  "}, "needs tokenEnvironment")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                validate_destination(config, "list")
        self.assertIsNone(validate_destination(dict(self.BASE), "list"))

    def test_model_guard_needs_the_definition_and_its_model_reference(self):
        from runtime.transport import model_reference_guard

        expected = {"modelReference": {"semanticModelId": "model-a"}}
        for raw, message in (
                ("not a definition", "no definition.json part"),
                ({"definition.json": {}}, "no semanticModelReference")):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                model_reference_guard(raw, expected)

    def test_model_guard_accepts_the_named_model_and_ignores_unset_keys(self):
        from runtime.transport import model_reference_guard

        raw = {"definition.json": {"semanticModelReference": {
            "semanticModelId": "model-a", "semanticModelWorkspaceId": "w-a", "semanticModelName": "Model A"}}}
        # Only the keys the destination states are compared; an empty or absent key is no constraint.
        self.assertIsNone(model_reference_guard(raw, {"modelReference": {
            "semanticModelId": "model-a", "semanticModelWorkspaceId": "", "semanticModelName": None}}))
        self.assertIsNone(model_reference_guard(raw, {}))

    def test_create_refuses_an_empty_display_name_before_listing_plans(self):
        from runtime.transport import reject_duplicate_plan_name

        class NoListing:
            def paged(self, route):
                raise AssertionError("listed Plans for an empty name")

        for name in (None, "", "   "):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "non-empty display name"):
                reject_duplicate_plan_name(NoListing(), "w", name)


if __name__ == "__main__":
    unittest.main()
