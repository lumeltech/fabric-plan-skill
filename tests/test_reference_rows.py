"""`plan.py reference --rows` prints only the worked-case rows a task needs."""
import sys, pathlib; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / 'scripts'))  # runtime/ importable under unittest and pytest
import contextlib
import io
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def reference(*argv):
    import plan

    with patch.object(sys, 'argv', ['scripts/plan.py', 'reference', *argv]), \
            contextlib.redirect_stdout(io.StringIO()) as out:
        plan.main()
    return out.getvalue()


class ReferenceRows(unittest.TestCase):
    def test_rows_print_the_header_and_only_the_matching_rows(self):
        guide = 'planning-date-moving-windows.md'
        lines = reference(guide, '--rows', 'movingsum').splitlines()
        self.assertTrue(lines[0].startswith('| Formula group |'))
        self.assertRegex(lines[1], r'^\|[\s:|-]+\|$')
        self.assertTrue(lines[2:])
        self.assertTrue(all('movingsum' in line.casefold() for line in lines[2:]))
        whole = (ROOT / 'references' / guide).read_text(encoding='utf-8')
        self.assertLess(len('\n'.join(lines)) * 3, len(whole))

    def test_rows_that_match_nothing_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'No table row matches'):
            reference('planning-date-moving-windows.md', '--rows', 'no such formula')

    def test_skill_points_at_the_section_and_row_options(self):
        skill = (ROOT / 'SKILL.md').read_text(encoding='utf-8')
        self.assertIn('reference <guide> --heading <heading>', skill)
        self.assertIn('--rows <text>', skill)


if __name__ == '__main__':
    unittest.main()
