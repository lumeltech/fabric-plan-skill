"""Construct, compose and validate portable Planning blends and dimension mappings."""
from copy import deepcopy
from uuid import UUID
import re


def lookup_mapping(*, source_match, target_column, member_column, separator=None, **identity):
    """Create a mappingTable rule; identity uses the exported lookup source fields."""
    if not source_match or not isinstance(source_match, (list, tuple)):
        raise ValueError('Supply ordered lookup key pairs')
    required = [target_column, member_column]
    for pair in source_match:
        ids = pair.get('sourceDimensionIds')
        if not isinstance(ids, list) or not ids:
            raise ValueError('Resolve each lookup key to source dimensions')
        required.extend([pair.get('mappingColumn'), *ids])
    if not all(isinstance(v, str) and v.strip() for v in required):
        raise ValueError('Resolve the lookup columns and dimensions')
    if separator is not None and not isinstance(separator, str):
        raise ValueError('Lookup separator must be a string')
    mapping = dict(identity, sourceMatch=deepcopy(list(source_match)), targetColumn=target_column,
                   memberColumn=member_column)
    if separator is not None:
        mapping['separator'] = separator
    check_lookup_identity(mapping)
    return dict(method='mappingTable', mapping=mapping)


def check_lookup_identity(mapping):
    if mapping.get('sheetType') == 'semanticModel':
        if (not isinstance(mapping.get('tableId'), str) or not mapping['tableId'].strip()
                or any(k in mapping for k in ('sheetId', 'visualId', 'sourceId'))):
            raise ValueError('Semantic-model lookup needs an exact tableId and no sheet identities')
    else:
        if 'tableId' in mapping or not mapping.get('sheetId'):
            raise ValueError('Resolve the portable lookup sheet identity')
        for key in ('sheetId', 'visualId', 'sourceId'):
            if key in mapping:
                UUID(mapping[key])


def source_settings(source, selected):
    """Resolve author keys or portable measure IDs; reject ambiguous mixed input."""
    options = {mid: {'flipSign': False} for mid in selected.values()}
    seen = set()
    for key, value in source.get('measureOptions', {}).items():
        candidates = {selected[key]} if key in selected else set()
        if key in options:
            candidates.add(key)
        if len(candidates) != 1 or not isinstance(value, dict):
            raise ValueError('Unresolved or ambiguous measureOptions key or value')
        mid, = candidates
        if mid in seen or ('flipSign' in value and not isinstance(value['flipSign'], bool)):
            raise ValueError('Duplicate option or invalid flipSign')
        seen.add(mid)
        options[mid] = deepcopy(value)
    extra = {}
    if 'filters' in source:
        if not isinstance(source['filters'], dict):
            raise ValueError('Supply the portable source filter group')
        extra['filters'] = deepcopy(source['filters'])
    return options, extra


def qualified_attribute(attribute):
    table, column = attribute.get('table'), attribute.get('column')
    if not all(isinstance(v, str) and v.strip() for v in (table, column)):
        raise ValueError('Resolve the source attribute table and column')
    physical = re.escape(table) + r'\[(?:[^\]]|\]\])+\]'
    if '~||~' in column or attribute.get('columnType') == 'Hierarchy Level':
        if (attribute.get('columnType') != 'Hierarchy Level'
                or not re.fullmatch(r'\[' + physical + r'\]~\|\|~' + physical, column)):
            raise ValueError('Use the catalog hierarchy-level ID with columnType Hierarchy Level, or its qualified physical column')
    elif '[' not in column and ']' not in column:
        column = f'{table}[{column}]'
    elif not re.fullmatch(physical, column):
        raise ValueError('Attribute column must be qualified by its source table')
    return dict(attribute, column=column)


def planning_attribute_mapping(target_visual_id, source_visual_id, measure_id, target_dimensions,
                               *, attribute_dimension, attribute_table, attribute_column,
                               column_type=None, filters=None):
    """Group source members by their resolved semantic attribute."""
    if not all(isinstance(key, str) and key.strip() for key in (attribute_table, attribute_column)):
        raise ValueError('Resolve the attribute table and column')
    attribute = dict(table=attribute_table, column=attribute_column)
    if column_type is not None:
        attribute['columnType'] = column_type
    rule = dict(method='attribute', attribute=qualified_attribute(attribute))
    return _planning_mapping(target_visual_id, source_visual_id, measure_id, target_dimensions,
                             attribute_dimension, rule, filters)


