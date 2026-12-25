"""Replay bootstrap DDL extracted from pa-db on temporary files and check Python re-entry."""
from pathlib import Path
import os,sys,re,json,sqlite3,tempfile,shutil,traceback,gc
from contextlib import closing
from python_profile import shape
root=Path(sys.argv[1]).resolve()
base=Path(__file__).resolve().parent
st=(root/'native_engine/crates/pa-db/src/store.rs').read_text(encoding='utf8')
ddl=re.search(r'fn ensure_minimal_schema.*?conn\.execute_batch\(\s*"(.*?)",\s*\)\?',st,re.S).group(1)
def cols(c,name):return {r[1]:tuple(r[2:]) for r in c.execute(f'pragma table_info("{name}")')}
def compare(src,dst):
    a,ad=shape(src);b,bd=shape(dst)
    sm={}
    for t in sorted(ad.keys()&bd.keys()):
        if ad[t][0]!='table':continue
        x,y=cols(src,t),cols(dst,t)
        sm[t]={'python_only_columns':sorted(x.keys()-y.keys()),'native_only_columns':sorted(y.keys()-x.keys()),'columns_with_different_types_or_constraints':sorted(k for k in x.keys()&y.keys() if x[k]!=y[k]),'check_python':ad[t][1].upper().count('CHECK('),'check_native':bd[t][1].upper().count('CHECK(')}
    return {'py':a,'native':b,'python_only':sorted(ad.keys()-bd.keys()),'native_only':sorted(bd.keys()-ad.keys()),'tables_with_changed_DDL':sm}
def dicts(d):
    return [r[0] for r in d.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%' and name not like 'HA_%'")]
with tempfile.TemporaryDirectory(dir=base) as td:
    tmp=Path(td)
    for k in ('LOCALAPPDATA','APPDATA','HOME','USERPROFILE','TEMP','TMP'):os.environ[k]=str(tmp)
    def guard(event,args):
        if event in ('socket.connect','socket.getaddrinfo','urllib.Request','os.system','subprocess.Popen'):raise RuntimeError('unsupported I/O')
        if event=='sqlite3.connect' and str(args[0])!=':memory:' and not Path(args[0]).resolve().is_relative_to(tmp):
            raise RuntimeError('non-test DB')
    sys.addaudithook(guard)
    sys.path.insert(0,str(root))
    from store import Store
    result={'starter_truth':{}}
    for gid in ('hunger','tarkov','tactical_fps'):
        arr=json.loads((root/'games'/gid/'data/starter_items.json').read_text(encoding='utf-8-sig'))['items']
        result['starter_truth'][gid]=dict(n=len(arr),positive_price=sum(x.get('base_price',0)>0 for x in arr),stack_gt1=sum(x.get('max_stack',0)>1 for x in arr),tier=sum(bool(x.get('tier')) for x in arr),input_keys=sorted({k for x in arr for k in x}))
    s=Store(tmp/'py.sqlite3')
    nd=tmp/'native.sqlite3'
    with closing(sqlite3.connect(nd)) as c:
        c.execute('PRAGMA journal_mode=WAL')
        c.executescript(ddl)
        c.execute("INSERT INTO HA_UserProfile (profile_name,character_key,character_level,is_active) VALUES ('기본 프로필','gabriel',1,1)")
        c.execute("INSERT OR REPLACE INTO settings (k,v) VALUES ('profile.active_id','1')")
        c.commit()
        result['ddl']=compare(s.db,c)
        result['legacy']=dicts(c)
        result['unknown_foreign_profile_negative_quantity']=False
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("SAVEPOINT a")
        try:
            c.execute("INSERT INTO HA_StashInventory(profile_id,item_id,location,owned_qty) VALUES(99999,'test','unknown',-2)")
            result['unknown_foreign_profile_negative_quantity']=True
        except Exception:pass
        c.execute("ROLLBACK TO a")
        c.execute("RELEASE a")
        c.commit()
    s.db.close()
    result['reopen']={}
    for pattern in ['sql_native','rust_native','rust_353']:
        t=tmp/(pattern+'.sqlite3')
        path={'sql_native':nd,'rust_native':base/'scratch'/'pack_hunger.sqlite3','rust_353':base/'scratch'/'old_353.sqlite3'}[pattern]
        if not path.exists():continue
        shutil.copyfile(path,t)
        rec={}
        result['reopen'][pattern]=rec
        with closing(sqlite3.connect(t)) as c:
            rec['before']=shape(c)[0]
            rec['before_counts']={n:c.execute('SELECT COUNT(*) FROM '+n).fetchone()[0] for n in ['HA_ItemDropSource','HA_ItemSpawnPoint','HA_CanonicalDictionary','HA_QuestPrerequisite','HA_QuestChain','HA_UserProfile','HA_raids']}
        try:
            s=Store(t)
            rec['ok']=True
            rec['shape']=shape(s.db)[0]
            rec['starter_prices']=s.db.execute("SELECT COUNT(*) FROM items WHERE price>0").fetchone()[0]
            rec['counts']={n:s.db.execute('SELECT COUNT(*) FROM '+n).fetchone()[0] for n in ['HA_ItemDropSource','HA_QuestChain','HA_UserProfile']}
            s.db.close()
        except Exception as ex:
            rec['error']=str(ex)
            rec['chain']=[(Path(f.filename).name,f.lineno) for f in traceback.extract_tb(ex.__traceback__)]
            with closing(sqlite3.connect(t)) as c:rec['after']=shape(c)[0]
            rec['backup']=bool(list(tmp.glob(t.name+'.bak*')))
    gc.collect()
    print(json.dumps(result,ensure_ascii=False,indent=2))

