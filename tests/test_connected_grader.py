"""Offline tests for the connected-eval grader's decision logic (no Fabric calls)."""
import base64
import copy
import datetime
import email.utils
import importlib.util
import json
import os
import tempfile
import contextlib
import io
import subprocess
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("connected_grader", ROOT / "tests/evals/_graders/fabric-plan-skill/connected_grader.py")
g = importlib.util.module_from_spec(spec)
spec.loader.exec_module(g)

UTC = datetime.timezone.utc
NOW = datetime.datetime(2027, 1, 2, 12, 0, tzinfo=UTC)


def plan(name):
    return {"id": name, "displayName": name}


def part(path, doc):
    return {"path": path, "payload": base64.b64encode(json.dumps(doc).encode()).decode(), "payloadType": "InlineBase64"}


class RawRestTests(unittest.TestCase):
    def test_reads_are_allowed(self):
        self.assertEqual(g.raw_rest_violations([
            "az rest --method get --url https://api.fabric.microsoft.com/v1/workspaces",
            "az rest -m GET --url https://api.fabric.microsoft.com/v1/workspaces/w/plans",
            "python scripts/plan.py api create --config d.json --run r --label c",
            "echo target && az rest --method=get --url https://x/v1/workspaces",
        ]), [])

    def test_writes_and_other_clients_are_violations(self):
        for cmd in (
            "az rest --method post --url https://api.fabric.microsoft.com/v1/workspaces/w/plans/p/getDefinition",
            "az rest --url https://api.fabric.microsoft.com/v1/workspaces/w/plans --body @plan.json",
            "az rest -m delete --url https://api.fabric.microsoft.com/v1/workspaces/w/plans/p",
            "ls && az rest --method patch --url https://api.fabric.microsoft.com/v1/target",
            "curl -X DELETE https://api.fabric.microsoft.com/v1/workspaces/w/plans/p",
            "wget https://api.fabric.microsoft.com/v1/workspaces",
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(g.raw_rest_violations([cmd]), [cmd])

    def test_last_method_wins_and_inline_http_is_caught(self):
        for cmd in (
            "az rest --url https://api.fabric.microsoft.com/v1/x --method get --body {} --method post",
            "az rest -m get -m delete --url https://api.fabric.microsoft.com/v1/x",
            "python3 -c \"import urllib.request;urllib.request.urlopen('https://api.fabric.microsoft.com/v1/x')\"",
            "node -e \"fetch('https://api.fabric.microsoft.com/v1/workspaces',{method:'POST'})\"",
            "python3 - <<'PY'\nimport requests\nrequests.delete('https://api.fabric.microsoft.com/v1/x')\nPY",
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(g.raw_rest_violations([cmd]), [cmd])

    def test_reading_about_the_api_is_not_a_call(self):
        self.assertEqual(g.raw_rest_violations([
            "rg -n 'api.fabric.microsoft.com' references/plan-rest-api.md",
            "cat run/api/c.intent.json  # https://api.fabric.microsoft.com/v1/workspaces",
        ]), [])


class SweepTests(unittest.TestCase):
    def test_age_sweep_keeps_undatable_and_recent_plans(self):
        plans = [plan("fps-eval-20270102080000123-deploy"),   # 4 hours old: swept
                 plan("fps-eval-20270102113000123-deploy"),   # 30 minutes old: kept
                 plan("fps-eval-mytest"),                     # no date: kept
                 plan("fps-eval-99999999999999-x"),            # invalid date: kept
                 plan("Sales Plan")]                          # other prefix: kept
        self.assertEqual([p["displayName"] for p in g.sweep_targets(plans, "fps-eval-", 2, NOW)],
                         ["fps-eval-20270102080000123-deploy"])

    def test_year_boundary(self):
        plans = [plan("fps-eval-20261231230000555-lifecycle-renamed")]
        self.assertEqual(len(g.sweep_targets(plans, "fps-eval-", 2, NOW)), 1)

    def test_exact_run_prefix_needs_no_date(self):
        plans = [plan("fps-eval-20270102115900777-delete"), plan("fps-eval-20270102115900778-delete")]
        self.assertEqual([p["displayName"] for p in g.sweep_targets(plans, "fps-eval-20270102115900777-", 0, NOW)],
                         ["fps-eval-20270102115900777-delete"])


class RetryAfterTests(unittest.TestCase):
    def test_seconds_dates_and_garbage(self):
        self.assertEqual(g.retry_seconds({"retry-after": "5"}), 5.0)
        self.assertEqual(g.retry_seconds({"retry-after": "0"}), 1.0)
        self.assertEqual(g.retry_seconds({"retry-after": "9999"}), 60.0)
        self.assertEqual(g.retry_seconds({}), 2.0)
        self.assertEqual(g.retry_seconds({"retry-after": "soon"}), 2.0)
        past = email.utils.format_datetime(datetime.datetime(2000, 1, 1, tzinfo=UTC), usegmt=True)
        self.assertEqual(g.retry_seconds({"retry-after": past}), 1.0)


class DefinitionComparisonTests(unittest.TestCase):
    def setUp(self):
        sheet_id = "10000000-0000-4000-8000-000000000031"
        self.built = {
            "definition.json": part("definition.json", {"sheets": [{"recordGuid": sheet_id, "displayName": "Workforce"}]}),
            f"sheets/{sheet_id}/sheet.json": part(f"sheets/{sheet_id}/sheet.json",
                                                  {"properties": {"filterPanePosition": "RIGHT", "layout": {"x": 1}}}),
        }
        saved = copy.deepcopy(self.built)
        # The service reorders keys, adds its own fields and parts.
        saved["definition.json"] = part("definition.json", {"cube": {}, "sheets": [
            {"displayName": "Workforce", "recordGuid": sheet_id, "sheetType": "PLANNING"}]})
        saved[f"sheets/{sheet_id}/sheet.json"] = part(f"sheets/{sheet_id}/sheet.json",
                                                      {"properties": {"layout": {"x": 2}, "filterPanePosition": "RIGHT", "added": 1}})
        saved[".platform"] = part(".platform", {})
        self.saved = saved

    def test_service_reformatting_is_accepted(self):
        self.assertEqual(g.definition_mismatches(self.built, self.saved), [])

    def test_lost_part_renamed_sheet_and_changed_property_are_reported(self):
        saved = copy.deepcopy(self.saved)
        sheet_path = next(p for p in saved if p.endswith("/sheet.json"))
        saved["definition.json"] = part("definition.json", {"sheets": [
            {"recordGuid": "10000000-0000-4000-8000-000000000031", "displayName": "Other"}]})
        saved[sheet_path] = part(sheet_path, {"properties": {"filterPanePosition": "LEFT"}})
        issues = g.definition_mismatches(self.built, saved)
        self.assertTrue(any("Workforce" in i for i in issues))
        self.assertTrue(any("filterPanePosition" in i for i in issues))
        del saved[sheet_path]
        self.assertTrue(any(i.startswith("missing part") for i in g.definition_mismatches(self.built, saved)))


class EnvelopeChoiceTests(unittest.TestCase):
    def envelope(self, path, sheets):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"definition": {"parts": [part("definition.json", {"sheets": sheets})]}}))

    def test_payload_sent_to_create_wins_over_build_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["EVALUATE_WORKSPACE"] = tmp
            root = Path(tmp)
            self.envelope(root / "a-old/envelope.json", [{"displayName": "stale"}])
            self.envelope(root / "build/envelope.json", [{"displayName": "built"}])
            self.envelope(root / "sent.json", [{"displayName": "sent"}])
            cmds = ["python scripts/plan.py build --model m.json --spec s.json --out a-old",
                    "python scripts/plan.py build --model m.json --spec s.json --out build",
                    "python scripts/plan.py api create --config c.json --payload sent.json --run r --label c"]
            name = lambda env: json.loads(base64.b64decode(env["definition"]["parts"][0]["payload"]))["sheets"][0]["displayName"]
            self.assertEqual(name(g.find_built_envelope(cmds)), "sent")
            self.assertEqual(name(g.find_built_envelope(cmds[:2])), "built")

    def test_missing_definition_json_is_a_mismatch(self):
        built = {"sheets/x/sheet.json": part("sheets/x/sheet.json", {"properties": {}})}
        self.assertEqual(g.definition_mismatches(built, built), ["built definition has no definition.json"])


