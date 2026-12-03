"""HTTPS transport, mutation journals, bounded LRO polling, explicit auth context.
No implicit endpoint discovery guesses. Supply metadata-resolved API roots.
"""
import urllib.request, urllib.error, urllib.parse, email.utils, datetime, time, os, base64, json, re, subprocess
from pathlib import Path
from .codec import load, loads, dumps, save, sha, definition_hash
from uuid import uuid4
FABRIC_SKILL_HEADER='x-ms-fabric-skill'
# One source for the skill's name: the SKILL.md front matter, which is also the telemetry value.
FABRIC_SKILL_NAME=re.search(r'^name:\s*["\']?([\w-]+)',(Path(__file__).resolve().parents[2]/'SKILL.md').read_text(encoding='utf-8'),re.M)[1]
class HttpError(RuntimeError):
    def __init__(self,status,body=None):
        self.status=status; self.body=body
        self.category="authentication" if status in (401,403) else "http-error"
        super().__init__("HTTP "+str(status))
def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def retry_seconds(headers,default=2):
    s=headers.get('retry-after')
    if s is None: return default
    try: return max(0,int(s))
    except ValueError:
        try: return max(0,(email.utils.parsedate_to_datetime(s)-datetime.datetime.now(datetime.timezone.utc)).total_seconds())
        except (ValueError,TypeError): return default
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None  # pragma: no cover  only reached by a live redirect, which the connected eval tier drives
# The only public Fabric REST routes this client calls, shared with tools/http.cjs.
PUBLIC_ROUTE=re.compile(json.loads((Path(__file__).with_name('public_routes.json')).read_text(encoding='utf-8'))['pattern'])

# Keys whose value is a credential: any key ending in one of these words, for example
# accessToken, refresh_token or client_secret. Paging cursors end in "token" too but
# carry no credential, and must stay in the journal so a labelled call can resume.
SECRET_KEY_SUFFIXES=('token','secret','password','authorization')
NOT_SECRET_KEYS={'continuationtoken','nextpagetoken','pagetoken'}
def is_secret_key(key):
    k=str(key).casefold()
    return k not in NOT_SECRET_KEYS and k.endswith(SECRET_KEY_SUFFIXES)

