"""A PowerTable source must name its schema, table, database, host and connection."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts'))  # runtime/ importable under unittest and pytest
import unittest
from pathlib import Path

from runtime.codec import load, pack, unpack
from runtime.construct import build
from runtime.powertable_factory import add_table_to_definition, table_from_request
from runtime.validate import validate_plan
from test_powertable_defaults import prefix_of, request

ROOT = Path(__file__).resolve().parents[1]


class PowerTableSourceLocation(unittest.TestCase):
    def definition(self):
        base = build(load(ROOT / 'assets/fixtures/model.json'), load(ROOT / 'assets/fixtures/capacity-spec.json'))['raw']
        sheet, new, _ = table_from_request(request())
        return unpack(add_table_to_definition(pack(base), sheet, new))

    def test_a_complete_source_validates(self):
        self.assertEqual(validate_plan(self.definition())['sheets'], 2)

    def test_each_missing_or_blank_location_field_is_refused(self):
        for key in ('schemaName', 'tableName', 'dbName', 'dbHost', 'connectionId'):
            for value in (None, '  '):
                raw = self.definition()
                source = raw[prefix_of(raw) + 'source.json']['source']
                if value is None:
                    source.pop(key)
                else:
                    source[key] = value
                with self.subTest(key=key, value=value), \
                        self.assertRaisesRegex(ValueError, 'PowerTable source requires ' + key):
                    validate_plan(raw)


if __name__ == '__main__':
    unittest.main()
