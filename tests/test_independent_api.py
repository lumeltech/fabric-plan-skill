"""Independent API regressions: mocks only, portable paths, synthetic data."""
import copy
import json
import os
from pathlib import Path
import runpy
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from runtime.codec import load, loads, pack, unpack
from runtime.identity import Registry
from runtime.layout import audit
from runtime.pivots import compile_pivots
from runtime.public_alignment import audit_geometry
from runtime.transport import Client
from runtime.workflow import preflight, provision, publish_application, SUPPORTED
from runtime.planning_presentation import build_application

TOKEN_ENV = 'FABRIC_PLAN_INDEPENDENT_TEST_TOKEN'

def decode_roles(payload,node):
    result=subprocess.run([node,str(ROOT/'scripts/tools/decode-lzutf8.cjs')],input=payload,
                          text=True,encoding='utf-8',capture_output=True,timeout=30,check=True)
    return loads(result.stdout)


def rectangle(x=20, y=20, width=200, height=100):
    return {'position': {'x': x, 'y': y}, 'dimension': {'width': width, 'height': height}}


def native_page():
    state = {'pivot': {'configs': [{'id': '301', 'name': 'Summary', 'hidden': False}], 'active_id': None},
             'pivotExplorer': {'activePivot': None}, 'manage_measures': [{'id': '401'}]}
    props = {**rectangle(), 'visualState': state, 'pivotAssignments': []}
    return {'statusCode': 200, 'payload': {'etag': 'page-1',
        'properties': {'properties': {'canvasStyle': {'dimension': {
            'width': 600, 'height': 500, 'elementScalingUnit': 'pixel'}},
            'pageFilter': 'preserve', 'reactiveVisualProperties': []}},
        'visuals': [{'id': '101', 'visualType': 80,
                     'properties': {'etag': 'visual-1', 'properties': props}}]}}


class WorkflowServer:
    def __init__(self, mutate_policy=False, create_lro=False, update_lro=False, lose_update=False,
                 drop_home=False, fail_read=False):
        self.raw = {'definition.json': {'sheets': [], 'serverUnknownInitialization': {'retainMe': True}},
                    'planProperties.json': {'properties': {'serverUnknownDefault': 'retain-me'}}}
        self.creates = self.updates = self.reads = 0
        self.mutate_policy, self.create_lro = mutate_policy, create_lro
        self.update_lro, self.lose_update = update_lro, lose_update
        self.drop_home, self.fail_read = drop_home, fail_read
        self.expired_create = self.expired_update = False

    def public(self, method, url, headers, body):
        if headers.get('x-ms-fabric-skill') != 'fabric-plan-skill':
            raise AssertionError('Missing x-ms-fabric-skill telemetry header')
        if method == 'POST' and url.endswith('/plans'):
            self.creates += 1
            self.raw=unpack(loads(body.decode('utf-8')))
            if self.create_lro:
                return self.pending('create')
            payload = {'id': 'synthetic-plan'}
        elif '/operations/create' in url:
            if self.expired_create:
                return {'status': 410, 'headers': {}, 'body': {'error': 'Expired operation'}}
            payload = {'id': 'synthetic-plan'} if url.endswith('/result') else {'status': 'Succeeded'}
        elif '/operations/update' in url:
            if self.expired_update:
                return {'status': 410, 'headers': {}, 'body': {'error': 'Expired operation'}}
            payload = {} if url.endswith('/result') else {'status': 'Succeeded'}
        elif url.endswith('/getDefinition'):
            self.reads += 1
            if self.fail_read:
                raise OSError('Simulated saved-definition read failure')
            raw = self.raw
            if self.drop_home:
                raw = copy.deepcopy(raw)
                raw['planProperties.json']['properties'].pop('almHomeLayout', None)
            payload = pack(raw)
        elif url.endswith('/updateDefinition'):
            self.updates += 1
            self.raw = unpack({'definition': loads(body.decode('utf-8'))['definition']})
            if self.mutate_policy:
                path = next(p for p in self.raw if p.endswith('/dataInput.json'))
                record = next(c for c in self.raw[path]['columns'] if 'DataInput' in c['columnMeta']['measure_type'])
                record['columnMeta']['measure_type']['DataInput']['allow_input'] = 'Edit'
            if self.lose_update:
                self.lose_update = False
                raise OSError('Simulated response loss after update applied')
            if self.update_lro:
                return self.pending('update')
            payload = {}
        else:
            raise AssertionError('Unexpected mocked route: ' + url)
        return {'status': 201 if url.endswith('/plans') else 200, 'headers': {}, 'body': payload}

    @staticmethod
    def pending(operation):
        return {'status': 202, 'headers': {
            'location': 'https://api.fabric.microsoft.com/v1/operations/' + operation, 'retry-after': '0'}, 'body': {}}