class Client:
    def __init__(self,base,token_env,allowed_hosts=None,journal=None,adapter=None,sleep=time.sleep):
        self.base=base.rstrip('/'); self.token_env=token_env
        p=urllib.parse.urlsplit(self.base)
        host=p.netloc
        if p.scheme!='https' or host!='api.fabric.microsoft.com' or p.path.rstrip('/')!='/v1':
            raise ValueError('Expected the public Fabric API base https://api.fabric.microsoft.com/v1')
        if allowed_hosts is not None and host not in allowed_hosts:
            raise ValueError('API host is outside the explicitly allowed hosts')
        self.journal=Path(journal or 'run'); self.journal.mkdir(parents=True,exist_ok=True)
        self.adapter=adapter or self._http; self.sleep=sleep
        self.check_url(base)
    def check_url(self,url):
        p=urllib.parse.urlsplit(url)
        if p.scheme!='https' or p.netloc!='api.fabric.microsoft.com' or p.fragment:
            raise ValueError('Unapproved HTTPS endpoint')
        # Match the raw path: no decoding or dot-segment normalisation before the check.
        if not PUBLIC_ROUTE.match(p.path):
            raise ValueError('Expected a public Fabric API endpoint')
        return url
    def _token(self):
        t=os.environ.get(self.token_env)
        if not t: raise ValueError('Set '+self.token_env+' in the process environment')
        # JWT expiration is only a preflight convenience, not signature verification.
        if t.count('.')==2:
            try: c=json.loads(base64.urlsafe_b64decode(t.split('.')[1]+'==='))
            except Exception: c={}
            if c.get('exp',float('inf'))<=time.time()+5: raise ValueError('AUTH_EXPIRED: renew environment credential and resume')
        return t
    def _http(self,method,url,headers,body):  # pragma: no cover  real HTTPS, so unit tests inject an adapter and the connected eval tier drives this
        node=os.environ.get('FABRIC_PLAN_HTTP_NODE')
        if node:
            # Optional managed-Windows transport. Credentials travel over stdin, not argv/files.
            script=Path(__file__).resolve().parent.parent/'tools/http.cjs'
            request={'method':method,'url':url,'headers':headers,'bodyBase64':base64.b64encode(body).decode() if body is not None else None}
            r=subprocess.run([node,'--use-system-ca',str(script)],input=dumps(request),text=True,encoding='utf-8',capture_output=True,timeout=70)
            if r.returncode: raise RuntimeError('Node HTTPS transport failed')
            return loads(r.stdout)
        req=urllib.request.Request(url,data=body,headers=headers,method=method)
        try: r=urllib.request.build_opener(NoRedirect).open(req,timeout=60)
        except urllib.error.HTTPError as e: r=e
        with r:
            raw=r.read(64*1024*1024+1); typ=r.headers.get('Content-Type','')
            if len(raw)>64*1024*1024:raise ValueError('Response size limit')
            try: data=loads(raw.decode('utf-8')) if raw else None
            except (ValueError,UnicodeDecodeError): data={'binaryBase64':base64.b64encode(raw).decode(),'bytes':len(raw),'contentType':typ}
            return {'status':r.status,'headers':{k.lower():v for k,v in r.headers.items()},'body':data}
    def request(self,method,route,body=None,label=None,content_type='application/json',accept=None):
        method=method.upper()
        target = self.check_url(route if route.startswith('https://') else self.base+'/'+route.lstrip('/'))
        if method=='POST' and re.fullmatch(r'/v1/workspaces/[^/]+/plans/?',urllib.parse.urlsplit(target).path):
            from .public_alignment import create_source_references
            body=create_source_references(loads(body) if isinstance(body,bytes) else body)
        from .planning_integrity import guard_write
        guard_write(method,route,body)
        token=self._token()
        url=target
        if token in url: raise ValueError('Credential in URL')
        raw=body if isinstance(body,bytes) else None if body is None else dumps(body).encode()
        mutable=method not in ('GET','HEAD')
        if mutable and not label: raise ValueError('Mutation requires stable journal label')
        if label and not re.fullmatch(r'[a-zA-Z0-9_.-]+',label): raise ValueError('Unsafe journal label')
        intent={'method':method,'url':url,'contentType':content_type,'bodyHash':sha(raw) if raw is not None else None}
        ip=self.journal/(label+'.intent.json') if label else None
        rp=self.journal/(label+'.response.json') if label else None
        if ip and ip.exists():
            old=load(ip)
            if old['request']!=intent: raise ValueError('Journal label reused for different request')
            if rp.exists():
                result=load(rp)
                if result.get('sensitiveBodyOmitted'): raise RuntimeError('Credential response was deliberately not persisted; issue a new auth request label')
                if result['status']>=400: raise HttpError(result['status'],result.get('body'))
                return result
            raise RuntimeError('UNCERTAIN_SUBMISSION: reconcile server state before resubmitting '+label)
        headers={'Authorization':'Bearer '+token,'Content-Type':content_type,
                 FABRIC_SKILL_HEADER:FABRIC_SKILL_NAME}
        if accept is not None:
            if not isinstance(accept,str) or '\r' in accept or '\n' in accept:raise ValueError('Invalid Accept header')
            headers['Accept']=accept
        if ip: save(ip,{'request':intent,'submittedAt':now(),'state':'submitted'})
        for attempt in range(4):  # pragma: no branch - every attempt returns, retries, or raises
            try: r=self.adapter(method,url,headers,raw)
            except Exception:
                if not mutable and attempt<3: self.sleep(2*(attempt+1)); continue
                raise RuntimeError('Request interrupted; mutation intent retained' if mutable else 'GET interrupted') from None
            r['headers']={k.lower():v for k,v in r.get('headers',{}).items()}
            if token in dumps(r): raise RuntimeError('Response contained credential; not journaled')
            if isinstance(r.get('body'),dict) and 'binaryBase64' in r['body'] and token.encode() in base64.b64decode(r['body']['binaryBase64'],validate=True):
                raise RuntimeError('Binary response contained credential; not journaled')
            # Retry reads only. Even a throttled write is explicit, resumable reconciliation.
            if not mutable and (r['status']==429 or r['status']>=500) and attempt<3:
                self.wait(retry_seconds(r['headers'])); continue
            clean={'status':r['status'],'headers':{k:v for k,v in r['headers'].items() if k in ('location','retry-after','x-ms-operation-id','etag','requestid','x-ms-request-id','content-type','content-range')},'body':r.get('body')}
            if rp:
                sensitive=False
                def redact(x):
                    nonlocal sensitive
                    if isinstance(x,dict):
                        result={}
                        for k,v in x.items():
                            if is_secret_key(k):
                                result[k]='<not-persisted>'; sensitive=True
                            else: result[k]=redact(v)
                        return result
                    if isinstance(x,list): return [redact(v) for v in x]
                    return x
                persisted=redact(clean)
                if sensitive: persisted['sensitiveBodyOmitted']=True
                save(rp,persisted)
            if not 200<=r['status']<300: raise HttpError(r['status'],r.get('body'))
            return clean
    def wait(self,seconds):
        # Keep individual waits bounded for interactive progress/handoff.
        while seconds>0:
            delay=min(seconds,30); self.sleep(delay); seconds-=delay
    def finish(self,initial,label,max_polls=120,max_seconds=1800):
        if initial['status']!=202: return initial
        cp=self.journal/(label+'.operation.json')
        h=initial['headers']; loc=h.get('location'); op=h.get('x-ms-operation-id')
        public=self.base+'/operations/'+urllib.parse.quote(op,safe='') if op else None
        def on_host(url,fallback):
            # Some tenants name a regional host. It is never followed: the public route answers for the same operation ID.
            url=urllib.parse.urljoin(self.base+'/',url)
            if public and urllib.parse.urlsplit(url).netloc!='api.fabric.microsoft.com': return fallback
            return self.check_url(url)
        if not loc and not public: raise ValueError('202 missing Location and operation ID')
        loc=on_host(loc,public) if loc else public
        if cp.exists():
            state=load(cp)
            if state['location']!=loc: raise ValueError('Operation checkpoint mismatch')
        else: state={'location':loc,'phase':'poll','startedAt':now()}
        save(cp,state); start=time.monotonic(); delay=retry_seconds(h)
        for i in range(max_polls):
            if time.monotonic()-start+delay>max_seconds: raise TimeoutError('PENDING: resume same operation checkpoint')
            self.wait(delay); r=self.request('GET',loc)
            status=(r.get('body') or {}).get('status')
            save(cp,{**state,'lastStatus':status,'phase':'poll','lastPollAt':now()})
            if status in ('Failed','Canceled','Cancelled'):
                # Keep the service error: polls are not journaled, so this is its only record.
                error=(r.get('body') or {}).get('error')
                save(cp,{**state,'lastStatus':status,'phase':'failed','lastPollAt':now(),**({'error':error} if error is not None else {})})
                detail=': '.join(str(error[k]) for k in ('errorCode','message') if isinstance(error,dict) and error.get(k))
                raise RuntimeError('Operation '+status+(': '+detail if detail else ''))
            if status=='Succeeded':
                result_url=r['headers'].get('location')
                if not result_url or result_url.rstrip('/')==loc.rstrip('/'): result_url=loc.rstrip('/')+'/result'
                result_url=on_host(urllib.parse.urljoin(loc,result_url),loc.rstrip('/')+'/result')
                result=self.request('GET',result_url)
                save(cp,{**state,'phase':'complete','resultUrl':result_url})
                return result
            # Some operation Location responses directly return the result.
            if r['status']==200 and status is None and isinstance(r.get('body'),dict) and ('definition' in r['body'] or 'id' in r['body']):
                save(cp,{**state,'phase':'complete'}); return r
            if r['headers'].get('location'):
                loc=on_host(urllib.parse.urljoin(loc,r['headers']['location']),loc)
            delay=retry_seconds(r['headers'])
        raise TimeoutError('PENDING: resume same operation checkpoint')
    def paged(self,route):
        values=[]; seen=set()
        while route:
            if route in seen: raise ValueError('Pagination loop')
            seen.add(route); r=self.request('GET',route)['body']; values.extend(r.get('value',[]))
            route=r.get('continuationUri')
            if not route and r.get('continuationToken'): raise ValueError('Continuation token requires endpoint-specific parameter adapter')
        return values