def planning_constant_mapping(target_visual_id, source_visual_id, measure_id, target_dimensions,
                              *, constant_dimension, member, filters=None):
    """Place the whole forecast on one destination member within each shared slice."""
    if not isinstance(member, str) or not member.strip():
        raise ValueError('Resolve the destination member')
    return _planning_mapping(target_visual_id, source_visual_id, measure_id, target_dimensions,
                             constant_dimension, dict(method='constant', member=member), filters)


def planning_repeat_mapping(target_visual_id, source_visual_id, measure_id, target_dimensions,
                            *, repeat_dimension, filters=None):
    """Repeat the source value over one destination dimension and match the others."""
    return _planning_mapping(target_visual_id, source_visual_id, measure_id, target_dimensions,
                             repeat_dimension, dict(method='repeat'), filters)


def planning_mapping_table(target_visual_id, source_visual_id, measure_id, target_dimensions,
                           *, mapping_sheet_id, member_dimension, source_match, separator='', filters=None):
    """Build a sheet lookup whose returned column is also the destination dimension."""
    UUID(mapping_sheet_id)
    if not isinstance(separator, str):
        raise ValueError('Supply a string separator or leave it empty')
    matches = []
    for match in source_match:
        column = match['mappingColumn']
        dimensions = match['sourceDimensionIds']
        if (not isinstance(column, str) or not column.strip()
                or not isinstance(dimensions, (list, tuple)) or not dimensions
                or not all(isinstance(dim, str) and dim.strip() for dim in dimensions)):
            raise ValueError('Each mapping column needs its ordered source dimension IDs')
        matches.append(dict(mappingColumn=column, sourceDimensionIds=list(dimensions)))
    if not matches:
        raise ValueError('Supply at least one source-to-mapping-sheet column pair')
    lookup = dict(sheetId=mapping_sheet_id, sourceMatch=matches, separator=separator,
                  memberColumn=member_dimension, targetColumn=member_dimension)
    return _planning_mapping(target_visual_id, source_visual_id, measure_id, target_dimensions,
                             member_dimension, dict(method='mappingTable', mapping=lookup), filters)


def _planning_mapping(target_visual_id, source_visual_id, measure_id, target_dimensions,
                      mapped_dimension, member_rule, filters=None):
    UUID(target_visual_id)
    UUID(source_visual_id)
    if not all(isinstance(key, str) and key.strip()
               for key in (measure_id, mapped_dimension)):
        raise ValueError('Resolve the source measure and destination dimension')
    if isinstance(target_dimensions, str):
        raise ValueError('Supply the target dimensions in visual order')
    dims = list(target_dimensions)
    if (not all(isinstance(dim, str) and dim.strip() for dim in dims)
            or len(dims) != len(set(dims)) or mapped_dimension not in dims):
        raise ValueError('Supply each target dimension once, including the mapped dimension')
    rules = []
    for dim in dims:
        rule = member_rule if dim == mapped_dimension else {'method': 'match'}
        rules.append(dict(targetDimensionId=dim, **rule))
    source = dict(sourceVisualId=source_visual_id, dimensions=rules)
    if filters is not None:
        if not isinstance(filters, dict):
            raise ValueError('Supply the portable source filter group')
        source['filters'] = deepcopy(filters)
    return dict(targetVisualId=target_visual_id,
                mappings=[dict(measureId=measure_id, measureType='planning', valid=True, sources=[source])])


