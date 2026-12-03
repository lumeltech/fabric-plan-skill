"""Protect the requested import contents; never invent a replacement workflow.

Checks are local definition checks, not proof of backend initialization or UI
behavior. The original request must be captured before any scope transformation.
"""
import copy,decimal


def require_base_input_contract(measure):
    if measure.get('kind')=='DataInput' and (
            'typed' in measure or measure.get('inputKind','Number')!='Number'):
        raise ValueError('UNSUPPORTED_BASE_INPUT: '+measure.get('key','?')+
            ' needs its documented typed-input phase; do not cast it to Number or strip other measures')
    if 'visualColumn' in measure:
        raise ValueError('Use the documented visual_column option; visualColumn is not a consumed builder field')


def require_import_contract(requested_spec,authored,raw=None):
    """Verify unfiltered base requirements against a construction or candidate.

    Unimplemented phases belong in a recipe's explicit post section, never
    in a rewritten/stripped base specification. Real reference-only requests are
    valid. No dummy input is required or invented.
    """
    raw=authored['raw'] if raw is None else raw
    declarations=raw['definition.json']['sheets']
    identities={i['sheetId']:i for i in authored['identities']}
    checked=rules_checked=0
    for sheet in requested_spec['sheets']:
        matches=[s for s in declarations if s['sheetType']=='PLANNING' and s['displayName']==sheet['name']]
        if len(matches)!=1:raise ValueError('IMPORT_CONTRACT: missing or ambiguous requested sheet '+sheet['name'])
        identity=identities.get(matches[0]['recordGuid'])
        if not identity:raise ValueError('IMPORT_CONTRACT: missing authored identity for '+sheet['name'])
        prefix=f"sheets/{identity['sheetId']}/visuals/{identity['visualId']}/"
        records=raw.get(prefix+'dataInput.json',{}).get('columns',[])
        vs=raw.get(prefix+'properties.json',{}).get('properties',{}).get('visualState',{})
        for m in sheet['measures']:
            require_base_input_contract(m)
            mid=identity['measures'].get(m['key'])
            found=[r for r in records if r['measureGuid']==mid]
            if len(found)!=1:raise ValueError('IMPORT_CONTRACT: missing or duplicate '+sheet['name']+'/'+m['key'])
            meta=found[0]['columnMeta'];kind=meta['measure_type']
            if m.get('visual_column'):
                kind=kind.get('VisualColumn',{})
            if set(kind)!={m['kind']}:
                raise ValueError('IMPORT_CONTRACT: changed measure kind '+sheet['name']+'/'+m['key'])
            if m['kind']=='DataInput' and set(kind['DataInput'].get('column_type',{}))!={'Number'}:
                raise ValueError('IMPORT_CONTRACT: changed Number input '+m['key'])
            if m['kind']=='Formula':
                from .construct import expression
                if kind['Formula'].get('formula')!=expression(m['formula'],identity['measures']):
                    raise ValueError('IMPORT_CONTRACT: changed formula '+m['key'])
            if not any(r['id']==mid for r in vs.get('manage_measures',[])):
                raise ValueError('IMPORT_CONTRACT: unregistered measure '+m['key'])
            checked+=1
        requested_anchors = [dict(m['anchor'], measure_id=identity['measures'][m['key']])
                             for m in sheet['measures'] if 'anchor' in m]
        if requested_anchors:
            from .anchor_measures import apply_anchors
            props = raw[prefix+'properties.json']['properties']
            seed = copy.deepcopy(props)
            for member in seed['visualState']['manage_measures']:
                member.pop('anchor_config', None)
            expected = apply_anchors(seed, identity['visualId'], requested_anchors)['properties']['visualState']
            members = {m['id']:m for m in vs.get('manage_measures', [])}
            for member in expected['manage_measures']:
                if member.get('anchor_config'):
                    actual = members[member['id']].get('anchor_config', {})
                    if any(actual.get(k) != v for k,v in member['anchor_config'].items()):
                        raise ValueError('IMPORT_CONTRACT: missing or altered anchor '+member['id'])
            if expected['totals_config'] != vs.get('totals_config'):
                raise ValueError('IMPORT_CONTRACT: required anchor entry total hidden')
        if sheet.get('conditionalFormatting'):
            from .matrix_formatting import compile_formatting,symbolic_rules
            seed=copy.deepcopy(vs)
            seed.pop('cfProps',None);seed.pop('jet_cfProps',None)
            expected=compile_formatting(seed,{'rules':symbolic_rules(sheet['conditionalFormatting'],identity['measures'])})['state']
            for store in ('cfProps','jet_cfProps'):
                for rule in expected[store]['rules']:
                    found=[r for r in vs.get(store,{}).get('rules',[]) if r.get('name')==rule['name']]
                    if len(found)!=1 or any(found[0].get(k)!=v for k,v in rule.items()):
                        raise ValueError('IMPORT_CONTRACT: missing or altered CF '+sheet['name']+'/'+rule['name'])
            rules_checked+=len(sheet['conditionalFormatting'])
    return {'status':'passed','sheets':len(requested_spec['sheets']),'measures':checked,
            'conditionalFormattingRules':rules_checked,'evidence':'static-definition','runtime':'not-tested'}