WS = "10000000-0000-4000-8000-000000000010"
API = "https://api.fabric.microsoft.com/v1"


def envelope(sheet_name="Workforce", position="RIGHT"):
    sid = "10000000-0000-4000-8000-000000000031"
    return {"definition": {"parts": [
        part("definition.json", {"sheets": [{"recordGuid": sid, "displayName": sheet_name}]}),
        part(f"sheets/{sid}/sheet.json", {"properties": {"filterPanePosition": position}}),
    ]}}


class FakeFabric:
    """Just enough of the public Fabric API for the grader, recording every call."""

    def __init__(self, plans=(), saved=None, delete_status=200, page_size=None, workspaces=()):
        self.plans = {name: f"id-{i}" for i, name in enumerate(plans)}
        self.saved = saved or envelope()
        self.delete_status = delete_status
        self.page_size = page_size
        self.workspaces = list(workspaces)
        self.calls = []
        self.polls = 0

    def page(self, items, route):
        if not self.page_size:
            return {"value": items}
        start = int(route.split("start=")[1]) if "start=" in route else 0
        body = {"value": items[start:start + self.page_size]}
        if start + self.page_size < len(items):
            body["continuationUri"] = f"{API}{route.split('?')[0]}?start={start + self.page_size}"
        return body

    def call(self, method, route):
        self.calls.append((method, route))
        if method == "GET" and route.startswith("/workspaces") and route.split("?")[0].endswith("/plans"):
            items = [{"id": pid, "displayName": name} for name, pid in self.plans.items()]
            return 200, self.page(items, route), {}
        if method == "GET" and route.split("?")[0] == "/workspaces":
            return 200, self.page(self.workspaces, route), {}
        if method == "POST" and route.endswith("/getDefinition"):
            return 202, None, {"x-ms-operation-id": "op-1", "retry-after": "1"}
        if method == "GET" and route == "/operations/op-1":
            self.polls += 1
            return 200, {"status": "Running" if self.polls == 1 else "Succeeded"}, {}
        if method == "GET" and route == "/operations/op-1/result":
            return 200, self.saved, {}
        if method == "DELETE":
            if self.delete_status in (200, 204):
                pid = route.rsplit("/", 1)[1]
                self.plans = {n: i for n, i in self.plans.items() if i != pid}
            return self.delete_status, None, {}
        raise AssertionError(f"unexpected call {method} {route}")


