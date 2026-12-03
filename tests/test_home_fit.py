import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts'))  # runtime/ importable under unittest and pytest
import copy, math, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from runtime.surfaces import home_item, home_layout, lexical
from runtime.home_fit import (audit_home_fit, home_content_matches, place_home, published_home,
                                readable_home_layout, require_published_home)
from runtime.codec import dumps, load, loads, pack, save, unpack
from runtime.planning_presentation import build_application
from runtime.validate import schema_report
from runtime.workflow import compile_home

ROOT = Path(__file__).resolve().parents[1]

class HomeFitTests(unittest.TestCase):
    def setUp(self):
        self.items = [home_item('text', 'Your forecast assumption', 'Closed periods use actuals. Open periods: COLUMN.ADDMONTH(-1) * 1.1.'),
                      home_item('text', 'Calendar coverage', 'Review available periods before editing the forecast.'),
                      home_item('preview-cards')]
        self.rows = [{'id': 'text-row', 'itemIds': [x['id'] for x in self.items[:2]], 'widths': [60, 40], 'height': 160},
                     {'id': 'cards-row', 'itemIds': [self.items[2]['id']], 'widths': [None], 'height': 260}]

    def test_observed_percentage_like_widths_rejected(self):
        with self.assertRaisesRegex(ValueError, 'pixels'):
            home_layout(self.items, self.rows)
        report = audit_home_fit({'items': self.items, 'rows': self.rows})
        self.assertFalse(report['passed'])
        self.assertIn('narrow-text', {x['code'] for x in report['issues']})

    def test_unknown_viewport_stacks_and_releases_heights(self):
        before = copy.deepcopy((self.items, self.rows))
        result = readable_home_layout(self.items, self.rows)
        self.assertEqual(result['items'], self.items)
        self.assertEqual((self.items, self.rows), before)
        self.assertEqual([r['itemIds'][0] for r in result['rows']], [x['id'] for x in self.items])
        self.assertEqual(result['rows'][0]['id'], 'text-row')
        self.assertEqual(result['rows'][-1]['id'], 'cards-row')
        self.assertEqual(len({r['id'] for r in result['rows']}), 3)
        for row in result['rows']:
            self.assertEqual(row['widths'], [None])
            self.assertIsNone(row['height'])
            self.assertIsNone(row['defaultHeightRatio'])
            self.assertNotIn('isHeightManual', row)
        self.assertEqual(audit_home_fit(result)['issues'], [])

    def test_known_width_keeps_two_flexible_columns(self):
        result = readable_home_layout(self.items, self.rows, content_width_px=1000)
        self.assertEqual(result['rows'][0]['widths'], [None, None])
        self.assertEqual(len(result['rows']), 2)
        self.assertEqual(audit_home_fit(result, 1000)['issues'], [])
        self.assertEqual(len(readable_home_layout(self.items, self.rows, content_width_px=600)['rows']), 3)

    def test_invalid_dimensions_rejected(self):
        for value in (True, False, 0, -1, math.inf, math.nan, '60%'):
            with self.subTest(value=value):
                for field in ('widths', 'height'):
                    row = {'itemIds': [self.items[0]['id']], field: [value] if field == 'widths' else value}
                    with self.assertRaises(ValueError): home_layout(self.items[:1], [row])
                with self.assertRaises(ValueError): readable_home_layout(self.items, content_width_px=value)

    def test_fixed_height_warning_is_not_rendering_certification(self):
        layout = home_layout(self.items[:1], [{'itemIds': [self.items[0]['id']], 'widths': [600], 'height': 60}])
        report = audit_home_fit(layout, 800)
        self.assertTrue(report['passed'])
        self.assertEqual(report['issues'][0]['code'], 'fixed-text-height')
        self.assertEqual(report['rendering'], 'not-tested')

    def test_overflow_and_insufficient_flexible_remainder(self):
        layout = {'items': self.items[:2], 'rows': [{'itemIds': [x['id'] for x in self.items[:2]], 'widths': [600, 600]}]}
        self.assertFalse(audit_home_fit(layout, 1000)['passed'])
        layout['rows'][0]['widths'] = [600, None]
        self.assertIn('narrow-flex-text', {x['code'] for x in audit_home_fit(layout, 800)['issues']})

    def test_workflow_uses_readable_constructor(self):
        layout = compile_home({'blocks': [{'key': 'a', 'type': 'text', 'title': 'Your forecast assumption'},
                                        {'key': 'b', 'type': 'text', 'title': 'Calendar coverage'}],
                               'rows': [{'blocks': ['a', 'b'], 'widths': [60, 40], 'height': 160}]})
        self.assertEqual(len(layout['rows']), 2)
        self.assertTrue(all(r['height'] is None and r['widths'] == [None] for r in layout['rows']))

    def test_duplicate_row_identity_rejected(self):
        with self.assertRaisesRegex(ValueError, 'row identity'):
            home_layout(self.items[:2], [{'id': 'same', 'itemIds': [x['id']]} for x in self.items[:2]])

    def test_hero_and_cards_stay_standalone(self):
        hero = home_item('header-image-text', 'Sales intelligence')
        result = readable_home_layout([hero, self.items[-1]])
        self.assertEqual(len(result['rows']), 2)
        with self.assertRaises(ValueError):
            readable_home_layout([hero, self.items[0]], [{'itemIds': [hero['id'], self.items[0]['id']]}], 1000)