def require_authored_flow(authored,requested_spec=None,raw=None):
    request=requested_spec if requested_spec is not None else authored.get('buildRequest')
    if request is None:
        raise ValueError('IMPORT_CONTRACT: original base buildRequest is required; rebuild locally from the requested spec')
    return require_import_contract(request,authored,raw)


# The builder writes this sheet field as an empty list for a later dashboard phase to resolve; a
# populated one is authored embed content and must survive the write. Display stacking order is
# verified by the layout auditor instead.
DEFERRED_SHEET_FIELDS=('reactiveVisualProperties',)


def contains(actual,expected,path='authored'):
    """Require every authored field in a saved value, allowing entries the service added.

    Lists stay positional and keep their length, so an entry appended inside a list belongs to the
    surface auditor owning that list. A Boolean never reads as a number and vice versa, and numbers
    compare as decimal values so an exact-number export matches an authored float.
    """
    if isinstance(expected,dict):
        if not isinstance(actual,dict):raise ValueError('READBACK: shape '+path)
        for k,v in expected.items():
            if k not in actual:raise ValueError('READBACK: missing field '+path+'/'+k)
            contains(actual[k],v,path+'/'+k)
    elif isinstance(expected,list):
        if not isinstance(actual,list) or len(actual)!=len(expected):raise ValueError('READBACK: list '+path)
        for i,v in enumerate(expected):contains(actual[i],v,path+'/'+str(i))
    elif isinstance(expected,bool) or isinstance(actual,bool):
        if type(actual) is not type(expected) or actual!=expected:raise ValueError('READBACK: Boolean '+path)
    elif isinstance(expected,(int,float,decimal.Decimal)) and isinstance(actual,(int,float,decimal.Decimal)):
        if decimal.Decimal(str(actual))!=decimal.Decimal(str(expected)):raise ValueError('READBACK: number '+path)
    elif actual!=expected:raise ValueError('READBACK: value '+path)


def _create_readback_parts(actual,expected):
    from .public_alignment import fresh_matrix_ids,map_source_visuals
    source_ids={entry['visualId']:guid for guid,entry in fresh_matrix_ids(expected['definition.json']['sheets']).items()}
    actual=map_source_visuals(actual,source_ids);expected=map_source_visuals(expected,source_ids)
    for doc in (actual,expected):
        for p,part in doc.items():
            if p.endswith('/sheet.json') and isinstance(part,dict):
                for rvp in (part.get('properties') or {}).get('reactiveVisualProperties') or []:
                    if isinstance(rvp,dict) and isinstance(rvp.get('visualId'),str) and rvp['visualId'] in source_ids:
                        rvp['visualId']=source_ids[rvp['visualId']]
    return actual,expected