def planning_blend_from_visuals(name, blend_id, authored, target_visual_id, sources_by_visual,
                                *, order, config_version=1, cube_catalog=None):
    """Resolve source-local measure keys and build rules in destination Rows then Columns order."""
    owners = {owner['visualId']: owner for owner in authored['identities']}
    target = owners[target_visual_id]
    path = f"sheets/{target['sheetId']}/visuals/{target_visual_id}/properties.json"
    assignments = authored['raw'][path]['properties']['pivotAssignments']
    axes = []
    for bucket in ('rows', 'columns'):
        fields = [field for field in assignments if field['bucketId'] == bucket]
        axes.extend(field['id'] for field in sorted(fields, key=lambda f: f.get('order', 0)))
    if len(set(axes)) != len(axes):
        raise ValueError('Each destination dimension needs one rule')

    definitions, mappings = [], []
    for visual, source in sources_by_visual.items():
        kind = source.get('sourceType', 'planning')
        if kind == 'planning':
            owner_measures = owners[visual]['measures']
        elif kind == 'cube':
            UUID(visual)
            cube = authored['raw'].get('cube/cube.json', {})
            if visual not in {p['recordGuid'] for p in cube.get('cubePartitions', [])}:
                raise ValueError('Resolve the cube partition and its measure catalog from cube/cube.json')
            measures = {m['recordGuid'] for m in cube.get('cubePartitionMeasures', [])}
            members = {r['cubePartitionMeasure_RefId'] for r in cube.get('cubePartitionMeasureMappings', [])
                       if r['cubePartition_RefId'] == visual} & measures
            owner_measures = (cube_catalog or {}).get(visual, {mid: mid for mid in members})
            if not set(owner_measures.values()) <= members:
                raise ValueError('Cube measure does not belong to the selected partition')
        else:
            raise ValueError('Unsupported blend source type')
        keys = source['measures']
        if not isinstance(keys, (list, tuple)) or not keys or not set(keys) <= owner_measures.keys():
            raise ValueError(f'Select measure keys belonging to source visual {visual}')
        selected = {key: owner_measures[key] for key in keys}
        ids = list(selected.values())
        if kind == 'cube':
            for mid in ids:
                UUID(mid)
        if len(set(ids)) != len(keys) or not all(isinstance(mid, str) and mid for mid in ids):
            raise ValueError(f'Expected distinct string measure IDs for source visual {visual}')
        rules = source['rules']
        if rules.keys() != set(axes):
            raise ValueError(f'Supply one rule for every destination row and column for source visual {visual}')
        dimensions = []
        for axis in axes:
            rule = deepcopy(rules[axis])
            if rule['method'] == 'mappingTable':
                check_lookup_identity(rule['mapping'])
            if rule['method'] == 'attribute':
                rule['attribute'] = qualified_attribute(rule['attribute'])
            if rule['method'] == 'byMeasure':
                members = rule['measureToMember']
                if members.keys() != selected.keys() or not all(isinstance(m, str) and m.strip() for m in members.values()):
                    raise ValueError(f'Map each selected measure of source visual {visual} to a member')
                rule['measureToMember'] = {selected[key]: members[key] for key in selected}
            rule['targetDimensionId'] = axis
            dimensions.append(rule)
        options, extra = source_settings(source, selected)
        definitions.append(dict(sourceType=kind, sourceVisualId=visual, measureIds=ids,
                                measureOptions=options))
        mappings.append(dict(sourceVisualId=visual, dimensions=dimensions, **extra))
    return _blend_part(name, blend_id, target_visual_id, definitions, mappings, order, config_version)


def planning_blend(name, blend_id, target_visual_id, member_dimension, match_dimensions,
                   sources, *, order, config_version=1):
    """Use resolved visual UUIDs, stable measure IDs and literal target members."""
    shared = list(match_dimensions)
    dimensions = [member_dimension, *shared]
    if isinstance(match_dimensions, str) or not all(isinstance(dim, str) and dim for dim in dimensions):
        raise ValueError('Supply target dimension identities and a sequence of shared dimensions')
    if len(set(dimensions)) != len(dimensions):
        raise ValueError('Each target dimension needs one rule')
    definitions, mappings = [], []
    seen = set()
    for source in sources:
        visual = source['sourceVisualId']
        UUID(visual)
        if visual in seen:
            raise ValueError('Group measures from the same source visual together')
        seen.add(visual)
        members = dict(source['measureToMember'])
        if not members or not all(isinstance(x, str) and x for pair in members.items() for x in pair):
            raise ValueError('Use string source measure IDs and resolved member names')
        options, extra = source_settings(source, {mid: mid for mid in members})
        definitions.append(dict(sourceType='planning', sourceVisualId=visual,
                                measureIds=list(members),
                                measureOptions=options))
        rules = [dict(targetDimensionId=member_dimension, method='byMeasure', measureToMember=members)]
        rules.extend(dict(targetDimensionId=dim, method='match') for dim in shared)
        mappings.append(dict(sourceVisualId=visual, dimensions=rules, **extra))
    return _blend_part(name, blend_id, target_visual_id, definitions, mappings, order, config_version)


