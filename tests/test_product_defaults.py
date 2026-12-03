"""A request that does not name the application-baseline profile is built as it is declared."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

from runtime.application_defaults import PROFILE, baseline_requested, home_defaults
from runtime.application_typography import product_font
from runtime.codec import dumps, load, loads
from runtime.navigator_defaults import require_complete_defaults
from runtime.planning_presentation import build_application
from runtime.validate import require_public_schema_acceptance, validate_plan

FIXTURES = ROOT / 'assets/fixtures'
PRODUCT_GRID_FONT = load(FIXTURES / 'matrix-global-defaults.json')['fontFamily']


def finance(**extra):
    return {**load(FIXTURES / 'finance-spec.json'), **extra}


def with_dashboard(**page):
    spec = load(FIXTURES / 'context-dashboard-spec.json')
    spec['dashboards'][0].update(page)
    return load(FIXTURES / 'context-dashboard-model.json'), spec


def visual_properties(raw):
    return [part['properties'] for name, part in raw.items() if name.endswith('/properties.json')]


def strings(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)
    elif isinstance(value, str):
        yield value


def font_families(value):
    if isinstance(value, dict):
        found = {value['fontFamily']} if 'fontFamily' in value else set()
        return found.union(*(font_families(item) for key, item in value.items() if key != 'fontFamily'))
    if isinstance(value, list):
        return set().union(*(font_families(item) for item in value))
    return set()


def navigators(raw):
    return [p for p in visual_properties(raw) if 'navigatorState' in p.get('visualState', {})]


class BuildWithoutTheProfile(unittest.TestCase):
    def test_the_request_is_built_as_declared(self):
        built = build_application(load(FIXTURES / 'model.json'), finance())
        raw = built['raw']
        sheets = raw['definition.json']['sheets']
        self.assertEqual({sheet['sheetType'] for sheet in sheets}, {'PLANNING'})
        self.assertEqual([sheet['isHidden'] for sheet in sheets], [False] * 4)
        # No Home is authored and its visibility is left to the product, so the Plan properties
        # hold nothing outside the public schema.
        for absent in ('home', 'homeSpec', 'defaultsCheck', 'presentationCheck'):
            self.assertNotIn(absent, built)
        properties = raw['planProperties.json']['properties']
        self.assertNotIn('homeLayout', properties)
        self.assertNotIn('almHomeLayout', properties)
        report = {entry['path']: entry['status'] for entry in require_public_schema_acceptance(raw)}
        self.assertEqual(report['planProperties.json'], 'passed-public-schema')
        validate_plan(raw)
        self.assertEqual(built['importContract']['status'], 'passed')
        self.assertEqual(navigators(raw), [])

    def test_no_text_is_set_in_arial_and_grids_take_the_product_font(self):
        raw = build_application(load(FIXTURES / 'model.json'), finance())['raw']
        # The product's own font stack names arial as a fallback; nothing else may.
        self.assertEqual([text[:80] for text in strings(raw) if 'arial' in text.replace(PRODUCT_GRID_FONT, '').lower()], [])
        grids = [p['visualState'] for p in visual_properties(raw) if 'manage_measures' in p['visualState']]
        self.assertEqual(len(grids), 4)
        for state in grids:
            self.assertEqual(state['globalStyles']['fontFamily'], PRODUCT_GRID_FONT)
            for entries in state['formatConfig']['measure'].values():
                self.assertTrue(all('4' not in entry['format'] for entry in entries))

    def test_naming_the_profile_adds_the_baseline(self):
        built = build_application(load(FIXTURES / 'model.json'), finance(profile=PROFILE))
        kinds = [sheet['sheetType'] for sheet in built['raw']['definition.json']['sheets']]
        self.assertEqual((kinds.count('PLANNING'), kinds.count('REPORTING')), (4, 4))
        self.assertTrue(built['raw']['planProperties.json']['properties']['homeLayout']['show'])
        self.assertEqual(built['defaultsCheck']['typography']['font'], 'Arial')
        self.assertEqual(len(navigators(built['raw'])), 4)

    def test_another_profile_name_is_refused(self):
        self.assertFalse(baseline_requested({}))
        self.assertTrue(baseline_requested({'profile': PROFILE}))
        for request in ({'profile': 'house'}, {'profile': True}, {'profile': ''}):
            with self.subTest(request=request), self.assertRaisesRegex(ValueError, 'Unknown profile'):
                baseline_requested(request)
        with self.assertRaisesRegex(ValueError, 'Unknown profile'):
            build_application(load(FIXTURES / 'model.json'), finance(profile='house'))

    def test_a_declared_dashboard_carries_a_navigator_only_when_it_asks(self):
        for layout in ('left-rail', 'stacked'):
            for slicers in (True, False):
                changes = {'layout': layout, **({} if slicers else {'slicers': []})}
                with self.subTest(layout=layout, slicers=slicers):
                    model, spec = with_dashboard(**changes)
                    plain = build_application(model, spec)
                    self.assertEqual(navigators(plain['raw']), [])
                    self.assertNotIn('navigator', plain['dashboardIdentities'][0]['layout']['rectangles'])
                    validate_plan(plain['raw'])
                    model, spec = with_dashboard(navigator=True, **changes)
                    asked = build_application(model, spec)
                    self.assertEqual(len(navigators(asked['raw'])), 1)
                    # The navigator's render defaults stay complete, in the product's own font.
                    state = navigators(asked['raw'])[0]['visualState']['navigatorState']
                    require_complete_defaults(state)
                    self.assertEqual(font_families(state), {PRODUCT_GRID_FONT})
                    validate_plan(asked['raw'])
                    self.assertIn('navigator', asked['dashboardIdentities'][0]['layout']['rectangles'])
                    # Without the navigator band the grid starts higher on the same canvas width.
                    self.assertLess(plain['dashboardIdentities'][0]['layout']['rectangles']['grid']['y'],
                                    asked['dashboardIdentities'][0]['layout']['rectangles']['grid']['y'] + 1)
        model, spec = with_dashboard(navigator='yes')
        with self.assertRaisesRegex(ValueError, 'true or false'):
            build_application(model, spec)

    def test_the_baseline_refuses_a_dashboard_that_declines_its_navigator(self):
        model, spec = with_dashboard(navigator=False)
        with self.assertRaisesRegex(ValueError, 'Page Navigator'):
            build_application(model, {**spec, 'profile': PROFILE})

    def test_an_authored_home_keeps_the_blocks_it_declares(self):
        home = {'blocks': [{'key': 'intro', 'type': 'text', 'title': 'Welcome', 'description': 'Start with Workforce.'}]}
        built = build_application(load(FIXTURES / 'model.json'), finance(home=home))
        self.assertEqual(len(built['home']['items']), 1)
        self.assertEqual(built['homeSpec']['rows'], [{'blocks': ['intro']}])
        properties = built['raw']['planProperties.json']['properties']
        self.assertEqual(properties['homeLayout'], {'show': True})
        self.assertTrue(properties['almHomeLayout']['roles'][0]['homeLayoutEnabled'])
        self.assertEqual([text for text in strings(built['home']) if 'arial' in text.lower()], [])
        # A hidden Home is the author's choice here; only the baseline insists on a visible one.
        hidden = build_application(load(FIXTURES / 'model.json'), finance(home={**home, 'show': False}))
        self.assertEqual(hidden['raw']['planProperties.json']['properties']['homeLayout'], {'show': False})
        with self.assertRaisesRegex(ValueError, 'cannot be hidden'):
            home_defaults(finance(home={**home, 'show': False}))

    def test_the_build_command_saves_only_the_parts_it_produced(self):
        import plan

        with tempfile.TemporaryDirectory() as folder:
            argv = ['plan.py', 'build', '--model', str(FIXTURES / 'model.json'),
                    '--spec', str(FIXTURES / 'finance-spec.json'), '--out', folder]
            with patch.object(sys, 'argv', argv), contextlib.redirect_stdout(io.StringIO()):
                plan.main()
            written = {path.name for path in Path(folder).iterdir()}
            self.assertLessEqual({'raw.json', 'envelope.json', 'validation.json', 'importContract.json'}, written)
            self.assertEqual(written & {'home.json', 'homeSpec.json', 'defaultsCheck.json', 'presentationCheck.json'}, set())
            self.assertEqual(json.loads((Path(folder) / 'validation.json').read_text())['invariants']['sheets'], 4)


class ProductFont(unittest.TestCase):
    def test_arial_is_removed_at_each_style_boundary(self):
        nested = dumps({'root': {'style': 'font-family: Arial;', 'fontFamily': 'Arial', 'text': 'keep'}})
        value = {'visualState': {
            'displaySettings': {'fontFamily': 'Arial', 'hideBlank': True},
            'formatConfig': {'measure': {'m': [{'format': {'4': 'Arial', '3': '#111111'}, 'order': 0}]}},
            'content': '<p style="font-family:Arial;color:#24364B">Title</p><span style="font-family: Arial">x</span>',
            'text': nested,
            'title': 'Arial is only a word here'}}
        out = product_font(value)['visualState']
        self.assertEqual(out['displaySettings'], {'hideBlank': True})
        self.assertEqual(out['formatConfig']['measure']['m'][0]['format'], {'3': '#111111'})
        self.assertEqual(out['content'], '<p style="color:#24364B">Title</p><span>x</span>')
        self.assertEqual(loads(out['text']), {'root': {'style': '', 'text': 'keep'}})
        self.assertEqual(out['title'], 'Arial is only a word here')
        # The input is left as it was.
        self.assertEqual(value['visualState']['displaySettings']['fontFamily'], 'Arial')

    def test_another_font_and_unreadable_text_are_left_alone(self):
        value = {'visualState': {'fontFamily': 'Georgia', 'style': 'font-family: Georgia;', 'text': '{not json',
                                 'formatConfig': {'measure': {'m': [{'format': {'4': 'Georgia'}, 'order': 0}]}}}}
        self.assertEqual(product_font(value), value)

    def test_a_navigator_keeps_a_family_in_the_product_font(self):
        value = {'visualState': {'navigatorState': {'style': {'DEFAULT': {'shapeState': {'text': {'fontFamily': 'Arial'}}}}},
                                 'title': {'fontFamily': 'Arial'}}}
        out = product_font(value)['visualState']
        self.assertEqual(out['navigatorState']['style']['DEFAULT']['shapeState']['text'], {'fontFamily': PRODUCT_GRID_FONT})
        self.assertEqual(out['title'], {})

    def test_a_planning_grid_states_the_product_font(self):
        grid = {'visualState': {'manage_measures': [], 'globalStyles': {'fontFamily': 'Arial', 'fontSize': '12'}}}
        self.assertEqual(product_font(grid)['visualState']['globalStyles'],
                         {'fontSize': '12', 'fontFamily': PRODUCT_GRID_FONT})
        kept = {'visualState': {'manage_measures': [], 'globalStyles': {'fontFamily': 'Georgia'}}}
        self.assertEqual(product_font(kept), kept)


class ProfiledRecipes(unittest.TestCase):
    def test_every_recipe_carries_the_profile(self):
        from runtime import usecases

        for entry in usecases.catalog():
            with self.subTest(recipe=entry['id']):
                self.assertEqual(usecases.recipe(entry['id'])['spec'].get('profile'), PROFILE)

    def test_a_composed_recipe_is_still_held_to_the_baseline(self):
        # The composer reads the profile from the construction's build request, so a request that
        # lost it would skip the baseline check silently. A recipe keeps it, and a missing Page
        # Navigator is refused.
        import copy
        from runtime import usecases
        from runtime.usecase_composer import compose

        case = usecases.recipe('01-sales-targets')
        native = {m['source'] for s in case['spec']['sheets'] for m in s['measures'] if m['kind'] == 'Native'}
        fields = []
        for key in usecases.field_requirements(case):
            table, column = key.split('[', 1)
            column = column[:-1]
            numeric = column in ('Year', 'Quarter', 'MonthNumber') or column.endswith(('ID', 'Key'))
            fields.append({'id': key, 'tableName': table, 'columnName': column,
                           'columnType': 'Measure' if key in native else 'Column',
                           'dataType': 'Double' if key in native else 'Int64' if numeric else 'String'})
        model = {'reference': load(FIXTURES / 'model.json')['reference'], 'fields': fields}
        with tempfile.TemporaryDirectory() as run:
            base, case, _ = usecases.prepare(case, model, run, 'Offline baseline check')
        self.assertEqual(compose(case, base)['buildRequest']['profile'], PROFILE)
        broken = copy.deepcopy(base)
        raw = broken['raw']
        for sheet in raw['definition.json']['sheets']:
            for visual in list(sheet.get('workloadItemEntityVisuals', [])):
                stem = f"sheets/{sheet['recordGuid']}/visuals/{visual['visualId']}/"
                if 'navigatorState' in raw.get(stem + 'properties.json', {}).get('properties', {}).get('visualState', {}):
                    sheet['workloadItemEntityVisuals'].remove(visual)
                    for name in [name for name in raw if name.startswith(stem)]:
                        del raw[name]
        with self.assertRaisesRegex(ValueError, 'Page Navigator'):
            compose(case, broken)


if __name__ == '__main__':
    unittest.main()
