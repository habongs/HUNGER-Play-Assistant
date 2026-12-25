"""Interleaved list benchmark. Pass 3.5.3 source path, 3.5.3 check_product.py and pa-db release test exe."""
import subprocess,statistics as s,sys,json,re,os
from pathlib import Path
log=[]
for i,seq in enumerate(['PR','RP','PR']):
    for backend in seq:
        args=([sys.executable,'-B',sys.argv[2],sys.argv[1]] if backend=='P' else [sys.argv[3],'--nocapture'])
        raw=subprocess.run(args,stdout=subprocess.PIPE,check=True,encoding='utf8',creationflags=0x08000000).stdout
        med=re.findall((r'중앙값 ([.0-9]+)' if backend=='P' else r'list median ([.0-9]+)ms'),raw)
        assert len(med)==2,raw
        log.append(dict(round=i+1,backend=backend,ms=list(map(float,med)),output=raw))
for k in ['P','R']:
    print(k,[s.median(row['ms'][i] for row in log if row['backend']==k) for i in (0,1)])
(Path(__file__).resolve().parent/'results/list.json').write_text(json.dumps(log,ensure_ascii=False,indent=2),encoding='utf8')
