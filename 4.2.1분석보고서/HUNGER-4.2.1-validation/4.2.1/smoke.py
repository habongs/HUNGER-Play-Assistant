"""Project-built native smoke mode only. No headless overlay, dedicated sandbox per pack."""
from pathlib import Path
import os, shutil, tempfile,subprocess,sys,json,sqlite3,hashlib
base=Path(__file__).resolve().parent
out=base/'results'
exe=Path(sys.argv[1]).resolve()
print('sha256',hashlib.sha256(exe.read_bytes()).hexdigest(),'bytes',exe.stat().st_size)
for game in ('hunger','tarkov','tactical_fps','absent_game'):
    with tempfile.TemporaryDirectory(dir=base/'env') as s:
        d=Path(s)
        env=os.environ.copy()
        for k in ('APPDATA','LOCALAPPDATA','HOME','USERPROFILE','TEMP','TMP','PLAYASSISTANT_ROOT'):env[k]=s
        demo=d/'PlayAssistant.exe'
        shutil.copyfile(exe,demo)
        db=d/'unit.sqlite3'
        cp=subprocess.run([str(demo),'--smoke-test','--game',game,'--db',str(db)],cwd=d,env=env,capture_output=True,timeout=30,creationflags=0x08000000)
        print('input',game,'exit',cp.returncode)
        print(cp.stdout.decode('utf8','replace')[:1200],cp.stderr.decode('utf8','replace')[-160:])
        if db.exists():
            cx=sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)
            print('schema',cx.execute("select type,count(1) from sqlite_schema where name not like 'sqlite_%' group by type").fetchall())
            print('count,positive price,stack>1,nonempty tier',cx.execute("select count(*),sum(price>0),sum(stack>1),sum(tier<>'') from items").fetchone())
            cx.close()
