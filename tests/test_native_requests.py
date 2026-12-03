"""Request kinds that let a guide say "run this" where it used to show Python to write."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts'))  # runtime/ importable under unittest and pytest
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runtime.attribute_formulas import attribute_ref
from runtime.blend import blend_application, validate_blend_references
from runtime.codec import load, save
from runtime.consumer_bindings import numeric_output_fields
from runtime.dimension_hash import generate_dimension_hash
from runtime.home_fit import audit_home_fit, readable_home_layout
from runtime.planning_presentation import build_application
from runtime.storage_context import query_contract
from runtime.surfaces import home_item

ROOT = Path(__file__).resolve().parents[1]


def construct(kind, request, authored=None):
    """Run `plan.py construct-native <kind>` in this process and return what it wrote."""
    import plan

    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        save(folder / 'request.json', request)
        argv = ['plan.py', 'construct-native', kind, '--input', str(folder / 'request.json'),
                '--out', str(folder / 'out.json')]
        if authored is not None:
            save(folder / 'construction.json', authored)
            argv += ['--authored', str(folder / 'construction.json')]
        with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()):
            plan.main()
        return load(folder / 'out.json')


class NativeRequestKinds(unittest.TestCase):
    def test_dimension_hash_returns_native_ids_and_the_layout_hash(self):
        result = construct('dimension-hash', {
            'row_field_ids': ['DimProduct[Manufacturer]', 'DimProduct[ColorName]'],
            'column_field_ids': ['Date[Year]', 'Date[Quarter Name]']})
        self.assertEqual(result['rows'], ['14835107197258497178', '8441616133237296584'])
        self.assertEqual(result['columns'], ['11664616959742279520', '12377755039553282686'])
        self.assertEqual(result['layoutHash'], generate_dimension_hash(result['rows'], result['columns']))
        # An empty axis is valid, and moving a field to the other axis changes the hash.
        moved = construct('dimension-hash', {'row_field_ids': [], 'column_field_ids': [
            'DimProduct[Manufacturer]', 'DimProduct[ColorName]', 'Date[Year]', 'Date[Quarter Name]']})
        self.assertEqual(moved['rows'], [])
        self.assertNotEqual(moved['layoutHash'], result['layoutHash'])
        with self.assertRaises(TypeError):
            construct('dimension-hash', {'row_field_ids': [7], 'column_field_ids': []})

    def test_attribute_refs_returns_one_operand_per_registration(self):
        ids = ['10000000-0000-4000-8000-000000000001', '10000000-0000-4000-8000-000000000002']
        result = construct('attribute-refs', {'item_ids': ids})
        self.assertEqual(result, {item: attribute_ref(item) for item in ids})
        self.assertTrue(all(operand.startswith('Attr_') for operand in result.values()))
        with self.assertRaises(ValueError):
            construct('attribute-refs', {'item_ids': ['not-a-registration-id']})

    def test_home_layout_builds_the_readable_layout_and_reports_its_fit(self):
        items = [
            {'kind': 'text', 'title': 'Sales forecast',
             'description': 'Review sales by region and product, then update the monthly forecast.'},
            {'kind': 'preview-cards', 'columns': 3},
        ]
        result = construct('home-layout', {'items': items})
        expected = readable_home_layout([home_item(**item) for item in items])
        # Item and row IDs are allocated fresh on each construction, so compare the shape.
        self.assertEqual(len(result['layout']['items']), len(expected['items']))
        self.assertEqual([(row['widths'], row['height'], len(row['itemIds'])) for row in result['layout']['rows']],
                         [(row['widths'], row['height'], len(row['itemIds'])) for row in expected['rows']])
        self.assertTrue(result['fit']['passed'])
        self.assertEqual(result['fit']['issues'], audit_home_fit(expected)['issues'])
        # A stated content width reaches both the constructor and the audit.
        narrow = construct('home-layout', {'items': items, 'content_width_px': 400})
        self.assertIn('passed', narrow['fit'])

    def test_visual_type_names_a_tree_and_leaves_other_types_unnamed(self):
        tree = construct('visual-type', {'props': {'chartType': 'ORGANIZATION_TREE',
                                                    'visualState': {'chartType': 'ORGANIZATION_TREE'}}})
        self.assertEqual((tree['family'], tree['visual_type']), ('tree', 'Organizational tree'))
        self.assertIsNone(construct('visual-type', {'props': {'chartType': 'A_TYPE_NOT_NAMED_HERE'}}))

    def test_query_fields_carry_the_storage_context_they_were_proven_under(self):
        query = {'id': 'Qfresh', 'sourceId': 'current-source', 'name': 'Saved Plan Outputs',
                 'meta': {'selectedMeasures': [{'id': '18446744073709551614', 'name': 'PlanPay', 'type': 'DOUBLE'}]}}
        owners = [{'rows': ['Region[Region]'], 'columns': ['Period[Month]'], 'context': []}]
        result = construct('query-fields', {'query': query, 'source_owners': owners, 'output_map': {}})
        proof = query_contract(query, owners, {})
        self.assertEqual(result['storageContext'], load_round_trip(proof))
        self.assertEqual(result['queryFields'],
                         load_round_trip(numeric_output_fields(query, storage_context=proof)))
        self.assertEqual(result['queryFields'][0]['storageContext'], result['storageContext'])

    def test_blend_from_visuals_reads_the_authored_application_and_composes_the_blend(self):
        built = build_application(load(ROOT / 'assets/fixtures/model.json'),
                                  load(ROOT / 'assets/fixtures/finance-spec.json'))
        target, source = built['identities'][:2]
        path = f"sheets/{target['sheetId']}/visuals/{target['visualId']}/properties.json"
        axes = [field['id'] for field in built['raw'][path]['properties']['pivotAssignments']
                if field.get('bucketId') in ('rows', 'columns')]
        key = next(iter(source['measures']))
        rules = {axis: {'method': 'match'} for axis in axes}
        rules[axes[0]] = {'method': 'byMeasure', 'measureToMember': {key: 'All'}}
        request = {'name': 'Composed forecast', 'blend_id': 'bm_request', 'target_visual_id': target['visualId'],
                   'sources_by_visual': {source['visualId']: {'measures': [key], 'rules': rules}}, 'order': 9}

        result = construct('blend-from-visuals', request, authored=built)

        self.assertEqual(set(result), {'part', 'assignment', 'construction'})
        self.assertEqual(result['assignment']['sourceId'], 'bm_request')
        self.assertEqual(validate_blend_references(result['construction']['raw']),
                         {'assigned': 1, 'definitions': 1, 'mappings': 1})
        direct = blend_application(built, **request)
        self.assertEqual(result['part'], load_round_trip(direct['part']))
        # Without the authored application there is nothing to resolve the visuals against.
        with self.assertRaises(TypeError):
            construct('blend-from-visuals', request)


class ChartAndThemeRequestKinds(unittest.TestCase):
    """Kinds that run a callable the guides used to tell the agent to call from Python."""

    WATERFALL = {'visualType': 50, 'chartType': 'COLUMN_WATERFALL_VERTICAL',
                 'visualState': {'chartType': 'COLUMN_WATERFALL_VERTICAL', 'reportMode': True},
                 'pivotAssignments': [
                     {'bucketId': 'axis', 'dataRoleType': 'Grouping', 'name': 'Product', 'id': 'financials[Product]'},
                     {'bucketId': 'AC', 'dataRoleType': 'Measure', 'name': ' Sales', 'customName': 'Sales'},
                     {'bucketId': 'PY', 'dataRoleType': 'Measure', 'name': 'Gross Sales', 'customName': 'Gross Sales'}]}

    def test_chart_theme_gives_an_exported_chart_the_ibcs_theme(self):
        from runtime.ibcs_charts import apply_chart_theme

        result = construct('chart-theme', {'properties': self.WATERFALL})
        self.assertEqual(result, load_round_trip(apply_chart_theme(self.WATERFALL)))
        self.assertNotEqual(result, load_round_trip(self.WATERFALL))
        with self.assertRaises(ValueError):
            construct('chart-theme', {'properties': self.WATERFALL, 'theme': 'dark'})

    def test_plan_theme_changes_the_type_and_keeps_the_other_members(self):
        exported = {'properties': {'theme': {'type': 1, 'palette': 'kept'}, 'homeLayout': {'show': True}}}
        result = construct('plan-theme', {'plan_properties': exported, 'theme': 'ibcs'})
        self.assertEqual(result['properties']['theme'], {'type': 5, 'palette': 'kept'})
        self.assertEqual(result['properties']['homeLayout'], {'show': True})
        with self.assertRaises(ValueError):
            construct('plan-theme', {'plan_properties': exported, 'theme': 'not-a-theme'})

    def test_chart_style_writes_data_labels_and_reads_back(self):
        from runtime.chart_styling import apply_chart_style, data_labels

        style = {'dataLabels': {'all': {'bold': True}}}
        result = construct('chart-style', {'properties': self.WATERFALL, 'style': style})
        self.assertEqual(result, load_round_trip(apply_chart_style(self.WATERFALL, style)))
        self.assertIsNotNone(data_labels(result))

    def test_chart_filter_audit_reports_the_visible_field_cards(self):
        from runtime.chart_filters import audit_chart_filters, ensure_chart_filters

        def field(name):
            key = 'Facts[' + name + ']'
            return {'id': key, 'sourceId': key, 'columnName': name, 'tableName': 'Facts', 'sourceType': 'PowerBI',
                    'columnType': 'Column', 'dataType': 'Double', 'dataRoleType': 'Measure', 'bucketId': 'AC',
                    'order': 0, 'customName': 'Displayed ' + name, 'aggregationType': 'sum'}

        props = {'pivotAssignments': [field('Revenue'), field('Units')]}
        ensure_chart_filters(props)
        result = construct('chart-filter-audit', {'props': props})
        self.assertEqual(result, load_round_trip(audit_chart_filters(props)))
        with self.assertRaises(ValueError):
            construct('chart-filter-audit', {'props': {'pivotAssignments': [field('Revenue')]}})


class ConsumerTypographyAndSchemaRequestKinds(unittest.TestCase):
    """Kinds for the consumer repair, font and SQL table steps the guides describe."""

    def setUp(self):
        from runtime.chart_filters import ensure_chart_filters

        self.queries = {'7': {'id': 'Qcurrent', 'sqlPk': '7', 'sourceId': 'S-current', 'name': 'Workforce', 'status': 400,
                              'meta': {'selectedMeasures': [{'id': '18446744073709551614', 'name': 'Pay', 'type': 'DOUBLE'}]}}}
        field = {'id': '7[18446744073709551614]', 'sourceId': '7[18446744073709551614]', 'queryId': '7',
                 'tableName': 'Workforce', 'columnName': 'Pay', 'sourceType': 'InfoBridge', 'columnType': 'Column',
                 'aggregationType': 'sum', 'bucketId': 'AC', 'dataRoleType': 'Measure', 'dataType': 'Double',
                 'measureGuid': 'existing-alias'}
        self.intended = {'visualType': 50, 'pivotAssignments': [field]}
        ensure_chart_filters(self.intended)
        # What an import can leave behind: the chart and its filter card agree on a wrong output ID.
        self.current = load_round_trip(self.intended)
        card = self.current['superFilterAssignments'][0]
        for assignment in (self.current['pivotAssignments'][0], card['pivotAssignments'][0]):
            assignment.update(id='7[11]', sourceId='7[11]')
        card['configuration']['sort'][0].update(id='7[11]', columnId='7[11]')

    def test_consumer_audit_checks_a_visual_against_the_current_query_catalog(self):
        report = construct('consumer-audit', {'props': self.intended, 'queries': self.queries})
        self.assertEqual(report['infoBridgeReferences'], 2)
        with self.assertRaises(ValueError):
            construct('consumer-audit', {'props': self.current, 'queries': self.queries})

    def test_import_bindings_returns_the_repaired_properties_and_the_changes(self):
        result = construct('import-bindings', {'current': self.current, 'intended': self.intended,
                                               'queries': self.queries})
        self.assertEqual(set(result), {'properties', 'changes'})
        fixed, changes = result['properties'], result['changes']
        self.assertEqual(fixed, load_round_trip(self.intended))
        self.assertEqual(len(changes), 6)
        self.assertEqual(fixed['pivotAssignments'][0]['measureGuid'], 'existing-alias')
        with self.assertRaises(ValueError):
            construct('import-bindings', {'current': self.current, 'intended': self.intended, 'queries': {}})

    def test_arial_fonts_normalizes_style_boundaries_and_leaves_data_alone(self):
        from runtime.application_typography import font_issues

        properties = {'formula': '{"fontFamily":"Consolas"}', 'pivotAssignments': [{'id': 'field'}],
                      'visualState': {'title': '{"style":"font-family: Calibri; color: red"}',
                                      'formatConfig': {'measure': {'m': [{'format': {'4': 'Calibri', '3': 'red'}, 'order': 1}]}}}}
        result = construct('arial-fonts', {'properties': properties})
        self.assertFalse(font_issues(result['visualState']))
        self.assertEqual(result['formula'], properties['formula'])
        self.assertEqual(result['visualState']['formatConfig']['measure']['m'][0]['format'], {'4': 'Arial', '3': 'red'})

    def test_sql_table_parses_a_create_table_script(self):
        sql = """CREATE TABLE [dbo].[Product] (
    [ProductID] INT NOT NULL,
    [Code] NVARCHAR(20) NOT NULL,
    [Price] DECIMAL(19,4) NOT NULL,
    CONSTRAINT [PK] PRIMARY KEY CLUSTERED ([ProductID] ASC),
    CONSTRAINT [UQ] UNIQUE NONCLUSTERED ([Code] ASC)
);"""
        table = construct('sql-table', {'sql': sql, 'schema': 'dbo', 'table': 'Product'})
        columns = {column['name']: column['dbMeta'] for column in table['columns']}
        self.assertEqual(list(columns), ['ProductID', 'Code', 'Price'])
        self.assertTrue(columns['ProductID']['isPrimaryKey'])
        self.assertTrue(columns['Code']['isUnique'])
        self.assertEqual(columns['Price']['numericScale'], 4)
        with self.assertRaises(ValueError):
            construct('sql-table', {'sql': 'CREATE TABLE [dbo].[T] ([X] GEOGRAPHY NULL);', 'schema': 'dbo', 'table': 'T'})


def load_round_trip(value):
    """The value as a command writes and reads it, so exact numbers compare in one form."""
    with tempfile.TemporaryDirectory() as folder:
        save(Path(folder) / 'value.json', value)
        return load(Path(folder) / 'value.json')


class BlendSnapshotRequestKinds(unittest.TestCase):
    """The snapshot guide's merge, patch and lookup steps, and cube catalogs, run as commands."""

    def setUp(self):
        from uuid import UUID
        self.target, self.source, self.sheet, self.partition, self.cube_measure = [str(UUID(int=n)) for n in range(1, 6)]
        path = f'sheets/{self.sheet}/visuals/{self.target}/properties.json'
        self.app = {'identities': [dict(visualId=self.target, sheetId=self.sheet),
                                   dict(visualId=self.source, measures={'units': '11'})],
                    'raw': {path: {'properties': {'pivotAssignments': [dict(id='channel', bucketId='rows')]}}}}
        self.sources = {self.source: dict(measures=['units'], rules={'channel': {'method': 'match'}})}

    def test_lookup_mapping_returns_the_rule_for_one_destination_dimension(self):
        pairs = [{'mappingColumn': 'Employee Key', 'sourceDimensionIds': ['employee']}]
        rule = construct('lookup-mapping', {'sheetType': 'semanticModel', 'tableId': 'Employee Mapping',
                                            'source_match': pairs, 'target_column': 'channel',
                                            'member_column': 'Sales Channel', 'separator': '|'})
        self.assertEqual(rule, {'method': 'mappingTable', 'mapping': {
            'sheetType': 'semanticModel', 'tableId': 'Employee Mapping', 'sourceMatch': pairs,
            'targetColumn': 'channel', 'memberColumn': 'Sales Channel', 'separator': '|'}})
        with self.assertRaisesRegex(ValueError, 'no sheet identities'):
            construct('lookup-mapping', {'sheetType': 'semanticModel', 'tableId': 'Employee Mapping',
                                         'sheetId': self.sheet, 'source_match': pairs,
                                         'target_column': 'channel', 'member_column': 'Sales Channel'})

    def test_snapshot_merge_replaces_the_edited_mapping_and_keeps_the_rest(self):
        from copy import deepcopy
        from runtime.blend import planning_blend_from_visuals
        from runtime.blend_snapshot import merge_snapshot

        existing = planning_blend_from_visuals('Units', 'bm_units', self.app, self.target, self.sources, order=0)[0]
        edited = deepcopy(existing['dimensionMappings'][0]['mappings'][0])
        edited['sources'][0]['dimensions'][0]['method'] = 'repeat'
        edits = dict(schemaVersion=1, blendMeasures=[],
                     dimensionMappings=[dict(targetVisualId=self.target, mappings=[edited])])
        merged = construct('blend-snapshot-merge', {'existing': existing, 'edits': edits})
        self.assertEqual(merged, load_round_trip(merge_snapshot(existing, edits)))
        self.assertEqual(merged['blendMeasures'], load_round_trip(existing['blendMeasures']))
        self.assertEqual(merged['dimensionMappings'][0]['mappings'][0]['sources'][0]['dimensions'][0]['method'], 'repeat')

    def test_definition_patch_replaces_one_part_and_refuses_a_stale_hash(self):
        from runtime.codec import parts, sha, unpack

        envelope = build_application(load(ROOT / 'assets/fixtures/model.json'),
                                     load(ROOT / 'assets/fixtures/finance-spec.json'))['envelope']
        before = parts(envelope)
        changed = unpack(envelope)['planProperties.json']
        changed['properties']['workloadLevelVariables'] = [{'name': 'patched by test'}]
        request = {'envelope': envelope, 'changes': {'planProperties.json': changed},
                   'expected_hashes': {'planProperties.json': sha(before['planProperties.json'])}}
        patched = construct('definition-patch', request)
        self.assertEqual(unpack(patched)['planProperties.json']['properties']['workloadLevelVariables'],
                         [{'name': 'patched by test'}])
        after = parts(patched)
        self.assertEqual({k: v for k, v in after.items() if k != 'planProperties.json'},
                         {k: v for k, v in before.items() if k != 'planProperties.json'})
        request['expected_hashes'] = {'planProperties.json': 'not-the-exported-hash'}
        with self.assertRaisesRegex(ValueError, 'Stale baseline'):
            construct('definition-patch', request)

    def test_blend_from_visuals_passes_a_cube_catalog_through(self):
        self.app['raw']['cube/cube.json'] = dict(
            cubePartitions=[dict(recordGuid=self.partition)], cubePartitionMeasures=[dict(recordGuid=self.cube_measure)],
            cubePartitionMeasureMappings=[dict(cubePartition_RefId=self.partition,
                                               cubePartitionMeasure_RefId=self.cube_measure)])
        self.sources[self.partition] = dict(sourceType='cube', measures=[self.cube_measure], rules={
            'channel': dict(method='byMeasure', measureToMember={self.cube_measure: 'Stores'})})
        request = {'name': 'Units', 'blend_id': 'bm_units', 'target_visual_id': self.target,
                   'sources_by_visual': self.sources, 'order': 0,
                   'cube_catalog': {self.partition: {'foreign': self.target}}}
        with self.assertRaisesRegex(ValueError, 'does not belong to the selected partition'):
            construct('blend-from-visuals', request, authored=self.app)

    def test_snapshot_preflight_readback_and_stage_checks_run_as_commands(self):
        from copy import deepcopy
        from runtime.blend import planning_blend_from_visuals
        from runtime.blend_snapshot import PATH

        part = planning_blend_from_visuals('Units', 'bm_units', self.app, self.target, self.sources, order=0)[0]
        self.assertEqual(construct('blend-snapshot-check', {'part': part}), {'passed': True})
        rule = part['dimensionMappings'][0]['mappings'][0]['sources'][0]['dimensions'][0]
        rule.update(method='attribute', attribute=dict(table='Month', column='[Month[Calendar]]~||~Month[Quarter]'))
        with self.assertRaisesRegex(ValueError, 'Blend attribute'):
            construct('blend-snapshot-check', {'part': part})
        self.assertEqual(construct('blend-snapshot-check', {'part': part, 'baseline': deepcopy(part)}), {'passed': True})

        saved = deepcopy(part)
        for source in saved['blendMeasures'][0]['sources']:
            source['sourceType'] = {'planning': 10, 'cube': 20}[source['sourceType']]
        self.assertEqual(construct('blend-snapshot-verify', {'expected': {PATH: part}, 'actual': {PATH: saved}}),
                         {'definitions': 1, 'targets': 1, 'mappings': 1})
        self.assertFalse(construct('blend-snapshot-verify', {'expected': {}, 'actual': {PATH: part}})['compared'])
        saved['dimensionMappings'][0]['mappings'][0]['valid'] = not saved['dimensionMappings'][0]['mappings'][0]['valid']
        with self.assertRaisesRegex(ValueError, 'readback differs'):
            construct('blend-snapshot-verify', {'expected': {PATH: part}, 'actual': {PATH: saved}})

        self.assertEqual(construct('blend-stage-check', {'result': {'body': {}}}), {'passed': True})
        with self.assertRaisesRegex(ValueError, 'Partial ALM result for Plan plan-1: blendImportFailed'):
            construct('blend-stage-check', {'result': {'body': {'jobResult': {'blendImportFailed': True}}},
                                            'plan': 'plan-1'})


