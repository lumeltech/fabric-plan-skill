import unittest,copy,os,shutil,subprocess,tempfile,socket,sys
from pathlib import Path
from decimal import Decimal
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT/'scripts'))
from runtime.codec import *
from runtime.identity import *
from runtime.construct import build,acyclic
from test_navigator_defaults import navigator
from runtime.bridge import *
from runtime.surfaces import *
from runtime.layout import inventory, audit
from runtime.validate import validate_plan,Schemas,SchemaGap,Invalid,schema_report,require_public_schema_acceptance
from runtime.transport import Client,HttpError,plan_operation
def setUpModule():
    # Test suite is explicitly offline. HTTP adapter tests have no sockets.
    def deny(*a,**k): raise RuntimeError('Network forbidden in offline suite')
    socket.create_connection=deny
    socket.socket.connect=deny
def model(): return load(ROOT/'assets/fixtures/model.json')
def finance(): return load(ROOT/'assets/fixtures/finance-spec.json')
def built(): return build(model(),finance())
def page():
    def p(x,y,w,h): return {'position':{'x':x,'y':y},'dimension':{'width':w,'height':h},'unrelated':{'preserve':True}}
    return {'statusCode':200,'payload':{'etag':'page-etag','properties':{'properties':{'canvasStyle':{'dimension':{'width':600,'height':500,'elementScalingUnit':'pixel'}},
      'reactiveVisualProperties':[{'visualId':'linked','properties':p(20,230,560,240)}],'pageFilter':'keep'}},
      'visuals':[{'id':'nav','etag':'nav-etag','properties':{'properties':p(20,20,560,80)}},
                 {'id':'linked','isEmbedded':True,'properties':{'properties':p(0,0,400,600)}}]}}
def field_fixture(name,kind='dimensions'):
    return {'id':'field-'+name,'name':name,'alias':name,'type':'DOUBLE' if kind=='measures' else 'VARCHAR',
            'dataType':'NUMERIC' if kind=='measures' else 'TEXT_COLUMN', **({'measureGuid':'field-'+name,'columnType':'DI','isHierarchyColumn':False} if kind=='measures' else {})}
def cat(): return {'dimensions':[field_fixture('Region'),field_fixture('Employee'),field_fixture('Version')],
                  'columns':[field_fixture('Month','columns')],'measures':[field_fixture('Cost','measures')]}
def contribution(name='Workforce'):
    return Query(name,'source-'+name,cat()).load_planning().pivot(['Region','Version'],['Month'],{'Cost':'sum'}).result({'currency':'USD','sign':'expense-positive','period':'month','version':'explicit'})
class IdentityTests(unittest.TestCase):
    def test_synthetic_272_vectors(self):
        # Synthetic byte patterns, not the xxHash project's sanity buffer; they pin XXH3-64, seed 0.
        for v in load(ROOT/'assets/fixtures/xxh3-vectors.json'):
            data=v['text'].encode() if 'text' in v else bytes((i*137+19)%256 for i in range(v['length']))
            self.assertEqual(str(xxh3(data)),v['expected'],v.get('length',v.get('text')))
    def test_u64_reject_number(self):
        with self.assertRaises(ValueError): native_id(9007199254740993)
    def test_u64_extremes(self):
        self.assertEqual(native_id('18446744073709551615'),'18446744073709551615')
        for bad in ['18446744073709551616','01','-1','1e3']:
            with self.assertRaises(ValueError): native_id(bad)
    def test_preserve_registry_and_collisions(self):
        r=Registry(); a=r.custom('salary'); self.assertEqual(r.custom('salary'),a)
        with self.assertRaises(ValueError): r.bind('other',a)
    def test_semantic_prefix(self):
        r=Registry(); a=r.semantic('Metrics[Units]','Measure'); b=r.semantic('Metrics[Units]','Column','sum'); self.assertNotEqual(a,b)
class CodecTests(unittest.TestCase):
    def test_lossless_numbers_and_presence(self):
        text='{"long":18446744073709551615,"fraction":1.1234567890123456789,"empty":{},"null":null,"a":1,"A":2}'
        x=loads(text); self.assertEqual(loads(dumps(x)),x); self.assertEqual(x['fraction'],Decimal('1.1234567890123456789'))
    def test_duplicate_key_rejected(self):
        with self.assertRaises(ValueError): loads('{"a":1,"a":2}')
    def test_raw_bytes_preserved(self):
        env=pack({'one.json':{'a':1},'two.json':{'p':None}}); old=parts(env); new=patch(env,{'one.json':{'a':2}},{'one.json':sha(old['one.json'])})
        self.assertEqual(env['definition']['parts'][1],new['definition']['parts'][1]); self.assertEqual(unpack(new)['one.json']['a'],2)
    def test_drift_rejected(self):
        with self.assertRaises(ValueError): patch(pack({'one.json':{}}),{'one.json':{}},{'one.json':'wrong'})
    def test_paths_and_case_collisions(self):
        for p in ['../x','/x','a\\b','C:x','a/./b']:
            with self.assertRaises(ValueError): safe_path(p)
        with self.assertRaises(ValueError): pack({'A.json':{},'a.json':{}})
    def test_malformed_parts_are_value_errors(self):
        for part in [None,'definition.json',{'payloadType':'InlineBase64','payload':''},{'path':7,'payloadType':'InlineBase64','payload':''}]:
            with self.subTest(part=part),self.assertRaises(ValueError): parts({'definition':{'parts':[part]}})
