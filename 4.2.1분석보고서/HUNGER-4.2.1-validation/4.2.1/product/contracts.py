"""Static web contract audit, Python standard library. Usage: python -B contracts.py tree4 tree353"""
from pathlib import Path
import sys,re,csv,json
from collections import Counter
here=Path(__file__).resolve().parent
src,old=(Path(v).resolve() for v in sys.argv[1:3])
def read(r,n):return (r/n).read_text(encoding='utf-8-sig')
def web(r):
    routes=[]
    for n,line in enumerate(read(r,'web_ui/api.js').splitlines(),1):
        if k:=re.match(r'^  (\w+):\s*',line):name=k[1]
        m=re.search(r'request\("([A-Z]+)", ["\x60](/api/[^"\x60]*)',line)
        if not m:continue
        uri=re.sub(r'\$\{encodeURIComponent\(\w+\)\}',r'{id}',m[2])
        routes.append((name,m[1],uri.split('$'+'{')[0].split('?')[0],n))
    return routes
def py_routes(r):
    out={}
    regexes={}
    for n,line in enumerate(read(r,'local_api.py').splitlines(),1):
        if m:=re.search(r'def do_([A-Z]+)\(',line): mth=m[1]
        if m:=re.search(r'(?:if|elif) path == "(/api/[^"]+)"',line):out[(mth,m[1])]=n
        if m:=re.search(r'(_\w+_RE) = re.compile\(r"\^(/api/[^"]+)\$"',line):
            regexes[m[1]]=re.sub(r'\([^)]+\)',r'{id}',m[2])
        if m:=re.search(r'(_\w+_RE)\.match\(path\)',line): out[(mth,regexes[m[1]])]=n
    return out
http=read(src,'native_engine/crates/pa-app/src/http_api.rs')
def rust_routes():
    routes={}
    for n,line in enumerate(http.splitlines(),1):
        for meth,uri in re.findall(r'\(&Method::(\w+), "(/api/[^"]+)"\)',line):
            if 'dispatch_api(' not in line: routes[meth.upper(),uri]=n
    # Methods and dynamic segments verified by code reading.
    dyn={
        ('GET','/api/metaforge/maps/{id}'):'path.strip_prefix("/api/metaforge/maps/")',
        ('DELETE','/api/maps/bookmarks/{id}'):'path.strip_prefix("/api/maps/bookmarks/")',
        ('DELETE','/api/maps/temp-bookmarks/{id}'):'path.strip_prefix("/api/maps/temp-bookmarks/")',
        ('DELETE','/api/maps/{id}/temp-bookmarks'):'path.ends_with("/temp-bookmarks")',
        ('GET','/api/maps/{id}/item-spawns'):'path.ends_with("/item-spawns")',
        ('GET','/api/maps/{id}/pins'):'path.ends_with("/pins")',
        ('PATCH','/api/items/{id}/stock'):'tail.strip_suffix("/stock")',
        ('PATCH','/api/items/{id}/pref'):'tail.strip_suffix("/pref")',
        ('GET','/api/items/{id}/locations'):'tail.strip_suffix("/locations")',
        ('GET','/api/items/{id}'):"if !tail.contains('/')",
    }
    dyn.update({("DELETE","/api/profiles/{id}"):'path.strip_prefix("/api/profiles/")',("DELETE","/api/economy/raids/{id}"):'path.strip_prefix("/api/economy/raids/")',("DELETE","/api/cosmetics/{id}"):'path.strip_prefix("/api/cosmetics/")',("DELETE","/api/samples/{id}"):'path.starts_with("/api/samples/")',("GET","/api/maps/{id}/bookmarks"):'path.ends_with("/bookmarks")'})
    for key,tag in dyn.items():
        if any(tag in s for s in http.splitlines()): routes[key]=next(i for i,s in enumerate(http.splitlines(),1) if tag in s)
    return routes
rn,pn,ph,wn,wo=rust_routes(),py_routes(src),py_routes(old),web(src),web(old)
used=Counter()
for f in (src/'web_ui').rglob('*.js'):
    if f.name!='api.js':used.update(re.findall(r'\bapi\.(\w+)\s*\(',read(src,f)))
empty=set('professions professionMaterials cosmetics raids shopStatus samples translationHistory searchLocationItems metaforgeQuests metaforgeConsensus aiConfig aiHistory metaforgeMapIntel mapItemSpawns'.split())
def classify(n,m,u):
    if (m,u) not in rn:return 'no_route'
    if n in ('shopStatus','samples','setSampleHotkey','setSampleWatch','importSampleFolder','deleteSample'):return 'fixed_core_payload'
    return 'matched_unverified'
results=[dict(client=n,method=m,uri=u,client_line=li,call_sites=used[n],old_python=ph.get((m,u)),new_python=pn.get((m,u)),rust=rn.get((m,u)),rust_status=classify(n,m,u)) for n,m,u,li in wn]
def compact(rows):
    return dict(total=len(rows),rust_status=dict(Counter(r['rust_status'] for r in rows)),
                old_python=sum(bool(r['old_python']) for r in rows),new_python=sum(bool(r['new_python']) for r in rows),
                missing_rust=[r['client'] for r in rows if r['rust_status']=='no_route'],
                fixed_rust=[r['client'] for r in rows if r['rust_status']=='fixed_core_payload'])
files={f.relative_to(src).as_posix():f for f in (src/'web_ui').rglob('*') if f.is_file()}
stats={'same_client_methods':wn==wo,'client_files':len(files),'changed_web_files':[k for k,f in files.items() if not (old/k).is_file() or f.read_bytes()!=(old/k).read_bytes()],
       'all':compact(results),'used':compact([r for r in results if r['call_sites']]),
       'unused':[r['client'] for r in results if not r['call_sites']]}
stats['scope']='Static JS request names vs Python and Rust method/path declarations. Fixed core means feature-specific response data empty/constant. Matched routes are not necessarily functional. Call sites are literal api.method(...) occurrences in other JS files.'
stats['game_pack']={}
for spec in sorted((src/'games').glob('*/game_spec.json')):
    g=json.loads(read(src,spec))
    stats['game_pack'][g['game_id']]=dict(metadata=g.get('metadata'),capabilities=g.get('capabilities'),overlay=g.get('safety',{}).get('overlay_policy'),price=g.get('recommendation',{}).get('default_high_price'))
with (here/'contract_matrix.csv').open('w',encoding='utf-8-sig',newline='') as f:
    writer=csv.DictWriter(f,fieldnames=results[0].keys())
    writer.writeheader()
    writer.writerows(results)
(here/'summary.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(stats['all'],ensure_ascii=False))
print(json.dumps(stats['used'],ensure_ascii=False))
