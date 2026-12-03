"""Exercise the date-authoring guide through discovery and a real planning build."""
import unittest
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts'))  # runtime/ importable under unittest and pytest
from pathlib import Path

from runtime.codec import load, pack, unpack
from runtime.discovery import discover, render
from runtime.input_factories import formula_create
from runtime.planning_presentation import build_application
from runtime.validate import validate_plan


ROOT = Path(__file__).resolve().parents[1]


class PlanningDateFormulas(unittest.TestCase):
    def test_business_wording_selects_a_constructible_formula(self):
        cases = [
            ('Raise the reserve by 8% each month.', 'COLUMN.ADDMONTH(-1) * 1.08'),
            ('Trim the annual target by 4 percent every year.', 'COLUMN.ADDYEAR(-1) * 0.96'),
            ("Set the stipend 10% higher than last month's base pay.", 'VALUEAT(M_402, "-1M") * 1.1'),
            ("Price these deliveries at last quarter's tariff.", 'M_401 * VALUEAT(M_402, "-1Q")'),
            ('Show turbidity from the previous day.', 'VALUEAT(M_402, "-1D")'),
            ('Show how far the new price is above or below the price set in Feb 2026.',
             'M_403 - VALUEAT(M_402, DATE(2026, 2, 1))'),
            ('At each milestone, total the hours from the first through the current milestone.',
             'SUM(SELECT(M_404, 1, COLUMN.LEAFINDEX))'),
            ('Across our ordered checkpoints show the highest pressure so far.',
             'MAX(SELECT(M_404, 1, COLUMN.LEAFINDEX))'),
            ('Give the running mean clearance at each gate.', 'AVERAGE(SELECT(M_404, 1, COLUMN.LEAFINDEX))'),
        ]
        bindings = {'quantity': '401', 'source': '402', 'current': '403', 'measure': '404'}
        for prompt, expected in cases:
            with self.subTest(prompt=prompt):
                result = discover(prompt)
                route = result['modules'][0]
                self.assertEqual(route['id'], 'FORMULAS')
                pattern = route['formulaPattern']
                self.assertIn(pattern, render(result))
                payload = formula_create('901', 'Test output', pattern, bindings)
                self.assertEqual(payload['columnMeta']['measure_type']['Formula']['formula'], expected)

    def test_search_preserves_other_workflows_and_underdetermined_inputs(self):
        for prompt in ('rolling forecast with editable open periods', 'move the page navigator',
                       'format the cumulative total for each stage', 'average costs over the last three months',
                       'increase our operating target by 5%', 'set the budget to 5% of last month'):
            with self.subTest(prompt=prompt):
                self.assertFalse(any('formulaPattern' in m for m in discover(prompt)['modules']))
        self.assertIn('ROLLING-FORECAST', [m['id'] for m in discover('rolling forecast with editable open periods')['modules'][:3]])
        self.assertEqual(discover('Average repair hours over the last three months')['modules'][0]['id'],
                         'TIME-INTELLIGENCE')
        self.assertEqual(discover('Reorder the milestone columns and put the total first')['modules'][0]['id'],
                         'SHEET-LAYOUT')
        self.assertNotIn('formulaPattern', discover('grow 5% each month', module='LINKED-VALUES')['modules'][0])

    def test_formula_measure_intents_surface_rules_examples_and_constructor(self):
        for prompt in ('create a formula measure', 'grow the prior month by 10%',
                       'COLUMN.ADDMONTH(-1)', 'COLUMN.ADDQUARTER', 'COLUMN.ADDYEAR',
                       'running total through the current leaf index'):
            with self.subTest(prompt=prompt):
                route = discover(prompt)['modules'][0]
                self.assertEqual(route['id'], 'FORMULAS')
                self.assertTrue({'planning-date-formulas.md', 'planning-date-period-lookups.md'}
                                <= {guide['file'] for guide in route['guides']})
                self.assertIn('formula', {operation['id'] for operation in route['operations']})
        self.assertEqual(discover('forecast open period COLUMN.ADDMONTH')['modules'][0]['id'], 'ROLLING-FORECAST')

    def test_business_prompts_discover_the_bundled_guide(self):
        for prompt in ('use previous period price', 'MOVINGAVERAGE', 'date-based eligibility',
                       'SELECT.BYDATE', 'PERIOD_RANGE', 'VALUEAT', 'hidden helper measure'):
            with self.subTest(prompt=prompt):
                route = discover(prompt)['modules'][0]
                self.assertEqual(route['id'], 'TIME-INTELLIGENCE')
                self.assertIn('planning-date-formulas.md', [g['file'] for g in route['guides']])

    def test_unsupported_relationships_defer_to_normal_discovery(self):
        from runtime.formula_intent import match_formula
        for prompt in ('Increase or reduce the reserve by 8% each month.',
                       'Raise the rate by 5% from the previous day.',
                       'Compare last month\u2019s price with last year\u2019s price.',
                       'Show the schedule for the previous month.',
                       'Set the target from last month.',
                       'Show the running total and average of hours across ordered checkpoints.'):
            with self.subTest(prompt=prompt):
                self.assertIsNone(match_formula(prompt))
                self.assertFalse(any('formulaPattern' in m for m in discover(prompt)['modules']))
        self.assertEqual(match_formula('Show the cumulative hours in each milestone column.'),
                         'SUM(SELECT(${measure}, 1, COLUMN.LEAFINDEX))')

    def test_compiled_helper_is_hidden_and_used_by_both_visible_outputs(self):
        spec = load(ROOT/'assets'/'examples/date-formulas/dated-pricing.json')
        build = build_application(load(ROOT/'assets'/'fixtures/model.json'), spec)
        raw = unpack(pack(build['raw']))
        validate_plan(raw)
        owner, = build['identities']
        prefix = f"sheets/{owner['sheetId']}/visuals/{owner['visualId']}/"
        state = raw[prefix+'properties.json']['properties']['visualState']
        display = {entry['id']: entry['visible'] for entry in state['manage_measures']}
        records = raw[prefix+'dataInput.json']['columns']
        formulas = {record['measureGuid']: record['columnMeta']['measure_type']['Formula']['formula']
                    for record in records if 'Formula' in record['columnMeta']['measure_type']}
        ids = owner['measures']
        self.assertFalse(display[ids['priorPrice']])
        self.assertTrue(display[ids['revenue']])
        self.assertTrue(display[ids['change']])
        self.assertEqual(formulas[ids['priorPrice']], f'VALUEAT(M_{ids["price"]}, "-1M")')
        self.assertEqual(formulas[ids['revenue']], f'M_{ids["qty"]} * M_{ids["priorPrice"]}')
        self.assertEqual(formulas[ids['change']], f'M_{ids["price"]} - M_{ids["priorPrice"]}')
