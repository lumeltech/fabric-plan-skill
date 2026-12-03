import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts'))  # runtime/ importable under unittest and pytest
import decimal, json, os, tempfile, unittest
from copy import deepcopy
from unittest.mock import patch
from runtime.transport import Client, plan_operation
from runtime.public_alignment import audit_geometry, capture_geometry, check_placements, fresh_matrix_ids
from runtime.codec import load, save, pack, unpack, parts
from runtime.planning_presentation import build_application
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class PublicDashboardDelivery(unittest.TestCase):
    def linked_application(self):
        from runtime.forecast_review import from_sheet_assignment
        from runtime.chart_filters import reconcile_chart_filters
        built=build_application(load(ROOT/'assets/fixtures/model.json'),
                                {**load(ROOT/'assets/fixtures/finance-spec.json'),'profile':'application-baseline'})
        raw=built['raw'];identity=built['identities'][0]
        prefix=f"sheets/{identity['sheetId']}/visuals/{identity['visualId']}/"
        record=next(c for c in raw[prefix+'dataInput.json']['columns']
                    if 'DataInput' in c['columnMeta']['measure_type'])
        record={k:deepcopy(v) for k,v in record.items() if k!='visualId'}
        assignment=from_sheet_assignment(record,'1','Workforce',bucket='AC')
        assignment['visualId']=identity['visualId']
        dashboard=built['dashboardIdentities'][0]
        path=next(p for p in raw if p.startswith(f"sheets/{dashboard['sheetGuid']}/visuals/")
                  and p.endswith('/properties.json')
                  and raw[p]['properties'].get('visualType')==50)
        props=raw[path]['properties']
        props['pivotAssignments']=[a for a in props['pivotAssignments'] if a.get('dataRoleType')!='Measure']+[assignment]
        reconcile_chart_filters(props)
        return built,path

    def test_create_resolves_portable_sheet_sources_in_charts_and_filter_cards(self):
        built,path=self.linked_application()
        raw=built['raw']
        before=deepcopy(raw);sent=[]
        def adapter(method,url,headers,body):
            sent.append(json.loads(body))
            return {'status':201,'headers':{},'body':{'id':'p'}}
        with tempfile.TemporaryDirectory() as run,patch.dict(os.environ,{'SOURCE_TEST_TOKEN':'synthetic'}):
            client=Client('https://api.fabric.microsoft.com/v1','SOURCE_TEST_TOKEN',journal=run,adapter=adapter)
            plan_operation(client,'w','create',definition=pack(raw),name='Connected',label='create')
        actual=unpack(sent[0])[path]['properties']
        self.assertEqual(actual['pivotAssignments'][-1]['visualId'],'1')
        references=[a for r in actual['superFilterAssignments'] for a in r.get('pivotAssignments',[])
                    if a.get('sourceType')=='Visual']
        self.assertTrue(references)
        self.assertTrue(all(a['visualId']=='1' for a in references))
        sort_refs=[s for r in actual['superFilterAssignments'] for s in r.get('configuration',{}).get('sort',[])
                   if 'visualId' in s]
        self.assertTrue(sort_refs)
        self.assertTrue(all(s['visualId']=='1' for s in sort_refs))
        original=parts(pack(raw));outgoing=parts(sent[0])
        self.assertTrue(all(outgoing[p]==data for p,data in original.items() if not p.endswith('/properties.json')))
        self.assertEqual(actual['pivotAssignments'][-1]['sourceId'],raw[path]['properties']['pivotAssignments'][-1]['sourceId'])
        self.assertEqual(raw,before)

    def test_invalid_source_is_refused_before_credentials_journal_or_network(self):
        for field,value in (('visualId','00000000-0000-4000-8000-000000000001'),
                            ('visualId','999'),('visualId',{}),('sourceId','999')):
            built,path=self.linked_application()
            built['raw'][path]['properties']['pivotAssignments'][-1][field]=value
            with self.subTest(field=field,value=value),tempfile.TemporaryDirectory() as run:
                client=Client('https://api.fabric.microsoft.com/v1','UNSET_SOURCE_TEST_TOKEN',journal=run,
                              adapter=lambda *args:self.fail('Unexpected submission'))
                with patch.object(client,'_token',side_effect=AssertionError('Credentials requested')), \
                        self.assertRaisesRegex(ValueError,'CREATE_SOURCE_REFERENCE'):
                    plan_operation(client,'w','create',definition=pack(built['raw']),name='Connected',label='create')
                self.assertFalse(list(Path(run).glob('*.intent.json')))

    def test_updates_never_predict_existing_runtime_source_ids(self):
        built,path=self.linked_application()
        envelope=pack(built['raw']);sent=[]
        def adapter(method,url,headers,body):
            sent.append(json.loads(body))
            return {'status':200,'headers':{},'body':{}}
        with tempfile.TemporaryDirectory() as run,patch.dict(os.environ,{'SOURCE_TEST_TOKEN':'synthetic'}):
            client=Client('https://api.fabric.microsoft.com/v1','SOURCE_TEST_TOKEN',journal=run,adapter=adapter)
            client.request('POST','/workspaces/w/plans/p/updateDefinition',envelope,label='update')
        self.assertEqual(unpack(sent[0]),built['raw'])

    def test_create_readback_resolves_numeric_sources_but_rejects_wrong_owner(self):
        from runtime.authoring_flow import verify_authored
        from runtime.public_alignment import create_source_references,map_source_visuals
        built,path=self.linked_application()
        outgoing=unpack(create_source_references(pack(built['raw'])))
        identities=fresh_matrix_ids(built['raw']['definition.json']['sheets'])
        exported=map_source_visuals(outgoing,{v['visualId']:k for k,v in identities.items()})
        self.assertEqual(verify_authored(exported,outgoing,create_sources=True)['status'],'passed-authored-fields')
        with self.assertRaisesRegex(ValueError,'READBACK: value'):
            verify_authored(exported,outgoing)
        exported[path]['properties']['pivotAssignments'][-1]['visualId']=built['identities'][1]['visualId']
        with self.assertRaisesRegex(ValueError,'READBACK: value'):
            verify_authored(exported,outgoing,create_sources=True)

    def test_saved_verification_lists_source_cache_prerequisites_separately_from_static_acceptance(self):
        from runtime.authoring_flow import verify_saved_definition
        from runtime.definition_audit import audit_definition
        from runtime.public_alignment import create_source_references,map_source_visuals
        built,_=self.linked_application()
        outgoing=unpack(create_source_references(pack(built['raw'])))
        identities=fresh_matrix_ids(built['raw']['definition.json']['sheets'])
        exported=map_source_visuals(outgoing,{v['visualId']:k for k,v in identities.items()})
        before=deepcopy(exported)
        report=verify_saved_definition(exported,exported)
        self.assertEqual(report['status'],'passed-authored-definition')
        self.assertEqual(report['runtime'],'not-tested')
        readiness=report['sourceCacheReadiness']
        self.assertEqual(readiness['status'],'requires-native-verification')
        source,=readiness['sourceReports']
        self.assertEqual(source['visualId'],built['identities'][0]['visualId'])
        self.assertTrue(source['hidden'])
        self.assertEqual(source['cacheReadiness'],'not-tested')
        self.assertEqual(audit_definition(exported)['sourceCacheReadiness'],readiness)
        self.assertEqual(exported,before)

    def test_create_readback_geometry_resolves_placement_aliases_without_hiding_drift(self):
        from runtime.authoring_flow import verify_saved_definition
        from runtime.public_alignment import create_source_references,map_source_visuals
        built,_=self.linked_application()
        outgoing=unpack(create_source_references(pack(built['raw'])))
        aliases={v['visualId']:k for k,v in fresh_matrix_ids(outgoing['definition.json']['sheets']).items()}
        exported=map_source_visuals(outgoing,aliases)
        for path,part in exported.items():
            if path.endswith('/sheet.json'):
                for entry in part['properties'].get('reactiveVisualProperties',[]):
                    entry['visualId']=aliases.get(entry['visualId'],entry['visualId'])
        before=deepcopy((exported,outgoing))
        report=verify_saved_definition(exported,outgoing,create_sources=True)
        self.assertEqual(report['status'],'passed-authored-definition')
        self.assertEqual(report['geometry']['status'],'passed')
        self.assertEqual((exported,outgoing),before)
        self.assertEqual(verify_saved_definition(exported,outgoing)['status'],'failed')
        placement=next(part['properties']['reactiveVisualProperties'][0]
                       for path,part in exported.items()
                       if path.endswith('/sheet.json') and part['properties'].get('reactiveVisualProperties'))
        for field,value in (('originEntityId','unrelated-source'),('dimension',{'width':1,'height':1})):
            previous=deepcopy(placement['properties'][field])
            placement['properties'][field]=value
            with self.subTest(field=field):
                self.assertEqual(verify_saved_definition(exported,outgoing,create_sources=True)['status'],'failed')
            placement['properties'][field]=previous

    def test_recipe_delivery_keeps_unverified_source_caches_as_an_unresolved_phase(self):
        from runtime.usecase_composer import deliver
        built,_=self.linked_application()
        config={'apiBase':'https://api.fabric.microsoft.com/v1','workspaceId':'workspace',
                'tokenEnvironment':'UNSET_TEST_TOKEN','authorizedMutation':True,
                'name':built['raw']['definition.json']['workloadItemName']}
        for unreadable in (False,True):
            with self.subTest(unreadable=unreadable),tempfile.TemporaryDirectory() as run:
                directory=Path(run)
                save(directory/'created-plan.json',{'status':201,'body':{'id':'synthetic-plan'}})
                save(directory/'saved-definition.json',built['raw'])
                readback=('read-failed','Synthetic read failure') if unreadable else ('present-in-saved-read',None)
                with patch('runtime.usecase_composer.complete_recipe',return_value=(built,{'expected':{}},config['name'])), \
                        patch('runtime.workflow.Client'), \
                        patch('runtime.workflow.home_readback',return_value=readback), \
                        patch('runtime.workflow.plan_operation') as create:
                    result=deliver('synthetic',config,{},directory)
                create.assert_not_called()
                self.assertFalse(result['originalScopeComplete'])
                self.assertEqual(result['runtimeValidation'],'requires-native-verification')
                self.assertIn('source-cache-readiness',[error['phase'] for error in result['phaseErrors']])
                self.assertNotIn('Complete',result['completion'])
                self.assertEqual(load(directory/'source-cache-readiness.json'),result['sourceCacheReadiness'])
                self.assertEqual(load(directory/'acceptance.json'),result)
                if not unreadable:
                    self.assertEqual(result['savedDefinition']['status'],'passed-authored-definition')

    def test_unresolved_cache_sources_are_rejected_before_publication(self):
        from runtime.public_alignment import map_source_visuals
        from runtime.workflow import publish_application
        built,_=self.linked_application()
        built['raw']=map_source_visuals(built['raw'],{
            built['identities'][0]['visualId']:'00000000-0000-4000-8000-000000000001'})
        config={'name':built['raw']['definition.json']['workloadItemName'],'authorizedMutation':True}
        with tempfile.TemporaryDirectory() as run,patch('runtime.workflow.Client') as client, \
                self.assertRaisesRegex(ValueError,'cache source visual is unresolved'):
            publish_application(config,built,run)
        client.assert_not_called()

    def test_create_preserves_case_variant_source_part_paths(self):
        from runtime.public_alignment import create_source_references
        built,path=self.linked_application()
        identity=built['identities'][0]
        source=f"sheets/{identity['sheetId']}/visuals/{identity['visualId']}/dataInput.json"
        built['raw'][source.upper()]=built['raw'].pop(source)
        actual=unpack(create_source_references(pack(built['raw'])))
        self.assertIn(source.upper(),actual)
        self.assertEqual(actual[path]['properties']['pivotAssignments'][-1]['visualId'],'1')

    def test_default_definition_contains_all_visual_rectangles(self):
        built = build_application(load(ROOT/'assets/fixtures/context-dashboard-model.json'),
                                  {**load(ROOT/'assets/fixtures/context-dashboard-spec.json'), 'profile':'application-baseline'})
        for dashboard in built['dashboardIdentities']:
            self.assertEqual(check_placements(built['raw'], dashboard)['visualCount'], len(dashboard['placements']))
            vid = dashboard['ownerGuid']
            owner, = [s for s in built['raw']['definition.json']['sheets']
                      if any(v['visualId'] == vid and not v.get('isEmbedded') for v in s['workloadItemEntityVisuals'])]
            self.assertTrue(owner['isHidden'])
            original = built['raw'][f"sheets/{owner['recordGuid']}/visuals/{vid}/properties.json"]['properties']
            evidence = check_placements(built['raw'], dashboard)
            self.assertEqual(evidence['embeddedPlacement'], 'report-local-ids')
            self.assertEqual(evidence['rendering'], 'not-tested')
            self.assertNotEqual(original['position'], {k: dashboard['placements'][vid][k] for k in ('x','y')})

    def test_ten_pages_share_two_sources_and_keep_page_specific_rectangles(self):
        spec = load(ROOT/'assets/fixtures/context-dashboard-spec.json')
        source = deepcopy(spec['sheets'][0])
        source['name'] = 'Second planning sheet'
        spec['sheets'].append(source)
        template = spec['dashboards'][0]
        spec['dashboards'] = [
            {**deepcopy(template), 'name': f'Page {i + 1}', 'owner': spec['sheets'][i % 2]['name'],
             'width': 1400 + 32 * i, 'viewport': {'width': 1600, 'height': 1000}}
            for i in range(10)]
        app = build_application(load(ROOT/'assets/fixtures/context-dashboard-model.json'), {**spec, 'profile':'application-baseline'})
        raw = app['raw']
        owners = raw['definition.json']['sheets'][:2]
        self.assertEqual(len(app['dashboardIdentities']), 10)
        widths = set()
        for i, page in enumerate(app['dashboardIdentities']):
            expected_id = str(i % 2 + 1)
            source_guid = owners[i % 2]['workloadItemEntityVisuals'][0]['visualId']
            self.assertEqual(source_guid, page['ownerGuid'])
            props = raw[f"sheets/{page['sheetGuid']}/sheet.json"]['properties']
            override, = props['reactiveVisualProperties']
            self.assertEqual(override['visualId'], expected_id)
            self.assertEqual(override['properties']['originEntityId'], expected_id)
            self.assertEqual(check_placements(raw, page)['embeddedPlacement'], 'report-local-ids')
            widths.add(override['properties']['dimension']['width'])
        self.assertEqual(len(widths), 10)

    def test_origin_and_visual_counters_are_independent(self):
        sheets = [
            {'workloadItemEntityVisuals': [
                {'visualId': 'label', 'visualType': 'TEXT'},
                {'visualId': 'a', 'visualType': 'PLANNING'}]},
            {'workloadItemEntityVisuals': [
                {'visualId': 'a', 'visualType': 'PLANNING', 'isEmbedded': True},
                {'visualId': 'b', 'visualType': 'PLANNING'}]}]
        self.assertEqual(fresh_matrix_ids(sheets), {
            'a': {'originEntityId': '1', 'visualId': '2'},
            'b': {'originEntityId': '2', 'visualId': '3'}})

    def test_unlisted_endpoints_rejected_before_credentials_or_submission(self):
        client = Client('https://api.fabric.microsoft.com/v1', 'UNSET_TEST_TOKEN', journal=ROOT,
                        adapter=lambda *args: self.fail('Unexpected submission'))
        for route in ('/admin/tenants', '/workspaces/w/items/i/unlisted', '/metadata/x'):
            with self.subTest(route=route), self.assertRaisesRegex(ValueError, 'public Fabric'):
                client.request('POST',route,label='forbidden')