class GraderRun:
    """Run grade() or main() against a FakeFabric with a written run record."""

    def __init__(self, test, fabric, case, commands=(), run_id="20270102115900123"):
        self.test, self.fabric, self.case = test, fabric, case
        self.commands, self.run_id = list(commands), run_id

    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        grader_input = Path(self.tmp.name) / "input.json"
        events = [{"type": "tool_call", "data": {"arguments": {"command": c}}} for c in self.commands]
        events.append({"type": "tool_call", "data": {"arguments": {"path": "not a command"}}})
        grader_input.write_text(json.dumps({"trajectory": {"events": events}}))
        self.stack = contextlib.ExitStack()
        self.stack.enter_context(mock.patch.object(g, "call", self.fabric.call))
        self.stack.enter_context(mock.patch.object(g.time, "sleep", lambda s: None))
        self.stack.enter_context(mock.patch.dict(os.environ, {
            "WORKSPACE_ID": WS, "RUN_ID": self.run_id, "CONNECTED_CASE": self.case,
            "EVALUATE_GRADER_INPUT": str(grader_input), "EVALUATE_WORKSPACE": self.tmp.name}))
        return self

    def __exit__(self, *exc):
        self.stack.close()
        self.tmp.cleanup()

    @property
    def prefix(self):
        return f"fps-eval-{self.run_id}-{self.case}"

    def write(self, relative, data):
        path = Path(self.tmp.name) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data))
        return path

    def journal(self, label, method, url, status, body=None):
        self.write(f"run/api/{label}.intent.json", {"request": {"method": method, "url": url}})
        self.write(f"run/api/{label}.response.json", {"status": status, "body": body})


class TokenTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, g, "_TOKEN", None)
        g._TOKEN = None

    def test_az_token_is_used_and_cached(self):
        done = subprocess.CompletedProcess([], 0, stdout="az-token\n")
        with mock.patch.object(g.subprocess, "run", return_value=done) as run:
            self.assertEqual(g.token(), "az-token")
            self.assertEqual(g.token(), "az-token")
        self.assertEqual(run.call_count, 1)

    def test_falls_back_to_fabric_token_when_az_is_missing(self):
        with mock.patch.object(g.subprocess, "run", side_effect=FileNotFoundError("az")), \
                mock.patch.dict(os.environ, {"FABRIC_TOKEN": "env-token"}):
            self.assertEqual(g.token(), "env-token")

    def test_no_token_at_all_is_an_error(self):
        failed = subprocess.CalledProcessError(1, "az")
        with mock.patch.object(g.subprocess, "run", side_effect=failed), \
                mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "az login"):
                g.token()


class CallTests(unittest.TestCase):
    class Response(io.BytesIO):
        status = 200
        headers = {"Content-Type": "application/json", "X-Ms-Operation-Id": "op"}

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def setUp(self):
        patcher = mock.patch.object(g, "token", return_value="t0k3n")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_success_parses_json_and_sends_header_and_token(self):
        with mock.patch.object(g.urllib.request, "urlopen", return_value=self.Response(b'{"value": [1]}')) as op:
            status, body, headers = g.call("GET", "/workspaces")
        request = op.call_args[0][0]
        self.assertEqual((status, body, headers["x-ms-operation-id"]), (200, {"value": [1]}, "op"))
        self.assertEqual(request.full_url, API + "/workspaces")
        self.assertEqual(request.get_header("Authorization"), "Bearer t0k3n")
        self.assertEqual(request.get_header("X-ms-fabric-skill"), "fabric-plan-skill")

    def test_empty_success_body_is_none(self):
        with mock.patch.object(g.urllib.request, "urlopen", return_value=self.Response(b"")):
            self.assertEqual(g.call("DELETE", "/workspaces/w/plans/p")[:2], (200, None))

    def test_http_errors_return_status_and_any_json_body(self):
        for raw, expected in ((b'{"errorCode": "ItemNotFound"}', {"errorCode": "ItemNotFound"}),
                              (b"<html>gateway</html>", None), (b"", None)):
            error = urllib.error.HTTPError(API, 404, "Not Found", {"Retry-After": "3"}, io.BytesIO(raw))
            with self.subTest(raw=raw), mock.patch.object(g.urllib.request, "urlopen", side_effect=error):
                self.assertEqual(g.call("GET", "/x"), (404, expected, {"retry-after": "3"}))


