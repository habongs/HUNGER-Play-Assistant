"""Offline quest journal and source planner. No remote requests or game access."""
import json, re, math
from pathlib import Path

SCHEMA = '''
CREATE TABLE IF NOT EXISTS quest_state(qkey TEXT PRIMARY KEY,state TEXT NOT NULL CHECK(state IN ('tracking','completed','ignored')));
CREATE TABLE IF NOT EXISTS loot_sources(item_id TEXT NOT NULL,location TEXT NOT NULL,container TEXT NOT NULL,probability REAL,source TEXT NOT NULL,version TEXT NOT NULL,PRIMARY KEY(item_id,location,container,source));
'''
TAG = re.compile(r'^\[(메인|일간|주간|월간)\]\s*(.+?)(?:\s+×\s*(\d+))?$')

def parse_tag(tag):
    m = TAG.fullmatch(tag.strip())
    if not m: return None
    cadence, title, qty = m.groups()
    # No multiplier is not proof that the item is consumed once.
    return f'[{cadence}] {title}', cadence, int(qty) if qty else None

class Planner:
    def __init__(self, store):
        self.s = store
        self.db = store.db
        self.db.executescript(SCHEMA)
        self._cache = None

    def invalidate(self): self._cache = None

    def journal(self):
        if self._cache is not None: return self._cache
        states = dict(self.db.execute('SELECT qkey,state FROM quest_state'))
        result = {}
        for i in self.db.execute('SELECT id,ko,en,quests FROM items WHERE active=1'):
            for tag in json.loads(i['quests']):
                parsed = parse_tag(tag)
                if parsed is None: continue
                key, cadence, qty = parsed
                q = result.setdefault(key, {'key':key,'cadence':cadence,'state':states.get(key,'tracking' if cadence=='메인' else 'ignored'),'requirements':{}})
                prev = q['requirements'].get(i['id'])
                # Duplicate labels do not imply multiple distinct objectives.
                q['requirements'][i['id']] = {'id':i['id'],'ko':i['ko'],'en':i['en'],'qty':qty if prev is None else (max(prev['qty'],qty) if prev['qty'] is not None and qty is not None else None)}
        self._cache = result
        return result

    def set_state(self,key,state):
        if key not in self.journal() or state not in ('tracking','completed','ignored'): raise ValueError('퀘스트 또는 상태 오류')
        with self.db:
            self.db.execute('INSERT OR REPLACE INTO quest_state VALUES(?,?)',(key,state))
        self.invalidate()

    def requirements(self,id):
        return [(q,r) for q in self.journal().values() if (r:=q['requirements'].get(id)) is not None]

    def quest_target(self,id):
        refs = self.requirements(id)
        tracked = [(q,r) for q,r in refs if q['state']=='tracking']
        return sum(r['qty'] or 0 for q,r in tracked), any(r['qty'] is None for q,r in tracked), refs

    def shopping_list(self):
        result=[]
        for i in self.db.execute('SELECT * FROM items WHERE active=1 ORDER BY ko'):
            goal,reason=self.s.target(i)
            _,uncertain,_=self.quest_target(i['id'])
            if not goal and not uncertain: continue
            stash=self.s.count(i['id'],'stash'); bag=self.s.count(i['id'],'bag')
            missing=None if goal is None or stash is None or bag is None or uncertain else max(0,goal-stash-bag)
            safe_missing=None if goal is None or stash is None or uncertain else max(0,goal-stash)
            result.append((i,goal,stash,bag,missing,safe_missing,reason,uncertain))
        return sorted(result,key=lambda x:(x[4]==0,x[4] is None,-(x[4] or 0),x[0]['ko']))

    def sources(self,id):
        rows=[dict(r) for r in self.db.execute('SELECT * FROM loot_sources WHERE item_id=? ORDER BY probability DESC, location,container',(id,))]
        i=self.db.execute('SELECT en FROM items WHERE id=? AND active=1',(id,)).fetchone()
        # Only qualitative, specific links directly supported by project KB LOOT-07.
        kb={'Flour':'Flour Sack (밀가루 포대)','Fresh Egg':'Chicken Coop (닭장)'}
        if i and i['en'] in kb and self.db.execute('SELECT count(*) FROM items WHERE en=? AND active=1',(i['en'],)).fetchone()[0]==1:
            rows.append(dict(item_id=id,location='위치 미등록',container=kb[i['en']],probability=None,source='KB v1.0 LOOT-07',version='Hotfix 2'))
        return rows

    def import_sources(self,path):
        p=Path(path)
        if p.stat().st_size>8*1024*1024: raise ValueError('파일 크기 초과')
        obj=json.loads(p.read_text(encoding='utf-8-sig'))
        if not isinstance(obj,dict) or obj.get('schema_version')!=1 or not isinstance(obj.get('sources'),list): raise ValueError('sources JSON 형식 오류')
        def label(v):
            if not isinstance(v,str) or not v.strip() or len(v)>300: raise ValueError('필수 문자열 오류')
            return v.strip()
        rows=[]; keys=set()
        for r in obj['sources']:
            id,loc,container,source,version=(label(r[k]) for k in ('item_id','location','container','source','version'))
            if not self.db.execute('SELECT 1 FROM items WHERE active=1 AND id=?',(id,)).fetchone(): raise ValueError('미등록 아이템 ID: '+id)
            prob=r.get('probability')
            if prob is not None and (type(prob) not in (int,float) or not math.isfinite(prob) or not 0<=prob<=1): raise ValueError('확률은 0~1 또는 null')
            key=(id,loc,container,source)
            if key in keys: raise ValueError('중복 파밍 데이터')
            keys.add(key);rows.append((id,loc,container,prob,source,version))
        with self.db:
            self.db.executemany('INSERT OR REPLACE INTO loot_sources VALUES(?,?,?,?,?,?)',rows)
        return len(rows)

def loot_estimate(p,n):
    """Independent, constant probability of >=1 item per opening; not a game model."""
    if type(n)!=int or n<1 or n>1000000 or not 0<=p<=1: raise ValueError('횟수/확률 오류')
    if p==0:return 0.,None,None
    if p==1:return 1.,1.,1
    return -math.expm1(n*math.log1p(-p)),1/p,math.ceil(math.log(.1)/math.log1p(-p))
