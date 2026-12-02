"""Author dashboard geometry in the public Plan definition and re-check a saved export against it."""
import copy, decimal


def map_source_visuals(value, identities):
    """Translate typed From Sheets references, including filter cards and sort descriptors."""
    out = copy.deepcopy(value)
    def walk(item):
        if isinstance(item, dict):
            is_sort = isinstance(item.get('direction'), str) and item.get('queryId') is None and 'visualId' in item
            if (item.get('sourceType') == 'Visual' or is_sort) and isinstance(item.get('visualId'), str) and item['visualId'] in identities:
                item['visualId'] = identities[item['visualId']]
            for child in item.values():
                walk(child)
        elif isinstance(item, list):
            for child in item:
                walk(child)
    walk(out)
    return out


def create_source_references(body):
    """Resolve new-item native source IDs without changing retained part bytes."""
    from .codec import parts, loads, patch, sha
    if not isinstance(body, dict) or not isinstance(body.get('definition'), dict):
        return body
    decoded = parts(body)
    if 'definition.json' not in decoded:
        return body
    root = loads(decoded['definition.json'].decode('utf-8-sig'))
    identities = fresh_matrix_ids(root['sheets'])
    native = {entry['visualId']: guid for guid, entry in identities.items()}
    owners = {}
    paths = {path.casefold(): path for path in decoded}
    for sheet in root['sheets']:
        for visual in sheet['workloadItemEntityVisuals']:
            guid = visual['visualId']
            if visual.get('isEmbedded') or guid not in identities:
                continue
            path = f'sheets/{sheet["recordGuid"]}/visuals/{guid}/dataInput.json'
            owners[guid] = path
    columns = {}
    changes = {}
    def check(item):
        if isinstance(item, dict):
            is_sort = isinstance(item.get('direction'), str) and item.get('queryId') is None and 'visualId' in item
            if item.get('sourceType') == 'Visual' or is_sort:
                visual = item.get('visualId')
                if not isinstance(visual, str):
                    raise ValueError('CREATE_SOURCE_REFERENCE: source visualId must be a string')
                guid = native.get(visual, visual)
                if guid not in owners:
                    raise ValueError('CREATE_SOURCE_REFERENCE: unresolved Planning source visual '+visual)
                if item.get('sourceType') == 'Visual':
                    if guid not in columns:
                        path = paths.get(owners[guid].casefold())
                        if path is None:
                            raise ValueError('CREATE_SOURCE_REFERENCE: missing source records for '+guid)
                        source = loads(decoded[path].decode('utf-8-sig'))
                        if not isinstance(source, dict) or not isinstance(source.get('columns'), list):
                            raise ValueError('CREATE_SOURCE_REFERENCE: invalid source records for '+guid)
                        columns[guid] = source['columns']
                    key = item.get('sourceId')
                    from .measure_bindings import record_kind, sheet_column_id
                    records = [r for r in columns[guid] if sheet_column_id(r) == key]
                    if len(records) != 1 or record_kind(records[0]) not in ('DataInput', 'Formula', 'Forecast'):
                        raise ValueError('CREATE_SOURCE_REFERENCE: unresolved produced measure '+str(key))
            for child in item.values():
                check(child)
        elif isinstance(item, list):
            for child in item:
                check(child)
    mapping = {guid: entry['visualId'] for guid, entry in identities.items()}
    for path, data in decoded.items():
        if not path.endswith('/properties.json'):
            continue
        value = loads(data.decode('utf-8-sig'))
        check(value)
        normalized = map_source_visuals(value, mapping)
        if normalized != value:
            changes[path] = normalized
    return patch(body, changes, {path: sha(decoded[path]) for path in changes}) if changes else body


def geometry(rectangle):
    return {'position': {k: rectangle[k] for k in ('x', 'y')},
            'dimension': {k: rectangle[k] for k in ('width', 'height')}}


def embedded_placement(sheet_id, visual_id, rectangle):
    return {'visualId': visual_id, 'properties': {
        **geometry(rectangle), 'originEntityId': sheet_id, 'lockAspectRatio': False}}


def fresh_matrix_ids(planning_sheets):
    """Predict the create-time IDs for the builder's Planning-first declaration sequence."""
    result = {}
    visual_index = 0
    for sheet_index, sheet in enumerate(planning_sheets, start=1):
        for member in sheet['workloadItemEntityVisuals']:
            if member.get('isEmbedded'):
                continue
            visual_index += 1
            if member['visualType'] == 'PLANNING':
                result[member['visualId']] = {
                    'originEntityId': str(sheet_index), 'visualId': str(visual_index)}
    return result