def _blend_part(name, blend_id, target_visual_id, definitions, mappings, order, config_version):
    if not name or not isinstance(blend_id, str) or not blend_id.startswith('bm_'):
        raise ValueError('A blend name and stable blend identity are required')
    UUID(target_visual_id)
    if not definitions:
        raise ValueError('At least one Planning source is required')
    definition = dict(blendMeasureId=blend_id, name=name, valueType='number',
                      configVersion=config_version, sources=definitions)
    mapping = dict(measureId=blend_id, measureType='blend', configVersion=config_version,
                   valid=True, sources=mappings)
    part = dict(schemaVersion=1, blendMeasures=[definition],
                dimensionMappings=[dict(targetVisualId=target_visual_id, mappings=[mapping])])
    caption = 'Sum of ' + name
    assignment = dict(aggregationType='sum', bucketId='ameasure', columnName=name,
                      columnType='Column', customName=caption, dataRoleType='Measure',
                      dataType='Double', id=blend_id, isFlatHierarchy=False, name=caption,
                      order=order, sourceId=blend_id, sourceType='BlendMeasure', tableName='Blend Measures')
    return part, assignment


def _raw_index(raw):
    index = {}
    for path in raw:
        folded = path.casefold()
        if folded in index:
            raise ValueError('Case-colliding Plan part paths')
        index[folded] = path
    return index


def _owner_catalog(raw):
    index = _raw_index(raw)
    sheets = raw[index['definition.json']].get('sheets', [])
    owners = {}
    for sheet in sheets:
        for visual in sheet.get('workloadItemEntityVisuals', []):
            if visual.get('isEmbedded'):
                continue
            visual_id = visual['visualId']
            if visual_id in owners:
                raise ValueError('Multiple direct owners for visual ' + visual_id)
            prefix = f"sheets/{sheet['recordGuid']}/visuals/{visual_id}/"
            properties_path = index.get((prefix + 'properties.json').casefold())
            data_path = index.get((prefix + 'dataInput.json').casefold())
            owners[visual_id] = {
                'sheet': sheet,
                'visual': visual,
                'propertiesPath': properties_path,
                'dataInputPath': data_path,
            }
    return index, owners


def _assignments(value, source_type='BlendMeasure'):
    if isinstance(value, dict):
        if value.get('sourceType') == source_type:
            yield value
        for child in value.values():
            yield from _assignments(child, source_type)
    elif isinstance(value, list):
        for child in value:
            yield from _assignments(child, source_type)


