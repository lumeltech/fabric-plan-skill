"""Read, merge and compare the portable Blend snapshot without changing its wire format. Ported from Lumel's agentic build: Lumel's own code, under this package's licence."""
from copy import deepcopy

from .blend import check_lookup_identity, qualified_attribute

PATH = 'connectedPlanning/blend.json'


class LegacyAttribute(ValueError):
    """The selector can only be copied verbatim from a verified baseline."""


def indexed(items, *keys):
    if not isinstance(items, list):
        raise ValueError('Expected a Blend configuration array')
    result = {}
    for item in items:
        key = tuple(item[k] for k in keys)
        if key in result:
            raise ValueError('Duplicate Blend identity')
        result[key] = item
    return result


def structure(part):
    if type(part.get('schemaVersion')) is not int or part['schemaVersion'] != 1:
        raise ValueError('Unsupported Blend snapshot version')
    definitions = indexed(part['blendMeasures'], 'blendMeasureId')
    indexed(part['blendMeasures'], 'name')
    groups = indexed(part['dimensionMappings'], 'targetVisualId')
    for definition in definitions.values():
        if type(definition.get('configVersion')) is not int:
            raise ValueError('Invalid Blend definition configVersion')
        for source in indexed(definition['sources'], 'sourceVisualId').values():
            if source['sourceType'] not in ('planning', 'cube', 10, 20):
                raise ValueError('Unsupported portable Blend source type')
            ids = source['measureIds']
            if not ids or len(set(ids)) != len(ids) or not set(source.get('measureOptions', {})) <= set(ids):
                raise ValueError('Invalid selected measures or measure-option references')
    for group in groups.values():
        for key, mapping in indexed(group['mappings'], 'measureType','measureId').items():
            kind, mid = key
            if type(mapping['valid']) is not bool:
                raise ValueError('Invalid saved mapping validity')
            if 'configVersion' in mapping and type(mapping['configVersion']) is not int:
                raise ValueError('Invalid Blend mapping configVersion')
            sources = indexed(mapping['sources'], 'sourceVisualId')
            if kind == 'blend':
                if (mid,) not in definitions:
                    raise ValueError('Unresolved reusable Blend definition')
                definition = definitions[(mid,)]
                if mapping['valid'] and mapping.get('configVersion', definition['configVersion']) == definition['configVersion']:
                    owners = {s['sourceVisualId'] for s in definition['sources']}
                    if any(source_id not in owners for source_id, in sources):
                        raise ValueError('Blend mapping source is absent from its owning definition')
            elif kind != 'planning' or len(sources) != 1:
                raise ValueError('Standalone mappings require one Planning source')
            for source in sources.values():
                for rule in indexed(source['dimensions'], 'targetDimensionId').values():
                    if rule['method'] not in (None,'null','match','repeat','constant','mappingTable','attribute','byMeasure'):
                        raise ValueError('Unsupported Blend dimension rule')
                    if rule['method'] == 'mappingTable':
                        check_lookup_identity(rule['mapping'])
    return definitions, groups


def merge_snapshot(existing, edits):
    """Overlay complete definitions and mappings by identity. Preserve all other records."""
    structure(existing)
    merged = deepcopy(existing)
    defs, groups = structure(merged)
    if edits.get('schemaVersion') != 1:
        raise ValueError('Unsupported Blend edit version')
    defs.update(deepcopy(indexed(edits['blendMeasures'], 'blendMeasureId')))
    for key, incoming in indexed(edits['dimensionMappings'], 'targetVisualId').items():
        group = groups.setdefault(key, dict(targetVisualId=key[0], mappings=[]))
        mappings = indexed(group['mappings'], 'measureType','measureId')
        mappings.update(deepcopy(indexed(incoming['mappings'], 'measureType','measureId')))
        group['mappings'] = list(mappings.values())
    merged.update(blendMeasures=list(defs.values()), dimensionMappings=list(groups.values()))
    structure(merged)
    return merged


def attributes(part):
    for group in part.get('dimensionMappings', []):
        for mapping in group['mappings']:
            for source in mapping['sources']:
                for rule in source['dimensions']:
                    if rule.get('method') == 'attribute':
                        key = (group['targetVisualId'], mapping['measureType'], mapping['measureId'],
                               source['sourceVisualId'], rule['targetDimensionId'])
                        yield key, rule['attribute']


def check_authored(part, baseline=None):
    """Existing attributes survive unchanged. Check new or edited selectors for qualification."""
    structure(part)
    original = dict(attributes(baseline or {}))
    for key, attr in attributes(part):
        if original.get(key) == attr:
            continue
        try:
            if qualified_attribute(attr) == attr:
                continue
        except ValueError as err:
            raise LegacyAttribute('Resolve the Blend attribute or preserve its original selector') from err
        raise LegacyAttribute('Qualify the newly authored Blend attribute')


def comparable(part):
    part = deepcopy(part)
    defs, groups = structure(part)
    part['blendMeasures'] = [defs[k] for k in sorted(defs)]
    part['dimensionMappings'] = [groups[k] for k in sorted(groups)]
    for definition in defs.values():
        for source in definition['sources']:
            kind = source['sourceType']
            source['sourceType'] = {10:'planning',20:'cube'}.get(kind,kind)
    for group in groups.values():
        group['mappings'].sort(key=lambda m:(m['measureType'],m['measureId']))
    return part


def verify_snapshot(expected, actual):
    """Compare complete portable configuration, permitting a consistent destination version offset."""
    if PATH not in expected:
        return None
    if PATH not in actual:
        raise ValueError('Blend readback is missing the submitted snapshot')
    wanted, saved = comparable(expected[PATH]), comparable(actual[PATH])
    original = indexed(wanted['blendMeasures'], 'blendMeasureId')
    offsets = {}
    for d in saved['blendMeasures']:
        key = (d['blendMeasureId'],)
        if key in original:
            delta = d['configVersion'] - original[key]['configVersion']
            if delta < 0:
                raise ValueError('Blend configuration version regressed')
            offsets[key[0]] = delta
            d['configVersion'] -= delta
    for group in saved['dimensionMappings']:
        for m in group['mappings']:
            if m['measureType'] == 'blend' and 'configVersion' in m:
                m['configVersion'] -= offsets.get(m['measureId'], 0)
    if wanted != saved:
        raise ValueError('Blend readback differs from the submitted definitions or mappings')
    return dict(definitions=len(original), targets=len(saved['dimensionMappings']),
                mappings=sum(len(g['mappings']) for g in saved['dimensionMappings']))


def stage_errors(body):
    """Inspect operation metadata only. Embedded definitions and customer filters are opaque."""
    if not isinstance(body, dict):
        return set()
    errors = {key for key in ('blendExportFailed','blendImportFailed') if body.get(key) is True}
    for key in ('result','jobResult','details','executionDetails'):
        errors.update(stage_errors(body.get(key)))
    return errors


def require_stage_success(result, plan=None):
    errors = stage_errors(result.get('body')) | set(result.get('blendStageErrors', []))
    if errors:
        target = ' for Plan ' + plan if plan else ''
        raise ValueError('Partial ALM result' + target + ': ' + ', '.join(sorted(errors)))