def check_placements(raw, dashboard):
    sid = dashboard['sheetGuid']
    sheet = raw[f'sheets/{sid}/sheet.json']['properties']
    declared = raw['definition.json']['sheets']
    owner = dashboard['ownerGuid']
    source, = [s['recordGuid'] for s in declared if any(
        v['visualId'] == owner and not v.get('isEmbedded')
        for v in s['workloadItemEntityVisuals'])]
    placement = dashboard.get('placementIds')
    page, = [s for s in declared if s['recordGuid'] == sid]
    if not any(v['visualId'] == owner and v.get('isEmbedded') for v in page['workloadItemEntityVisuals']):
        raise ValueError('Dashboard does not declare its source matrix')
    local_visual = placement['visualId'] if placement else owner
    origin = placement['originEntityId'] if placement else source
    entry, = [v for v in sheet['reactiveVisualProperties'] if v['visualId'] == local_visual]
    if entry['properties']['originEntityId'] != origin:
        raise ValueError('Embedded visual refers to the wrong source sheet')
    for vid, rect in dashboard['placements'].items():
        p = entry['properties'] if vid == owner else raw[f'sheets/{sid}/visuals/{vid}/properties.json']['properties']
        if any(p.get(k) != value for k, value in geometry(rect).items()):
            raise ValueError('Dashboard rectangle mismatch for ' + vid)
    return {'sheetGuid': sid, 'geometrySource': 'public-create', 'visualCount': len(dashboard['placements']),
            'visibility': {'source': 'public-create'}, 'embeddedPlacement': 'report-local-ids' if placement else 'portable-reference-only',
            'rendering': 'not-tested'}


def _number(value):
    # One canonical form for both sides: an authored float, an exact-number export and a saved
    # baseline all become the same Decimal, and int == Decimal still compares numerically.
    if isinstance(value, bool) or not isinstance(value, (int, float, decimal.Decimal)):
        raise ValueError('non-numeric rectangle')
    value = decimal.Decimal(str(value))
    if not value.is_finite():
        raise ValueError('non-finite rectangle')
    return value.to_integral_value() if value == value.to_integral_value() else value


def _box(properties):
    position, dimension = properties['position'], properties['dimension']
    edges = [position['x'], position['y'], dimension['width'], dimension['height']]
    return dict(zip(('x', 'y', 'width', 'height'), (_number(edge) for edge in edges)))


def _page_geometry(raw, sheet_id):
    """Read one dashboard page as identities and rectangles, never as an enumeration order."""
    page, = [sheet for sheet in raw['definition.json']['sheets'] if sheet['recordGuid'] == sheet_id]
    members = page.get('workloadItemEntityVisuals', [])
    if len({member['visualId'] for member in members}) != len(members):
        raise ValueError('duplicate visual identity on ' + sheet_id)
    owners = {}
    for sheet in raw['definition.json']['sheets']:
        for member in sheet.get('workloadItemEntityVisuals', []):
            if member.get('isEmbedded'):
                continue
            if member['visualId'] in owners:
                raise ValueError('ambiguous direct owner for portable visual ' + str(member['visualId']))
            owners[member['visualId']] = sheet['recordGuid']
    links, other_embeds, tiles = {}, [], {}
    for member in members:
        visual = member['visualId']
        if member.get('isEmbedded'):
            if member['visualType'] != 'PLANNING':
                other_embeds.append(visual)
            elif visual not in owners:
                raise ValueError('embedded Planning visual has no direct owner: ' + visual)
            else:
                links[visual] = owners[visual]
        elif member['visualType'] != 'PLANNING':
            properties = raw[f'sheets/{sheet_id}/visuals/{visual}/properties.json']['properties']
            if properties.get('position') and properties.get('dimension'):
                tiles[visual] = _box(properties)
    placements = {}
    properties = raw[f'sheets/{sheet_id}/sheet.json']['properties']
    for entry in properties.get('reactiveVisualProperties') or []:
        if entry['visualId'] in placements:
            raise ValueError('duplicate placement entry ' + str(entry['visualId']) + ' on ' + sheet_id)
        placed = entry['properties']
        placements[entry['visualId']] = {'originEntityId': placed['originEntityId'], **_box(placed)}
    canvas = properties['canvasStyle']['dimension']
    return {'name': page['displayName'], 'links': links, 'otherEmbeds': sorted(other_embeds),
            'placements': placements, 'tiles': tiles,
            'canvas': {'width': _number(canvas['width']), 'height': _number(canvas['height'])}}


def capture_geometry(raw):
    """Record what each dashboard places so a later export can be compared with this read.

    The record is deliberately small and identity-keyed: an owner link, one rectangle per tile and
    per placement entry, and the page canvas. It carries no credential, endpoint or tenant value.
    """
    declared = raw['definition.json']['sheets']
    if len({sheet['recordGuid'] for sheet in declared}) != len(declared):
        raise ValueError('duplicate sheet identity in the definition')
    return {'version': 1, 'dashboards': {sheet['recordGuid']: _page_geometry(raw, sheet['recordGuid'])
                                         for sheet in declared if sheet['sheetType'] == 'REPORTING'}}