def from_sheet_cache_requirements(raw, *, create_sources=False):
    """List native source initialization steps; exported references cannot prove cache readiness."""
    validate_blend_references(raw)
    index, owners = _owner_catalog(raw)
    portable = {key.casefold(): key for key in owners}
    aliases = {}
    if create_sources:
        from .public_alignment import fresh_matrix_ids
        aliases = {entry['visualId']: key for key, entry in
                   fresh_matrix_ids(raw[index['definition.json']]['sheets']).items()}
    dependencies = {key: set() for key in owners}
    consumers = {}
    blend = raw.get(index.get('connectedplanning/blend.json'), {})
    definitions = {item['blendMeasureId']: item for item in blend.get('blendMeasures', [])}

    def connect(target, source_id):
        source = portable.get(source_id.casefold()) if isinstance(source_id, str) else None
        if source is None and isinstance(source_id, str):
            source = aliases.get(source_id)
        if source not in owners or owners[source]['visual'].get('visualType') != 'PLANNING':
            raise ValueError('From Sheets cache source visual is unresolved: ' + str(source_id))
        dependencies[target].add(source)
        consumers.setdefault(source, set()).add(target)

    for target, owner in owners.items():
        if owner['propertiesPath'] is None:
            continue
        properties = raw[owner['propertiesPath']].get('properties') or {}
        for assignment in _assignments(properties, 'Visual'):
            connect(target, assignment.get('visualId'))
        for assignment in _assignments(properties):
            measure_id = assignment.get('sourceId') or assignment.get('id')
            definition = definitions.get(measure_id)
            if definition is None:
                raise ValueError('BlendMeasure cache source definition is unresolved: ' + str(measure_id))
            for source in definition['sources']:
                connect(target, source.get('sourceVisualId'))

    ordered, visiting, visited = [], set(), set()

    def visit(source):
        if source in visiting:
            raise ValueError('From Sheets cache dependencies contain a cycle: ' + source)
        if source in visited:
            return
        visiting.add(source)
        for upstream in sorted(dependencies[source]):
            visit(upstream)
        visiting.remove(source)
        visited.add(source)
        ordered.append(source)

    for source in sorted(consumers):
        visit(source)
    source_reports = []
    for source in ordered:
        sheet = owners[source]['sheet']
        source_reports.append({
            'sheetId': sheet['recordGuid'], 'sheetName': sheet['displayName'],
            'visualId': source, 'hidden': sheet.get('isHidden', False),
            'dependsOn': sorted(dependencies[source]),
            'consumerVisualIds': sorted(consumers[source]),
            'cacheReadiness': 'not-tested',
        })
    return {
        'status': 'requires-native-verification' if source_reports else 'not-applicable',
        'sourceReports': source_reports,
        'publicCacheInitialization': 'unavailable',
        'recovery': ('Open and save each source report in dependency order, then refresh consumers. '
                     'Verify grids and charts for the current user, grain and filters; a loaded grid or '
                     'saved definition does not prove source cache readiness.'),
    }