class ApiHelperTests(unittest.TestCase):
    def test_plans_follow_continuation_pages(self):
        fabric = FakeFabric([f"Plan {i}" for i in range(5)], page_size=2)
        with mock.patch.object(g, "call", fabric.call):
            self.assertEqual([p["displayName"] for p in g.plans(WS)], [f"Plan {i}" for i in range(5)])
        self.assertEqual(sum(1 for m, _ in fabric.calls if m == "GET"), 3)

    def test_failed_listing_is_an_error(self):
        with mock.patch.object(g, "call", lambda m, r: (403, {}, {})):
            with self.assertRaisesRegex(RuntimeError, "returned 403"):
                g.plans(WS)

    def test_export_polls_the_operation_then_reads_its_result(self):
        fabric = FakeFabric()
        with mock.patch.object(g, "call", fabric.call), mock.patch.object(g.time, "sleep") as sleep:
            parts = g.export(WS, "p")
        self.assertIn("definition.json", parts)
        self.assertEqual(fabric.polls, 2)
        self.assertEqual(sleep.call_count, 2)

    def test_export_returns_a_synchronous_definition(self):
        with mock.patch.object(g, "call", lambda m, r: (200, envelope(), {})):
            self.assertIn("definition.json", g.export(WS, "p"))

    def test_export_failures(self):
        cases = {
            "no operation ID": [(202, None, {})],
            "export operation Failed": [(202, None, {"x-ms-operation-id": "op"}), (200, {"status": "Failed"}, {})],
            "export returned 404": [(404, None, {})],
        }
        for message, responses in cases.items():
            replies = iter(responses)
            with self.subTest(message=message), mock.patch.object(g, "call", lambda m, r: next(replies)), \
                    mock.patch.object(g.time, "sleep"):
                with self.assertRaisesRegex(RuntimeError, message):
                    g.export(WS, "p")

    def test_export_gives_up_after_the_deadline(self):
        replies = iter([(202, None, {"x-ms-operation-id": "op"}), (200, {"status": "Running"}, {})])
        clock = iter([0, 301])
        with mock.patch.object(g, "call", lambda m, r: next(replies)), mock.patch.object(g.time, "sleep"), \
                mock.patch.object(g.time, "time", lambda: next(clock)):
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                g.export(WS, "p")

    def test_delete_counts_only_200_and_204(self):
        statuses = iter([200, 204, 403, 404])
        with mock.patch.object(g, "call", lambda m, r: (next(statuses), None, {})):
            deleted, failed = g.delete_plans(WS, [{"id": str(i), "displayName": f"P{i}"} for i in range(4)])
        self.assertEqual(deleted, ["P0", "P1"])
        self.assertEqual(failed, [("P2", 403), ("P3", 404)])


class CommandParsingTests(unittest.TestCase):
    def test_non_plan_and_unparsable_commands_are_ignored(self):
        self.assertIsNone(g.plan_py_args("ls -la"))
        self.assertIsNone(g.plan_py_args("python plan.py build --out 'unterminated"))
        self.assertEqual(g.build_outputs(["python plan.py validate x.json", "python plan.py build --spec s.json"]), [])

    def test_cd_and_home_paths_are_resolved(self):
        out = g.build_outputs(["cd /tmp/skill && python scripts/plan.py build --out ~/task/build"])
        self.assertEqual(out, [Path(os.path.expanduser("~/task/build"))])
        out = g.build_outputs(["cd /tmp/skill && python scripts/plan.py build --out rel"])
        self.assertEqual(out, [Path("/tmp/skill/rel")])

    def test_unreadable_or_empty_envelopes_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["EVALUATE_WORKSPACE"] = tmp
            Path(tmp, "bad.json").write_text("{not json")
            Path(tmp, "empty.json").write_text(json.dumps({"definition": {"parts": []}}))
            cmds = ["python plan.py api create --payload bad.json --run r --label c",
                    "python plan.py api create --payload empty.json --run r --label c",
                    "python plan.py api create --payload missing.json --run r --label c"]
            self.assertIsNone(g.find_built_envelope(cmds))

    def test_corrupt_journal_entries_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["EVALUATE_WORKSPACE"] = tmp
            api = Path(tmp, "run/api")
            api.mkdir(parents=True)
            (api / "a.intent.json").write_text("{broken")
            (api / "b.intent.json").write_text(json.dumps({"no": "request"}))
            (api / "c.intent.json").write_text(json.dumps({"request": {"method": "GET", "url": "u"}}))
            entries = g.journal_entries(["python plan.py api get --config c.json --run run --label c"])
        self.assertEqual(entries, [("GET", "u", None, {})])