def verify_authored(actual,expected,*,create_sources=False):
    """Read a saved export back against what was authored, resolving identity by record.

    Sheet and visual enumeration order are not evidence, so sheets match on recordGuid and visuals
    on visualId. Authored fields surviving the write says nothing about formula evaluation, stored
    cell values or dashboard geometry. Only a new create may resolve ordinal source IDs.
    """
    if create_sources:
        actual,expected=_create_readback_parts(actual,expected)
    root=actual['definition.json'];want=expected['definition.json']
    if 'semanticModelReference' in want:
        contains(root.get('semanticModelReference'),want['semanticModelReference'],'semanticModelReference')
    sheets={s['recordGuid']:s for s in root['sheets']}
    if len(sheets)!=len(root['sheets']):raise ValueError('READBACK: duplicate exported sheet identity')
    declared={s['recordGuid']:s for s in want['sheets']}
    if len(declared)!=len(want['sheets']):raise ValueError('READBACK: duplicate authored sheet identity')
    visuals=0
    for guid,s in declared.items():
        if guid not in sheets:raise ValueError('READBACK: missing authored sheet '+str(s.get('displayName')))
        current=sheets[guid]
        contains(current,{k:v for k,v in s.items() if k not in ('order','workloadItemEntityVisuals')},'sheet/'+guid)
        listed=current.get('workloadItemEntityVisuals',[]);exported={v['visualId']:v for v in listed}
        authored_list=s.get('workloadItemEntityVisuals',[]);authored={v['visualId']:v for v in authored_list}
        if len(exported)!=len(listed):raise ValueError('READBACK: duplicate exported visual identity on '+guid)
        if len(authored)!=len(authored_list):raise ValueError('READBACK: duplicate authored visual identity on '+guid)
        if set(exported)!=set(authored):
            raise ValueError('READBACK: visual identity inventory differs on sheet '+guid)
        for vid,v in authored.items():contains(exported[vid],v,'sheet/'+guid+'/visual/'+vid)
        visuals+=len(authored)
    for name,want_part in expected.items():
        if name=='definition.json':continue
        if name not in actual:raise ValueError('READBACK: missing authored part '+name)
        if name.endswith('/dataInput.json'):
            columns=actual[name].get('columns',[]);records={c['measureGuid']:c for c in columns}
            if len(records)!=len(columns):raise ValueError('READBACK: duplicate exported input identity')
            for c in want_part.get('columns',[]):
                if c['measureGuid'] not in records:raise ValueError('READBACK: missing input record')
                contains(records[c['measureGuid']],c,name+'/'+str(c['measureGuid']))
        elif name.endswith('/sheet.json'):
            part=copy.deepcopy(want_part);props=part.get('properties')
            if isinstance(props,dict):
                for k in DEFERRED_SHEET_FIELDS:
                    if props.get(k)==[]:props.pop(k)
            contains(actual[name],part,name)
        else:contains(actual[name],want_part,name)
    return {'status':'passed-authored-fields','sheets':len(declared),'parts':len(expected)-1,
            'visuals':visuals,'nativeCalculation':'not-tested','dashboardGeometry':'not-checked',
            'runtime':'not-run'}


def verify_saved_definition(actual,expected,*,create_sources=False):
    """Keep authored acceptance separate from schemas of service-added companions."""
    from .validate import require_public_schema_acceptance,schema_report
    from .public_alignment import capture_geometry,audit_geometry
    result={'status':'passed-authored-definition',
            'serviceAddedParts':schema_report({p:v for p,v in actual.items() if p not in expected}),
            'runtime':'not-tested'}
    try:
        from .blend import from_sheet_cache_requirements,validate_blend_references
        result['blendReferences']=validate_blend_references(actual)
        result['sourceCacheReadiness']=from_sheet_cache_requirements(actual,create_sources=create_sources)
        result['authoredFields']=verify_authored(actual,expected,create_sources=create_sources)
        result['authoredSchemas']=require_public_schema_acceptance({p:actual[p] for p in expected})
        geometry_actual,geometry_expected=_create_readback_parts(actual,expected) if create_sources else (actual,expected)
        result['geometry']=audit_geometry(geometry_actual,capture_geometry(geometry_expected))
        if result['geometry']['status']!='passed':
            raise ValueError('READBACK: dashboard geometry differs: '+'; '.join(result['geometry']['findings']))
    except (ValueError,KeyError) as error:
        result.update(status='failed',error=str(error))
    return result