class SavedGeometryIntentTests(unittest.TestCase):
    def setUp(self):
        self.raw = build_application(load(ROOT/'assets/fixtures/context-dashboard-model.json'),
                                     {**load(ROOT/'assets/fixtures/context-dashboard-spec.json'), 'profile':'application-baseline'})['raw']
        self.intent = capture_geometry(self.raw)
        self.pages = [s['recordGuid'] for s in self.raw['definition.json']['sheets']
                      if s['sheetType'] == 'REPORTING']
        self.page = next(sid for sid in self.pages if self.intent['dashboards'][sid]['links'])
        record = self.intent['dashboards'][self.page]
        self.owner = sorted(record['links'])[0]
        self.entry = sorted(record['placements'])[0]
        self.tile = sorted(record['tiles'])[0]

    def saved(self):
        return deepcopy(self.raw)

    def page_properties(self, saved, sid=None):
        return saved[f"sheets/{sid or self.page}/sheet.json"]['properties']

    def placements(self, saved, sid=None):
        return self.page_properties(saved, sid).get('reactiveVisualProperties') or []

    def test_intent_records_identities_and_survives_reenumeration(self):
        record = self.intent['dashboards'][self.page]
        self.assertEqual(set(self.intent['dashboards']), set(self.pages))
        owners = {v['visualId']: s['recordGuid'] for s in self.raw['definition.json']['sheets']
                  for v in s['workloadItemEntityVisuals'] if not v.get('isEmbedded')}
        self.assertEqual(record['links'], {self.owner: owners[self.owner]})
        self.assertEqual(set(record['placements']), {e['visualId'] for e in self.placements(self.raw)})
        self.assertEqual(record['canvas'], {'width': 1920, 'height': 1236})
        self.assertGreater(len(record['tiles']), 1)
        reordered = self.saved()
        reordered['definition.json']['sheets'].reverse()
        for sheet in reordered['definition.json']['sheets']:
            sheet['workloadItemEntityVisuals'].reverse()
        self.assertEqual(audit_geometry(reordered, self.intent)['status'], 'passed')

    def test_unedited_export_matches_the_reviewed_intent(self):
        result = audit_geometry(self.saved(), self.intent)
        self.assertEqual(result['status'], 'passed')
        self.assertEqual(result['geometrySource'], 'saved-export')
        self.assertEqual(result['dashboards'], len(self.pages))
        self.assertEqual(result['findings'], [])
        self.assertEqual(result['rendering'], 'not-tested')
        self.assertEqual(result['calculation'], 'not-tested')

    def test_a_tile_moved_or_resized_after_the_write_is_reported(self):
        for field, key in (('position', 'x'), ('dimension', 'height')):
            saved = self.saved()
            saved[f"sheets/{self.page}/visuals/{self.tile}/properties.json"]['properties'][field][key] += 48
            with self.subTest(field=field):
                result = audit_geometry(saved, self.intent)
                self.assertEqual(result['status'], 'failed')
                drifted = [finding for finding in result['findings'] if 'differs' in finding]
                self.assertEqual(len(drifted), 1)
                self.assertIn(self.page, drifted[0])
                self.assertIn(self.intent['dashboards'][self.page]['name'], drifted[0])
                self.assertIn(self.tile, drifted[0])

    def test_a_collapsed_tile_or_placement_is_reported(self):
        for path, key in ((f'sheets/{self.page}/visuals/{self.tile}/properties.json', 'tile'),
                          (f'sheets/{self.page}/sheet.json', 'placement')):
            saved = self.saved()
            box = saved[path]['properties']
            if key == 'placement':
                box = next(e for e in self.placements(saved) if e['visualId'] == self.entry)['properties']
            for size in (0, -100):
                for field in ('width', 'height'):
                    saved_copy = self.saved()
                    target = saved_copy[path]['properties']
                    if key == 'placement':
                        target = next(e for e in self.placements(saved_copy)
                                      if e['visualId'] == self.entry)['properties']
                    target['dimension'][field] = size
                    with self.subTest(part=key, field=field, size=size):
                        self.assertIn(f'{key} {self.tile if key == "tile" else self.entry} has a'
                                      ' non-positive size',
                                      ' '.join(audit_geometry(saved_copy, self.intent)['findings']))

    def test_a_tile_added_or_removed_after_the_review_is_reported(self):
        extra = '00000000-0000-4000-8000-0000000000a1'
        saved = self.saved()
        page = next(s for s in saved['definition.json']['sheets'] if s['recordGuid'] == self.page)
        page['workloadItemEntityVisuals'].append({'visualId': extra, 'visualType': 'BI_TEXT'})
        saved[f'sheets/{self.page}/visuals/{extra}/properties.json'] = {'properties': {
            'position': {'x': 0, 'y': 0}, 'dimension': {'width': 100, 'height': 100}}}
        with self.subTest('added'):
            result = audit_geometry(saved, self.intent)
            self.assertEqual(result['status'], 'failed')
            self.assertIn('added', ' '.join(result['findings']))
        removed = self.saved()
        removed.pop(f"sheets/{self.page}/visuals/{self.tile}/properties.json")
        with self.subTest('removed'):
            self.assertEqual(audit_geometry(removed, self.intent)['status'], 'failed')

    def test_embed_origin_and_placement_entry_drift_are_reported(self):
        reparented = self.saved()
        entry = next(e for e in self.placements(reparented) if e['visualId'] == self.entry)
        entry['properties']['originEntityId'] = '7'
        with self.subTest('reparented'):
            result = audit_geometry(reparented, self.intent)
            self.assertEqual(result['status'], 'failed')
            self.assertIn(self.entry, ' '.join(result['findings']))
        dropped = self.saved()
        placements = self.placements(dropped)
        placements.remove(next(e for e in placements if e['visualId'] == self.entry))
        with self.subTest('placement removed'):
            self.assertIn('placement', ' '.join(audit_geometry(dropped, self.intent)['findings']))

    def test_a_dashboard_added_or_removed_after_the_review_is_reported(self):
        missing = self.saved()
        missing['definition.json']['sheets'] = [s for s in missing['definition.json']['sheets']
                                                if s['recordGuid'] != self.page]
        with self.subTest('removed'):
            self.assertIn('Missing expected dashboard',
                          ' '.join(audit_geometry(missing, self.intent)['findings']))
        fresh = '00000000-0000-4000-8000-0000000000b2'
        added = self.saved()
        added['definition.json']['sheets'].append({'recordGuid': fresh, 'displayName': 'Added later',
            'sheetType': 'REPORTING', 'isHidden': False, 'workloadItemEntityVisuals': []})
        added[f'sheets/{fresh}/sheet.json'] = {'properties': {
            'canvasStyle': {'dimension': {'width': 1280, 'height': 720}}}}
        with self.subTest('added'):
            self.assertIn(fresh, ' '.join(audit_geometry(added, self.intent)['findings']))

    def test_canvas_resize_and_a_tile_outside_the_canvas_are_reported(self):
        resized = self.saved()
        self.page_properties(resized)['canvasStyle']['dimension']['width'] = 2400
        with self.subTest('canvas resized'):
            self.assertIn('canvas', ' '.join(audit_geometry(resized, self.intent)['findings']))
        overflowing = self.saved()
        box = overflowing[f"sheets/{self.page}/visuals/{self.tile}/properties.json"]['properties']['dimension']
        box['width'] = 99999
        with self.subTest('outside canvas'):
            self.assertIn('exceeds the canvas', ' '.join(audit_geometry(overflowing, self.intent)['findings']))

    def test_an_exact_number_encoding_is_not_drift(self):
        saved = self.saved()
        box = saved[f"sheets/{self.page}/visuals/{self.tile}/properties.json"]['properties']
        reviewed = self.intent['dashboards'][self.page]['tiles'][self.tile]
        for field in ('x', 'y'):
            box['position'][field] = decimal.Decimal(str(reviewed[field]))
        self.assertEqual(audit_geometry(saved, self.intent)['status'], 'passed')

    def test_a_fractional_coordinate_survives_the_recorded_baseline(self):
        raw = self.saved()
        # Construction GUIDs are random per build, so the tile is chosen by the room it has on the
        # canvas: a fraction that also pushed a tile past its edge would report bounds drift, not the
        # number encoding this check is about.
        record = self.intent['dashboards'][self.page]
        tile, box = max(record['tiles'].items(),
                        key=lambda item: record['canvas']['width'] - item[1]['x'] - item[1]['width'])
        fraction = box['x'] + decimal.Decimal('0.1')
        self.assertGreater(record['canvas']['width'] - box['x'] - box['width'], 1)
        raw[f"sheets/{self.page}/visuals/{tile}/properties.json"]['properties']['position']['x'] = float(fraction)
        with tempfile.TemporaryDirectory() as run:
            save(Path(run)/'intent.json', capture_geometry(raw))
            save(Path(run)/'export.json', raw)
            intent, exported = load(Path(run)/'intent.json'), load(Path(run)/'export.json')
        self.assertEqual(intent['dashboards'][self.page]['tiles'][tile]['x'], fraction)
        self.assertEqual(audit_geometry(exported, intent)['status'], 'passed')

    def test_an_intent_from_another_reader_version_is_refused(self):
        for version in (None, 2):
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, 'GEOMETRY: reviewed intent'):
                audit_geometry(self.saved(), dict(self.intent, version=version))

    def test_a_non_finite_coordinate_is_a_finding_not_a_traceback(self):
        for value in (float('inf'), float('nan')):
            saved = self.saved()
            saved[f"sheets/{self.page}/visuals/{self.tile}/properties.json"]['properties']['position']['x'] = value
            with self.subTest(value=value):
                result = audit_geometry(saved, self.intent)
                self.assertEqual(result['status'], 'failed')
                self.assertIn('cannot be read', ' '.join(result['findings']))

    def test_a_duplicate_sheet_identity_in_the_export_is_refused(self):
        saved = self.saved()
        sheets = saved['definition.json']['sheets']
        sheets.append(deepcopy(next(s for s in sheets if s['recordGuid'] == self.page)))
        with self.assertRaisesRegex(ValueError, 'duplicate sheet identity'):
            audit_geometry(saved, self.intent)

    def test_a_reviewed_planning_sheet_is_not_accepted_as_a_dashboard(self):
        planning = next(s['recordGuid'] for s in self.raw['definition.json']['sheets']
                        if s['sheetType'] == 'PLANNING')
        intent = deepcopy(self.intent)
        intent['dashboards'][planning] = deepcopy(intent['dashboards'][self.page])
        result = audit_geometry(self.saved(), intent)
        self.assertEqual(result['status'], 'failed')
        self.assertIn(planning + ': reviewed dashboard is not a dashboard page', result['findings'])

    def test_a_changed_embedded_visual_inventory_is_reported(self):
        intent = deepcopy(self.intent)
        intent['dashboards'][self.page]['otherEmbeds'] = ['00000000-0000-4000-8000-0000000000e1']
        findings = ' '.join(audit_geometry(self.saved(), intent)['findings'])
        self.assertIn('embedded visual inventory differs', findings)
        self.assertIn(self.intent['dashboards'][self.page].get('name') or self.page, findings)

    def test_an_ambiguous_direct_owner_is_never_resolved_by_the_last_sheet(self):
        rival = '00000000-0000-4000-8000-0000000000c3'
        saved = self.saved()
        saved['definition.json']['sheets'].append({'recordGuid': rival, 'displayName': 'Second declared owner',
            'sheetType': 'PLANNING', 'isHidden': True,
            'workloadItemEntityVisuals': [{'visualId': self.owner, 'visualType': 'PLANNING'}]})
        with self.subTest('audit'):
            self.assertIn('ambiguous direct owner', ' '.join(audit_geometry(saved, self.intent)['findings']))
        with self.subTest('capture'), self.assertRaisesRegex(ValueError, 'ambiguous direct owner'):
            capture_geometry(saved)

    def test_audit_refuses_to_review_an_export_against_itself(self):
        with self.assertRaisesRegex(ValueError, 'reviewed dashboard geometry intent is required'):
            audit_geometry(self.saved(), None)

    def test_a_malformed_intent_is_refused_rather_than_read_as_no_dashboards(self):
        for bad in ({}, 'intent', {'dashboards': []}, {'dashboards': {'x': {}}},
                    {'dashboards': {'x': {'links': {}, 'placements': {}, 'tiles': {}, 'canvas': 'wide'}}}):
            with self.subTest(intent=bad), self.assertRaisesRegex(ValueError, 'GEOMETRY:'):
                audit_geometry(self.saved(), bad)

    def test_an_empty_reviewed_inventory_still_reports_saved_dashboards(self):
        result = audit_geometry(self.saved(), capture_geometry({'definition.json': {'sheets': []}}))
        self.assertEqual(result['status'], 'failed')
        self.assertEqual(len(result['findings']), len(self.pages))

    def test_duplicate_identity_is_reported_and_never_resolved_by_position(self):
        duplicated = self.saved()
        placements = self.placements(duplicated)
        placements.append(dict(placements[0]))
        with self.subTest('duplicate placement'):
            result = audit_geometry(duplicated, self.intent)
            self.assertEqual(result['status'], 'failed')
            self.assertIn('duplicate placement entry', ' '.join(result['findings']))
        members = self.saved()
        page = next(s for s in members['definition.json']['sheets'] if s['recordGuid'] == self.page)
        page['workloadItemEntityVisuals'].append(dict(page['workloadItemEntityVisuals'][0]))
        with self.subTest('duplicate member'):
            self.assertIn('duplicate visual identity',
                          ' '.join(audit_geometry(members, self.intent)['findings']))
        sheets = self.saved()
        sheets['definition.json']['sheets'].append(dict(sheets['definition.json']['sheets'][0]))
        with self.subTest('duplicate sheet'), self.assertRaisesRegex(ValueError, 'duplicate sheet identity'):
            capture_geometry(sheets)