class ConstructionTests(unittest.TestCase):
    def test_finance_is_model_driven(self):
        b=built(); r=validate_plan(b['raw']); self.assertEqual(r['sheets'],4); self.assertEqual(r['measureRecords'],15)
        self.assertTrue(all('dataInput' not in p or b['raw'][p]['columns'] for p in b['raw']))
    def test_nonfinance_no_unrequested_features(self):
        b=build(model(),load(ROOT/'assets/fixtures/capacity-spec.json')); self.assertEqual(len(b['identities']),1)
        self.assertNotIn('connectedPlanning/infobridge.json',b['raw']); self.assertNotIn('bookmarks',b['raw']['planProperties.json']['properties'])
    def test_infobridge_is_schema_checked_without_an_empty_graph_exception(self):
        path='connectedPlanning/infobridge.json'
        for graph in (None, [], {'sources':[]}, {**portable([],[]),'$schema':schema('Definition')},
                      portable([],[]), {**portable([],[]),'queryGroups':'invalid'},
                      {**portable([],[]),'sources':[{'name':'Requested connection','type':'UNKNOWN'}]}):
            with self.subTest(graph=graph):
                row,=schema_report({path:graph})
                self.assertEqual(row['status'],'schema-conflict')
                with self.assertRaisesRegex(ValueError,'PUBLIC_SCHEMA_VALIDATION'):
                    require_public_schema_acceptance({path:graph})
        graph={**portable([],[]),'sources':[{'name':'Requested connection','type':'PLANNING'}]}
        row,=schema_report({path:graph})
        self.assertEqual(row['status'],'passed-public-schema')
    def test_unknown_model_field(self):
        s=finance(); s['sheets'][0]['rows'][0]='Imaginary[Field]'
        with self.assertRaises(ValueError): build(model(),s)
    def test_missing_model_url(self):
        m=model(); del m['reference']['url']
        with self.assertRaises(ValueError): build(m,finance())
    def test_measure_cycle(self):
        with self.assertRaises(ValueError): acyclic({'a':['b'],'b':['a']})
    def test_formula_placeholder_not_label_replacement(self):
        from runtime.construct import expression
        self.assertEqual(expression('${x} + IF(1 > 0, 2, 3)',{'x':'999'}),'M_999 + IF(1 > 0, 2, 3)')
        with self.assertRaises(ValueError): expression('${missing}',{'x':'999'})
    def test_missing_activation_detected(self):
        b=built(); k=next(k for k in b['raw'] if k.endswith('properties.json') and '/visuals/' in k)
        b['raw'][k]['properties']['visualState']['manage_measures'].pop()
        with self.assertRaises(ValueError): validate_plan(b['raw'])
    def test_exported_part_path_case_does_not_hide_a_visual(self):
        # An export can carry a visual's parts under a path whose case differs from the ID in
        # definition.json, as connected-construction.md records for the auditor; invariants match it.
        b=built(); k=next(k for k in b['raw'] if k.endswith('properties.json') and '/visuals/' in k)
        prefix=k[:k.index('/properties.json')+1]
        for path in [p for p in b['raw'] if p.startswith(prefix)]:
            b['raw'][path.replace(prefix, prefix.upper())]=b['raw'].pop(path)
        validate_plan(b['raw'])
    def test_missing_companion_detected(self):
        b=built(); k=next(k for k in b['raw'] if k.endswith('dataInput.json')); del b['raw'][k]
        with self.assertRaises(ValueError): validate_plan(b['raw'])
    def test_context_binding_not_boolean(self):
        b=built(); k=next(k for k in b['raw'] if k.endswith('dataInput.json')); col=next(c for c in b['raw'][k]['columns'] if 'DataInput' in c['columnMeta']['measure_type']); col['boundToFilterContext']=True
        with self.assertRaises(ValueError): validate_plan(b['raw'])
    def test_visual_column_input_context_binding_is_validated(self):
        spec=finance();spec['sheets'][0]['measures'][2]['visual_column']=True
        b=build(model(),spec);validate_plan(b['raw'])
        k=next(k for k in b['raw'] if k.endswith('dataInput.json')
            and any('VisualColumn' in c['columnMeta']['measure_type'] for c in b['raw'][k]['columns']))
        col=next(c for c in b['raw'][k]['columns'] if 'VisualColumn' in c['columnMeta']['measure_type'])
        col['columnMeta']['measure_type']['VisualColumn']['DataInput']['bound_to_filter_context']=False
        with self.assertRaises(ValueError):validate_plan(b['raw'])
    def test_tagged_input_measure_reference_is_resolved_within_owner(self):
        b=built();k=next(k for k in b['raw'] if k.endswith('dataInput.json'))
        col=next(c for c in b['raw'][k]['columns'] if 'DataInput' in c['columnMeta']['measure_type'])
        col['columnMeta']['measure_type']['DataInput']['column_type']['Number']['default_value']={'Measure':'999'}
        with self.assertRaises(ValueError):validate_plan(b['raw'])
    def test_reviewed_native_extensions_are_distinguished_from_schema_conflicts(self):
        from runtime.planning_presentation import build_application
        report=schema_report(build_application(model(),{**finance(),'profile':'application-baseline'})['raw'])
        extensions=[x for x in report if x['status']=='passed-native-extension']
        self.assertFalse([x for x in report if x['status']=='schema-conflict'])
        self.assertEqual(len([x for x in extensions if x['path'].endswith('dataInput.json')]),4)
        home=[x for x in extensions if x['path']=='planProperties.json']
        dashboard=[x for x in extensions if x['path']=='definition.json']
        self.assertEqual(len(extensions),6);self.assertEqual(len(home),1);self.assertEqual(len(dashboard),1)
        self.assertIn('homeLayout',home[0]['reason'])
        self.assertIn('Reporting visual types',dashboard[0]['reason'])

    def test_unreviewed_schema_conflicts_are_not_hidden(self):
        from runtime.planning_presentation import build_application
        application=build_application(model(),finance())
        sheet=application['raw']['definition.json']['sheets'][-1]
        sheet['workloadItemEntityVisuals'][0]['visualType']='UNKNOWN_DASHBOARD_VISUAL'
        conflicts=[x for x in schema_report(application['raw']) if x['status']=='schema-conflict']
        self.assertTrue(conflicts)
        self.assertEqual(conflicts[0]['path'],'definition.json')
        with self.assertRaisesRegex(ValueError,'PUBLIC_SCHEMA_VALIDATION'):
            require_public_schema_acceptance(application['raw'])

    def test_native_data_input_column_types_and_visual_column_formulas_are_accepted(self):
        from runtime.construct import schema
        from runtime.input_factories import formula_create, input_create
        path='sheets/s/visuals/v/dataInput.json'
        def wrap(col):
            entry=copy.deepcopy(col)
            entry['visualId']='00000000-0000-4000-8000-000000000001'
            entry['dataInputType']=entry.pop('columnType')
            return {path:{'$schema':schema('Planning/DataInput'),'columns':[entry]}}
        valid=[
            input_create('1','Short','ShortText',{},'c1'),
            input_create('2','Email','ShortText',{'field_validation':'Email','roll_up_delimiter':',','prevent_null':True},'c2'),
            input_create('3','Custom','ShortText',{'field_validation':{'Custom':'^[A-Z]+$'}},'c3'),
            input_create('4','Comment','LongText',{},'c4',visual_column=True),
            input_create('5','Multi','MultiSelect',{},'c5'),
            input_create('6','Owner','Person',{},'c6'),
            input_create('7','Approved','Checkbox',{},'c7'),
            input_create('8','Sim','Simulation',{'source_measure_id':'base','simulation_slider':True,
                'simulation_range':100,'distribute_parent_value_to_children':True,
                'simulation_value_align':'left','variance_formatting_style':'default'},'c8',measures={'base':'1'}),
            formula_create('9','QtD','${base} * 2',{'base':'1'},visual_column=True),
            formula_create('10','Flag','${base} > 0',{'base':'1'},visual_column=False,data_type='Boolean'),
        ]
        for col in valid:
            with self.subTest(name=col['name']):
                row,=require_public_schema_acceptance(wrap(col))
                self.assertEqual(row['status'],'passed-native-extension')
        # Fail-closed: malformed LongText, unknown column_type, non-dict metadata, and bad VisualColumn.Formula stay schema-conflicts.
        bad_long=wrap(input_create('4','BadLong','LongText',{},'c4',visual_column=True))
        bad_long[path]['columns'][0]['columnMeta']['measure_type']['VisualColumn']['DataInput']['column_type']['LongText']['extra']=1
        bad_fv=wrap(input_create('4','BadFV','LongText',{},'c4',visual_column=True))
        bad_fv[path]['columns'][0]['columnMeta']['measure_type']['VisualColumn']['DataInput']['column_type']['LongText']['field_validation']='NotAValidator'
        bad_delim=wrap(input_create('4','BadDelim','LongText',{},'c4',visual_column=True))
        bad_delim[path]['columns'][0]['columnMeta']['measure_type']['VisualColumn']['DataInput']['column_type']['LongText']['roll_up_delimiter']=';'
        bad_meta=wrap(input_create('4','BadMeta','LongText',{},'c4',visual_column=True))
        bad_meta[path]['columns'][0]['columnMeta']['measure_type']['VisualColumn']['DataInput']['column_type']['LongText']='not-a-dict'
        bad_kind=wrap(input_create('4','BadKind','LongText',{},'c4',visual_column=True))
        bad_kind[path]['columns'][0]['columnMeta']['measure_type']['VisualColumn']['DataInput']['column_type']={'InventedType':{}}
        bad_vc_formula=wrap(formula_create('9','BadVC','${base} * 2',{'base':'1'},visual_column=True))
        bad_vc_formula[path]['columns'][0]['columnMeta']['measure_type']['VisualColumn']['Formula']={'wrong':1}
        for label,raw in (('extra-field',bad_long),('bad-validation',bad_fv),('bad-delimiter',bad_delim),
                          ('non-dict-meta',bad_meta),('unknown-kind',bad_kind),('bad-vc-formula',bad_vc_formula)):
            with self.subTest(bad=label):
                row,=schema_report(raw)
                self.assertEqual(row['status'],'schema-conflict')
                with self.assertRaisesRegex(ValueError,'PUBLIC_SCHEMA_VALIDATION'):
                    require_public_schema_acceptance(raw)
    def test_row_height_uses_native_owner(self):
        b=built(); k=next(k for k in b['raw'] if k.endswith('properties.json') and '/visuals/' in k)
        vs=b['raw'][k]['properties']['visualState']; self.assertNotIn('rowHeight',vs['globalStyles']); self.assertEqual(vs['row_height_config']['default_row_height'],26)
        self.assertEqual(vs['row_height_config']['custom_row_height']['16017913890930171270'],26)
        # The inspected format writer uses counters; new ordered entries retain them.
        self.assertEqual(vs['formatConfig']['formatSize'],sum(len(entries) for entries in vs['formatConfig']['measure'].values()))
        vs['row_height_config']['default_row_height']=26.5
        with self.assertRaises(ValueError):validate_plan(b['raw'])
    def test_measure_cannot_be_grouping_field(self):
        s=finance(); s['sheets'][0]['rows']=['Metrics[Expense]']
        with self.assertRaises(ValueError): build(model(),s)
    def test_readonly_source_formulas_omit_binding(self):
        b=built()
        for k,v in b['raw'].items():
            if k.endswith('dataInput.json'):
                for c in v['columns']:
                    if 'DataInput' not in c['columnMeta']['measure_type']: self.assertNotIn('boundToFilterContext',c)
    def test_context_boolean_is_not_coerced(self):
        s=finance(); s['sheets'][0]['measures'][2]['context_bound']='false'
        with self.assertRaises(ValueError): build(model(),s)
    def test_inverted_static_bounds(self):
        s=finance(); m=s['sheets'][0]['measures'][2]; m['min_value']={'Static':200}; m['max_value']={'Static':100}
        with self.assertRaises(ValueError): build(model(),s)
    def test_invalid_column_axis_aggregation(self):
        s=finance(); s['sheets'][0]['measures'][-1]['columnAggregation']='THIS_IS_NOT_AN_AGGREGATION'
        with self.assertRaises(ValueError): build(model(),s)
    def test_navigator_defaults_and_variants(self):
        for i in (1,2,3,4,5): self.assertIn('shapeState',navigator(i)['style']['DEFAULT'])
        with self.assertRaises(ValueError): navigator(6)
