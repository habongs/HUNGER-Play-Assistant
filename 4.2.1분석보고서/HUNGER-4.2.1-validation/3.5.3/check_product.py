"""3.3 및 3.4. 합성 프로필, 기본 카탈로그, 브리핑과 목록 테스트. 외부 전송 없음."""
import os,sys,tempfile,time,statistics
from pathlib import Path
base=Path(sys.argv[1]).resolve()
sys.path.insert(0,str(base))
sys.dont_write_bytecode=True
tmp=tempfile.TemporaryDirectory()
for k in ('LOCALAPPDATA','APPDATA','USERPROFILE','HOME'): os.environ[k]=tmp.name
from store import Store
from core.api_service import AssistantAPIService
from core.onboarding import import_starter_catalog_for_game
from core.triage import build_post_raid_triage
from core.ai_commander import build_external_ai_prompt
from recommendation import evaluate_item
print((base/'VERSION').read_text(encoding='utf8').strip(),sys.version.split()[0])
s=Store(':memory:')
import_starter_catalog_for_game(s,'hunger')
s.profiles.create("SynFormer342",character_key='gabriel',activate=True)
s.profiles.create("SynActive875",character_key='hugo',activate=True)
p=build_external_ai_prompt(s,"운반 빌드 추천해줘")["prompt"]
print("생성 문자열에 활성·비활성 이름 포함", "SynActive875" in p,"SynFormer342" in p)
item="ID_Med_BasicAmpoule"
s.put(item,"bag",1)
for stash in (None,0):
    s.put(item,"stash",stash)
    d=evaluate_item(s,item)
    tri=build_post_raid_triage(s)
    print(item,'창고',stash,'분류',d.category,'표시',d.advice_label,'허용',d.allow_sell_or_discard,'분류별 개수',tri['counts'],'예상 판매액',tri['safe_sell_total_value'])
s.db.close()
for n in (900,5001):
    s=Store(':memory:')
    s.db.executemany("INSERT INTO items(id,en,ko,base_ko,category,price,stack,quests) VALUES (?,?,?,?,?,?,1,'[]')",[(f'item{k:05}',f'item{k:05}',f'품목{k:05}',f'품목{k:05}','Weapons' if k==n else 'Generic',3000 if k==n else 10) for k in range(1,n+1)])
    s.db.commit()
    svc=AssistantAPIService(s,samples_dir=Path(tmp.name)/'empty',launcher_config_path=Path(tmp.name)/'hub.json')
    a=svc.list_items(limit=180)
    ts=[]
    for _ in range(7):
        t=time.perf_counter()
        svc.list_items(limit=180)
        ts.append(round((time.perf_counter()-t)*1000,2))
    print('실제 품목 수',n,'한 페이지 반환 수',len(a['items']),'total',a['total'],'마지막 무기 분류 검색',svc.list_items(category='Weapons')['total'],'직접 검색',svc.list_items(q=f'item{n:05}')['total'],'1페이지 7회 ms',ts,'중앙값',statistics.median(ts))
    svc.close()
    s.db.close()
tmp.cleanup()