def _diff(where, label, reviewed, saved, findings):
    for key in sorted(set(reviewed) | set(saved)):
        if key not in saved:
            findings.append(f'{where}: {label} {key} is missing from the saved page')
        elif key not in reviewed:
            findings.append(f'{where}: {label} {key} was added after the review')
        elif reviewed[key] != saved[key]:
            findings.append(f'{where}: {label} {key} differs (reviewed {reviewed[key]}, saved {saved[key]})')


def audit_geometry(saved, intent):
    """Compare a saved export with the dashboard geometry that was reviewed for it.

    The baseline comes from a separate read, an approved build or a reviewed healthy export:
    deriving it from the same export makes later drift self-approving. Members and placement entries
    match on identity, so re-enumeration is not a finding, and every coordinate is read as a Decimal
    so an exact-number export still matches the authored float it was saved from. Rendered pixels,
    calculated values and the definition parts outside these pages are not observed here.
    """
    if intent is None:
        raise ValueError('GEOMETRY: reviewed dashboard geometry intent is required; capture it from an '
                         'approved build or a reviewed healthy export')
    if not isinstance(intent, dict) or not isinstance(intent.get('dashboards'), dict):
        raise ValueError('GEOMETRY: intent is not a captured dashboard record')
    for sheet_id, record in intent['dashboards'].items():
        if not isinstance(record, dict) or any(not isinstance(record.get(field), dict)
                                               for field in ('links', 'placements', 'tiles', 'canvas')):
            raise ValueError('GEOMETRY: incomplete reviewed intent record for ' + str(sheet_id))
    if intent.get('version') != 1:
        raise ValueError('GEOMETRY: reviewed intent is version ' + str(intent.get('version')) +
                         '; this reader understands version 1')
    reviewed = intent['dashboards']
    declared = saved['definition.json']['sheets']
    pages = {sheet['recordGuid']: sheet for sheet in declared}
    if len(pages) != len(declared):
        raise ValueError('GEOMETRY: duplicate sheet identity in the export')
    findings = []
    for sheet_id in sorted(pages):
        if pages[sheet_id]['sheetType'] != 'REPORTING':
            continue
        if sheet_id not in reviewed:
            findings.append(f"{sheet_id} ({pages[sheet_id].get('displayName')}):"
                            ' dashboard is absent from the reviewed intent')
    tiles = placements = 0
    for sheet_id in sorted(reviewed):
        if sheet_id not in pages:
            findings.append(f'{sheet_id}: Missing expected dashboard')
            continue
        if pages[sheet_id]['sheetType'] != 'REPORTING':
            findings.append(f'{sheet_id}: reviewed dashboard is not a dashboard page')
            continue
        want = reviewed[sheet_id]
        where = f"{sheet_id} ({want.get('name')})"
        try:
            current = _page_geometry(saved, sheet_id)
        except (KeyError, TypeError, ValueError) as error:
            findings.append(f'{where}: saved dashboard cannot be read: {error}')
            continue
        if current['canvas'] != want['canvas']:
            findings.append(f"{where}: canvas differs (reviewed {want['canvas']}, saved {current['canvas']})")
        if current['otherEmbeds'] != want.get('otherEmbeds', []):
            findings.append(f"{where}: embedded visual inventory differs "
                            f"(reviewed {want.get('otherEmbeds', [])}, saved {current['otherEmbeds']})")
        for field, label in (('links', 'embedded matrix'), ('placements', 'placement'), ('tiles', 'tile')):
            _diff(where, label, want[field], current[field], findings)
        placed, matrices = len(current['placements']), len(current['links'])
        if placed < matrices:
            findings.append(f'{where}: {placed} placement entries found for {matrices} reviewed '
                            'embedded matrices')
        bounds = current['canvas']
        for field, label in (('placements', 'placement'), ('tiles', 'tile')):
            for key, box in current[field].items():
                if box['width'] <= 0 or box['height'] <= 0:
                    findings.append(f'{where}: {label} {key} has a non-positive size')
                elif (box['x'] < 0 or box['y'] < 0 or box['x'] + box['width'] > bounds['width']
                        or box['y'] + box['height'] > bounds['height']):
                    findings.append(f'{where}: {label} {key} exceeds the canvas')
        tiles += len(current['tiles'])
        placements += len(current['placements'])
    return {'status': 'failed' if findings else 'passed', 'geometrySource': 'saved-export',
            'dashboards': len([page for page in pages.values() if page['sheetType'] == 'REPORTING']),
            'tiles': tiles, 'placements': placements, 'reviewed': len(reviewed), 'findings': findings,
            'rendering': 'not-tested', 'calculation': 'not-tested'}
