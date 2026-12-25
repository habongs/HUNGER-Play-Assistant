"""Harness for isolated HTTP integration test. NativeStore + HTTP, no overlay worker."""
import os,sys,subprocess,tempfile,urllib.request as uq,urllib.error,sqlite3,time,json
from pathlib import Path
from playwright.sync_api import sync_playwright
p=Path(__file__).parent.resolve()
root=Path(os.environ["PROBE_ROOT"]).resolve()
def request(endpoint,data=None,method=None):
    q=uq.Request(url+'/api/'+endpoint,method=method,data=json.dumps(data).encode() if data is not None else None,headers={'Content-Type':'application/json'})
    try:
        with uq.build_opener(uq.ProxyHandler({})).open(q,timeout=10) as res:return res.status,json.load(res)
    except urllib.error.HTTPError as e:return e.code,e.read().decode()[:130]
def check():
    db=sqlite3.connect((d/'web.synthetic.db').as_uri()+'?mode=ro',uri=True)
    def qty():return db.execute("select profile_id,location,owned_qty from HA_StashInventory where item_id='Test' order by 1,2").fetchall()
    def st(payload):return request('items/Test/stock',payload,'PATCH')
    def pref(payload):return request('items/Test/pref',payload,'PATCH')
    def packing():
        code,r=request('items/Test')
        print('detail',code, str(r)[:250])
        if isinstance(r,dict):print('decision', {k:v for k,v in r.get('evaluation',{}).items() if k in ['personal_target','safe_dispose_qty','tier','headline','action_label','locked','protected_qty']})
        code,r=request('triage')
        print('triage',code,str(r)[:580])
    print('web service with fresh 24 starter items + Test one generic item price 100')
    print('hub', {k:v for k,v in request('hub')[1].items() if k in ['active_game_id','must_show_hub','active_acknowledged','active_item_count']})
    print('reject only profile deletion',request('profiles/1',None,'DELETE')[0])
    rc,res=request('growth/skill',{'skill_id':'mastery_arms_fencing','rank':1},'PATCH')
    print('fencing 1 request',rc,db.execute("SELECT profile_id,skill_id,current_rank FROM HA_UserSkill WHERE skill_id='mastery_arms_fencing'").fetchall())
    print('egg',str(request('items/ID_Food_FreshEgg')[1])[:260])
    print('input',st({'stash':0,'bag':3,'safe_pocket':0}),pref({'personal_target':3}))
    packing()
    print('lock control',pref({'locked':True}))
    print('triage locked',str(request('triage'))[:330])
    pref({'locked':False})
    print('combined edit requested goal 8 + locked on',st({'target':8,'locked':True,'recipe_known':True,'expected_profile_id':1}),db.execute("select custom_target_qty,locked,recipe_known from HA_ProfilePreference where item_id='Test'").fetchall())
    payload={'compass_hud_enabled':False,'hotkey_hud_enabled':False,'map_auto_open':False,'compass_show_quests':False}
    rc,res=request('settings/overlay',payload)
    print('four off request',rc,{k:res.get(k) for k in payload})
    for ep,payload in [('health',None),('economy/raids',None),('backup/export',None),('items/locations/search?q=egg',None),('cosmetics',None)]:
        print(ep,str(request(ep,payload))[:130])
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True)
        page=browser.new_page(viewport={'width':1366,'height':768},locale="ko-KR")
        page.set_default_timeout(3200)
        errors=[]
        page.on('pageerror',lambda err:errors.append(str(err)[:115]))
        trace=[]
        page.on('response',lambda res:trace.append((res.status,res.url[len(url):])) if res.status>=400 else None)
        def route(r):
            if not r.request.url.startswith(url+'/'):return r.abort()
            if r.request.url==url+'/api/hub':
                res=r.fetch()
                return r.fulfill(response=res,json={**res.json(),'must_show_hub':False})
            r.continue_()
        page.route('**/*',route)
        page.goto(url,wait_until="domcontentloaded",timeout=50000)
        page.wait_for_timeout(1450)
        for idx,view in enumerate(['briefing','quests','growth','stash']):
            try:
                if idx:page.locator('[data-view="'+view+'"]').click()
                page.wait_for_timeout(750)
                print(view,page.locator('#view-root').evaluate("el=>[el.querySelectorAll('input:not([type=hidden]),button,select').length,el.clientHeight,el.scrollHeight]"),' '.join(page.locator('#view-root').inner_text().split())[:190])
                page.screenshot(path=p/'results'/(view+'.png'))
            except Exception as e:print(view,'UI error',str(e)[:180])
        print('page errors',errors[:6],'HTTP errors',trace[:14])
        browser.close()
    def balances():
        return qty(),db.execute("select v from settings where k='stash.safe_pocket.p1.v1'").fetchall(),db.execute('SELECT count(*) FROM HA_raids').fetchone()[0]
    orig=st({'stash':5,'bag':2,'safe_pocket':1})
    saved=request('backup/export')[1]
    print('backup keys',list(saved.keys()),'contains pocket', 'safe_pocket' in str(saved))
    print('export legacy format',request('backup/import',{'mode':'merge','backup':{'schema':'play_assistant.personal_backup.v1','format_version':1,'game_id':'hunger','tables':{}}})[0])
    for how in ('사망','사망','미확인','탈출'):
        if how!='사망': st({'stash':5,'bag':2,'safe_pocket':1})
        state=balances()
        result=request('triage/settle',{'outcome':how,'expected_profile_id':1,'area':'test','record_analytics':True,'settlement_id':'same-'+how})
        print('settle',how,result[0],state,'->',balances())
    st({'stash':0,'bag':3,'safe_pocket':0})
    print('same game restore',request('backup/import',{'mode':'replace','backup':saved})[0],balances())
    print('stash + invalid bag',st({'stash':12,'bag':-1}),qty())
    print('negative goal',pref({'personal_target':-1}),db.execute("select custom_target_qty from HA_ProfilePreference where item_id='Test'").fetchall())
    print('before stale',st({'stash':5,'bag':2,'safe_pocket':1}),qty())
    code,resp=request('profiles',{'profile_name':'B'})
    second=resp.get('active_profile_id',2)
    print('created',code,'current',request('profiles/switch',{'profile_id':second})[0],second)
    print('stale update targeting 1 while B active',st({'expected_profile_id':1,'stash':99}),qty())
    st({'bag':7,'safe_pocket':1})
    print('stale raid target 1 current 2',request('triage/settle',{'outcome':'사망','expected_profile_id':1,'area':'test','record_analytics':True})[0],qty())
    print('switch back',request('profiles/switch',{'profile_id':1})[0])
    print('delete second profile',request('profiles/'+str(second),None,'DELETE')[0],qty())
    with sqlite3.connect(d/'web.synthetic.db') as write:
        write.execute("CREATE TRIGGER mock_fail BEFORE INSERT ON HA_StashInventory WHEN NEW.location='bag' BEGIN SELECT RAISE(ABORT,'bag write'); END;")
    print('simulated bag write failure target 8/4',st({'stash':8,'bag':4}),qty())
    write.close()
    with sqlite3.connect(d/'web.synthetic.db') as write:
        write.executemany("INSERT INTO items(id,en,ko,base_ko,category,price,stack,quests) VALUES (?,?,?,?,?,?,1,'[]')",[(f'syn{k:04}',f'syn{k:04}',f'힣{k:04}',f'힣{k:04}','Weapons' if k==425 else 'Generic',3000 if k==425 else 10) for k in range(1,426)])
    write.close()
    for offset in [0,180,360]:
        a=request(f'items?limit=180&offset={offset}')[1]
        ids=[r.get("id",r.get("item_id")) for r in a['items']]
        if offset==0:first=ids
        print('offset',offset,'total',a['total'],'len',len(ids),'head',ids[:2],'same as first',first==ids)
    for ep in ('hub/acknowledge','games/select'):
        rc,info=request(ep,{'game_id':'tarkov','accepted_risk':True,'skip_hub_on_startup':False})
        print('select tarkov via',ep,rc,'actual:',request('health')[1].get('game',{}).get('game_id'), 'items',request('items')[1]['total'])
    for mode in ['merge','replace']:
        res=request('backup/import',{'mode':mode,'backup':saved})
        print('foreign backup',mode,res[0], 'Test data in target export',[x for x in request('backup/export')[1].get('stash_inventory',[]) if x.get('item_id')=='Test'])
    print('target pre-import file backup contents')
    for bak in d.rglob("*.bak_before_import_*"):
        if bak.name.endswith(('-shm','-wal')):continue
        con=sqlite3.connect(bak.as_uri()+'?mode=ro&immutable=1',uri=True)
        print('backup bytes',bak.stat().st_size,'tables',con.execute("SELECT count(*) FROM sqlite_schema WHERE type='table' and name NOT LIKE 'sqlite_%'").fetchone()[0])
        con.close()
    db.close()
with tempfile.TemporaryDirectory(dir=p/'env') as s:
    d=Path(s)
    env=os.environ.copy()
    for k in ('APPDATA','LOCALAPPDATA','HOME','USERPROFILE','TEMP','TMP','PROBE_WEB'):env[k]=s
    proc=subprocess.Popen([sys.argv[1],"--nocapture"],cwd=d,env=env,creationflags=0x08000000,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
    try:
        for _ in range(200):
            if (d/'port.txt').exists():break
            if proc.poll()!=None:break
            time.sleep(.05)
        url='http://127.0.0.1:'+str(int((d/'port.txt').read_text()))
        check()
    finally:
        (d/'end').touch()
        print('test result',proc.communicate(timeout=8)[0].decode('utf8','replace')[-240:])