class IndependentApiTests(unittest.TestCase):
    def test_model_cli_discovers_tmdl_twice_without_recipe_or_native_flag(self):
        import base64
        from contextlib import redirect_stdout
        from io import StringIO

        api = 'https://api.fabric.microsoft.com/v1'
        config = self.directory / 'destination.json'
        config.write_text(json.dumps({'apiBase': api, 'tokenEnvironment': TOKEN_ENV,
            'modelReference': {'semanticModelWorkspaceId': 'workspace', 'semanticModelId': 'model'}}))
        run = self.directory / 'discovery'
        model_route = api + '/workspaces/workspace/semanticModels/model'
        definition = model_route + '/getDefinition?format=TMDL'
        operations = []
        tmdl = "table 'Sales Data'\n\tcolumn Country\n\t\tdataType: string\n\tmeasure 'Gross Revenue' = 1\n\t\tformatString: #,0\n"
        envelope = {'definition': {'parts': [{'path': 'definition/tables/Sales Data.tmdl',
            'payloadType': 'InlineBase64', 'payload': base64.b64encode(tmdl.encode()).decode()}]}}

        def respond(client, method, url, headers, body):
            status, metadata = 200, {}
            if (method, url) == ('GET', model_route):
                payload = {'displayName': 'Sales model'}
            elif (method, url) == ('POST', definition):
                operations.append(api + '/operations/' + str(len(operations) + 1))
                status, metadata, payload = 202, {'location': operations[-1], 'retry-after': '0'}, {}
            elif method == 'GET' and url in operations:
                payload = {'status': 'Succeeded'}
            elif method == 'GET' and url == operations[-1] + '/result':
                payload = envelope
            else:
                self.fail(f'Unexpected discovery request: {method} {url}')
            return {'status': status, 'headers': metadata, 'body': payload}

        argv = ['scripts/plan.py', 'usecase', 'model', '--config', str(config), '--run', str(run)]
        with patch.object(sys, 'argv', argv), patch.object(Client, '_http', respond), redirect_stdout(StringIO()):
            for _ in range(2):
                runpy.run_path(str(ROOT / 'scripts/plan.py'), run_name='__main__')
        self.assertEqual(len(operations), 2)
        model = load(run / 'current-model.json')
        self.assertEqual(model['reference']['semanticModelName'], 'Sales model')
        self.assertEqual([(f['id'], f['dataType']) for f in model['fields']],
                         [('Sales Data[Country]', 'String'), ('Sales Data[Gross Revenue]', 'Double')])
        self.assertEqual(load(run / 'model-definition.json'), envelope)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        (self.directory / 'temp').mkdir()
        env = patch.dict(os.environ, {TOKEN_ENV: 'synthetic-test-token',
            'TEMP': str(self.directory / 'temp'), 'TMP': str(self.directory / 'temp')})
        env.start()
        self.addCleanup(env.stop)
        self.network = patch.object(socket.socket, 'connect', side_effect=AssertionError('Network forbidden'))
        self.network.start()
        self.addCleanup(self.network.stop)

    def test_orphan_override_is_not_a_complete_inventory(self):
        page = native_page()
        page['payload']['properties']['properties']['reactiveVisualProperties'] = [
            {'visualId': '102', 'properties': rectangle()}]
        with self.assertRaisesRegex(ValueError, 'Orphan'):
            audit(page)


    def test_false_string_does_not_enable_cross_axis_capability(self):
        sheet = {'sheetId': 'sheet', 'rows': ['Employee'], 'columns': ['Month'],
            'dimensions': {'Employee': '501', 'Month': '502'}, 'measures': {'Hours': '503'}}
        with self.assertRaisesRegex(ValueError, 'Boolean'):
            compile_pivots([{'name': 'Swap', 'rows': ['Month'], 'columns': ['Employee']}], sheet, Registry(),
                capabilities={'PlanningCrossPivot': 'false', 'PlanningColumnPivot': 'false'})

    def test_compressed_roles_preserve_unicode_and_u64(self):
        node = os.environ.get('FABRIC_PLAN_NODE') or shutil.which('node')
        if not node:
            self.skipTest('Optional Node runtime unavailable for LZUTF8 test')
        text = '{"__everyone__":{"title":"R\u00e9sum\u00e9 \u2013 \u6d4b\u8bd5","runtimeId":18446744073709551615}}'
        program = "const fs=require('node:fs');const lz=require(process.argv[1]);process.stdout.write(lz.compress(fs.readFileSync(0,'utf8'),{outputEncoding:'Base64'}));"
        compressed = subprocess.run([node, '-e', program, str(ROOT / 'scripts/vendor/lzutf8/lzutf8.js')],
            input=text.encode('utf-8'), capture_output=True, check=True, timeout=30).stdout.decode('ascii')
        self.assertEqual(decode_roles(compressed, node), json.loads(text))

