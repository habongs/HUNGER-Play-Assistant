"""Regression tests for v0.2; synthetic probabilities are not game data."""
import sys,tempfile,json,math
from pathlib import Path
from store import Store
from planner import parse_tag,loot_estimate

def test(items,patch):
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'db.sqlite3';s=Store(path);s.import_items(items);s.import_patch(patch);p=s.planner
        journal=p.journal(); print('Quest labels:',len(journal),'requirements:',sum(len(q['requirements']) for q in journal.values()))
        assert parse_tag('[메인] 루이 · 가르동의 승부수 ×5')==('[메인] 루이 · 가르동의 승부수','메인',5)
        assert parse_tag('[메인] 피로 · 피부 아래')[2] is None
        egg=s.resolve('Fresh Egg')[0];id=egg['id'];key='[메인] 루이 · 가르동의 승부수'
        # Main catalog quests default to reference_candidate until explicitly accepted by the character.
        assert journal[key]['state']=='reference_candidate'
        p.set_state(key,'in_progress')
        assert s.target(egg)[0]==5 and s.advice(egg)[0]=='보관/확인'
        s.put(id,'stash',3);s.put(id,'bag',1)
        r=next(r for r in p.shopping_list() if r[0]['id']==id);assert (r[1],r[4],r[5])==(5,1,2)
        p.set_state(key,'completed');assert s.target(egg)[0] in (0,None);assert not any(r[0]['id']==id for r in p.shopping_list())
        p.set_state(key,'tracking');assert s.target(egg)[0]==5
        p.set_state('[메인] 피로 · 역병과 위석','in_progress')
        hart=s.resolve('Hartshorn')[0];assert s.target(hart)[0]>=2
        p.set_state('[메인] 피로 · 피부 아래','in_progress')
        glass=s.resolve('Glass Vial')[0];s.put(glass['id'],'stash',10);s.put(glass['id'],'bag',0);assert s.advice(glass)[0]=='보관/확인'
        assert any('Chicken Coop' in r['container'] and r['probability'] is None for r in p.sources(id))
        # Repeated quests opt in; reopening a completed quest is explicit.
        repeat=next(q for q in journal.values() if q['cadence']!='메인');assert repeat['state']=='excluded';p.set_state(repeat['key'],'in_progress');assert p.journal()[repeat['key']]['state']=='in_progress'
        s.save_pref(id,5,True,False);p.set_state(key,'completed');assert s.advice(egg)[0]=='보호'
        f=Path(tmp)/'source.json';row=dict(item_id=id,location='TEST ONLY',container='TEST ONLY',probability=.2,source='synthetic test',version='test')
        f.write_text(json.dumps(dict(schema_version=1,sources=[row])));assert p.import_sources(f)==1
        assert any(r['probability']==.2 for r in p.sources(id))
        f.write_text(json.dumps(dict(schema_version=1,sources=[dict(row,probability=2)])))
        try:p.import_sources(f)
        except ValueError:pass
        else:raise AssertionError('bad probability accepted')
        assert any(r['probability']==.2 for r in p.sources(id));assert math.isclose(loot_estimate(.2,10)[0],1-.8**10);assert loot_estimate(.2,10)[2]==11;assert loot_estimate(0,10)==(0.,None,None);assert loot_estimate(1,10)==(1.,1.,1)
        s.db.close();s=Store(path);assert s.planner.journal()[key]['state']=='completed';assert s.count(id,'stash')==3 and s.pref(id)['locked']==1
        s.import_items(items);s.import_patch(patch);assert s.planner.journal()[key]['state']=='completed';assert s.count(id,'stash')==3;s.db.close()
    print('PASS: quest state, repeat opt-in, missing quantities, unknown quantities, KB floors, lock, sources validation, probability math, migration/reimport persistence.')
if __name__=='__main__':test(*sys.argv[1:])
