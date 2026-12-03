"""Resumable API-only provisioning with explicit per-module fallbacks.

Unsupported requested features are recorded and isolated before compiling the
supported subset. They do not prevent independent application work.
"""
from pathlib import Path
from .codec import load,save,sha,dumps,pack,unpack
from .transport import Client,plan_operation,fresh_export
from .validate import validate_plan,require_public_schema_acceptance
from .surfaces import home_item,home_layout
from .home_fit import EVERYONE, home_content_matches, readable_home_layout, require_published_home

SUPPORTED={'planning.attributes','planning.anchor-measure','planning.conditional-formatting','planning.numeric','planning.formula','planning.native-measure','planning.forecast',
           'planning.pivots','planning.conditional-edit-policy','planning.dimension-id-mapping','planning.filter-context',
           'intelligence.slicers','intelligence.cards','intelligence.charts','intelligence.text','intelligence.embeds','intelligence.matrix','plan.theme','home.text','home.cards','home.visibility'}

def publish_application(config,authored,run):
    """Publish a fully composed, reviewed application and return its delivery evidence."""
    if config.get('authorizedMutation') is not True:
        raise ValueError('Current user authorization required')
    if not isinstance(config.get('name'),str) or not config['name'].strip():
        raise ValueError('The destination file needs a non-empty "name": the Plan display name')
    raw=authored['raw']
    if config['name']!=raw['definition.json']['workloadItemName']:
        raise ValueError('Creation name and authored Plan name differ')
    require_public_schema_acceptance(raw)
    validate_plan(raw)
    from .blend import from_sheet_cache_requirements
    source_cache=from_sheet_cache_requirements(raw,create_sources=True)
    from .public_alignment import check_placements
    dashboards=[check_placements(raw,d) for d in authored.get('dashboardIdentities',[])]
    declared={s['recordGuid'] for s in raw['definition.json']['sheets'] if s['sheetType']=='REPORTING'}
    from .application_defaults import baseline_requested
    if declared!={d['sheetGuid'] for d in dashboards} or (not declared and baseline_requested(authored.get('buildRequest') or {})):
        raise ValueError('Full application requires every Intelligence dashboard and its embedded grid placement')
    run=Path(run);run.mkdir(parents=True,exist_ok=True)
    signature=sha(dumps({'target':{k:config[k] for k in ('apiBase','workspaceId','name') if k in config},
                         'raw':raw,'home':authored.get('home'),'homeSpec':authored.get('homeSpec')}))
    checkpoint=run/'application-target.json'
    if checkpoint.exists():
        if load(checkpoint)!=signature:
            raise ValueError('Resume with the same destination, authored application and Home')
    else:
        save(checkpoint,signature)
    save(run/'source-cache-readiness.json',source_cache)
    client=Client(config['apiBase'],config['tokenEnvironment'],config.get('allowedHosts'),run/'public-api')
    receipt=run/'created-plan.json'
    if (run/'public-api/create-blank.intent.json').exists() or (run/'initial-update.json').exists():
        raise ValueError('This run began with a blank-create deployment. Resume it with its original package.')
    if receipt.exists():
        created=load(receipt)
    else:
        created=plan_operation(client,config['workspaceId'],'create',name=config['name'],
                               definition=pack(raw),label='create-with-definition')
        save(receipt,created)
    plan=created.get('body',{}).get('id')
    if not plan:
        raise ValueError('Create receipt has no Plan ID. Reconcile the submitted operation before retrying.')
    home=home_delivery(authored)
    if home['gap'] is None:
        home['persistence'],error=home_readback(client,config['workspaceId'],plan,authored)
        if error is not None:
            home['error']=error
    else:
        home['persistence']='not-applicable'
    readback={'status':'not-checked','reason':home['persistence']}
    if home['persistence'] in ('present-in-saved-read','not-authored'):
        from .authoring_flow import verify_saved_definition
        report=verify_saved_definition(load(run/'saved-definition.json'),raw,create_sources=True)
        save(run/'saved-verification.json',report)
        source_cache=report.get('sourceCacheReadiness',source_cache)
        save(run/'source-cache-readiness.json',source_cache)
        readback={'status':report['status'],'definition':'saved-definition.json','verification':'saved-verification.json',
                  **({'sourceCacheReadiness':report['sourceCacheReadiness']} if 'sourceCacheReadiness' in report else {}),
                  **({'error':report['error']} if report.get('error') else {})}
    delivery={'planId':plan,'home':home,'dashboards':dashboards,'import':created.get('status'),'savedDefinition':readback,
              'sourceCacheReadiness':source_cache,
              'runtimeValidation':'requires-native-verification' if source_cache['sourceReports'] else 'not-run'}
    delivery['phaseErrors']=delivery_findings(delivery)
    return delivery

