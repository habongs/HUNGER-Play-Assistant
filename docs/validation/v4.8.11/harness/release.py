from pathlib import Path
import os,sys,urllib.request as u,urllib.error as err,tempfile,shutil,socket,subprocess,json,time,zipfile,hashlib,sqlite3,base64,io,collections
from playwright.sync_api import sync_playwright
if not __debug__:raise RuntimeError('Use Python without -O')
p=Path(os.environ['PA_TEST_SANDBOX'])
orig=Path(sys.argv[1])
source=p/'src'
ver=(source/'VERSION').read_text(encoding='utf-8-sig').strip()
assert len(ver)>=5, f'Unexpected VERSION: {ver}'
def say(*args):print(*args,flush=True)
def sha(blob):return hashlib.sha256(blob).hexdigest().upper()
zipfile_path=orig/f'dist/PlayAssistant_v{ver}_Release.zip'
say('ZIP',sha(zipfile_path.read_bytes()))
if ver in ('4.8.9','4.8.11'):
    assert sha(zipfile_path.read_bytes())==('7D415D7B496ECA3376274053A28C8627E93C759D00A5E61507E4E86D263107DF' if ver=='4.8.11' else '86E7D604DB204B4DF0B33ABAC3C6A8D6DB8917BD8B22843EF67B47ED6F6F5D84')
with zipfile.ZipFile(zipfile_path) as z:
    manifest=json.loads(z.read('BUILD_TRUST_MANIFEST.json').decode('utf-8-sig'))
    say('contents',z.namelist())
    setup=z.read('PlayAssistant_Native_Setup.exe')
    inner=zipfile.ZipFile(io.BytesIO(setup))
    say('inner',inner.namelist())
    assert inner.read('PlayAssistant.exe')==z.read('PlayAssistant.exe')
    for name,data in manifest['artifacts'].items():
        raw=(z if name in z.namelist() else inner).read(name)
        assert sha(raw)==data['sha256'].upper()
        say('verified',name,len(raw),sha(raw))
    exe=z.read('PlayAssistant.exe')
    uninst=inner.read('Uninstall_PlayAssistant.exe')
if ver in ('4.8.9','4.8.11'):
    assert sha(uninst)==('E92BDA3013867660D42B3D6096214C3B15DD656531E937323B8567008ABA9AF4' if ver=='4.8.11' else '59974F75165C8E47E110B5E94321B483F805764B75753E4BE9375B5238B5CC33')
with tempfile.TemporaryDirectory(dir=p/'env') as where:
    for case in ['portable','clean','mixed','moved','no-list','empty-list','no-core','한글 설치 폴더']:
        t=Path(where)/case
        t.mkdir()
        un=t/'Uninstall_PlayAssistant.exe'
        un.write_bytes(uninst)
        (t/'PlayAssistant.exe').write_bytes(exe)
        (t/'user_notes.txt').write_text('keep')
        (t/'personal').mkdir()
        (t/'personal'/'save.txt').write_text('keep')
        if case!='portable':
            mf={'schema':'play_assistant.install_manifest.v1','managed_by':'PlayAssistant_Native_Setup','version':ver,'install_dir':str(t.resolve() if case!='moved' else (t.parent/'other-install').resolve()),'owned_files':['PlayAssistant.exe','Uninstall_PlayAssistant.exe','INSTALL_MANIFEST.json']}
            if case=='no-list':del mf['owned_files']
            if case=='empty-list':mf['owned_files']=[]
            if case=='no-core':mf['owned_files']=['VERSION.txt']
            (t/'INSTALL_MANIFEST.json').write_text(json.dumps(mf,ensure_ascii=False),encoding='utf-8')
        if case in ('mixed','no-core'):
            for x in ('VERSION.txt','PlayAssistant.ico','BUILD_TRUST_MANIFEST.json'):(t/x).write_text('keep-unrelated')
        def inventory():return {x.relative_to(t).as_posix():sha(x.read_bytes()) for x in t.rglob('*') if x.is_file()}
        initial=inventory()
        rr=subprocess.run([str(un),'--uninstall-dry-run','--install-dir',str(t.resolve())],capture_output=True,creationflags=0x08000000,timeout=20,cwd=t)
        plan=json.loads(rr.stdout.decode('utf-8-sig','replace'))
        say('dry-run',case,rr.returncode,plan['ok'],plan['reject_reason'],sorted(Path(x).name for x in plan['files_to_delete']),'untouched',inventory()==initial)
        assert inventory()==initial
