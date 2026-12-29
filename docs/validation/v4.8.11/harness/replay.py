"""Replay the vision path with local still images, without opening a game or interacting with any running app."""
import json,sys,os,subprocess,collections,hashlib,io,zipfile,zlib,re,struct
from pathlib import Path
from PIL import Image
base=Path(os.environ['PA_TEST_SANDBOX'])
orig=Path(sys.argv[1])
r=base/'src'
ver_src=(r/'VERSION').read_text(encoding='utf-8-sig').strip()
assert len(ver_src)>=5, f'Unexpected VERSION: {ver_src}'
def report(*args):print(*args,flush=True)
assets=['games/hunger/data/starter_icon_templates.json','games/hunger/data/starter_items.json','web_ui/views/growth_view.js']
compare_vers = ('4.8.9','4.8.11') if ver_src in ('4.8.9','4.8.11') else tuple(dict.fromkeys([v for v in ('4.8.9','4.8.11',ver_src) if (orig/f'dist/PlayAssistant_v{v}_Release.zip').is_file()]))
for ver in compare_vers:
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
if ver_src in ('4.8.9','4.8.11'):
    crop_s,crop_e = 922,940
    ra,roi,pred=(1342,3221,3238) if ver_src=='4.8.11' else (1327,3176,3193)
    ra_e = src.index('}',ra)+1
    roi_e = roi+14
    pred_e = pred+116
else:
    def find_line(needle, start=0):
        for idx in range(start, len(src)):
            if needle in src[idx]:
                return idx + 1
        raise RuntimeError(f'Marker not found in overlay_runtime.rs: {needle}')
    crop_s = find_line('fn crop_bgr_subrect(')
    crop_e = find_line('\n}', crop_s - 1) if False else next(i + 1 for i in range(crop_s, len(src)) if src[i] == '}')
    ra = find_line('fn extract_tooltip_rarity_hint(')
    ra_e = next(i + 1 for i in range(ra, len(src)) if src[i] == '}')
    hover_arm = find_line('ProbeJob::Hover {')
    roi = find_line('let (cx, cy) = cursor;', hover_arm)
    roi_e = find_line('let mut hit_out:', roi) - 1
    pred = find_line('if let Some(det) = find_highlighted_slot_and_tooltip(', roi_e)
    pred_e = find_line('if let Some(id) = matched_id {', pred) - 1
assert 'let (cx, cy)' in part(roi,roi)
tpl=(base/'probe.tmpl').read_text(encoding='utf-8-sig')
for k,v in {'CROP':part(crop_s,crop_e),'RARITY':part(ra,ra_e),'ROI':part(roi,roi_e),'PRED':part(pred,pred_e)}.items():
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