def delivery_findings(delivery):
    home=delivery['home'];errors=[]
    if home['gap'] is not None:
        errors.append({'phase':'home-role-content','status':'unsupported','error':home['gap']})
    elif home.get('error'):
        errors.append({'phase':'home-readback' if home['content']!='not-authored' else 'definition-readback',
            'status':'failed' if home['persistence']=='not-in-saved-read' else 'unverified',
            'error':home['error'].rstrip('. ')+'; the Plan ID and run directory stay usable: the same command re-reads without creating a second Plan.'})
    readback=delivery['savedDefinition']
    if readback['status']=='failed':
        errors.append({'phase':'definition-readback','status':'failed','error':readback['error']})
    cache=delivery['sourceCacheReadiness']
    if cache['sourceReports']:
        errors.append({'phase':'source-cache-readiness','status':'unverified',
                      'error':'Source cache readiness is unverified. '+cache['recovery']})
    return errors

def preflight(spec):
    requested=spec.get('requiredCapabilities')
    if not isinstance(requested,list) or not requested: raise ValueError('Agent must enumerate requiredCapabilities from the complete business request')
    unknown=set(requested)-SUPPORTED
    if unknown: raise ValueError('API_CONSTRUCTION_GAP: '+', '.join(sorted(unknown)))
    allowed={'name','sheets','requiredCapabilities','home','dashboards','theme','profile'}
    if set(spec)-allowed: raise ValueError('Unconsumed spec modules: '+', '.join(sorted(set(spec)-allowed)))
    for s in spec['sheets']:
        known={'name','sheetId','visualId','rows','columns','measures','pivots','activePivot','capabilities','pivot',
               'row_expand_state_config','filterContextSettings','superFilterAssignments','header','comments','hidden',
               'dimensionKeyGroups','dimensionKeyOverrides','dimensionIdMappings','dimensionSkipSupport','lookupContextAssignments','context','columnTimeLevels','conditionalFormatting','attributes'}
        if set(s)-known: raise ValueError('Unconsumed/unsupported sheet modules: '+', '.join(sorted(set(s)-known)))
        for m in s['measures']:
            if m['kind'] not in ('Native','Formula','DataInput','Forecast') or m.get('inputKind','Number')!='Number':
                raise ValueError('API_CONSTRUCTION_GAP: complete selected input factory')
        if any(k in s for k in ('data_input_rules','measureModelConfig','advancedLookup','forecast')):
            raise ValueError('API_CONSTRUCTION_GAP: selected feature needs complete API factory')
    if spec.get('home'):
        h=spec['home'];order=h.get('order',1)
        if isinstance(order,bool) or not isinstance(order,int) or order<0: raise ValueError('Invalid Home priority')
        if not isinstance(h.get('show',True),bool): raise ValueError('Home visibility must be Boolean')
        if not isinstance(h.get('roleId',EVERYONE),str) or not h.get('roleId',EVERYONE): raise ValueError('Home role identity required')
        if any(b['type'] not in ('text','preview-cards') for b in spec['home']['blocks']):
            raise ValueError('API_CONSTRUCTION_GAP: Home uploaded assets/advanced nodes')
    return {'status':'passed-construction-subset','runtimeAcceptance':'separate'}

def compile_home(spec):
    items=[]; symbols={}
    for block in spec['blocks']:
        key=block['key']
        if key in symbols: raise ValueError('Duplicate Home block key')
        item=home_item(block['type'],block.get('title',''),block.get('description',''),columns=block.get('columns',4))
        items.append(item);symbols[key]=item['id']
    rows=[{'itemIds':[symbols[k] for k in r['blocks']],**{k:v for k,v in r.items() if k in ('height','widths')}} for r in spec['rows']]
    return readable_home_layout(items,rows,content_width_px=spec.get('contentWidthPx'))

def home_delivery(authored):
    if authored.get('home') is None:
        # No Home was authored: nothing is published and its visibility is left to the product.
        return {'visibility':'not-authored','show':None,'roleId':None,'content':'not-authored','gap':None}
    # The definition itself decides: an Everyone layout placed by build is published content,
    # while a role or priority outside the public transfer stays local.
    published=home_content_matches(authored['raw'],authored.get('home'))
    return {'visibility':'public-create', 'show':authored['raw']['planProperties.json']['properties']['homeLayout']['show'],
            'roleId':authored['homeSpec']['roleId'],
            'content':'passed-in-definition' if published else 'constructed-locally-not-published',
            'gap':None if published else 'Role-specific Home content and priority cannot be published through the documented public Plan transport.'}