def load(name):return json.loads((source/'games/hunger/data'/name).read_text(encoding='utf-8-sig'))
icons=load('starter_icon_templates.json')
dbi={t['id']:t for t in load('starter_items.json')['items']}
sq,wid=[set(x['id'] for x in icons[k]) for k in ('square_templates','wide_templates')]
old=set(icons['tooltip_75b'].values())
all_ids=(sq|wid|old)&set(dbi)
excluded={i for i in old-sq-wid if i.startswith(('ID_Rec_','ID_Lore_'))}
say('starter',len(dbi),'square',len(sq),'wide',len(wid),'legacy',len(old),'union',len(all_ids),'excluded only legacy',len(excluded),'upper',len(all_ids-excluded))
for cat in sorted(set(x['category'] for x in dbi.values())):
    keys={i for i,o in dbi.items() if o['category']==cat}
    say('category',cat,'with visuals / all',len(keys&all_ids),len(keys))
def request(endpoint,obj=None,raw=False):
    req=u.Request(url+'/api/'+endpoint,data=json.dumps(obj).encode() if obj is not None else None,headers={'Content-Type':'application/json'})
    try:
        with u.build_opener(u.ProxyHandler({})).open(req,timeout=26) as res:
            blob=res.read()
            return res.status,(blob if raw else json.loads(blob))
    except err.HTTPError as e:return e.code,e.read().decode()[:160]
def summary(con):
    return {k:con.execute(sql).fetchone() for k,sql in [
    ('all,price>0,ko','select count(*),sum(price>0),sum(length(ko)>0) from items'),
    ('canonical','select count(*) from HA_CanonicalDictionary'),
    ('loc_mode,hash_len',"select max(case when k='loc_mode' then v end),max(case when k='loc_hash' then length(v) end) from settings")]}