class PublicHomeTransferTests(unittest.TestCase):
    def setUp(self):
        self.layout = readable_home_layout([
            home_item('text', 'Market review desk', 'Start with the regional estimates, then review the outlook.'),
            home_item('preview-cards', columns=3)])
        self.properties = {'homeLayout': {'show': True}, 'retained': 'keep'}

    def placed(self, spec=None):
        properties = copy.deepcopy(self.properties)
        place_home(properties, self.layout, {'roleId': '__everyone__', 'order': 1} if spec is None else spec)
        return properties

    def test_placement_writes_the_enabled_everyone_entry(self):
        properties = self.placed()
        roles = properties['almHomeLayout']['roles']
        self.assertEqual([role['roleId'] for role in roles], ['__everyone__'])
        self.assertTrue(roles[0]['homeLayoutEnabled'])
        self.assertEqual(roles[0]['layoutData'], self.layout)
        self.assertEqual(properties['homeLayout'], self.properties['homeLayout'])
        self.assertEqual(properties['retained'], 'keep')
        self.assertEqual(published_home({'planProperties.json': {'properties': properties}}), self.layout)

    def test_the_authored_layout_is_copied_into_the_definition(self):
        roles = self.placed()['almHomeLayout']['roles']
        self.assertIsNot(roles[0]['layoutData'], self.layout)
        self.assertIsNot(roles[0]['layoutData']['rows'], self.layout['rows'])

    def test_a_second_role_or_a_foreign_entry_is_refused(self):
        for roles in ([None], [{'roleId': 'finance-team'}], [{'roleId': '__everyone__'}] * 2,
                      [{'roleId': '__everyone__', 'layoutData': 'opaque'}]):
            properties = {'almHomeLayout': {'roles': roles}}
            with self.subTest(roles=roles), self.assertRaisesRegex(ValueError, 'almHomeLayout'):
                place_home(properties, self.layout, {})
        # An export declaring no role entry still receives the Everyone layout.
        self.assertTrue(place_home({'almHomeLayout': {'roles': []}}, self.layout, {}))
        self.assertTrue(place_home({}, self.layout, {}))
        self.assertFalse(place_home({'almHomeLayout': {'roles': [{'roleId': 'finance-team'}]}},
                                    self.layout, {'roleId': 'finance-team'}))

    def test_a_malformed_transfer_object_is_refused(self):
        for transfer in ('opaque', [], {'roles': {}}, {'roles': None}):
            with self.subTest(transfer=transfer), self.assertRaisesRegex(ValueError, 'roles list'):
                place_home({'almHomeLayout': transfer}, self.layout, {})

    def test_an_existing_everyone_entry_is_updated_in_place(self):
        entry = {'roleId': '__everyone__', 'homeLayoutEnabled': False, 'layoutData': {'items': [], 'rows': []},
                 'retained': 'keep'}
        properties = {'almHomeLayout': {'roles': [entry]}}
        self.assertTrue(place_home(properties, self.layout, {}))
        roles = properties['almHomeLayout']['roles']
        self.assertEqual(len(roles), 1)
        self.assertIs(roles[0], entry)
        self.assertEqual((entry['homeLayoutEnabled'], entry['layoutData'], entry['retained']),
                         (True, self.layout, 'keep'))

    def test_only_the_everyone_role_at_priority_one_transfers(self):
        for spec in ({'roleId': 'finance-team'}, {'order': 2}, {'order': '1'}, {'order': True}):
            properties = copy.deepcopy(self.properties)
            with self.subTest(spec=spec):
                self.assertFalse(place_home(properties, self.layout, spec))
                self.assertNotIn('almHomeLayout', properties)

    def test_a_layout_without_item_or_row_lists_is_refused(self):
        for layout in (None, {'items': []}, {'rows': []}):
            with self.subTest(layout=layout), self.assertRaisesRegex(ValueError, 'item and row lists'):
                place_home({}, layout, {})

    def test_readback_reports_a_published_layout_or_nothing(self):
        self.assertIsNone(published_home({}))
        self.assertIsNone(published_home({'planProperties.json': {'properties': self.properties}}))
        for entry in ({'roleId': '__everyone__'},
                      {'roleId': '__everyone__', 'homeLayoutEnabled': False, 'layoutData': self.layout},
                      {'roleId': '__everyone__', 'homeLayoutEnabled': True, 'layoutData': []}):
            raw = {'planProperties.json': {'properties': {'almHomeLayout': {'roles': [entry]}}}}
            with self.subTest(entry=sorted(entry)):
                self.assertIsNone(published_home(raw))
                with self.assertRaisesRegex(ValueError, 'does not carry the authored'):
                    require_published_home(self.layout, raw, 'Market review')

    def test_readback_requires_the_layout_that_was_authored(self):
        raw = {'planProperties.json': {'properties': self.placed()}}
        evidence = require_published_home(self.layout, raw, 'Market review')
        self.assertEqual(evidence['status'], 'passed-definition-home-content')
        self.assertEqual(evidence['source'], 'definition-read')
        self.assertEqual(evidence['rendering'], 'not-tested')
        for other in (None, {'items': [], 'rows': []},
                      {**self.layout, 'rows': [dict(self.layout['rows'][0], height=400)]}):
            with self.subTest(layout=other), self.assertRaisesRegex(ValueError, 'does not carry the authored'):
                require_published_home(other, raw, 'Market review')

    def built(self):
        return build_application(load(ROOT / 'assets/fixtures/context-dashboard-model.json'),
                                {**load(ROOT / 'assets/fixtures/context-dashboard-spec.json'), 'profile':'application-baseline'})

    def test_the_authored_home_lands_in_the_published_definition(self):
        built = self.built()
        roles = built['raw']['planProperties.json']['properties']['almHomeLayout']['roles']
        self.assertEqual([role['roleId'] for role in roles], ['__everyone__'])
        self.assertEqual(roles[0]['layoutData'], built['home'])
        self.assertEqual(published_home(built['raw']), built['home'])
        self.assertEqual(built['defaultsCheck']['homeContent'], 'passed-in-definition')

    def test_the_saved_read_comparison_is_on_values_not_number_forms(self):
        # A saved export decodes exact numbers as Decimal while an authored layout holds floats, and a
        # --home file can carry either. Geometry reaches no compiled layout today, so a form-sensitive
        # comparison would quietly report a layout the target kept as lost.
        authored = {'items': [], 'rows': [{'id': 'r1', 'itemIds': [], 'widths': [333.3, 666.7], 'height': 120.5}]}
        saved = {'planProperties.json': {'properties': {'almHomeLayout': {'roles': [
            {'roleId': '__everyone__', 'homeLayoutEnabled': True, 'layoutData': loads(dumps(authored))}]}}}}
        self.assertTrue(home_content_matches(saved, authored))
        moved = {'items': [], 'rows': [{'id': 'r1', 'itemIds': [], 'widths': [333.3, 666.7], 'height': 121}]}
        self.assertFalse(home_content_matches(saved, moved))
        built = self.built()
        self.assertTrue(home_content_matches(unpack(pack(built['raw'])), built['home']))

    def test_a_definition_carrying_a_different_layout_fails_the_default_check(self):
        from runtime.application_defaults import check_application_defaults
        built = self.built()
        self.assertTrue(home_content_matches(built['raw'], built['home']))
        published_home(built['raw'])['rows'][0]['height'] = 400
        self.assertFalse(home_content_matches(built['raw'], built['home']))
        with self.assertRaisesRegex(ValueError, 'differs from the authored layout'):
            check_application_defaults(built['raw'], built['home'])

    def test_the_transfer_reads_as_a_reviewed_native_extension(self):
        built = self.built()
        rows = [row for row in schema_report(built['raw']) if row['path'] == 'planProperties.json']
        self.assertEqual([row['status'] for row in rows], ['passed-native-extension'])
        self.assertIn('almHomeLayout', rows[0]['reason'])
        # An export carrying the richer homeLayout object is a native form too, not a conflict.
        built['raw']['planProperties.json']['properties']['homeLayout'] = {'show': True, 'layoutOrder': 1}
        rows = [row for row in schema_report(built['raw']) if row['path'] == 'planProperties.json']
        self.assertEqual([row['status'] for row in rows], ['passed-native-extension'])
        self.assertIn('homeLayout', rows[0]['reason'])
        self.assertEqual(built['raw']['planProperties.json']['properties']['homeLayout'],
                         {'show': True, 'layoutOrder': 1})

