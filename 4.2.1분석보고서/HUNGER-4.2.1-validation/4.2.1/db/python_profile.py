"""Run against trusted, separate 3.5.3 and 4.0 *source copies* only. No live databases."""
import json,sqlite3,tempfile,sys,os,pathlib,subprocess,hashlib,re
from contextlib import closing
Path=pathlib.Path
BASE=Path(__file__).resolve().parent
def shape(d):
    ddl={key:[k,re.sub(r'\s+',' ',s.strip())] for key,k,s in d.execute("select name,type,sql from sqlite_master where name not like 'sqlite_%' and sql is not null order by name")}
    names=[n for n,v in ddl.items() if v[0]=='table']
    ret={k:sum(x[0]==k for x in ddl.values()) for k in ('table','index','view','trigger')}
    ret.update({'DDL_SHA256':hashlib.sha256(json.dumps(ddl,sort_keys=True).encode()).hexdigest(),
                'foreign_keys':sum(len(d.execute('pragma foreign_key_list("'+n+'")').fetchall()) for n in names),
                'enforced':d.execute('PRAGMA foreign_keys').fetchone()[0],
                'journal_mode':d.execute('PRAGMA journal_mode').fetchone()[0],
                'integrity':d.execute('PRAGMA integrity_check').fetchone()[0],
                'versions':[r[0] for r in d.execute("select version from HA_SchemaMigration order by version")] if 'HA_SchemaMigration' in names else []})
    return ret,ddl
def probe(source,tmp,action):
    for k in ('LOCALAPPDATA','APPDATA','HOME','USERPROFILE','TEMP','TMP'):os.environ[k]=str(tmp)
    os.chdir(tmp)
    def guard(event,args):
        if event in ('socket.connect','socket.getaddrinfo','urllib.Request','os.system','subprocess.Popen'):raise RuntimeError('unsupported I/O')
        if event=='sqlite3.connect' and str(args[0])!=':memory:' and not Path(args[0]).resolve().is_relative_to(tmp):
            raise RuntimeError('non-test DB')
    sys.addaudithook(guard)
    sys.path.insert(0,str(source))
    from store import Store
    from core.game_spec import set_active_game_spec
    from core.onboarding import import_starter_catalog_for_game
    import migrations
    result={'version':(source/'VERSION').read_text(encoding='utf-8').strip(),'schema_constant':migrations.SCHEMA_VERSION}
    if action=='old':
        tasks=[('hunger','upgrade.sqlite3')]
    else:
        tasks=[('hunger','new.sqlite3'),('hunger','upgrade.sqlite3'),('tarkov','tarkov.sqlite3'),('tactical_fps','tactical.sqlite3')]
        with closing(sqlite3.connect(tmp/'master.sqlite3')) as d:
            d.executescript((source/'Database/00_HungerAssistant_Schema_Master.sql').read_text(encoding='utf-8-sig'))
            result['master'],master=shape(d)
    for game,n in tasks:
        set_active_game_spec(game)
        st=Store(tmp/n)
        d=st.db
        rec,structure=shape(d)
        result[n]=rec
        rec['migrated_now']=st.migration_info['migrated']
        if n=='new.sqlite3':
            result['only_in_master']=sorted(master.keys()-structure.keys())
            result['only_in_runtime']=sorted(structure.keys()-master.keys())
        if action=='old' or n!='upgrade.sqlite3':
            rec['starter_items']=import_starter_catalog_for_game(st,game)
        sample='ID_Food_FreshEgg'
        if action=='old':
            for k,q in [('stash',4),('bag',1),('safe_pocket',2)]: st.put(sample,k,q)
            with d:d.execute("INSERT INTO HA_raids(profile_id,area,outcome,revenue,cost) VALUES(1,'Example','탈출',1000,NULL)")
        rec['sample_stock']=[st.count(sample,k) for k in ('stash','bag','safe_pocket')]
        rec['sample_raid_values']=[tuple(r) for r in d.execute("select revenue,cost from HA_raids")]
        rec['character_key']=d.execute('select character_key from HA_UserProfile limit 1').fetchone()[0]
        rec['counts']={k:d.execute('select count(*) from '+k).fetchone()[0] for k in ['HA_Skill','HA_QuestChain','HA_CosmeticSchema','HA_ItemDropSource','HA_ItemSpawnPoint','HA_Build','items'] if k in structure}
        rec['matched_drop_ids']=tuple(d.execute('SELECT COUNT(DISTINCT a.item_id),COUNT(DISTINCT b.id) FROM HA_ItemDropSource a LEFT JOIN items b ON a.item_id=b.id AND b.active=1').fetchone())
        rec['dict_entities']=dict(d.execute('SELECT entity_type, count(*) FROM HA_CanonicalDictionary GROUP BY entity_type')) if "HA_CanonicalDictionary" in structure else {}
        d.close()
    (tmp/(action+'.json')).write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8')
if __name__=='__main__':
    if sys.argv[1]=='probe':
        probe(Path(sys.argv[2]).resolve(),Path(sys.argv[3]).resolve(),sys.argv[4])
    else:
        curr,old=[Path(n).resolve() for n in sys.argv[1:3]]
        with tempfile.TemporaryDirectory(dir=BASE) as t:
            tmp=Path(t)
            result={}
            for src,action in [(old,'old'),(curr,'new')]:
                subprocess.run([sys.executable,'-B','-X','utf8',str(Path(__file__).resolve()),'probe',str(src),t,action],check=True)
                result[action]=json.loads((tmp/(action+'.json')).read_text(encoding='utf-8'))
            files=['store.py','migrations.py','core/profile_backup.py','core/triage.py','auto_stock_sync.py','core/raid_analytics.py','core/item_locations.py','Database/00_HungerAssistant_Schema_Master.sql','core/ai_commander.py','recommendation.py','core/api_platform_mixin.py']
            result['unchanged_files']={f:(srcf:=curr/f).is_file() and (old/f).is_file() and srcf.read_bytes()==(old/f).read_bytes() for f in files}
            print(json.dumps(result,ensure_ascii=False,indent=2))

