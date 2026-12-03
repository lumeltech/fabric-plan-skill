"""Plain-language discovery and offline construction for a two-grain operating budget."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts'))  # runtime/ importable under unittest and pytest
import unittest
import os
import tempfile
from copy import deepcopy
from unittest.mock import patch
from uuid import UUID

from runtime.blend import (compose_planning_blend, planning_attribute_mapping, planning_blend,
                           planning_blend_from_visuals, planning_constant_mapping,
                           planning_mapping_table, planning_repeat_mapping, validate_blend_references)
from runtime.business_intent import plan_intent
from runtime.discovery import discover


class BlendMappingTests(unittest.TestCase):
    def alm_fixture(self):
        from runtime.codec import load
        root = pathlib.Path(__file__).resolve().parents[1] / "assets" / "fixtures"
        context = load(root / "blend-alm-context.json")
        document = load(root / "connected-planning-blend.json")
        template = load(root / "onelake-linked-values.json")["sourceRecord"]
        raw = {"definition.json": {"sheets": []}, "connectedPlanning/blend.json": document}
        target = document["dimensionMappings"][0]["targetVisualId"]
        for owner in context["planningOwners"]:
            visual, sheet = owner["visualId"], owner["sheetId"]
            raw["definition.json"]["sheets"].append({
                "recordGuid": sheet, "displayName": "Synthetic " + visual[-3:],
                "sheetType": "PLANNING",
                "workloadItemEntityVisuals": [{"visualId": visual, "visualType": "PLANNING"}],
            })
            prefix = f"sheets/{sheet}/visuals/{visual}/"
            columns = []
            for mid in owner["measureGuids"]:
                record = deepcopy(template)
                record["measureGuid"] = record["columnMeta"]["id"] = mid
                columns.append(record)
            raw[prefix + "dataInput.json"] = {"columns": columns}
            pivots = []
            if visual == target:
                pivots = [{"id": dim, "columnName": dim, "bucketId": "rows",
                           "dataRoleType": "Grouping", "order": i}
                          for i, dim in enumerate(context["targetDimensions"])]
                pivots.append(deepcopy(context["blendAssignment"]))
            raw[prefix + "properties.json"] = {"properties": {"pivotAssignments": pivots}}
        return raw, context

    def test_alm_fixture_preserves_all_portable_configuration_at_public_write_boundary(self):
        from runtime.codec import loads, pack, unpack
        from runtime.transport import Client
        raw, _ = self.alm_fixture()
        before = deepcopy(raw)
        document = raw["connectedPlanning/blend.json"]
        self.assertEqual(validate_blend_references(raw), {"assigned": 1, "definitions": 2, "mappings": 2})
        for route in ("/workspaces/w/plans", "/workspaces/w/plans/p/updateDefinition"):
            sent = []
            def adapter(method, url, headers, body):
                sent.append(unpack(loads(body.decode())))
                return {"status": 201, "headers": {}, "body": {"id": "p"}}
            with self.subTest(route=route), tempfile.TemporaryDirectory() as run, \
                    patch.dict(os.environ, {"BLEND_FIXTURE_TOKEN": "synthetic"}):
                client = Client("https://api.fabric.microsoft.com/v1", "BLEND_FIXTURE_TOKEN",
                                journal=run, adapter=adapter)
                client.request("POST", route, pack(raw), label="fixture")
            self.assertEqual(sent[0]["connectedPlanning/blend.json"], document)
        self.assertEqual(raw, before)
        broken = deepcopy(raw)
        broken["connectedPlanning/blend.json"]["blendMeasures"][0]["sources"][0]["measureIds"][0] = \
            "1000000000000000099"
        with self.assertRaisesRegex(ValueError, "source measure is unresolved"):
            validate_blend_references(broken)

    def test_alm_fixture_composition_preserves_unused_and_invalid_saved_configuration(self):
        from runtime.codec import pack, unpack
        raw, context = self.alm_fixture()
        expected = deepcopy(raw["connectedPlanning/blend.json"])
        group = expected["dimensionMappings"][0]
        part = {"schemaVersion": 1, "blendMeasures": [deepcopy(expected["blendMeasures"][0])],
                "dimensionMappings": [{"targetVisualId": group["targetVisualId"],
                                       "mappings": [deepcopy(group["mappings"][0])]}]}
        raw["connectedPlanning/blend.json"]["blendMeasures"].pop(0)
        raw["connectedPlanning/blend.json"]["dimensionMappings"][0]["mappings"].pop(0)
        path = next(p for p in raw if p.endswith(f"/visuals/{group['targetVisualId']}/properties.json"))
        raw[path]["properties"]["pivotAssignments"].pop()
        authored = {"raw": raw, "envelope": pack(raw)}
        before = deepcopy(authored)
        composed = compose_planning_blend(authored, part, context["blendAssignment"])
        actual = composed["raw"]["connectedPlanning/blend.json"]
        self.assertEqual(sorted(actual["blendMeasures"], key=lambda d: d["blendMeasureId"]),
                         expected["blendMeasures"])
        self.assertEqual(sorted(actual["dimensionMappings"][0]["mappings"],
                                key=lambda m: (m["measureType"], m["measureId"])), group["mappings"])
        self.assertEqual(unpack(composed["envelope"]), composed["raw"])
        self.assertEqual(authored, before)

    def test_alm_fixture_keeps_existing_snapshot_or_clears_after_consumers_are_removed(self):
        from runtime.codec import pack, parts, scoped_candidate, unpack
        raw, context = self.alm_fixture()
        envelope = pack(raw)
        unchanged, changed, added = scoped_candidate(envelope, {})
        self.assertEqual((changed, added), ([], []))
        self.assertEqual(parts(unchanged), parts(envelope))
        with_consumer, _, _ = scoped_candidate(envelope, {
            "connectedPlanning/blend.json": context["emptySnapshot"]})
        with self.assertRaisesRegex(ValueError, "no definition"):
            validate_blend_references(unpack(with_consumer))
        target = raw["connectedPlanning/blend.json"]["dimensionMappings"][0]["targetVisualId"]
        path = next(p for p in raw if p.endswith(f"/visuals/{target}/properties.json"))
        props = deepcopy(raw[path])
        props["properties"]["pivotAssignments"] = [
            a for a in props["properties"]["pivotAssignments"] if a.get("sourceType") != "BlendMeasure"]
        cleared, _, _ = scoped_candidate(envelope, {
            "connectedPlanning/blend.json": context["emptySnapshot"], path: props})
        self.assertEqual(validate_blend_references(unpack(cleared)),
                         {"assigned": 0, "definitions": 0, "mappings": 0})

    def test_alm_fixture_storage_profiles_resolve_current_source_keys_without_mutation(self):
        from runtime.forecast_review import from_sheet_assignment
        raw, context = self.alm_fixture()
        template = next(part["columns"][0] for path, part in raw.items() if path.endswith("/dataInput.json"))
        for profile in context["runtimeIdentityExamples"]:
            record = deepcopy(template)
            record["measureGuid"] = record["columnMeta"]["id"] = profile["measureGuid"]
            record["visualId"] = profile["sourceVisualId"]
            record["sqlPk"] = profile["sqlPk"]
            before = deepcopy(record)
            with self.subTest(storage=profile["storage"]):
                assigned = from_sheet_assignment(record, profile["sourceVisualId"], "Synthetic source")
                self.assertEqual(assigned["sourceId"], profile["expectedSourceMeasureId"])
                self.assertEqual(assigned["id"], profile["expectedSourceMeasureId"])
                self.assertEqual(assigned["visualId"], profile["sourceVisualId"])
                self.assertEqual(record, before)

    def cache_chain(self):
        raw = {'definition.json': {'sheets': []}}
        visuals = [str(UUID(int=i)) for i in range(1, 7)]
        for i, visual in enumerate(visuals):
            sheet_id = 'sheet-' + str(i + 1)
            raw['definition.json']['sheets'].append({
                'recordGuid': sheet_id, 'displayName': 'Stage ' + str(i + 1),
                'isHidden': i < 5,
                'workloadItemEntityVisuals': [{
                    'visualId': visual, 'visualType': 'PLANNING' if i < 5 else 'ANALYTICS_PLUS',
                }],
            })
            assignments = [] if i == 0 else [{'sourceType': 'Visual', 'visualId': visuals[i - 1]}]
            if i == 4:
                assignments.append({'sourceType': 'Visual', 'visualId': visuals[2]})
            raw[f'sheets/{sheet_id}/visuals/{visual}/properties.json'] = {
                'properties': {'pivotAssignments': assignments,
                               'superFilterAssignments': [{'pivotAssignments': deepcopy(assignments)}]},
            }
        return raw, visuals

    def test_source_cache_requirements_order_hidden_sources_without_claiming_readiness(self):
        from runtime.blend import from_sheet_cache_requirements
        raw, visuals = self.cache_chain()
        before = deepcopy(raw)
        report = from_sheet_cache_requirements(raw)
        self.assertEqual(raw, before)
        self.assertEqual(report['status'], 'requires-native-verification')
        self.assertEqual([s['visualId'] for s in report['sourceReports']], visuals[:5])
        self.assertTrue(all(s['hidden'] for s in report['sourceReports']))
        self.assertTrue(all(s['cacheReadiness'] == 'not-tested' for s in report['sourceReports']))
        self.assertEqual(report['sourceReports'][2]['consumerVisualIds'], visuals[3:5])
        self.assertEqual(report['publicCacheInitialization'], 'unavailable')
        # Sheet order is not dependency order, and embedded copies are not new cache owners.
        raw['definition.json']['sheets'].reverse()
        raw['definition.json']['sheets'][0]['workloadItemEntityVisuals'].append({
            'visualId': visuals[0], 'visualType': 'PLANNING', 'isEmbedded': True,
        })
        self.assertEqual(from_sheet_cache_requirements(raw), report)

    def test_source_cache_requirements_resolve_create_aliases_only_when_explicit(self):
        from runtime.blend import from_sheet_cache_requirements
        raw, visuals = self.cache_chain()
        for path, part in raw.items():
            if not path.endswith('/properties.json'):
                continue
            for assignment in part['properties']['pivotAssignments']:
                assignment['visualId'] = str(visuals.index(assignment['visualId']) + 1)
            part['properties']['superFilterAssignments'] = []
        with self.assertRaisesRegex(ValueError, 'source visual is unresolved'):
            from_sheet_cache_requirements(raw)
        report = from_sheet_cache_requirements(raw, create_sources=True)
        self.assertEqual([s['visualId'] for s in report['sourceReports']], visuals[:5])

    def test_source_cache_requirements_reject_cycles_and_do_not_invent_native_sources(self):
        from runtime.blend import from_sheet_cache_requirements
        raw, visuals = self.cache_chain()
        path = f'sheets/sheet-1/visuals/{visuals[0]}/properties.json'
        raw[path]['properties']['pivotAssignments'] = [{'sourceType': 'Visual', 'visualId': visuals[3]}]
        with self.assertRaisesRegex(ValueError, 'dependencies contain a cycle'):
            from_sheet_cache_requirements(raw)
        for path, part in raw.items():
            if path.endswith('/properties.json'):
                part['properties'] = {'pivotAssignments': [{'sourceType': 'PowerBI', 'id': 'Fact[Value]'}]}
        self.assertEqual(from_sheet_cache_requirements(raw)['sourceReports'], [])
        self.assertEqual(from_sheet_cache_requirements(raw)['status'], 'not-applicable')

    def composed_application(self):
        from runtime.planning_presentation import build_application
        from runtime.codec import load
        root = pathlib.Path(__file__).resolve().parents[1]
        app = build_application(load(root / "assets/fixtures/model.json"),
                                load(root / "assets/fixtures/finance-spec.json"))
        target, source = app["identities"][:2]
        path = f"sheets/{target['sheetId']}/visuals/{target['visualId']}/properties.json"
        axes = [a["id"] for a in app["raw"][path]["properties"]["pivotAssignments"]
                if a.get("bucketId") in ("rows", "columns")]
        part, assignment = planning_blend(
            "Operating forecast", "bm_guard", target["visualId"], axes[0], axes[1:],
            [{"sourceVisualId": source["visualId"],
              "measureToMember": {next(iter(source["measures"].values())): "All"}}], order=9)
        return compose_planning_blend(app, part, assignment), path

    def test_consumed_blend_sources_require_readiness_and_participate_in_cycles(self):
        from runtime.blend import from_sheet_cache_requirements
        app, path = self.composed_application()
        source = app["identities"][1]["visualId"]
        target = app["identities"][0]["visualId"]
        report = from_sheet_cache_requirements(app["raw"])
        self.assertEqual(report["status"], "requires-native-verification")
        entry, = report["sourceReports"]
        self.assertEqual(entry["visualId"], source)
        self.assertEqual(entry["consumerVisualIds"], [target])
        self.assertEqual(entry["cacheReadiness"], "not-tested")
        source_owner = app["identities"][1]
        source_path = f"sheets/{source_owner['sheetId']}/visuals/{source}/properties.json"
        app["raw"][source_path]["properties"]["pivotAssignments"].append({
            "sourceType": "Visual", "visualId": target,
        })
        with self.assertRaisesRegex(ValueError, "dependencies contain a cycle"):
            from_sheet_cache_requirements(app["raw"])
        app["raw"][source_path]["properties"]["pivotAssignments"].pop()
        app["raw"][path]["properties"]["pivotAssignments"].pop()
        self.assertEqual(from_sheet_cache_requirements(app["raw"])["status"], "not-applicable")

    def test_public_client_rejects_empty_blend_before_credentials_or_journaling(self):
        from runtime.codec import pack
        from runtime.transport import Client
        for route in ("/workspaces/w/plans", "/workspaces/w/plans/p/updateDefinition"):
            for defect in ("empty", "missing_part", "missing_mapping"):
                app, _ = self.composed_application()
                document = app["raw"]["connectedPlanning/blend.json"]
                if defect == "empty":
                    document.update(blendMeasures=[], dimensionMappings=[])
                elif defect == "missing_part":
                    del app["raw"]["connectedPlanning/blend.json"]
                else:
                    document["dimensionMappings"] = []
                with self.subTest(route=route, defect=defect), tempfile.TemporaryDirectory() as run:
                    client = Client("https://api.fabric.microsoft.com/v1", "UNSET_BLEND_TOKEN",
                                    journal=run, adapter=lambda *args: self.fail("Unexpected submission"))
                    with patch.object(client, "_token", side_effect=AssertionError("Credentials requested")), \
                            self.assertRaisesRegex(ValueError, "no definition|require connectedPlanning|no target mapping"):
                        client.request("POST", route, pack(app["raw"]), label="bad-blend")
                    self.assertEqual(list(pathlib.Path(run).iterdir()), [])

    def test_saved_readback_rejects_a_matching_but_orphaned_blend(self):
        from runtime.authoring_flow import verify_saved_definition
        app, _ = self.composed_application()
        raw = app["raw"]
        raw["connectedPlanning/blend.json"].update(blendMeasures=[], dimensionMappings=[])
        result = verify_saved_definition(raw, deepcopy(raw))
        self.assertEqual(result["status"], "failed")
        self.assertIn("no definition", result["error"])

    def test_embedded_filter_blends_are_checked(self):
        app, path = self.composed_application()
        props = app["raw"][path]["properties"]
        assignment = props["pivotAssignments"].pop()
        assignment.update(id="bm_missing", sourceId="bm_missing")
        props["visualState"]["embeddedSuperFilter"] = {
            "superFilterAssignments": [{"pivotAssignments": [assignment]}]}
        with self.assertRaisesRegex(ValueError, "no definition"):
            validate_blend_references(app["raw"])

    def test_explicit_clear_is_valid_after_consumers_are_removed(self):
        from runtime.planning_integrity import check_definition
        from runtime.authoring_flow import verify_saved_definition
        app, path = self.composed_application()
        raw = app["raw"]
        raw[path]["properties"]["pivotAssignments"].pop()
        raw["connectedPlanning/blend.json"].update(blendMeasures=[], dimensionMappings=[])
        check_definition(raw)
        self.assertEqual(verify_saved_definition(raw, deepcopy(raw))["status"], "passed-authored-definition")

    def test_native_blend_identities_survive_public_create(self):
        from runtime.codec import pack, unpack, loads
        from runtime.transport import Client
        app, path = self.composed_application()
        submitted = []
        def adapter(method, url, headers, body):
            submitted.append(unpack(loads(body.decode())))
            return {"status": 201, "headers": {}, "body": {"id": "p"}}
        with tempfile.TemporaryDirectory() as run, patch.dict(os.environ, {"BLEND_TEST_TOKEN": "synthetic"}):
            client = Client("https://api.fabric.microsoft.com/v1", "BLEND_TEST_TOKEN",
                            journal=run, adapter=adapter)
            client.request("POST", "/workspaces/w/plans", pack(app["raw"]), label="create")
        self.assertEqual(submitted[0]["connectedPlanning/blend.json"],
                         app["raw"]["connectedPlanning/blend.json"])
        self.assertEqual(submitted[0][path]["properties"]["pivotAssignments"][-1]["sourceId"], "bm_guard")

    def test_visual_bindings_follow_owners_and_destination_axes(self):
        sales, cost, expense, target = [str(UUID(int=i)) for i in range(1, 5)]
        account, region, quarter = "Ledger[Account]", "Geo[Region]", "Date[Quarter]"
        owners = [{"visualId": visual, "measures": {"forecast": mid}}
                  for visual, mid in [(cost, "21"), (expense, "31"), (sales, "11")]]
        next(owner for owner in owners if owner["visualId"] == sales)["measures"]["discount"] = "12"
        owners.append({"visualId": target, "sheetId": "summary"})
        path = f"sheets/summary/visuals/{target}/properties.json"
        fields = [{"id": quarter, "bucketId": "columns", "order": 0},
                  {"id": account, "bucketId": "rows", "order": 1},
                  {"id": "Scenario", "bucketId": "filters"},
                  {"id": "Actual", "bucketId": "ameasure"},
                  {"id": region, "bucketId": "rows", "order": 0}]
        app = {"identities": owners, "raw": {path: {"properties": {"pivotAssignments": fields}}}}
        match = {"method": "match"}
        members = {"method": "byMeasure", "measureToMember": {"discount": "Discounts", "forecast": "Sales"}}
        constant = {"method": "constant", "member": "COGS"}
        sources = {vid: {"measures": ["forecast"], "rules": {account: rule, region: match, quarter: match}}
                   for vid, rule in [(expense, match), (sales, members), (cost, constant)]}
        sources[sales]["measures"].append("discount")

        def build():
            return planning_blend_from_visuals("Outlook", "bm_test", app, target, sources, order=1)[0]

        part = build()
        definitions = part["blendMeasures"][0]["sources"]
        self.assertEqual({s["sourceVisualId"]: s["measureIds"] for s in definitions},
                         {sales: ["11", "12"], cost: ["21"], expense: ["31"]})
        mappings = part["dimensionMappings"][0]["mappings"][0]["sources"]
        for source in mappings:
            self.assertEqual([d["targetDimensionId"] for d in source["dimensions"]], [region, account, quarter])
        account_rules = {s["sourceVisualId"]: s["dimensions"][1] for s in mappings}
        self.assertEqual(account_rules[sales]["measureToMember"], {"11": "Sales", "12": "Discounts"})
        self.assertEqual(account_rules[cost], dict(constant, targetDimensionId=account))
        self.assertEqual(account_rules[expense], dict(match, targetDimensionId=account))

        owners.reverse()
        sources = dict(reversed(sources.items()))
        self.assertCountEqual(build()["dimensionMappings"][0]["mappings"][0]["sources"], mappings)
        fields[1].update(bucketId="columns", order=1)
        for source in build()["dimensionMappings"][0]["mappings"][0]["sources"]:
            self.assertEqual([d["targetDimensionId"] for d in source["dimensions"]], [region, quarter, account])
        fields.append({"id": "Date[Month]", "bucketId": "columns", "order": 2})
        with self.assertRaisesRegex(ValueError, "every destination"):
            build()
        fields.pop()
        sources[sales]["rules"][account] = dict(method="byMeasure", measureToMember={"21": "Sales"})
        with self.assertRaisesRegex(ValueError, "each selected measure"):
            build()
        sources[sales]["measures"] = ["21"]
        with self.assertRaisesRegex(ValueError, "belonging to source"):
            build()

    def test_industry_requests_find_connected_report_guide(self):
        for prompt in ("Bring the order forecast and factory capacity plan together for S&OP by quarter.",
                       "Bring purchase and shipping plans into an inventory report by warehouse and fiscal month.",
                       "Combine online and distributor forecasts and apply our price book by channel.",
                       "Pull salaries, incentives and the annual audit fee into our quarterly FP&A report."):
            with self.subTest(prompt=prompt):
                route = discover(prompt)["modules"][0]
                self.assertEqual(route["id"], "BLEND-DIMENSION-MAPPING")
                self.assertIn("connected-planning-examples.md", [guide["file"] for guide in route["guides"]])

        for prompt in ("Chart demand versus capacity", "Show closing stock from opening, receipts and shipments.",
                       "Build an inventory dashboard", "Join our demand and capacity plans in InfoBridge."):
            with self.subTest(prompt=prompt):
                self.assertNotEqual(discover(prompt)["modules"][0]["id"], "BLEND-DIMENSION-MAPPING")

    def test_repeat_job_rate_in_each_location(self):
        prompt = "Use the same rate from the job plan for every location on the staffing sheet."
        route = discover(prompt)["modules"][0]
        self.assertEqual(route["id"], "BLEND-DIMENSION-MAPPING")
        self.assertIn("planning-repeat-mapping", [op["id"] for op in route["operations"]])
        source, target = (str(UUID(int=i)) for i in (1, 2))
        job, location = "Job[Title]", "Site[Location]"
        group = planning_repeat_mapping(target, source, "701", [job, location], repeat_dimension=location)
        self.assertEqual(group, {"targetVisualId": target, "mappings": [{
            "measureType": "planning", "measureId": "701", "valid": True,
            "sources": [{"sourceVisualId": source, "dimensions": [
                {"targetDimensionId": job, "method": "match"},
                {"targetDimensionId": location, "method": "repeat"}]}]}]})

    def test_forecast_lookup_by_supplier_code(self):
        prompt = "Use the mapping sheet to show the supplier forecast by reporting name in each district."
        route = discover(prompt)["modules"][0]
        self.assertEqual(route["id"], "BLEND-DIMENSION-MAPPING")
        self.assertIn("planning-mapping-table", [op["id"] for op in route["operations"]])
        source, lookup, target = (str(UUID(int=i)) for i in (1, 2, 3))
        district, name = "Geo[District]", "Supplier[ReportingName]"
        pairs = [{"mappingColumn": "Supplier[Code]", "sourceDimensionIds": ["Purchases[VendorCode]"]}]
        group = planning_mapping_table(target, source, "501", [district, name],
                                       mapping_sheet_id=lookup, member_dimension=name, source_match=pairs)
        self.assertEqual(group, {"targetVisualId": target, "mappings": [{
            "measureType": "planning", "measureId": "501", "valid": True,
            "sources": [{"sourceVisualId": source, "dimensions": [
                {"targetDimensionId": district, "method": "match"},
                {"targetDimensionId": name, "method": "mappingTable", "mapping": {
                    "sheetId": lookup, "separator": "", "sourceMatch": pairs,
                    "memberColumn": name, "targetColumn": name}}]}]}]})

    def test_site_maintenance_to_one_facilities_account(self):
        prompt = "Put the maintenance forecast from another sheet on one fixed account, Facilities, by district and month."
        route = discover(prompt)["modules"][0]
        self.assertEqual(route["id"], "BLEND-DIMENSION-MAPPING")
        self.assertIn("planning-constant-mapping", [op["id"] for op in route["operations"]])
        district, account, month = "Geo[District]", "Ledger[Account]", "Date[Month]"
        source, target = (str(UUID(int=i)) for i in (1, 2))
        group = planning_constant_mapping(target, source, "501", [district, account, month],
                                          constant_dimension=account, member="Facilities")
        self.assertEqual(group, {"targetVisualId": target, "mappings": [{
            "measureType": "planning", "measureId": "501", "valid": True,
            "sources": [{"sourceVisualId": source, "dimensions": [
                {"targetDimensionId": district, "method": "match"},
                {"targetDimensionId": account, "method": "constant", "member": "Facilities"},
                {"targetDimensionId": month, "method": "match"}]}]}]})

    def test_clinic_summary_by_service_line(self):
        prompt = "On a second sheet, summarize clinic spending by service line and keep the same district and month."
        self.assertEqual(discover(prompt)["modules"][0]["id"], "PLANNING-ATTRIBUTE-ROLLUP")
        self.assertNotEqual(discover("Show revenue by product family")["modules"][0]["id"],
                            "PLANNING-ATTRIBUTE-ROLLUP")
        source, target = (str(UUID(int=i)) for i in (1, 2))
        district, service, month = "Geo[District]", "Clinic[ServiceLine]", "Date[Month]"
        group = planning_attribute_mapping(target, source, "10001", [district, service, month],
                                           attribute_dimension=service, attribute_table="Clinic",
                                           attribute_column=service)
        self.assertEqual(group["targetVisualId"], target)
        mapping, = group["mappings"]
        self.assertEqual(mapping, {
            "measureType": "planning", "measureId": "10001", "valid": True,
            "sources": [{"sourceVisualId": source, "dimensions": [
                {"targetDimensionId": district, "method": "match"},
                {"targetDimensionId": service, "method": "attribute",
                 "attribute": {"table": "Clinic", "column": service}},
                {"targetDimensionId": month, "method": "match"}]}]})

    def test_operating_budget(self):
        prompt = ("Bring the fleet fuel forecast by truck and the depot rent forecast by site "
                  "into one monthly operating budget. Put fuel under Transport and rent under "
                  "Premises, keeping year and month.")
        route = discover(prompt)["modules"][0]
        self.assertEqual(route["id"], "BLEND-DIMENSION-MAPPING")
        self.assertIn("runtime.blend.planning_blend", route["operations"][0]["symbols"])

        fleet, depot, budget = [str(UUID(int=i)) for i in (1, 2, 3)]
        owners = {fleet: {"10000000000000000001": "Transport"},
                  depot: {"10000000000000000002": "Premises"}}
        shared = ["Calendar[Year]", "Calendar[Month]"]
        part, value = planning_blend(
            "Operating forecast", "bm_" + UUID(int=4).hex, budget, "Budget[Line]", shared,
            [{"sourceVisualId": owner, "measureToMember": members}
             for owner, members in owners.items()], order=2)
        definition, = part["blendMeasures"]
        group, = part["dimensionMappings"]
        mapping, = group["mappings"]
        self.assertEqual(group["targetVisualId"], budget)
        self.assertEqual(value["sourceType"], "BlendMeasure")
        self.assertEqual(value["id"], value["sourceId"])
        self.assertEqual(value["id"], mapping["measureId"])
        self.assertEqual(value["id"], definition["blendMeasureId"])
        self.assertEqual({s["sourceVisualId"]: s["measureIds"] for s in definition["sources"]},
                         {owner: list(members) for owner, members in owners.items()})
        self.assertEqual({s["sourceVisualId"] for s in mapping["sources"]}, set(owners))
        for source in mapping["sources"]:
            member, *periods = source["dimensions"]
            self.assertEqual(member, {"method": "byMeasure", "targetDimensionId": "Budget[Line]",
                                      "measureToMember": owners[source["sourceVisualId"]]})
            self.assertEqual(periods, [{"method": "match", "targetDimensionId": dim} for dim in shared])

    def test_composed_blend_is_validated_as_one_graph(self):
        from copy import deepcopy
        from runtime.planning_presentation import build_application
        from runtime.codec import load
        root = pathlib.Path(__file__).resolve().parents[1]
        built = build_application(load(root / "assets/fixtures/model.json"),
                                  load(root / "assets/fixtures/finance-spec.json"))
        target, source = built["identities"][:2]
        target_id = target["visualId"]
        source_measure = next(iter(source["measures"].values()))
        target_path = f"sheets/{target['sheetId']}/visuals/{target_id}/properties.json"
        axes = [
            field["id"] for field in
            sorted(built["raw"][target_path]["properties"]["pivotAssignments"],
                   key=lambda field: (field.get("bucketId") != "rows",
                                      field.get("order", 0)))
            if field.get("bucketId") in ("rows", "columns")
        ]
        part, assignment = planning_blend(
            "Composed forecast", "bm_composed", target_id, axes[0], axes[1:],
            [{"sourceVisualId": source["visualId"],
              "measureToMember": {source_measure: "All"}}],
            order=9,
        )

        composed = compose_planning_blend(built, part, assignment)
        summary = validate_blend_references(composed["raw"])
        self.assertEqual(summary, {"assigned": 1, "definitions": 1, "mappings": 1})
        from runtime.validate import validate_plan
        self.assertEqual(validate_plan(composed["raw"])["blendAssignments"], 1)
        self.assertEqual(compose_planning_blend(composed, part, assignment)["raw"], composed["raw"])

        incomplete = deepcopy(composed["raw"])
        incomplete["connectedPlanning/blend.json"]["dimensionMappings"][0]["mappings"][0][
            "sources"][0]["dimensions"].pop()
        with self.assertRaisesRegex(ValueError, "every Planning row and column"):
            validate_plan(incomplete)

        broken = deepcopy(composed["raw"])
        broken["connectedPlanning/blend.json"] = {
            "schemaVersion": 1, "blendMeasures": [], "dimensionMappings": []}
        with self.assertRaisesRegex(ValueError, "no definition"):
            validate_plan(broken)

    def test_other_cross_sheet_intents(self):
        for prompt in ("Use a value from another sheet", "Join two queries in InfoBridge",
                       "Compare actuals and forecasts from different sheets in a variance chart"):
            with self.subTest(prompt=prompt):
                self.assertNotEqual(discover(prompt)["modules"][0]["id"], "BLEND-DIMENSION-MAPPING")

    def test_pnl_destination_selects_member_mapping(self):
        for prompt in ("Bring multiple sheets into P&L.",
                       "Combine our workforce and events plans in one profit and loss statement.",
                       "Bring staffing and subscriptions into the income statement.",
                       "We used to append sheets in InfoBridge. Now bring those plans into a P/L.",
                       "Build a P and L from our sales and overhead plans instead of using InfoBridge."):
            with self.subTest(prompt=prompt):
                self.assertEqual(discover(prompt)["modules"][0]["id"], "BLEND-DIMENSION-MAPPING")
        prompt = "Build a reusable query by appending the sheets for the P&L"
        self.assertEqual(discover(prompt)["modules"][0]["id"], "INFOBRIDGE-TRANSFORM")

    def test_structured_pnl_intent_keeps_unresolved_accounts_on_blend_route(self):
        text = "Bring retail and wholesale plans into the income statement."
        brief = {"request": text, "requirements": [{"id": "pnl", "text": text,
                  "intent": "sheet-forecast-rollup", "details": {}}]}
        requirement, = plan_intent(brief)["requirements"]
        self.assertEqual([op["id"] for op in requirement["operations"]], ["planning-blend"])
        self.assertIn("measureToMember", requirement["unresolved"])

    def test_advertised_mapping_commands_execute(self):
        import json, shlex, subprocess, sys, tempfile
        from pathlib import Path
        from runtime.discovery import catalog
        root = Path(__file__).resolve().parents[1]
        target, source, lookup = [str(UUID(int=i)) for i in (10, 11, 12)]
        dims = ["DimRegion[RegionName]", "DimAccount[AccountName]"]
        shared = dict(target_visual_id=target, source_visual_id=source, target_dimensions=dims)
        requests = {
            "repeat-mapping": dict(shared, measure_id="701", repeat_dimension=dims[1]),
            "constant-mapping": dict(shared, measure_id="702", constant_dimension=dims[1], member="Facilities"),
            "mapping-table": dict(shared, measure_id="703", mapping_sheet_id=lookup, member_dimension=dims[1],
                                  source_match=[{"mappingColumn": "DimProduct[ProductID]",
                                                 "sourceDimensionIds": ["DimProduct[ProductID]"]}]),
            "attribute-mapping": dict(shared, measure_id="704", attribute_dimension=dims[1],
                                      attribute_table="Clinic", attribute_column="Clinic[ServiceLine]"),
        }
        advertised = {command.split()[3]: command for action in catalog()["actions"].values()
                      if (command := action["command"] or "").startswith("python scripts/plan.py construct-native ")}
        self.assertTrue(set(requests) <= set(advertised), sorted(set(requests) - set(advertised)))
        with tempfile.TemporaryDirectory() as folder:
            for kind, request in requests.items():
                argv = shlex.split(advertised[kind])[1:]
                request_file = Path(folder) / (kind + ".json")
                payload_file = Path(folder) / (kind + ".out.json")
                argv[argv.index("--input") + 1] = str(request_file)
                argv[argv.index("--out") + 1] = str(payload_file)
                request_file.write_text(json.dumps(request), encoding="utf-8")
                result = subprocess.run([sys.executable] + argv, cwd=root, capture_output=True, text=True)
                with self.subTest(kind=kind):
                    self.assertEqual(result.returncode, 0, result.stderr)
                    group = json.loads(payload_file.read_text(encoding="utf-8"))
                    self.assertEqual(group["targetVisualId"], target)
                    self.assertEqual([rule["method"] for rule in group["mappings"][0]["sources"][0]["dimensions"]][-1],
                                     {"repeat-mapping": "repeat", "constant-mapping": "constant",
                                      "mapping-table": "mappingTable", "attribute-mapping": "attribute"}[kind])

    def test_blend_helpers_refuse_unresolved_input(self):
        target, source, lookup = (str(UUID(int=i)) for i in (20, 21, 22))
        region, account = "Geo[Region]", "Ledger[Account]"
        dims = [region, account]
        base = dict(target_visual_id=target, source_visual_id=source, target_dimensions=dims)
        cases = [
            (planning_attribute_mapping, dict(base, measure_id="1", attribute_dimension=account,
                                              attribute_table=" ", attribute_column=account), "attribute table"),
            (planning_constant_mapping, dict(base, measure_id="1", constant_dimension=account, member="  "),
             "destination member"),
            (planning_mapping_table, dict(base, measure_id="1", mapping_sheet_id=lookup, member_dimension=account,
                                          source_match=[{"mappingColumn": "C", "sourceDimensionIds": ["D"]}],
                                          separator=None), "string separator"),
            (planning_mapping_table, dict(base, measure_id="1", mapping_sheet_id=lookup, member_dimension=account,
                                          source_match=[{"mappingColumn": "C", "sourceDimensionIds": []}],
                                          separator=""), "ordered source dimension"),
            (planning_mapping_table, dict(base, measure_id="1", mapping_sheet_id=lookup, member_dimension=account,
                                          source_match=[], separator=""), "at least one source"),
            (planning_repeat_mapping, dict(base, measure_id="", repeat_dimension=account), "source measure"),
            (planning_repeat_mapping, dict(base, measure_id="1", repeat_dimension="Site[Location]"),
             "including the mapped"),
            (planning_repeat_mapping, dict(base, measure_id="1", repeat_dimension=account,
                                           target_dimensions=region), "visual order"),
        ]
        for factory, kwargs, fragment in cases:
            with self.subTest(callable=factory.__name__, fragment=fragment):
                with self.assertRaisesRegex(ValueError, fragment):
                    factory(**kwargs)

        blend = dict(name="Outlook", blend_id="bm_outlook", target_visual_id=target, member_dimension=account,
                     match_dimensions=[region], order=1,
                     sources=[{"sourceVisualId": source, "measureToMember": {"11": "Sales"}}])
        for kwargs, fragment in [
            (dict(blend, match_dimensions=region), "sequence of shared"),
            (dict(blend, match_dimensions=[account]), "Each target dimension needs one rule"),
            (dict(blend, sources=[blend["sources"][0], {"sourceVisualId": source, "measureToMember": {"12": "Cost"}}]),
             "same source visual"),
            (dict(blend, sources=[{"sourceVisualId": source, "measureToMember": {"11": None}}]),
             "resolved member names"),
            (dict(blend, blend_id="outlook"), "stable blend identity"),
            (dict(blend, sources=[]), "Planning source is required"),
        ]:
            with self.subTest(fragment=fragment):
                with self.assertRaisesRegex(ValueError, fragment):
                    planning_blend(**kwargs)

    def test_visual_blend_refuses_ambiguous_axes_and_foreign_measures(self):
        target, source = (str(UUID(int=i)) for i in (30, 31))
        region, account = "Geo[Region]", "Ledger[Account]"
        app = {"identities": [{"visualId": source, "sheetId": "detail", "measures": {"forecast": "11"}},
                              {"visualId": target, "sheetId": "summary", "measures": {}}],
               "raw": {f"sheets/summary/visuals/{target}/properties.json":
                       {"properties": {"pivotAssignments": [{"id": region, "bucketId": "rows", "order": 0},
                                                            {"id": account, "bucketId": "columns", "order": 0}]}}}}
        rules = {region: {"method": "match"}, account: {"method": "match"}}
        with self.assertRaisesRegex(ValueError, "belonging to source visual"):
            planning_blend_from_visuals("Outlook", "bm_one", app, target,
                                        {source: {"measures": ["missing"], "rules": rules}}, order=1)
        with self.assertRaisesRegex(ValueError, "distinct string measure IDs"):
            planning_blend_from_visuals("Outlook", "bm_one", app, target,
                                        {source: {"measures": ["forecast", "forecast"], "rules": rules}}, order=1)
        with self.assertRaisesRegex(ValueError, "each selected measure"):
            planning_blend_from_visuals("Outlook", "bm_one", app, target,
                                        {source: {"measures": ["forecast"], "rules": {
                                            **rules, account: {"method": "byMeasure", "measureToMember": {}}}}}, order=1)
        app["raw"][f"sheets/summary/visuals/{target}/properties.json"]["properties"]["pivotAssignments"][1][
            "id"] = region
        with self.assertRaisesRegex(ValueError, "one rule"):
            planning_blend_from_visuals("Outlook", "bm_one", app, target,
                                        {source: {"measures": ["forecast"], "rules": rules}}, order=1)

    def test_duplicate_dimension_and_filter_column_names_and_chart_bindings_are_guarded(self):
        from copy import deepcopy
        from runtime.codec import load
        from runtime.construct import planning
        from runtime.definition_audit import audit_definition
        from runtime.filters import forward_filters, selection
        from runtime.forecast_review import comparison_chart, from_sheet_assignment
        from runtime.identity import Registry
        from runtime.planning_integrity import check_blend_hygiene, check_definition
        from runtime.planning_presentation import build_application
        from runtime.validate import validate_plan

        root = pathlib.Path(__file__).resolve().parents[1]
        model = load(root / "assets/fixtures/model.json")
        colliding_model = deepcopy(model)
        colliding_model["fields"].extend([
            {"id": "Region Master[Description]", "tableName": "Region Master", "columnName": "Description",
             "columnType": "Column", "dataType": "String"},
            {"id": "Category Master[Description]", "tableName": "Category Master", "columnName": "Description",
             "columnType": "Column", "dataType": "String"},
        ])
        with self.assertRaisesRegex(ValueError, "Duplicate dimension columnName"):
            planning(colliding_model, {
                "name": "Colliding",
                "rows": ["Region Master[Description]", "Category Master[Description]"],
                "columns": ["Period[Month]"],
                "measures": [{"key": "u", "label": "Units", "kind": "DataInput"}],
            }, Registry())

        chart = {"visualType": 50, "visualState": {}, "pivotAssignments": [], "superFilterAssignments": []}
        forward_filters(chart, selection(colliding_model, "Region Master[Description]", values=["East"]))
        with self.assertRaisesRegex(ValueError, "Colliding filter columnName"):
            forward_filters(chart, selection(colliding_model, "Category Master[Description]", values=["Juices"]))

        built = build_application(model, {**load(root / "assets/fixtures/finance-spec.json"), "profile": "application-baseline"})
        raw = deepcopy(built["raw"])
        owner = built["identities"][0]
        owner_prefix = f"sheets/{owner['sheetId']}/visuals/{owner['visualId']}/"
        record = next(c for c in raw[owner_prefix + "dataInput.json"]["columns"]
                      if "DataInput" in c["columnMeta"]["measure_type"])
        src = {k: deepcopy(v) for k, v in record.items() if k != "visualId"}
        vis_ac = from_sheet_assignment(src, "1", "Workforce", "Forecast", bucket="ameasure", order=0)
        self.assertIn("measureGuid", vis_ac)
        dash = built["dashboardIdentities"][0]
        chart_path = next(
            p for p in raw
            if p.startswith(f"sheets/{dash['sheetGuid']}/visuals/")
            and p.endswith("/properties.json") and raw[p]["properties"].get("visualType") == 50
        )
        updated_chart = comparison_chart(raw[chart_path]["properties"], vis_ac, vis_ac)
        visual_pivots = [a for a in updated_chart["pivotAssignments"] if a.get("sourceType") == "Visual"]
        self.assertEqual(len(visual_pivots), 2)
        self.assertTrue(all("measureGuid" not in a for a in visual_pivots))
        raw[chart_path]["properties"] = updated_chart
        self.assertEqual(check_blend_hygiene(raw), [])

        bad_sort = deepcopy(raw)
        next(r for r in bad_sort[chart_path]["properties"]["superFilterAssignments"]
             if r.get("isDefaultMeasure"))["configuration"]["sort"][0].pop("visualId")
        self.assertTrue(any("missing visualId" in msg for msg in check_blend_hygiene(bad_sort)))
        self.assertTrue(any("blendHygiene" in item for item in audit_definition(bad_sort)["issues"]))
        with self.assertRaisesRegex(ValueError, "Blend/From Sheets integrity"):
            check_definition(bad_sort)
        with self.assertRaisesRegex(ValueError, "Blend/From Sheets integrity"):
            validate_plan(bad_sort)

        bad_dim = deepcopy(raw)
        bad_dim[owner_prefix + "properties.json"]["properties"]["pivotAssignments"][1]["columnName"] = (
            bad_dim[owner_prefix + "properties.json"]["properties"]["pivotAssignments"][0]["columnName"]
        )
        self.assertTrue(any("duplicate dimension columnName" in msg for msg in check_blend_hygiene(bad_dim)))
        with self.assertRaisesRegex(ValueError, "Blend/From Sheets integrity"):
            check_definition(bad_dim)

        bad_filter = deepcopy(raw)
        bad_filter[chart_path]["properties"]["visualState"]["embeddedSuperFilter"] = {
            "superFilterAssignments": [
                {"filter": [{"columnIds": ["Region Master[Description]"], "columnNames": ["Description"]}]},
                {"filter": [{"columnIds": ["Category Master[Description]"], "columnNames": ["Description"]}]},
            ]
        }
        self.assertTrue(any("colliding filter columnName" in msg for msg in check_blend_hygiene(bad_filter)))
        with self.assertRaisesRegex(ValueError, "Blend/From Sheets integrity"):
            validate_plan(bad_filter)

        # Planning From Sheets hygiene: customSource, measureGuid, and superFilterAssignments card
        self.assertIs(vis_ac.get("customSource"), True)
        bad_plan = deepcopy(raw)
        bad_vis = deepcopy(vis_ac)
        bad_vis.pop("customSource", None)
        bad_plan[owner_prefix + "properties.json"]["properties"]["pivotAssignments"].append(bad_vis)
        hygiene_msgs = check_blend_hygiene(bad_plan)
        self.assertTrue(any("missing customSource=True" in msg for msg in hygiene_msgs))
        self.assertTrue(any("missing superFilterAssignments card" in msg for msg in hygiene_msgs))

        bad_guid = deepcopy(raw)
        wrong_vis = deepcopy(vis_ac)
        wrong_vis["measureGuid"] = "999"
        bad_guid[owner_prefix + "properties.json"]["properties"]["pivotAssignments"].append(wrong_vis)
        self.assertTrue(any("measureGuid mismatch" in msg for msg in check_blend_hygiene(bad_guid)))

    def test_chained_usecase_composer_populates_planning_visual_filters_scaling_and_aggregation(self):
        import base64
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from runtime.authoring_flow import verify_authored
        from runtime.codec import load
        from runtime.planning_integrity import check_blend_hygiene
        from runtime.usecase_composer import compose
        from runtime.usecases import current_model, field_requirements, prepare, recipe

        root = Path(__file__).resolve().parents[1]
        case = recipe("05-currency-risk")
        # Override one post-composed formula aggregation to Sum
        case["post"]["steps"][0]["formulas"][0]["aggregation"] = "Sum"
        native = {m["source"] for s in case["spec"]["sheets"] for m in s["measures"] if m["kind"] == "Native"}
        fields = []
        for key in field_requirements(case):
            table, col = key.split("[", 1)
            col = col[:-1]
            fields.append({
                "id": key, "tableName": table, "columnName": col,
                "columnType": "Measure" if key in native else "Column",
                "dataType": "Double" if key in native else "Int64" if col in ("Year", "Quarter", "MonthNumber") else "String",
            })
        model = {"reference": load(root / "assets/fixtures/model.json")["reference"], "fields": fields}
        with tempfile.TemporaryDirectory() as tmp:
            base, c, _ = prepare(case, model, tmp, "Chained Blend Check")
            out = compose(c, base)
        raw = out["raw"]
        self.assertEqual(check_blend_hygiene(raw), [])
        pages = {s["displayName"]: s for s in raw["definition.json"]["sheets"]}
        for sheet_name in ("Currency and Risk Outlook", "Quarterly Executive Outlook"):
            s = pages[sheet_name]
            vid = s["workloadItemEntityVisuals"][0]["visualId"]
            props = raw[f"sheets/{s['recordGuid']}/visuals/{vid}/properties.json"]["properties"]
            vis_measures = [a for a in props["pivotAssignments"] if a.get("sourceType") == "Visual"]
            self.assertTrue(vis_measures)
            self.assertTrue(all(a.get("customSource") is True for a in vis_measures))
            sfas = props["superFilterAssignments"]
            vis_cards = [
                r for r in sfas if r.get("isDefaultMeasure")
                and any(pa.get("sourceType") == "Visual" for pa in r.get("pivotAssignments", []))
            ]
            self.assertEqual(len(vis_cards), len(vis_measures))
            for card in vis_cards:
                self.assertTrue(card["configuration"]["sort"][0].get("visualId"))
            fm = props["visualState"]["formatConfig"]["measure"]
            for m in props["visualState"]["manage_measures"]:
                if m["label"] != "Executive Commentary":
                    self.assertTrue(any(e.get("format", {}).get("13") == "auto" for e in fm.get(m["id"], [])))
        s2 = pages["Currency and Risk Outlook"]
        v2 = s2["workloadItemEntityVisuals"][0]["visualId"]
        p2 = raw[f"sheets/{s2['recordGuid']}/visuals/{v2}/properties.json"]["properties"]
        base_id = next(m["id"] for m in p2["visualState"]["manage_measures"] if m["label"] == "Baseline Estimate USD")
        self.assertEqual(p2["visualState"]["aggregation_config"]["measure_aggregation"][base_id], {"row": "Sum", "column": "Sum"})

        # verify_authored(..., create_sources=True) reconciles numeric reactiveVisualProperties visualId -> GUID
        exported = deepcopy(raw)
        for sheet_name in ("Local Sales Estimate", "Currency and Risk Outlook", "Quarterly Executive Outlook"):
            owner = pages[sheet_name]
            dash = pages[sheet_name + " Dashboard"]
            rvp = exported[f"sheets/{dash['recordGuid']}/sheet.json"]["properties"]["reactiveVisualProperties"]
            rvp[0]["visualId"] = owner["workloadItemEntityVisuals"][0]["visualId"]
        self.assertEqual(verify_authored(exported, raw, create_sources=True)["status"], "passed-authored-fields")

        # current_model preserves TMDL calculated columns that omit dataType
        tmdl = "table 'Region Master'\n\tcolumn 'Sub Region' = 'East'\n\t\tsummarizeBy: none\n\tcolumn 'Amount' = 1\n\t\tsummarizeBy: sum\n"
        encoded = base64.b64encode(tmdl.encode("utf-8")).decode("ascii")
        fake_def = {"definition": {"parts": [{"path": "definition/tables/Region Master.tmdl", "payloadType": "InlineBase64", "payload": encoded}]}}
        with tempfile.TemporaryDirectory() as tmp, patch("runtime.usecases.Client") as mock_cls:
            inst = mock_cls.return_value
            inst.request.side_effect = [{"body": {"displayName": "Demo"}}, {"body": fake_def}]
            inst.finish.return_value = {"body": fake_def}
            cfg = {"apiBase": "https://api.fabric.microsoft.com/v1", "tokenEnvironment": "TOK",
                   "modelReference": {"semanticModelWorkspaceId": "w", "semanticModelId": "m"}}
            m = current_model(cfg, tmp)
        by_id = {f["id"]: f["dataType"] for f in m["fields"]}
        self.assertEqual(by_id.get("Region Master[Sub Region]"), "String")
        self.assertEqual(by_id.get("Region Master[Amount]"), "Double")


