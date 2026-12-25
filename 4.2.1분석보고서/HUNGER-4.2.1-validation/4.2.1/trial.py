"""One-off comparison; writes only a separate cargo fixture. Run from a clean temporary directory."""
from pathlib import Path
import shutil,sys
m=Path(__file__).resolve().parent
n=Path(sys.argv[1]).resolve()/'native_engine'
trial=m/'trial_ws'
if trial.exists():raise SystemExit('Use a clean lab folder')
trial.mkdir()
for f in ['Cargo.lock','Cargo.toml']:shutil.copyfile(n/f,trial/f)
shutil.copytree(n/'crates',trial/'crates',ignore=shutil.ignore_patterns('tests','target'))
rs=trial/'crates/pa-db/src/store.rs'
s=rs.read_text(encoding='utf8')
start=s.index('    pub fn build_items_json(')
end=s.index('    pub fn build_map_pins_json(',start)
fn=s[start:end]
assert fn.count('let decision =')==1
fn=fn.replace('build_items_json(','trial_items_json(').replace('limit: usize','limit: usize, offset: usize').replace('let mut matched = Vec::new();','let mut matched = Vec::new(); let mut total = 0usize;').replace('let decision =','total += 1; if total<=offset || matched.len()>=limit.clamp(1,500) {continue;} let decision =').replace('let total = matched.len();','')
rs.write_text(s[:end]+fn+s[end:],encoding='utf8')
test=(m/'rust/list.rs').read_text(encoding='utf8').split(' for op in')[0]+"""
 let b=st.trial_items_json("","","",180,0);
 assert_eq!(a,b);
 let whole=st.build_items_json("","","",500);
 let next=st.trial_items_json("","","",180,180);
 assert_eq!(next["items"].as_array().unwrap()[..],whole["items"].as_array().unwrap()[180..360]);
 assert_eq!(a["total"],next["total"]);
 println!("page output equal first, slice 180..360 equal, count equal");
 for k in 0..3{
 let mut med=[0.,0.];
 for j in 0..2{
 let idx=(j+k)%2;
 let mut vals=vec![];
 for _ in 0..7{
 let t=Instant::now();
 if idx==0 {black_box(st.build_items_json("","","",180));} else {black_box(st.trial_items_json("","","",180,0));}
 vals.push(t.elapsed().as_secs_f64()*1000.);
 }
 vals.sort_by(|a,b|a.total_cmp(b));
 med[idx]=vals[3];
 }
 println!("rows={n} original_ms={:.3} trial_ms={:.3}",med[0],med[1]);
 }
 }
}
"""
dest=trial/'crates/pa-db/tests'
dest.mkdir()
(dest/'trial.rs').write_text(test,encoding='utf8')
