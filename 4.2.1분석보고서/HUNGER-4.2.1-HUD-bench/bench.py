"""HUNGER 4.2.1: isolated draw-only experiment. Takes a project root; never starts the app or captures a screen."""
from pathlib import Path
import sys,subprocess,hashlib,json
p=Path(__file__).resolve().parent
a=Path(sys.argv[1])/'native_engine/crates'
ws=p/'drawbench'
(ws/'src').mkdir(exist_ok=True,parents=True)
def take(file):
    f=a/file
    print(str(file),hashlib.sha256(f.read_bytes()).hexdigest(),flush=True)
    return f.read_text(encoding='utf8').splitlines()
def lines(v,i,j):return '\n'.join(v[i-1:j])+'\n'
o=take('pa-app/src/overlay_runtime.rs')
v=take('pa-vision/src/compass.rs')
c=take('pa-compositor/src/canvas.rs')
assert 'if cfg.compass_markers' in o[4035-1] and 'TextOutW' in c[317-1]
path=ws/'src'
(ws/'Cargo.toml').write_text('''[package]
name="drawbench"
version="0.1.0"
edition="2021"

[dependencies]
windows-sys = {version="0.59",features=["Win32_Foundation","Win32_Graphics_Gdi"]}

[profile.release]
opt-level=3
lto="thin"
codegen-units=1
''',encoding='utf8')
flush=lines(c,265,339).replace('fn draw_text(', 'fn draw_text_synced(').replace('let src = core::slice::from_raw_parts','assert!(windows_sys::Win32::Graphics::Gdi::GdiFlush()!=0);\n let src = core::slice::from_raw_parts')
assert flush.count('{')==flush.count('}')
(path/'canvas.rs').write_text('\n'.join(c)+'\nimpl NativeCanvas {\n'+flush+'\n}\n',encoding='utf8')
body=lines(o,4031,4102).replace('cfg.compass_markers','markers')
func='fn baseline(markers:&[Mark],cur_deg:f32,s_factor:f32,hud_w:i32,hud_h:i32) -> NativeCanvas {\n'+body+'\ncv\n}\n'
func+=func.replace('fn baseline','fn synced').replace('cv.draw_text(', 'cv.draw_text_synced(')
func+='fn cached(markers:&[Mark],cur_deg:f32,s_factor:f32,hud_w:i32,cv:&mut NativeCanvas,cache:&mut Cache){\ncv.clear();\n'+lines(o,4032,4102).replace('cfg.compass_markers','markers').replace('NativeCanvas::measure_text(', 'cache.measure(').replace('cv.draw_text(', 'cache.draw(cv,')+'\n}\n'
source=(p/'draw.rs').read_text(encoding='utf8')+'\n'+lines(v,15,15)+lines(v,26,30)+lines(o,285,287)+func
(path/'main.rs').write_text(source,encoding='utf8')
res=subprocess.run(['cargo','run','--bin','drawbench','--release','--offline','--quiet'],cwd=ws,stdout=subprocess.PIPE,encoding='utf8',check=True)
print(res.stdout)
(p/'metrics.csv').write_text(res.stdout,encoding='utf8')