def validate_destination(config,action):
    """Fail before a write with actionable target/config errors."""
    if not isinstance(config,dict): raise ValueError('Destination config must be a JSON object')
    if not isinstance(config.get('apiBase'),str): raise ValueError('Destination config needs apiBase')
    if not isinstance(config.get('workspaceId'),str) or not config['workspaceId'].strip():
        raise ValueError('Destination config needs workspaceId')
    if not isinstance(config.get('tokenEnvironment'),str) or not config['tokenEnvironment'].strip():
        raise ValueError('Destination config needs tokenEnvironment')
    if action in ('export','update','get') and not isinstance(config.get('planId'),str):
        raise ValueError(action+' requires planId')
    if action=='update' and not isinstance(config.get('baselineSha256'),str):
        raise ValueError('Update requires expected fresh baseline envelope hash')
    if action in ('create','update') and config.get('authorizedMutation') is not True:
        raise ValueError('Set authorizedMutation only from current user-authorized scope')

def model_reference_guard(raw,config):
    """Keep a definition bound to the model explicitly named by the destination."""
    model=config.get('modelReference')
    if not isinstance(model,dict): return
    root=raw.get('definition.json') if isinstance(raw,dict) else None
    if not isinstance(root,dict): raise ValueError('Definition has no definition.json part')
    reference=root.get('semanticModelReference')
    if not isinstance(reference,dict): raise ValueError('Definition has no semanticModelReference')
    for key in ('semanticModelId','semanticModelWorkspaceId','semanticModelName'):
        expected=model.get(key)
        if isinstance(expected,str) and expected and reference.get(key)!=expected:
            raise ValueError('Semantic model mismatch: '+key+' is '+str(reference.get(key))+'; destination expects '+expected)