with tempfile.TemporaryDirectory(dir=p/'env') as tm:
    d=Path(tm)
    root=d/'portable';root.mkdir()
    app=root/'PlayAssistant.exe';app.write_bytes(exe)
    db=d/'demo.db'
    env=os.environ.copy()
    for k in ('USERPROFILE','TEMP','TMP','APPDATA','LOCALAPPDATA','HOME','PLAYASSISTANT_ROOT'):env[k]=str(d)
    smoke=subprocess.run([str(app),'--smoke-test','--game','hunger','--db',str(d/'smoke.db')],env=env,cwd=root,capture_output=True,creationflags=0x08000000,timeout=45)
    say('smoke',smoke.returncode,smoke.stdout.decode('utf8','replace')[:670])
    patches=sorted((orig/'Hunger 한글패치 - 12.23').rglob('Game.locres'))
    assert len(patches)==2
    for q in patches:
        target=d/'Downloads'/q.relative_to(orig)
        target.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(q,target)
    bundle=d/'Hunger 한글패치 - 실험.zip'
    with zipfile.ZipFile(bundle,'w',compression=zipfile.ZIP_DEFLATED) as z:
        for q in patches:z.write(q,q.relative_to(orig))
    with socket.socket() as sk:
        sk.bind(('127.0.0.1',0));port=sk.getsockname()[1]
    with socket.socket() as check:
        check.settimeout(.3)
        assert check.connect_ex(('127.0.0.1',4173))!=0,'4173 in use'
    url='http://127.0.0.1:'+str(port)
    proc=subprocess.Popen([str(app),'--headless','--game','hunger','--port',str(port),'--db',str(db)],cwd=root,env=env,creationflags=0x08000000,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(400):
            if proc.poll()!=None:raise RuntimeError(('process quit',proc.returncode))
            try:
                status,health=request('health')
                if status==200:break
            except OSError:time.sleep(.1)
        say('health',status,health.get('version'),db.exists())
        conn=sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)
        say('clean',summary(conn))
        def candidates():
            code,ob=request('onboarding/status')
            say('download candidates',code,len(ob['patch_candidates']),[(q.get('kind'),q.get('variant'),q.get('locres_count')) for q in ob['patch_candidates']])
        candidates()
        for mode in ['korean','bilingual','auto']:
            code,resp=request('onboarding/auto-import',{'mode':mode,'fallback_starter':True})
            if isinstance(resp,dict):
                say('auto button',mode,code,resp.get('variant'),resp.get('matched'),'from isolated downloads?',str(d/'Downloads').lower() in str(resp.get('source','')).lower())
            else:say('auto button',mode,code)
        for mode in ['korean','bilingual','auto']:
            code,resp=request('onboarding/auto-import',{'path':str(d/'Downloads'/'Hunger 한글패치 - 12.23'),'mode':mode})
            say('from directory',mode,code,resp.get('variant'),resp.get('matched'),summary(conn))
        shallow=d/'Downloads'/'Game.locres'
        shutil.copyfile(patches[0],shallow); candidates()
        shallow.unlink()
        shutil.copyfile(bundle,d/'Downloads'/bundle.name);candidates()
        with sync_playwright() as pw:
            br=pw.chromium.launch(headless=True)
            page=br.new_page(viewport={'width':2560,'height':1440},locale='ko-KR')
            page.set_default_timeout(15000)
            page.on('pageerror',lambda exc:say('JS error',str(exc)[:150]))
            def guard(r):
                if not r.request.url.startswith(url+'/'):return r.abort()
                if r.request.url==url+'/api/hub':
                    res=r.fetch()
                    return r.fulfill(response=res,json={**res.json(),'must_show_hub':False})
                r.continue_()
            page.route('**/*',guard)
            page.goto(url,wait_until='domcontentloaded')
            for mid in ('sarlat_farm','jacques_bridge','sombre_forest'):
                rc,mp=request('maps/'+mid+'/pins')
                code,blob=request('maps/'+mid+'/image',raw=True)
                dims=page.evaluate("""async id=>{let img=new Image(); img.src='/api/maps/'+id+'/image';await img.decode();return [img.naturalWidth,img.naturalHeight]}""",mid)
                say('surface',mid,rc,mp.get('has_image'),code,len(blob),dims)
                for fl in mp.get('floors',[]):
                    if fl.get('floor_id')!='surface':
                        c,bs=request('maps/'+mid+'/floors/'+fl['floor_id']+'/image',raw=True)
                        say('floor',mid,fl['floor_id'],c,len(bs))
            page.locator('[data-view="quests"]').click()
            for mid in ('sarlat_farm','jacques_bridge','sombre_forest'):
                page.locator('[data-map-tab="'+mid+'"]').click()
                page.wait_for_function("""id=>{const im=document.querySelector('img.map-canvas-img');return im&&im.src.includes(id)&&im.complete&&im.naturalWidth>0}""",arg=mid,timeout=6500)
                say('tab',mid,page.locator('img.map-canvas-img').evaluate('im=>[im.naturalWidth,im.naturalHeight,im.clientWidth,im.clientHeight]'))
            bad=d/'maps'/'sarlat_farm.png'
            bad.parent.mkdir(exist_ok=True)
            bad.write_bytes(b'BROKEN')
            code,data=request('maps/sarlat_farm/image',raw=True)
            say('corrupt cache test status, bytes, served invalid?',code,len(data),data==b'BROKEN')
            dims=page.evaluate("""async()=>{const im=new Image();im.src='/api/maps/sarlat_farm/image?probe=broken';await im.decode();return [im.naturalWidth,im.naturalHeight]}""")
            say('corrupt cache fallback decoded',dims)
            bad.unlink()
            say('prices<=0 by category',conn.execute("select category,count(*) from items where price<=0 group by category").fetchall())
            page.locator('#btn-open-settings').click()
            for q,mode in [(patches[0],'auto'),(patches[1],'auto'),(bundle,'korean'),(bundle,'bilingual')]:
                page.locator('#sel-set-patch-mode').select_option(mode)
                with page.expect_response(lambda r:r.url.endswith('/api/onboarding/upload'),timeout=30000) as resp:
                    with page.expect_file_chooser(timeout=7000) as fc:page.locator('#btn-set-upload-data').click()
                    fc.value.set_files(str(q))
                ans=resp.value
                result=ans.json()
                say('picker',q.suffix,mode,ans.status,{k:result.get(k) for k in ['ok','variant','entries','matched','changed','error']},summary(conn))
                page.wait_for_timeout(700)
            br.close()
        code,data=request('onboarding/upload',{'filename':'bad.locres','content_base64':base64.b64encode(b'bad').decode()})
        say('bad locres',code,summary(conn))
        def slots():return conn.execute('select primary_profession,primary_prof_level,secondary_profession,secondary_prof_level from HA_UserProfile').fetchall(),conn.execute('select name,level from HA_professions order by name').fetchall()
        baseline={'professions':[{'name':'scavenger','level':40},{'name':'outfitter','level':72}],'replace_slots':True}
        def seed():
            assert request('professions',baseline)[0]==200
        seed()
        say('baseline',slots())
        for obj in [{'professions':[{'name':'outfitter'}]},{'professions':[{'name':'outfitter','level':73}]},{'professions':[{'name':'outfitter'},{'name':'outfitter'}]},{'professions':[{'name':'blacksmith','level':25}]},{'professions':[{}]}, {},{'professions':[]},{'professions':[{'name':'scavenger','level':0}]}]:
            seed()
            rc,data=request('professions',obj)
            say('professions',obj,rc,slots())
        for obj in [{'professions':[{'name':'cook','level':25}]},{'professions':[{'name':'scavenger'},{'name':'수색꾼'}]}, {'secondary_profession':'outfitter','secondary_prof_level':73},{'professions':[],'clear_all':True}]:
            seed()
            rc,data=request('professions',obj)
            say('extra professions',obj,rc,slots())
        seed()
        with sync_playwright() as pw:
            br=pw.chromium.launch(headless=True)
            page=br.new_page(viewport={'width':2560,'height':1440},locale='ko-KR')
            page.set_default_timeout(6000)
            page.route('**/*',guard)
            page.goto(url,wait_until='domcontentloaded')
            page.locator('[data-view="growth"]').click()
            say('ui prior',[page.locator('#prof-slot'+str(i)+'-name').input_value() for i in [1,2]])
            posts=[]
            page.on('request',lambda r:posts.append(r.post_data) if r.url.endswith('/api/professions') and r.method=='POST' else None)
            for i in [1,2]:page.locator('#prof-slot'+str(i)+'-name').select_option('scavenger')
            page.locator('#btn-save-prof').click()
            page.wait_for_timeout(650)
            say('ui duplicate',len(posts),'warning', '동일한 직업' in page.locator('body').inner_text(),slots())
            for val in ['', '0', '41']:
                seed()
                page.reload(wait_until='domcontentloaded')
                page.locator('[data-view="growth"]').click()
                page.locator('#prof-slot1-lvl').fill(val)
                posts.clear()
                page.locator('#btn-save-prof').click()
                page.wait_for_timeout(650)
                say('ui level',repr(val),posts,slots())
            br.close()
        conn.close()
    finally:
        if proc.poll() is None:
            try:request('system/shutdown',{})
            except Exception:pass
            try:proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                proc.terminate();proc.wait(timeout=3)
