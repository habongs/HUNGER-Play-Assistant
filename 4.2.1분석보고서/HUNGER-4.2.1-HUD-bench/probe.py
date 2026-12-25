"""Run bench.py once before this script. No user data used. Builds a separate detect-only benchmark."""
from pathlib import Path
import sys,subprocess
p=Path(__file__).resolve().parent
a=Path(sys.argv[1])/'native_engine/crates/pa-vision/src'
ws=p/'drawbench'
qo=(a/'ops.rs').read_text(encoding='utf8').splitlines()
vs=(a/'compass.rs').read_text(encoding='utf8').splitlines()
def sl(v,i,j):return '\n'.join(v[i-1:j])+'\n'
assert 'for xi in 0..nx' in vs[157] and 'let dot: f32' in vs[181]
fn=sl(vs,73,255)
new=fn.replace('fn detect_heading(','fn fast(').replace('for xi in 0..nx {','''let center=0.5*(target_w as f32-GLYPH_W as f32);
        let reach=86.0*FULL_360_CANON/360.0;
        let lo=(center-reach-1.0).max(0.0).floor() as usize;
        let hi=nx.min((center+reach+2.0).ceil() as usize);
        for xi in lo..hi {''')
faster=new.replace('fn fast(','fn packed(').replace(sl(vs,181,191),'''                let mut dot=[0.0_f32;8];
                for (t,&value) in win.iter().enumerate() {
                    for k in 0..8 {dot[k]+=self.packed[t][k]*value;}
                }
                for k in 0..8 {
                    let score=dot[k]*inv;
                    if score>max_k[k]{max_k[k]=score;}
                }
''')
assert 'self.packed[t]' in faster
top=sl(vs,10,72).replace('ko_glyphs: Vec<Vec<f32>>,','ko_glyphs: Vec<Vec<f32>>, packed:Vec<[f32;8]>,').replace('Self { ko_glyphs }','''let packed=(0..GLYPH_H*GLYPH_W).map(|i|std::array::from_fn(|k|ko_glyphs[k][i])).collect();
        Self { ko_glyphs,packed }''')
target=ws/'src/bin'
target.mkdir(exist_ok=True)
(target/'sense.rs').write_text((p/'probe.rs').read_text(encoding='utf8')+'\n'+sl(qo,17,73)+top+fn+new+faster+'\n}\n',encoding='utf8')
res=subprocess.run(['cargo','run','--bin','sense','--release','--offline','--quiet'],cwd=ws,stdout=subprocess.PIPE,encoding='utf8',check=True)
print(res.stdout)
(p/'probe.csv').write_text(res.stdout,encoding='utf8')

