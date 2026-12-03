"""Local lookup of direct reference files and supported operations."""
import json
from pathlib import Path
import re
from .paths import ASSETS
from .formula_intent import PERIOD_WINDOW, match_formula

STOP = set('a an and as at be by for from i in into is it me my of on or please the this to use want with'.split())


def catalog():
    data = json.loads((ASSETS / 'catalog/module-routing.json').read_text(encoding='utf-8'))
    for module in data['modules']:
        for guide in module['guides']:
            guide['command'] = 'python scripts/plan.py reference ' + guide['file']
    return data


def tokens(text):
    return set(re.findall(r'[a-z0-9]+', text.casefold())) - STOP


def pnl_route(query):
    """Select the requested P&L deliverable: account rows, query, or comparison chart."""
    for clause in re.split(r'[.!?;]|\b(?:now|instead we want)\b', query.casefold()):
        if re.search(r'\b(?:we|i) (?:used to|previously)\b', clause):
            continue
        statement = re.search(r'\b(?:p\s*(?:&|and|n|/)\s*l|profit\s*(?:and|&)\s*loss|income statement)\b', clause)
        if not statement:
            continue
        # Remove the statement name so the "and" in "profit and loss" cannot
        # be mistaken for two named source plans.
        sources = clause[:statement.start()] + clause[statement.end():]
        sources = re.split(r'\b(?:instead of|without|rather than)\s+(?:using\s+)?(?:infobridge|append(?:ing)?|join(?:ing)?)\b', sources)[0]
        query_output = re.search(r'\b(?:quer(?:y|ies)|dataset|table)\b', sources)
        transform = re.search(r'\b(?:append(?:ing)?|join(?:ing)?|union|transformed|materialized)\b', sources)
        if (query_output and transform) or re.search(r'\b(?:using|via|with|use) infobridge\b', sources):
            return 'INFOBRIDGE-TRANSFORM'
        if re.search(r'\bvariance (?:bar |column )?chart\b', sources):
            return 'INTELLIGENCE'
        if re.search(r'\b(?:sheets|tabs|plans|forecasts|budgets|workbooks)\b', sources) and re.search(
                r'\b(?:from|into|feed|build|roll|combine|consolidate|bring|pull|collect|across|multiple|several)\b', sources):
            return 'BLEND-DIMENSION-MAPPING'
        if re.search(r'\b(?:bring|roll up|rollup|combine|consolidate|feed|pull|collect)\b', sources) and re.search(r'\band\b|&', sources):
            return 'BLEND-DIMENSION-MAPPING'
    return None


def _unique(items, key=lambda item: item):
    """Keep the first of each repeated entry, in catalog order."""
    seen = set()
    return [item for item in items if not (key(item) in seen or seen.add(key(item)))]