def validate_blend_references(raw):
    """Require every BlendMeasure consumer to have a saved definition and target mapping."""
    index, owners = _owner_catalog(raw)
    blend_path = index.get('connectedplanning/blend.json')
    assigned = {}
    for visual_id, owner in owners.items():
        path = owner['propertiesPath']
        if path is None:
            continue
        properties = raw[path].get('properties') or {}
        for assignment in _assignments(properties):
            if assignment.get('sourceType') == 'BlendMeasure':
                measure_id = assignment.get('sourceId') or assignment.get('id')
                if not isinstance(measure_id, str) or not measure_id:
                    raise ValueError('BlendMeasure assignment has no stable source identity')
                assigned[(visual_id, measure_id)] = assignment

    if blend_path is None:
        if assigned:
            raise ValueError('BlendMeasure assignments require connectedPlanning/blend.json')
        return {'assigned': 0, 'definitions': 0, 'mappings': 0}

    document = raw[blend_path]
    if (not isinstance(document, dict) or document.get('schemaVersion') != 1
            or not isinstance(document.get('blendMeasures'), list)
            or not isinstance(document.get('dimensionMappings'), list)):
        raise ValueError('Invalid connectedPlanning/blend.json document')

    definitions = {}
    for definition in document['blendMeasures']:
        if not isinstance(definition, dict):
            raise ValueError('Invalid BlendMeasure definition')
        measure_id = definition.get('blendMeasureId')
        if (not isinstance(measure_id, str) or not measure_id.startswith('bm_')
                or measure_id in definitions):
            raise ValueError('BlendMeasure definition identity is missing or duplicated')
        sources = definition.get('sources')
        if not isinstance(sources, list) or not sources:
            raise ValueError('BlendMeasure definition requires source visuals: ' + measure_id)
        owners_by_id = set()
        for source in sources:
            source_id = source.get('sourceVisualId') if isinstance(source, dict) else None
            source_owner = owners.get(source_id)
            if source_owner is None or source_owner['visual'].get('visualType') != 'PLANNING':
                raise ValueError('BlendMeasure source visual is unresolved: ' + str(source_id))
            if source_id in owners_by_id:
                raise ValueError('BlendMeasure source visual is duplicated: ' + str(source_id))
            owners_by_id.add(source_id)
            measure_ids = source.get('measureIds')
            if (not isinstance(measure_ids, list) or not measure_ids
                    or not all(isinstance(mid, str) and mid for mid in measure_ids)
                    or len(measure_ids) != len(set(measure_ids))):
                raise ValueError('BlendMeasure source requires distinct stable measure IDs')
            data_path = source_owner['dataInputPath']
            if data_path is None:
                raise ValueError('BlendMeasure source has no Planning records: ' + source_id)
            records = raw[data_path].get('columns', [])
            record_ids = {str(record.get('measureGuid')) for record in records}
            if not set(measure_ids) <= record_ids:
                raise ValueError('BlendMeasure source measure is unresolved: ' + measure_id)
        definitions[measure_id] = definition

    mappings = {}
    target_groups = set()
    for group in document['dimensionMappings']:
        target_id = group.get('targetVisualId') if isinstance(group, dict) else None
        if target_id not in owners or target_id in target_groups:
            raise ValueError('BlendMeasure target visual is missing or duplicated: ' + str(target_id))
        target_groups.add(target_id)
        entries = group.get('mappings')
        if not isinstance(entries, list):
            raise ValueError('BlendMeasure target requires a mappings list')
        target = owners[target_id]
        target_axes = None
        if target['visual'].get('visualType') == 'PLANNING':
            properties = raw[target['propertiesPath']].get('properties') or {}
            target_axes = {
                assignment['id'] for assignment in properties.get('pivotAssignments') or []
                if assignment.get('bucketId') in ('rows', 'columns')
                and isinstance(assignment.get('id'), str) and assignment['id']
            }
        mapping_keys = set()
        for mapping in entries:
            if not isinstance(mapping, dict):
                raise ValueError('Invalid BlendMeasure dimension mapping')
            key = (mapping.get('measureType'), mapping.get('measureId'))
            if key in mapping_keys or not all(isinstance(value, str) and value for value in key):
                raise ValueError('BlendMeasure mapping identity is missing or duplicated')
            mapping_keys.add(key)
            measure_id = mapping['measureId']
            sources = mapping.get('sources')
            if not isinstance(sources, list) or not sources:
                raise ValueError('BlendMeasure target mapping requires sources: ' + measure_id)
            source_ids = set()
            for source in sources:
                source_id = source.get('sourceVisualId') if isinstance(source, dict) else None
                if source_id not in owners or source_id in source_ids:
                    raise ValueError('BlendMeasure mapping source is missing or duplicated')
                source_ids.add(source_id)
                dimensions = source.get('dimensions')
                if (not isinstance(dimensions, list) or not dimensions
                        or any(not isinstance(rule, dict) or not rule.get('targetDimensionId')
                               for rule in dimensions)):
                    raise ValueError('BlendMeasure mapping requires dimension rules')
                dimension_ids = [rule['targetDimensionId'] for rule in dimensions]
                if len(dimension_ids) != len(set(dimension_ids)):
                    raise ValueError('BlendMeasure target dimension is duplicated')
                if target_axes is not None and set(dimension_ids) != target_axes:
                    raise ValueError('BlendMeasure mapping must cover every Planning row and column')
            if mapping['measureType'] == 'blend':
                definition = definitions.get(measure_id)
                if definition is None:
                    raise ValueError('BlendMeasure mapping has no definition: ' + measure_id)
                expected_sources = {source['sourceVisualId'] for source in definition['sources']}
                if source_ids != expected_sources:
                    raise ValueError('BlendMeasure definition and mapping sources disagree: ' + measure_id)
            mappings[(target_id, *key)] = mapping

    for target_id, measure_id in assigned:
        if measure_id not in definitions:
            raise ValueError('BlendMeasure assignment has no definition: ' + measure_id)
        if (target_id, 'blend', measure_id) not in mappings:
            raise ValueError('BlendMeasure assignment has no target mapping: ' + measure_id)
    return {
        'assigned': len(assigned),
        'definitions': len(definitions),
        'mappings': len(mappings),
    }