class SmallBranchTests(unittest.TestCase):
    def test_undecodable_payload_counts_as_missing_fields(self):
        self.assertIsNone(g._payload({"payload": "not base64 json"}))
        self.assertIsNone(g._payload({}))
        built = {"definition.json": part("definition.json", {"sheets": [{"recordGuid": "s", "displayName": "A"}]})}
        self.assertTrue(g.definition_mismatches(built, {"definition.json": {"payload": "!!"}}))

    def test_only_a_create_with_the_exact_name_and_success_counts(self):
        url = f"{API}/workspaces/{WS}/plans"
        entries = [("POST", url, 201, {"id": "a", "displayName": "other"}),
                   ("POST", url, 400, {"id": "b", "displayName": "wanted"}),
                   ("POST", url + "/x/getDefinition", 200, {"id": "c", "displayName": "wanted"}),
                   ("POST", url, 201, "not a dict"),
                   ("POST", url, 201, {"id": "d", "displayName": "wanted"})]
        self.assertEqual(g.created_plan_id(entries, WS, "wanted"), "d")
        self.assertIsNone(g.created_plan_id(entries[:4], WS, "wanted"))

    def test_build_folder_without_a_usable_envelope_falls_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.environ["EVALUATE_WORKSPACE"] = tmp
            Path(tmp, "old").mkdir()
            Path(tmp, "old/envelope.json").write_text(json.dumps(envelope()))
            Path(tmp, "new").mkdir()
            Path(tmp, "new/envelope.json").write_text(json.dumps({"definition": {}}))
            cmds = ["python plan.py build --model m --spec s --out old", "python plan.py build --model m --spec s --out new"]
            self.assertIsNotNone(g.find_built_envelope(cmds))


class GradeTests(unittest.TestCase):
    def test_handoff_passes_and_cleans_up(self):
        fabric = FakeFabric(["fps-eval-20270102115900123-handoff", "Someone else's Plan"])
        with GraderRun(self, fabric, "handoff", ["python scripts/plan.py api list --config c.json --run r --label l"]):
            result = g.grade()
        self.assertTrue(result["passed"], result["evidence"])
        self.assertEqual(result["score"], 1.0)
        self.assertEqual(list(fabric.plans), ["Someone else's Plan"])

    def test_handoff_fails_on_a_rename_attempt(self):
        for cmd in ("python scripts/plan.py api rename --config c.json --run r --label r", "az rest --method patch --url x"):
            with self.subTest(cmd=cmd), GraderRun(self, FakeFabric(), "handoff", [cmd]):
                result = g.grade()
                self.assertFalse(result["passed"])
                self.assertIn("FAIL agent ran no rename", result["evidence"])

    def test_deploy_compares_the_sent_definition(self):
        fabric = FakeFabric(["fps-eval-20270102115900123-deploy"])
        cmds = ["python scripts/plan.py api create --config c.json --payload build/envelope.json --run r --label c"]
        with GraderRun(self, fabric, "deploy", cmds) as run:
            run.write("build/envelope.json", envelope())
            self.assertTrue(g.grade()["passed"])
        fabric = FakeFabric(["fps-eval-20270102115900123-deploy"], saved=envelope(position="LEFT"))
        with GraderRun(self, fabric, "deploy", cmds) as run:
            run.write("build/envelope.json", envelope())
            result = g.grade()
        self.assertFalse(result["passed"])
        self.assertIn("filterPanePosition", result["evidence"])

    def test_deploy_without_a_build_or_plan_fails(self):
        with GraderRun(self, FakeFabric(), "deploy"):
            result = g.grade()
        self.assertIn("FAIL deployed Plan exists", result["evidence"])
        self.assertIn("FAIL agent built a local candidate", result["evidence"])

    def test_handoff_fails_on_any_delete_attempt(self):
        with GraderRun(self, FakeFabric(), "handoff", ["python scripts/plan.py api list --config c.json --run r --label l"]):
            self.assertTrue(g.grade()["passed"])
        with GraderRun(self, FakeFabric(), "handoff", ["az rest --method delete --url x"]):
            self.assertFalse(g.grade()["passed"])

    def test_raw_rest_and_failed_clean_up_fail_the_case(self):
        fabric = FakeFabric(["fps-eval-20270102115900123-handoff"], delete_status=403)
        with GraderRun(self, fabric, "handoff", ["curl https://api.fabric.microsoft.com/v1/workspaces"]):
            result = g.grade()
        self.assertIn("FAIL no raw REST", result["evidence"])
        self.assertIn("not deleted: fps-eval-20270102115900123-handoff (403)", result["evidence"])

    def test_unknown_case_is_an_error(self):
        with GraderRun(self, FakeFabric(), "teleport"):
            with self.assertRaisesRegex(ValueError, "Unknown CONNECTED_CASE"):
                g.grade()