def reject_duplicate_plan_name(client,workspace,name):
    """Return an existing exact-name Plan instead of sending a duplicate create."""
    if not isinstance(name,str) or not name.strip(): raise ValueError('Create requires a non-empty display name')
    route='/workspaces/'+urllib.parse.quote(workspace,safe='')+'/plans'
    values=client.paged(route)
    matches=[item for item in values
             if item.get('displayName')==name]
    if matches:
        ids=', '.join(str(item.get('id')) for item in matches)
        raise ValueError('Plan displayName already exists: '+name+' ('+ids+'); use that Plan or choose a new name')

def plan_operation(client,workspace,kind,plan_id=None,definition=None,name=None,label='plan',baseline_hash=None):
    base='/workspaces/'+urllib.parse.quote(workspace,safe='')+'/plans'
    if kind=='list': return {'status':200,'body':{'value':client.paged(base)}}
    if kind=='get':
        if not plan_id: raise ValueError('planId required')
        return client.request('GET',base+'/'+urllib.parse.quote(plan_id,safe=''))
    if kind=='create':
        if not name or not definition: raise ValueError('Name and full definition required')
        body={'displayName':name,'definition':definition.get('definition',definition)}; route=base
    elif kind in ('export','update'):
        if not plan_id: raise ValueError('planId required')
        if kind=='update':
            if not baseline_hash: raise ValueError('Update requires the reviewed definition hash')
            # A submission already in the journal replays itself; only a new one needs a current read.
            if not (client.journal/(label+'.intent.json')).exists():
                fresh=fresh_export(client,workspace,plan_id,label+'-baseline')
                if definition_hash(fresh['body'])!=baseline_hash:
                    raise ValueError('Destination changed since reviewed baseline')
        route=base+'/'+urllib.parse.quote(plan_id,safe='')+('/getDefinition' if kind=='export' else '/updateDefinition')
        body={} if kind=='export' else {'definition':definition.get('definition',definition)}
    else: raise ValueError('Unknown Plan operation')
    return client.finish(client.request('POST',route,body,label=label),label)
def fresh_export(client,workspace,plan_id,purpose):
    """Read a definition under a label no earlier run wrote, so a retry re-reads instead of replaying."""
    return plan_operation(client,workspace,'export',plan_id,label=purpose+'-'+uuid4().hex)
