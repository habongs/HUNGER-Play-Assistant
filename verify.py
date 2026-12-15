"""Integration test, requires user's original two archives; never extracts EXEs."""
import sys,tempfile
from pathlib import Path
from store import Store
from locres import patch_sources,parse

def test(items,patch):
 with tempfile.TemporaryDirectory() as tmp:
    s=Store(str(Path(tmp)/'test.sqlite3'))
    assert s.import_items(items)==907
    src=patch_sources(patch)
    a,b=parse(src['korean']),parse(src['bilingual'])
    assert len(a)==len(b)==11398 and a.keys()==b.keys()
    r=s.import_patch(patch)
    assert r['matched']==896 and len(r['ambiguous'])==11 and r['changed']==281
    egg=s.resolve('Fresh Egg')[0];id=egg['id'];assert s.resolve('신선한 달걀')[0]['id']==id
    s.planner.set_state('[메인] 루이 · 가르동의 승부수','in_progress')
    s.put(id,'stash',3);s.put(id,'bag',1);assert s.advice(egg)[0]=='필수 획득'
    s.planner.set_state('[메인] 루이 · 가르동의 승부수','completed')
    s.save_pref(id,5,True,False);assert s.advice(egg)[0]=='보호'
    # Old alias retained; current patch label searchable.
    rifle=s.resolve('Gunsmith Recipe - Exotic Ammunition')[0]
    assert rifle['ko']=='총기 장인 제작법 - 특수 탄약'
    assert s.resolve('총기 제작자 제작법 - 특수 탄약')[0]['id']==rifle['id']
    assert len(s.resolve('Dagger'))==3
    # Standalone installed locres can update from cached localization keys.
    p=Path(tmp)/'Game.locres';p.write_bytes(src['bilingual']);r2=s.import_patch(p)
    assert r2['matched']>850
    p.write_bytes(src['korean']);r3=s.import_patch(p)
    assert r3['matched']>850 and s.count(id,'stash')==3 and s.pref(id)['locked']==1
    before=s.get('loc_hash');p.write_bytes(b'broken')
    try:s.import_patch(p)
    except ValueError:pass
    else:raise AssertionError('corrupt input accepted')
    assert s.get('loc_hash')==before and s.count(id,'bag')==1
    s.db.close()
    print('PASS: 907 items / 11,398 strings per version / 896 mapped / 281 changed / 11 held; aliases, ambiguous names, stock, lock, standalone import, corrupt-file rejection.')
if __name__=='__main__':test(*sys.argv[1:])
