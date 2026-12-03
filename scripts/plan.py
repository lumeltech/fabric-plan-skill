#!/usr/bin/env python3
"""Portable single-file skill runtime. All paths are explicit; no ambient repository."""
import argparse,sys,copy,re,subprocess,os,inspect
from pathlib import Path
from runtime.codec import load,save,unpack,pack,parts,sha,dumps,safe_path,definition_hash
from runtime.construct import build
from runtime.validate import validate_plan,schema_report,require_public_schema_acceptance
ROOT=Path(__file__).resolve().parent
def checked_request(fn,request):
    """Reject a request file that does not fit a local constructor, before anything runs."""
    if not isinstance(request,dict): raise ValueError('Request must be a JSON object')
    try: inspect.signature(fn).bind(None,**request)
    except TypeError as e: raise ValueError('Invalid request: '+str(e)) from None
    return request
def build_parser():
    p=argparse.ArgumentParser(description=__doc__); sp=p.add_subparsers(dest='cmd',required=True)
    ds=sp.add_parser('discover',help='Find bundled guides and supported operations for a business request; local/read-only')
    ds.add_argument('query',nargs='?',default='');ds.add_argument('--module');ds.add_argument('--list',action='store_true');ds.add_argument('--json',action='store_true')
    dl=ds.add_mutually_exclusive_group();dl.add_argument('--limit',type=int,default=3,help='Ranked matches to show (default 3)');dl.add_argument('--all',action='store_true',help='Show every ranked match')
    uc=sp.add_parser('usecase',help='Self-contained five-business-case discovery, complete construction and delivery')
    uc.add_argument('action',choices=['list','show','model','build','complete','deliver']);uc.add_argument('--case');uc.add_argument('--recipe');uc.add_argument('--config');uc.add_argument('--model');uc.add_argument('--run');uc.add_argument('--name');uc.add_argument('--out')
    bi=sp.add_parser('plan-intent',help='Route agent-interpreted business outcomes, dependencies and unresolved decisions; local only')
    bi.add_argument('--input',required=True);bi.add_argument('--out',required=True)
    fm=sp.add_parser('format-matrix',help='Offline typed Matrix style candidate, preserved state and requirement coverage')
    fm.add_argument('--input',required=True);fm.add_argument('--out',required=True)
    dd=sp.add_parser('planning-display-defaults',help='Offline numeric Auto scaling and explicit reset of measure selections to All; retains cards; no live writes')
    dd.add_argument('--input',required=True);dd.add_argument('--out',required=True)
    cp=sp.add_parser('planning-column-presentation',help='Local Planning column expansion, sizing, totals and unrestricted Values cards; no live writes')
    cp.add_argument('--input',required=True);cp.add_argument('--out',required=True);cp.add_argument('--expansion-only',action='store_true')
    for command,hf_help in (
        ('inspect-reference-views','Audit which views a report reference list binds and how; writes the audit locally'),
        ('fit-planning-header','Size Planning header cells from their rendered text; local candidate, no live writes'),
        ('planning-hierarchy-icons','Apply gmate hierarchy icons to Planning rows; local candidate, no live writes')):
        hf=sp.add_parser(command,help=hf_help)
        hf.add_argument('--input',required=True);hf.add_argument('--out',required=True)
    for command,rf_help in (
        ('planning-totals','Set native Planning totals rows on a fresh export; local candidate, no live writes'),
        ('roll-forward-presentation','Carry a resolved Measures-in-Rows hierarchy forward; local candidate, no live writes')):
        rf=sp.add_parser(command,help=rf_help)
        rf.add_argument('--input',required=True);rf.add_argument('--out',required=True)
    iv=sp.add_parser('integrated-variance',help='Style a resolved AC/PY column comparison as native integrated variance; preserve field bindings')
    iv.add_argument('--input',required=True);iv.add_argument('--out',required=True)
    pp=sp.add_parser('present-planning',help='Offline rich description and semantic measure colors from current typed measure records')
    pp.add_argument('--input',required=True);pp.add_argument('--out',required=True)
    mb=sp.add_parser('resolve-measure-binding',help='Construct a typed PowerBI, From Sheets or InfoBridge assignment from exact current catalog identities')
    mb.add_argument('--input',required=True);mb.add_argument('--out',required=True)
    ac=sp.add_parser('check-application-presentation',help='Offline required rich-dashboard coverage for every Planning owner')
    ac.add_argument('--input',required=True);ac.add_argument('--out',required=True)
    ad=sp.add_parser('check-application-defaults',help='Check typography, dashboard coverage, public Home visibility and Home content; role-specific Home content stays local')
    ad.add_argument('--input',required=True);ad.add_argument('--home',required=True);ad.add_argument('--out',required=True)
    for command,pi_help in (
        ('check-planning-properties','Report complete-formatting gaps and non-canonical semantic names; preserves IDs and stored values'),
        ('repair-planning-properties','Rewrite complete-formatting gaps and semantic names to canonical form; preserves IDs and stored values')):
        pi=sp.add_parser(command,help=pi_help)
        pi.add_argument('--input',required=True);pi.add_argument('--out',required=True);pi.add_argument('--model')
    lk=sp.add_parser('leaf-key-mapping',help='Offline leaf ID and ancestor Skip storage defaults; no value migration')
    lk.add_argument('--input',required=True);lk.add_argument('--out',required=True)
    b=sp.add_parser('build',help='Construct a candidate draft from a model and spec; local files only, no workspace writes'); b.add_argument('--model',required=True); b.add_argument('--spec',required=True); b.add_argument('--out',required=True); b.add_argument('--registry')
    ic=sp.add_parser('check-import-contract',help='Verify original requested inputs, formulas and CF against a construction/candidate before import')
    ic.add_argument('--spec',required=True);ic.add_argument('--construction',required=True);ic.add_argument('--candidate');ic.add_argument('--out',required=True);ic.add_argument('--readback',action='store_true')
    v=sp.add_parser('validate',help='Check invariants and public schema acceptance of a raw definition; writes local evidence'); v.add_argument('raw'); v.add_argument('--out',required=True)
    d=sp.add_parser('decode',help='Unpack a definition envelope into its parts and recorded hashes; local files'); d.add_argument('envelope'); d.add_argument('--out',required=True)
    e=sp.add_parser('encode',help='Pack a raw definition into an envelope after the stored-value check'); e.add_argument('raw'); e.add_argument('--out',required=True)
    a=sp.add_parser('audit-layout',help='Report dashboard tile overlaps and gaps from a saved layout response'); a.add_argument('response'); a.add_argument('--gap',type=float,default=0)
    da=sp.add_parser('audit-definition',help='Audit a raw definition to a findings file; --home confirms the saved Everyone Home layout; runtime behavior is verified separately'); da.add_argument('raw'); da.add_argument('--out',required=True); da.add_argument('--capture-intent'); da.add_argument('--intent'); da.add_argument('--home')
    r=sp.add_parser('reference',help='Print a bundled reference guide, its heading list, one heading section, or the table rows that match a text'); r.add_argument('name'); r.add_argument('--heading'); r.add_argument('--rows',help='print only the table rows containing this text, under their header row'); r.add_argument('--list',action='store_true')
    t=sp.add_parser('test',help='Run the unittest suite in a separate process; nothing ships live calls there')
    fre=sp.add_parser('forecast-repair',help='Prepare a scoped ALM update from a working reference sheet')
    fre.add_argument('--baseline',required=True);fre.add_argument('--input',required=True);fre.add_argument('--out',required=True)
    pt=sp.add_parser('repair-powertable-config',help='Local lookup/source metadata candidate; preserves editability, row actions and unrelated parts')
    pt.add_argument('--baseline',required=True);pt.add_argument('--input',required=True);pt.add_argument('--out',required=True)
    ptt=sp.add_parser('powertable-table',help='Configured PowerTable from verified SQL metadata with product column defaults; optional append to a fresh export')
    ptt.add_argument('--input',required=True);ptt.add_argument('--out',required=True);ptt.add_argument('--baseline')
    ptf=sp.add_parser('powertable-features',help='Add PowerTable Forms, Automations or an approval workflow as public definition parts to a fresh export; preserves other parts')
    ptf.add_argument('--baseline',required=True);ptf.add_argument('--input',required=True);ptf.add_argument('--out',required=True)
    plf=sp.add_parser('planning-features',help='Add Planning writeback, inserted rows, scenarios or row templates to a fresh export; preserves other parts')
    plf.add_argument('--baseline',required=True);plf.add_argument('--input',required=True);plf.add_argument('--out',required=True)
    cbp=sp.add_parser('cube-part',help='Append cube partitions, partition measures and mappings to a fresh export; preserves other parts')
    cbp.add_argument('--baseline',required=True);cbp.add_argument('--input',required=True);cbp.add_argument('--out',required=True)
    pra=sp.add_parser('repair-powertable-row-access',help='Give enabled row actions without a Row access selection the product default All users')
    pra.add_argument('--baseline',required=True);pra.add_argument('--out',required=True);pra.add_argument('--input')
    ib=sp.add_parser('construct-bridge',help='Construct an InfoBridge query, merge, join or source payload locally');ib.add_argument('action',choices=['query','planning-source','append','merge','join','sql','editable-source']);ib.add_argument('--input',required=True);ib.add_argument('--out',required=True)
    for command,bm_help in (
        ('bridge-planning-catalog','List the Planning output catalog identities behind an InfoBridge source; local read'),
        ('check-bridge-mappings','Check the InfoBridge planning graph for missing or stale mappings; local read'),
        ('resolve-bridge-output','Resolve one InfoBridge query output to its current Planning identity; local read'),
        ('bind-bridge-outputs','Rebind InfoBridge query outputs to current Planning identities; local candidate')):
        bm=sp.add_parser(command,help=bm_help)
        bm.add_argument('--input',required=True);bm.add_argument('--out',required=True)
    api=sp.add_parser('api',help="Call one public Fabric route: Plan export/list/get read and create/update write, and sql-definition reads a SQL database's project; blank create, rename and delete belong to plan-cli"); api.add_argument('action',choices=['export','create','update','list','get','sql-definition']); api.add_argument('--config',required=True); api.add_argument('--payload'); api.add_argument('--run',required=True); api.add_argument('--label',required=True); api.add_argument('--database',help='SQL database item ID, for sql-definition'); api.add_argument('--schema',help="with --table, save that table's parsed physical columns"); api.add_argument('--table')
    w=sp.add_parser('provision',help='Create or resume a Plan from config, model and spec; writes only to the named destination'); w.add_argument('--config',required=True); w.add_argument('--model',required=True); w.add_argument('--spec',required=True); w.add_argument('--run',required=True)
    ps=sp.add_parser('prepare-scope',help='Map a spec onto supported features with retained scope and per-feature coverage');ps.add_argument('--spec',required=True);ps.add_argument('--model');ps.add_argument('--out',required=True)
    cb=sp.add_parser('construct-native',help='Build one native source object, such as an anchor, rule or navigator, from a request'); cb.add_argument('action',choices=['anchor','number-parameter','input','formula','cube-settings','rule','weighted-rule','powertable-source','powertable-rows','navigator','dimension-mapping','table-column','bridge-consumer','contribution','embedded-planning','planning-blend','attribute-mapping','constant-mapping','repeat-mapping','mapping-table','blend-from-visuals','attribute-refs','dimension-hash','home-layout','query-fields','visual-type','chart-theme','plan-theme','chart-style','chart-filter-audit','consumer-audit','import-bindings','arial-fonts','sql-table','blend-snapshot-merge','definition-patch','lookup-mapping','blend-snapshot-check','blend-snapshot-verify','blend-stage-check','chart-describe','chart-recipes','native-capture-audit','registered-measure']); cb.add_argument('--input',required=True); cb.add_argument('--out',required=True)
    cb.add_argument('--authored',help='construction.json from build, passed to a kind that reads the authored application')
    for command,ti_help in (
        ('check-formula-syntax','Report native comparison-equality defects in a formula; runtime validation not run'),
        ('repair-formula-equality','Rewrite native comparison equality to a supported form; runtime validation not run'),
        ('planning-time-axis','Apply a date axis to a Planning time VisualColumn; local candidate, no live writes'),
        ('planning-time-column','Add an as-of VisualColumn to a baseline definition; local candidate, no live writes')):
        ti=sp.add_parser(command,help=ti_help)
        ti.add_argument('--input',required=True);ti.add_argument('--out',required=True)
        if command=='planning-time-column':ti.add_argument('--baseline',required=True)
    return p
