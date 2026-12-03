"""Plan item operations through the journaled public client; no sockets."""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from runtime.codec import save
from runtime.transport import Client, plan_operation, reject_duplicate_plan_name, validate_destination, model_reference_guard

BASE = 'https://api.fabric.microsoft.com/v1'
PLANS = BASE + '/workspaces/w/plans'


def ok(body=None, status=200):
    return {'status': status, 'headers': {}, 'body': body}


NOT_FOUND = {'status': 404, 'headers': {}, 'body': {'errorCode': 'ItemNotFound'}}


class PlanItemTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.environ['TEST_TOKEN'] = 'mock-secret'
        self.calls = []

    def client(self, responses):
        def adapter(method, url, headers, body):
            self.calls.append((method, url, json.loads(body) if body else None))
            return responses.pop(0)
        return Client(BASE, 'TEST_TOKEN', journal=self.tmp.name, adapter=adapter, sleep=lambda t: None)

    def test_list_follows_every_page(self):
        c = self.client([ok({'value': [{'id': 'a'}], 'continuationUri': PLANS + '?continuationToken=t'}),
                         ok({'value': [{'id': 'b'}]})])
        result = plan_operation(c, 'w', 'list')
        self.assertEqual(result['body']['value'], [{'id': 'a'}, {'id': 'b'}])
        self.assertEqual([(m, u) for m, u, _ in self.calls], [('GET', PLANS), ('GET', PLANS + '?continuationToken=t')])

    def test_get_reads_plan_metadata(self):
        c = self.client([ok({'id': 'p', 'displayName': 'Budget'})])
        self.assertEqual(plan_operation(c, 'w', 'get', 'p')['body']['displayName'], 'Budget')
        self.assertEqual(self.calls, [('GET', PLANS + '/p', None)])
        with self.assertRaises(ValueError):
            plan_operation(c, 'w', 'get')

    def test_duplicate_plan_name_is_rejected_before_create(self):
        c = self.client([ok({'value': [
            {'id': 'p1', 'displayName': 'Budget'},
            {'id': 'p2', 'displayName': 'Budget 2027'},
        ]})])
        with self.assertRaisesRegex(ValueError, 'p1.*use that Plan or choose a new name'):
            reject_duplicate_plan_name(c, 'w', 'Budget')

    def test_destination_preflight_reports_missing_required_ids(self):
        with self.assertRaisesRegex(ValueError, 'workspaceId'):
            validate_destination({'apiBase': BASE, 'tokenEnvironment': 'TEST_TOKEN'}, 'list')
        with self.assertRaisesRegex(ValueError, 'planId'):
            validate_destination({
                'apiBase': BASE, 'tokenEnvironment': 'TEST_TOKEN', 'workspaceId': 'w'
            }, 'export')

    def test_model_reference_guard_catches_wrong_model(self):
        raw = {'definition.json': {
            'semanticModelReference': {
                'semanticModelId': 'model-a',
                'semanticModelWorkspaceId': 'w-a',
                'semanticModelName': 'Model A',
            }
        }}
        with self.assertRaisesRegex(ValueError, 'Semantic model mismatch'):
            model_reference_guard(raw, {'modelReference': {
                'semanticModelId': 'model-b',
                'semanticModelWorkspaceId': 'w-b',
                'semanticModelName': 'Model B',
            }})

class PlanItemCommandTests(unittest.TestCase):
    def run_api(self, action, config):
        import plan
        with tempfile.TemporaryDirectory() as directory:
            destination = Path(directory) / 'destination.json'
            save(destination, {'apiBase': BASE, 'tokenEnvironment': 'TEST_TOKEN', 'workspaceId': 'w', **config})
            argv = ['scripts/plan.py', 'api', action, '--config', str(destination), '--run', str(Path(directory) / 'run'),
                    '--label', action]
            with patch.object(sys, 'argv', argv), patch('runtime.transport.Client'), \
                    patch('runtime.transport.plan_operation', return_value={'status': 200, 'body': {}}) as operation, \
                    redirect_stdout(io.StringIO()):
                plan.main()
            return operation.call_args

    def test_reads_need_no_mutation_authorization(self):
        for action in ('list', 'get'):
            with self.subTest(action=action):
                self.assertEqual(self.run_api(action, {'planId': 'p'}).args[2], action)

    def test_blank_create_rename_and_delete_are_not_cli_actions(self):
        for action in ('create-blank', 'rename', 'delete'):
            with self.subTest(action=action), self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                self.run_api(action, {'planId': 'p', 'name': 'Budget', 'authorizedMutation': True})


if __name__ == '__main__':
    unittest.main()