def blend_application(authored, name, blend_id, target_visual_id, sources_by_visual, *, order, config_version=1, cube_catalog=None):
    """Build one blend from the authored application and compose it, returning all three results."""
    part, assignment = planning_blend_from_visuals(name, blend_id, authored, target_visual_id, sources_by_visual,
                                                   order=order, config_version=config_version, cube_catalog=cube_catalog)
    return {'part': part, 'assignment': assignment, 'construction': compose_planning_blend(authored, part, assignment)}


def compose_planning_blend(authored, part, assignment):
    """Atomically merge one blend definition, target mapping and Values assignment."""
    out = deepcopy(authored)
    raw = out['raw']
    if (not isinstance(part, dict) or part.get('schemaVersion') != 1
            or not isinstance(part.get('blendMeasures'), list)
            or not isinstance(part.get('dimensionMappings'), list)):
        raise ValueError('Invalid portable blend part')
    definitions = part['blendMeasures']
    groups = part['dimensionMappings']
    if len(definitions) != 1 or len(groups) != 1:
        raise ValueError('Compose one BlendMeasure at a time')
    definition = definitions[0]
    group = groups[0]
    target_id = group.get('targetVisualId')
    measure_id = definition.get('blendMeasureId')
    mappings = group.get('mappings') if isinstance(group, dict) else None
    if (not isinstance(measure_id, str) or not mappings or len(mappings) != 1
            or mappings[0].get('measureId') != measure_id
            or mappings[0].get('measureType') != 'blend'):
        raise ValueError('Blend definition and assignment identities disagree')
    if (not isinstance(assignment, dict) or assignment.get('sourceType') != 'BlendMeasure'
            or (assignment.get('sourceId') or assignment.get('id')) != measure_id):
        raise ValueError('Blend Values assignment is not bound to the composed definition')

    document = raw.setdefault('connectedPlanning/blend.json', {
        'schemaVersion': 1, 'blendMeasures': [], 'dimensionMappings': []})
    if (document.get('schemaVersion') != 1
            or not isinstance(document.get('blendMeasures'), list)
            or not isinstance(document.get('dimensionMappings'), list)):
        raise ValueError('Existing blend document is invalid')

    saved_definition = next(
        (item for item in document['blendMeasures']
         if item.get('blendMeasureId') == measure_id), None)
    if saved_definition is None:
        document['blendMeasures'].append(deepcopy(definition))
    elif saved_definition != definition:
        raise ValueError('Composed BlendMeasure definition conflicts with an existing identity')

    saved_group = next(
        (item for item in document['dimensionMappings']
         if item.get('targetVisualId') == target_id), None)
    if saved_group is None:
        saved_group = {'targetVisualId': target_id, 'mappings': []}
        document['dimensionMappings'].append(saved_group)
    saved_mapping = next(
        (item for item in saved_group['mappings']
         if (item.get('measureType'), item.get('measureId')) == ('blend', measure_id)), None)
    if saved_mapping is None:
        saved_group['mappings'].append(deepcopy(mappings[0]))
    elif saved_mapping != mappings[0]:
        raise ValueError('Composed BlendMeasure mapping conflicts with an existing identity')

    _, owners = _owner_catalog(raw)
    owner = owners.get(target_id)
    if owner is None or owner['propertiesPath'] is None:
        raise ValueError('Blend target visual has no writable properties part')
    properties = raw[owner['propertiesPath']].setdefault('properties', {})
    values = properties.setdefault('pivotAssignments', [])
    existing = next(
        (item for item in values
         if item.get('sourceType') == 'BlendMeasure'
         and (item.get('sourceId') or item.get('id')) == measure_id), None)
    if existing is None:
        values.append(deepcopy(assignment))
    elif existing != assignment:
        raise ValueError('Composed BlendMeasure assignment conflicts with an existing binding')

    validate_blend_references(raw)
    from .codec import pack
    out['envelope'] = pack(raw)
    return out