class BridgeTests(unittest.TestCase):
    def test_year_drift_rejected(self):
        with self.assertRaises(ValueError): Query('W','s',cat()).pivot(['Region','Year'],['Month'],{'Cost':'sum'})
    def test_wrong_axis_rejected(self):
        with self.assertRaises(ValueError): Query('W','s',cat()).pivot(['Region','Month'],[],{'Cost':'sum'})
    def test_remove_is_not_aggregation(self):
        a=Query('W','s',cat()).load_planning().remove(['Employee']).result({})
        with self.assertRaises(ValueError): append_check([a,a])
    def test_append_matching_and_context(self):
        a=contribution(); b=contribution('Other'); append_check([a,b]); b['semantics']['currency']='EUR'
        with self.assertRaises(ValueError): append_check([a,b])
    def test_append_dimension_mismatch(self):
        a=contribution(); b=contribution('Other'); b['meta']['selectedDimensions'][0]['alias']='RegionName'
        with self.assertRaises(ValueError): append_check([a,b])
    def test_typed_zero_requires_meaning(self):
        with self.assertRaises(ValueError): Query('W','s',cat()).add('Revenue','CAST(0.0 AS DOUBLE)','new')
    def test_empty_writeback_rejected(self):
        q=contribution(); q['writebackSettings']={}; s={'sourceGuid':q['sourceId'],'queries':[q]}
        with self.assertRaises(ValueError): validate_graph({'sources':[s]})
    def test_planning_selections_are_arrays(self):
        with self.assertRaises(ValueError): planning_source('W','v',cat(),True,[])