class ReviewAndBindingKinds(unittest.TestCase):
    """Chart description, the recipe catalog, native capture audits and registered measures run as commands."""

    def test_chart_describe_and_recipe_catalog(self):
        properties = {'chartType': 'STACKED_COLUMN_VERTICAL', 'visualState': {'chartType': 'STACKED_COLUMN_VERTICAL'},
                      'pivotAssignments': [{'bucketId': 'AC', 'name': 'Actual'}]}
        described = construct('chart-describe', {'properties': properties})
        self.assertEqual((described['chartType'], described['theme'], described['buckets']),
                         ('STACKED_COLUMN_VERTICAL', 'plan', {'AC': ['Actual']}))
        self.assertIn('C01', described['recipes'])
        catalog = construct('chart-recipes', {})
        self.assertEqual(catalog['C01']['requiredBuckets']['STACKED_COLUMN_VERTICAL'], ['axis', 'AC', 'PL', 'FC', 'stack'])

    def test_native_capture_audit_refuses_label_only_measures(self):
        page = {'payload': {'visuals': [{'id': '7', 'properties': {'properties': {
            'visualState': {'manage_measures': [{'id': '22'}]}}}}]}}
        capture = {'bookmarkVisualMeta': {'7': {'manage_measures': [{'label': 'Revenue'}]}}}
        with self.assertRaisesRegex(ValueError, 'native measure IDs'):
            construct('native-capture-audit', {'capture': capture, 'page': page})
        capture['bookmarkVisualMeta']['7']['manage_measures'][0]['id'] = '22'
        self.assertEqual(construct('native-capture-audit', {'capture': capture, 'page': page})['identityCheck'], 'passed')

    def test_registered_measure_resolves_a_sheet_output_by_origin(self):
        from runtime.measure_bindings import resolve_measure

        record = load(ROOT / 'assets/fixtures/onelake-linked-values.json')['sourceRecord']
        record['columnMeta']['measure_type'] = {'DataInput': {}}
        properties = {'pivotAssignments': [], 'visualState': {
            'manage_measures': [{'id': record['measureGuid']}], 'rowDimensions': [], 'columnDimensions': []}}
        owner = {'visualId': '1', 'name': 'Planning 1', 'columns': [record], 'properties': properties}
        direct = resolve_measure({'sourceType': 'Visual', 'visualId': '1', 'sourceMeasureGuid': record['measureGuid']},
                                 sheets=[owner])
        request = {'properties': properties, 'record': record, 'visual_id': '1', 'sheet_name': 'Planning 1', 'model': {}}
        self.assertEqual(construct('registered-measure', request), load_round_trip(direct))
        # A record that names another owner visual is refused, never re-homed.
        with self.assertRaises(ValueError):
            construct('registered-measure', dict(request, record={**record, 'visualId': '2'}))


if __name__ == '__main__':
    unittest.main()