def home_readback(client,workspace,plan,authored):
    """Read the created definition back, because placement in the create request is not storage.

    The saved read is the only evidence the target kept the layout, and it stays observational: a
    read that cannot be made is returned as a finding, never reconciled with another write.
    """
    try:
        raw=unpack(fresh_export(client,workspace,plan,'home-readback')['body'])
        save(client.journal.parent/'saved-definition.json',raw)
    except (OSError,ValueError,RuntimeError,KeyError,TypeError,AttributeError) as error:
        return 'read-failed','Home readback could not read the saved definition of '+plan+': '+str(error)
    if authored.get('home') is None:return 'not-authored',None
    try:
        require_published_home(authored['home'],raw,plan)
    except ValueError as error:
        return 'not-in-saved-read',str(error)
    return 'present-in-saved-read',None

def provision(config,model,spec,run):
    from .scope import prepare_scope
    run=Path(run);run.mkdir(parents=True,exist_ok=True)
    scope=prepare_scope(spec,SUPPORTED,model)
    save(run/'scope-coverage.json',scope)
    if not scope['completeOriginalScope']:
        # Scope analysis is a local diagnostic, never permission to deploy a
        # reduced reference-only substitute for the requested application.
        return {'planId':None,'completion':'Requested flow needs documented component phases; no reduced application deployed',
                'coverage':scope['coverage'],'originalScopeComplete':False,'mutation':'none'}
    spec=scope['spec']
    if not spec['sheets']:
        # No fake financial sheet is created from guessed fields or zero values.
        return {'planId':None,'completion':'No independent supported data sheet remains',
                'coverage':scope['coverage'],'originalScopeComplete':False,'mutation':'none'}
    from .planning_presentation import application_defaults,check_application,build_application
    from .application_defaults import baseline_requested
    baseline=baseline_requested(spec)
    if baseline:spec=application_defaults(model,spec)
    preflight(spec)
    if not isinstance(config.get('name'),str) or not config['name'].strip():
        raise ValueError('The destination file needs a non-empty "name": the Plan display name, equal to the spec name')
    if config['name']!=spec['name']: raise ValueError('Creation name and authored Plan name differ')
    if config.get('authorizedMutation') is not True: raise ValueError('Current user authorization required')
    signature=sha(dumps({'model':model,'spec':spec,'target':{k:config[k] for k in ('apiBase','workspaceId','name')}}))
    cp=run/'construction.json'
    if cp.exists():
        authored=load(cp)
        if authored['signature']!=signature: raise ValueError('Resume input drift; reconcile explicitly without recreating the Plan')
    else:
        authored=build_application(model,spec);validate_plan(authored['raw'])
        if baseline:check_application(authored['raw'])
        authored.update(signature=signature,publicSchemas=require_public_schema_acceptance(authored['raw']))
        save(cp,authored)
    require_public_schema_acceptance(authored['raw'])
    from .application_defaults import check_application_defaults,require_delivery_phases
    # A resumed or cached construction must satisfy the baseline its request named.
    if baseline:check_application_defaults(authored['raw'],authored.get('home'))
    from .authoring_flow import require_authored_flow
    contract=require_authored_flow(authored,spec)
    # acceptance.json only summarizes the create-time rectangles, so record what this run reviewed:
    # without it, a later export has no baseline that was not derived from itself.
    from .public_alignment import capture_geometry
    save(run/'dashboard-intent.json',capture_geometry(authored['raw']))
    delivery=publish_application(config,authored,run)
    plan=delivery['planId'];home=delivery['home'];dashboards=delivery['dashboards']
    phase_errors=delivery['phaseErrors']
    if baseline:
        defaults=require_delivery_phases(authored,home_visible=home['show'],dashboard_geometry=[d['sheetGuid'] for d in dashboards],
            dashboard_visibility=[s['recordGuid'] for s in authored['raw']['definition.json']['sheets'] if s['sheetType']=='REPORTING' and not s['isHidden']])
    else:
        # The request did not name the baseline, so this run claims only the import contract.
        defaults={'mandatoryDefaults':'not-requested','importContract':contract,'dashboardSaves':len(dashboards),'runtimeValidation':'not-run'}
    evidence={'planId':plan,'construction':'passed','mandatoryDefaults':defaults,'import':delivery.get('import'),
        'visibilitySource':'public-create','dashboardIntent':'dashboard-intent.json',
        'home':home,'dashboards':dashboards,'savedDefinition':delivery['savedDefinition'],
        'sourceCacheReadiness':delivery['sourceCacheReadiness'],'runtimeValidation':delivery['runtimeValidation'],
        'calculation':'not-tested','inputEdits':'not-tested','connectedPropagation':'not-tested','rendering':'not-tested',
        'completion':'Supported application saved; evaluate retained scope and runtime checks separately',
        'coverage':scope['coverage'],'originalScopeComplete':scope['completeOriginalScope'] and not phase_errors,'phaseErrors':phase_errors}
    save(run/'acceptance.json',evidence);return evidence