def discover(query='', module=None, limit=3):
    """Rank modules for a request; a ranked query returns the top ``limit`` (None returns all)."""
    if limit is not None and (isinstance(limit, bool) or not isinstance(limit, int) or limit < 1):
        raise ValueError('limit must be a positive whole number')
    data = catalog()
    matches = data['modules']
    formula = None
    if module:
        matches = [m for m in matches if m['id'].casefold() == module.casefold()]
        if not matches:
            raise ValueError('Unknown module '+module+'; use discover --list')
    elif query.strip():
        formula = match_formula(query)
        preferred = pnl_route(query)
        if preferred is None:
            if formula:
                preferred = 'FORMULAS'
            elif (re.search(r'\b(?:mapping (?:table|sheet)|crosswalk)\b', query, re.I)
                  and re.search(r'\bforecasts?\b', query, re.I)
                  and not re.search(r'\b(?:infobridge|quer(?:y|ies)|join|append)\b', query, re.I)):
                preferred = 'BLEND-DIMENSION-MAPPING'
            elif re.search(r'\b(?:reorder|rearrange)\b[^.?!]*\bcolumns\b', query, re.I):
                preferred = 'SHEET-LAYOUT'
            elif PERIOD_WINDOW.search(query.lower()) and re.match(
                    r'(?:average|sum|total|smooth)\b', query.strip(), re.I):
                preferred = 'TIME-INTELLIGENCE'
        wanted = tokens(query)
        rollup_context = bool(wanted & {'sheet', 'sheets', 'plan', 'plans', 'forecast', 'forecasts',
                                        'rollup', 'rollups', 'attribute', 'attributes'})
        connecting_inputs = bool(re.search(
            r'\b(?:bring|connect|combine|consolidate|integrate|pull|feed)\b|'
            r'\b(?:from|across|using)\b.*\b(?:sheets|plans|forecasts|budgets)\b', query, re.I))
        named_deliverable = re.search(r'\b(?:infobridge|quer(?:y|ies)|dataset)\b', query, re.I)
        scored = []
        for m in matches:
            if m['id'] == 'PLANNING-ATTRIBUTE-ROLLUP' and not rollup_context:
                continue
            labels = [m['name'], *m['aliases']]
            corpus = ' '.join([*labels, *m['businessRequests'], *m.get('examples', [])])
            score = len(wanted & tokens(corpus))
            if connecting_inputs and not named_deliverable and m.get('connectedReportExamples'):
                # One whole use case scores, so unrelated industry words cannot accumulate across cases.
                score += max(len(wanted & tokens(case)) for case in m['connectedReportExamples'])
            score += 3 * sum(1 for phrase in labels if re.search(
                r'(?<!\w)' + re.escape(phrase.casefold()) + r'(?!\w)', query.casefold()))
            if query.strip().casefold() == m['id'].casefold():
                score += 100
            if score or m['id'] == preferred:
                scored.append((score, m))
        order = {mid: i for i, mid in enumerate(data['tieOrder'])}  # equal scores resolve in the catalog's recorded order
        matches = [m for score, m in sorted(scored, key=lambda v: (v[1]['id'] != preferred, -v[0], order[v[1]['id']]))]
    matched = len(matches)
    if query.strip() and not module and limit is not None:
        matches = matches[:limit]
    expanded = []
    for m in matches:
        item = dict(m)
        item['guides'] = _unique(m['guides'], key=lambda g: g['command'])
        if formula and m['id'] == 'FORMULAS':
            item['formulaPattern'] = formula
        item['operations'] = [dict(id=key, **dict(data['actions'][key], symbols=_unique(data['actions'][key]['symbols'])))
                              for key in _unique(m['operations'])]
        expanded.append(item)
    return dict(release=data['release'], query=query, coverageMeaning=data['coverageMeaning'],
                count=len(expanded), matched=matched, modules=expanded,
                note='Local discovery only; no operation has been run.')


def render(result, compact=False):
    if not result['modules']:
        return 'No literal match. Use python scripts/plan.py discover --list, then select the relevant business guide.'
    lines = [result['note']]
    if result.get('matched', result['count']) > result['count']:
        lines.append(f"Showing the top {result['count']} of {result['matched']} matches; "
                     'use --limit N or --all for more.')
    for m in result['modules']:
        lines.append(f"\n{m['id']} | {m['name']} | {m['coverage']}")
        if 'formulaPattern' in m:
            lines.append('  Formula pattern: '+m['formulaPattern'])
        lines.append('  Business: '+' '.join(m['businessRequests']))
        lines.append('  Direct guides:')
        lines.extend('    '+g['command'] for g in m['guides'])
        if compact:
            continue
        lines.append('  Prerequisites: '+m['prerequisites'])
        for op in m['operations']:
            lines.append(f"  Operation {op['id']} [{op['phase']}]: {op['description']}")
            if op['command']:
                lines.append('    '+op['command'])
            lines.append('    Inputs: '+op['inputs'])
            lines.append('    Callables: '+', '.join(op['symbols']))
        if not m['operations']:
            lines.append('  Guidance only; no executable operation.')
        lines.append('  Limits: '+m['limitations'])
    return '\n'.join(lines)