class GeometryIntentCommandTests(unittest.TestCase):
    def test_audit_definition_captures_and_compares_saved_geometry(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from plan import main
        raw = build_application(load(ROOT/'assets/fixtures/context-dashboard-model.json'),
                                {**load(ROOT/'assets/fixtures/context-dashboard-spec.json'), 'profile':'application-baseline'})['raw']
        with tempfile.TemporaryDirectory() as run:
            root = Path(run)
            save(root/'raw.json', raw)
            base = ['scripts/plan.py', 'audit-definition', str(root/'raw.json'), '--out', str(root/'audit.json')]
            capture = base + ['--capture-intent', str(root/'intent.json')]
            with patch.object(sys, 'argv', capture), redirect_stdout(StringIO()):
                main()
            intent = load(root/'intent.json')
            self.assertEqual(audit_geometry(raw, intent)['status'], 'passed')
            with patch.object(sys, 'argv', base + ['--intent', str(root/'intent.json')]), \
                    redirect_stdout(StringIO()):
                main()
            self.assertEqual(load(root/'audit.json')['dashboardGeometry']['status'], 'passed')
            moved = deepcopy(raw)
            page, record = next((sid, r) for sid, r in intent['dashboards'].items() if r['tiles'])
            tile = sorted(record['tiles'])[0]
            moved[f'sheets/{page}/visuals/{tile}/properties.json']['properties']['position']['x'] += 64
            save(root/'raw.json', moved)
            with patch.object(sys, 'argv', base + ['--intent', str(root/'intent.json')]), \
                    redirect_stdout(StringIO()):
                main()
            report = load(root/'audit.json')
            self.assertEqual(report['dashboardGeometry']['status'], 'failed')
            self.assertTrue(report['dashboardGeometry']['findings'])
            with patch.object(sys, 'argv', capture[:3] + ['--intent', str(root/'intent.json')] + capture[3:]):
                with self.assertRaisesRegex(ValueError, 'GEOMETRY:'):
                    main()
            with patch.object(sys, 'argv', base), redirect_stdout(StringIO()):
                main()
            self.assertNotIn('dashboardGeometry', load(root/'audit.json'))