def main():
    args=build_parser().parse_args()
    if hasattr(args,'label') and not re.fullmatch(r'[a-zA-Z0-9_.-]+',args.label): raise ValueError('Unsafe operation label')
    # These helpers construct local candidates only; deployment remains explicit.
    if args.cmd in ('check-formula-syntax','repair-formula-equality'):
        from runtime.formula_syntax import equality_issues,repair_equality
        formula=load(args.input)['formula']
        result=repair_equality(formula) if args.cmd=='repair-formula-equality' else {'issues':equality_issues(formula),'runtimeValidation':'not run'}
        save(args.out,result)
        if args.cmd=='check-formula-syntax' and result['issues']:raise ValueError('Invalid native comparison equality; see result')
    elif args.cmd=='planning-time-axis':
        from runtime.time_authoring import apply_time_axis
        save(args.out,apply_time_axis(**load(args.input)))
    elif args.cmd=='planning-time-column':
        from runtime.time_authoring import add_time_column
        candidate,manifest=add_time_column(load(args.baseline),**load(args.input))
        out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
        save(out/'definition.json',candidate);save(out/'changes.json',manifest)
    elif args.cmd=='repair-powertable-config':
        from runtime.powertable_config import repair_definition
        candidate,manifest=repair_definition(load(args.baseline),**load(args.input))
        out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
        save(out/'definition.json',candidate);save(out/'changes.json',manifest)
        print(dumps(manifest))
    elif args.cmd=='powertable-table':
        from runtime.powertable_factory import table_from_request,add_table_to_definition
        declaration,new_parts,ids=table_from_request(load(args.input))
        out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
        save(out/'powertable.json',{'sheet':declaration,'parts':new_parts,'ids':ids})
        manifest={**ids,'deployment':'not run','runtimeValidation':'not run'}
        if args.baseline:
            save(out/'definition.json',add_table_to_definition(load(args.baseline),declaration,new_parts))
            manifest['candidate']='definition.json'
        save(out/'changes.json',manifest);print(dumps(manifest))
    elif args.cmd in ('powertable-features','repair-powertable-row-access','planning-features','cube-part'):
        from runtime.powertable_features import add_features
        from runtime.powertable_config import backfill_row_access
        from runtime.planning_features import add_planning_features
        from runtime.cube_part import add_cube_part
        fn={'powertable-features':add_features,'repair-powertable-row-access':backfill_row_access,
            'planning-features':add_planning_features,'cube-part':add_cube_part}[args.cmd]
        request=checked_request(fn,load(args.input) if args.input else {})
        candidate,manifest=fn(load(args.baseline),**request)
        out=Path(args.out);out.mkdir(parents=True,exist_ok=True)
        save(out/'definition.json',candidate);save(out/'changes.json',manifest);print(dumps(manifest))
    elif args.cmd=='usecase':
        from runtime import usecases
        if args.case and args.recipe:raise ValueError('Select --case or --recipe, not both')
        selected=load(args.recipe) if args.recipe else args.case
        if args.action=='list':print(dumps(usecases.catalog()))
        elif args.action=='show':
            case=usecases.recipe(selected)
            if args.out:save(args.out,case);print('Saved editable recipe: '+args.out)
            else:print(dumps(case))
        elif args.action=='model':
            if not args.config or not args.run:raise ValueError('usecase model requires --config and --run')
            result=usecases.current_model(load(args.config),args.run)
            print(dumps({'model':str(Path(args.run)/'current-model.json'),'fields':len(result['fields'])}))
        elif args.action=='deliver':
            if not selected or not args.run or not args.config:raise ValueError('usecase deliver requires --case or --recipe, --config and --run')
            config=load(args.config)
            if args.model:
                model=load(args.model)
            else:
                model_path=Path(args.run)/'model/current-model.json'
                model=load(model_path) if model_path.exists() else usecases.current_model(config,str(Path(args.run)/'model'))
            from runtime.usecase_composer import deliver
            result=deliver(selected,config,model,args.run,args.name)
            print(dumps(result))
        elif args.action=='complete':
            if not selected or not args.model or not args.run:raise ValueError('usecase complete requires --case or --recipe, --model and --run')
            from runtime.usecase_composer import complete_recipe
            _,case,name=complete_recipe(selected,load(args.model),args.run,args.name)
            print(dumps({'name':name,'expected':case['expected'],'status':'complete connected recipe; runtime validation not run'}))
        else:
            if not selected or not args.model or not args.run:raise ValueError('usecase build requires --case or --recipe, --model and --run')
            _,case,name=usecases.prepare(selected,load(args.model),args.run,args.name)
            print(dumps({'name':name,'expected':case['expected'],'status':'local base only; requested recipe extensions are not deployed','runtimeValidation':'not run'}))
    elif args.cmd=='plan-intent':
        from runtime.business_intent import plan_intent
        save(args.out,plan_intent(load(args.input)))
        print('Saved business decisions and execution routes; no live actions.')
    elif args.cmd=='discover':
        from runtime.discovery import discover,render
        result=discover(args.query,args.module,None if args.all else args.limit)
        print(dumps(result) if args.json else render(result,compact=args.list or not(args.query or args.module)))
    elif args.cmd=='resolve-measure-binding':
        from runtime.measure_bindings import resolve_measure
        save(args.out,resolve_measure(**load(args.input)))
        print('Saved source-specific binding; no runtime validation.')
    elif args.cmd=='present-planning':
        from runtime.planning_presentation import apply_presentation
        save(args.out,apply_presentation(**load(args.input)))
        print('Saved presentation candidate; runtime not checked.')
    elif args.cmd=='check-application-defaults':
        from runtime.application_defaults import check_application_defaults
        save(args.out,check_application_defaults(load(args.input),load(args.home)))
    elif args.cmd=='check-application-presentation':
        from runtime.planning_presentation import check_application
        save(args.out,check_application(load(args.input)))
    elif args.cmd=='integrated-variance':
        from runtime.integrated_variance import apply_integrated_variance
        save(args.out,apply_integrated_variance(load(args.input)))
        print('Saved integrated-variance candidate; no live writes or runtime validation.')
    elif args.cmd=='planning-display-defaults':
        from runtime.display_defaults import planning_display_defaults
        save(args.out,planning_display_defaults(**load(args.input)))
        print('Saved numeric Auto/filter candidate; no live writes or runtime validation.')
    elif args.cmd=='planning-column-presentation':
        from runtime.column_presentation import expand_columns,apply_column_presentation
        save(args.out,(expand_columns if args.expansion_only else apply_column_presentation)(load(args.input)))
        print('Saved Planning column candidate; no runtime validation.')
    elif args.cmd in ('planning-totals','roll-forward-presentation'):
        from runtime.roll_forward import apply_totals_defaults,roll_forward_presentation
        fn=apply_totals_defaults if args.cmd=='planning-totals' else roll_forward_presentation
        save(args.out,fn(**load(args.input)))
        print('Saved local presentation candidate; no live writes or runtime validation.')
    elif args.cmd in ('fit-planning-header','planning-hierarchy-icons'):
        from runtime.header_sizing import fit_header,apply_hierarchy_icons
        fn=fit_header if args.cmd=='fit-planning-header' else apply_hierarchy_icons
        save(args.out,fn(**load(args.input)))
        print('Saved local presentation candidate; no live writes or runtime validation.')
    elif args.cmd=='format-matrix':
        from runtime.matrix_formatting import compile_formatting
        save(args.out,compile_formatting(**load(args.input)))
        print('Saved local formatting candidate and coverage; rendering not verified.')
    elif args.cmd in ('check-planning-properties','repair-planning-properties'):
        from runtime.planning_integrity import check_properties,repair_properties
        data=load(args.input);model=load(args.model) if args.model else None
        fn=repair_properties if args.cmd=='repair-planning-properties' else check_properties
        save(args.out,fn(data,model));print('Planning integrity result saved; no runtime validation.')
    elif args.cmd=='leaf-key-mapping':
        from runtime.dimension_mapping import leaf_key_mapping
        save(args.out,leaf_key_mapping(**load(args.input)))
        print('Saved local mapping; visible assignments unchanged; no stored-value migration.')
    elif args.cmd=='forecast-repair':
        from runtime.forecast_repair import repair_definition
        result,summary=repair_definition(load(args.baseline),**load(args.input))
        save(args.out,result);save(str(args.out)+'.changes.json',summary)
        print('Scoped Forecast update prepared; publish with plan.py api update')
    elif args.cmd=='build':
        from runtime.identity import Registry
        from runtime.planning_presentation import build_application
        result=build_application(load(args.model),load(args.spec),Registry(load(args.registry)) if args.registry else None)
        out=Path(args.out); out.mkdir(parents=True,exist_ok=True)
        for k in ('raw','envelope','registry','identities','dashboardIdentities','presentationCheck','defaultsCheck','home','homeSpec','evidence','buildRequest','importContract'):
            if k in result: save(out/(k+'.json'),result[k])
        save(out/'construction.json',result)
        public_schemas=require_public_schema_acceptance(result['raw'])
        save(out/'validation.json',{'invariants':validate_plan(result['raw']),'publicSchemas':public_schemas})
        print('Constructed draft in '+str(out.resolve())+'; target initialization and runtime acceptance remain required.')
    elif args.cmd=='check-import-contract':
        from runtime.authoring_flow import require_import_contract,verify_authored
        construction=load(args.construction)
        raw=unpack(load(args.candidate)) if args.candidate else None
        report=require_import_contract(load(args.spec),construction,raw)
        if args.readback:
            if raw is None:raise ValueError('READBACK: --readback needs the saved export passed to --candidate')
            report['savedExport']=verify_authored(raw,construction['raw'])
            print('Authored fields read back from the passed export.')
        save(args.out,report)
        print('Requested base contents retained; static check only.')
    elif args.cmd=='validate': save(args.out,{'invariants':validate_plan(load(args.raw)),'publicSchemas':schema_report(load(args.raw))}); print('Validation evidence written')
    elif args.cmd=='decode':
        env=load(args.envelope); out=Path(args.out); out.mkdir(parents=True,exist_ok=True); raw=unpack(env)
        save(out/'decoded.json',raw); save(out/'definition-envelope.json',env)
        for name,b in parts(env).items():
            target=out/'parts'/name; target.parent.mkdir(parents=True,exist_ok=True); target.write_bytes(b)
        save(out/'hashes.json',{k:sha(b) for k,b in parts(env).items()}); print('Decoded '+str(len(raw))+' parts')
    elif args.cmd=='encode':
        from runtime.planning_integrity import check_definition
        raw=load(args.raw);check_definition(raw);save(args.out,pack(raw))
    elif args.cmd=='audit-layout':
        from runtime.layout import audit
        print(audit(load(args.response),gap=args.gap))
    elif args.cmd=='audit-definition':
        from runtime.definition_audit import audit_definition
        from runtime.public_alignment import audit_geometry,capture_geometry
        if args.intent and args.capture_intent:
            raise ValueError('GEOMETRY: capture and compare are separate reads; a reviewed baseline cannot audit the definition it came from')
        raw=load(args.raw);report=audit_definition(raw)
        if args.capture_intent:
            save(args.capture_intent,capture_geometry(raw))
            print('Reviewed dashboard geometry recorded; compare a later export against it.')
        if args.intent:
            report['dashboardGeometry']=audit_geometry(raw,load(args.intent))
            print('Saved dashboard geometry compared with the reviewed intent.')
        if args.home:
            from runtime.home_fit import require_published_home
            report['everyoneHome']=require_published_home(load(args.home),raw,args.raw)
            print('Everyone Home layout confirmed in the definition.')
        save(args.out,report);print('Saved definition audit; runtime behavior remains separate.')
    elif args.cmd=='reference':
        name=safe_path(args.name)
        references=(ROOT.parent/'references').resolve(); path=(references/name).resolve()
        if not name.parts or any(part.startswith('.') for part in name.parts) or not path.is_relative_to(references):
            raise ValueError('Use bundled reference path')
        text=path.read_text(encoding='utf-8-sig'); lines=text.splitlines()
        if args.list: print('\n'.join(f'{i+1}: {s}' for i,s in enumerate(lines) if s.startswith('#')))
        elif args.heading:
            starts=[i for i,s in enumerate(lines) if s.lstrip('# ').casefold()==args.heading.casefold() and s.startswith('#')]
            if len(starts)!=1: raise ValueError('Heading missing or ambiguous; use --list')
            start=starts[0]; level=len(lines[start])-len(lines[start].lstrip('#')); end=len(lines)
            for i in range(start+1,len(lines)):
                if lines[i].startswith('#') and len(lines[i])-len(lines[i].lstrip('#'))<=level: end=i; break
            print('\n'.join(lines[start:end]))
        elif args.rows:
            # A worked-case table can be thousands of tokens; print only its matching rows.
            needle=args.rows.casefold(); rule=re.compile(r'^\|[\s:|-]+\|$'); out=[]; table=None; shown=False
            for i,s in enumerate(lines):
                if not s.startswith('|'): table=None; continue
                if table is None and i+1<len(lines) and rule.match(lines[i+1].strip()): table=[s,lines[i+1]]; shown=False; continue
                if rule.match(s.strip()) or table is None or needle not in s.casefold(): continue
                if not shown: out+=table; shown=True
                out.append(s)
            if not out: raise ValueError('No table row matches '+args.rows+'; use --list or read the guide')
            print('\n'.join(out))
        else: print(text)
    elif args.cmd in ('bridge-planning-catalog','check-bridge-mappings','resolve-bridge-output','bind-bridge-outputs'):
        from runtime import bridge_identity
        request=load(args.input)
        if args.cmd=='bridge-planning-catalog':result=bridge_identity.planning_catalog(**request)
        elif args.cmd=='resolve-bridge-output':result=bridge_identity.resolve_planning_output(**request)
        elif args.cmd=='bind-bridge-outputs':result=bridge_identity.rebind_planning_outputs(**request)
        else:result=bridge_identity.check_planning_graph(request)
        save(args.out,result);print('Prepared local InfoBridge identity result; no live writes or runtime validation.')
    elif args.cmd=='construct-bridge':
        from runtime import bridge,bridge_operations
        factories={'query':bridge_operations.construct_query,'planning-source':bridge.planning_source,'append':bridge_operations.append_queries,'merge':bridge_operations.merge_queries,'join':bridge_operations.join_queries,'sql':bridge_operations.sql_source,'editable-source':bridge_operations.editable_source}
        result=factories[args.action](**load(args.input))
        if isinstance(result,tuple):result={'source':result[0],'linkedQueries':result[1]}
        save(args.out,result);print('Constructed InfoBridge payload; import, output catalog and values require destination API readback.')
    elif args.cmd=='test':
        # A separate process keeps the suite on this extracted runtime; the flag marks the run,
        # and each test that needs isolation patches its own socket.
        env=dict(os.environ); env['FABRIC_SKILL_OFFLINE_TEST']='1'; env['PYTHONPATH']=os.pathsep.join(filter(None,[str(ROOT),env.get('PYTHONPATH')]))
        r=subprocess.run([sys.executable,'-m','unittest','discover','-s',str(ROOT.parent/'tests'),'-v'],cwd=str(ROOT.parent),env=env)
        if r.returncode: raise SystemExit(r.returncode)
    elif args.cmd=='inspect-reference-views':
        from runtime.reference_views import audit
        save(args.out,audit(**load(args.input)))
    elif args.cmd=='construct-native':
        from runtime import input_factories,rule_factories,powertable_factory,navigator_api,dimension_mapping,table_columns,connected_components,page_parameters,anchor_measures,blend
        from runtime import attribute_formulas,dimension_hash,home_fit,consumer_bindings,intelligence,ibcs_charts,ibcs_report,chart_styling,chart_filters,application_typography,sql_definition
        from runtime import blend_snapshot,codec,reference_views,measure_bindings
        from runtime.cube_contract import multi_dimension_settings
        factories={'anchor':anchor_measures.apply_anchors,'number-parameter':page_parameters.number_parameter,'input':input_factories.input_create,'formula':input_factories.formula_create,'rule':rule_factories.new_rule,'weighted-rule':rule_factories.measure_weighted_rule,
          'powertable-source':powertable_factory.source_request,'powertable-rows':powertable_factory.row_save,'navigator':navigator_api.state,
          'dimension-mapping':dimension_mapping.dimension_mapping,'table-column':table_columns.column_config,
          'bridge-consumer':connected_components.bridge_consumer,'contribution':connected_components.contribution,
          'embedded-planning':connected_components.embedded_planning,'cube-settings':multi_dimension_settings,
          'planning-blend':blend.planning_blend,
          'attribute-mapping':blend.planning_attribute_mapping,'constant-mapping':blend.planning_constant_mapping,
          'repeat-mapping':blend.planning_repeat_mapping,'mapping-table':blend.planning_mapping_table,
          'blend-from-visuals':blend.blend_application,'attribute-refs':attribute_formulas.attribute_refs,
          'dimension-hash':dimension_hash.layout_identity,'home-layout':home_fit.home_content,
          'query-fields':consumer_bindings.proven_output_fields,'visual-type':intelligence.classify_visual,
          'chart-theme':ibcs_charts.apply_chart_theme,'plan-theme':ibcs_report.set_plan_theme,
          'chart-style':chart_styling.apply_chart_style,'chart-filter-audit':chart_filters.audit_chart_filters,
          'consumer-audit':consumer_bindings.audit_visual_consumers,'import-bindings':consumer_bindings.restore_import_bindings,
          'arial-fonts':application_typography.normalize_arial,'sql-table':sql_definition.physical_table,
          'blend-snapshot-merge':blend_snapshot.merge_snapshot,'definition-patch':codec.patch,'lookup-mapping':blend.lookup_mapping,
          'blend-snapshot-check':blend_snapshot.check_authored,'blend-snapshot-verify':blend_snapshot.verify_snapshot,
          'blend-stage-check':blend_snapshot.require_stage_success,'chart-describe':ibcs_charts.describe,
          'chart-recipes':ibcs_charts.recipes,'native-capture-audit':reference_views.audit_native_capture,
          'registered-measure':measure_bindings.registered_measure}
        request=load(args.input)
        if args.authored:request['authored']=load(args.authored)
        result=factories[args.action](**request)
        if args.action=='import-bindings':result={'properties':result[0],'changes':result[1]}
        # The two checks raise on a failure and return nothing when they pass.
        if args.action in ('blend-snapshot-check','blend-stage-check'):result={'passed':True}
        if args.action=='blend-snapshot-verify' and result is None:
            result={'compared':False,'reason':'the expected definition holds no connectedPlanning/blend.json'}
        save(args.out,result);print('Constructed source-contract payload; destination compatibility/execution not yet verified.')
    elif args.cmd=='prepare-scope':
        from runtime.scope import prepare_scope
        from runtime.workflow import SUPPORTED
        save(args.out,prepare_scope(load(args.spec),SUPPORTED,load(args.model) if args.model else None));print('Prepared retained scope and per-feature coverage.')
    elif args.cmd=='provision':
        from runtime.workflow import provision
        result=provision(load(args.config),load(args.model),load(args.spec),args.run)
        print(('Created/resumed Plan '+result['planId']+'; see acceptance.json for exact evidence stages.') if result.get('planId') else 'No independent supported sheet remains; see scope-coverage.json.')
    elif args.cmd=='api':
        from runtime.transport import Client,plan_operation,reject_duplicate_plan_name,validate_destination,model_reference_guard
        c=load(args.config); payload=load(args.payload) if args.payload else None
        if args.action not in ('export','list','get'):
            if args.action in ('create','update'):
                if not payload: raise ValueError('Full reviewed payload required')
                raw=unpack(payload)
                validate_plan(raw)
                # A saved export can fail the public-schema check on native parts. It is sent as is only
                # when the destination names that exact export by the hash `api export` recorded for it.
                reviewed=c.get('reviewedSavedExport')
                if reviewed is None: require_public_schema_acceptance(raw)
                elif reviewed!=definition_hash(payload):
                    raise ValueError('reviewedSavedExport must be the baselineSha256 that api export recorded for this exact payload')
        validate_destination(c,args.action)
        client=Client(c['apiBase'],c['tokenEnvironment'],c.get('allowedHosts'),Path(args.run)/'api')
        if args.action=='sql-definition':
            from runtime.sql_definition import read_sql_project,physical_table
            if not args.database: raise ValueError('sql-definition requires --database')
            if bool(args.schema)!=bool(args.table): raise ValueError('Pass --schema and --table together')
            _,scripts=read_sql_project(client,c['workspaceId'],args.database,args.label)
            result={'sqlDatabaseId':args.database,'parts':scripts}
            if args.table:
                prefix='CREATE TABLE ['+args.schema+'].['+args.table+']'
                found=[text for text in scripts.values() if text.lstrip().startswith(prefix)]
                if len(found)!=1: raise ValueError('Expected one CREATE TABLE script for '+prefix[13:]+' in the SQL project, found '+str(len(found)))
                result={'sqlDatabaseId':args.database,'table':physical_table(found[0],args.schema,args.table)}
            save(Path(args.run)/'result.json',result); print('Saved SQL project metadata (read only); it proves no SQL credential, rendering or row-save access.')
            return
        if args.action=='create':
            name=payload.get('displayName') if isinstance(payload,dict) else c.get('name')
            if not isinstance(name,str): name=c.get('name')
            reject_duplicate_plan_name(client,c['workspaceId'],name)
            c=dict(c,name=name)
        if args.action in ('create','update') and payload:
            raw=unpack(payload)
            model_reference_guard(raw,c)
        result=plan_operation(client,c['workspaceId'],args.action,c.get('planId'),payload,c.get('name'),label=args.label,baseline_hash=c.get('baselineSha256'))
        if args.action=='export':
            result['baselineSha256']=definition_hash(result['body'])
        save(Path(args.run)/'result.json',result); print('Saved API result; inspect status; runtime behavior is not verified.')
if __name__=='__main__':
    try: main()
    except (ValueError,RuntimeError,KeyError) as e: print(type(e).__name__+': '+str(e),file=sys.stderr); raise SystemExit(2)