class SurfaceTests(unittest.TestCase):
    def test_home_roundtrip(self):
        x=home_item('header-image-text','Plan','Review assumptions'); y=home_item('preview-cards'); l=home_layout([x,y],[{'itemIds':[x['id']]},{'itemIds':[y['id']]}])
        self.assertEqual(loads(x['instanceState']['text']['title'])['root']['children'][0]['children'][0]['text'],'Plan'); self.assertEqual(len(l['rows']),2)
    def test_home_bad_rows(self):
        a=home_item('text','A')
        with self.assertRaises(ValueError): home_layout([a],[{'itemIds':['bad']}])
    def test_no_fake_asset(self):
        with self.assertRaises(ValueError): home_item('image',asset='blob:123')
    def test_bookmark_owner_and_slug(self):
        b=bookmark('Region','p','v',{'pivot':{'value':'synthetic'}}); self.assertEqual(b['bookmarkSlug'],b['cloudMeta']['bookmarkMeta']['bookmarkSlug']); self.assertEqual(b['bookmarkType'],20)
    def test_maintenance_three_gates(self):
        t={'physicalType':'U','primaryKey':['Key'],'columns':[{'name':'Key'}]}
        with self.assertRaises(ValueError): maintenance_eligible(t)
        self.assertTrue(maintenance_eligible(t,explicit=True))
