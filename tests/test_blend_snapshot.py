import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts'))
import unittest
from copy import deepcopy
from uuid import UUID

from runtime.blend import planning_blend_from_visuals, lookup_mapping
from runtime.blend_snapshot import PATH, check_authored, merge_snapshot, require_stage_success, verify_snapshot


class BlendSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.target, self.source, self.sheet, self.partition, self.cube_measure = [str(UUID(int=n)) for n in range(1,6)]
        self.path = f'sheets/{self.sheet}/visuals/{self.target}/properties.json'
        self.app = {'identities':[dict(visualId=self.target,sheetId=self.sheet),
                                  dict(visualId=self.source,measures={'units':'11'})],
                    'raw':{self.path:{'properties':{'pivotAssignments':[dict(id='channel',bucketId='rows')]}}}}
        self.sources = {self.source:dict(measures=['units'],rules={'channel':{'method':'match'}})}

    def build(self, **kwargs):
        return planning_blend_from_visuals('Units','bm_units',self.app,self.target,self.sources,order=0,**kwargs)[0]

    def test_filters_signs_and_null_survive_without_input_mutation(self):
        src = self.sources[self.source]
        group = {'conditions':[{'conditions':[{'value':'online'}]}]}
        src.update(measureOptions={'units':{'flipSign':True}}, filters=group)
        src['rules']['channel'] = {'method':None}
        p = self.build()
        self.assertTrue(p['blendMeasures'][0]['sources'][0]['measureOptions']['11']['flipSign'])
        wire = p['dimensionMappings'][0]['mappings'][0]['sources'][0]
        self.assertEqual(wire['filters'], group)
        self.assertIsNot(wire['filters'], group)
        self.assertIsNone(wire['dimensions'][0]['method'])
        src['measureOptions']['11'] = {'flipSign':False}
        with self.assertRaises(ValueError):
            self.build()

    def test_lookup_source_domains(self):
        pairs = [{'mappingColumn':'Employee Key','sourceDimensionIds':['employee']}]
        for identity in (dict(sheetType='semanticModel',tableId='Employee Mapping'),
                         dict(sheetId=self.sheet,visualId=self.source,sourceId=self.partition)):
            rule = lookup_mapping(**identity,source_match=pairs,target_column='channel',member_column='Sales Channel')
            self.sources[self.source]['rules']['channel'] = rule
            wire = self.build()['dimensionMappings'][0]['mappings'][0]['sources'][0]['dimensions'][0]['mapping']
            self.assertEqual(wire, dict(identity,sourceMatch=pairs,targetColumn='channel',memberColumn='Sales Channel'))
        with self.assertRaises(ValueError):
            lookup_mapping(sheetType='semanticModel',tableId='Employee Mapping',sheetId=self.sheet,
                           source_match=pairs,target_column='channel',member_column='Sales Channel')

    def test_mixed_cube_membership_and_legacy_numeric_identity(self):
        self.sources[self.partition] = dict(sourceType='cube',measures=[self.cube_measure],
                                            rules={'channel':dict(method='byMeasure',measureToMember={self.cube_measure:'Stores'})})
        with self.assertRaises(ValueError):
            self.build()
        self.app['raw']['cube/cube.json'] = dict(cubePartitions=[dict(recordGuid=self.partition)],
            cubePartitionMeasures=[dict(recordGuid=self.cube_measure)],cubePartitionMeasureMappings=[
                dict(cubePartition_RefId=self.partition,cubePartitionMeasure_RefId=self.cube_measure)])
        part = self.build()
        saved = deepcopy(part)
        for s in saved['blendMeasures'][0]['sources']:
            s['sourceType'] = {'planning':10,'cube':20}[s['sourceType']]
        self.assertEqual(verify_snapshot({PATH:part},{PATH:saved})['mappings'],1)
        with self.assertRaises(ValueError):
            self.build(cube_catalog={self.partition:{'foreign':self.target}})

    def test_snapshot_presence_unused_definitions_and_invalid_stale_mappings(self):
        empty = dict(schemaVersion=1,blendMeasures=[],dimensionMappings=[])
        p = self.build()
        unused = deepcopy(p['blendMeasures'][0])
        unused.update(blendMeasureId='bm_unused',name='Unused')
        p['blendMeasures'].append(unused)
        m = p['dimensionMappings'][0]['mappings'][0]
        m.update(valid=False,configVersion=1)
        p['blendMeasures'][0]['configVersion'] = 2
        self.assertEqual(merge_snapshot(p,empty),p)
        edited = deepcopy(m)
        edited['sources'][0]['dimensions'][0]['method'] = 'repeat'
        scoped = dict(empty, dimensionMappings=[dict(targetVisualId=self.target,mappings=[edited])])
        self.assertEqual(merge_snapshot(p,scoped)['blendMeasures'],p['blendMeasures'])
        self.assertIsNone(verify_snapshot({}, {PATH:p}))
        with self.assertRaises(ValueError):
            verify_snapshot({PATH:empty},{})
        saved = deepcopy(p)
        saved['blendMeasures'].reverse()
        saved['blendMeasures'][1]['configVersion'] += 3
        saved['dimensionMappings'][0]['mappings'][0]['configVersion'] += 3
        self.assertTrue(verify_snapshot({PATH:p},{PATH:saved}))
        saved['dimensionMappings'][0]['mappings'][0]['valid'] = True
        with self.assertRaises(ValueError):
            verify_snapshot({PATH:p},{PATH:saved})

    def test_legacy_copy_preserves_only_unchanged_attributes(self):
        p = self.build()
        rule = p['dimensionMappings'][0]['mappings'][0]['sources'][0]['dimensions'][0]
        rule.update(method='attribute',attribute=dict(table='Month',column='[Month[Calendar]]~||~Month[Quarter]'))
        baseline = deepcopy(p)
        check_authored(p,baseline)
        with self.assertRaises(ValueError):
            check_authored(p)
        rule['attribute']['column'] = 'Quarter'
        with self.assertRaises(ValueError):
            check_authored(p,baseline)

    def test_stage_failures_surface_without_inspecting_customer_payload(self):
        for result in ({'body':{'jobResult':{'blendImportFailed':True}}},
                       {'body':{},'blendStageErrors':['blendExportFailed']}):
            with self.assertRaisesRegex(ValueError,'Partial ALM'):
                require_stage_success(result)
        require_stage_success({'body':{'definition':{'blendImportFailed':True}}})