class WorkflowRegressionTests(unittest.TestCase):
    setUp = IndependentApiTests.setUp

    def inputs(self, home=None):
        model = load(ROOT / 'assets/fixtures/model.json')
        spec = {'profile': 'application-baseline', 'name': 'Synthetic Capacity', 'requiredCapabilities': [
            'planning.numeric', 'planning.native-measure', 'planning.conditional-edit-policy'],
            'sheets': [{'name': 'Capacity', 'rows': ['Employee[Employee]'], 'columns': ['Period[Month]'],
                'measures': [
                    {'key': 'allowed', 'kind': 'Native', 'source': 'Metrics[CanEdit]', 'label': 'CanEdit'},
                    {'key': 'hours', 'kind': 'DataInput', 'label': 'Available Hours',
                     'min_value': {'Static': 0}, 'allow_input': {'BasedOnFormula': '${allowed} > 0'}}]}]}
        if home:
            spec['home'] = home
        config = {'apiBase': 'https://api.fabric.microsoft.com/v1',
            'workspaceId': 'workspace', 'name': spec['name'], 'tokenEnvironment': TOKEN_ENV, 'authorizedMutation': True}
        return config, model, spec

    def run_workflow(self, server, directory, home=None):
        config, model, spec = self.inputs(home)
        def client(base, env, allowed=None, journal=None):
            return Client(base, env, allowed, journal, server.public, sleep=lambda seconds: None)
        with patch('runtime.workflow.Client', client):
            return provision(config, model, spec, directory)

    def run_without_profile(self, server, directory):
        config, model, spec = self.inputs()
        del spec['profile']
        def client(base, env, allowed=None, journal=None):
            return Client(base, env, allowed, journal, server.public, sleep=lambda seconds: None)
        with patch('runtime.workflow.Client', client):
            return provision(config, model, spec, directory)

    def test_provision_without_the_profile_creates_only_what_was_declared(self):
        server = WorkflowServer()
        result = self.run_without_profile(server, self.directory / 'declared')
        flags = {s['sheetType']: s['isHidden'] for s in server.raw['definition.json']['sheets']}
        self.assertEqual(flags, {'PLANNING': False})
        self.assertNotIn('homeLayout', server.raw['planProperties.json']['properties'])
        self.assertNotIn('almHomeLayout', server.raw['planProperties.json']['properties'])
        self.assertEqual((server.creates, server.updates, server.reads), (1, 0, 1))
        # Nothing in the receipt claims the baseline: only the import contract was checked.
        self.assertEqual(result['mandatoryDefaults']['mandatoryDefaults'], 'not-requested')
        self.assertEqual(result['mandatoryDefaults']['importContract']['status'], 'passed')
        self.assertEqual(result['dashboards'], [])
        self.assertEqual((result['home']['content'], result['home']['persistence'], result['home']['show']),
                         ('not-authored', 'not-authored', None))
        # The saved definition is still read back and compared with what was authored.
        self.assertEqual(result['savedDefinition']['status'], 'passed-authored-definition')
        self.assertEqual(result['phaseErrors'], [])
        self.assertTrue(result['originalScopeComplete'])

    def test_an_unreadable_saved_definition_without_a_home_is_a_definition_readback_error(self):
        server = WorkflowServer(fail_read=True)
        result = self.run_without_profile(server, self.directory / 'declared-read-fails')
        self.assertEqual(result['home']['persistence'], 'read-failed')
        self.assertEqual([(error['phase'], error['status']) for error in result['phaseErrors']],
                         [('definition-readback', 'unverified')])
        self.assertEqual(result['savedDefinition']['status'], 'not-checked')
        self.assertFalse(result['originalScopeComplete'])
        self.assertEqual((result['planId'], server.creates), ('synthetic-plan', 1))

    def test_the_baseline_still_needs_every_dashboard_delivered(self):
        config, model, spec = self.inputs()
        authored = build_application(model, spec)
        authored['dashboardIdentities'] = []
        with self.assertRaisesRegex(ValueError, 'every Intelligence dashboard'):
            publish_application(config, authored, self.directory / 'baseline-no-dashboards')

    def test_publish_refuses_empty_infobridge_before_any_request(self):
        from runtime.bridge import portable
        config, model, spec = self.inputs()
        authored = build_application(model, spec)
        for graph in (portable([], []), {'sources': []}, None):
            authored['raw']['connectedPlanning/infobridge.json'] = graph
            with self.subTest(graph=graph), patch('runtime.workflow.Client') as client, \
                    self.assertRaisesRegex(ValueError, 'PUBLIC_SCHEMA_VALIDATION'):
                publish_application(config, authored, self.directory / 'invalid-bridge')
            client.assert_not_called()

    def test_publish_requires_literal_write_authorization(self):
        config, model, spec = self.inputs()
        authored = build_application(model, spec)
        for authorization in (False, None, 'true', 1):
            with self.subTest(authorization=authorization), patch('runtime.workflow.Client') as client, \
                    self.assertRaisesRegex(ValueError, 'Current user authorization required'):
                publish_application(dict(config, authorizedMutation=authorization),
                                    authored, self.directory / 'unauthorized')
            client.assert_not_called()

    def test_publish_rejects_missing_dashboard_evidence_before_requests(self):
        config, model, spec = self.inputs()
        authored = build_application(model, spec)
        authored['dashboardIdentities'] = []
        with patch('runtime.workflow.Client') as client, \
                self.assertRaisesRegex(ValueError, 'every Intelligence dashboard'):
            publish_application(config, authored, self.directory / 'no-dashboard')
        client.assert_not_called()

    def test_publish_resume_rejects_destination_and_authored_content_drift(self):
        from runtime.codec import save
        config, model, spec = self.inputs()
        authored = build_application(model, spec)
        directory = self.directory / 'publish-resume'
        directory.mkdir()
        save(directory / 'created-plan.json', {'status': 201, 'body': {'id': 'synthetic-plan'}})
        save(directory / 'saved-definition.json', authored['raw'])
        with patch('runtime.workflow.Client'), \
                patch('runtime.workflow.home_readback', return_value=('present-in-saved-read', None)), \
                patch('runtime.workflow.plan_operation') as create:
            self.assertEqual(publish_application(config, authored, directory)['planId'], 'synthetic-plan')
            for changed_config, changed_app in (
                    (dict(config, workspaceId='another-workspace'), authored),
                    (config, dict(authored, homeSpec=dict(authored['homeSpec'], order=2)))):
                with self.subTest(config=changed_config), \
                        self.assertRaisesRegex(ValueError, 'Resume with the same destination'):
                    publish_application(changed_config, changed_app, directory)
            create.assert_not_called()

    def test_publish_missing_receipt_id_does_not_retry_create(self):
        config, model, spec = self.inputs()
        authored = build_application(model, spec)
        directory = self.directory / 'missing-id'
        with patch('runtime.workflow.Client'), \
                patch('runtime.workflow.plan_operation', return_value={'status': 201, 'body': {}}) as create:
            for _ in range(2):
                with self.assertRaisesRegex(ValueError, 'Create receipt has no Plan ID'):
                    publish_application(config, authored, directory)
            self.assertEqual(create.call_count, 1)

    def test_attribute_capability_survives_scope_preflight_and_provision(self):
        from runtime.attribute_formulas import attribute_ref
        from runtime.scope import prepare_scope
        config, model, spec = self.inputs()
        model['fields'].append({'id': 'Employee[Department]', 'tableName': 'Employee',
                                'columnName': 'Department', 'columnType': 'Column', 'dataType': 'String'})
        attribute = {'id': '00000000-0000-4000-8000-000000000001',
                     'owner': 'Employee[Employee]', 'field': 'Employee[Department]'}
        spec['requiredCapabilities'].append('planning.attributes')
        spec['sheets'][0]['attributes'] = [attribute]
        spec['sheets'][0]['measures'].append({'key': 'department', 'kind': 'Formula',
            'label': 'Department flag', 'formula': f'IF({attribute_ref(attribute["id"])} == "Core", 1, 0)'})
        scoped = prepare_scope(spec, SUPPORTED, model)
        self.assertTrue(scoped['completeOriginalScope'])
        self.assertEqual(scoped['spec']['sheets'][0]['attributes'], [attribute])
        preflight(scoped['spec'])
        server = WorkflowServer()
        def client(base, env, allowed=None, journal=None):
            return Client(base, env, allowed, journal, server.public, sleep=lambda seconds: None)
        with patch('runtime.workflow.Client', client):
            result = provision(config, model, spec, self.directory / 'attributes')
        self.assertTrue(result['originalScopeComplete'])
        properties = next(value['properties'] for path, value in server.raw.items()
                          if path.endswith('/properties.json') and 'attributeColumns' in value.get('properties', {}))
        self.assertEqual(properties['attributeColumns']['items'][0]['id'], attribute['id'])
        self.assertEqual(properties['attributeColumns'], properties['visualState']['attributes'])
        empty = copy.deepcopy(spec)
        empty['sheets'][0].pop('attributes')
        empty['sheets'][0]['measures'].pop()
        self.assertFalse(prepare_scope(empty, SUPPORTED, model)['completeOriginalScope'])

    def test_a_destination_without_a_plan_name_is_refused_before_any_request(self):
        config, model, spec = self.inputs()
        for name in (None, '', '   ', 7):
            broken = dict(config)
            if name is None:
                broken.pop('name')
            else:
                broken['name'] = name
            with self.subTest(name=name), patch('runtime.workflow.Client') as client, \
                    self.assertRaisesRegex(ValueError, 'destination file needs a non-empty "name"'):
                provision(broken, model, spec, self.directory / 'no-name')
            client.assert_not_called()

    def test_public_create_contains_visibility_and_complete_grid(self):
        server = WorkflowServer()
        self.run_workflow(server, self.directory / 'create')
        flags = {s['sheetType']:s['isHidden'] for s in server.raw['definition.json']['sheets']}
        self.assertEqual(flags, {'PLANNING':True, 'REPORTING':False})
        self.assertTrue(server.raw['planProperties.json']['properties']['homeLayout']['show'])
        records = next(v['columns'] for k,v in server.raw.items() if k.endswith('/dataInput.json'))
        rule = next(c['columnMeta']['measure_type']['DataInput'] for c in records
                    if 'DataInput' in c['columnMeta']['measure_type'])
        self.assertIsInstance(rule['allow_input'], dict)
        self.assertEqual((server.creates, server.updates), (1, 0))

    def test_completed_create_resume_does_not_recreate_or_publish(self):
        server = WorkflowServer(create_lro=True)
        directory = self.directory / 'create-expiry'
        self.run_workflow(server, directory)
        server.expired_create = True
        self.run_workflow(server, directory)
        self.assertEqual((server.creates, server.updates), (1, 0))

    def test_legacy_blank_create_markers_refuse_resume_without_new_writes(self):
        for marker in ('public-api/create-blank.intent.json', 'initial-update.json'):
            server = WorkflowServer()
            directory = self.directory / ('legacy-' + marker.replace('/', '-'))
            self.run_workflow(server, directory)
            (directory / marker).parent.mkdir(parents=True, exist_ok=True)
            (directory / marker).write_text('{}', encoding='utf-8')
            with self.subTest(marker=marker), \
                    self.assertRaisesRegex(ValueError, 'began with a blank-create deployment'):
                self.run_workflow(server, directory)
            self.assertEqual((server.creates, server.updates), (1, 0))

    def test_public_create_publishes_everyone_home_content(self):
        from runtime.home_fit import published_home
        server = WorkflowServer()
        result = self.run_workflow(server, self.directory / 'public-only')
        self.assertEqual(result['home']['visibility'], 'public-create')
        self.assertEqual(result['home']['content'], 'passed-in-definition')
        self.assertEqual(result['home']['persistence'], 'present-in-saved-read')
        self.assertEqual(server.reads, 1)
        self.assertEqual(result['savedDefinition']['status'], 'passed-authored-definition')
        saved = load(self.directory / 'public-only' / result['savedDefinition']['definition'])
        verification = load(self.directory / 'public-only' / result['savedDefinition']['verification'])
        self.assertEqual(saved, server.raw)
        self.assertEqual(verification['geometry']['status'], 'passed')
        self.assertEqual(verification['authoredFields']['status'], 'passed-authored-fields')
        self.assertEqual(result['phaseErrors'], [])
        self.assertTrue(result['originalScopeComplete'])
        self.assertEqual(result['dashboards'][0]['geometrySource'], 'public-create')
        self.assertEqual(result['dashboardIntent'], 'dashboard-intent.json')
        roles = server.raw['planProperties.json']['properties']['almHomeLayout']['roles']
        self.assertEqual([role['roleId'] for role in roles], ['__everyone__'])
        self.assertEqual(published_home(server.raw), roles[0]['layoutData'])
        intent = load(self.directory / 'public-only' / 'dashboard-intent.json')
        self.assertEqual(audit_geometry(server.raw, intent)['status'], 'passed')

    def test_saved_schema_additions_are_separate_and_authored_drift_still_fails(self):
        for drift in (False, True):
            server = WorkflowServer()
            public = server.public
            def export(method, url, headers, body):
                response = public(method, url, headers, body)
                if url.endswith('/getDefinition'):
                    raw = unpack(response['body'])
                    raw['connectedPlanning/infobridge.json'] = {
                        '$schema': 'https://developer.microsoft.com/json-schemas/fabric/item/plan/definition/ConnectedPlanning/Infobridge/1.0.0/schema.json',
                        'linkedQueries': [], 'queryGroups': [], 'sources': []}
                    raw['.platform'] = {
                        '$schema': 'https://developer.microsoft.com/json-schemas/fabric/gitIntegration/platformProperties/2.0.0/schema.json',
                        'metadata': {'type': 'Plan', 'displayName': 'Synthetic'},
                        'config': {'version': '2.0', 'logicalId': '00000000-0000-0000-0000-000000000000'}}
                    if drift:
                        path = next(p for p in raw if p.endswith('/dataInput.json'))
                        raw[path]['columns'][0]['name'] = 'Unexpected rename'
                    response['body'] = pack(raw)
                return response
            server.public = export
            with self.subTest(drift=drift):
                directory = self.directory / ('saved-drift' if drift else 'saved-additions')
                result = self.run_workflow(server, directory)
                report = load(directory / result['savedDefinition']['verification'])
                self.assertEqual(result['originalScopeComplete'], not drift)
                self.assertEqual(report['status'], 'failed' if drift else 'passed-authored-definition')
                additions = {row['path']: row['status'] for row in report['serviceAddedParts']}
                self.assertEqual(additions['connectedPlanning/infobridge.json'], 'schema-conflict')
                self.assertEqual(additions['.platform'], 'schema-gap')
                self.assertEqual((server.reads, server.creates, server.updates), (1, 1, 0))
                if drift:
                    self.assertEqual(result['phaseErrors'][0]['phase'], 'definition-readback')

    def test_role_specific_home_stays_local_and_is_reported(self):
        from runtime.home_fit import published_home
        server = WorkflowServer()
        result = self.run_workflow(server, self.directory / 'role-home', {
            'blocks': [{'key': 'intro', 'type': 'text', 'title': 'Region', 'description': 'Start here.'},
                       {'key': 'cards', 'type': 'preview-cards'}],
            'rows': [{'blocks': ['intro']}, {'blocks': ['cards']}], 'roleId': 'finance-team', 'order': 2})
        self.assertEqual(result['home']['roleId'], 'finance-team')
        self.assertEqual(result['home']['content'], 'constructed-locally-not-published')
        self.assertEqual(result['home']['persistence'], 'not-applicable')
        self.assertEqual(server.reads, 0)
        self.assertEqual([error['phase'] for error in result['phaseErrors']], ['home-role-content'])
        self.assertFalse(result['originalScopeComplete'])
        self.assertIsNone(published_home(server.raw))
        self.assertTrue(server.raw['planProperties.json']['properties']['homeLayout']['show'])

    def test_a_saved_plan_that_dropped_the_home_layout_is_reported(self):
        server = WorkflowServer(drop_home=True)
        directory = self.directory / 'home-lost'
        result = self.run_workflow(server, directory)
        self.assertEqual(result['home']['persistence'], 'not-in-saved-read')
        self.assertEqual([error['phase'] for error in result['phaseErrors']], ['home-readback'])
        self.assertEqual(result['phaseErrors'][0]['status'], 'failed')
        self.assertIn('does not carry the authored', result['phaseErrors'][0]['error'])
        self.assertIn('without creating a second Plan', result['phaseErrors'][0]['error'])
        self.assertFalse(result['originalScopeComplete'])
        self.assertEqual(result['planId'], 'synthetic-plan')
        # The read is evidence, never a licence to write again, and a retry re-reads the target.
        retried = self.run_workflow(server, directory)
        self.assertEqual((server.creates, server.updates), (1, 0))
        self.assertEqual(retried['home']['persistence'], 'not-in-saved-read')
        self.assertEqual(server.reads, 2)

    def test_an_unreadable_saved_definition_is_recorded_as_a_phase_error(self):
        server = WorkflowServer(fail_read=True)
        result = self.run_workflow(server, self.directory / 'home-read-fails')
        self.assertEqual(result['home']['persistence'], 'read-failed')
        self.assertEqual([error['phase'] for error in result['phaseErrors']], ['home-readback'])
        self.assertEqual(result['phaseErrors'][0]['status'], 'unverified')
        self.assertIn('read the saved definition', result['phaseErrors'][0]['error'])
        self.assertFalse(result['originalScopeComplete'])
        self.assertEqual((server.creates, server.updates), (1, 0))
        self.assertEqual(result['planId'], 'synthetic-plan')

    def test_hidden_dashboard_is_rejected_before_create(self):
        from runtime.application_defaults import require_business_navigation
        raw = {'definition.json': {'sheets': [
            {'sheetType':'REPORTING','displayName':'Revenue','isHidden':True}]}}
        with self.assertRaisesRegex(ValueError,'public create'):
            require_business_navigation(raw)

    def test_invalid_home_controls_fail_preflight(self):
        for bad in ({'order': -1}, {'order': True}, {'show': 'false'}, {'roleId': ''}):
            with self.subTest(control=bad):
                _, _, spec = self.inputs()
                spec['requiredCapabilities'] += ['home.text', 'home.visibility']
                spec['home'] = {'blocks': [{'key': 'intro', 'type': 'text', 'title': 'Capacity'}],
                    'rows': [{'blocks': ['intro']}], **bad}
                with self.assertRaises(ValueError):
                    preflight(spec)


if __name__ == '__main__':
    unittest.main()