class LayoutTests(unittest.TestCase):
    def test_owner_geometry_ignored_for_embed(self):
        p=page(); self.assertEqual(inventory(p)['visuals']['linked']['rectangle']['y'],230); self.assertEqual(audit(p,gap=16)['count'],2)
    def test_missing_and_duplicate_override(self):
        for mode in ('missing','duplicate'):
            p=page(); a=p['payload']['properties']['properties']['reactiveVisualProperties']; a.clear() if mode=='missing' else a.append(copy.deepcopy(a[0]))
            with self.assertRaises(ValueError): inventory(p)
    def test_placement_solver_rejects_no_fit(self):
        # The Node placement tool is the maintained solver route; its self-test covers the
        # exact-fit and no-fit cases that used to have a second Python implementation.
        node = os.environ.get('FABRIC_PLAN_NODE') or shutil.which('node')
        if not node:
            self.skipTest('Node.js not installed')
        done = subprocess.run([node, str(ROOT / 'scripts/tools/visual-placement.cjs'), '--self-test'],
                              capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('no-fit', done.stdout)
    def test_empty_and_mixed_unit_rejected(self):
        p=page(); p['payload']['visuals']=[]
        with self.assertRaises(ValueError): inventory(p)
        p=page(); p['payload']['properties']['properties']['canvasStyle']['dimension']['elementScalingUnit']='points'
        with self.assertRaises(ValueError): inventory(p)
    def test_overlap_and_bounds(self):
        p=page(); p['payload']['properties']['properties']['reactiveVisualProperties'][0]['properties']['position']['y']=50
        with self.assertRaises(ValueError): audit(p)
    def test_alignment_independent(self):
        p=page(); audit(p,alignment_groups=[{'ids':['nav','linked'],'axis':'x'}])
        with self.assertRaises(ValueError): audit(p,alignment_groups=[{'ids':['nav','linked'],'axis':'height'}])
class TransportTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup); os.environ['TEST_TOKEN']='mock-secret'; self.calls=[]
    def client(self,responses):
        def adapter(method,url,headers,body):
            self.calls.append((method,url,body)); item=responses.pop(0)
            if isinstance(item,Exception): raise item
            return item
        return Client('https://api.fabric.microsoft.com/v1','TEST_TOKEN',journal=self.tmp.name,adapter=adapter,sleep=lambda t:None)
    def test_202_location_then_result(self):
        c=self.client([{'status':202,'headers':{'Location':'https://api.fabric.microsoft.com/v1/operations/op','Retry-After':'0'},'body':None},
          {'status':200,'headers':{},'body':{'status':'Running'}},{'status':200,'headers':{},'body':{'status':'Succeeded'}},{'status':200,'headers':{},'body':{'definition':{'parts':[]}}}])
        r=c.finish(c.request('POST','/workspaces/w/plans/p/getDefinition',{},label='export'),'export'); self.assertIn('definition',r['body']); self.assertTrue(self.calls[-1][1].endswith('/result'))
    def test_failed_operation_keeps_service_error(self):
        error={'errorCode':'CorruptedPayload','message':'Definition part is invalid.','requestId':'request'}
        c=self.client([{'status':202,'headers':{'Location':'https://api.fabric.microsoft.com/v1/operations/op','Retry-After':'0'},'body':None},
          {'status':200,'headers':{},'body':{'status':'Failed','error':error}}])
        with self.assertRaisesRegex(RuntimeError,'Operation Failed: CorruptedPayload: Definition part is invalid'):
            c.finish(c.request('POST','/workspaces/w/plans/p/updateDefinition',{},label='update'),'update')
        checkpoint=load(Path(self.tmp.name)/'update.operation.json')
        self.assertEqual((checkpoint['lastStatus'],checkpoint['phase'],checkpoint['error']),('Failed','failed',error))
    def test_transient_read_failure_retries_and_succeeds(self):
        # The retry arc is the only thing standing between a dropped socket and a lost page.
        c=self.client([TimeoutError(),{'status':200,'headers':{},'body':{'value':[{'id':'p'}]}}])
        self.assertEqual(c.request('GET','/workspaces/w/plans')['body']['value'],[{'id':'p'}])
        self.assertEqual(len(self.calls),2)
    def test_resumed_update_replays_without_a_second_baseline_read(self):
        from runtime.codec import definition_hash, pack
        from runtime.transport import plan_operation
        before=pack({'example.json':{'value':1}}); after=pack({'example.json':{'value':2}})
        c=self.client([{'status':200,'headers':{},'body':before},{'status':200,'headers':{},'body':{'id':'p'}}])
        first=plan_operation(c,'w','update','p',definition=after,baseline_hash=definition_hash(before))
        self.assertEqual([url.rsplit('/',1)[-1] for _,url,_ in self.calls],['getDefinition','updateDefinition'])
        self.assertEqual(plan_operation(c,'w','update','p',definition=after,baseline_hash=definition_hash(before)),first)
        self.assertEqual(len(self.calls),2)
    def test_read_throttle(self):
        c=self.client([{'status':429,'headers':{'retry-after':'0'},'body':{}},{'status':200,'headers':{},'body':{'value':1}}]); self.assertEqual(c.request('GET','/workspaces/w/plans')['status'],200)
    def test_uncertain_create_not_repeated(self):
        c=self.client([TimeoutError()])
        with self.assertRaises(RuntimeError): c.request('POST','/workspaces/w/plans',{},label='create')
        with self.assertRaisesRegex(RuntimeError,'UNCERTAIN'): c.request('POST','/workspaces/w/plans',{},label='create')
        self.assertEqual(len(self.calls),1)
    def test_rejected_write_not_success(self):
        c=self.client([{'status':403,'headers':{},'body':{}}])
        for _ in range(2):
            with self.assertRaises(HttpError): c.request('POST','/workspaces/w/plans',{},label='create')
        self.assertEqual(len(self.calls),1)
    def test_untrusted_location(self):
        c=self.client([])
        with self.assertRaises(ValueError): c.finish({'status':202,'headers':{'location':'https://evil.invalid/steal'},'body':None},'a')
    def test_regional_location_is_replaced_by_the_public_operation_route(self):
        regional='https://region.example.invalid/v1/operations/op-1'; public='https://api.fabric.microsoft.com/v1/operations/op-1'
        c=self.client([{'status':202,'headers':{'Location':regional,'x-ms-operation-id':'op-1','Retry-After':'0'},'body':None},
          {'status':200,'headers':{'location':regional},'body':{'status':'Running'}},
          {'status':200,'headers':{'location':regional+'/result'},'body':{'status':'Succeeded'}},
          {'status':200,'headers':{},'body':{'definition':{'parts':[]}}}])
        r=c.finish(c.request('POST','/workspaces/w/plans/p/getDefinition',{},label='export'),'export'); self.assertIn('definition',r['body'])
        self.assertEqual([url for _,url,_ in self.calls[1:]],[public,public,public+'/result'])
        self.assertEqual(load(Path(self.tmp.name)/'export.operation.json')['location'],public)
    def test_regional_location_without_an_operation_id_is_refused(self):
        c=self.client([])
        with self.assertRaisesRegex(ValueError,'Unapproved HTTPS endpoint'):
            c.finish({'status':202,'headers':{'location':'https://region.example.invalid/v1/operations/op-1'},'body':None},'a')
        self.assertEqual(self.calls,[])
    def test_config_cannot_expand_public_origin(self):
        allowed=['api.fabric.microsoft.com','extra.invalid']
        with self.assertRaises(ValueError):
            Client('https://extra.invalid/v1','TEST_TOKEN',allowed,self.tmp.name)
        c=Client('https://api.fabric.microsoft.com/v1','TEST_TOKEN',allowed,self.tmp.name,
                 adapter=lambda *args:self.fail('Credential sent outside Fabric'))
        with self.assertRaises(ValueError):
            c.request('GET','https://extra.invalid/next')
    def test_explicit_allowed_hosts_cannot_exclude_fabric(self):
        for allowed in ([], ['other.invalid']):
            with self.subTest(allowed=allowed), self.assertRaisesRegex(ValueError,'explicitly allowed hosts'):
                Client('https://api.fabric.microsoft.com/v1','TEST_TOKEN',allowed,self.tmp.name)
    def test_update_rechecks_changed_destination_without_submitting(self):
        from runtime.codec import pack,definition_hash
        from runtime.transport import plan_operation
        before=pack({'example.json':{'value':1}})
        changed=pack({'example.json':{'value':2}})
        c=self.client([{'status':200,'headers':{},'body':changed}])
        with self.assertRaisesRegex(ValueError,'Destination changed'):
            plan_operation(c,'w','update','p',definition=before,baseline_hash=definition_hash(before))
        self.assertEqual([url.rsplit('/',1)[-1] for _,url,_ in self.calls],['getDefinition'])
    def test_credentials_not_journaled(self):
        c=self.client([{'status':201,'headers':{},'body':{'id':'new'}}]); c.request('POST','/workspaces/w/plans',{},label='create')
        self.assertTrue(all('mock-secret' not in f.read_text() for f in Path(self.tmp.name).glob('*')))
    def test_completed_create_resume(self):
        c=self.client([{'status':201,'headers':{},'body':{'id':'new'}}]); first=c.request('POST','/workspaces/w/plans',{},label='create'); self.assertEqual(c.request('POST','/workspaces/w/plans',{},label='create'),first); self.assertEqual(len(self.calls),1)
    def test_token_in_response_not_persisted(self):
        c=self.client([{'status':200,'headers':{},'body':{'Token':'response-secret','TargetUriHost':'example.invalid'}}])
        r=c.request('POST','/workspaces/w/plans/p/getDefinition',{},label='token'); self.assertEqual(r['body']['Token'],'response-secret')
        self.assertTrue(all('response-secret' not in f.read_text() for f in Path(self.tmp.name).glob('*')))
        with self.assertRaises(RuntimeError): c.request('POST','/workspaces/w/plans/p/getDefinition',{},label='token')
    def test_paging_cursor_is_kept_so_labelled_call_resumes(self):
        body={'value':[],'continuationToken':'page-2','continuationUri':None}
        c=self.client([{'status':200,'headers':{},'body':body}])
        first=c.request('POST','/workspaces/w/plans/p/getDefinition',{},label='paged')
        self.assertEqual(c.request('POST','/workspaces/w/plans/p/getDefinition',{},label='paged'),first)
        self.assertEqual(len(self.calls),1)
    def test_secret_keys_are_matched_by_suffix(self):
        from runtime.transport import is_secret_key
        for k in ('Token','accessToken','refresh_token','client_secret','Password','Authorization','mwcToken'):
            self.assertTrue(is_secret_key(k),k)
        for k in ('continuationToken','tokenType','secretName','displayName','tokenEnvironment'):
            self.assertFalse(is_secret_key(k),k)
    def test_retry_after_accepts_seconds_and_http_dates(self):
        import datetime,email.utils
        from runtime.transport import retry_seconds
        self.assertEqual(retry_seconds({}),2)
        self.assertEqual(retry_seconds({'retry-after':'7'}),7)
        self.assertEqual(retry_seconds({'retry-after':'-5'}),0)
        future=email.utils.format_datetime(datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(seconds=30))
        self.assertTrue(25<retry_seconds({'retry-after':future})<=30)
        past=email.utils.format_datetime(datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(minutes=5))
        self.assertEqual(retry_seconds({'retry-after':past}),0)
        self.assertEqual(retry_seconds({'retry-after':'tomorrow maybe'}),2)
    def test_expired_and_unreadable_tokens(self):
        import base64,json,time
        def jwt(claims):
            payload=base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip('=')
            return 'header.'+payload+'.signature'
        c=self.client([{'status':200,'headers':{},'body':{}},{'status':200,'headers':{},'body':{}}])
        os.environ['TEST_TOKEN']=jwt({'exp':time.time()-10})
        with self.assertRaisesRegex(ValueError,'AUTH_EXPIRED'):c.request('GET','/workspaces/w/plans')
        os.environ['TEST_TOKEN']=jwt({'exp':time.time()+3600})
        self.assertEqual(c.request('GET','/workspaces/w/plans')['status'],200)
        # A three-part string whose middle is not a JSON payload stays an opaque credential.
        os.environ['TEST_TOKEN']='header.NotBase64!@#.signature'
        self.assertEqual(c.request('GET','/workspaces/w/plans')['status'],200)
        self.assertEqual(len(self.calls),2)
        os.environ['TEST_TOKEN']='mock-secret'
    def test_accept_header_is_sanitized(self):
        seen={}
        def adapter(method,url,headers,body):
            seen.update(headers); return {'status':200,'headers':{},'body':{}}
        c=Client('https://api.fabric.microsoft.com/v1','TEST_TOKEN',journal=self.tmp.name,adapter=adapter,sleep=lambda t:None)
        self.assertEqual(c.request('GET','/workspaces/w/plans',accept='application/json')['status'],200)
        self.assertEqual(seen['Accept'],'application/json')
        for accept in ('application/json\r\nX-Injected: 1','application/json\nX-Injected: 1',['application/json']):
            with self.subTest(accept=accept),self.assertRaisesRegex(ValueError,'Invalid Accept header'):
                c.request('GET','/workspaces/w/plans',accept=accept)
        self.assertEqual(seen['Accept'],'application/json')
    def test_binary_response_holding_the_credential_is_refused(self):
        import base64
        payload=base64.b64encode(b'archive holding mock-secret inside').decode()
        c=self.client([{'status':200,'headers':{'content-type':'application/octet-stream'},
            'body':{'binaryBase64':payload,'bytes':30,'contentType':'application/octet-stream'}}])
        with self.assertRaisesRegex(RuntimeError,'Binary response contained credential'):
            c.request('POST','/workspaces/w/plans/p/getDefinition',{},label='binary')
        self.assertEqual(list(Path(self.tmp.name).glob('binary.response.json')),[])
    def test_operation_checkpoint_must_match_the_resumed_location(self):
        import json
        initial={'status':202,'headers':{'location':'https://api.fabric.microsoft.com/v1/operations/op','retry-after':'0'},'body':None}
        for label,location in (('mismatch','https://api.fabric.microsoft.com/v1/operations/other'),
                               ('resume','https://api.fabric.microsoft.com/v1/operations/op')):
            (Path(self.tmp.name)/(label+'.operation.json')).write_text(
                json.dumps({'location':location,'phase':'poll','startedAt':'earlier'}),encoding='utf-8')
            c=self.client([{'status':200,'headers':{},'body':{'status':'Succeeded'}},
                           {'status':200,'headers':{},'body':{'definition':{'parts':[]}}}])
            if label=='mismatch':
                with self.assertRaisesRegex(ValueError,'checkpoint mismatch'):c.finish(initial,label)
                self.assertEqual(self.calls,[])
            else:
                self.assertEqual(c.finish(initial,label)['body'],{'definition':{'parts':[]}})
                self.assertEqual(load(Path(self.tmp.name)/(label+'.operation.json'))['phase'],'complete')
                self.assertTrue(self.calls[-1][1].endswith('/result'))
    def test_poll_budget_is_enforced_before_the_next_request(self):
        initial={'status':202,'headers':{'location':'https://api.fabric.microsoft.com/v1/operations/op'},'body':None}
        c=self.client([{'status':200,'headers':{},'body':{'status':'Running'}}])
        with self.assertRaisesRegex(TimeoutError,'resume same operation checkpoint'):
            c.finish(initial,'one-poll',max_polls=1)
        self.assertEqual(len(self.calls),1)
        with self.assertRaisesRegex(TimeoutError,'resume same operation checkpoint'):
            c.finish(initial,'no-time',max_seconds=0)
        self.assertEqual(len(self.calls),1)
    def test_location_that_answers_with_the_result(self):
        c=self.client([{'status':202,'headers':{'Location':'https://api.fabric.microsoft.com/v1/operations/op','Retry-After':'0'},'body':None},
          {'status':200,'headers':{},'body':{'id':'already-final'}}])
        r=c.finish(c.request('POST','/workspaces/w/plans/p/getDefinition',{},label='direct'),'direct')
        self.assertEqual(r['body'],{'id':'already-final'})
        self.assertEqual(load(Path(self.tmp.name)/'direct.operation.json')['phase'],'complete')
    def test_unknown_plan_operation(self):
        c=self.client([])
        with self.assertRaisesRegex(ValueError,'Unknown Plan operation'):
            plan_operation(c,'w','purge','p')