class PublicHomeCommandTests(unittest.TestCase):
    def test_audit_definition_confirms_a_saved_home_layout(self):
        from contextlib import redirect_stdout
        from io import StringIO
        from plan import main
        built = build_application(load(ROOT / 'assets/fixtures/context-dashboard-model.json'),
                                 {**load(ROOT / 'assets/fixtures/context-dashboard-spec.json'), 'profile':'application-baseline'})
        with tempfile.TemporaryDirectory() as run:
            root = Path(run)
            save(root / 'raw.json', built['raw'])
            save(root / 'home.json', built['home'])
            base = ['scripts/plan.py', 'audit-definition', str(root / 'raw.json'), '--out', str(root / 'audit.json')]
            with patch.object(sys, 'argv', base + ['--home', str(root / 'home.json')]), redirect_stdout(StringIO()):
                main()
            self.assertEqual(load(root / 'audit.json')['everyoneHome']['status'], 'passed-definition-home-content')

            edited = copy.deepcopy(built['home'])
            next(item for item in edited['items'] if item['type'] == 'text')['instanceState']['text']['title'] = \
                lexical('Rewritten somewhere else')
            save(root / 'other.json', edited)
            with patch.object(sys, 'argv', base + ['--home', str(root / 'other.json')]), \
                    redirect_stdout(StringIO()), self.assertRaisesRegex(ValueError, 'does not carry the authored'):
                main()

            with patch.object(sys, 'argv', base), redirect_stdout(StringIO()):
                main()
            self.assertNotIn('everyoneHome', load(root / 'audit.json'))

if __name__ == '__main__': unittest.main()
