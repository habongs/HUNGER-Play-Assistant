"""Use the same seeded OpenCV geometric fixtures as 3.5.3. No game samples."""
import sys
from pathlib import Path
import numpy as np,cv2
t=Path(__file__).resolve().parent/'env'
rng=np.random.default_rng(417)
def make():
    a=np.full((80,80,3),30,np.uint8)
    for j in range(8):
        color=tuple(int(x) for x in rng.integers(60,224,3))
        p=tuple(int(x) for x in rng.integers(17,63,2))
        if j%2:cv2.circle(a,p,int(rng.integers(4,15)),color,-1,cv2.LINE_AA)
        else:cv2.line(a,p,tuple(int(x) for x in rng.integers(17,63,2)),color,int(rng.integers(2,11)),cv2.LINE_AA)
    return a
def tint(a):
    b=a.copy()
    b[(a!=30).any(axis=2)]=np.clip(a[(a!=30).any(axis=2)].astype(int)+[23,-20,26],0,255)
    return b
def corner(a):
    b=a.copy()
    b[:29,51:]=240
    b[54:,38:]=190
    return b
known=[make() for _ in range(64)]
novel=[make() for _ in range(64)]
for key,arr in [('base',known),('novel',novel),('tint',list(map(tint,known))),('corner',list(map(corner,known))),('dark',[(a*.60).astype(np.uint8) for a in known]),('light',[a+25 for a in known])]+[('shift'+str(i),[np.roll(a,i,axis=1) for a in known]) for i in range(1,5)]:
    (t/(key+'.bgr')).write_bytes(np.stack(arr).tobytes())