class SchemaTests(unittest.TestCase):
    def test_transitive_closure(self):
        s=Schemas()
        def walk(x,url):
            if isinstance(x,dict):
                if '$ref' in x:
                    import urllib.parse
                    u,frag=urllib.parse.urldefrag(urllib.parse.urljoin(url,x['$ref'])); self.assertIn(u,s.docs); pointer_get(s.docs[u],frag)
                for v in x.values(): walk(v,url)
            elif isinstance(x,list):
                for v in x: walk(v,url)
        for u,d in s.docs.items(): walk(d,u)
    def test_unknown_keywords_fail_closed(self):
        s=Schemas()
        with self.assertRaises(SchemaGap): s._check({}, {'inventedValidation':True},'https://example.invalid','$')
    def test_object_enum_equality_ignores_key_order(self):
        s=Schemas(); s._check({'a':1,'b':2},{'const':{'b':2,'a':1}},'https://example.invalid','$')
        with self.assertRaises(Invalid): s._check(True,{'const':1},'https://example.invalid','$')
    def test_conditional_and_negation_keywords(self):
        s=Schemas(); url='https://example.invalid'
        def check(value,schema):
            return s._check(value,schema,url,'$')
        check(5,{'not':{'type':'string'}})
        with self.assertRaisesRegex(Invalid,'not'):check('x',{'not':{'type':'string'}})
        branch={'if':{'type':'string'},'then':{'minLength':3},'else':{'type':'integer'}}
        for value in ('abc',4):check(value,branch)
        for value in ('ab',True):
            with self.subTest(value=value),self.assertRaises(Invalid):check(value,branch)
        check(1,{'if':{'type':'string'}})                 # a matching if with no branch keyword accepts anything
        with self.assertRaises(Invalid):check('ab',{'if':{'type':'string'},'then':{'minLength':3}})
    def test_date_formats_and_array_containment(self):
        s=Schemas(); url='https://example.invalid'
        s._check('2031-01-01',{'format':'date'},url,'$')
        s._check('2031-01-31T00:00:00Z',{'format':'date-time'},url,'$')
        with self.assertRaisesRegex(Invalid,'date format'):s._check('2031-13-01',{'format':'date'},url,'$')
        with self.assertRaisesRegex(Invalid,'date format'):s._check('31/01/2031',{'format':'date-time'},url,'$')
        contains={'type':'array','contains':{'type':'integer'}}
        s._check(['x',1],contains,url,'$')
        for value in (['x'],[]):
            with self.subTest(value=value),self.assertRaisesRegex(Invalid,'contains'):s._check(value,contains,url,'$')
    def test_property_and_key_dependencies(self):
        s=Schemas(); url='https://example.invalid'
        keys={'dependencies':{'source':['target']}}
        s._check({'source':1,'target':2},keys,url,'$')
        with self.assertRaisesRegex(Invalid,'dependent keys'):s._check({'source':1},keys,url,'$')
        s._check({'unrelated':1},keys,url,'$')   # an absent key adds no requirement
        schema={'dependencies':{'source':{'required':['target']}}}
        s._check({'source':1,'target':2},schema,url,'$')
        with self.assertRaisesRegex(Invalid,'missing target'):s._check({'source':1},schema,url,'$')
        pattern={'patternProperties':{'^x':{'type':'integer'}}}
        s._check({'x1':2,'other':'text',},pattern,url,'$')   # unmatched name falls to additionalProperties
        with self.assertRaises(Invalid):s._check({'x1':'text'},pattern,url,'$')
        with self.assertRaises(Invalid):s._check({'b':1},{'propertyNames':{'pattern':'^a'}},url,'$')
if __name__=='__main__': unittest.main()
