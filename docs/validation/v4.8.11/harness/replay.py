"""Replay the vision path with local still images, without opening a game or interacting with any running app."""
import json,sys,os,subprocess,collections,hashlib,io,zipfile,zlib,re,struct
from pathlib import Path
from PIL import Image
base=Path(os.environ['PA_TEST_SANDBOX'])
orig=Path(sys.argv[1])
r=base/'src'
ver_src=(r/'VERSION').read_text(encoding='utf-8-sig').strip()
assert ver_src in ('4.8.11','4.8.9')
def report(*args):print(*args,flush=True)
assets=['games/hunger/data/starter_icon_templates.json','games/hunger/data/starter_items.json','web_ui/views/growth_view.js']
for ver in ('4.8.9','4.8.11'):
    exe=zipfile.ZipFile(orig/f'dist/PlayAssistant_v{ver}_Release.zip').read('PlayAssistant.exe')
    for pos in re.finditer(b'\x78\xda',exe):
        try:blob=zlib.decompressobj().decompress(memoryview(exe)[pos.start():],45000000)
        except zlib.error:continue
        if len(blob)>4_000_000 and b'square_templates' in blob:
            report(ver,'embedded blob',len(blob),'byte-for-byte matches to',ver_src)
            for rel in assets:
                b=(r/rel).read_bytes()
                report(rel,len(b),hashlib.sha256(b).hexdigest(),b in blob)
            break
    else:report('compressed block not found',ver)
src=(r/'native_engine/crates/pa-app/src/overlay_runtime.rs').read_text(encoding='utf-8-sig').splitlines()
def part(i,j):return '\n'.join(src[i-1:j])
ra,roi,pred=(1342,3221,3238) if ver_src=='4.8.11' else (1327,3176,3193)
assert 'let (cx, cy)' in part(roi,roi)
tpl=(base/'probe.tmpl').read_text(encoding='utf-8-sig')
for k,v in {'CROP':part(922,940),'RARITY':part(ra,src.index('}',ra)+1),'ROI':part(roi,roi+14),'PRED':part(pred,pred+116)}.items():
    tpl=tpl.replace('@@'+k+'@@',v)
file=r/'native_engine/crates/pa-vision/tests/audit4811.rs'
file.parent.mkdir(exist_ok=True)
with file.open('x',encoding='utf-8') as output:output.write(tpl)
build=subprocess.run(['cargo','test','--release','--offline','--locked','-p','pa-vision','--test','audit4811','--no-run'],cwd=r/'native_engine',capture_output=True)
s=build.stderr.decode('utf8','replace')
(base/'rust/build.txt').write_text(s,encoding='utf-8')
if build.returncode:report(s[-1800:]);sys.exit(1)
exe=re.search(r'Executable tests[\\/]audit4811.rs \((.+?\.exe)\)',s).group(1)
root=orig/'samples/hunger'
ps=[x for x in sorted(root.glob('*/*')) if x.name in ('frame.jpg','frame.png')]
assert len(ps)==71
report('samples',len(ps),collections.Counter(Image.open(x).size for x in ps))
proc=subprocess.Popen([exe,'--nocapture','--test-threads=1'],stdin=subprocess.PIPE,cwd=base/'db',creationflags=0x08000000)
try:
    repeat = os.environ.get("PA_REPLAY_REPEAT") == "1"
    indices = [66,67,69,70] * 10 if repeat else range(len(ps))
    for i in indices:
        q = ps[i]
        meta=q.with_name('meta.json')
        v=json.loads(meta.read_text(encoding='utf8')) if meta.exists() else {}
        pt=v.get('cursor_client') or (-1,-1)
        if i==70:
            assert q.parent.name.endswith('e16f9d')
            pt=(1098,218) # visually checked center of club, not recorded
        with Image.open(q) as im:
            assert im.size==(1920,1080)
            if repeat:pt=(-1,-1)
            proc.stdin.write(struct.pack('<iii',i,*pt))
            proc.stdin.write(im.convert('RGB').tobytes('raw','BGR'))
finally:
    proc.stdin.close()
    ret=proc.wait(timeout=90)
    report('exit',ret)
    sys.exit(ret)