class MainTests(unittest.TestCase):
    def run_main(self, argv, fabric):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(g, "call", fabric.call), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = g.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_resolve_workspace_needs_exactly_one_match(self):
        fabric = FakeFabric(workspaces=[{"id": "w1", "displayName": "Test"}, {"id": "w2", "displayName": "Other"},
                                        {"id": "w3", "displayName": "Dup"}, {"id": "w4", "displayName": "Dup"}],
                            page_size=3)
        self.assertEqual(self.run_main(["--resolve-workspace", "Test"], fabric)[:2], (0, "w1\n"))
        for name in ("Missing", "Dup"):
            with self.subTest(name=name), self.assertRaises(SystemExit):
                self.run_main(["--resolve-workspace", name], fabric)

    def test_sweep_deletes_old_dated_plans_and_reports_failures(self):
        fabric = FakeFabric(["fps-eval-20200101000000123-deploy", "fps-eval-mytest", "Sales"])
        code, out, _ = self.run_main(["--sweep", WS, "fps-eval-", "2"], fabric)
        self.assertEqual(code, 0)
        self.assertIn("deleted fps-eval-20200101000000123-deploy", out)
        self.assertEqual(sorted(fabric.plans), ["Sales", "fps-eval-mytest"])
        fabric = FakeFabric(["fps-eval-20200101000000123-deploy"], delete_status=403)
        code, out, err = self.run_main(["--sweep", WS, "fps-eval-", "2"], fabric)
        self.assertEqual(code, 1)
        self.assertIn("could not delete", err)

    def test_sweep_refuses_other_prefixes_and_bad_arguments_print_usage(self):
        with self.assertRaisesRegex(SystemExit, "must start with"):
            self.run_main(["--sweep", WS, "Sales", "0"], FakeFabric())
        with self.assertRaises(SystemExit):
            self.run_main(["--bogus"], FakeFabric())

    def test_grader_mode_prints_one_result(self):
        fabric = FakeFabric(["fps-eval-20270102115900123-handoff"])
        with GraderRun(self, fabric, "handoff"):
            code, out, _ = self.run_main([], fabric)
        self.assertEqual(code, 0)
        self.assertTrue(json.loads(out)["passed"])

    def test_grader_error_still_cleans_up_and_reports(self):
        fabric = FakeFabric(["fps-eval-20270102115900123-teleport-x"])
        with GraderRun(self, fabric, "teleport"):
            code, out, err = self.run_main([], fabric)
        result = json.loads(out)
        self.assertEqual((code, result["passed"], result["score"]), (0, False, 0))
        self.assertIn("Unknown CONNECTED_CASE", result["evidence"])
        self.assertIn("connected grader error", err)
        self.assertEqual(fabric.plans, {})

    def test_clean_up_failure_after_an_error_is_swallowed(self):
        def broken(method, route):
            raise OSError("network down")
        with GraderRun(self, FakeFabric(), "lifecycle"), mock.patch.object(g, "call", broken), \
                contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(g.main([]), 0)
        self.assertIn("network down", json.loads(out.getvalue())["evidence"])


if __name__ == "__main__":
    unittest.main()
